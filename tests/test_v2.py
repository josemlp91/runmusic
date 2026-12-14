import datetime as dt
import math
import tempfile
import unittest
from pathlib import Path

from runmusic.feedback import analyze, cadence_scale, intervals_from_recent, sync_adjust
from runmusic.planner import artist_key, fill, parse_plan
from runmusic.route import read_track, route_blocks, tobler, trail_plan
from runmusic.spin import class_sheet
from runmusic.sports import SPORTS
from runmusic.spotify import Track


def tr(i, artist=None, minutes=3.5):
    return Track(id=f"t{i}", uri=f"spotify:track:t{i}", name=f"S{i}", artists=[artist or f"A{i}"],
                 duration_ms=int(minutes * 60_000), isrc=None)


class ParseTest(unittest.TestCase):
    def test_zone_ramp_and_drill(self):
        run = SPORTS["run"]
        ph = parse_plan("10@Z3,5@150~166", run)
        self.assertEqual(ph[0].bpm, run.targets["Z3"])
        self.assertTrue(ph[1].is_ramp)
        self.assertEqual((ph[1].bpm, ph[1].bpm_end), (150, 166))

        spin = SPORTS["spin"]
        climb, warm = parse_plan("4@climb,8@warmup", spin)
        self.assertTrue(climb.one_track)
        self.assertEqual(climb.cadence, 65)
        self.assertEqual(climb.bpm, 130)  # cada pie un beat
        self.assertFalse(warm.one_track)

    def test_spin_presets_parse_and_durations(self):
        for name, minutes in (("spin-30", 30), ("spin-45", 45), ("spin-60", 60)):
            ph = parse_plan(name, SPORTS["spin"])
            self.assertEqual(sum(p.minutes for p in ph), minutes, name)

    def test_errors(self):
        with self.assertRaises(SystemExit):
            parse_plan("4@climb", SPORTS["run"])
        with self.assertRaises(SystemExit) as cm:
            parse_plan("spin-45", SPORTS["run"])
        self.assertIn("--sport spin", str(cm.exception))


class FillTest(unittest.TestCase):
    def test_spin_128_bpm_is_64_rpm(self):
        spin = SPORTS["spin"]
        phases = parse_plan("4@climb", spin)
        phases[0].bpm = 128
        fill(phases, [(tr(1), 128), (tr(2), 100)], tolerance=6, seed=1)
        (t, eff), = phases[0].tracks
        self.assertEqual(t.id, "t1")
        self.assertEqual(eff / phases[0].ratio, 64)

    def test_one_track_prefers_matching_duration(self):
        phases = parse_plan("4@sprint", SPORTS["spin"])  # 105 rpm → 210 BPM (o 105 a medio tiempo)
        pool = [(tr(1, minutes=7), 210), (tr(2, minutes=4.1), 209), (tr(3, minutes=2), 210)]
        fill(phases, pool, tolerance=6, seed=3)
        self.assertEqual([t.id for t, _ in phases[0].tracks], ["t2"])

    def test_artist_cap_and_no_consecutive(self):
        artists = ["X", "X", "X", "X", "Y", "Y", "Z", "W", "V", "U", "T", "S"] * 3
        pool = [(tr(i, a), 160 + (i % 5) - 2) for i, a in enumerate(artists)]
        phases = parse_plan("25@160", SPORTS["run"])
        fill(phases, pool, tolerance=4, seed=2, max_per_artist=2)
        seq = [artist_key(t) for t, _ in phases[0].tracks]
        self.assertLessEqual(seq.count("x"), 2)
        self.assertTrue(all(a != b for a, b in zip(seq, seq[1:])), seq)

    def test_ramp_is_monotonic(self):
        pool = [(tr(i), 148 + i % 22) for i in range(200)]
        phases = parse_plan("20@150~166", SPORTS["run"])
        fill(phases, pool, tolerance=3, seed=4)
        effs = [e for _, e in phases[0].tracks]
        self.assertGreaterEqual(len(effs), 5)
        self.assertEqual(effs, sorted(effs))
        self.assertLess(effs[0], 155)
        self.assertGreater(effs[-1], 160)

    def test_power_song_closes_intense_phase(self):
        pool = [(tr(i), 158) for i in range(20)] + [(tr(100 + i), 170) for i in range(20)]
        phases = parse_plan("10@158,15@170", SPORTS["run"])
        fill(phases, pool, tolerance=2, seed=5, power={"t105"})
        self.assertEqual(phases[1].tracks[-1][0].id, "t105")

    def test_adjust_prefers_synced_tracks(self):
        pool = [(tr(i), 160) for i in range(30)]
        phases = parse_plan("4@160", SPORTS["run"])
        fill(phases, pool, tolerance=4, seed=6, adjust={"t17": -10})
        self.assertIn("t17", [t.id for t, _ in phases[0].tracks])


