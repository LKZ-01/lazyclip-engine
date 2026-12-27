"""Transactional outbox. Only explicit upload consent can send MP4 bytes."""
import hashlib
import http.client
from pathlib import Path
import time

from .destination import RemoteError, Uncertain, YouTube
from .jobs import digest, job_lock, read_json


def update(db, item, state, detail, **fields):
    values = {"state":state, **fields}
    db.execute("UPDATE publications SET "+",".join(k+"=?" for k in values)+" WHERE id=?", (*values.values(),item))
    db.execute("INSERT INTO publication_events VALUES(?,?,?,?)", (item,time.time(),state,detail))


def payload(row, privacy, audience=None):
    directory = Path(row["job"])
    manifest = read_json(directory/"manifest.json")
    clip, = manifest["clips"]
    if (clip["file"] != "clip-01.mp4" or row["filename"] != clip["file"]
            or manifest["sha256"][clip["file"]] != row["sha256"]):
        raise ValueError("Identitas klip tidak cocok dengan antrean.")
    path = directory/clip["file"]
    if digest(path) != row["sha256"] or clip["review"] == "rejected":
        raise ValueError("Klip berubah atau telah ditolak pada review.")
    title = row["title_override"] or clip["title"].replace("<","").replace(">","").strip()[:100]
    generated = clip["description"]+"\n\n"+" ".join(clip["hashtags"])
    description = row["description_override"] if row["description_override"] is not None else generated
    description = description.replace("<","").replace(">","")
    if not title or len(description.encode()) > 5000:
        raise ValueError("Metadata upload tidak valid.")
    status = {"privacyStatus":privacy}
    if audience:
        status["selfDeclaredMadeForKids"] = audience == "kids"
    return path, {"snippet":{"title":title,"description":description,"categoryId":"22"},"status":status}


JOIN = """SELECT p.*, c.granted AS current_grant, r.destination AS current_dest,
          r.delivery AS current_mode, r.consent AS current_consent, r.audience AS audience
          FROM publications p JOIN channels c ON c.id=p.channel LEFT JOIN routes r ON r.channel=p.channel """


