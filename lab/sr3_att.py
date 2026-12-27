"""sr2_att.py run SCENES ACTS [WHENS]    comma lists; both trees, one process for a scene and an act; one line a moment, the base beside it
sr2_att.py one TREE SCENE ACT WHENS   (the child)"""
import json, os, re, subprocess, sys
OUT = os.environ["HS_OUT"]
WHEN = ("b", "bs", "a0", "a0s", "a5", "m")       # right before a jump (told / a script, untold), 0.0 s after (told / untold), 0.5 s after, in the middle at rest
V = "%s" % os.path.basename(os.path.dirname(os.path.dirname(sys.executable)))


def child(tree, *a):
    e = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=os.environ[tree] + os.pathsep + os.environ["HS_ENG"])
    try: r = subprocess.run([sys.executable, __file__, "one", os.environ[tree], *a], env=e, capture_output=True, text=True, errors="replace", timeout=400)
    except subprocess.TimeoutExpired: return {}, "TIMEOUT"
    open(os.path.join(OUT, "-".join([V, tree, *a[:2]]) + ".txt"), "w", encoding="utf8").write(r.stdout + r.stderr)
    rows = {x.split()[1]: x.split(None, 2)[2] for x in r.stdout.splitlines() if x.startswith("ROW ")}
    err = [x for x in r.stdout.splitlines() + r.stderr.splitlines() if x.startswith("ERR ")]
    return rows, "" if len(rows) == len(a[2].split(",")) and not err else "rc %s %s" % (r.returncode, (err or r.stderr.strip().splitlines() or [""])[-1][:300])


if sys.argv[1] == "run":
    tot = {t: [0, 0, 0] for t in ("HS_W", "HS_BASE")}
    def short(x, act):          # good: exactly its own step, with what the act left, there and back (round 0), after save and reopen with an operator at each place (round 1)
        if x is None: return "NONE"
        x = json.loads(x); want = 0 if act == "nothing" or act.startswith("undo") else 1
        r0 = len(x["came"]) == want and x["per"][:2] == [0, 0] and not [n for n in x["notes"] if not n.startswith(("FIRST round 1", "END 1", "PLACE"))]
        good = r0 and x["per"][2:] == [0, 0] and not (x["chg"] or x["wrong"] or x["notes"])
        return "%s%s came%d went%d r0 %d/%d r1 %d/%d c%d w%d%s" % ("K" if good else "k" if r0 else "L", " SAME" if x["same"] else "", len(x["came"]), x["went"], *x["per"], x["chg"], x["wrong"], (" SCENE" if x["scene"] else "") + (" waits%d" % len(x["miss"]) if x.get("miss") else ""))
    for sc in sys.argv[2].split(","):
        for act in sys.argv[3].split(","):
            whens = sys.argv[4] if len(sys.argv) > 4 else ",".join(WHEN)
            got = {t: child(t, sc, act, whens) for t in tot}
            for t in tot:
                if got[t][1]: print("BAD", V, t, sc, act, got[t][1], flush=True)
            rows = {}
            for w in whens.split(","):
                r = {t: short(got[t][0].get(w), act) for t in tot}
                for t in tot: tot[t][0] += r[t][0] == "K"; tot[t][1] += r[t][0] in "Kk"; tot[t][2] += 1
                rows.setdefault((r["HS_W"], r["HS_BASE"]), []).append(w)
                for t in tot: print("NOTE", V, t, sc, act, w, got[t][0].get(w), flush=True)
            for (a, b), w in rows.items(): print("SUM", V[3:], sc, act, "+".join(w), "|", a, "| base", b, flush=True)
    print("TOTAL", V, "kept in both rounds, in round 0, of", tot)
    sys.exit()

