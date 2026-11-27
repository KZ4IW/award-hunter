import io
import json
import os
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone

from helpers import cty, make_cfg, write
from award_hunter import adif, data
from award_hunter.callsign import STATES
from award_hunter.daemon import App
from award_hunter.plugins.states import parse_credits, parse_schedule_text
from award_hunter.state import Store

UTC = timezone.utc


def credits_paste(needed):
    out = ["America250 WAS Award - Credits", ""]
    for code, name in sorted(STATES.items(), key=lambda kv: kv[1]):
        out.append(f"{name} ({code})")
        if code not in needed:
            out.append(f"W{len(out) % 10}ABC (2026-03-0{len(out) % 9 + 1})")
    return "\n".join(out)


class Credits(unittest.TestCase):
    def test_parse(self):
        need, n = parse_credits(credits_paste({"DE", "KS", "KY"}))
        self.assertEqual(n, 50)
        self.assertEqual(need, ["DE", "KS", "KY"])

    def test_last_state_needed(self):
        need, _ = parse_credits(credits_paste({"WY"}))
        self.assertEqual(need, ["WY"])

    def test_bracketed_call(self):
        txt = "Kansas (KS)\n[W1AW/0]\nKentucky (KY)\nMaine (ME)\nK1ME"
        self.assertEqual(parse_credits(txt)[0], ["KY"])


class Schedule(unittest.TestCase):
    def test_pdf_text(self):
        txt = ("   W1AW Portable Operations\n"
               "   01/07/2026   Nebraska          W1AW/0\n"
               "   01/07/2026   New York          W1AW/2\n"
               "   12/09/2026   Guam              W1AW/KH2\n"
               "   02/04/2026   Atlantis          W1AW/9\n")
        rows, unknown = parse_schedule_text(txt)
        self.assertIn(("2026-01-07", "W1AW/0", "NE"), rows)
        self.assertIn(("2026-12-09", "W1AW/KH2", "GU"), rows)
        self.assertEqual(unknown, ["Atlantis"])


class UlsAndLotw(unittest.TestCase):
    def test_uls_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("HD.dat", "HD|1|0001||K1ABC|A|HA|\r\nHD|2|0002||W9OLD|E|HA|\r\nHD|3|0003||N0NE|A|HA|\r\n")
            en = lambda usi, call, st: "|".join(["EN", usi, "", "", call, "L", "", "Name"] + [""] * 9 + [st, "12345"]) + "\r\n"
            z.writestr("EN.dat", en("1", "K1ABC", "CT") + en("2", "W9OLD", "IL") + en("3", "N0NE", "KS"))
        buf.seek(0)
        with zipfile.ZipFile(buf) as z:
            self.assertEqual(sorted(data.parse_uls(z)), [("K1ABC", "CT"), ("N0NE", "KS")])

    def test_lotw_csv(self):
        p = os.path.join(tempfile.mkdtemp(), "l.csv")
        write(p, "K1ABC,2026-10-01,12:00:00\nW9OLD,2015-01-01,00:00:00\nbad line\n")
        d = data.load_lotw(p)
        self.assertEqual(d, {"K1ABC": "2026-10-01", "W9OLD": "2015-01-01"})


def make_app(now, adif_text="", **awards):
    cfg, tmp = make_cfg(**(awards or {"america250": {}}))
    write(os.path.join(tmp, "wsjtx_log.adi"), adif_text)
    store = Store(os.path.join(tmp, "state.json"))
    app = App(cfg, store=store, now=now, log=lambda *a: None)
    app.lk.states = {"KS0XX": "KS", "K1ABC": "CT", "KY4AA": "KY", "N0NE": "NE"}
    app.lk.lotw = {"KS0XX": "2026-11-01", "KY4AA": "2019-01-01"}
    app.lk.cty = cty()
    app.maybe_reload(force=True)
    return app


