"""The native engine: the Rust module `hindsight_native` (source in native/ at the repository root,
shipped as wheels in hindsight/wheels). Pure Python, no bpy.

Hindsight's storage engine runs in Rust: the step container and the codecs (zstd, lz4, zlib), and
the number work of delta.py (diff, apply, packing and unpacking of records, runs of steps). There is
no Python fallback for those. If the module cannot be loaded, importing this file raises
EngineMissing with the reason, and so does importing anything that needs the engine.

ENGINE   the module (always set when this file imported)

Nothing in the shipped add-on has a Python path any more: delta.py, step.py, codec.py and
history.py call the engine. The Python versions are in tests/reference/.
"""
from __future__ import annotations

import sys

from . import enginebuild

API = 25                    # the module's API number (native/src/lib.rs) this code is written for
# API 1: diff, apply, pack, unpack.  API 2: + apply_steps.  API 3: + codecs, step container,
# recompress, the exceptions CorruptStep, CorruptBlob, CorruptDelta, NewerFormatError.  API 4: step_encode
# packs the records itself (takes arrays), + record (diff, pack and codec of a stroke in one call).
# API 5: + pack_record, unpack_record; apply takes any indices (the numpy fallbacks of delta.py are gone).
# API 6: + crc32 (zlib.crc32 at 20 GB/s; registry, journal and Entry checksums).
# API 7: + Hasher128 (xxh3-128, incremental): mesh fingerprints.
# API 8: + same_values (strict equality of the data recorder's values, R070).
# API 9: + morph_dab (one dab of the Morph History brush in one pass, R083).
# API 10: + extents_into (the Movie Mode camera's extents of points, in place, R085).
# API 11: + index_build, index_read, part_build, part_read (format 5's index part and step parts, #64).
# API 12: + step_encoding, ENCODINGS, UnknownEncoding: a step's encoding from its step prefix; decoding a step
# in an encoding this build doesn't know raises UnknownEncoding, not CorruptStep; recompress leaves it (#66).
# API 13: + part_salvage: a damaged step part's steps, from its step table or by their prefix (#69).
# API 15: + Step, ChannelDelta, Snapshot, DataChange, Slice, Entry, MISSING, make_key, split_key, key_dtype,
# key_width, bits_dtype, types_setup, snapshot_from_bytes, step_from_bytes, same_step: the step's shapes, building a
# step from its blob and comparing two steps (#147).
# API 14: + json_setup, json_dumps, json_loads, records_to_bytes, records_from_bytes, step_extra, read_header:
# the JSON of a step's extra and data records and read_header's dict, with the stdlib json on the error path (#146).
# API 16: + topo_pack, topo_unpack, topo_hash, topo_pack_all, topo_packed_bytes: a mesh's topology packed, hashed and
# unpacked (topopack.py, #148).
# API 17: + Journal, journal_fault, journal_calls: the crash journal (journal.py, #152), with a test-only fault hook.
# API 18: + Journal.append_later, journal_pending, journal_drain, journal_stop, journal_writer_delay: the journal's
#   writer thread (#153); journal_calls counts what it encoded.
# API 19: + MeshState, History, history_setup: the history and its mesh state (history.py, #132).
# API 20: + enforce, enforce_caps, enforce_tiers, total_bytes, CapsMemo, caps_sig, packer_key, store_can_gain: the
# caps, the tiers and the caps memo (store.py, #154).
# API 21: + Packer, packer_setup, packer_hook: the packer's thread (store.py, #155); step_parts taken unquick for it.
# API 22 (one bump for 24.6 to 24.12): + Registry, new_uid, registry_setup, registry_module, registry_from_bytes,
#   _FileBytes, settings_from_doc, registry_entry, put_history, clamp_hist, sidecar_dir, sidecar_file, load_sidecar,
#   set_aside, sidecar_missing: the registry and formats 1 to 4 (registry.py, persist.py, #134).
#   + format5_setup, registry_to_format5, registry_from_format5, hand_over, take_back, index_doc, join_parts, located,
#   history_parts, encode_raw, encode_one, meta_json_default, meta_for_json, hist_doc, registry_doc, _Part, _Lost:
#   format 5's save and open (persist.py, #135).
#   + journal_belongs, save_point, journal_entry, replay_group, replay: the crash journal's replay (persist.py, #136).
#   + visible_histories, group_key, global_groups, global_length, position_index, global_position, plan_index,
#   plan_global_goto, transition, stroke_step, pivot_entry, hist_sig, kept_groups, extend_groups: the global timeline,
#   jump planning and bl/runtime.py's kept groups (globaltl.py, #137).
#   + framing_view_basis, framing_directions, framing_lens_tangents, framing_extents, framing_extents_multi,
#   framing_extents_radii, framing_ball_extents, framing_box_from_extents, framing_bounds, framing_merge,
#   framing_merge_bounds, framing_envelope, framing_fit, framing_plus, framing_reach, framing_shifted, framing_shrink,
#   framing_history_extents_multi, framing_history_vertex_reach, framing_light_rig, morph_target_positions,
#   morph_cached_target, camrig_bone_scale: Movie Mode framing, the morph target and the bone scale math (framing.py,
#   morph.py, bl/camrig.py, #138).
#   + datarec_same_values, datarec_fast_diff_ok, datarec_diff, datarec_data_diff, datarec_moves_only: the data
#   recorder's comparisons (bl/datarec.py, #139).
#   + undo_as_xor, undo_same_change, undo_dyn_at, undo_deltas_match, undo_inverse_matches, undo_apply_to_state,
#   multires_blend_blocks, multires_hash_of, scrub_layout, scrub_layout_cached, scrub_pos_from_x, scrub_x_from_pos,
#   scrub_hit_test, scrub_geometry, scrub_geo_track, scrub_geo_core, scrub_geo_fill, scrub_geo_handle, scrub_geo_tick,
#   scrub_morph_x: undo matching (bl/runtime.py, delta.py), the Multires blocks (bl/multires.py) and the slider's layout
#   and shapes (bl/scrubber.py) (#140).
# API 23 (one bump for 24.14, 24.15 and #144's fixes): + snapdigest_heads, snapdigest_dna_info, snapdigest_ptr_words,
#   snapdigest_digest, snapdigest_dna_digest: the .blend snapshot digest (bl/adapters/snapdigest.py, #168).
#   + adapters_same, adapters_without_animated, idprops_mark_animated, datarec_split_keys, journal_since_save: the last
#   value walks in bl/ (adapters/core.py, adapters/idprops.py, datarec.py, persistence.py, #169).
#   + histories_key: _scrub_key's per-history tuple in one call (history.py, #141's redraw regression, R090);
#   History.goto reads an exact History's, Entry's and MeshState's own fields directly (no new name, R091).
#   + camrig_similarity_error: _bone_scale's last factor (bl/camrig.py, #144 review).
#   - NewerFormatError: the engine's own class, which nothing raised; the readers raise persist.py's (#144 review).
#   history_setup and packer_setup can be called again: they replace the modules they hold, as registry_setup does,
#   so History and Packer follow a fresh import of the add-on (#144 review).
# API 24 (one bump for #141's last two points, merge E): + multires_stops: where a jump stops past the last Multires
#   step it crosses (bl/runtime.py's _multires_stops, D221, #141 owner point 7).
#   + scrub_fields: scrub_info's object-mode (cursor, len(entries), morph_target) in one call (history.py, #141's
#   object-mode redraws, R092); Registry.history_for, scrub_x_from_pos and scrub_morph_x read exact dicts, str, int
#   and float directly (no new name, R092).
# API 25 (decision 3, #283: never drop history): - enforce_caps, CapsMemo: no step cap, nothing dropped past the
#   memory limit; enforce(histories, settings, packer, stats) only packs (enforce_tiers) and sets stats["total"] and
#   stats["over_limit"], its memo, changed and on_caps arguments and its list of drops gone. In the same bump, no name
#   changed: the engine's split (#203), step encoding 5 and index format 6 (#175).


class EngineMissing(ImportError):
    """The Rust engine (hindsight_native, API 12) is missing, broken or the wrong version."""


def _load():
    # only an extension gets its engine from the wheels folder (#396); a source checkout runs the engine it is given
    if __name__.startswith("bl_ext."):
        try:
            enginebuild.check()
        except ImportError as e:
            raise EngineMissing(str(e)) from e
    build = None if enginebuild.NAME in sys.modules else enginebuild.on_disk()
    try:
        import hindsight_native as m
    except Exception as e:          # ImportError, or a broken binary (OSError and the like)
        raise EngineMissing(
            f"Hindsight needs its Rust engine and could not load it ({type(e).__name__}: {e}). "
            "Reinstall the add-on, and check that a wheel for this platform is in its wheels folder.") from e
    api = getattr(m, "API", None)
    if api != API:
        raise EngineMissing(
            f"Hindsight needs hindsight_native API {API}, found API {api} ({getattr(m, '__file__', '?')}). "
            "Reinstall the add-on.")
    if build is not None:
        m.hindsight_build = build           # what is loaded, for the add-on version after an update in this session
    return m


ENGINE = _load()
crc32 = ENGINE.crc32        # zlib.crc32 (same values, any buffer, an optional start value), about 10x faster