class IntervalsTest(unittest.TestCase):
    def test_repeat_expands(self):
        ph = parse_plan("10@156,5x(3@rep,2@jog),8@154", SPORTS["run"])
        self.assertEqual(len(ph), 12)
        self.assertEqual([p.drill.key for p in ph[1:11]], ["rep", "jog"] * 5)
        self.assertTrue(all(p.one_track for p in ph[1:11]))
        self.assertEqual(sum(p.minutes for p in ph), 43)

    def test_cadence_override(self):
        fast, zone = parse_plan("3@rep:172,3@rep:Z4", SPORTS["run"])
        self.assertEqual((fast.bpm, fast.label, fast.one_track), (172, "Serie", True))
        self.assertEqual(zone.bpm, SPORTS["run"].targets["Z4"])

    def test_presets_and_errors(self):
        for name in ("series-5x3", "series-6x3", "series-4x4"):
            self.assertTrue(parse_plan(name, SPORTS["run"]))
        for bad in ("5x(3@rep", "2x(2x(3@rep))", "3@Z4:170", "3@rep:foo"):
            with self.assertRaises(SystemExit, msg=bad):
                parse_plan(bad, SPORTS["run"])

    def test_one_song_per_rep_closest_duration(self):
        pool = [(tr(i, minutes=m), b) for i, (m, b) in enumerate(
            [(3.0, 170), (4.5, 170), (2.1, 170), (6.0, 170), (2.0, 154), (3.5, 154), (2.2, 155), (5.0, 154)])]
        phases = parse_plan("2x(3@rep,2@jog)", SPORTS["run"])
        fill(phases, pool, tolerance=4, seed=1, half_time_penalty=0)
        self.assertTrue(all(len(p.tracks) == 1 for p in phases))
        reps = [p.tracks[0][0].duration_ms / 60_000 for p in phases if p.drill.key == "rep"]
        jogs = [p.tracks[0][0].duration_ms / 60_000 for p in phases if p.drill.key == "jog"]
        self.assertEqual(sorted(reps), [2.1, 3.0])  # las más cercanas a 3 min, no la de 6
        self.assertTrue(all(abs(m - 2) <= 0.3 for m in jogs), jogs)
        self.assertTrue(all(abs(p.tracks[0][1] - p.bpm) <= 4 for p in phases))

    def test_run_sheet_has_spm_not_rpm(self):
        phases = parse_plan("3@rep", SPORTS["run"])
        fill(phases, [(tr(1, "Muse"), 170)], tolerance=4, seed=1)
        md = class_sheet(phases, "Series", "spm")
        self.assertIn("| BPM | spm | RPE |", md)
        self.assertNotIn("rpm", md)
        self.assertIn("| 0:00 | Serie | Muse – S1 | 170 | 170 | 8-9 |", md)


class SheetTest(unittest.TestCase):
    def test_sheet_has_rpm_and_drill(self):
        phases = parse_plan("4@climb", SPORTS["spin"])
        fill(phases, [(tr(1, "Daft"), 130)], tolerance=6, seed=1)
        md = class_sheet(phases, "Clase")
        self.assertIn("| 0:00 | Subida sentado | Daft – S1 | 130 | 65 |", md)


