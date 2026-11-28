#!/usr/bin/env python3
import json, mimetypes, os, platform, re, shutil, socket, time, urllib.request, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
import psutil

PORT = 8088
BASE = Path(__file__).resolve().parent
DIR_FILMES, DIR_JOGOS, DIR_FOTOS = BASE / "filmes", BASE / "jogos", BASE / "fotos"
ARQ_M3U = BASE / "canais.m3u"
for p in (DIR_FILMES, DIR_JOGOS, DIR_FOTOS): p.mkdir(exist_ok=True)

EXT_VIDEO = {".mp4", ".webm", ".ogg", ".mkv"}
EXT_FOTOS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
EXT_ROMS = {".nes":"nes",".sfc":"snes",".smc":"snes",".sms":"segaMS",".gg":"segaGG",".md":"segaMD",".bin":"segaMD",".gba":"gba",".gbc":"gbc",".gb":"gb"}
STREAMINGS = [
    {"nome": "Samsung TV Plus Web", "cor": "#1428a0", "icone": "TV+", "url": "https://www.samsungtvplus.com"},
    {"nome": "YouTube TV", "cor": "#ff0000", "icone": "▶", "url": "https://www.youtube.com/tv"},
    {"nome": "Netflix", "cor": "#e50914", "icone": "N", "url": "https://www.netflix.com"},
    {"nome": "Prime Video", "cor": "#00a8e1", "icone": "P", "url": "https://www.primevideo.com"},
    {"nome": "Disney+", "cor": "#113ccf", "icone": "D+", "url": "https://www.disneyplus.com"},
    {"nome": "Globoplay", "cor": "#fb0234", "icone": "G", "url": "https://globoplay.globo.com"},
]

DEVICE_ID = str(uuid.uuid4())

def normalizar_url_stream(url: str) -> str:
    # Substitui placeholders codificados (%7BPSID%7D) ou literais ({PSID}) por valores validos
    u = unquote(url)
    substituicoes = {
        "{PSID}": DEVICE_ID,
        "{TARGETOPT}": "0",
        "{APP_DOMAIN}": "samsungtvplus.com",
        "{APP_NAME}": "SamsungTVPlus",
        "{US_PRIVACY}": "1YNY",
        "{TC_STRING}": "",
        "[IFA]": DEVICE_ID,
        "[IFA_TYPE]": "session",
        "[LMT]": "0",
        "[DNS]": "0",
        "[US_PRIVACY]": "1YNY",
        "[GDPR]": "0",
        "[GDPR_CONSENT]": "",
    }
    for chave, valor in substituicoes.items():
        u = u.replace(chave, valor)
    return u

def parse_m3u(texto):
    canais, nome, logo, grupo = [], None, "", "Samsung TV Plus"
    for l in texto.splitlines():
        l = l.strip()
        if not l: continue
        if l.startswith("#EXTINF:"):
            ml = re.search(r'tvg-logo="([^"]*)"', l)
            mg = re.search(r'group-title="([^"]*)"', l)
            logo = ml.group(1) if ml else ""
            grupo = mg.group(1) if mg and mg.group(1) else "Samsung TV Plus"
            nome = l.split(",", 1)[1].strip() if "," in l else "Canal"
        elif not l.startswith("#") and nome:
            canais.append({
                "nome": nome,
                "logo": logo,
                "grupo": grupo,
                "url": normalizar_url_stream(l),
            })
            nome, logo = None, ""
    return canais

def listar_canais():
    if ARQ_M3U.exists():
        return parse_m3u(ARQ_M3U.read_text(encoding="utf-8", errors="ignore"))
    return []

def dados_api():
    mem = psutil.virtual_memory()
    d = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    filmes = [{"nome": f.stem, "ext": f.suffix[1:].upper(), "tamanho": f"{round(f.stat().st_size/1048576,1)} MB", "url": f"/media/filmes/{f.name}"} for f in sorted(DIR_FILMES.iterdir()) if f.is_file() and f.suffix.lower() in EXT_VIDEO]
    jogos = []
    for j in sorted(DIR_JOGOS.iterdir()):
        if j.is_dir() and (j/"index.html").exists(): jogos.append({"nome": j.name, "tipo": "web", "sistema": "HTML5", "url": f"/media/jogos/{j.name}/index.html"})
        elif j.is_file() and j.suffix.lower() in EXT_ROMS: jogos.append({"nome": j.stem, "tipo": "rom", "sistema": EXT_ROMS[j.suffix.lower()], "url": f"/media/jogos/{j.name}"})
    fotos = [{"nome": i.stem, "url": f"/media/fotos/{i.name}"} for i in sorted(DIR_FOTOS.iterdir()) if i.is_file() and i.suffix.lower() in EXT_FOTOS]
    return {
        "conteudo": {"filmes": filmes, "jogos": jogos, "fotos": fotos, "canais": listar_canais(), "streamings": STREAMINGS},
        "sistema": {"host": socket.gethostname(), "os": f"{platform.system()} {platform.release()}", "cpu": psutil.cpu_percent(interval=0.1), "ram_usada": round(mem.used/(1024**3),1), "ram_total": round(mem.total/(1024**3),1), "ram_pct": mem.percent, "disco_livre": round(d.free/(1024**3),1), "disco_total": round(d.total/(1024**3),1)}
    }

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, ctype, body):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)
    def _stream(self, path):
        if not path.exists() or not path.is_file(): return self._send(404, "text/plain", b"404")
        size = path.stat().st_size
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        if rng:
            p = rng.replace("bytes=", "").split("-")
            s, e = int(p[0] or 0), min(int(p[1]) if len(p)>1 and p[1] else size-1, size-1)
            self.send_response(206); self.send_header("Content-Type", ctype); self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Range", f"bytes {s}-{e}/{size}"); self.send_header("Content-Length", str(e-s+1)); self.end_headers()
            with open(path, "rb") as f:
                f.seek(s); rem = e - s + 1
                while rem > 0:
                    c = f.read(min(65536, rem))
                    if not c: break
                    self.wfile.write(c); rem -= len(c)
        else:
            self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(size)); self.end_headers()
            with open(path, "rb") as f: shutil.copyfileobj(f, self.wfile)
    def do_GET(self):
        r = unquote(self.path.split("?")[0])
        if r == "/api/dados": self._send(200, "application/json; charset=utf-8", json.dumps(dados_api()).encode("utf-8"))
        elif r in ("/", "/portal.html"): self._send(200, "text/html; charset=utf-8", (BASE/"portal.html").read_bytes())
        elif r.startswith("/media/"):
            alvo = (BASE / r.replace("/media/", "", 1)).resolve()
            if any(p in alvo.parents for p in (DIR_FILMES, DIR_JOGOS, DIR_FOTOS)): self._stream(alvo)
            else: self._send(403, "text/plain", b"403")
        else: self._send(404, "text/plain", b"404")
    def log_message(self, *a): pass

if __name__ == "__main__":
    print("PORTAL ATIVO em http://localhost:8088")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()