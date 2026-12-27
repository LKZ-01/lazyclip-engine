"""Verify the delivered three-topic speech fixture against its rendered evidence."""
import argparse
import audioop
import math
import subprocess
from pathlib import Path

from lazyclip.jobs import check_artifacts, digest, read_json
from lazyclip.media import probe, run, subtitles, tool


def envelope(path, seconds, start=0):
    pcm = subprocess.check_output([tool("ffmpeg"), "-v", "error", "-nostdin", "-ss", str(start),
                                   "-i", str(path), "-t", str(seconds), "-vn", "-ar", "8000",
                                   "-ac", "1", "-f", "s16le", "-"])
    return [audioop.rms(pcm[i:i+320], 2) for i in range(0, len(pcm)-319, 320)]


def similarity(left, right):
    n = min(len(left), len(right))
    x, y = left[:n], right[:n]
    product = sum(a*b for a,b in zip(x,y))
    return product / math.sqrt(sum(v*v for v in x) * sum(v*v for v in y))


def verify(source, job):
    manifest = read_json(job / "manifest.json")
    check_artifacts(job, manifest)
    if digest(source) != manifest["identity"]["source_sha256"]:
        raise ValueError("Different source file")
    cues = read_json(job / "transcript.json")["cues"]
    clips = sorted(manifest["clips"], key=lambda c: c["start"])
    if len(clips) != 3 or manifest["warnings"]:
        raise ValueError("Expected three locally ranked highlights on this fixture")
    previous = 0
    for c in clips:
        video = job / c["file"]
        span = c["end"] - c["start"]
        media = probe(video)
        streams = (media["video"], media["audio"])
        if (streams[0]["width"],streams[0]["height"],streams[0]["codec_name"],streams[1]["codec_name"]) != (1080,1920,"h264","aac"):
            raise ValueError(f"Unexpected format in {video}")
        if any(abs(float(s["duration"])-span) > .25 for s in streams):
            raise ValueError(f"Unexpected stream length in {video}")
        if not previous <= c["start"] < c["end"] <= manifest["source_media"]["duration"] or c["selector"] != "ollama":
            raise ValueError("Invalid source intervals or selector")
        previous = c["end"]
        if (job / c["subtitles"]).read_text(encoding="utf-8") != subtitles(cues, c["start"], c["end"]):
            raise ValueError("Subtitle mapping differs from transcript")
        run([tool("ffmpeg"), "-v", "error", "-nostdin", "-xerror", "-i", str(video), "-f", "null", "-"])
        match = similarity(envelope(source, span, c["start"]), envelope(video, span))
        if match < .95:
            raise ValueError(f"Rendered speech differs from source window in {video}")
        print(f"{c['file']}  source={c['start']:.3f}..{c['end']:.3f}s  "
              f"mp4={media['duration']:.3f}s  audio envelope similarity={match:.4f}  full decode OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("job", type=Path)
    args = parser.parse_args()
    verify(args.source, args.job)

