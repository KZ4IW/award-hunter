"""LoTW-style awards that count "units" overall and per band: DXCC, WAS, WAZ, WPX, VUCC.

With LoTW confirmations imported (the "LoTW confirmations" card), a unit is needed until it's
confirmed on LoTW. In "both" mode a unit confirmed on other bands but not on the current band is a
needed band slot. Without confirmations, a unit is needed until it's in your log (overall only).
A call you've already logged on the current band is never highlighted again on that band.
VUCC is per band only (6 m and up): a grid is needed on a band until it's confirmed there.
"""
import json
import os
import time

from . import Award, Need
from ..callsign import BAND_ORDER, STATE_CQZ, STATES, base_call, is_us, wpx_prefix

MODES = ("both", "entity", "off")


def band_sort(b):
    return BAND_ORDER.index(b) if b in BAND_ORDER else 99


class SlotAward(Award):
    unit = "entity"                 # word for one unit in messages
    units = "entities"
    priority = 50
    slot_priority = 30
    per_band_only = False           # VUCC
    bands = None                    # set of bands this award applies to (None = all)

    def __init__(self, cfg):
        super().__init__(cfg)
        self.store = None
        self.cty = None
        self.states = {}
        self.confirmed = None       # set of units, or None when nothing is imported
        self.slots = {}             # band -> set of units confirmed there
        self.worked = set()
        self.worked_slots = {}      # band -> units in the log (fallback)
        self.worked_band = set()    # (base call, band) in the log
        self.mode_file = os.path.expanduser(cfg.get("mode_file", "") or "")
        self.mode = "both"
        self._mode_sig = None
        self._checked = 0.0
        self.meta = {}

    # ------------------------------------------------------------ to override
    def unit_of_station(self, st):
        raise NotImplementedError

    def unit_of_confirmed(self, r):
        raise NotImplementedError

    def unit_of_log(self, rec):
        raise NotImplementedError

    def total(self):
        return None

    def label(self, u):
        return f"{self.title} {u}"

    # ------------------------------------------------------------ mode
    def _mode_mtime(self):
        try:
            return os.path.getmtime(self.mode_file) if self.mode_file else 0
        except OSError:
            return 0

    def _load_mode(self):
        m = ""
        if self.mode_file:
            try:
                with open(self.mode_file) as fh:
                    m = fh.read().strip()
            except OSError:
                m = ""
        elif self.store is not None:
            m = self.store.section(self.key).get("mode", "")
        self.mode = m if m in MODES else "both"
        self._mode_sig = self._mode_mtime()

    def _save_mode(self, mode):
        if self.mode_file:
            os.makedirs(os.path.dirname(self.mode_file) or ".", exist_ok=True)
            with open(self.mode_file, "w") as fh:
                fh.write(mode + "\n")
        else:
            self.store.section(self.key)["mode"] = mode
            self.store.save()
        self._load_mode()

    # ------------------------------------------------------------ plugin API
    def reload(self, ctx):
        self.store, self.cty, self.states = ctx.store, ctx.cty, ctx.states or {}
        recs = ctx.confirmed or []
        if recs:
            conf, slots = set(), {}
            for r in recs:
                if self.bands and r["band"] not in self.bands:
                    continue
                u = self.unit_of_confirmed(r)
                if not u:
                    continue
                conf.add(u)
                slots.setdefault(r["band"], set()).add(u)
            self.confirmed, self.slots = conf, slots
        else:
            self.confirmed, self.slots = None, {}
        self.meta = dict(getattr(ctx, "confirmed_meta", None) or {})
        w, ws, wb = set(), {}, set()
        for rec in ctx.adif:
            call = rec.get("call")
            if not call:
                continue
            band = rec.get("band", "").lower()
            if band:
                wb.add((base_call(call), band))
            if self.bands and band not in self.bands:
                continue
            u = self.unit_of_log(rec)
            if u:
                w.add(u)
                if band:
                    ws.setdefault(band, set()).add(u)
        self.worked, self.worked_slots, self.worked_band = w, ws, wb
        self._load_mode()

    def classify(self, st):
        now = time.monotonic()
        if self.mode_file and now - self._checked > 10:
            self._checked = now
            if self._mode_mtime() != self._mode_sig:
                self._load_mode()
        if self.mode == "off":
            return None
        if self.bands is not None and st.band not in self.bands:
            return None
        if st.band and (st.base, st.band) in self.worked_band:
            return None                                       # already logged on this band
        u = self.unit_of_station(st)
        if not u:
            return None
        if self.per_band_only:
            have = (self.slots if self.confirmed is not None else self.worked_slots).get(st.band, ())
            if u not in have:
                return Need(self.priority, self.key, self.label(u), f"{self.unit} {u} new on {st.band}",
                            color="new")
            return None
        have = self.confirmed if self.confirmed is not None else self.worked
        if u not in have:
            why = "not confirmed" if self.confirmed is not None else "new"
            return Need(self.priority, self.key, self.label(u), f"{self.unit} {u} {why}", color="new")
        if self.confirmed is not None and self.mode == "both" and st.band and u not in self.slots.get(st.band, ()):
            return Need(self.slot_priority, self.key, self.label(u), f"{self.unit} {u} not confirmed on {st.band}",
                        color="slot")
        return None

    def on_logged(self, call, grid, band):
        if band:
            self.worked_band.add((base_call(call), band.lower()))

    def action(self, name, payload, ctx):
        self.store = ctx.store
        if name == "mode":
            m = str(payload.get("mode", ""))
            if m not in MODES:
                raise ValueError("mode must be both, entity or off")
            self._save_mode(m)
            return {"ok": True, "message": f"{self.title}: " + {
                "both": f"new {self.units} and new band slots.", "entity": f"new {self.units} only.",
                "off": "highlighting off."}[m]}
        raise ValueError(f"unknown action {name!r}")

    def panel(self):
        src = self.slots if self.confirmed is not None else self.worked_slots
        return {"title": self.title, "kind": "slots", "mode": self.mode, "unit": self.unit, "units": self.units,
                "per_band_only": self.per_band_only, "total": self.total(),
                "worked_count": len(self.worked),
                "confirmed_count": None if self.confirmed is None else len(self.confirmed),
                "bands": [{"band": b, "count": len(src[b])} for b in sorted(src, key=band_sort)],
                "applies_to": sorted(self.bands, key=band_sort) if self.bands else None}


