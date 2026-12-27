"""Read-only YouTube discovery and public upload metadata."""
from dataclasses import dataclass
from datetime import datetime, timezone
from http.client import HTTPException
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, unquote
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

CHANNEL = re.compile(r"UC[A-Za-z0-9_-]{22}")
VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


@dataclass(frozen=True)
class Upload:
    video_id: str
    title: str
    published: str


@dataclass(frozen=True)
class Feed:
    channel_id: str
    title: str
    uploads: tuple


def identifier(value):
    value = value.strip()
    if value.startswith(("www.youtube.com/", "youtube.com/", "m.youtube.com/")):
        value = "https://" + value
    if "://" in value:
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or parsed.netloc.lower() not in (
            "youtube.com", "www.youtube.com", "m.youtube.com"
        ):
            raise ValueError("Gunakan URL kanal youtube.com.")
        parts = unquote(parsed.path).strip("/").split("/")
        if parts[-1] in ("videos", "streams", "shorts", "featured") and len(parts) > 1:
            parts.pop()
        if len(parts) == 2 and parts[0] == "channel" and CHANNEL.fullmatch(parts[1]):
            return parts[1]
        if len(parts) != 1 or not parts[0].startswith("@"):
            raise ValueError("Gunakan URL /channel/UC… atau /@handle.")
        value = parts[0]
    if CHANNEL.fullmatch(value) or re.fullmatch(r"@[\w.\-·\u0300-\u036f]{1,100}", value):
        return value
    raise ValueError("Masukkan @handle, ID kanal UC…, atau URL kanal YouTube.")


def fetch(url, headers=None):
    req = Request(url, headers={"User-Agent": "LazyClipEngine/1.0", **(headers or {})})
    try:
        with urlopen(req, timeout=18) as reply:
            data = reply.read(2_000_001)
    except HTTPError as exc:
        raise ValueError(f"YouTube HTTP {exc.code}. Periksa kanal, koneksi, atau kuota API.") from None
    except (URLError, OSError, HTTPException) as exc:
        raise ValueError(f"Koneksi YouTube gagal ({type(exc).__name__}).") from None
    if len(data) > 2_000_000:
        raise ValueError("Respons metadata terlalu besar.")
    return data


def resolve(value):
    ref = identifier(value)
    if CHANNEL.fullmatch(ref):
        return ref
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        raise ValueError("Pencarian @handle memerlukan YOUTUBE_API_KEY. URL /channel/UC… bisa langsung dipakai.")
    query = urlencode({"part": "id", "forHandle": ref, "fields": "items(id)"})
    payload = json.loads(fetch("https://www.googleapis.com/youtube/v3/channels?" + query, {"X-Goog-Api-Key": key}))
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise ValueError("Handle kanal tidak ditemukan.")
    channel_id = items[0].get("id")
    if not isinstance(channel_id, str) or not CHANNEL.fullmatch(channel_id):
        raise ValueError("Handle kanal tidak ditemukan.")
    return channel_id


def read_feed(channel_id):
    if not CHANNEL.fullmatch(channel_id):
        raise ValueError("ID kanal tidak valid.")
    data = fetch("https://www.youtube.com/feeds/videos.xml?" + urlencode({"channel_id": channel_id}))
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError("Feed YouTube bukan XML yang valid.") from exc
    # Current YouTube feeds may omit the UC prefix in the top-level yt:channelId.
    owner = root.findtext("yt:channelId", "", NS)
    title = root.findtext("a:title", "", NS).strip()
    if owner not in (channel_id, channel_id[2:]) or not title:
        raise ValueError("Identitas feed tidak sesuai kanal.")
    uploads = []
    for entry in root.findall("a:entry", NS):
        video = entry.findtext("yt:videoId", "", NS)
        author = entry.findtext("yt:channelId", "", NS)
        name = entry.findtext("a:title", "", NS).strip()
        published = entry.findtext("a:published", "", NS)
        if not VIDEO.fullmatch(video) or author not in (channel_id, channel_id[2:]) or not name:
            raise ValueError("Entri feed tidak valid. Sinkronisasi belum disimpan.")
        instant = datetime.fromisoformat(published.replace("Z", "+00:00"))
        if instant.tzinfo is None:
            raise ValueError("Waktu publikasi tidak memiliki zona waktu.")
        uploads.append(Upload(video, name, instant.astimezone(timezone.utc).isoformat()))
    return Feed(channel_id, title, tuple(uploads))

