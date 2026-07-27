"""Tests for the scoreboard OCR (stdlib unittest — the project has no pytest).

    cd scripts/evaluation && python -m unittest -v

The frame fixtures are real frames from videos 96 and 97 whose overlay strings
were read by eye; two of them are the examples documented in
`docs/design/logic-state.md` §8. Tests needing the videos or the atlas skip
cleanly when those are absent, so the pure-logic tests still run anywhere.
"""

from __future__ import annotations

import unittest

import numpy as np
from scoreboard_ocr import (
    ANCHOR_ROWS,
    MARKER_ROWS,
    REF_WIDTH,
    DigitAtlas,
    ScoreboardRead,
    TimelineEntry,
    audit_timeline,
    build_timeline,
    derive_rally_gt,
    find_set_boundaries,
    read_frame,
    video_paths,
    x_offset,
)

# (video_id, time_s, expected overlay string, expected serve marker)
FRAME_FIXTURES = [
    (96, 600, "Z5 (1) 06-06 (0) Z2", "R"),   # logic-state.md §8, verbatim
    (96, 1500, "Z2 (2) 03-03 (1) Z5", "R"),
    (97, 700, "Z4 (1) 02-03 (0) Z4", "R"),   # logic-state.md §8, verbatim
    (97, 900, "Z3 (1) 10-11 (0) Z4", "L"),
]


def _entry(frame, score_l, score_r, sets_l=0, sets_r=0, marker=None, samples=4):
    return TimelineEntry(
        start_frame=frame, end_frame=frame + 10, start_time_s=frame / 30,
        end_time_s=(frame + 10) / 30, samples=samples, score_l=score_l,
        score_r=score_r, sets_l=sets_l, sets_r=sets_r, serve_marker=marker,
    )


def _read(frame, score_l, score_r, sets_l=0, sets_r=0, marker="L", present=True):
    return ScoreboardRead(
        frame=frame, time_s=frame / 30, present=present, score_l=score_l,
        score_r=score_r, sets_l=sets_l, sets_r=sets_r, rot_l=1, rot_r=1,
        serve_marker=marker, min_match=0.99, min_margin=0.3,
    )


class TestGeometry(unittest.TestCase):
    def test_offset_centres_the_reference_frame(self):
        self.assertEqual(x_offset(1280), 0)
        self.assertEqual(x_offset(1920), 320)

    def test_narrower_than_reference_is_rejected(self):
        with self.assertRaises(ValueError):
            x_offset(854)

    def test_reference_width_matches_the_narrower_video(self):
        self.assertEqual(REF_WIDTH, 1280)


class TestTimeline(unittest.TestCase):
    def test_single_sample_glitch_is_dropped(self):
        reads = [
            _read(0, 5, 3), _read(15, 5, 3), _read(30, 5, 3),
            _read(45, 9, 3),                                  # 1-sample glitch
            _read(60, 5, 3), _read(75, 5, 3),
        ]
        timeline = build_timeline(reads, min_run=2)
        self.assertEqual([(t.score_l, t.score_r) for t in timeline], [(5, 3), (5, 3)])

    def test_glitch_is_dropped_not_merged(self):
        """A dropped run must not extend its neighbour's span — that invents data."""
        reads = [_read(0, 5, 3), _read(15, 5, 3), _read(30, 9, 9), _read(45, 5, 4), _read(60, 5, 4)]
        timeline = build_timeline(reads, min_run=2)
        self.assertEqual(len(timeline), 2)
        self.assertEqual(timeline[0].end_frame, 15)
        self.assertEqual(timeline[1].start_frame, 45)

    def test_incomplete_reads_are_skipped(self):
        reads = [_read(0, 5, 3), _read(15, None, 3), _read(30, 5, 3), _read(45, 5, 3)]
        timeline = build_timeline(reads, min_run=2)
        self.assertEqual(len(timeline), 1)
        self.assertEqual(timeline[0].samples, 3)

    def test_marker_change_alone_starts_a_new_entry(self):
        reads = [_read(0, 5, 3, marker="L"), _read(15, 5, 3, marker="L"),
                 _read(30, 5, 3, marker="R"), _read(45, 5, 3, marker="R")]
        timeline = build_timeline(reads, min_run=2)
        self.assertEqual([t.serve_marker for t in timeline], ["L", "R"])