class America250Logic(unittest.TestCase):
    NOW = datetime(2026, 1, 8, 12, 0, tzinfo=UTC)       # week of W1AW/0 NE and W1AW/2 NY

    def classify(self, app, call):
        return app.engine.classify(app.engine.station(call))

    def test_default_all_needed_and_w1aw_week(self):
        app = make_app(self.NOW)
        self.assertEqual(self.classify(app, "KS0XX").label, "KS")
        n = self.classify(app, "W1AW/0")
        self.assertEqual((n.priority, n.label), (90, "W1AW/0 NE"))
        self.assertTrue(n.force_lotw)
        self.assertIsNone(self.classify(app, "W1AW/5"))          # not on this week

    def test_credits_and_worked(self):
        app = make_app(self.NOW, "<call:5>KY4AA<qso_date:8>20260105<eor>")
        app.action("america250", "credits", {"text": credits_paste({"KS", "KY", "NE"})})
        self.assertEqual(self.classify(app, "KS0XX").label, "KS")
        self.assertIsNone(self.classify(app, "K1ABC"))            # CT credited
        self.assertIsNone(self.classify(app, "KY4AA"))            # already worked in 2026
        self.assertIsNone(self.classify(app, "W1AW/2"))           # NY credited

    def test_w1aw_qso_marks_state_pending(self):
        app = make_app(self.NOW, "<call:6>W1AW/0<qso_date:8>20260107<time_on:4>1300<band:3>20m<eor>")
        p = app.plugins["america250"]
        self.assertIn("NE", p.pending)
        self.assertIsNone(self.classify(app, "W1AW/0"))
        self.assertIsNone(self.classify(app, "N0NE"))             # NE no longer needed

    def test_click_cycles_have_needed_pending(self):
        app = make_app(self.NOW, "")
        p = app.plugins["america250"]
        app.action("america250", "credits", {"text": credits_paste({"KS"})})
        app.action("america250", "cycle", {"state": "KS"})          # needed -> dashed
        self.assertIn("KS", p.pending)
        self.assertIsNone(self.classify(app, "KS0XX"))
        app.action("america250", "cycle", {"state": "KS"})          # dashed -> have it
        self.assertNotIn("KS", p.pending)
        self.assertNotIn("KS", p.needed)
        app.action("america250", "cycle", {"state": "KS"})          # have it -> needed
        self.assertEqual(self.classify(app, "KS0XX").label, "KS")

    def test_old_qso_does_not_count(self):
        app = make_app(self.NOW, "<call:5>KS0XX<qso_date:8>20251231<eor>")
        self.assertIsNotNone(self.classify(app, "KS0XX"))

    def test_event_over(self):
        app = make_app(datetime(2027, 1, 2, tzinfo=UTC))
        self.assertIsNone(self.classify(app, "KS0XX"))
        self.assertTrue(app.plugins["america250"].panel()["ended"])

    def test_toggle_persists(self):
        app = make_app(self.NOW)
        app.action("america250", "toggle", {"state": "KS"})
        self.assertIsNone(self.classify(app, "KS0XX"))
        store2 = Store(app.store.path)
        self.assertNotIn("KS", store2.section("america250")["needed"])
        with self.assertRaises(ValueError):
            app.action("america250", "toggle", {"state": "XX"})


