"""Run a local authorized P2 demonstration. Only the YouTube feed is substituted."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

from lazyclip import publishing, workflow, youtube
from lazyclip.jobs import check_artifacts, read_json
from lazyclip.media import probe, run, tool
from lazyclip.monitoring import Monitor
from lazyclip.__main__ import main

SOURCE = "UC"+"s"*22
DESTINATION = "UC"+"d"*22
DEMO_ID = "P0demoVideo"


def demonstrate(out):
    original = Path(__file__).resolve().parent / "evidence" / "source.mp4"
    out.mkdir(exist_ok=True, parents=True)
    metadata = youtube.Feed(SOURCE,"Local authorized fixture",(
        youtube.Upload(DEMO_ID,"P0 original narration","2026-11-18T00:00:00+00:00"),))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        masters = root/"masters"
        masters.mkdir()
        shutil.copyfile(original, masters/(DEMO_ID+".mp4"))
        monitor = Monitor(root/"monitor")
        def command(*words):
            argv = ["lazyclip","monitor","--state",str(monitor.state),"--out",str(out/"jobs"),"--language","en",*words]
            with patch.object(sys,"argv",argv):
                if main() != 0:
                    raise RuntimeError("P2 CLI did not complete")
        with patch.object(youtube,"read_feed",return_value=metadata):
            command("setup",SOURCE,"--masters",str(masters),"--authorized","--destination",DESTINATION)
            command("once","--dry-run")
            command("once","--dry-run")
        items = workflow.queue_status(monitor)
        assert len(items) == 1 and items[0]["state"] == "queued"
        preview = publishing.publish(monitor,items[0]["id"],dry_run=True)
        assert publishing.publish(monitor) is None
        video = Path(preview["file"])
        manifest = read_json(video.parent/"manifest.json")
        check_artifacts(video.parent,manifest)
        media = probe(video)
        assert len(manifest["clips"]) == 1 and media["video"]["width"] == 1080 and media["video"]["height"] == 1920
        run([tool("ffmpeg"),"-v","error","-nostdin","-xerror","-i",str(video),"-f","null","-"])
        preview["file"] = str(video.relative_to(out).as_posix())
        evidence = {"source":"Original P0 test video (Windows speech and FFmpeg picture).",
                    "youtube_feed":"mock", "oauth":"not connected","remote_uploads":0,"queue_state":items[0]["state"],
                    "repeat_poll_duplicate_count":0,"preview":preview,"duration_seconds":media["duration"],
                    "codec":[media["video"]["codec_name"],media["audio"]["codec_name"]],
                    "selector":manifest["clips"][0]["selector"],"warnings":manifest["warnings"],"full_decode":"pass"}
        (out/"result.json").write_text(json.dumps(evidence,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        print(json.dumps(evidence,indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=Path("evidence/p2"))
    demonstrate(parser.parse_args().out.resolve())

