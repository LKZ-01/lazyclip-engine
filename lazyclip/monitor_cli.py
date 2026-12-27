import sqlite3
import sys
import threading
from pathlib import Path

from setup_tools import ROOT
from .monitoring import Monitor, display_state
from .options import pipeline_arguments, pipeline_settings
from . import publishing, workflow_cli


def monitor_arguments(sub):
    p = sub.add_parser("monitor", help="Open the local YouTube channel monitor")
    p.add_argument("--state", type=Path, default=ROOT / "monitor")
    p.add_argument("--interval", type=int, default=300, help="Feed polling interval in seconds (minimum 60)")
    pipeline_arguments(p)
    cmds = p.add_subparsers(dest="action")
    cmds.add_parser("desktop", help="Open the local panel and run the monitor")
    for name,help_text in (("watch","Monitor continuously until Ctrl+C"),("once","Poll and process available masters")):
        cmd = cmds.add_parser(name, help=help_text)
        cmd.add_argument("--dry-run",action="store_true",help="Run detection, clipping and queueing locally; suppress all uploads")
    workflow_cli.arguments(cmds)
    cmds.add_parser("list", help="List connected channels")
    add = cmds.add_parser("add", help="Discover a channel and load recent uploads")
    add.add_argument("reference")
    for name, message in [("uploads","List uploads and queue states"), ("bind","Connect an authorized master folder"),
                          ("unbind","Revoke future source access"), ("forget","Remove the local subscription and its queue"),
                          ("receipt","Register a completed original from an uploader's post-upload hook")]:
        cmd = cmds.add_parser(name, help=message)
        cmd.add_argument("channel", help="Canonical UC channel ID")
        if name == "bind":
            cmd.add_argument("directory", type=Path)
            cmd.add_argument("--authorized", action="store_true", required=True,
                             help="I am authorized to clip the masters supplied for this channel")
        if name == "receipt":
            cmd.add_argument("video", help="Video ID returned by your uploader")
            cmd.add_argument("file", type=Path)
    cmd = cmds.add_parser("queue", help="Queue a baseline upload or retry a failed upload")
    cmd.add_argument("video")


class Service:
    def __init__(self, monitor, args, settings, report):
        self.monitor, self.args, self.settings, self.report = monitor, args, settings, report
        self.stop = threading.Event()
        self.threads = []

    def _loop(self, action, interval):
        while not self.stop.is_set():
            try:
                more = action()
            except (ValueError, OSError, sqlite3.Error) as exc:
                self.report(str(exc))
                more = False
            self.stop.wait(.2 if more else interval)

    def poll(self):
        for error in self.monitor.poll():
            self.report(error)

    def work(self):
        worked = self.monitor.work(self.args.whisper_model, self.settings, self.args.out)
        sent = None if getattr(self.args,"dry_run",False) else publishing.publish(self.monitor)
        if sent:
            self.report(f"Publication {sent}")
        return worked or bool(sent)

    def start(self):
        for action, interval in ((self.poll, self.args.interval), (self.work, 5)):
            thread = threading.Thread(target=self._loop, args=(action, interval), name="monitor-" + action.__name__)
            thread.start()
            self.threads.append(thread)

    def close(self):
        self.stop.set()
        for thread in self.threads:
            thread.join()


def handle_monitor(args, parser):
    if args.interval < 60:
        parser.error("--interval minimal 60 detik.")
    settings = pipeline_settings(args, parser)
    monitor = Monitor(args.state)
    action = args.action or "desktop"
    if action == "setup":
        workflow_cli.setup(monitor,args)
        if not args.watch:
            return 0
        action = "watch"
    if action in ("status","dry-run","private-test","retry-publish","publish-log","metadata"):
        return workflow_cli.handle(monitor,args)
    if action == "desktop":
        from .panel import desktop
        desktop(monitor, args, settings)
    elif action == "add":
        channel = monitor.add(args.reference)
        print(channel)
        for row in monitor.uploads(channel):
            print(f"{row['published']}  {row['id']}  {row['title']}")
    elif action == "list":
        for row in monitor.channels():
            print(f"{row['id']}  {row['title']}  {row['source'] or 'Metadata publik'}  {row['error'] or row['warning'] or ''}")
    elif action == "uploads":
        for row in monitor.uploads(args.channel):
            print(f"{row['published'] or ''}  {row['id']}  {display_state(row)}  {row['title'] or ''}"
                  f"  {row['job'] or ''}  {row['error'] or ''}")
    elif action == "bind":
        monitor.bind(args.channel, args.directory)
    elif action == "unbind":
        monitor.bind(args.channel, None)
    elif action == "forget":
        monitor.forget(args.channel)
    elif action == "receipt":
        monitor.receipt(args.channel, args.video, args.file)
    elif action == "queue":
        monitor.enqueue(args.video)
    elif action == "once":
        failures = monitor.poll()
        for failure in failures:
            print(failure, file=sys.stderr)
        while monitor.work(args.whisper_model, settings, args.out):
            pass
        if not args.dry_run:
            while result := publishing.publish(monitor):
                workflow_cli.show(result)
                if result.get("error"):
                    failures.append(result["error"])
        return int(bool(failures))
    else:
        service = Service(monitor, args, settings, lambda msg: print(msg, file=sys.stderr, flush=True))
        print(f"Monitoring every {args.interval}s. Ctrl+C to stop.", flush=True)
        service.start()
        try:
            while not service.stop.wait(1):
                pass
        except KeyboardInterrupt:
            pass
        finally:
            service.close()
    return 0

