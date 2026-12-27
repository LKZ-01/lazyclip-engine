"""Install pinned Windows x64 media tools in the per-user LazyClip directory."""
import hashlib
import os
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "LazyClipEngine"
TOOLS = ROOT / "tools-v1"
ASSETS = [
    ("ffmpeg", "https://github.com/GyanD/codexffmpeg/releases/download/8.0.1/ffmpeg-8.0.1-essentials_build.zip",
     "e2aaeaa0fdbc397d4794828086424d4aaa2102cef1fb6874f6ffd29c0b88b673"),
    ("whisper", "https://github.com/ggml-org/whisper.cpp/releases/download/v1.8.2/whisper-bin-x64.zip",
     "b1514ebc099765e39fa37eb780b92a140a94c86bb0b3b3d98226b38825979732"),
    ("ggml-base.bin", "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin",
     "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"),
]


def install():
    ROOT.mkdir(parents=True, exist_ok=True)
    if TOOLS.exists():
        print(f"Already installed: {TOOLS}")
        return
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        folder = Path(tmp) / "bundle"
        folder.mkdir()
        for name, url, expected in ASSETS:
            print(f"Downloading {name}", flush=True)
            archive = Path(tmp) / "download"
            digest = hashlib.sha256()
            with urllib.request.urlopen(url, timeout=120) as response, archive.open("wb") as out:
                while block := response.read(1024 * 1024):
                    digest.update(block)
                    out.write(block)
            if digest.hexdigest() != expected:
                raise ValueError(f"Checksum mismatch for {name}")
            if name.endswith(".bin"):
                archive.rename(folder / name)
                continue
            with zipfile.ZipFile(archive) as package:
                for item in package.infolist():
                    filename = Path(item.filename).name
                    if filename in {"ffmpeg.exe", "ffprobe.exe", "whisper-cli.exe"} or filename.lower().endswith(".dll"):
                        with package.open(item) as src, (folder / filename).open("wb") as dst:
                            shutil.copyfileobj(src, dst)
        for name in ("ffmpeg.exe", "ffprobe.exe", "whisper-cli.exe", "ggml-base.bin"):
            if not (folder / name).is_file():
                raise ValueError(f"Missing asset: {name}")
        folder.rename(TOOLS)
    print(TOOLS)


if __name__ == "__main__":
    install()
