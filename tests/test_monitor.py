import json
import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lazyclip import youtube
from lazyclip.jobs import job_lock
from lazyclip.monitor_cli import Service
from lazyclip.monitoring import Monitor, display_state, master_path

CH = "UC" + "a" * 22
OTHER = "UC" + "b" * 22
OLD, NEW = "0123456789a", "-testclip_2"


def feed(*videos, channel=CH, title="Creator"):
    return youtube.Feed(channel, title, tuple(youtube.Upload(id, "Video " + id, "2026-11-18T00:00:00Z") for id in videos))


class Discovery(unittest.TestCase):
    def test_urls(self):
        for value in [CH, "https://www.youtube.com/channel/"+CH+"/videos?x=1", "youtube.com/channel/"+CH]:
            self.assertEqual(youtube.identifier(value), CH)
        self.assertEqual(youtube.identifier("https://m.youtube.com/@p%C3%A9che/streams"), "@péche")
        for value in ["https://example.com/@handle", "https://youtube.com@elsewhere/@x",
                      "https://youtube.com/watch?v=x", "https://youtube.com/channel/bad", "../../video"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                youtube.identifier(value)

    def test_handle_uses_official_endpoint(self):
        with patch.dict(os.environ, {"YOUTUBE_API_KEY":"test-local"}), patch.object(youtube, "fetch",
                return_value=json.dumps({"items":[{"id":CH}]}).encode()) as request:
            self.assertEqual(youtube.resolve("@channel"), CH)
            url, headers = request.call_args.args
            self.assertTrue(url.startswith("https://www.googleapis.com/youtube/v3/channels?"))
            self.assertIn("forHandle=%40channel", url)
            self.assertNotIn("test-local", url)
            self.assertEqual(headers["X-Goog-Api-Key"], "test-local")
        with patch.dict(os.environ, {"YOUTUBE_API_KEY":""}), self.assertRaisesRegex(ValueError,"YOUTUBE_API_KEY"):
            youtube.resolve("@channel")

    def test_feed_schema_and_identity(self):
        xml = (f'<feed xmlns="{youtube.NS["a"]}" xmlns:yt="{youtube.NS["yt"]}"><title>Name</title>'
               f'<yt:channelId>{CH[2:]}</yt:channelId><entry><yt:videoId>{NEW}</yt:videoId>'
               f'<yt:channelId>{CH}</yt:channelId><title>Title</title><published>2026-11-18T12:00:00Z</published>'
               '</entry></feed>').encode()
        with patch.object(youtube,"fetch",return_value=xml):
            self.assertEqual(youtube.read_feed(CH).uploads[0].video_id,NEW)
            with self.assertRaises(ValueError):
                youtube.read_feed(OTHER)
        with patch.object(youtube,"fetch",return_value=xml.replace(NEW.encode(), b"../../")), self.assertRaises(ValueError):
            youtube.read_feed(CH)


class QueueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.monitor = Monitor(self.root / "state")
        self.source = self.root / "masters"
        self.source.mkdir()
        self.result = self.root / "fake-job"
        self.result.mkdir()
        (self.result / "manifest.json").write_text('{"clips":[{}]}')
        mock = patch("lazyclip.monitoring.process", return_value=(self.result, False))
        self.process = mock.start()
        self.addCleanup(mock.stop)
        with patch.object(youtube,"read_feed",return_value=feed(OLD)):
            self.monitor.add(CH)
        self.update(feed(NEW, OLD))

    def update(self, data):
        with patch.object(youtube,"read_feed",return_value=data):
            self.assertFalse(self.monitor.poll())

    def row(self, id=NEW):
        return next(r for r in self.monitor.uploads(CH) if r["id"] == id)

    def work(self):
        return self.monitor.work(self.root/"model", {"test":True}, self.root/"jobs")

    def bind(self):
        self.monitor.bind(CH,self.source)

    def test_baseline_poll_restart_public_only(self):
        self.update(feed(NEW, OLD))
        self.monitor = Monitor(self.monitor.state)
        self.assertEqual(len(self.monitor.uploads(CH)),2)
        self.assertEqual(self.row(OLD)["status"],"history")
        self.assertEqual(display_state(self.row()),"Menunggu izin sumber")
        self.assertFalse(self.work())
        self.process.assert_not_called()
        with patch.object(youtube,"read_feed",return_value=feed(NEW, OLD)):
            self.monitor.add(CH)
        self.assertEqual(self.row()["status"],"waiting")

    def test_automatic_master_and_dedup(self):
        self.bind()
        self.assertFalse(self.work())
        (self.source/(NEW+".mp4.partial")).touch()
        self.assertFalse(self.work())
        master=self.source/(NEW+".mp4")
        master.touch()  # Path test only. P0 is a spy, no synthetic video is made.
        self.assertTrue(self.work())
        self.assertEqual(self.process.call_args.args[0],master)
        self.assertEqual(self.row()["job"],str(self.result))
        self.assertEqual(Path(self.row()["used_master"]),master.resolve())
        self.assertIsNotNone(self.row()["authorized_at"])
        self.update(feed(NEW,OLD))
        self.assertFalse(self.work())
        self.process.assert_called_once()

    def test_receipt_before_discovery_and_revocation(self):
        self.bind()
        original=self.source/"nama asli.mov"
        original.touch()
        later="abc01234567"
        self.monitor.receipt(CH,later,original)
        self.monitor.receipt(CH,later,original)
        self.assertFalse(self.work())
        self.update(feed(later,NEW,OLD))
        self.assertTrue(self.work())
        self.assertEqual(self.process.call_args.args[0],original)
        self.monitor.bind(CH,None)
        (self.source/(NEW+".mp4")).touch()
        self.assertFalse(self.work())
        self.assertEqual(self.row(later)["status"],"review")

    def test_scope_and_ambiguous_mapping(self):
        self.bind()
        outside=self.root/"not-licensed.mp4"
        outside.touch()
        with self.assertRaises(ValueError):
            self.monitor.receipt(CH,NEW,outside)
        with self.assertRaises(ValueError):
            master_path({"source":str(self.source),"id":NEW,"relative_path":"../not-licensed.mp4"})
        for ext in [".mov",".mp4"]:
            (self.source/(NEW+ext)).touch()
        self.assertTrue(self.work())
        self.assertEqual(self.row()["status"],"retry")
        self.process.assert_not_called()
        self.monitor.receipt(CH,NEW,self.source/(NEW+".mov"))
        self.monitor.enqueue(NEW)
        self.assertTrue(self.work())
        self.assertEqual(self.process.call_args.args[0].suffix,".mov")

    def test_error_backoff_manual_retry_and_no_highlights(self):
        self.bind()
        (self.source/(NEW+".mp4")).touch()
        self.process.side_effect=ValueError("bad stream")
        for attempt in range(1,4):
            self.assertTrue(self.work())
            self.assertEqual(self.row()["attempts"],attempt)
            self.assertFalse(self.work())
            with self.monitor.db() as db:
                db.execute("UPDATE uploads SET due=0 WHERE id=?",(NEW,))
        self.assertEqual(self.row()["status"],"failed")
        self.monitor.enqueue(NEW)
        self.process.side_effect=None
        (self.result/"manifest.json").write_text('{"clips":[]}')
        self.assertTrue(self.work())
        self.assertEqual(self.row()["status"],"no_highlights")
        self.assertIsNone(self.row()["error"])

    def test_worker_lock_and_recovery(self):
        self.bind()
        (self.source/(NEW+".mp4")).touch()
        with self.monitor.db() as db:
            db.execute("UPDATE uploads SET status='processing' WHERE id=?", (NEW,))
        with job_lock(self.monitor.state,"worker"), self.assertRaisesRegex(ValueError,"busy"):
            self.work()
        self.assertTrue(self.work())
        self.assertEqual(self.row()["status"],"review")
        self.process.assert_called_once()

    def test_feed_failure_gap_and_changed_metadata(self):
        with patch.object(youtube,"read_feed",side_effect=ValueError("YouTube HTTP 503")):
            self.assertTrue(self.monitor.poll())
        self.assertIn("503",self.monitor.channels()[0]["error"])
        self.assertEqual(len(self.monitor.uploads(CH)),2)
        self.update(feed("qwerty98765"))
        self.assertTrue(self.monitor.channels()[0]["warning"])
        self.assertIsNone(self.monitor.channels()[0]["error"])
        self.update(youtube.Feed(CH,"Updated",(youtube.Upload(NEW,"Changed","2026-11-18T10:00:00Z"),)))
        self.assertEqual(self.row()["title"],"Changed")
        self.assertEqual(self.row()["status"],"waiting")

    def test_forget_only_removes_local_subscription(self):
        self.bind()
        master=self.source/(NEW+".mp4")
        master.touch()
        self.monitor.receipt(CH,NEW,master)
        self.work()
        self.monitor.forget(CH)
        self.assertFalse(self.monitor.channels())
        self.assertFalse(self.monitor.uploads(CH))
        self.assertTrue(master.is_file())
        self.assertTrue((self.result/"manifest.json").is_file())

    def test_old_metadata_expiry_preserves_queue(self):
        with self.monitor.db() as db:
            db.execute("UPDATE uploads SET refreshed=1")
        self.monitor.expire()
        self.assertIsNone(self.row()["title"])
        self.assertEqual(self.row()["status"],"waiting")

    def test_watch_loop_detects_new_upload_and_dispatches_without_manual_queue(self):
        fresh = "live_new123"
        self.bind()
        (self.source / (fresh + ".mp4")).touch()
        dispatched = threading.Event()
        errors = []
        def processed(*args):
            dispatched.set()
            return self.result, False
        self.process.side_effect = processed
        args = SimpleNamespace(interval=300, whisper_model=self.root/"model", out=self.root/"jobs")
        service = Service(self.monitor, args, {}, errors.append)
        with patch.object(youtube, "read_feed", return_value=feed(fresh, NEW, OLD)):
            service.start()
            try:
                self.assertTrue(dispatched.wait(8))
            finally:
                service.close()
        self.assertEqual(errors, [])
        self.assertEqual(self.row(fresh)["status"], "review")
        self.process.assert_called_once()