TREE, SCENE, ACT, WHENS = sys.argv[2:6]
os.environ["BROWSER"] = "cmd /c rem %s"
sys.path[:0] = [TREE]
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
import tests.test_bl_evening_rest as E
import tests.test_bl_steps_stay as Y
import hindsight
from hindsight.bl import adapters, datarec, idmap, prefs, runtime
assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(TREE)), hindsight.__file__
print("TREE", hindsight.__file__, bpy.app.version_string)
D, C, O = bpy.data, bpy.context, bpy.ops
G = lambda n: D.node_groups[n]
mat = lambda n="Paint": D.materials[n].node_tree
node = lambda nt, g: next(n for n in nt.nodes if getattr(n, "node_tree", None) and n.node_tree.name == g)
count = lambda: len(runtime._groups(runtime._visible_uids()))
which = lambda: {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}
labels = lambda x: sorted(str(e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries if (h.uid, e.seq) in x)


def pv():
    for c in () if os.environ.get("NOPV") else ("materials", "worlds", "images"):
        for i in getattr(D, c): i.preview_ensure()


def look(): pv(); E.look()
def act(f): pv(); E.act(f); pv(); O.ed.undo_push(message="act")
def goto(k): runtime.global_goto(C, min(k, count())); look()


def group(name):
    g = D.node_groups.new(name, "ShaderNodeTree"); g.nodes.new("ShaderNodeValue").name = "Value"; return g
def put(nt, g): nt.nodes.new("ShaderNodeGroup").node_tree = g
def key(name, v, frame):
    out = G(name).nodes["Value"].outputs[0]; out.default_value = v; out.keyframe_insert("default_value", frame=frame)


LAB = {}
def gone(x): return ()
def bags(nt):
    ad = nt.animation_data; a = ad and ad.action
    if not a: return []
    return [a] if not hasattr(a, "layers") or not len(a.slots) else [b for l in a.layers for s in l.strips for b in s.channelbags if b.slot == ad.action_slot]
curves = lambda nt: [f for b in bags(nt) for f in b.fcurves]


def num(g):
    keyed = {f.data_path: [f.mute] + [[round(x, 3) for x in p.co] for p in f.keyframe_points] for f in curves(g)}
    return [[n.name, keyed.get('nodes["%s"].outputs[0].default_value' % n.name) or round(n.outputs[0].default_value, 3)] if n.bl_idname == "ShaderNodeValue" else
            [n.name, n.node_tree and [n.node_tree.name, num(n.node_tree)]] for n in sorted(g.nodes, key=lambda n: n.name) if n.bl_idname in ("ShaderNodeValue", "ShaderNodeGroup")]


def snap():
    r = {m.name: num(m.node_tree) for m in D.materials if m.node_tree}
    r["Idle"] = num(G("Idle")) if "Idle" in D.node_groups else None
    r["at"] = [round(x, 3) for x in D.objects["O"].location]
    return json.loads(json.dumps(r))


def own(g):
    ad = G(g).animation_data; s = getattr(ad, "action_slot", None); ad.action = ad.action.copy()
    if s and ad.action_slot is None: ad.action_slot = ad.action.slots[0]
def cp(a, b): c = G(a).copy(); c.name = b; return c
def idleshare():
    ad, o = G("Idle").animation_data, G("Grp").animation_data; ad.action = o.action
    if hasattr(o, "action_slot"): ad.action_slot = o.action_slot
def detail(x):
    out = []
    for h in runtime.reg().histories.values():
        for i, e in enumerate(h.entries):
            if (h.uid, e.seq) in x:
                for r in (e.step or h.step(i)).records:
                    ch = getattr(r, "changes", None)
                    out += ["%s %s %s" % (r.adapter, k, str(v)[:260]) for k, v in ch.items()][:3] if hasattr(ch, "items") else [r.adapter]
    return out[:6]
def move(): D.objects["O"].location[1] += 1
def assign(): ad = G("Copy").animation_data or G("Copy").animation_data_create(); o = G("Grp").animation_data; ad.action = o.action; hasattr(o, "action_slot") and setattr(ad, "action_slot", o.action_slot)
def idle(): c = cp("Grp", "Idle"); c.use_fake_user = True; own("Idle"); c.nodes.new("ShaderNodeValue").name = "V2"
def plain(): put(mat(), group("Plain"))
def val(g, v, n="Value"): (G(g) if isinstance(g, str) else g).nodes[n].outputs[0].default_value = v


LIB = os.path.join(OUT, "lib-%s-%s-%s-%s.blend" % (V, os.path.basename(TREE), SCENE, ACT))
def library():
    c = cp("Copy", "Lib"); D.libraries.write(LIB, {c, G("Copy")}, fake_user=True); D.node_groups.remove(c)
def load(name, link):
    with D.libraries.load(LIB, link=link) as (_a, b): b.node_groups = [name]
    return b.node_groups[0]
def reopen(p): O.wm.save_as_mainfile(filepath=p); O.wm.open_mainfile(filepath=p); prefs.FORCE["record_scope"] = "EVERYTHING"; look()


# the scene, a letter a step; "-" is the lowest place; "." is the middle, where the slider goes for the acts after a jump
STEPS = {
 "S": lambda: setattr(cp("Grp", "Idle"), "use_fake_user", True),
 "k": lambda: key("Grp", 0.0, 1), "c": lambda: put(mat(), cp("Grp", "Copy")), "o": lambda: own("Copy"), "m": move,
 "K": lambda: key("Copy", .7, 15), "G": lambda: key("Grp", .4, 12), "i": idle, "I": lambda: key("Idle", .2, 3), "v": lambda: val("Idle", .3, "V2"),
 "p": plain, "P": lambda: val("Plain", .6), "X": lambda: setattr(node(mat(), "Lib"), "node_tree", None), "D": lambda: D.node_groups.remove(G("Copy")), "f": lambda: setattr(G("Grp"), "use_fake_user", True), "x": lambda: mat().nodes.remove(node(mat(), "Grp")),
}
waiting = lambda: next(n for n in mat().nodes if n.bl_idname == "ShaderNodeGroup" and n.node_tree is None)
ACTS = {
 "nothing": lambda: None, "moved": lambda: D.objects["O"].location.__setitem__(0, 5),
 "keytyped": lambda: key("Copy", .55, 7), "keyorig": lambda: key("Grp", .35, 8), "keymoved": lambda: setattr(curves(G("Copy"))[0].keyframe_points[0], "co", (1, .45)),
 "delkey": lambda: G("Copy").nodes["Value"].outputs[0].keyframe_delete("default_value", frame=1),
 "clearkeys": lambda: G("Grp").animation_data_clear(), "clearcopy": lambda: G("Copy").animation_data_clear(),
 "delcurve": lambda: bags(G("Copy"))[0].fcurves.remove(curves(G("Copy"))[0]), "mute": lambda: setattr(curves(G("Copy"))[0], "mute", True),
 "single": lambda: own("Copy"), "assign": assign,
 "xnode": lambda: setattr(node(mat(), "Copy"), "node_tree", None), "setother": lambda: setattr(node(mat(), "Copy"), "node_tree", G("Grp")),
 "delgroup": lambda: D.node_groups.remove(G("Copy")), "delorig": lambda: D.node_groups.remove(G("Grp")),
 "undokey": lambda: O.ed.undo(), "undox": lambda: O.ed.undo(), "undodel": lambda: O.ed.undo(),
 "xlib": lambda: setattr(node(mat(), "Lib"), "node_tree", None), "vallib": lambda: val(mat(), .77, "Mine"),
 "setwait": lambda: setattr(waiting(), "node_tree", G("Grp")), "delwait": lambda: mat().nodes.remove(waiting()), "newgrp": lambda: put(mat(), group("New")),
 "append": lambda: put(mat(), load("Copy", False)),
 "idleval": lambda: val("Idle", .77, "V2"), "idlekey": lambda: key("Idle", .66, 7),
 "idlenum": lambda: val("Idle", .77), "idleclear": lambda: G("Idle").animation_data_clear(), "idleown": lambda: own("Idle"), "idleshare": idleshare,
 "orignum": lambda: val("Grp", .77),
}
UNDOES = {"undokey": "keytyped", "undox": "xnode", "undodel": "delgroup"}


def start():
    E.seeded(-1031); H.fresh(); E.seeded(31)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    O.mesh.primitive_cube_add(); C.object.name = "O"
    m = D.materials.new("Paint"); m.use_nodes = True; C.object.data.materials.append(m)
    put(m.node_tree, group("Grp"))
    if "L" in SCENE: m.node_tree.nodes.new("ShaderNodeValue").name = "Mine"
    L.track_all(); datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    look(); pv(); O.ed.undo_push(message="start")


def one(when):
    start(); low, bad = None, []
    for s in SCENE:
        if s == ".": mid = count(); continue
        if s == "-": low = count(); continue         # (the lowest place of the there and back: not before the copy)
        if s == "R": reopen(LIB + ".x.blend"); O.ed.undo_push(message="open"); continue
        if s == "L":
            library(); act(lambda: put(mat(), load("Lib", True))); os.remove(LIB); reopen(LIB + ".x.blend"); O.ed.undo_push(message="open"); continue
        a, n = which(), count(); act(STEPS[s])
        if count() - n != 1 or not which() >= a: bad.append((s, n, count()))
        low = low or count()
    if ACT == "append": library()
    if when[0] == "b" and ACT in UNDOES: act(ACTS[UNDOES[ACT]])
    notes0 = []
    if when[0] not in "bdh": runtime.goto(C, mid)
    if when == "a5":
        for _ in (0, 1): E.CLOCK[0] += .25; runtime._tick_once(); datarec.tick()
    if when == "m": look()
    if when[0] != "b" and ACT in UNDOES: act(ACTS[UNDOES[ACT]])
    was, there = which(), snap(); miss = sorted("%s>%s" % (k[-20:], str(v)[:40]) for d in adapters.MISSING_REFS.values() for k, v in d.items())
    if when == "d": cmpd = []; runtime.goto(C, mid, final=False, compared=cmpd); there = snap()
    if when == "h":
        ran = []
        def hand(*_a):
            if not ran: ran.append(1); ACTS[ACT]()
        bpy.app.handlers.depsgraph_update_post.append(hand); runtime.goto(C, mid); bpy.app.handlers.depsgraph_update_post.remove(hand)
        ran or notes0.append("NOHANDLER")
    else: ACTS[ACT]()
    want = snap()
    if when == "d":
        runtime.goto(C, low, final=False, compared=cmpd); runtime.goto(C, mid, final=True, compared=cmpd); runtime.push_drag(C)
    if when[-1] not in "sdh": C.view_layer.update()
    if when in ("a0", "a5", "m"): datarec.finish_operation("act")
    if when == "b": runtime.goto(C, low)
    if when == "bs": runtime.goto(C, mid)
    look()
    came, went = which() - was, was - which(); names = labels(came)
    n = count(); goto(n)
    steps, cont, notes = which(), Y.contents(), notes0
    made, cut, chg, seen, wrong, per = set(), set(), set(), {}, [], []
    diff = lambda a, b: "; ".join("%s want %s got %s" % (k, str(a.get(k))[:150], str(b.get(k))[:150]) for k in a if a[k] != b.get(k))
    same = there == want        # (the act changed nothing to see: the end is what it was, not what is here)
    if not same and (d := diff(want, snap())): notes.append("AT ONCE " + d)
    for r in (0, 1):
        if r: reopen(LIB + ".y.blend")
        for k in (*range(n, low - 1, -1), *range(low, n + 1), low, n):
            goto(k)
            if r: datarec.finish_operation("Change")
            look(); now = which()
            if now != steps and not (made or cut): notes.append("FIRST round %d at %d came %s went %d" % (r, k, labels(now - steps), len(steps - now)) + " HOLDS " + " ;; ".join(detail(now - steps)) + " CUT " + str(labels(gone(steps - now))))
            made |= now - steps; cut |= steps - now
            if not (made or cut) and seen.setdefault(k, snap()) != snap(): wrong.append((r, k)); len(wrong) > 1 or notes.append("PLACE %d %s" % (k, diff(seen[k], snap())))
            c = Y.contents(); chg |= {x for x in c if x in cont and c[x] != cont[x]}
        per += [len(made), len(cut)]
        if not same and not (made or cut) and (d := diff(want, snap())): notes.append("END %d %s" % (r, d))
    if len(came) == 1 and n - 1 in seen and seen[n - 1] != there: notes.append("BEFORE " + diff(there, seen[n - 1]))
    print("ROW", when, json.dumps(dict(same=same, came=names, went=len(went), of=len(was), per=per, chg=len(chg), wrong=len(wrong), notes=notes, scene=bad, miss=miss)), flush=True)


import traceback
for w in WHENS.split(","):
    try: one(w)
    except Exception: print("ERR", w, traceback.format_exc().strip().replace("\n", " ~ ")[-600:], flush=True)
sys.stdout.flush(); os._exit(0)
