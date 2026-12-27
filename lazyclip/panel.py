"""Native local panel. Only the Tk thread touches widgets."""
from datetime import datetime
import os
from pathlib import Path
from queue import Empty, Queue
import sqlite3
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .monitor_cli import Service
from .monitoring import display_state
from .review import review
from . import workflow


def table(parent, columns, rows):
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)
    tree = ttk.Treeview(frame, columns=[key for key, _, _ in columns], show="headings",
                        selectmode="browse", height=rows)
    for key, label, width in columns:
        tree.heading(key, text=label)
        tree.column(key, width=width, minwidth=55)
    scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    return tree


def selected(tree):
    ids = tree.selection()
    if not ids:
        raise ValueError("Pilih baris terlebih dahulu.")
    return ids[0]


def reconcile(tree, records):
    old = set(tree.get_children())
    for index, (key, values) in enumerate(records):
        if key in old:
            old.remove(key)
            tree.item(key, values=values)
            if tree.index(key) != index:
                tree.move(key, "", index)
        else:
            tree.insert("", index, iid=key, values=values)
    if old:
        tree.delete(*old)


def review_window(parent, folder):
    win = tk.Toplevel(parent)
    win.title("Review klip · LazyClip")
    listing = table(win, [("n","Klip",60),("title","Judul usulan",340),("score","Skor",65),
                          ("review","Keputusan",100)], 4)

    def refresh():
        manifest = review(folder)
        reconcile(listing, [(str(c["number"]), (c["number"],c["title"],c["score"],c["review"])) for c in manifest["clips"]])

    def act(decision=None):
        try:
            number = int(selected(listing))
            if decision:
                review(folder, number, decision)
                refresh()
            else:
                os.startfile(Path(folder) / f"clip-{number:02}.mp4")
        except (ValueError, OSError, KeyError) as exc:
            messagebox.showerror("Review", str(exc), parent=win)
    controls = ttk.Frame(win, padding=6)
    controls.pack(anchor="w")
    for title, decision in (("Putar", None), ("Terima", "accepted"), ("Tolak", "rejected"), ("Tunda", "pending")):
        ttk.Button(controls, text=title, command=lambda d=decision: act(d)).pack(side="left", padx=2)
    refresh()


