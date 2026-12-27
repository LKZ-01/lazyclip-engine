import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from lazyclip import jobs
from lazyclip.media import subtitles
from lazyclip.review import review
from lazyclip.select import candidates, choose, fallback, select, validate
from lazyclip.transcribe import read_cues

TEXT = "How can you save water at home? First check the meter before turning on the tap and compare the two numbers after a minute."
CUES = [{"start": 1, "end": 15, "text": TEXT}, {"start": 20, "end": 34, "text": TEXT}]
CONFIG = {"min_seconds": 10, "max_seconds": 25, "model": "qwen3.5:4b",
          "threshold": 60, "max_clips": 3, "ai_timeout": 1, "max_input_seconds": 60, "height": 640, "language": "en"}
BATCH = candidates(CUES, 10, 25)
ITEM = {"id": 1, "score": 75, "reason": "Clear advice", "title": "Water usage",
        "description": "A simple water test", "hashtags": ["#Water"]}


class Selection(unittest.TestCase):
    def test_bounds_and_pauses(self):
        self.assertEqual([(c["start"], c["end"]) for c in BATCH], [(1, 15), (20, 34)])
        self.assertEqual(candidates(CUES, 40, 45), [])
        self.assertEqual(candidates([{"start": 0, "end": 20, "text": "um " * 30}], 10, 25), [])

    def test_empty_ai_is_authoritative(self):
        with patch("lazyclip.select.local_api", side_effect=[{"model_info": {"family": "qwen"}},
                   {"message": {"content": '{"clips":[]}'}}]):
            picks, warnings, n = select(CUES, CONFIG, lambda _: None)
        self.assertEqual((picks, warnings, n), ([], [], 2))

    def test_invalid_items(self):
        for change in [{"id": -1}, {"id": True}, {"score": float("nan")}, {"title": "  "},
                       {"score": 120}, {"hashtags": ["spaces in tag"]}, {"start": 900}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate({"clips": [{**ITEM, **change}]}, BATCH)
        with self.assertRaises(ValueError):
            validate({"clips": [ITEM, ITEM]}, BATCH)
        clip = validate({"clips": [ITEM]}, BATCH)[0]
        self.assertEqual((clip["start"], clip["end"]), (1, 15))

    def test_fallback_and_remote_model(self):
        for responses in ([OSError("offline")], [{"model_info": {"x": 1}, "remote_host": "external"}],
                          [{"model_info": {"x": 1}}, {"message": {"content": "bad-json"}}]):
            with patch("lazyclip.select.local_api", side_effect=responses) as api:
                picks, warnings, _ = select(CUES, CONFIG, lambda _: None)
                self.assertTrue(warnings)
                self.assertEqual(picks, fallback(BATCH))
                self.assertEqual(api.call_count, len(responses))

    def test_empty_transcript_skips_model(self):
        with patch("lazyclip.select.local_api") as api:
            self.assertEqual(select([], CONFIG, lambda _: None), ([], [], 0))
            api.assert_not_called()

    def test_rank_and_overlap(self):
        ranked = [{"start": a, "end": b, "score": s} for a,b,s in [(0,12,70),(3,15,91),(15,30,90),(40,50,60),(51,65,85)]]
        self.assertEqual([p["start"] for p in choose(ranked, 65, 2)], [3, 15])
        self.assertEqual(choose(ranked, 95, 3), [])


class Timing(unittest.TestCase):
    def test_relative_captions_and_markup(self):
        cue = {"start": 12, "end": 15, "text": "<i>word</i> {markup}"}
        srt = subtitles([cue], 13.5, 14.5)
        self.assertIn("00:00:00,000 --> 00:00:01,000", srt)
        self.assertNotIn("<i>", srt)
        self.assertEqual(subtitles([cue], 18, 19), "")

    def test_quiet_tail_keeps_final_word_and_silent_interval_is_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "audio.wav"
            with wave.open(str(wav), "wb") as f:
                f.setparams((1, 2, 16000, 0, "NONE", ""))
                f.writeframes(b"\xe8\x03" * 16000 + b"\0\0" * 3 * 16000)
            def segment(start, end, text):
                return {"offsets": {"from": start, "to": end}, "text": text}
            raw = {"transcription": [segment(0, 1000, "Almost"), segment(1000, 1700, "done."),
                                     segment(2500, 3200, "Hallucination.")]}
            cues = read_cues(raw, wav, 4)
            self.assertEqual([c["text"] for c in cues], ["Almost", "done."])
            self.assertLessEqual(cues[-1]["end"], 1.13)
            with self.assertRaises(ValueError):
                read_cues({"transcription": [segment(-4000, 20, "Bad")]}, wav, 4)


class JobState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.src = self.base / "my source's video.mp4"
        self.model = self.base / "model.bin"
        self.src.write_bytes(b"sample source")
        self.model.write_bytes(b"sample weights")
        self.root = self.base / "jobs"
        self.probe = self.stub("probe", return_value={"format": "mov,mp4", "duration": 40,
                               "video": {"index": 0}, "audio": {"index": 1}})
        self.stub("extract_audio")
        self.stub("transcribe", return_value=(CUES, "en"))
        self.selection = self.stub("select", return_value=(fallback(BATCH), [], 2))
        def render(src, media, cues, clip, folder, number, height):
            names = [f"clip-{number:02}.{ext}" for ext in ("mp4","srt")]
            for name in names:
                (folder / name).write_bytes(b"encoded")
            return names
        self.render = self.stub("render", side_effect=render)

    def stub(self, name, **args):
        mock = patch.object(jobs, name, **args)
        self.addCleanup(mock.stop)
        return mock.start()

    def job(self, **config):
        return jobs.process(self.src, self.root, self.model, {**CONFIG, **config})

    def test_duplicate_preserves_review(self):
        folder, cached = self.job()
        self.assertFalse(cached)
        review(folder, 1, "accepted")
        self.assertEqual(self.job(), (folder, True))
        self.assertEqual(review(folder)["clips"][0]["review"], "accepted")
        review(folder, 1, "rejected")
        self.assertEqual(review(folder)["clips"][0]["review"], "rejected")
        self.assertEqual(review(folder, 2, "accepted")["status"], "reviewed")
        self.assertEqual(review(folder, 2, "pending")["status"], "ready_for_review")
        with self.assertRaises(ValueError):
            review(folder, 3, "accepted")
        self.assertEqual(self.probe.call_count, 1)

    def test_failed_retry_and_integrity(self):
        original, _ = self.job()
        before = (original / "manifest.json").read_bytes()
        real_render = self.render.side_effect
        self.render.side_effect = OSError("disk full")
        with self.assertRaisesRegex(ValueError, "Failure log"):
            self.job(threshold=77)
        self.assertEqual(before, (original / "manifest.json").read_bytes())
        self.assertEqual(len(list((self.root/"failures").glob("*.log"))), 1)
        self.assertFalse(list(self.root.glob(".stage-*")))
        self.render.side_effect = real_render
        fresh, cached = self.job(threshold=77)
        self.assertNotEqual(original, fresh)
        self.assertFalse(cached)
        (original / "clip-01.mp4").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "artifact changed"):
            self.job()

    def test_parallel_writer_is_refused(self):
        folder, _ = self.job()
        with jobs.job_lock(self.root, folder.name), self.assertRaisesRegex(ValueError, "busy"):
            review(folder, 1, "accepted")

    def test_zero_results(self):
        self.selection.return_value = ([], [], 0)
        folder, _ = self.job()
        self.assertEqual(review(folder)["status"], "no_highlights")
        self.render.assert_not_called()

    def test_input_rejection(self):
        with self.assertRaisesRegex(ValueError, "local MP4"):
            jobs.process(self.model, self.root, self.model, CONFIG)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.job(max_input_seconds=20)


if __name__ == "__main__":
    unittest.main()

