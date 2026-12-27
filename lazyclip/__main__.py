import argparse
import sqlite3
import subprocess
import sys
from pathlib import Path

from .options import pipeline_arguments, pipeline_settings
from .monitor_cli import monitor_arguments, handle_monitor
from .jobs import process
from .review import review


def main():
    parser = argparse.ArgumentParser(description="LazyClip Engine · local auto-clipping CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Process an authorized local video")
    run.add_argument("source", type=Path)
    run.add_argument("--authorized", action="store_true", required=True, help="I own or am licensed to reuse this source")
    pipeline_arguments(run)
    monitor_arguments(sub)
    rev = sub.add_parser("review", help="List clip paths or save a local decision")
    rev.add_argument("job", type=Path)
    rev.add_argument("--clip", type=int)
    rev.add_argument("--decision", choices=("accepted", "rejected", "pending"))
    args = parser.parse_args()
    try:
        if args.command == "monitor":
            return handle_monitor(args, parser)
        if args.command == "review":
            if (args.clip is None) != (args.decision is None):
                parser.error("Use --clip and --decision together")
            manifest = review(args.job, args.clip, args.decision)
            for c in manifest["clips"]:
                print(f"{c['number']}  [{c['review']}]  {c['title']}  ({c['score']}/100)\n  {args.job.resolve() / c['file']}")
            if not manifest["clips"]:
                print("No suitable highlights.")
        else:
            settings = pipeline_settings(args, parser)
            folder, cached = process(args.source, args.out, args.whisper_model, settings)
            print("Reused existing job." if cached else "Job complete.", file=sys.stderr)
            print(folder)
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, sqlite3.Error) as exc:
        print(f"LazyClip: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

