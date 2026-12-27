"""A P2 route grants one source folder permission for one destination channel."""
from pathlib import Path
import time

from .jobs import job_lock
from .youtube import CHANNEL

SCHEMA = """
CREATE TABLE IF NOT EXISTS routes (
    channel TEXT PRIMARY KEY REFERENCES channels(id) ON DELETE CASCADE,
    destination TEXT NOT NULL, grant_time REAL NOT NULL, delivery TEXT NOT NULL,
    consent REAL NOT NULL, backfilled TEXT, audience TEXT
);
CREATE TABLE IF NOT EXISTS publications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    video TEXT NOT NULL REFERENCES uploads(id) ON DELETE CASCADE,
    destination TEXT NOT NULL, grant_time REAL NOT NULL, consent REAL NOT NULL,
    delivery TEXT NOT NULL, job TEXT NOT NULL, filename TEXT NOT NULL, sha256 TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued', tries INTEGER NOT NULL DEFAULT 0,
    due REAL NOT NULL DEFAULT 0, error TEXT, session BLOB, remote_id TEXT, privacy TEXT,
    title_override TEXT, description_override TEXT, checks INTEGER NOT NULL DEFAULT 0,
    UNIQUE(destination,sha256)
);
CREATE TABLE IF NOT EXISTS publication_events (
    item INTEGER NOT NULL REFERENCES publications(id) ON DELETE CASCADE,
    at REAL NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sent_fingerprints (
    fingerprint TEXT PRIMARY KEY, item INTEGER NOT NULL
);
"""


def configure(monitor, reference, directory, destination, delivery="queue", connect=None, audience=None):
    from . import youtube

    if not CHANNEL.fullmatch(destination) or delivery not in ("queue", "private", "unlisted", "public"):
        raise ValueError("Gunakan ID kanal tujuan dan mode pengiriman yang valid.")
    root = Path(directory).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Folder master tidak tersedia.")
    channel = youtube.resolve(reference)
    feed = youtube.read_feed(channel)
    if connect:
        connect(destination)
    # A running uploader or renderer completes before grants can change. Setup is atomic.
    with job_lock(monitor.state, "feeds"), job_lock(monitor.state, "worker"), monitor.db() as db:
        db.execute("BEGIN IMMEDIATE")
        monitor.record_in(db, feed, adding=True)
        monitor.bind_in(db, channel, str(root))
        grant = db.execute("SELECT granted FROM channels WHERE id=?", (channel,)).fetchone()[0]
        db.execute("""INSERT INTO routes(channel,destination,grant_time,delivery,consent,audience) VALUES(?,?,?,?,?,?)
                      ON CONFLICT(channel) DO UPDATE SET destination=excluded.destination,
                      grant_time=excluded.grant_time,delivery=excluded.delivery,
                      consent=MAX(routes.consent+0.000001,excluded.consent),audience=excluded.audience,
                      backfilled=CASE WHEN routes.grant_time=excluded.grant_time
                                 THEN routes.backfilled ELSE NULL END
                      WHERE routes.destination<>excluded.destination OR routes.grant_time<>excluded.grant_time
                      OR routes.delivery<>excluded.delivery OR routes.audience IS NOT excluded.audience""",
                   (channel,destination,grant,delivery,time.time(),audience))
        backfill(db, monitor.resolve_master, channel)
    return channel


def backfill(db, resolve_master, channel=None):
    routes = db.execute("""SELECT r.channel FROM routes r JOIN channels c ON c.id=r.channel
                           WHERE r.backfilled IS NULL AND c.granted=r.grant_time
                           AND (? IS NULL OR r.channel=?)""", (channel,channel)).fetchall()
    for route in routes:
        rows = db.execute("""SELECT u.id,c.source,m.relative_path FROM uploads u
                             JOIN channels c ON u.channel=c.id
                             LEFT JOIN masters m ON m.channel=u.channel AND m.video=u.id
                             WHERE u.channel=? AND u.status='history' AND u.published IS NOT NULL
                             ORDER BY u.published DESC,u.id""", (route["channel"],)).fetchall()
        for row in rows:
            try:
                master = resolve_master(row)
            except (ValueError, OSError) as exc:
                db.execute("UPDATE uploads SET error=? WHERE id=?", (str(exc),row["id"]))
                continue
            if master:
                db.execute("UPDATE uploads SET status='waiting',error=NULL WHERE id=?", (row["id"],))
                db.execute("UPDATE routes SET backfilled=? WHERE channel=?", (row["id"],route["channel"]))
                break


def queue_clip(db, row, route, folder, manifest):
    clip, = manifest["clips"]
    filename = clip["file"]
    result = db.execute("""INSERT INTO publications(channel,video,destination,grant_time,consent,delivery,
                           job,filename,sha256) VALUES(?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(destination,sha256) DO NOTHING""",
                        (row["channel"],row["id"],route["destination"],route["grant_time"],route["consent"],
                         route["delivery"],str(folder),filename,manifest["sha256"][filename]))
    if result.rowcount:
        db.execute("INSERT INTO publication_events VALUES(?,?,?,?)",
                   (result.lastrowid,time.time(),"queued",row["id"]))


def route_status(monitor):
    with monitor.db() as db:
        rows = [dict(row) for row in db.execute("""SELECT c.id,c.title,c.source,r.destination,r.backfilled,
                r.delivery,CASE WHEN c.source IS NULL THEN 'metadata_only'
                WHEN r.channel IS NULL THEN 'P1_master' WHEN c.granted<>r.grant_time THEN 'setup_required'
                ELSE 'authorized_master' END AS source_access,c.error AS feed_error
                FROM channels c LEFT JOIN routes r ON r.channel=c.id ORDER BY c.title""")]
    for row in rows:
        row["folder_available"] = bool(row["source"] and Path(row["source"]).is_dir())
    return rows


def queue_status(monitor):
    with monitor.db() as db:
        return [dict(row) for row in db.execute("""SELECT p.id,p.video,p.destination,p.delivery,p.state,
                p.tries,p.error,p.remote_id,p.job,p.filename,p.privacy,
                CASE WHEN p.grant_time IS NOT c.granted OR p.destination IS NOT r.destination THEN 'access_changed'
                     WHEN p.consent IS NOT r.consent THEN 'previous_configuration'
                     WHEN p.delivery='queue' THEN 'manual_private_test' ELSE 'unattended' END AS dispatch
                FROM publications p JOIN channels c ON c.id=p.channel LEFT JOIN routes r ON r.channel=p.channel
                ORDER BY p.id DESC""")]

