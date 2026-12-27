"""One-time authorized workflow setup and explicit publishing controls."""
import json
from pathlib import Path

from . import destination, publishing, workflow


def arguments(commands):
    setup = commands.add_parser("setup", help="Connect an authorized source and configure one destination")
    setup.add_argument("reference", help="YouTube channel URL, UC ID or @handle")
    setup.add_argument("--masters", type=Path, required=True)
    setup.add_argument("--destination", required=True, help="Expected UC ID of the destination")
    setup.add_argument("--authorized", action="store_true", required=True,
                       help="I can edit the supplied masters and distribute clips to this destination")
    setup.add_argument("--client-secrets", type=Path, help="Google Desktop OAuth client JSON")
    setup.add_argument("--delivery", choices=("queue","private","unlisted","public"), default="queue")
    setup.add_argument("--allow-unattended", action="store_true", help="Upload future eligible clips automatically")
    setup.add_argument("--confirm-public", metavar="DESTINATION_UC_ID", help="Explicit unattended public opt-in")
    setup.add_argument("--audience", choices=("kids","general"), help="Audience declaration for this source")
    setup.add_argument("--watch", action="store_true", help="Start monitoring immediately after setup")
    commands.add_parser("status", help="Show source access and publishing queue as JSON")
    for name, help_text in (("dry-run","Preview the queued file, metadata, target and visibility offline"),
                            ("metadata","Edit a queued title or description before uploading"),
                            ("private-test","Send only this queued clip to the configured destination as private"),
                            ("retry-publish","Release a failed item for retry without replacing its session"),
                            ("publish-log","Read persisted publishing events for an item")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("item",type=int)
        if name == "metadata":
            cmd.add_argument("--title")
            cmd.add_argument("--description")
        if name == "private-test":
            cmd.add_argument("--confirm-upload",action="store_true")
            cmd.add_argument("--dry-run",action="store_true")


def show(data):
    print(json.dumps(data,ensure_ascii=True,indent=2))


def setup(monitor,args):
    if args.delivery != "queue" and not args.allow_unattended:
        raise ValueError("Otomasi upload memerlukan --allow-unattended.")
    if args.delivery == "public" and args.confirm_public != args.destination:
        raise ValueError("Mode publik juga memerlukan --confirm-public berisi ID kanal tujuan.")
    def connect(channel):
        if args.client_secrets:
            destination.connect(monitor.state,args.client_secrets,channel)
        elif args.delivery != "queue":
            destination.YouTube.load(monitor.state,channel).verify(channel)
    channel = workflow.configure(monitor,args.reference,args.masters,args.destination,args.delivery,connect,args.audience)
    show({"source":channel,"destination":args.destination,"delivery":args.delivery,
          "worker":"starting" if args.watch else "run watch or once"})
    return channel


def handle(monitor,args):
    if args.action == "status":
        show({"sources":workflow.route_status(monitor),"publications":workflow.queue_status(monitor)})
    elif args.action == "publish-log":
        with monitor.db() as db:
            show([dict(row) for row in db.execute("SELECT at,state,detail FROM publication_events WHERE item=? ORDER BY rowid",
                                                  (args.item,))])
    elif args.action == "retry-publish":
        publishing.retry(monitor,args.item)
    elif args.action == "metadata":
        publishing.edit(monitor,args.item,args.title,args.description)
    else:
        if args.action == "private-test" and not args.dry_run and not args.confirm_upload:
            raise ValueError("Uji privat nyata memerlukan --confirm-upload untuk item yang dipilih.")
        result = publishing.publish(monitor,args.item,dry_run=args.action=="dry-run" or getattr(args,"dry_run",False),
                                    private_test=args.action=="private-test")
        show(result)
        return int(result.get("state") in ("uncertain","failed","retry"))
    return 0

