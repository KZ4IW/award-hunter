"""LoTW confirmations: one import feeds every award (DXCC, WAS, WAZ, WPX, VUCC).

Accepts LoTW's "Download Report" (Your QSOs -> Download Report, with QSL details) or a QRZ logbook
ADIF download. Only LoTW confirmations count: QSL_RCVD=Y in a LoTW report, LOTW_QSL_RCVD=Y elsewhere.
Each confirmed QSO is reduced to the fields the awards need and kept in a small JSON file.
"""
import json
import os
import re
import time

from . import adif
from .callsign import STATE_CQZ, STATES, base_call, is_us, wpx_prefix

US_ENTITIES = {"United States", "Alaska", "Hawaii"}
ENTITY_STATE = {"Alaska": "AK", "Hawaii": "HI"}


def _key(r):
    return (r["call"], r["band"], r.get("mode", ""), r.get("date", ""), r.get("time", "")[:4])


def reduce_record(f, cty, states):
    """ADIF fields of one confirmed QSO -> {call, band, mode, date, time, entity, state, cqz, grid, pfx}."""
    call = f["call"].upper()
    entity = cty.lookup(call) if cty else None
    state = ""
    if entity in US_ENTITIES:
        state = ENTITY_STATE.get(entity) or f.get("state", "").upper()
        if state not in STATES:
            b = base_call(call)
            state = states.get(b, "") if is_us(b) else ""
        if state not in STATES:
            state = ""
    try:
        cqz = int(f.get("cqz") or 0)
    except ValueError:
        cqz = 0
    if not 1 <= cqz <= 40:
        cqz = STATE_CQZ.get(state) or (cty.cq_zone(call) if cty else 0)
    grid = f.get("gridsquare", "")[:4].upper()
    if not re.fullmatch(r"[A-R]{2}[0-9]{2}", grid):
        grid = ""
    pfx = f.get("pfx", "").upper() or wpx_prefix(call) or ""
    return {"call": call, "band": f.get("band", "").lower(), "mode": f.get("mode", "").upper(),
            "date": f.get("qso_date", ""), "time": f.get("time_on", ""), "entity": entity or "",
            "state": state, "cqz": cqz, "grid": grid, "pfx": pfx}


def parse_confirmed(text, cty, states):
    """Confirmed QSOs in an ADIF download, reduced. Returns (records, number of QSOs read)."""
    lotw_report = bool(re.search(r"Logbook of the World|PROGRAMID:\d+>LoTW", text[:2000], re.I))
    out, n = [], 0
    for f in adif.parse(text):
        if not f.get("call"):
            continue
        n += 1
        ok = f.get("lotw_qsl_rcvd", "").upper() in ("Y", "V") or \
            (lotw_report and f.get("qsl_rcvd", "").upper() in ("Y", "V"))
        if ok and f.get("band"):
            out.append(reduce_record(f, cty, states))
    return out, n


class Confirmations:
    def __init__(self, path):
        self.path = path
        self.records, self.meta = [], {}
        self.load()

    def load(self):
        try:
            with open(self.path) as fh:
                d = json.load(fh)
            self.records, self.meta = d.get("records", []), d.get("meta", {})
        except (OSError, ValueError):
            self.records, self.meta = [], {}

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump({"meta": self.meta, "records": self.records}, fh, separators=(",", ":"))
        os.replace(tmp, self.path)

    def add(self, records, source, replace=False):
        """Merge (or replace with) newly imported confirmations. Returns how many were new."""
        have = {} if replace else {_key(r): r for r in self.records}
        before = len(have)
        for r in records:
            have[_key(r)] = r
        self.records = list(have.values())
        self.meta = {"imported": time.strftime("%Y-%m-%d %H:%M"), "source": source[:80]}
        self.save()
        return len(self.records) - before

    def status(self):
        return {"records": len(self.records), **self.meta}
