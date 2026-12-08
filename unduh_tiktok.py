#!/usr/bin/env python3
"""Pengunduh TikTok massal: tempel banyak link, klik Unduh, semua terunduh
dengan kualitas tertinggi yang disajikan TikTok (tanpa konversi ulang).

Pasang:  pip install -U --pre "yt-dlp[default,curl-cffi]"
Jalankan: python unduh_tiktok.py   (browser terbuka otomatis)
Taruh lokal.html dan file ikon di folder yang sama dengan skrip ini.
Hasil: ~/Unduhan_TikTok (di Termux: Download/Unduhan_TikTok). Ubah dengan variabel UNDUH_DIR.
"""
import json, os, re, subprocess, sys, threading, webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

try:
    import yt_dlp
except ImportError:
    sys.exit('yt-dlp belum terpasang. Jalankan dulu:  pip install -U --pre "yt-dlp[default,curl-cffi]"')

PORT = 8765
MAX_LINK = 300
_dl = Path.home() / "storage" / "downloads"   # Android/Termux, setelah termux-setup-storage
OUT = Path(os.environ.get("UNDUH_DIR") or (_dl if _dl.is_dir() else Path.home()) / "Unduhan_TikTok").expanduser()
HERE = Path(__file__).resolve().parent
TYPES = {".html": "text/html", ".png": "image/png", ".ico": "image/x-icon",
         ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json"}
jobs, lock, upd = [], threading.Lock(), threading.Lock()


def busy():
    return any(j["st"] in ("antre", "mengunduh") for j in jobs)


def hint(msg):
    m = msg.lower()
    if "unable to extract" in m or "rehydration" in m:
        return " → TikTok berubah atau memblokir: klik Perbarui yt-dlp, lalu jalankan ulang program."
    if re.search(r"\b403\b", m) or "forbidden" in m:
        return " → Ditolak TikTok (403): perbarui yt-dlp atau coba jaringan lain."
    if "private" in m or "unavailable" in m or "not available" in m or "removed" in m:
        return " → Video privat, dihapus, atau tidak tersedia di wilayahmu."
    if "log in" in m or "login" in m:
        return " → TikTok meminta login untuk video ini (belum didukung program ini)."
    return ""


def work(j):
    j["st"] = "mengunduh"

    def hook(h):
        if h["status"] == "downloading":
            tot = h.get("total_bytes") or h.get("total_bytes_estimate")
            if tot:
                j["pct"] = min(99, int(h["downloaded_bytes"] * 100 / tot))

    opts = {
        "outtmpl": str(OUT / "%(uploader|tiktok)s_%(id)s.%(ext)s"),
        "format": "bv*+ba/b",                    # video + audio terbaik
        "format_sort": ["quality", "res", "fps", "br"],  # peringkat yt-dlp, resolusi, fps, bitrate tertinggi
        "noplaylist": True, "quiet": True, "no_warnings": True,
        "retries": 5, "trim_file_name": 120,
        "progress_hooks": [hook],                # tanpa recode: file apa adanya
    }
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            i = y.extract_info(j["url"], download=True)
        w, h = i.get("width"), i.get("height")
        j["info"] = f"{w}x{h}" if w and h else "tanpa gambar video (slideshow? hanya audio)"
        if i.get("tbr"):
            j["info"] += f" · {int(i['tbr'])} kbps"
        j["pct"], j["st"] = 100, "selesai"
    except Exception as e:
        msg = re.sub(r"\x1b\[[\d;]*m", "", str(e)).split("; please report")[0].replace("ERROR: ", "", 1)
        j["st"], j["err"] = "gagal", msg[:200] + hint(msg)
    finally:
        if j["st"] == "mengunduh":
            j["st"], j["err"] = "gagal", "Berhenti tak terduga."


def is_video(u):
    try:
        p = urlparse(u)
        h = (p.hostname or "").lower()
    except ValueError:
        return False
    if h != "tiktok.com" and not h.endswith(".tiktok.com"):
        return False
    return h.split(".")[0] in ("vm", "vt") or re.search(r"/(video|photo|v|t|embed)/", p.path) is not None


def start(d):
    try:
        n = max(1, min(8, int(d.get("n", 4))))
        OUT.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return {"ok": False, "err": f"Folder tujuan tidak bisa dibuat: {e}"}
    except (ValueError, TypeError):
        return {"ok": False, "err": "Permintaan tidak valid."}
    raw = [u.rstrip(".,;)") for u in re.findall(r"https?://[^\s,;\"'<>]+", str(d.get("text", "")))]
    urls = list(dict.fromkeys(u for u in raw if is_video(u)))
    with lock:
        if busy():
            return {"ok": False, "err": "Masih ada unduhan yang berjalan."}
        if not urls:
            return {"ok": False, "err": "Tidak ada link video TikTok yang valid (link profil/hashtag tidak dipakai)."}
        if len(urls) > MAX_LINK:
            return {"ok": False, "err": f"Maksimal {MAX_LINK} link sekali unduh, kamu memasukkan {len(urls)}."}
        jobs[:] = [{"url": u, "st": "antre", "pct": 0, "info": "", "err": ""} for u in urls]
        batch = list(jobs)

    def run():
        with ThreadPoolExecutor(n) as ex:
            for j in batch:
                ex.submit(work, j)

    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "skip": len(set(raw)) - len(urls)}


