import re
from pathlib import Path

from setup_tools import ROOT, TOOLS


def pipeline_arguments(parser):
    parser.add_argument("--out", type=Path, default=ROOT / "jobs")
    parser.add_argument("--whisper-model", type=Path, default=TOOLS / "ggml-base.bin")
    parser.add_argument("--model", default="qwen3.5:4b")
    parser.add_argument("--language", default="auto", help="Whisper language code, e.g. id, en, tr")
    parser.add_argument("--min-seconds", type=int, default=12)
    parser.add_argument("--max-seconds", type=int, default=35)
    parser.add_argument("--max-clips", type=int, default=3, choices=(1, 2, 3))
    parser.add_argument("--threshold", type=int, default=65)
    parser.add_argument("--height", type=int, default=1920, choices=(640, 1280, 1920))
    parser.add_argument("--ai-timeout", type=int, default=150, help="Ollama timeout per batch, seconds")
    parser.add_argument("--max-input-seconds", type=int, default=7200)


def pipeline_settings(args, parser):
    if not 1 <= args.min_seconds <= args.max_seconds <= 120:
        parser.error("Require 1 <= min-seconds <= max-seconds <= 120")
    if not 0 <= args.threshold <= 100 or min(args.ai_timeout, args.max_input_seconds) < 1:
        parser.error("Threshold must be 0-100 and time limits must be positive")
    if not re.fullmatch(r"[a-z]{2,3}|auto", args.language):
        parser.error("Invalid language code")
    if not re.fullmatch(r"[\w./:-]+", args.model) or "cloud" in args.model.lower():
        parser.error("Use a local Ollama model tag")
    keys = ("model", "language", "min_seconds", "max_seconds", "max_clips", "threshold",
            "height", "ai_timeout", "max_input_seconds")
    return {key: getattr(args, key) for key in keys}
