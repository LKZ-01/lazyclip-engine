"""Probe the actual streams, normalize audio and render the selected intervals."""
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import textwrap

from setup_tools import TOOLS

FORMATS = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
DEMUXERS = "mov,matroska,webm"


def tool(name):
    override = os.getenv("LAZYCLIP_" + name.upper().replace("-", "_"))
    if override:
        path = Path(override)
    else:
        path = TOOLS / (name + ".exe")
        if not path.is_file():
            path = Path(shutil.which(name) or path)
    if not path.is_file():
        raise ValueError(f"Missing {name}. Run python setup_tools.py or set its LAZYCLIP override.")
    return str(path.resolve())


def run(args, cwd=None):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, cwd=cwd,
                            encoding="utf-8", errors="replace", timeout=7200)
    if result.returncode:
        raise ValueError(f"{Path(args[0]).name} failed ({result.returncode}): {result.stderr[-1800:]}")
    return result.stdout


def probe(path):
    data = json.loads(run([tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
                           "-format_whitelist", DEMUXERS, "-show_format", "-show_streams",
                           "-of", "json", str(path)]))
    duration = float(data["format"].get("duration", 0))
    video = next((s for s in data["streams"] if s["codec_type"] == "video"
                  and not s["disposition"].get("attached_pic") and s.get("width", 0) > 0), None)
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    if not video or not audio or not math.isfinite(duration) or duration <= 0:
        raise ValueError("A finite-duration video with picture and audio streams is required.")
    return {"duration": duration, "format": data["format"]["format_name"], "video": video, "audio": audio}


def input_args(source):
    return ["-protocol_whitelist", "file", "-format_whitelist", DEMUXERS, "-i", str(source)]


def extract_audio(source, media, wav):
    run([tool("ffmpeg"), "-nostdin", "-v", "error", *input_args(source),
         "-map", f"0:{media['audio']['index']}", "-af", "aresample=async=1:first_pts=0",
         "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])


def srt_clock(seconds):
    millis = round(seconds * 1000)
    secs, ms = divmod(millis, 1000)
    mins, sec = divmod(secs, 60)
    hours, minute = divmod(mins, 60)
    return f"{hours:02}:{minute:02}:{sec:02},{ms:03}"


def subtitles(cues, start, end):
    entries = []
    for cue in cues:
        left, right = max(cue["start"], start), min(cue["end"], end)
        if right - left < .01:
            continue
        # Neutralize subtitle markup before passing user speech to libass.
        safe = cue["text"].translate(str.maketrans({"<": "‹", ">": "›", "{": "(", "}": ")", "\\": "/"}))
        lines = textwrap.fill(safe, width=27)
        entries.append(f"{len(entries)+1}\n{srt_clock(left-start)} --> {srt_clock(right-start)}\n{lines}\n")
    return "\n".join(entries)


def render(source, media, cues, clip, directory, index, height):
    name = f"clip-{index:02}"
    caption = directory / (name + ".srt")
    caption.write_text(subtitles(cues, clip["start"], clip["end"]), encoding="utf-8")
    width = height * 9 // 16
    seconds = clip["end"] - clip["start"]
    style = "FontName=Arial,FontSize=11,Bold=1,Outline=1,Shadow=0,MarginV=29,Alignment=2"
    vf = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,"
          f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,"
          f"subtitles={caption.name}:force_style='{style}'")
    output = directory / (name + ".mp4")
    run([tool("ffmpeg"), "-nostdin", "-v", "error", "-ss", str(clip["start"]), *input_args(source),
         "-t", f"{seconds:.3f}", "-map", f"0:{media['video']['index']}", "-map", f"0:{media['audio']['index']}",
         "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "128k", "-map_metadata", "-1", "-movflags", "+faststart", output.name], directory)
    info = probe(output)
    if (info["video"]["width"], info["video"]["height"], info["video"]["codec_name"],
        info["audio"]["codec_name"]) != (width, height, "h264", "aac") or abs(info["duration"] - seconds) > .25:
        raise ValueError(f"Rendered clip failed validation: {output.name}")
    for kind in ("video", "audio"):
        duration = float(info[kind].get("duration", 0))
        if not math.isfinite(duration) or abs(duration - seconds) > .25:
            raise ValueError(f"Incomplete {kind} stream in {output.name}")
    return output.name, caption.name

