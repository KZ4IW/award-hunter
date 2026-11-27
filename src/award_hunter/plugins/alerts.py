"""Alert calls: the callsigns you get push alerts for, highlighted dark red ahead of everything.

Reads a shell-style env file with a CALLS="..." line (for example the list a call-alert / ntfy
script uses), re-read whenever it changes. Calls listed in any `exclude_files` (one call per
line, first column; e.g. temporary auto-added spots) are left out, so only the hand-picked
calls light up.
"""
import os
import re
import time

from . import Award, Need

CALLS_RE = re.compile(r'^\s*CALLS\s*=\s*["\']?([^"\'\n]*)', re.M)


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0


def _first_column(path):
    try:
        with open(path) as fh:
            return {l.split()[0].upper() for l in fh if l.strip() and not l.lstrip().startswith("#")}
    except OSError:
        return set()


class AlertCalls(Award):
    key = "alerts"
    title = "Alert calls"
    priority = 110

    def __init__(self, cfg):
        super().__init__(cfg)
        self.file = os.path.expanduser(cfg.get("file", "") or "")
        self.excludes = [os.path.expanduser(p) for p in cfg.get("exclude_files", []) or []]
        self.calls = set()
        self._sig = None
        self._checked = 0.0

    def _load(self):
        sig = tuple(_mtime(p) for p in [self.file, *self.excludes])
        if sig == self._sig:
            return
        self._sig = sig
        calls = set()
        try:
            with open(self.file) as fh:
                m = CALLS_RE.search(fh.read())
            if m:
                calls = {c.upper().strip("<>") for c in m.group(1).split()}
        except OSError:
            pass
        for p in self.excludes:
            calls -= _first_column(p)
        self.calls = calls

    def reload(self, ctx):
        if self.file:
            self._load()

    def classify(self, st):
        if not self.file:
            return None
        now = time.monotonic()
        if now - self._checked > 10:
            self._checked = now
            self._load()
        if st.call in self.calls or st.base in self.calls:
            return Need(self.priority, self.key, st.call, "alert call", color="alert")
        return None

    def panel(self):
        return {"title": self.title, "kind": "alerts", "items": sorted(self.calls),
                "file": self.file or None}
