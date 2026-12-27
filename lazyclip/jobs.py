import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from datetime import datetime, timezone

from . import VERSION
from .media import FORMATS, extract_audio, probe, render
from .select import select
from .transcribe import transcribe


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while data := stream.read(1024 * 1024):
            h.update(data)
    return h.hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, data):
    file = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                       delete=False, suffix=".tmp")
    temp = Path(file.name)
    try:
        with file:
            json.dump(data, file, indent=2, ensure_ascii=False, allow_nan=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


@contextlib.contextmanager
def job_lock(root, key):
    # The OS releases the byte-range lock on exit, including after process termination.
    lock_dir = root / ".locks"
    lock_dir.mkdir(exist_ok=True, parents=True)
    with (lock_dir / (key + ".lock")).open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError(f"Job {key} is busy. Retry after the other command finishes.") from exc
        yield


def check_artifacts(folder, manifest):
    names = {"transcript.json"}
    for n, clip in enumerate(manifest["clips"], 1):
        for field, extension in (("file", ".mp4"), ("subtitles", ".srt")):
            name = f"clip-{n:02}{extension}"
            if clip[field] != name:
                raise ValueError("Invalid artifact reference in manifest")
            names.add(name)
    for name in names:
        if digest(folder / name) != manifest["sha256"][name]:
            raise ValueError(f"Job artifact changed: {name}. Use a separate --out to regenerate.")


def process(source, root, model_file, settings):
    source, root, model_file = source.resolve(), root.resolve(), model_file.resolve()
    if source.suffix.lower() not in FORMATS or not source.is_file():
        raise ValueError("Supply a local MP4, M4V, MOV, MKV or WebM file.")
    if not model_file.is_file():
        raise ValueError(f"Missing Whisper model {model_file}. Run python setup_tools.py.")
    source_hash = digest(source)
    identity = {"engine": VERSION, "source_sha256": source_hash, "whisper_sha256": digest(model_file),
                "settings": settings}
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:32]
    final = root / key
    with job_lock(root, key):
        if final.exists():
            manifest = read_json(final / "manifest.json")
            if manifest["identity"] != identity:
                raise ValueError("Existing job has an inconsistent identity")
            check_artifacts(final, manifest)
            return final, True
        with tempfile.TemporaryDirectory(dir=root, prefix=f".stage-{key}-") as staging:
            workspace = Path(staging)
            package = workspace / "result"
            package.mkdir()
            messages = []
            def log(message):
                stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
                messages.append(f"{stamp} {message}")
                print(message, file=sys.stderr, flush=True)
                (package / "process.log").write_text("\n".join(messages) + "\n", encoding="utf-8")
            try:
                log("Inspecting source streams")
                media = probe(source)
                if media["duration"] > settings["max_input_seconds"]:
                    raise ValueError("Source exceeds --max-input-seconds")
                wav = workspace / "audio.wav"
                log("Extracting mono 16 kHz speech audio")
                extract_audio(source, media, wav)
                log("Transcribing locally with whisper.cpp")
                cues, language = transcribe(wav, media["duration"], workspace, model_file, settings["language"])
                save_json(package / "transcript.json", {"language": language, "cues": cues})
                log(f"Ranking highlights from {len(cues)} timestamped cues")
                picks, warnings, count = select(cues, settings, log)
                artifacts = ["transcript.json"]
                clips = []
                for n, clip in enumerate(picks, 1):
                    log(f"Rendering clip {n} from {clip['start']:.3f} to {clip['end']:.3f} s")
                    video, captions = render(source, media, cues, clip, package, n, settings["height"])
                    clips.append({**clip, "number": n, "file": video, "subtitles": captions, "review": "pending"})
                    artifacts.extend([video, captions])
                if digest(source) != source_hash:
                    raise ValueError("Source changed during processing. Retry with a stable file.")
                manifest = {"schema": 1, "job": key, "identity": identity, "source_name": source.name,
                            "source_media": {k: media[k] for k in ("format", "duration")},
                            "source_streams": {k: media[k]["index"] for k in ("video", "audio")},
                            "language": language, "candidates_considered": count, "warnings": warnings, "clips": clips,
                            "status": "ready_for_review" if clips else "no_highlights",
                            "sha256": {name: digest(package / name) for name in artifacts}}
                save_json(package / "manifest.json", manifest)
                log(f"Completed with {len(clips)} clip(s)")
                package.rename(final)
            except Exception as exc:
                failure_dir = root / "failures"
                failure_dir.mkdir(exist_ok=True)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                path = failure_dir / f"{key}-{stamp}.log"
                path.write_text("\n".join(messages + [str(exc)]) + "\n", encoding="utf-8")
                raise ValueError(f"{exc}\nFailure log: {path}") from exc
    return final, False