class TestRallyDerivation(unittest.TestCase):
    def test_each_increment_is_one_rally_won_by_the_rising_side(self):
        timeline = [_entry(0, 0, 0), _entry(100, 1, 0), _entry(200, 1, 1), _entry(300, 2, 1)]
        rallies = derive_rally_gt(timeline)
        self.assertEqual([r.winner_side for r in rallies], ["L", "R", "L"])
        self.assertTrue(all(r.clean for r in rallies))

    def test_two_point_jump_is_flagged_not_repaired(self):
        timeline = [_entry(0, 5, 5), _entry(100, 7, 5)]
        rallies = derive_rally_gt(timeline)
        self.assertEqual(len(rallies), 1)
        self.assertEqual(rallies[0].delta, 2)
        self.assertFalse(rallies[0].clean)
        self.assertEqual(rallies[0].winner_side, "L")

    def test_set_boundary_yields_exactly_one_set_point_rally(self):
        """The board never shows the 25th point — it must be recovered, not dropped."""
        timeline = [_entry(0, 24, 20, sets_l=0), _entry(100, 0, 0, sets_l=1)]
        rallies = derive_rally_gt(timeline)
        self.assertEqual(len(rallies), 1)
        r = rallies[0]
        self.assertEqual(r.derivation, "set_point")
        self.assertEqual(r.winner_side, "L")
        self.assertEqual((r.score_l, r.score_r), (25, 20))  # last displayed +1 to winner
        self.assertTrue(r.clean)

        boundaries = find_set_boundaries(timeline)
        self.assertEqual(len(boundaries), 1)
        self.assertEqual(boundaries[0]["sets_after"], [1, 0])

    def test_set_point_won_by_the_right_side(self):
        timeline = [_entry(0, 23, 24, sets_r=0), _entry(100, 0, 0, sets_r=1)]
        r = derive_rally_gt(timeline)[0]
        self.assertEqual(r.winner_side, "R")
        self.assertEqual((r.score_l, r.score_r), (23, 25))

    def test_ordinary_rallies_are_tagged_by_derivation(self):
        timeline = [_entry(0, 4, 4), _entry(100, 5, 4)]
        self.assertEqual(derive_rally_gt(timeline)[0].derivation, "score_increment")

    def test_score_reset_without_a_set_change_is_not_a_rally(self):
        timeline = [_entry(0, 12, 9), _entry(100, 0, 0)]
        self.assertEqual(derive_rally_gt(timeline), [])

    def test_set_index_tracks_the_set_tally(self):
        timeline = [_entry(0, 3, 4, sets_l=1, sets_r=1), _entry(100, 3, 5, sets_l=1, sets_r=1)]
        self.assertEqual(derive_rally_gt(timeline)[0].set_index, 2)

    def test_no_change_produces_no_rally(self):
        self.assertEqual(derive_rally_gt([_entry(0, 4, 4), _entry(100, 4, 4)]), [])

    def test_marker_carried_through_for_downstream_checks(self):
        timeline = [_entry(0, 4, 4, marker="L"), _entry(100, 4, 5, marker="R")]
        r = derive_rally_gt(timeline)[0]
        self.assertEqual((r.serve_marker_before, r.serve_marker_after), ("L", "R"))


class TestAudit(unittest.TestCase):
    def test_unclean_transitions_are_reported(self):
        timeline = [_entry(0, 0, 0), _entry(100, 1, 0), _entry(200, 3, 0)]
        rallies = derive_rally_gt(timeline)
        audit = audit_timeline([_read(0, 0, 0)], timeline, rallies)
        self.assertEqual(audit["rallies"], 2)
        self.assertEqual(audit["rallies_clean"], 1)
        self.assertEqual(len(audit["unclean_transitions"]), 1)
        self.assertEqual(audit["unclean_transitions"][0]["delta"], 2)

    def test_absent_overlay_counted(self):
        reads = [_read(0, 1, 1), _read(15, None, None, present=False)]
        audit = audit_timeline(reads, [], [])
        self.assertEqual(audit["overlay_absent"], 1)
        self.assertEqual(audit["overlay_absent_pct"], 50.0)


class TestAtlas(unittest.TestCase):
    def test_atlas_must_be_complete(self):
        with self.assertRaises(ValueError):
            DigitAtlas({d: np.zeros((10, 10), np.uint8) for d in range(9)})


class TestRealFrames(unittest.TestCase):
    """End-to-end reads against real frames with human-read expected strings."""

    @classmethod
    def setUpClass(cls):
        try:
            cls.atlas = DigitAtlas.load()
            cls.paths = video_paths(sorted({v for v, *_ in FRAME_FIXTURES}))
        except (FileNotFoundError, LookupError) as exc:
            raise unittest.SkipTest(f"atlas or videos unavailable: {exc}")
        import cv2

        cls.cv2 = cv2

    def _read_at(self, video_id, time_s):
        cv2 = self.cv2
        cap = cv2.VideoCapture(str(self.paths[video_id]))
        try:
            fps = cap.get(cv2.CAP_PROP_FPS)
            frame_no = int(time_s * fps)
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
            ok, frame = cap.read()
            self.assertTrue(ok, f"could not read video {video_id} @ {time_s}s")
        finally:
            cap.release()
        gray = cv2.cvtColor(frame[: ANCHOR_ROWS[1] + MARKER_ROWS[1]], cv2.COLOR_BGR2GRAY)
        return read_frame(gray, self.atlas, frame_no, time_s)

    def test_known_frames_read_exactly(self):
        for video_id, time_s, expected, marker in FRAME_FIXTURES:
            with self.subTest(video=video_id, t=time_s):
                r = self._read_at(video_id, time_s)
                self.assertTrue(r.present)
                actual = (f"Z{r.rot_l} ({r.sets_l}) {r.score_l:02d}-{r.score_r:02d} "
                          f"({r.sets_r}) Z{r.rot_r}")
                self.assertEqual(actual, expected)
                self.assertEqual(r.serve_marker, marker)

    def test_both_resolutions_use_one_atlas(self):
        """720p and 1080p must both read cleanly with identical geometry."""
        for video_id, time_s, *_ in FRAME_FIXTURES:
            with self.subTest(video=video_id, t=time_s):
                r = self._read_at(video_id, time_s)
                self.assertGreater(r.min_match, 0.9)
                self.assertGreater(r.min_margin, 0.1)

    def test_serve_marker_is_exclusive(self):
        """Exactly one side carries the marker — never both, never neither."""
        for video_id, time_s, *_ in FRAME_FIXTURES:
            with self.subTest(video=video_id, t=time_s):
                self.assertIn(self._read_at(video_id, time_s).serve_marker, ("L", "R"))


if __name__ == "__main__":
    unittest.main()
