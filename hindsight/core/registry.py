"""Registry of all histories in the open file (pure Python)."""
from __future__ import annotations

import uuid

from .history import History


def new_uid() -> str:
    return uuid.uuid4().hex[:16]


class Registry:
    def __init__(self):
        self.histories: dict = {}      # history uid -> History
        self.by_object: dict = {}      # object uid -> history uid
        self.next_seq: int = 1
        self.use_global: bool = False
        self.preserve_modes: bool = True
        self.disabled: set = set()     # object uids with "Reset and Turn Off" applied
        self.everything: set = set()   # datablock uids with "Record everything" on (data adapters)
        self.file_default = False      # everything was switched on by default at load, untouched since (#10)
        self.everything_chosen = False  # Record everything was switched on or off here: no default (#61)
        self.unnamed_on = None          # #104, crash journal: on/off for objects whose ids the crash lost
        self.named_off: set = set()     # #104, crash journal: ids it switched off last
        self.load_report = None        # set by persist.registry_from_bytes
        self.files: dict = {}          # token -> the path it stands for (bl/paths.py)
        self.whole_paths = False       # read from a file from before #1067: its steps hold whole paths
        self.files_out: dict = {}      # the same, cleaned, as the .blend gets it
        self.saved: dict = {}          # uid -> {"mesh": fingerprint, "values": [[adapter, path, value]]}
                                       # as last saved (D46: changes made without Hindsight)
        self.unnoted: dict = {}        # uid read from a file without a note of it -> is the file from before
                                       # `saved` existed (before beta 2), so that this says nothing?
        self.parts: dict = {}          # history uid -> its step parts as last saved or read (persist._Part, #65)

    def new_seq(self) -> int:
        s = self.next_seq
        self.next_seq += 1
        return s

    def history_for(self, obj_uid: str):
        hid = self.by_object.get(obj_uid)
        return self.histories.get(hid) if hid else None

    def create(self, obj_uid: str) -> History:
        h = self.history_for(obj_uid)
        if h is not None:
            return h
        h = History(new_uid(), [obj_uid])
        self.histories[h.uid] = h
        self.by_object[obj_uid] = h.uid
        return h

    def attach(self, obj_uid: str, h: History) -> None:
        """Make obj_uid share history h (join / merged timelines)."""
        self.by_object[obj_uid] = h.uid
        if obj_uid not in h.members:
            h.members.append(obj_uid)
        self.histories[h.uid] = h

    def remove_object(self, obj_uid: str) -> None:
        hid = self.by_object.pop(obj_uid, None)
        if hid is None:
            return
        h = self.histories.get(hid)
        if h is None:
            return
        if obj_uid in h.members:
            h.members.remove(obj_uid)
        if not h.members:
            self.histories.pop(hid, None)

    def all(self) -> list:
        return list(self.histories.values())

    def clear(self) -> None:
        self.__init__()
