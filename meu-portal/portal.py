#!/usr/bin/env python3
"""Portal Retro TV - Edicao focada em TV ao Vivo."""
import json
import os
import re
import shutil
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import psutil

PORT = int(os.environ.get("PORTAL_PORT", "8088"))
BASE = Path(__file__).resolve().parent

ARQ_M3U = BASE / "canais.m3u"
ARQ_BACKUP = BASE / "canais_backup.m3u"
ARQ_REMOVIDOS = BASE / "canais_removidos.m3u"

CATEGORIAS_PADRAO = [
    "Desenhos e Infantil",
    "Filmes e Séries",
    "Notícias e Jornalismo",
    "Esportes",
    "Agro e Campo",
    "Música e Variedades",
    "Educação e Cultura",
    "Religioso",
    "TV Aberta e Regionais",
]

REGRAS_TEMA = [
    ("Desenhos e Infantil", r"\b(kids|infantil|desenho|cartoon|anima[cç][aã]o|nick|gloob|discovery kids|boo|zoo|baby|toons?)\b"),
    ("Filmes e Séries", r"\b(filme|movie|cine|cinema|s[eé]rie|novela|telecine|axn|sony movies|amc|hbo|megapix|studio universal|cult)\b"),
    ("Notícias e Jornalismo", r"\b(not[ií]cia|jornal|news|bandnews|globonews|cnn|jovem pan|record news|sbt news|c[aâ]mara|senado|justi[cç]a|gov|times brasil|uol)\b"),
    ("Esportes", r"\b(esporte|sport|futebol|espn|sportv|combate|ge fast|nsports|woohoo|ufc|mma|t[eê]nis|basquete|v[oô]lei|pesca|fish)\b"),
    ("Agro e Campo", r"\b(agro|rural|boi|criador|terra viva|fazenda|pecu[aá]ria|campo|safra)\b"),
    ("Música e Variedades", r"\b(m[uú]sica|music|vevo|mtv|multishow|gnt|comedy|humor|variedade|pop|rock|rap|dance|k-?pop|clubbing|play tv|loading)\b"),
    ("Educação e Cultura", r"\b(educa[cç][aã]o|cultura|futura|history|document[aá]rio|ci[eê]ncia|arte|sesc|universidade|escola|sa[uú]de)\b"),
    ("Religioso", r"\b(gospel|cat[oó]lic|evang[eé]lic|igreja|deus|jesus|b[ií]blia|can[cç][aã]o nova|aparecida|novo tempo|rede vida|rit|pai eterno|boas novas|mundial)\b"),
]

PADRAO_PT = re.compile(
    r"(\b(pt|pt-br|br|brasil|brazil|portugal|portugu[eê]s|not[ií]cias|jornal|esportes|futebol|desenhos|infantil|filmes|s[eé]ries|novelas|m[uú]sica|variedades|cultura|educa[cç][aã]o|religioso|globo|sbt|record|band|rede tv|tv brasil|futura|aparecida|can[cç][aã]o nova|novo tempo|rede vida|jovem pan|telecine|multishow|gloob|sinal)\b|[\(\[]\s*(pt|pt-br|br)\s*[\)\]])",
    re.IGNORECASE,
)

PADRAO_OUTRO_IDIOMA = re.compile(
    r"([\(\[]\s*(en|us|uk|es|fr|de|it|ru|ar|cn|jp|tr|hi|nl|pl)\s*[\)\]]|\b(english|espa[ñn]ol|franc[eê]s|deutsch|italiano|arabic|noticias|deportes|peliculas|telenovelas|channel|world|international)\b)",
    re.IGNORECASE,
)


def detectar_categoria(texto: str, grupo_m3u: str = "") -> str:
    base_busca = f"{texto} {grupo_m3u}".lower()
    for tema, padrao in REGRAS_TEMA:
        if re.search(padrao, base_busca, re.IGNORECASE):
            return tema
    return "TV Aberta e Regionais"


def eh_portugues(nome: str, grupo: str = "", url: str = "") -> bool:
    texto = f"{nome} {grupo}"
    if PADRAO_PT.search(texto):
        return True
    if re.search(r"\.br(/|$|\?)", url, re.IGNORECASE):
        return True
    if PADRAO_OUTRO_IDIOMA.search(texto):
        return False
    return True


def limpar_nome_canal(bruto: str, url: str) -> str:
    nome = re.sub(r"\s*\([^)]*\)|\s*\[[^\]]*\]", "", bruto or "").strip()
    nome = re.sub(r"\s+", " ", nome)
    if nome:
        return nome
    trecho = url.split("?")[0].rstrip("/").split("/")[-1]
    trecho = re.sub(r"\.(m3u8|mp4|ts)$", "", trecho, flags=re.IGNORECASE)
    return unquote(trecho) or "Novo Canal"


