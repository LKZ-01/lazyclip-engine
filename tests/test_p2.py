import argparse
import importlib.util
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from lazyclip import destination, publishing, workflow, workflow_cli, youtube
from lazyclip.jobs import digest
from lazyclip.monitoring import Monitor
from lazyclip.monitor_cli import handle_monitor, monitor_arguments

SOURCE = "UC" + "a"*22
TARGET = "UC" + "b"*22
A,B,C = "oldVideo001","newVideo002","newVideo003"
REMOTE = "remoteID001"


def feed(*ids):
    return youtube.Feed(SOURCE,"Creator",tuple(youtube.Upload(key,key,"2026-11-%02dT00:00:00Z" % (20-index))
                                               for index,key in enumerate(ids)))


class Automation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.m = Monitor(self.root/"state")
        self.masters = self.root/"masters"
        self.masters.mkdir()
        self.input = patch.object(youtube,"read_feed",return_value=feed(B,A)).start()
        self.engine = patch("lazyclip.monitoring.process",side_effect=self.render).start()
        self.addCleanup(patch.stopall)
        self.client = Mock()
        self.client.begin.return_value = b"opaque-session"
        self.client.transfer.return_value = REMOTE
        self.client.inspect.return_value = self.processed()
        self.load = Mock(return_value=self.client)

    def processed(self,visibility="private"):
        return {"id":REMOTE,"snippet":{"channelId":TARGET},"status":{"privacyStatus":visibility,"uploadStatus":"processed"}}

    def render(self, path, out, model, settings):
        self.assertEqual(settings["max_clips"],1)
        folder = out/path.stem
        folder.mkdir(parents=True,exist_ok=True)
        clip = folder/"clip-01.mp4"
        clip.write_bytes(path.name.encode())
        manifest = {"clips":[{"file":clip.name,"title":"Judul","description":"Teks","hashtags":["#Tes"],
                              "review":"pending"}], "sha256":{clip.name:digest(clip)}}
        (folder/"manifest.json").write_text(json.dumps(manifest))
        return folder,False

    def setup_route(self,mode="queue"):
        return workflow.configure(self.m,SOURCE,self.masters,TARGET,mode)

    def work(self):
        return self.m.work(self.root/"weights",{"max_clips":3},self.root/"out")

    def queued(self,mode="queue"):
        (self.masters/(A+".mp4")).touch()
        self.setup_route(mode)
        self.assertTrue(self.work())
        return workflow.queue_status(self.m)[0]["id"]

    def publish(self,item=None,**kw):
        return publishing.publish(self.m,item,factory=self.load,**kw)

    def test_latest_eligible_and_subsequent_detection(self):
        self.queued()
        (self.masters/(B+".mp4")).touch()
        self.setup_route()
        self.assertFalse(self.work())
        self.input.return_value=feed(C,B,A)
        self.assertFalse(self.m.poll())
        self.assertFalse(self.work())
        original=self.masters/"creative name.mov"
        original.touch()
        self.m.receipt(SOURCE,C,original)
        self.assertTrue(self.work())
        self.m=Monitor(self.m.state)
        self.assertFalse(self.m.poll())
        self.assertFalse(self.work())
        items=workflow.queue_status(self.m)
        self.assertEqual({r["video"] for r in items},{A,C})
        self.assertTrue(all(r["state"]=="queued" for r in items))
        self.assertEqual(self.engine.call_count,2)

    def test_newest_ready_and_late_backfill(self):
        self.setup_route()
        self.assertFalse(self.work())
        for key in (A,B):
            (self.masters/(key+".mp4")).touch()
        self.assertTrue(self.work())
        self.assertFalse(self.work())
        self.assertEqual(workflow.queue_status(self.m)[0]["video"],B)

    def test_setup_is_atomic_on_failed_consent(self):
        with self.assertRaises(ValueError):
            workflow.configure(self.m,SOURCE,self.masters,TARGET,connect=Mock(side_effect=ValueError("wrong channel")))
        self.assertFalse(self.m.channels())

    def test_queue_mode_private_preview_edit_and_test_upload(self):
        item=self.queued()
        self.assertIsNone(self.publish())
        publishing.edit(self.m,item,"Judul baru","")
        preview=self.publish(item,dry_run=True)
        self.assertEqual(preview["metadata"]["snippet"]["title"],"Judul baru")
        self.assertEqual(preview["metadata"]["status"]["privacyStatus"],"private")
        self.load.assert_not_called()
        self.assertEqual(self.publish(item,private_test=True)["state"],"published")
        self.assertEqual(self.publish(item,private_test=True)["remote_id"],REMOTE)
        self.client.transfer.assert_called_once()
        with self.assertRaises(ValueError):
            publishing.edit(self.m,item,"Terlambat",None)

    def test_revocation_and_rebinding_block_existing_item(self):
        item=self.queued("public")
        self.m.bind(SOURCE,None)
        self.assertIsNone(self.publish())
        with self.assertRaisesRegex(ValueError,"Izin"):
            self.publish(item,private_test=True)
        self.setup_route("public")
        self.assertIsNone(self.publish())
        self.load.assert_not_called()

    def test_enabling_public_does_not_promote_existing_queue(self):
        self.queued()
        self.setup_route("public")
        self.assertIsNone(self.publish())
        self.load.assert_not_called()

    def test_dry_run_cycle_suppresses_even_opted_in_uploads(self):
        self.queued("public")
        parser=argparse.ArgumentParser()
        monitor_arguments(parser.add_subparsers(dest="command"))
        args=parser.parse_args(["monitor","--state",str(self.m.state),"once","--dry-run"])
        with patch.object(publishing,"publish") as dispatch:
            self.assertEqual(handle_monitor(args,parser),0)
            dispatch.assert_not_called()
        self.assertEqual(workflow.queue_status(self.m)[0]["state"],"queued")

    def test_public_requires_two_consents_through_cli(self):
        parser=argparse.ArgumentParser()
        workflow_cli.arguments(parser.add_subparsers(dest="action"))
        args=parser.parse_args(["setup",SOURCE,"--masters",str(self.masters),"--destination",TARGET,
                                "--authorized","--delivery","public"])
        with self.assertRaisesRegex(ValueError,"allow-unattended"):
            workflow_cli.setup(self.m,args)
        args.allow_unattended=True
        with self.assertRaisesRegex(ValueError,"confirm-public"):
            workflow_cli.setup(self.m,args)
        args.confirm_public=TARGET
        with patch.object(destination.YouTube,"load") as load:
            workflow_cli.setup(self.m,args)
            load.return_value.verify.assert_called_once_with(TARGET)
        (self.masters/(A+".mp4")).touch()
        self.work()
        self.client.inspect.return_value=self.processed("public")
        self.assertEqual(self.publish()["privacy"],"public")

    def test_retry_resumes_same_session_after_lost_response(self):
        item=self.queued("private")
        self.client.transfer.side_effect=[TimeoutError("lost reply"),REMOTE]
        self.assertEqual(self.publish()["state"],"retry")
        self.assertIsNone(self.publish())
        publishing.retry(self.m,item)
        self.assertEqual(self.publish()["state"],"published")
        self.client.begin.assert_called_once()
        self.assertEqual(self.client.transfer.call_count,2)
        with self.m.db() as db:
            self.assertIn("lost reply",[r[0] for r in db.execute("SELECT detail FROM publication_events")])

    def test_remote_processing_and_uncertainty_never_reupload(self):
        item=self.queued("private")
        self.client.inspect.side_effect=[None,self.processed()]
        self.assertEqual(self.publish()["state"],"checking")
        publishing.retry(self.m,item)
        self.assertEqual(self.publish()["state"],"published")
        self.client.transfer.assert_called_once()

    def test_expired_session_requires_reconciliation(self):
        item=self.queued("private")
        self.client.transfer.side_effect=destination.Uncertain("expired")
        self.assertEqual(self.publish()["state"],"uncertain")
        self.assertIsNone(self.publish())
        with self.assertRaises(ValueError):
            publishing.retry(self.m,item)

    def test_wrong_account_integrity_and_rejection(self):
        item=self.queued("private")
        self.client.verify.side_effect=ValueError("wrong account")
        self.assertEqual(self.publish()["state"],"failed")
        self.client.begin.assert_not_called()
        row=workflow.queue_status(self.m)[0]
        manifest=Path(row["job"])/"manifest.json"
        data=json.loads(manifest.read_text())
        data["clips"][0]["review"]="rejected"
        manifest.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            self.publish(item,dry_run=True)
        data["clips"][0]["review"]="pending"
        manifest.write_text(json.dumps(data))
        (manifest.parent/row["filename"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.publish(item,dry_run=True)

    def test_p1_database_upgrade_keeps_old_rows(self):
        self.m.add(SOURCE)
        with sqlite3.connect(self.m.state/"channels.sqlite3") as db:
            for table in ("publication_events","publications","routes"):
                db.execute("DROP TABLE "+table)
        self.m=Monitor(self.m.state)
        self.assertEqual(len(self.m.uploads(SOURCE)),2)
        self.assertFalse(workflow.queue_status(self.m))

    def test_no_highlights_never_queue(self):
        (self.masters/(B+".mp4")).touch()
        self.setup_route("private")
        folder=self.root/"empty"
        folder.mkdir()
        (folder/"manifest.json").write_text('{"clips":[]}')
        self.engine.side_effect=None
        self.engine.return_value=(folder,False)
        self.assertTrue(self.work())
        self.assertFalse(workflow.queue_status(self.m))
        self.assertIsNone(self.publish())

    def test_forget_and_setup_cannot_resend_identical_clip(self):
        item=self.queued("private")
        self.assertEqual(self.publish()["state"],"published")
        self.m.forget(SOURCE)
        self.setup_route("private")
        self.assertTrue(self.work())
        self.assertNotEqual(workflow.queue_status(self.m)[0]["id"],item)
        self.assertEqual(self.publish()["state"],"uncertain")
        self.client.begin.assert_called_once()

    def test_private_test_never_escalates_on_transient_error(self):
        item=self.queued("public")
        self.client.begin.side_effect=[TimeoutError("timeout"),b"session2"]
        self.assertEqual(self.publish(item,private_test=True)["state"],"retry")
        publishing.retry(self.m,item)
        self.assertEqual(self.publish()["privacy"],"private")
        self.assertEqual(self.client.begin.call_args.args[0]["status"]["privacyStatus"],"private")


class Transport(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("google_auth_oauthlib") and importlib.util.find_spec("win32crypt"),
                         "Requires optional Windows publishing environment")
    def test_desktop_consent_dpapi_roundtrip(self):
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        fake=Credentials("mock-access",refresh_token="mock-refresh",client_id="mock-client",
                         client_secret="mock-secret",token_uri="https://oauth2.googleapis.com/token",
                         scopes=destination.SCOPES)
        config={"installed":{"client_id":"mock-client","client_secret":"mock-secret",
                "auth_uri":"https://accounts.google.com/o/oauth2/auth","token_uri":"https://oauth2.googleapis.com/token"}}
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            client_file=state/"test-client.json"
            client_file.write_text(json.dumps(config))
            mine=(200,{},json.dumps({"items":[{"id":TARGET}]}).encode())
            with patch.object(InstalledAppFlow,"run_local_server",return_value=fake) as consent, \
                    patch.object(destination.YouTube,"request",return_value=mine):
                destination.connect(state,client_file,TARGET)
                self.assertEqual(consent.call_args.kwargs["host"],"127.0.0.1")
            self.assertNotIn(b"mock-refresh",destination.token_path(state,TARGET).read_bytes())
            self.assertEqual(destination.YouTube.load(state,TARGET).credentials.refresh_token,"mock-refresh")

    def test_official_upload_request_and_resume_offset(self):
        client=destination.YouTube(None,None)
        url="https://www.googleapis.com/upload/youtube/v3/videos?upload_id=test"
        client.request=Mock(side_effect=[(200,{"location":url},b""),
                                         (308,{"range":"bytes=0-2"},b""),
                                         (201,{},json.dumps({"id":REMOTE}).encode())])
        with tempfile.TemporaryDirectory() as tmp, patch.object(destination,"protect",side_effect=lambda x:x), \
                patch.object(destination,"unprotect",side_effect=lambda x:x):
            path=Path(tmp)/"clip.mp4"
            path.write_bytes(b"abcdef")
            session=client.begin({"status":{"privacyStatus":"private"}},6)
            self.assertEqual(client.transfer(session,path),REMOTE)
        post,query,put=client.request.call_args_list
        self.assertIn("uploadType=resumable",post.args[1])
        self.assertEqual(query.args[3]["Content-Range"],"bytes */6")
        self.assertEqual((put.args[2],put.args[3]["Content-Range"]),(b"def","bytes 3-5/6"))

    def test_completed_probe_sends_no_bytes_and_expired_session_stops(self):
        client=destination.YouTube(None,None)
        client.request=Mock(side_effect=[(200,{},json.dumps({"id":REMOTE}).encode()),destination.RemoteError(410)])
        with tempfile.TemporaryDirectory() as tmp,patch.object(destination,"unprotect",return_value=b"https://www.googleapis.com/test"):
            path=Path(tmp)/"clip"
            path.write_bytes(b"test")
            self.assertEqual(client.transfer(b"s",path),REMOTE)
            with self.assertRaises(destination.Uncertain):
                client.transfer(b"s",path)
        self.assertTrue(all(c.args[2]==b"" for c in client.request.call_args_list))

    def test_wrong_mine_channel(self):
        client=destination.YouTube(None,None)
        client.request=Mock(return_value=(200,{},json.dumps({"items":[{"id":SOURCE}]}).encode()))
        with self.assertRaises(ValueError):
            client.verify(TARGET)