class OtherAwards(unittest.TestCase):
    def test_grids_watch(self):
        app = make_app(None, "<call:4>K1AB<gridsquare:6>EM77ab<eor>", grids={"watch": ["EM77", "DN83"]})
        st = app.engine.station("K9ZZ", grid="DN83")
        self.assertEqual(app.engine.classify(st).label, "DN83")
        self.assertIsNone(app.engine.classify(app.engine.station("K9ZZ", grid="EM77")))   # worked
        self.assertIsNone(app.engine.classify(app.engine.station("K9ZZ", grid="FN42")))   # not watched

    def test_dxcc(self):
        app = make_app(None, "<call:6>JA1ABC<eor>", dxcc={})
        self.assertIsNone(app.engine.classify(app.engine.station("JE1XYZ")))
        self.assertEqual(app.engine.classify(app.engine.station("IK2ABC")).label, "Italy")   # no LoTW: log-based

    def test_dxcc_lotw_import_and_band_slots(self):
        app = make_app(None, "<call:6>JA1ABC<band:3>20m<eor>", dxcc={})
        report = ("ARRL Logbook of the World Status Report\n<PROGRAMID:4>LoTW\n<eoh>\n"
                  "<CALL:6>JA1ABC<BAND:3>20M<QSL_RCVD:1>Y<eor>\n"
                  "<CALL:5>IK2AB<BAND:3>40M<QSL_RCVD:1>N<eor>\n")
        r = app.import_lotw({"text": report, "name": "lotwreport.adi"})
        self.assertIn("1 LoTW-confirmed", r["message"])
        cls = lambda call, band: app.engine.classify(app.engine.station(call, band=band))
        self.assertEqual((cls("IK2ABC", "40m").reason, cls("IK2ABC", "40m").color), ("entity Italy not confirmed", "new"))
        self.assertIsNone(cls("JE1XYZ", "20m"))                        # confirmed on 20m
        n = cls("JE1XYZ", "15m")
        self.assertEqual((n.color, n.priority), ("slot", 35))         # confirmed entity, new band slot
        self.assertIsNone(cls("JA1ABC", "20m"))                        # already logged on this band
        app.action("dxcc", "mode", {"mode": "entity"})
        self.assertIsNone(cls("JE1XYZ", "15m"))
        app.action("dxcc", "mode", {"mode": "off"})
        self.assertIsNone(cls("IK2ABC", "40m"))
        with self.assertRaises(ValueError):
            app.import_lotw({"text": "<call:4>K1AB<band:3>20m<eor>"})   # nothing confirmed

    def test_qrz_download_uses_lotw_field(self):
        app = make_app(None, "", dxcc={})
        qrz = "QRZLogbook download\n<eoh>\n<call:5>IK2AB<band:3>20m<qsl_rcvd:1>Y<lotw_qsl_rcvd:1>N<eor>"
        with self.assertRaises(ValueError):                             # paper/QRZ QSL is not LoTW
            app.import_lotw({"text": qrz})
        app.import_lotw({"text": qrz.replace("<lotw_qsl_rcvd:1>N", "<lotw_qsl_rcvd:1>Y")})
        self.assertIsNone(app.engine.classify(app.engine.station("IK2ABC", band="20m")))

    def test_dxcc_shared_files(self):
        d = tempfile.mkdtemp()
        conf, mode = os.path.join(d, "c.json"), os.path.join(d, "mode")
        app = make_app(None, "", dxcc={"confirmed_file": conf, "mode_file": mode})
        app.import_lotw({"text": "<eoh><call:6>JA1ABC<band:3>20m<lotw_qsl_rcvd:1>Y<eor>"})
        app.action("dxcc", "mode", {"mode": "entity"})
        with open(conf) as fh, open(mode) as fm:
            self.assertEqual((json.load(fh)["entities"], fm.read().strip()), (["Japan"], "entity"))

    def test_was_waz_wpx_vucc(self):
        app = make_app(None, "", lotw_was={}, waz={}, wpx={}, vucc={})
        app.lk.states.update({"W7ABC": "WA", "K4XYZ": "NC"})
        report = ("<PROGRAMID:4>LoTW<eoh>"
                  "<CALL:5>W7ABC<BAND:3>20M<STATE:2>WA<CQZ:1>3<QSL_RCVD:1>Y<eor>"
                  "<CALL:6>JA1ABC<BAND:2>6M<GRIDSQUARE:6>PM95aa<CQZ:2>25<QSL_RCVD:1>Y<eor>")
        app.import_lotw({"text": report})
        cls = lambda call, band, grid="": app.engine.classify(app.engine.station(call, grid=grid, band=band))
        n = cls("K4XYZ", "20m")                                      # NC: new state, zone 5, prefix K4
        self.assertEqual((n.award, n.label, n.color), ("waz", "Zone 5", "new"))
        self.assertIn("state NC not confirmed", n.reason)
        self.assertIn("prefix K4 not confirmed", n.reason)
        n = cls("W7ABC", "40m")                                      # WA, zone 3, W7 confirmed, but not on 40m
        self.assertEqual((n.award, n.color), ("waz", "slot"))       # band slots only
        self.assertIn("prefix W7 not confirmed on 40m", n.reason)
        self.assertIn("state WA not confirmed on 40m", n.reason)
        self.assertEqual(cls("JA2XYZ", "6m", "PM95").reason.count("grid"), 0)    # PM95 confirmed on 6m
        self.assertIn("grid PM96 new on 6m", cls("JA2XYZ", "6m", "PM96").reason)
        self.assertNotIn("grid", cls("JA2XYZ", "20m", "PM96").reason)          # VUCC is 6m and up only
        self.assertEqual(app.status()["awards"]["waz"]["confirmed_count"], 2)

    def test_watch_list(self):
        app = make_app(None, "<call:6>JA1ABC<band:3>20m<eor>", watch={}, dxcc={})
        app.action("watch", "add", {"calls": "ja1abc, JE1XYZ"})
        n = app.engine.classify(app.engine.station("JA1ABC/P", band="20m"))
        self.assertEqual((n.award, n.color, n.priority), ("watch", "watch", 100))   # beats DXCC, even if worked
        self.assertEqual(app.engine.classify(app.engine.station("JE1XYZ")).award, "watch")
        app.action("watch", "remove", {"call": "JE1XYZ"})
        self.assertIsNone(app.engine.classify(app.engine.station("JE1XYZ")))   # Japan is in the log
        self.assertEqual(Store(app.store.path).section("watch")["calls"], ["JA1ABC"])
        with self.assertRaises(ValueError):
            app.action("watch", "add", {"calls": "73"})

    def test_watch_shared_file(self):
        f = os.path.join(tempfile.mkdtemp(), "watch.txt")
        write(f, "W3PHP  # club\n")
        app = make_app(None, "", watch={"file": f})
        self.assertEqual(app.engine.classify(app.engine.station("W3PHP")).award, "watch")
        app.action("watch", "add", {"calls": "K8MRD"})
        with open(f) as fh:
            self.assertEqual(fh.read(), "K8MRD\nW3PHP\n")

    def test_alert_calls(self):
        d = tempfile.mkdtemp()
        env, auto = os.path.join(d, "calls.env"), os.path.join(d, "auto.tsv")
        write(env, '# comment\nCALLS="KB9VBR K8MRD W7JDB"\n')
        write(auto, "W7JDB\t1764200000\n")
        app = make_app(None, "<call:6>JA1ABC<band:3>20m<eor>", alerts={"file": env, "exclude_files": [auto]},
                       watch={"file": ""})
        app.action("watch", "add", {"calls": "K8MRD"})
        n = app.engine.classify(app.engine.station("K8MRD/P", band="20m"))
        self.assertEqual((n.award, n.color, n.priority), ("alerts", "alert", 110))    # beats the watch list
        self.assertIsNone(app.engine.classify(app.engine.station("W7JDB")))           # auto-added, left out
        self.assertEqual(app.engine.hl.colors(False, "alert")[0], app.engine.hl.colors(True, "alert")[0])

    def test_cty_wae_and_kg4(self):
        c = cty()
        self.assertEqual(c.lookup("IT9ABC"), "Italy")             # Sicily is WAE-only: counts as Italy
        self.assertEqual(c.lookup("KG4BLR"), "United States")
        self.assertEqual(c.lookup("KG4AB"), "Guantanamo Bay")


if __name__ == "__main__":
    unittest.main()


class HighlighterShades(unittest.TestCase):
    def test_kinds_have_lotw_and_other_shades(self):
        from award_hunter.config import DEFAULTS
        from award_hunter.engine import Highlighter, lotw_cutoff
        h = Highlighter({"highlight": dict(DEFAULTS["highlight"])})
        for k in ("watch", "new", "slot"):
            self.assertNotEqual(h.colors(True, k), h.colors(False, k), k)
        self.assertEqual(DEFAULTS["highlight"]["lotw_days"], 183)       # about 6 months
        self.assertLess(lotw_cutoff(183), lotw_cutoff(30))