# ---------------------------------------------------------------- the awards
class DXCC(SlotAward):
    key, title, unit, units = "dxcc", "DXCC", "entity", "entities"
    priority, slot_priority = 70, 35

    def __init__(self, cfg):
        super().__init__(cfg)
        # Optional summary file for other tools (the ft8q helper reads entities/slots from it).
        self.conf_file = os.path.expanduser(cfg.get("confirmed_file", "") or "")

    def label(self, u):
        return u

    def unit_of_station(self, st):
        return st.dxcc or None

    def unit_of_confirmed(self, r):
        return r.get("entity") or None

    def unit_of_log(self, rec):
        return self.cty.lookup(rec["call"]) if self.cty else None

    def total(self):
        return len(self.cty.entities) if self.cty else None

    def reload(self, ctx):
        super().reload(ctx)
        if self.conf_file and self.confirmed is not None:
            d = {"imported": self.meta.get("imported"), "source": self.meta.get("source"),
                 "entities": sorted(self.confirmed), "slots": {b: sorted(v) for b, v in sorted(self.slots.items())}}
            try:
                with open(self.conf_file) as fh:
                    same = json.load(fh) == d
            except (OSError, ValueError):
                same = False
            if not same:
                os.makedirs(os.path.dirname(self.conf_file) or ".", exist_ok=True)
                with open(self.conf_file + ".tmp", "w") as fh:
                    json.dump(d, fh, indent=1)
                os.replace(self.conf_file + ".tmp", self.conf_file)


class LotwWAS(SlotAward):
    key, title, unit, units = "lotw_was", "WAS", "state", "states"
    priority, slot_priority = 55, 32

    def label(self, u):
        return u

    def unit_of_station(self, st):
        return st.state if st.state in STATES else None

    def unit_of_confirmed(self, r):
        return r.get("state") if r.get("state") in STATES else None

    def unit_of_log(self, rec):
        b = base_call(rec["call"])
        s = self.states.get(b, "") if is_us(b) else ""
        return s if s in STATES else None

    def total(self):
        return 50

    def needed_states(self):
        if self.mode == "off":
            return set()
        return set(STATES) if self.mode == "both" else set(STATES) - (self.confirmed or self.worked)


class WAZ(SlotAward):
    key, title, unit, units = "waz", "WAZ", "zone", "zones"
    priority, slot_priority = 65, 33

    def label(self, u):
        return f"Zone {u}"

    def unit_of_station(self, st):
        return str(st.cqz) if st.cqz else None

    def unit_of_confirmed(self, r):
        return str(r["cqz"]) if r.get("cqz") else None

    def unit_of_log(self, rec):
        b = base_call(rec["call"])
        s = self.states.get(b, "") if is_us(b) else ""
        z = STATE_CQZ.get(s) or (self.cty.cq_zone(rec["call"]) if self.cty else 0)
        return str(z) if z else None

    def total(self):
        return 40


class WPX(SlotAward):
    key, title, unit, units = "wpx", "WPX", "prefix", "prefixes"
    priority, slot_priority = 45, 30

    def unit_of_station(self, st):
        return st.pfx or None

    def unit_of_confirmed(self, r):
        return r.get("pfx") or None

    def unit_of_log(self, rec):
        return wpx_prefix(rec["call"])


class VUCC(SlotAward):
    key, title, unit, units = "vucc", "VUCC", "grid", "grids"
    priority = 50
    per_band_only = True
    bands = {"6m", "4m", "2m", "1.25m", "70cm", "33cm", "23cm"}

    def label(self, u):
        return u

    def unit_of_station(self, st):
        return st.grid or None

    def unit_of_confirmed(self, r):
        return r.get("grid") or None

    def unit_of_log(self, rec):
        g = rec.get("gridsquare", "")[:4].upper()
        return g if len(g) == 4 else None