def ler_canais():
    if not ARQ_M3U.exists():
        return []
    canais = []
    linhas = ARQ_M3U.read_text(encoding="utf-8", errors="ignore").splitlines()
    meta_atual = None

    for linha in linhas:
        s = linha.strip()
        if not s or s.startswith("#EXTM3U"):
            continue
        if s.startswith("#EXTINF:"):
            logo_m = re.search(r'tvg-logo="([^"]*)"', s)
            grupo_m = re.search(r'group-title="([^"]*)"', s)
            if "," in s:
                nome = s.split(",", 1)[1].strip()
            else:
                sem_atributos = re.sub(r'[a-zA-Z0-9_-]+="[^"]*"', "", s)
                nome = re.sub(r"^#EXTINF:-?\d*\s*", "", sem_atributos).strip()
            nome = nome or "Canal"
            grupo_limpo = grupo_m.group(1).strip() if grupo_m and grupo_m.group(1).strip() else "TV Aberta e Regionais"
            meta_atual = {
                "nome": nome,
                "logo": logo_m.group(1) if logo_m else "",
                "grupo": grupo_limpo,
                "pt": eh_portugues(nome, grupo_limpo, ""),
            }
        elif not s.startswith("#"):
            if not meta_atual:
                meta_atual = {
                    "nome": limpar_nome_canal("", s),
                    "logo": "",
                    "grupo": "TV Aberta e Regionais",
                    "pt": eh_portugues("", "", s),
                }
            meta_atual["url"] = s
            meta_atual["pt"] = eh_portugues(meta_atual["nome"], meta_atual["grupo"], s)
            canais.append(meta_atual)
            meta_atual = None
    return canais


def urls_removidas() -> set[str]:
    if not ARQ_REMOVIDOS.exists():
        return set()
    return {
        linha.strip()
        for linha in ARQ_REMOVIDOS.read_text(encoding="utf-8", errors="ignore").splitlines()
        if linha.strip() and not linha.strip().startswith("#")
    }


def adicionar_canais_texto(texto_bruto: str, categoria_forcada: str = "AUTO", apenas_pt: bool = True):
    if not ARQ_M3U.exists():
        ARQ_M3U.write_text("#EXTM3U\n", encoding="utf-8")

    if not ARQ_BACKUP.exists():
        shutil.copy2(ARQ_M3U, ARQ_BACKUP)

    existentes = ler_canais()
    urls_existentes = {c["url"].strip() for c in existentes}
    bloqueados = urls_removidas()
    linhas = [l.strip() for l in (texto_bruto or "").splitlines() if l.strip()]

    candidatos = []
    pendente_extinf = None
    contador_auto = 1
    i = 0

    while i < len(linhas):
        l = linhas[i]
        if l.startswith("#EXTM3U"):
            i += 1
            continue
        if l.startswith("#EXTINF:"):
            pendente_extinf = l
            i += 1
            continue
        if l.startswith("#"):
            i += 1
            continue

        if re.match(r"^https?://", l, re.IGNORECASE):
            url = l
            logo = ""
            nome_bruto = ""
            grupo_bruto = ""

            if pendente_extinf:
                logo_m = re.search(r'tvg-logo="([^"]*)"', pendente_extinf)
                grupo_m = re.search(r'group-title="([^"]*)"', pendente_extinf)
                logo = logo_m.group(1) if logo_m else ""
                grupo_bruto = grupo_m.group(1) if grupo_m else ""
                nome_bruto = pendente_extinf.split(",", 1)[1].strip() if "," in pendente_extinf else ""
                pendente_extinf = None
            else:
                nome_bruto = f"Canal Extra {contador_auto}"
                contador_auto += 1

            nome = limpar_nome_canal(nome_bruto, url)
            tema = categoria_forcada if categoria_forcada and categoria_forcada != "AUTO" else detectar_categoria(nome, grupo_bruto)
            candidatos.append({
                "nome": nome,
                "logo": logo,
                "grupo": tema,
                "url": url,
                "pt": eh_portugues(f"{nome} {nome_bruto}", grupo_bruto, url),
            })
        else:
            sep = re.split(r"\s*[,|]\s*(?=https?://)", l, maxsplit=1)
            if len(sep) == 2 and re.match(r"^https?://", sep[1], re.IGNORECASE):
                nome = limpar_nome_canal(sep[0], sep[1])
                url = sep[1].strip()
                tema = categoria_forcada if categoria_forcada and categoria_forcada != "AUTO" else detectar_categoria(nome)
                candidatos.append({
                    "nome": nome,
                    "logo": "",
                    "grupo": tema,
                    "url": url,
                    "pt": eh_portugues(f"{nome} {sep[0]}", "", url),
                })
            pendente_extinf = None
        i += 1

    adicionados = 0
    ignorados_duplicados = 0
    ignorados_bloqueados = 0
    ignorados_idioma = 0
    novos_por_tema = {}

    for item in candidatos:
        if item["url"] in bloqueados:
            ignorados_bloqueados += 1
            continue
        if item["url"] in urls_existentes:
            ignorados_duplicados += 1
            continue
        if apenas_pt and not item["pt"]:
            ignorados_idioma += 1
            continue
        urls_existentes.add(item["url"])
        novos_por_tema.setdefault(item["grupo"], []).append(item)
        adicionados += 1

    if adicionados > 0:
        conteudo_atual = ARQ_M3U.read_text(encoding="utf-8", errors="ignore")
        blocos_novos = ["\n# === ADICIONADOS VIA PORTAL ==="]
        for tema, itens in novos_por_tema.items():
            blocos_novos.append(f"# --- {tema} ---")
            for it in itens:
                logo_attr = f' tvg-logo="{it["logo"]}"' if it["logo"] else ""
                blocos_novos.append(f'#EXTINF:-1{logo_attr} group-title="{tema}",{it["nome"]}')
                blocos_novos.append(it["url"])

        separador = "" if conteudo_atual.endswith("\n") else "\n"
        ARQ_M3U.write_text(conteudo_atual + separador + "\n".join(blocos_novos) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "adicionados": adicionados,
        "ignorados_duplicados": ignorados_duplicados,
        "ignorados_bloqueados": ignorados_bloqueados,
        "ignorados_idioma": ignorados_idioma,
        "canais": ler_canais(),
    }