def _gpx(points, with_time=False, cad=None, t0=None):
    out = ['<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1" '
           'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1"><trk><trkseg>']
    for k, (lat, lon, ele) in enumerate(points):
        extra = ""
        if with_time:
            extra += f"<time>{(t0 + dt.timedelta(seconds=k)).isoformat().replace('+00:00', 'Z')}</time>"
        if cad is not None:
            extra += f"<extensions><gpxtpx:TrackPointExtension><gpxtpx:cad>{cad(k)}</gpxtpx:cad>" \
                     f"</gpxtpx:TrackPointExtension></extensions>"
        out.append(f'<trkpt lat="{lat}" lon="{lon}"><ele>{ele}</ele>{extra}</trkpt>')
    out.append("</trkseg></trk></gpx>")
    return "".join(out)


def _write(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".gpx", delete=False)
    f.write(text)
    f.close()
    return f.name


class RouteTest(unittest.TestCase):
    def test_tobler_flat_faster_than_steep(self):
        self.assertGreater(tobler(-0.05), tobler(0))
        self.assertGreater(tobler(0), tobler(0.15))

    def test_profile_climb_flat_down(self):
        # 1 punto cada ~11 m hacia el norte: 2 km subiendo 12 %, 2 km llano, 2 km bajando 10 %.
        step = 0.0001  # grados ≈ 11.1 m
        pts, ele = [], 100.0
        d = 6371000 * math.radians(step)
        for k in range(540):
            if k < 180:
                ele += d * 0.12
            elif k >= 360:
                ele -= d * 0.10
            pts.append((36.0 + k * step, -5.6, round(ele, 2)))
        path = _write(_gpx(pts))
        try:
            blocks = route_blocks(read_track(path), flat_speed_ms=1000 / 390)
            self.assertEqual([b.cls for b in blocks], ["STEEP", "FLAT", "DOWN"])
            self.assertGreater(blocks[0].secs, blocks[1].secs)  # subir cuesta más que el llano
            phases = trail_plan(path, SPORTS["trail"])
            self.assertEqual([p.bpm for p in phases], [130, 150, 166])
            self.assertEqual(phases[0].tolerance, 8)
            self.assertIn("+", phases[0].note)
        finally:
            Path(path).unlink()


class FeedbackTest(unittest.TestCase):
    def test_sync_score(self):
        t0 = dt.datetime(2026, 12, 10, 8, 0, tzinfo=dt.timezone.utc)
        # 10 min: los 5 primeros a 83 (×2 = 166 spm), los 5 siguientes a 77 (154 spm). Por pierna, como Strava.
        path = _write(_gpx([(36.0, -5.6, 10)] * 600, with_time=True, cad=lambda k: 83 if k < 300 else 77, t0=t0))
        try:
            pts = read_track(path)
            self.assertEqual(cadence_scale(pts, "spm"), 2.0)
            a, b = tr(1, minutes=5), tr(2, minutes=5)
            recent = [((t0 + dt.timedelta(minutes=5)).isoformat(), a),
                      ((t0 + dt.timedelta(minutes=10)).isoformat(), b)]
            played = intervals_from_recent(recent, "end")
            self.assertEqual(played[0].start, t0)
            res = analyze(pts, played, {"t1": 166, "t2": 83}, ratio=1, scale=2.0, tolerance=3)
            self.assertEqual([round(r.cadence) for r in res], [166, 154])
            self.assertAlmostEqual(res[0].sync, 1.0)
            self.assertEqual(res[1].eff_bpm, 166)  # 83 a doble tiempo
            self.assertAlmostEqual(res[1].sync, 0.0)
            adj = sync_adjust({"t1": (1.0, 1), "t2": (0.0, 1)})
            self.assertLess(adj["t1"], 0)
            self.assertGreater(adj["t2"], 0)
        finally:
            Path(path).unlink()


if __name__ == "__main__":
    unittest.main()