def update():
    with lock:
        if busy():
            return {"msg": "Tunggu unduhan selesai dulu, baru perbarui."}
    if not upd.acquire(blocking=False):
        return {"msg": "Pembaruan sedang berjalan."}
    try:
        last = ""
        for spec in ("yt-dlp[default,curl-cffi]", "yt-dlp[default]", "yt-dlp"):
            for extra in ([], ["--break-system-packages"]):
                try:
                    r = subprocess.run([sys.executable, "-m", "pip", "install", "-U", "--pre", *extra, spec],
                                       capture_output=True, text=True, timeout=300)
                except Exception as e:
                    last = str(e)
                    break
                if r.returncode == 0:
                    return {"msg": "yt-dlp diperbarui. Tutup program ini lalu jalankan lagi."}
                out = (r.stderr or "") + (r.stdout or "")
                last = out[-300:]
                if "externally-managed" not in out.lower():
                    break
        return {"msg": "Gagal memperbarui: " + last}
    finally:
        upd.release()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text/", "application/json")) else ""))
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def host_ok(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.host_ok():
            return self.send_json({"err": "Ditolak."}, 403)
        path = self.path.split("?")[0]
        if path == "/status":
            with lock:
                self.send_json({"dir": str(OUT), "busy": busy(), "jobs": [dict(j) for j in jobs]})
        else:
            name = "lokal.html" if path == "/" else path.lstrip("/")
            f = HERE / name
            if not name or Path(name).name != name or f.suffix not in TYPES or not f.is_file():
                return self.send_json({"err": "tidak ada"}, 404)
            self.send_json(f.read_bytes(), ctype=TYPES[f.suffix])

    def do_POST(self):
        origins = (None, f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")
        if not self.host_ok() or self.headers.get("Origin") not in origins:
            return self.send_json({"ok": False, "err": "Ditolak."}, 403)
        path = self.path.split("?")[0]
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if not isinstance(d, dict):
                raise ValueError
        except ValueError:
            return self.send_json({"ok": False, "err": "Permintaan tidak valid."}, 400)
        self.send_json(start(d) if path == "/start" else update() if path == "/update" else {})


if __name__ == "__main__":
    if not (HERE / "lokal.html").is_file():
        sys.exit("lokal.html tidak ditemukan di folder yang sama dengan skrip ini.")
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:
        sys.exit(f"Port {PORT} sedang dipakai. Tutup program lama yang masih berjalan, lalu coba lagi.")
    from yt_dlp.version import __version__ as ver
    url = f"http://127.0.0.1:{PORT}"
    print(f"yt-dlp {ver} | Buka {url} | Hasil: {OUT} | Ctrl+C untuk berhenti")
    threading.Timer(1, lambda: webbrowser.open(url)).start()
    try:
        import curl_cffi  # noqa: F401
    except ImportError:
        print('Saran: pip install -U --pre "yt-dlp[default,curl-cffi]"  (membantu melewati pemeriksaan TikTok)')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("Berhenti.", flush=True)
        os._exit(0)
