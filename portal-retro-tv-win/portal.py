#!/usr/bin/env python3
"""Portal Retro TV (Windows Edition) - Central de Entretenimento + Monitor de Sistema."""
import json
import mimetypes
import os
import platform
import shutil
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import psutil

PORT = int(os.environ.get("PORTAL_PORT", "8088"))
BASE = Path(__file__).resolve().parent

DIR_FILMES = BASE / "filmes"
DIR_JOGOS = BASE / "jogos"
DIR_FOTOS = BASE / "fotos"

for pasta in (DIR_FILMES, DIR_JOGOS, DIR_FOTOS):
    pasta.mkdir(exist_ok=True)

EXT_VIDEO = {".mp4", ".webm", ".ogg", ".mkv"}
EXT_FOTOS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
EXT_ROMS = {
    ".nes": "nes",
    ".sfc": "snes",
    ".smc": "snes",
    ".sms": "segaMS",
    ".gg": "segaGG",
    ".md": "segaMD",
    ".bin": "segaMD",
    ".gba": "gba",
    ".gbc": "gbc",
    ".gb": "gb",
}

STREAMINGS = [
    {"nome": "YouTube", "cor": "#ff0000", "icone": "▶", "url": "https://www.youtube.com/tv"},
    {"nome": "Netflix", "cor": "#e50914", "icone": "N", "url": "https://www.netflix.com"},
    {"nome": "Prime Video", "cor": "#00a8e1", "icone": "P", "url": "https://www.primevideo.com"},
    {"nome": "Disney+", "cor": "#113ccf", "icone": "D+", "url": "https://www.disneyplus.com"},
    {"nome": "Max (HBO)", "cor": "#002be7", "icone": "M", "url": "https://www.max.com"},
    {"nome": "Globoplay", "cor": "#fb0234", "icone": "G", "url": "https://globoplay.globo.com"},
]


def listar_conteudo():
    filmes = []
    for f in sorted(DIR_FILMES.iterdir()):
        if f.is_file() and f.suffix.lower() in EXT_VIDEO:
            filmes.append({
                "nome": f.stem,
                "ext": f.suffix.upper().replace(".", ""),
                "tamanho": f"{round(f.stat().st_size / (1024**2), 1)} MB",
                "url": f"/media/filmes/{f.name}",
            })

    jogos = []
    for j in sorted(DIR_JOGOS.iterdir()):
        if j.is_dir() and (j / "index.html").exists():
            jogos.append({
                "nome": j.name,
                "tipo": "web",
                "sistema": "HTML5",
                "url": f"/media/jogos/{j.name}/index.html",
            })
        elif j.is_file() and j.suffix.lower() in EXT_ROMS:
            jogos.append({
                "nome": j.stem,
                "tipo": "rom",
                "sistema": EXT_ROMS[j.suffix.lower()],
                "url": f"/media/jogos/{j.name}",
            })

    fotos = []
    for img in sorted(DIR_FOTOS.iterdir()):
        if img.is_file() and img.suffix.lower() in EXT_FOTOS:
            fotos.append({
                "nome": img.stem,
                "url": f"/media/fotos/{img.name}",
            })

    return {"filmes": filmes, "jogos": jogos, "fotos": fotos, "streamings": STREAMINGS}


def status_sistema():
    mem = psutil.virtual_memory()
    drive = os.environ.get("SystemDrive", "C:") + "\\"
    disco = shutil.disk_usage(drive)
    return {
        "host": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "uptime": int(time.time() - psutil.boot_time()),
        "cpu": psutil.cpu_percent(interval=0.1),
        "ram_usada": round(mem.used / (1024**3), 1),
        "ram_total": round(mem.total / (1024**3), 1),
        "ram_pct": mem.percent,
        "disco_livre": round(disco.free / (1024**3), 1),
        "disco_total": round(disco.total / (1024**3), 1),
        "disco_pct": round((disco.used / disco.total) * 100, 1),
    }


class PortalHandler(BaseHTTPRequestHandler):
    def _send(self, code: int, ctype: str, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _stream(self, path: Path):
        if not path.exists() or not path.is_file():
            self._send(404, "text/plain", b"Nao encontrado")
            return

        size = path.stat().st_size
        ctype, _ = mimetypes.guess_type(str(path))
        ctype = ctype or "application/octet-stream"
        rng = self.headers.get("Range")

        if rng:
            parts = rng.replace("bytes=", "").split("-")
            start = int(parts[0]) if parts[0] else 0
            end = int(parts[1]) if len(parts) > 1 and parts[1] else size - 1
            end = min(end, size - 1)
            length = end - start + 1

            self.send_response(206)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(length))
            self.end_headers()

            with open(path, "rb") as f:
                f.seek(start)
                rem = length
                while rem > 0:
                    chunk = f.read(min(65536, rem))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    rem -= len(chunk)
        else:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with open(path, "rb") as f:
                shutil.copyfileobj(f, self.wfile)

    def do_GET(self):
        rota = unquote(self.path.split("?")[0])

        if rota == "/api/dados":
            dados = {"conteudo": listar_conteudo(), "sistema": status_sistema()}
            self._send(200, "application/json; charset=utf-8", json.dumps(dados).encode("utf-8"))
        elif rota in ("/", "/portal.html"):
            self._send(200, "text/html; charset=utf-8", (BASE / "portal.html").read_bytes())
        elif rota.startswith("/media/"):
            rel = rota.replace("/media/", "", 1)
            alvo = (BASE / rel).resolve()
            if any(p in alvo.parents for p in (DIR_FILMES, DIR_JOGOS, DIR_FOTOS)):
                self._stream(alvo)
            else:
                self._send(403, "text/plain", b"Acesso negado")
        else:
            self._send(404, "text/plain", b"Rota invalida")

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    print(f"==========================================")
    print(f" PORTAL RETRO TV ATIVO")
    print(f" Acesse: http://localhost:{PORT}")
    print(f"==========================================")
    ThreadingHTTPServer(("0.0.0.0", PORT), PortalHandler).serve_forever()