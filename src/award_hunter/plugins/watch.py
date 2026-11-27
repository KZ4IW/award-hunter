"""Watch list: callsigns you always want highlighted (friends, club members, rare stations)."""
import os
import time

from . import Award, Need
from ..callsign import split_call


def _read_file(path):
    try:
        with open(path) as fh:
            return [l.split("#")[0].strip().upper() for l in fh if l.split("#")[0].strip()]
    except OSError:
        return []


class Watch(Award):
    key = "watch"
    title = "Watch list"
    priority = 100

    def __init__(self, cfg):
        super().__init__(cfg)
        self.file = os.path.expanduser(cfg.get("file", "") or "")
        self.store = None
        self.calls = set()
        self._mtime = None
        self._checked = 0.0

    # The list lives in state.json, or in a plain one-call-per-line file when `file` is set
    # (so another tool, e.g. a command-line helper, can edit the same list).
    def _load(self):
        if self.file:
            try:
                mt = os.path.getmtime(self.file)
            except OSError:
                mt = 0
            if mt != self._mtime:
                self._mtime = mt
                self.calls = set(_read_file(self.file))
        elif self.store is not None:
            self.calls = set(self.store.section("watch").get("calls", []))

    def _save(self, calls):
        if self.file:
            os.makedirs(os.path.dirname(self.file) or ".", exist_ok=True)
            tmp = self.file + ".tmp"
            with open(tmp, "w") as fh:
                fh.write("".join(c + "\n" for c in sorted(calls)))
            os.replace(tmp, self.file)
            self._mtime = None
        else:
            self.store.section("watch")["calls"] = sorted(calls)
            self.store.save()
        self._load()

    def reload(self, ctx):
        self.store = ctx.store
        self._load()

    def classify(self, st):
        now = time.monotonic()
        if self.file and now - self._checked > 10:          # pick up edits made by other tools
            self._checked = now
            self._load()
        if st.call in self.calls or st.base in self.calls:
            return Need(self.priority, self.key, st.call, "watch list", color="watch")
        return None

    def action(self, name, payload, ctx):
        self.store = ctx.store
        self._load()
        calls = set(self.calls)
        if name == "add":
            new = []
            for tok in str(payload.get("calls", "")).upper().replace(",", " ").split():
                if not split_call(tok):
                    raise ValueError(f"{tok!r} doesn't look like a callsign")
                new.append(tok.strip("<>"))
            if not new:
                raise ValueError("enter one or more callsigns")
            calls |= set(new)
            self._save(calls)
            return {"ok": True, "message": "Watching " + " ".join(new)}
        if name == "remove":
            c = str(payload.get("call", "")).upper()
            if c not in calls:
                raise ValueError(f"{c} is not on the list")
            calls.discard(c)
            self._save(calls)
            return {"ok": True, "message": f"Removed {c}"}
        raise ValueError(f"unknown action {name!r}")

    def panel(self):
        return {"title": self.title, "kind": "watch", "items": sorted(self.calls),
                "shared_file": self.file or None}

