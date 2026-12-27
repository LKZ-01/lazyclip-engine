"""Persistent channel subscriptions, source agreements and upload queue."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import time

from .jobs import job_lock, process, read_json
from .media import FORMATS
from . import youtube, workflow

SCHEMA = """
CREATE TABLE IF NOT EXISTS channels (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, checked REAL, error TEXT,
    source TEXT, granted REAL, warning TEXT
);
CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY, channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    title TEXT, published TEXT, seen REAL NOT NULL, refreshed REAL NOT NULL,
    status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
    due REAL NOT NULL DEFAULT 0, error TEXT, job TEXT, used_master TEXT, authorized_at REAL
);
CREATE INDEX IF NOT EXISTS uploads_status ON uploads(status,due);
CREATE TABLE IF NOT EXISTS masters (
    channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE, video TEXT NOT NULL,
    relative_path TEXT NOT NULL, PRIMARY KEY(channel,video)
);
"""


class Monitor:
    def __init__(self, state, source_resolver=None):
        self.state = Path(state).resolve()
        self.resolve_master = source_resolver or master_path
        self.state.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA + workflow.SCHEMA)
        self.expire()

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.state / "channels.sqlite3", timeout=8)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def expire(self):
        cutoff = time.time() - 29 * 86400
        with self.db() as db:
            db.execute("UPDATE uploads SET title=NULL,published=NULL WHERE refreshed<? AND title IS NOT NULL", (cutoff,))
            db.execute("UPDATE channels SET title='' WHERE checked<? AND title<>''", (cutoff,))

    def channels(self):
        with self.db() as db:
            return db.execute("SELECT * FROM channels ORDER BY title,id").fetchall()

    def uploads(self, channel):
        with self.db() as db:
            return db.execute("""SELECT u.*, c.source FROM uploads u JOIN channels c ON c.id=u.channel
                                 WHERE channel=? ORDER BY seen DESC,published DESC,id""", (channel,)).fetchall()

    def add(self, value):
        channel = youtube.resolve(value)
        with job_lock(self.state, "feeds"):
            feed = youtube.read_feed(channel)
            self._record(feed, adding=True)
        return channel

    def _record(self, feed, adding=False):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.record_in(db, feed, adding)

    @staticmethod
    def record_in(db, feed, adding=False):
        now = time.time()
        channel = db.execute("SELECT checked FROM channels WHERE id=?", (feed.channel_id,)).fetchone()
        if not channel and not adding:
            return
        baseline = channel is None
        if baseline:
            db.execute("INSERT INTO channels(id,title) VALUES (?,?)", (feed.channel_id, feed.title))
        ids = [u.video_id for u in feed.uploads]
        warning = None
        if ids and not baseline:
            placeholders = ",".join("?" for _ in ids)
            previous = db.execute("SELECT 1 FROM uploads WHERE channel=? LIMIT 1", (feed.channel_id,)).fetchone()
            shared = db.execute(f"SELECT 1 FROM uploads WHERE channel=? AND id IN ({placeholders}) LIMIT 1",
                                (feed.channel_id, *ids)).fetchone()
            if previous and not shared:
                warning = "Seluruh jendela feed berganti. Ada kemungkinan unggahan terlewat."
        db.execute("""UPDATE channels SET title=?,checked=?,error=NULL,warning=COALESCE(?,warning)
                      WHERE id=?""", (feed.title, now, warning, feed.channel_id))
        for upload in feed.uploads:
            db.execute("""INSERT INTO uploads(id,channel,title,published,seen,refreshed,status)
                          VALUES (?,?,?,?,?,?,?)
                          ON CONFLICT(id) DO UPDATE SET title=excluded.title,published=excluded.published,
                          refreshed=excluded.refreshed WHERE uploads.channel=excluded.channel""",
                       (upload.video_id, feed.channel_id, upload.title, upload.published, now, now,
                        "history" if baseline else "waiting"))

    def poll(self):
        self.expire()
        failures = []
        with job_lock(self.state, "feeds"):
            for channel in self.channels():
                try:
                    self._record(youtube.read_feed(channel["id"]))
                except (ValueError, OSError) as exc:
                    failures.append(f"{channel['id']}: {exc}")
                    with self.db() as db:
                        db.execute("UPDATE channels SET error=? WHERE id=?", (str(exc), channel["id"]))
        return failures

    def bind(self, channel, directory):
        root = None
        if directory is not None:
            root = Path(directory).resolve(strict=True)
            if not root.is_dir():
                raise ValueError("Pilih folder master yang sudah ada.")
        with job_lock(self.state, "worker"), self.db() as db:
            self.bind_in(db, channel, str(root) if root else None)

    @staticmethod
    def bind_in(db, channel, path):
        old = db.execute("SELECT source FROM channels WHERE id=?", (channel,)).fetchone()
        if not old:
            raise ValueError("Kanal belum dipantau.")
        if old["source"] == path:
            return
        grant = None
        if path:
            # An old queued grant must stay revoked even if the Windows clock repeats or goes back.
            previous = db.execute("""SELECT MAX(grant_time) FROM (
                    SELECT grant_time FROM routes WHERE channel=?
                    UNION ALL SELECT grant_time FROM publications WHERE channel=?)""",(channel,channel)).fetchone()[0]
            grant = max(time.time(), (previous or 0) + .000001)
        db.execute("UPDATE channels SET source=?,granted=? WHERE id=?", (path,grant,channel))
        db.execute("DELETE FROM masters WHERE channel=?", (channel,))
        db.execute("""UPDATE uploads SET attempts=0,due=0,error=NULL,status='waiting'
                      WHERE channel=? AND status IN ('waiting','processing','retry','failed')""", (channel,))

    def forget(self, channel):
        with job_lock(self.state, "feeds"), job_lock(self.state, "worker"), self.db() as db:
            if not db.execute("DELETE FROM channels WHERE id=?", (channel,)).rowcount:
                raise ValueError("Kanal belum dipantau.")

    def enqueue(self, video):
        with self.db() as db:
            changed = db.execute("""UPDATE uploads SET status='waiting',error=NULL,due=0,attempts=0
                                    WHERE id=? AND status IN ('history','retry','failed')""", (video,)).rowcount
            if not changed:
                raise ValueError("Pilih video riwayat, retry, atau gagal.")

    def receipt(self, channel, video, filename):
        if not youtube.VIDEO.fullmatch(video):
            raise ValueError("ID video YouTube tidak valid.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT source FROM channels WHERE id=?", (channel,)).fetchone()
            if not row or not row["source"]:
                raise ValueError("Konfigurasikan dan izinkan folder master kanal terlebih dahulu.")
            root = Path(row["source"])
            path = Path(filename).resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in FORMATS:
                raise ValueError("Master harus berupa video dalam folder kanal yang diizinkan.")
            name = str(path.relative_to(root))
            existing = db.execute("SELECT relative_path FROM masters WHERE channel=? AND video=?", (channel, video)).fetchone()
            if existing and existing[0] != name:
                raise ValueError("ID video sudah dipasangkan dengan master lain.")
            db.execute("INSERT OR IGNORE INTO masters VALUES (?,?,?)", (channel, video, name))

    def work(self, model, settings, out):
        """Claim at most one ready master. OS lock serializes P0 and crash recovery."""
        with job_lock(self.state, "worker"):
            with self.db() as db:
                db.execute("UPDATE uploads SET status='retry',due=0,error='Worker terhenti' WHERE status='processing'")
                workflow.backfill(db, self.resolve_master)
                rows = db.execute("""SELECT u.*,c.source,c.granted,m.relative_path FROM uploads u
                      JOIN channels c ON u.channel=c.id LEFT JOIN masters m ON m.channel=u.channel AND m.video=u.id
                      WHERE u.status IN ('waiting','retry') AND c.source IS NOT NULL AND u.due<=?
                      ORDER BY u.seen,u.id""", (time.time(),)).fetchall()
            for row in rows:
                try:
                    path = self.resolve_master(row)
                    if path is None:
                        continue
                    with self.db() as db:
                        db.execute("""UPDATE uploads SET status='processing',attempts=attempts+1,error=NULL,
                                      used_master=?,authorized_at=? WHERE id=?""",
                                   (str(path),row["granted"],row["id"]))
                        route = db.execute("SELECT * FROM routes WHERE channel=? AND grant_time=?",
                                           (row["channel"],row["granted"])).fetchone()
                    clip_settings = {**settings, "max_clips": 1} if route else settings
                    folder, _ = process(path, out, model, clip_settings)
                    manifest = read_json(folder / "manifest.json")
                    with self.db() as db:
                        db.execute("UPDATE uploads SET status=?,job=?,error=NULL WHERE id=?",
                                   ("review" if manifest["clips"] else "no_highlights", str(folder), row["id"]))
                        if route and manifest["clips"]:
                            workflow.queue_clip(db,row,route,folder,manifest)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    tries = row["attempts"] + 1
                    with self.db() as db:
                        db.execute("UPDATE uploads SET status=?,attempts=?,due=?,error=? WHERE id=?",
                                   ("failed" if tries >= 3 else "retry", tries, time.time()+60*tries, str(exc), row["id"]))
                return True
        return False


def master_path(row):
    root = Path(row["source"])
    if not root.is_dir():
        return None
    if root.resolve() != root:
        raise ValueError("Lokasi folder master berubah. Hubungkan kembali folder.")
    if row["relative_path"]:
        files = [root / row["relative_path"]]
    else:
        files = [root / (row["id"] + ext) for ext in sorted(FORMATS)]
    matches = []
    for path in files:
        resolved = path.resolve()
        if not resolved.is_relative_to(root) or resolved.suffix.lower() not in FORMATS:
            raise ValueError("Master di luar folder atau format yang diizinkan.")
        if resolved.is_file():
            matches.append(resolved)
    if len(matches) > 1:
        raise ValueError("Beberapa master cocok. Daftarkan file yang tepat melalui receipt.")
    return matches[0] if matches else None


def display_state(row):
    if row["status"] == "waiting":
        return "Menunggu master" if row["source"] else "Menunggu izin sumber"
    return {"history": "Riwayat awal", "processing": "Memproses", "retry": "Menunggu retry",
            "failed": "Gagal", "review": "Klip tersedia", "no_highlights": "Tanpa highlight"}[row["status"]]

