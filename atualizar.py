#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Atualizador portátil via GitHub Releases (100% biblioteca padrão Python).
Preserva integralmente as pastas data/ (banco SQLite e backups) e python/.
"""

import datetime
import io
import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "radiologia.db"
BACKUP_DIR = DATA_DIR / "backups"

GITHUB_REPO = "hadelrachid/registro-pacientes"
API_LATEST_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

# Pastas e extensões NUNCA sobrescritas durante uma atualização
PASTAS_PROTEGIDAS = {"data", "python", ".git", "__pycache__"}
EXTENSOES_PROTEGIDAS = {".db", ".db-wal", ".db-shm", ".lnk"}


def _parse_versao(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:4])


def _ler_versao_local() -> str:
    srv = BASE_DIR / "servidor.py"
    if srv.exists():
        m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', srv.read_text(encoding="utf-8"))
        if m:
            return m.group(1)
    return "v0.0.0"


def _http_get(url: str, timeout: int = 12) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "UPA-Eugenio-de-Melo-Radiologia-Updater",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def verificar_atualizacao(versao_atual: str = None) -> dict:
    """Consulta a última Release no GitHub e compara com a versão local."""
    atual = versao_atual or _ler_versao_local()
    try:
        bruto = _http_get(API_LATEST_URL, timeout=10)
        rel = json.loads(bruto.decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {
            "ok": False,
            "erro": f"Erro ao consultar GitHub (HTTP {e.code}). Verifique se há releases publicadas.",
        }
    except Exception as e:
        return {
            "ok": False,
            "erro": f"Não foi possível conectar ao GitHub (sem internet ou rede bloqueada): {e}",
        }

    tag = str(rel.get("tag_name") or "").strip()
    if not tag:
        return {"ok": False, "erro": "Nenhuma release encontrada no repositório."}

    disponivel = _parse_versao(tag) > _parse_versao(atual)
    return {
        "ok": True,
        "versao_atual": atual,
        "versao_remota": tag,
        "disponivel": disponivel,
        "titulo": str(rel.get("name") or tag),
        "notas": str(rel.get("body") or ""),
        "url_release": str(rel.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases"),
        "zip_url": str(rel.get("zipball_url") or ""),
        "publicado_em": str(rel.get("published_at") or ""),
    }


def _backup_banco_standalone() -> str:
    if not DB_PATH.exists():
        return ""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    destino = BACKUP_DIR / f"radiologia_pre_update_{ts}.db"
    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    try:
        sql_path = str(destino).replace("'", "''")
        conn.execute(f"VACUUM INTO '{sql_path}'")
    finally:
        conn.close()
    return destino.name


def aplicar_atualizacao(versao_atual: str = None, criar_backup_fn=None) -> dict:
    """
    Baixa a última Release do GitHub e atualiza apenas arquivos de código,
    preservando data/ (pacientes e backups) e python/.
    """
    info = verificar_atualizacao(versao_atual)
    if not info.get("ok"):
        return info

    if not info.get("disponivel"):
        return {
            "ok": True,
            "atualizado": False,
            "mensagem": f"Sistema já está na versão mais recente ({info['versao_atual']}).",
            "versao_atual": info["versao_atual"],
            "versao_nova": info["versao_remota"],
        }

    zip_url = info.get("zip_url")
    if not zip_url:
        return {"ok": False, "erro": "URL de download da release não encontrada."}

    # 1. Backup preventivo do SQLite antes de tocar em qualquer arquivo
    backup_nome = ""
    if criar_backup_fn is not None:
        bkp = criar_backup_fn()
        backup_nome = bkp.name if isinstance(bkp, Path) else str(bkp or "")
    else:
        backup_nome = _backup_banco_standalone()

    # 2. Download do ZIP da release
    try:
        zip_bytes = _http_get(zip_url, timeout=30)
    except Exception as e:
        return {"ok": False, "erro": f"Falha ao baixar atualização do GitHub: {e}"}

    # 3. Extração seletiva e atômica
    atualizados = []
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                partes = Path(member.filename).parts
                if len(partes) <= 1:
                    continue
                rel_partes = partes[1:]  # remove pasta raiz do zipball do GitHub
                if ".." in rel_partes or rel_partes[0] in PASTAS_PROTEGIDAS:
                    continue
                rel_path = Path(*rel_partes)
                if rel_path.suffix.lower() in EXTENSOES_PROTEGIDAS:
                    continue

                destino = (BASE_DIR / rel_path).resolve()
                if not str(destino).startswith(str(BASE_DIR)):
                    continue

                destino.parent.mkdir(parents=True, exist_ok=True)
                conteudo = zf.read(member.filename)
                tmp = destino.with_suffix(destino.suffix + ".upd_tmp")
                tmp.write_bytes(conteudo)
                os.replace(str(tmp), str(destino))
                atualizados.append(str(rel_path).replace("\\", "/"))
    except Exception as e:
        return {"ok": False, "erro": f"Erro ao aplicar arquivos da atualização: {e}"}

    return {
        "ok": True,
        "atualizado": True,
        "versao_anterior": info["versao_atual"],
        "versao_nova": info["versao_remota"],
        "arquivos_atualizados": len(atualizados),
        "backup_db": backup_nome,
        "mensagem": f"Atualizado de {info['versao_atual']} para {info['versao_remota']} ({len(atualizados)} arquivos). Reinicie o sistema para aplicar.",
    }


def main():
    print("=" * 60)
    print("  Atualizador — UPA 24 H - Eugênio de Melo (GitHub Releases)")
    print("=" * 60)
    atual = _ler_versao_local()
    print(f"  Versão instalada: {atual}")
    print("  Consultando GitHub...")

    res = aplicar_atualizacao(atual)
    if not res.get("ok"):
        print(f"  [ERRO] {res.get('erro')}")
        sys.exit(1)

    if not res.get("atualizado"):
        print(f"  [OK] {res.get('mensagem')}")
        return

    print(f"  [OK] {res.get('mensagem')}")
    if res.get("backup_db"):
        print(f"  Backup preventivo salvo em: data/backups/{res['backup_db']}")
    print("=" * 60)


if __name__ == "__main__":
    main()
