"""Google Desktop OAuth and the official resumable upload protocol for Windows."""
import http.client
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlencode, urlsplit

from .youtube import CHANNEL, VIDEO

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
API = "https://www.googleapis.com/youtube/v3/"


class RemoteError(ValueError):
    def __init__(self, status, reason="", retry_after=0):
        self.status = status
        self.retry_after = retry_after
        super().__init__(f"YouTube HTTP {status} {reason}".strip())


class Uncertain(ValueError):
    """A session may have completed; never create a replacement implicitly."""


def _windows_crypto():
    try:
        import win32crypt
    except ImportError:
        raise ValueError("Pasang requirements-publish.txt di Python Windows yang dipakai LazyClip.") from None
    return win32crypt


def protect(data):
    return _windows_crypto().CryptProtectData(data, "LazyClip", None, None, None, 1)


def unprotect(data):
    return _windows_crypto().CryptUnprotectData(data, None, None, None, 1)[1]


def token_path(state, destination):
    if not CHANNEL.fullmatch(destination):
        raise ValueError("ID tujuan tidak valid.")
    return Path(state) / "oauth" / (destination + ".dpapi")


def store_credentials(path, credentials):
    encrypted = protect(credentials.to_json().encode())
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(delete=False, dir=path.parent) as temp:
        name = Path(temp.name)
        temp.write(encrypted)
    try:
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def connect(state, client_file, destination):
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        raise ValueError("Pasang requirements-publish.txt untuk OAuth.") from None
    _windows_crypto()
    config = json.loads(Path(client_file).read_text(encoding="utf-8-sig"))
    app = config.get("installed", {})
    if (app.get("auth_uri") != "https://accounts.google.com/o/oauth2/auth"
            or app.get("token_uri") != "https://oauth2.googleapis.com/token"):
        raise ValueError("Gunakan JSON OAuth Desktop app dari Google Cloud.")
    flow = InstalledAppFlow.from_client_config(config, SCOPES, autogenerate_code_verifier=True)
    try:
        credentials = flow.run_local_server(host="127.0.0.1", port=0, timeout_seconds=180, prompt="consent",
                                            authorization_prompt_message="Otorisasi di browser yang dibuka.")
    except Exception as exc:
        raise ValueError(f"Otorisasi Google tidak selesai ({type(exc).__name__}). Periksa consent dan ulangi setup.") from None
    if not credentials.refresh_token or not credentials.has_scopes(SCOPES):
        raise ValueError("Koneksi tujuan memerlukan consent untuk upload dan identifikasi kanal.")
    client = YouTube(credentials, token_path(state,destination))
    client.verify(destination)
    store_credentials(client.path, credentials)


class YouTube:
    def __init__(self, credentials, path):
        self.credentials, self.path = credentials, path

    @classmethod
    def load(cls, state, destination):
        path = token_path(state, destination)
        if not path.is_file():
            raise ValueError("OAuth tujuan belum terhubung. Jalankan setup dengan --client-secrets.")
        try:
            from google.oauth2.credentials import Credentials
        except ImportError:
            raise ValueError("Gunakan Python publish-venv atau pasang requirements-publish.txt.") from None
        credentials = Credentials.from_authorized_user_info(json.loads(unprotect(path.read_bytes())), SCOPES)
        return cls(credentials,path)

    def request(self, method, url, body=None, headers=None):
        from google.auth.transport.requests import Request
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in {"www.googleapis.com","youtube.googleapis.com"}:
            raise ValueError("Host upload Google tidak dikenali.")
        if not self.credentials.valid:
            try:
                self.credentials.refresh(Request())
            except Exception as exc:
                raise ValueError("Refresh OAuth gagal. Periksa koneksi atau ulangi otorisasi tujuan.") from exc
            store_credentials(self.path, self.credentials)
        hdr = {"Authorization": "Bearer " + self.credentials.token, **(headers or {})}
        target = parts.path + ("?" + parts.query if parts.query else "")
        conn = http.client.HTTPSConnection(parts.netloc, timeout=60)
        try:
            conn.request(method,target,body=body,headers=hdr)
            response = conn.getresponse()
            raw = response.read(1_000_000)
            status = response.status
            meta = {k.lower():v for k,v in response.getheaders()}
        finally:
            conn.close()
        if status >= 400:
            try:
                reason = json.loads(raw)["error"]["errors"][0]["reason"]
            except (ValueError, KeyError, IndexError, TypeError):
                reason = ""
            delay = meta.get("retry-after", "")
            raise RemoteError(status,reason,int(delay) if delay.isdecimal() else 0)
        return status,meta,raw

    def verify(self, destination):
        _,_,data = self.request("GET",API+"channels?part=id&mine=true")
        ids = [item["id"] for item in json.loads(data)["items"]]
        if ids != [destination]:
            raise ValueError("OAuth tidak menunjuk tepat ke kanal tujuan yang dikonfirmasi.")

    def begin(self, metadata, size):
        url = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
        status,headers,_ = self.request("POST",url,json.dumps(metadata).encode(),
            {"Content-Type":"application/json; charset=UTF-8","X-Upload-Content-Length":str(size),
             "X-Upload-Content-Type":"video/mp4"})
        if status not in (200,201) or not headers.get("location"):
            raise ValueError("YouTube tidak mengembalikan sesi unggah.")
        return protect(headers["location"].encode())

    def transfer(self, session, path):
        url = unprotect(session).decode()
        size = path.stat().st_size
        try:
            status,h,body = self.request("PUT",url,b"",{"Content-Range":f"bytes */{size}"})
            with path.open("rb") as f:
                while status == 308:
                    if h.get("retry-after","").isdecimal() and int(h["retry-after"]) > 0:
                        raise RemoteError(503,"resume delayed",int(h["retry-after"]))
                    byte_range = h.get("range","")
                    if byte_range and not byte_range.startswith("bytes=0-"):
                        raise Uncertain("Range sesi tidak dikenali. Periksa YouTube Studio.")
                    offset = int(byte_range[8:])+1 if byte_range else 0
                    if not 0 <= offset < size:
                        raise Uncertain("Offset sesi tidak valid. Periksa YouTube Studio.")
                    f.seek(offset)
                    piece = f.read(8*1024*1024)
                    if not piece:
                        raise ValueError("File klip berubah selama upload.")
                    status,h,body = self.request("PUT",url,piece,{"Content-Type":"video/mp4",
                        "Content-Range":f"bytes {offset}-{offset+len(piece)-1}/{size}"})
                    if status == 308 and h.get("range","") == byte_range:
                        raise RemoteError(503,"Sesi belum maju.")
        except RemoteError as exc:
            if exc.status in (404,410):
                raise Uncertain("Sesi kedaluwarsa. Periksa YouTube Studio sebelum tindakan lanjutan.") from exc
            raise
        if status not in (200,201):
            raise Uncertain("Hasil upload belum dapat dikonfirmasi.")
        item = json.loads(body)
        if not VIDEO.fullmatch(item.get("id","")):
            raise Uncertain("Respons penyelesaian tanpa ID video yang valid.")
        return item["id"]

    def inspect(self, remote_id):
        query = urlencode({"part":"snippet,status","id":remote_id})
        _,_,body = self.request("GET",API+"videos?"+query)
        items = json.loads(body)["items"]
        if not items:
            return None
        return items[0]