def publish(monitor, item=None, *, dry_run=False, private_test=False, factory=None):
    """No item means service mode. An explicit item is dry-run or a confirmed private test."""
    if item is not None and not (dry_run or private_test):
        raise ValueError("Pilih dry-run atau konfirmasi unggah privat.")
    if (dry_run or private_test) and item is None:
        raise ValueError("Pilih ID antrean.")
    with job_lock(monitor.state,"worker"):
        with monitor.db() as db:
            if item is None:
                row = db.execute(JOIN+"""WHERE p.state IN ('queued','sending','retry','checking')
                    AND p.due<=? AND p.grant_time=c.granted AND p.destination=r.destination
                    AND p.consent=r.consent AND p.delivery=r.delivery AND r.delivery<>'queue'
                    ORDER BY p.due,p.id LIMIT 1""", (time.time(),)).fetchone()
                if not row:
                    return None
            else:
                row = db.execute(JOIN+"WHERE p.id=?", (item,)).fetchone()
                if not row:
                    raise ValueError("ID antrean publikasi tidak ditemukan.")
        item = row["id"]
        if row["current_grant"] != row["grant_time"] or row["destination"] != row["current_dest"]:
            raise ValueError("Izin sumber atau tujuan item ini sudah berubah.")
        if row["state"] in ("published","uncertain"):
            if dry_run or row["state"] == "published":
                return {"item":item,"state":row["state"],"remote_id":row["remote_id"]}
            raise ValueError("Hasil upload belum pasti. Periksa YouTube Studio; sesi tidak akan diganti.")
        configured_privacy = "private" if row["delivery"] == "queue" else row["delivery"]
        privacy = "private" if private_test else (row["privacy"] or configured_privacy)
        if row["privacy"] and row["privacy"] != privacy:
            raise ValueError("Visibilitas sesi yang sudah dimulai berbeda.")
        tries = row["tries"] + 1
        try:
            path,metadata = payload(row,privacy,row["audience"])
            if dry_run:
                return {"item":item,"dry_run":True,"destination":row["destination"],"file":str(path),
                        "sha256":row["sha256"],"metadata":metadata}
            if private_test and not row["privacy"]:
                with monitor.db() as db:
                    db.execute("UPDATE publications SET privacy='private' WHERE id=?", (item,))
            client = (factory or YouTube.load)(monitor.state,row["destination"])
            client.verify(row["destination"])
            remote = row["remote_id"]
            if not remote:
                session = row["session"]
                if not session:
                    with monitor.db() as db:
                        fingerprint = hashlib.sha256((row["destination"]+row["sha256"]).encode()).hexdigest()
                        db.execute("INSERT OR IGNORE INTO sent_fingerprints VALUES(?,?)",(fingerprint,item))
                        owner = db.execute("SELECT item FROM sent_fingerprints WHERE fingerprint=?",
                                           (fingerprint,)).fetchone()[0]
                        if owner != item:
                            raise Uncertain("Klip identik pernah memulai pengiriman ke tujuan ini. Periksa YouTube Studio.")
                    session = client.begin(metadata,path.stat().st_size)
                    with monitor.db() as db:
                        update(db,item,"sending","Resumable session saved",session=session,privacy=privacy)
                remote = client.transfer(session,path)
                with monitor.db() as db:
                    update(db,item,"checking","Upload accepted",remote_id=remote,session=None)
            info = client.inspect(remote)
            if info is None or info["status"]["uploadStatus"] == "uploaded":
                checks = row["checks"] + 1
                if checks >= 288:
                    raise Uncertain("Pemrosesan belum terkonfirmasi setelah 288 pemeriksaan. Periksa ID di YouTube Studio.")
                with monitor.db() as db:
                    update(db,item,"checking","Processing on YouTube",due=time.time()+min(300,60*checks),
                           error=None,tries=0,checks=checks)
                return {"item":item,"state":"checking","remote_id":remote}
            if (info["id"] != remote or info["snippet"]["channelId"] != row["destination"]
                or info["status"]["privacyStatus"] != privacy or info["status"]["uploadStatus"] != "processed"):
                raise Uncertain("Status pemrosesan, kanal, atau visibilitas berbeda. Periksa YouTube Studio.")
            with monitor.db() as db:
                update(db,item,"published","Destination, processing and visibility verified",
                       error=None,tries=0,due=0)
            return {"item":item,"state":"published","remote_id":remote,"privacy":privacy}
        except (ValueError,OSError,http.client.HTTPException,ImportError,KeyError) as exc:
            if dry_run:
                raise
            transient = isinstance(exc,(OSError,http.client.HTTPException)) or (
                isinstance(exc,RemoteError) and (exc.status in (408,429) or exc.status >= 500))
            state = "retry" if transient and tries < 5 else "failed"
            if isinstance(exc,Uncertain):
                state = "uncertain"
            delay = max(min(3600,30*2**min(tries,6)),getattr(exc,"retry_after",0))
            with monitor.db() as db:
                update(db,item,state,str(exc),tries=tries,due=time.time()+delay,error=str(exc))
            return {"item":item,"state":state,"error":str(exc)}


def retry(monitor, item):
    with job_lock(monitor.state,"worker"), monitor.db() as db:
        row = db.execute("SELECT state FROM publications WHERE id=?", (item,)).fetchone()
        if not row or row["state"] not in ("failed","retry","checking"):
            raise ValueError("Item ini tidak memenuhi syarat retry.")
        update(db,item,"retry","Manual retry; previous session retained",due=0,tries=0,error=None)


def edit(monitor, item, title, description):
    if title is None and description is None:
        raise ValueError("Berikan --title atau --description.")
    if title is not None and (not title.strip() or len(title)>100 or "<" in title or ">" in title):
        raise ValueError("Judul tidak valid (maksimum 100 karakter).")
    if description is not None and (len(description.encode())>5000 or "<" in description or ">" in description):
        raise ValueError("Deskripsi tidak valid (maksimum 5000 byte).")
    with job_lock(monitor.state,"worker"), monitor.db() as db:
        changed = db.execute("""UPDATE publications SET title_override=COALESCE(?,title_override),
                    description_override=COALESCE(?,description_override) WHERE id=? AND session IS NULL
                    AND remote_id IS NULL AND state IN ('queued','retry','failed')""",
                    (title,description,item)).rowcount
        if not changed:
            raise ValueError("Pilih item antrean sebelum sesi upload dimulai.")