def remover_canal_m3u(url_alvo: str, nome_alvo: str = ""):
    if not ARQ_M3U.exists():
        return False

    if not ARQ_BACKUP.exists():
        shutil.copy2(ARQ_M3U, ARQ_BACKUP)

    linhas = ARQ_M3U.read_text(encoding="utf-8", errors="ignore").splitlines()
    novas = []
    removidos_bloco = []
    i = 0
    removido = False

    while i < len(linhas):
        atual = linhas[i].strip()
        if atual.startswith("#EXTINF:"):
            j = i + 1
            while j < len(linhas) and (not linhas[j].strip() or linhas[j].strip().startswith("#")):
                j += 1
            if j < len(linhas):
                url_linha = linhas[j].strip()
                nome_linha = atual.split(",", 1)[1].strip() if "," in atual else ""
                if url_linha == url_alvo and (not nome_alvo or nome_linha == nome_alvo):
                    removido = True
                    removidos_bloco.extend(linhas[i:j + 1])
                    i = j + 1
                    continue
        novas.append(linhas[i])
        i += 1

    if removido:
        ARQ_M3U.write_text("\n".join(novas) + "\n", encoding="utf-8")
        cabecalho = "" if ARQ_REMOVIDOS.exists() else "#EXTM3U\n"
        with open(ARQ_REMOVIDOS, "a", encoding="utf-8") as f:
            f.write(cabecalho + "\n".join(removidos_bloco) + "\n")
    return removido


def status_sistema():
    mem = psutil.virtual_memory()
    return {
        "host": socket.gethostname(),
        "cpu": psutil.cpu_percent(interval=0.1),
        "ram_pct": mem.percent,
    }


class PortalHandler(BaseHTTPRequestHandler):
    def _send(self, code: int, ctype: str, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        rota = unquote(self.path.split("?")[0])
        if rota == "/api/dados":
            dados = {"canais": ler_canais(), "sistema": status_sistema()}
            self._send(200, "application/json; charset=utf-8", json.dumps(dados).encode("utf-8"))
        elif rota in ("/", "/portal.html"):
            self._send(200, "text/html; charset=utf-8", (BASE / "portal.html").read_bytes())
        else:
            self._send(404, "text/plain", b"Rota invalida")

    def do_POST(self):
        rota = unquote(self.path.split("?")[0])
        if rota == "/api/remover-canal":
            tam = int(self.headers.get("Content-Length", "0"))
            corpo = json.loads(self.rfile.read(tam).decode("utf-8")) if tam else {}
            ok = remover_canal_m3u(corpo.get("url", ""), corpo.get("nome", ""))
            resp = {"ok": ok, "canais": ler_canais()}
            self._send(200, "application/json; charset=utf-8", json.dumps(resp).encode("utf-8"))
        elif rota == "/api/adicionar-canais":
            tam = int(self.headers.get("Content-Length", "0"))
            corpo = json.loads(self.rfile.read(tam).decode("utf-8")) if tam else {}
            resp = adicionar_canais_texto(
                corpo.get("texto", ""),
                corpo.get("categoria", "AUTO"),
                bool(corpo.get("apenas_pt", True)),
            )
            self._send(200, "application/json; charset=utf-8", json.dumps(resp).encode("utf-8"))
        else:
            self._send(404, "text/plain", b"Rota invalida")

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    print(f"PORTAL RETRO TV ATIVO em http://localhost:{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), PortalHandler).serve_forever()