class Panel:
    def __init__(self, root, monitor, args, settings):
        self.root, self.monitor = root, monitor
        self.events = Queue()
        self.adding = None
        self.closing = False
        self.channel_rows = {}
        self.video_rows = {}
        self.service = Service(monitor, args, settings, lambda msg: self.events.put(("error", msg)))
        root.title("LazyClip Engine · Monitor YouTube")
        root.geometry("970x630")
        page = ttk.Frame(root, padding=12)
        page.pack(fill="both", expand=True)
        bar = ttk.Frame(page)
        bar.pack(fill="x", pady=(0,8))
        ttk.Label(bar, text="URL kanal atau @handle").pack(side="left", padx=(0,6))
        self.reference = ttk.Entry(bar)
        self.reference.pack(side="left", fill="x", expand=True)
        self.add_button = ttk.Button(bar, text="Pantau kanal", command=self.add)
        self.add_button.pack(side="left", padx=5)
        ttk.Button(bar,text="Setup klip otomatis",command=lambda: self.safe(self.setup)).pack(side="left")
        self.reference.bind("<Return>", lambda _: self.add())
        self.channels = table(page, [("title","Kanal YouTube",165),("id","ID kanal",215),
                                     ("source","Akses master",270),("checked","Sinkron lokal",145)], 4)
        self.channels.bind("<<TreeviewSelect>>", lambda _: self.refresh_videos())
        controls = ttk.Frame(page)
        controls.pack(fill="x", pady=6)
        for label, action in (("Hubungkan folder master",self.bind), ("Cabut akses master",self.unbind),
                              ("Hapus kanal lokal",self.forget)):
            ttk.Button(controls, text=label, command=lambda f=action: self.safe(f)).pack(side="left", padx=(0,4))
        self.channel_message = tk.StringVar()
        ttk.Label(page, textvariable=self.channel_message, wraplength=900).pack(anchor="w")
        self.videos = table(page, [("title","Unggahan YouTube",340),("date","Terbit (UTC)",132),
                                   ("status","Status LazyClip",155),("video","ID video",103),("tries","Percobaan",70)], 10)
        self.videos.bind("<<TreeviewSelect>>", lambda _: self.details())
        controls = ttk.Frame(page)
        controls.pack(fill="x", pady=6)
        for label, action in (("Antrekan / coba lagi", self.enqueue), ("Buka review klip", self.open_review),
                              ("Antrean publikasi",self.outbox)):
            ttk.Button(controls, text=label, command=lambda f=action: self.safe(f)).pack(side="left", padx=(0,4))
        self.detail = tk.StringVar()
        ttk.Label(page, textvariable=self.detail, wraplength=920).pack(anchor="w")
        self.status = tk.StringVar(value=f"Polling setiap {args.interval} detik selama panel terbuka.")
        ttk.Label(page, textvariable=self.status, wraplength=920).pack(anchor="w")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.service.start()

    def safe(self, action):
        try:
            action()
        except (ValueError, OSError, KeyError, sqlite3.Error) as exc:
            messagebox.showerror("LazyClip", str(exc), parent=self.root)

    def add(self):
        ref = self.reference.get().strip()
        if ref:
            self.lookup(lambda: self.monitor.add(ref))

    def setup(self):
        ref = self.reference.get().strip() or selected(self.channels)
        target = simpledialog.askstring("Tujuan klip","ID kanal YouTube tujuan (UC…)",parent=self.root)
        if not target:
            return
        directory = filedialog.askdirectory(title="Folder master berizin",parent=self.root)
        if directory and messagebox.askyesno("Aktifkan clipping",
                f"Sumber: {ref}\nFolder: {directory}\nTujuan: {target}\n\n"
                "Saya berhak membuat dan mendistribusikan klip ke kanal tujuan ini. "
                "Aktifkan clipping dengan mode hanya antre (unggah otomatis dimatikan)?",parent=self.root):
            self.lookup(lambda: workflow.configure(self.monitor,ref,directory,target.strip()))

    def outbox(self):
        win = tk.Toplevel(self.root)
        win.title("Antrean publikasi · LazyClip")
        view = table(win,[("id","Item",55),("video","Video sumber",115),("dest","Tujuan",220),
                          ("mode","Pengiriman",80),("status","Status",90),("error","Kesalahan",240)],8)
        def refresh():
            reconcile(view,[(str(r["id"]),(r["id"],r["video"],r["destination"],r["delivery"],r["state"],r["error"] or ""))
                            for r in workflow.queue_status(self.monitor)])
        refresh()
        ttk.Button(win,text="Perbarui",command=refresh).pack(anchor="w")

    def lookup(self, operation):
        if self.closing or (self.adding and self.adding.is_alive()):
            return
        self.add_button.state(["disabled"])
        self.status.set("Membaca metadata YouTube…")
        def lookup():
            try:
                self.events.put(("added", operation()))
            except (ValueError, OSError, KeyError, sqlite3.Error) as exc:
                self.events.put(("error", str(exc)))
        self.adding = threading.Thread(target=lookup)
        self.adding.start()

    def bind(self):
        channel = selected(self.channels)
        path = filedialog.askdirectory(title="Folder master berizin yang dipasok kreator", parent=self.root)
        if path and messagebox.askyesno("Izin pemrosesan",
                f"Saya memiliki izin untuk membuat klip dari master di folder berikut untuk kanal "
                f"{self.channel_rows[channel]['title']}.\n\n{path}\n\nAktifkan pemrosesan otomatis?", parent=self.root):
            self.monitor.bind(channel, path)

    def unbind(self):
        channel = selected(self.channels)
        self.monitor.bind(channel, None)

    def forget(self):
        channel = selected(self.channels)
        if messagebox.askyesno("Hapus langganan lokal",
                "Hapus kanal, antrean dan pasangan master dari LazyClip? File master dan hasil P0 tetap tersimpan.",
                parent=self.root):
            self.monitor.forget(channel)

    def enqueue(self):
        self.monitor.enqueue(selected(self.videos))

    def open_review(self):
        row = self.video_rows[selected(self.videos)]
        if not row["job"]:
            raise ValueError("Hasil pemrosesan belum tersedia.")
        review_window(self.root, Path(row["job"]))

    def details(self):
        ids = self.videos.selection()
        row = self.video_rows.get(ids[0]) if ids else None
        self.detail.set((row["error"] or row["job"] or "") if row else "")

    def refresh_videos(self):
        ids = self.channels.selection()
        channel = self.channel_rows.get(ids[0]) if ids else None
        rows = self.monitor.uploads(channel["id"]) if channel else []
        self.video_rows = {r["id"]:r for r in rows}
        reconcile(self.videos, [(r["id"], (r["title"] or r["id"], (r["published"] or "")[:16].replace("T"," "),
                          display_state(r), r["id"], r["attempts"])) for r in rows])
        self.channel_message.set((channel["error"] or channel["warning"] or "") if channel else "")
        self.details()

    def refresh(self):
        if self.closing:
            return
        focus = None
        while True:
            try:
                kind, value = self.events.get_nowait()
            except Empty:
                break
            if kind == "added":
                focus = value
                self.reference.delete(0, "end")
                self.status.set("Kanal terhubung. Unggahan berikutnya masuk antrean otomatis.")
            else:
                self.status.set(value)
        if not self.adding or not self.adding.is_alive():
            self.add_button.state(["!disabled"])
        rows = self.monitor.channels()
        self.channel_rows = {r["id"]:r for r in rows}
        reconcile(self.channels, [(r["id"], (r["title"] or r["id"], r["id"], r["source"] or "Metadata publik",
                        datetime.fromtimestamp(r["checked"]).strftime("%d/%m %H:%M:%S"))) for r in rows])
        if focus in self.channel_rows:
            self.channels.selection_set(focus)
        elif not self.channels.selection() and rows:
            self.channels.selection_set(rows[0]["id"])
        self.refresh_videos()
        self.root.after(1200, self.refresh)

    def close(self):
        self.closing = True
        self.service.stop.set()
        self.root.title("LazyClip · Menyelesaikan pekerjaan aktif…")
        if any(t.is_alive() for t in self.service.threads) or (self.adding and self.adding.is_alive()):
            self.root.after(250, self.close)
        else:
            self.root.destroy()


def desktop(monitor, args, settings):
    root = tk.Tk()
    Panel(root, monitor, args, settings)
    root.mainloop()

