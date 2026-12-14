import unittest

from runmusic.planner import effective_bpm, fill, parse_plan
from runmusic.spotify import Track


def tr(i, minutes=3.5):
    return Track(id=f"t{i}", uri=f"spotify:track:t{i}", name=f"S{i}", artists=["A"],
                 duration_ms=int(minutes * 60_000), isrc=None)


class PlannerTest(unittest.TestCase):
    def test_parse_preset_and_custom(self):
        self.assertEqual([(p.minutes, p.bpm) for p in parse_plan("10@150,20@165")], [(10, 150), (20, 165)])
        self.assertEqual(len(parse_plan("tempo")), 3)
        with self.assertRaises(SystemExit):
            parse_plan("rápido")

    def test_effective_bpm_half_and_double(self):
        self.assertEqual(effective_bpm(84, 168), 168)
        self.assertEqual(effective_bpm(330, 165), 165)
        self.assertEqual(effective_bpm(160, 160), 160)

    def test_fill_respects_tolerance_duration_and_no_repeats(self):
        pool = [(tr(i), b) for i, b in enumerate([150, 152, 165, 166, 83, 170, 120, 149, 151, 164] * 3)]
        pool = [(Track(**{**t.__dict__, "id": f"{t.id}_{k}"}), b) for k, (t, b) in enumerate(pool)]
        phases = parse_plan("10@150,10@165")
        fill(phases, pool, tolerance=3, seed=1, max_per_artist=100)  # todas del artista "A"
        ids = [t.id for ph in phases for t, _ in ph.tracks]
        self.assertEqual(len(ids), len(set(ids)))
        for ph in phases:
            self.assertTrue(all(abs(eff - ph.bpm) <= 3 for _, eff in ph.tracks))
            self.assertGreaterEqual(ph.filled_ms, 10 * 60_000)
            self.assertLess(ph.filled_ms, 10 * 60_000 + 3.5 * 60_000)


if __name__ == "__main__":
    unittest.main()
