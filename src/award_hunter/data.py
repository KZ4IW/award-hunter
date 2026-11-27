"""Lookup data: callsign -> US state (FCC ULS), LoTW last upload (ARRL), DXCC (cty.dat).

Downloads go to the cache directory and are refreshed weekly; a failed refresh keeps the old file.
"""
import email.utils
import io
import os
import re
import time
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone

from . import __version__

UA = f"award-hunter/{__version__} (+https://kz4iw.link/award-hunter/)"


# ---------------------------------------------------------------- FCC ULS
def parse_uls(zf):
    """Yield (call, state) for active licenses from an opened l_amat.zip (HD.dat + EN.dat)."""
    active = set()
    with zf.open("HD.dat") as fh:
        for raw in io.TextIOWrapper(fh, encoding="latin-1", newline=""):
            f = raw.split("|")
            if len(f) > 5 and f[0] == "HD" and f[5] == "A":
                active.add(f[1])
    seen = set()
    with zf.open("EN.dat") as fh:
        for raw in io.TextIOWrapper(fh, encoding="latin-1", newline=""):
            f = raw.rstrip("\r\n").split("|")
            if len(f) < 18 or f[0] != "EN" or f[1] not in active:
                continue
            call, st = f[4].strip().upper(), f[17].strip().upper()
            if call and len(st) == 2 and call not in seen:
                seen.add(call)
                yield call, st


def build_states_tsv(zip_path, out_path):
    n = 0
    tmp = out_path + ".tmp"
    with zipfile.ZipFile(zip_path) as zf, open(tmp, "w") as out:
        for call, st in parse_uls(zf):
            out.write(f"{call}\t{st}\n")
            n += 1
    if n < 1000:
        os.unlink(tmp)
        raise ValueError(f"only {n} licenses parsed from {zip_path}; not replacing the old table")
    os.replace(tmp, out_path)
    return n


def load_states(path):
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                call, _, st = line.rstrip("\n").partition("\t")
                if st:
                    out[call] = st
    except OSError:
        pass
    return out


# ---------------------------------------------------------------- LoTW
def load_lotw(path):
    """{call: 'YYYY-MM-DD'} of last LoTW upload."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                c, _, rest = line.partition(",")
                if rest[:4].isdigit():
                    out[c.strip().upper()] = rest[:10]
    except OSError:
        pass
    return out


def lotw_cutoff(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- cty.dat (DXCC)
WAE_PARENT = {"*4U1V": "OE", "*GM/s": "GM", "*IG9": "I", "*IT9": "I", "*JW/b": "JW", "*TA1": "TA"}
_ALIAS_TAIL = re.compile(r"[\(\[<{~].*$")
_CQZ = re.compile(r"\((\d+)\)")


class Cty:
    """WSJT-X cty.dat: call -> DXCC entity name and CQ zone (prefix overrides like (4) honored)."""

    def __init__(self):
        self.exact, self.prefix, self.entities = {}, {}, set()
        self.zone = {}             # prefix or "=" + exact call -> CQ zone

    @classmethod
    def load(cls, path):
        c = cls()
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            return c
        names, zones, wae = {}, {}, []
        for block in text.split(";"):
            block = block.strip()
            if not block:
                continue
            head, _, aliases = block.partition("\n") if block.count(":") >= 8 else ("", "", "")
            parts = head.split(":")
            if len(parts) < 8:
                continue
            name = parts[0].strip()
            primary = parts[7].strip()
            try:
                cqz = int(parts[1])
            except ValueError:
                cqz = 0
            if primary.startswith("*"):      # WAE/CQ-only entity: not DXCC, counts as its parent
                parent = WAE_PARENT.get(primary)
                if parent:
                    wae.append((parent, cqz, aliases))
                continue
            c.entities.add(name)
            names[primary], zones[primary] = name, cqz
            c.prefix.setdefault(primary, name)
            c.zone.setdefault(primary, cqz)
            c._aliases(name, cqz, aliases)
        for parent, cqz, aliases in wae:
            if parent in names:
                c._aliases(names[parent], cqz, aliases)
        return c

    def _aliases(self, name, cqz, aliases):
        for a in re.split(r"[,\s]+", aliases):
            a = a.strip()
            m = _CQZ.search(a)
            z = int(m.group(1)) if m else cqz
            a = _ALIAS_TAIL.sub("", a)
            if not a:
                continue
            if a.startswith("="):
                self.exact[a[1:]] = name
                self.zone["=" + a[1:]] = z
            else:
                self.prefix[a] = name
                self.zone[a] = z

    def _resolve(self, call):
        """The cty.dat key that matches: '=CALL' for an exact entry, else the longest prefix."""
        call = call.strip("<>").upper()
        if call in self.exact:
            return "=" + call
        parts = call.split("/")
        if len(parts) > 1:
            short = [p for p in parts if p not in ("P", "M", "MM", "AM", "QRP", "R", "A") and not p.isdigit()]
            call = min(short, key=len) if short else parts[0]
        for n in range(len(call), 0, -1):
            k = call[:n]
            if k in self.prefix:
                # KG4 + two letters is Guantanamo Bay; KG4 + one or three letters is an ordinary US call
                if k == "KG4" and not re.fullmatch(r"KG4[A-Z]{2}", call) and "K" in self.prefix:
                    return "K"
                return k
        return None

    def lookup(self, call):
        k = self._resolve(call)
        if not k:
            return None
        return self.exact[k[1:]] if k.startswith("=") else self.prefix[k]

    def cq_zone(self, call):
        k = self._resolve(call)
        return self.zone.get(k, 0) if k else 0


# ---------------------------------------------------------------- downloads
def download(url, dest, timeout=300):
    """Fetch url to dest if newer (If-Modified-Since). Returns True if the file changed."""
    headers = {"User-Agent": UA}
    if os.path.exists(dest):
        headers["If-Modified-Since"] = email.utils.formatdate(os.path.getmtime(dest), usegmt=True)
    req = urllib.request.Request(url, headers=headers)
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 304:
            os.utime(dest)
            return False
        raise
    tmp = dest + ".part"
    with resp, open(tmp, "wb") as out:
        while chunk := resp.read(1 << 16):
            out.write(chunk)
    os.replace(tmp, dest)
    return True


def age_days(path):
    try:
        return (time.time() - os.path.getmtime(path)) / 86400
    except OSError:
        return None
