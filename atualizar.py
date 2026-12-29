#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Atualizador portátil via GitHub Releases (100% biblioteca padrão Python).
- Verifica integridade criptográfica SHA-256 (.zip + .zip.sha256 + manifest.json)
- Atualização delta (grava apenas arquivos que realmente mudaram, escrita atômica)
- Preserva integralmente as pastas data/ (banco SQLite e backups) e python/.
"""

import datetime
import hashlib
import hmac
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
PRE_UPDATE_BACKUP_DIR = BACKUP_DIR / "pre-update"
MAX_BACKUPS_PRE_UPDATE = 15

GITHUB_REPO = "hadelrachid/registro-pacientes"
API_LATEST_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

# Pastas, arquivos e extensões NUNCA sobrescritos durante uma atualização
PASTAS_PROTEGIDAS = {"data", "python", ".git", "__pycache__", "dist"}
ARQUIVOS_INTERNOS_ZIP = {"manifest.json"}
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


def _http_get(url: str, timeout: int = 15) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "UPA-Eugenio-de-Melo-Radiologia-Updater",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def extrair_sha256_texto(conteudo: str) -> str:
    """Extrai hash SHA-256 (64 chars hex) de um arquivo .sha256 padrão."""
    m = re.search(r"\b([a-fA-F0-9]{64})\b", str(conteudo or ""))
    return m.group(1).lower() if m else ""


def verificar_sha256_bytes(dados: bytes, sha256_esperado: str) -> tuple:
    """Retorna (valido: bool, sha256_calculado: str)."""
    esperado = extrair_sha256_texto(sha256_esperado)
    calculado = hashlib.sha256(dados).hexdigest().lower()
    if not esperado:
        return False, calculado
    return hmac.compare_digest(calculado, esperado), calculado


def _localizar_assets_oficiais(assets: list) -> tuple:
    """Localiza o par oficial registro-pacientes-*.zip e .zip.sha256 na Release."""
    if not isinstance(assets, list):
        return "", ""
    por_nome = {
        str(a.get("name") or ""): str(a.get("browser_download_url") or "")
        for a in assets
        if isinstance(a, dict)
    }
    for nome, url_zip in por_nome.items():
        if re.match(r"^registro-pacientes-v[\d.]+\.zip$", nome) and url_zip:
            url_sha = por_nome.get(f"{nome}.sha256", "")
            return url_zip, url_sha
    return "", ""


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

    asset_zip_url, asset_sha_url = _localizar_assets_oficiais(rel.get("assets", []))
    disponivel = _parse_versao(tag) > _parse_versao(atual)
    return {
        "ok": True,
        "versao_atual": atual,
        "versao_remota": tag,
        "disponivel": disponivel,
        "titulo": str(rel.get("name") or tag),
        "notas": str(rel.get("body") or ""),
        "url_release": str(rel.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases"),
        "zip_url": asset_zip_url or str(rel.get("zipball_url") or ""),
        "sha256_url": asset_sha_url,
        "sha256_disponivel": bool(asset_zip_url and asset_sha_url),
        "publicado_em": str(rel.get("published_at") or ""),
    }


def _limpar_backups_pre_update(pasta: Path = None) -> None:
    alvo = pasta or PRE_UPDATE_BACKUP_DIR
    if not alvo.is_dir():
        return
    arquivos = sorted(alvo.glob("radiologia_pre_update_*.db"), key=lambda p: p.stat().st_mtime)
    for velho in arquivos[:-MAX_BACKUPS_PRE_UPDATE]:
        try:
            velho.unlink()
        except OSError:
            pass
        sha_f = velho.with_suffix(".db.sha256")
        if sha_f.exists():
            try:
                sha_f.unlink()
            except OSError:
                pass


def verificar_integridade_sqlite(caminho_db: Path) -> bool:
    """Verifica se um arquivo SQLite abre e passa no PRAGMA quick_check."""
    if not caminho_db.is_file() or caminho_db.stat().st_size == 0:
        return False
    conn = None
    try:
        conn = sqlite3.connect(str(caminho_db), timeout=5.0)
        row = conn.execute("PRAGMA quick_check").fetchone()
        return bool(row and str(row[0]).lower() == "ok")
    except Exception:
        return False
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def criar_backup_pre_update(
    versao_atual: str = "",
    versao_nova: str = "",
    db_path: Path = None,
    pasta_destino: Path = None,
) -> Path:
    """Cria backup íntegro via VACUUM INTO na pasta dedicada data/backups/pre-update/ + .sha256."""
    origem = db_path or DB_PATH
    if not origem.is_file():
        return None
    destino_dir = pasta_destino or PRE_UPDATE_BACKUP_DIR
    destino_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    v_de = re.sub(r"[^a-zA-Z0-9._-]", "", str(versao_atual or "atual"))
    v_para = re.sub(r"[^a-zA-Z0-9._-]", "", str(versao_nova or "nova"))
    nome = f"radiologia_pre_update_{v_de}_para_{v_para}_{ts}.db"
    destino = destino_dir / nome
    tmp = destino_dir / (nome + ".tmp")
    if tmp.exists():
        tmp.unlink()

    conn = sqlite3.connect(str(origem), timeout=10.0)
    try:
        sql_path = str(tmp).replace("'", "''")
        conn.execute(f"VACUUM INTO '{sql_path}'")
    finally:
        conn.close()

    os.replace(str(tmp), str(destino))
    sha = hashlib.sha256(destino.read_bytes()).hexdigest()
    destino.with_suffix(".db.sha256").write_text(f"{sha}  {nome}\n", encoding="utf-8")
    _limpar_backups_pre_update(destino_dir)
    return destino


def listar_backups_pre_update(pasta_destino: Path = None) -> list:
    """Lista os backups salvos em data/backups/pre-update/ do mais recente para o mais antigo."""
    alvo = pasta_destino or PRE_UPDATE_BACKUP_DIR
    if not alvo.is_dir():
        return []
    itens = []
    for p in sorted(alvo.glob("radiologia_pre_update_*.db"), key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        sha_file = p.with_suffix(".db.sha256")
        itens.append({
            "arquivo": p.name,
            "caminho": str(p),
            "data": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M:%S"),
            "tamanho_kb": round(st.st_size / 1024, 1),
            "tem_sha256": sha_file.is_file(),
        })
    return itens


def restaurar_backup_banco(
    nome_arquivo: str = "",
    db_path: Path = None,
    pasta_backups: Path = None,
    pasta_fallback: Path = None,
) -> dict:
    """
    Restaura um backup íntegro da pasta data/backups/pre-update/ (ou fallback data/backups/)
    para data/radiologia.db. Valida SHA-256 (se presente) e PRAGMA quick_check antes de substituir.
    Usa VACUUM INTO na cópia de segurança do banco atual para incluir transações ainda no WAL.
    """
    alvo_db = (db_path or DB_PATH).resolve()
    pasta = (pasta_backups or PRE_UPDATE_BACKUP_DIR).resolve()

    origem = None
    if nome_arquivo:
        if not pasta.is_dir():
            return {"ok": False, "erro": "Pasta de backups pré-atualização não encontrada."}
        nome_limpo = Path(nome_arquivo).name
        cand = (pasta / nome_limpo).resolve()
        if not str(cand).startswith(str(pasta)) or not cand.is_file():
            return {"ok": False, "erro": f"Backup '{nome_limpo}' não encontrado em backups/pre-update."}
        origem = cand
    else:
        candidatos = []
        if pasta.is_dir():
            candidatos.extend(pasta.glob("radiologia_pre_update_*.db"))
        if pasta_fallback is not None:
            fb = Path(pasta_fallback).resolve()
            if fb.is_dir():
                candidatos.extend(
                    p for p in fb.glob("radiologia_*.db")
                    if not p.name.startswith("radiologia_corrompido_")
                )
        # Ordena todos (pre-update + diários + manuais) pelo mais recente primeiro
        candidatos.sort(key=lambda x: x.stat().st_mtime, reverse=True)
        for cand in candidatos:
            sha_f = cand.with_suffix(".db.sha256")
            if sha_f.is_file():
                ok_s, _ = verificar_sha256_bytes(cand.read_bytes(), sha_f.read_text(encoding="utf-8", errors="ignore"))
                if not ok_s:
                    continue
            if verificar_integridade_sqlite(cand):
                origem = cand
                break
        if origem is None:
            return {"ok": False, "erro": "Nenhum backup íntegro disponível para restaurar."}

    # 1. Valida SHA-256 do backup (se houver arquivo .sha256)
    sha_file = origem.with_suffix(".db.sha256")
    if sha_file.is_file():
        ok_sha, _ = verificar_sha256_bytes(origem.read_bytes(), sha_file.read_text(encoding="utf-8", errors="ignore"))
        if not ok_sha:
            return {"ok": False, "erro": f"Backup '{origem.name}' falhou na verificação SHA-256 e não pode ser restaurado."}

    # 2. Valida integridade SQLite do backup
    if not verificar_integridade_sqlite(origem):
        return {"ok": False, "erro": f"Backup '{origem.name}' não passou na verificação de integridade SQLite."}

    # 3. Salva cópia consistente (incluindo WAL via VACUUM INTO) do banco atual antes de sobrescrever
    bkp_seguranca = ""
    if alvo_db.is_file():
        pasta.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        copia_seg = pasta / f"antes_restaurar_{ts}.db"
        salvou_vacuum = False
        if verificar_integridade_sqlite(alvo_db):
            conn_seg = None
            try:
                conn_seg = sqlite3.connect(str(alvo_db), timeout=5.0)
                sql_seg = str(copia_seg).replace("'", "''")
                conn_seg.execute(f"VACUUM INTO '{sql_seg}'")
                salvou_vacuum = True
                bkp_seguranca = copia_seg.name
            except Exception:
                salvou_vacuum = False
            finally:
                if conn_seg is not None:
                    try:
                        conn_seg.close()
                    except Exception:
                        pass
        if not salvou_vacuum:
            try:
                copia_seg.write_bytes(alvo_db.read_bytes())
                bkp_seguranca = copia_seg.name
            except OSError:
                pass

    # 4. Substituição atômica + remoção de arquivos WAL/SHM antigos
    alvo_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = alvo_db.with_suffix(".db.restore_tmp")
    tmp_db.write_bytes(origem.read_bytes())
    for sufixo in ("-wal", "-shm"):
        aux = Path(str(alvo_db) + sufixo)
        if aux.exists():
            try:
                aux.unlink()
            except OSError:
                pass
    os.replace(str(tmp_db), str(alvo_db))

    if not verificar_integridade_sqlite(alvo_db):
        return {"ok": False, "erro": "Falha ao validar banco após restauração."}

    return {
        "ok": True,
        "arquivo_restaurado": origem.name,
        "copia_seguranca": bkp_seguranca,
        "mensagem": f"Banco restaurado com sucesso a partir de '{origem.name}'.",
    }


def aplicar_pacote_zip(
    zip_bytes: bytes,
    base_dir: Path = None,
    sha256_esperado: str = "",
) -> dict:
    """
    Valida SHA-256 (do pacote e do manifest.json interno) e aplica apenas
    arquivos alterados de forma atômica, preservando data/ e python/.
    """
    alvo_base = (base_dir or BASE_DIR).resolve()
    sha_calculado = hashlib.sha256(zip_bytes).hexdigest().lower()
    sha_verificado = False

    if sha256_esperado:
        valido, sha_calculado = verificar_sha256_bytes(zip_bytes, sha256_esperado)
        if not valido:
            return {
                "ok": False,
                "erro": "Falha na verificação SHA-256 do pacote baixado! Atualização abortada por segurança.",
                "sha256_calculado": sha_calculado,
            }
        sha_verificado = True

    atualizados = []
    inalterados = 0
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            membros = [m for m in zf.infolist() if not m.is_dir()]
            if not membros:
                return {"ok": False, "erro": "Pacote ZIP vazio."}

            # Detecta se o ZIP tem pasta raiz única (ex: zipball do GitHub) ou se é plano (pacote oficial)
            primeiros = {Path(m.filename).parts[0] for m in membros if Path(m.filename).parts}
            tem_pasta_raiz = (
                len(primeiros) == 1
                and all(len(Path(m.filename).parts) > 1 for m in membros)
                and next(iter(primeiros)) not in {"css", "js", "img", "simulador", "tests", "tools"}
            )

            # Lê manifest.json interno (se existir) para validação SHA-256 por arquivo
            manifest_files = {}
            for m in membros:
                partes = Path(m.filename).parts
                rel_p = partes[1:] if tem_pasta_raiz else partes
                if len(rel_p) == 1 and rel_p[0] == "manifest.json":
                    man = json.loads(zf.read(m.filename).decode("utf-8"))
                    if isinstance(man, dict) and isinstance(man.get("files"), dict):
                        manifest_files = man["files"]
                    break

            # Fase 1: leitura e validação integral em memória antes de tocar no disco
            pendentes = []
            for m in membros:
                partes = Path(m.filename).parts
                rel_partes = partes[1:] if tem_pasta_raiz else partes
                if not rel_partes or ".." in rel_partes:
                    continue
                if rel_partes[0] in PASTAS_PROTEGIDAS:
                    continue
                if len(rel_partes) == 1 and rel_partes[0] in ARQUIVOS_INTERNOS_ZIP:
                    continue
                rel_path = Path(*rel_partes)
                if rel_path.suffix.lower() in EXTENSOES_PROTEGIDAS:
                    continue

                destino = (alvo_base / rel_path).resolve()
                if not str(destino).startswith(str(alvo_base)):
                    continue

                conteudo = zf.read(m.filename)
                rel_posix = rel_path.as_posix()
                if manifest_files and rel_posix in manifest_files:
                    sha_arq_esp = str(manifest_files[rel_posix].get("sha256") or "")
                    if sha_arq_esp:
                        ok_arq, _ = verificar_sha256_bytes(conteudo, sha_arq_esp)
                        if not ok_arq:
                            return {
                                "ok": False,
                                "erro": f"Falha na verificação SHA-256 do arquivo interno '{rel_posix}'. Atualização abortada.",
                            }

                pendentes.append((rel_posix, destino, conteudo))

            # Fase 2: escrita delta + atômica (só sobrescreve arquivos que mudaram)
            for rel_posix, destino, conteudo in pendentes:
                if destino.is_file():
                    sha_local = hashlib.sha256(destino.read_bytes()).hexdigest()
                    sha_novo = hashlib.sha256(conteudo).hexdigest()
                    if sha_local == sha_novo:
                        inalterados += 1
                        continue
                destino.parent.mkdir(parents=True, exist_ok=True)
                tmp = destino.with_suffix(destino.suffix + ".upd_tmp")
                tmp.write_bytes(conteudo)
                os.replace(str(tmp), str(destino))
                atualizados.append(rel_posix)
    except zipfile.BadZipFile:
        return {"ok": False, "erro": "Pacote ZIP inválido ou corrompido."}
    except Exception as e:
        return {"ok": False, "erro": f"Erro ao aplicar arquivos da atualização: {e}"}

    return {
        "ok": True,
        "sha256_verificado": sha_verificado,
        "sha256": sha_calculado,
        "arquivos_atualizados": len(atualizados),
        "arquivos_inalterados": inalterados,
        "lista_atualizados": atualizados,
    }


def aplicar_atualizacao(versao_atual: str = None, criar_backup_fn=None) -> dict:
    """
    Baixa a última Release do GitHub, valida SHA-256 e atualiza apenas arquivos alterados,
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

    # 1. Exige arquivo .sha256 oficial na Release (sem fallback inseguro para zipball)
    if not info.get("sha256_url"):
        return {
            "ok": False,
            "erro": "Atualização abortada: esta release não possui arquivo .sha256 oficial para verificação de integridade.",
        }
    try:
        sha_txt = _http_get(info["sha256_url"], timeout=15).decode("utf-8", errors="ignore")
        sha_esperado = extrair_sha256_texto(sha_txt)
        if not sha_esperado:
            return {"ok": False, "erro": "Arquivo .sha256 da release está inválido ou vazio. Atualização abortada."}
    except Exception as e:
        return {"ok": False, "erro": f"Falha ao baixar arquivo .sha256 da release: {e}"}

    # 2. Download do ZIP da release
    try:
        zip_bytes = _http_get(zip_url, timeout=30)
    except Exception as e:
        return {"ok": False, "erro": f"Falha ao baixar atualização do GitHub: {e}"}

    # 3. Backup preventivo obrigatório do SQLite na pasta dedicada data/backups/pre-update/
    backup_nome = ""
    bkp_path_verif = None
    if criar_backup_fn is not None:
        bkp = criar_backup_fn(info["versao_atual"], info["versao_remota"])
        if isinstance(bkp, Path):
            bkp_path_verif = bkp
            backup_nome = f"pre-update/{bkp.name}" if bkp.parent.name == "pre-update" else bkp.name
        else:
            backup_nome = str(bkp or "")
    else:
        bkp_pre = criar_backup_pre_update(
            versao_atual=info["versao_atual"],
            versao_nova=info["versao_remota"],
        )
        if bkp_pre is not None:
            bkp_path_verif = bkp_pre
            backup_nome = f"pre-update/{bkp_pre.name}"

    if DB_PATH.is_file():
        if bkp_path_verif is None or not verificar_integridade_sqlite(bkp_path_verif):
            return {
                "ok": False,
                "erro": "Atualização abortada: não foi possível criar e validar o backup preventivo do banco de dados.",
            }

    # 4. Validação SHA-256 + aplicação delta atômica
    res_zip = aplicar_pacote_zip(zip_bytes, base_dir=BASE_DIR, sha256_esperado=sha_esperado)
    if not res_zip.get("ok"):
        return res_zip

    selo = "SHA-256 verificado" if res_zip["sha256_verificado"] else "zipball"
    return {
        "ok": True,
        "atualizado": True,
        "versao_anterior": info["versao_atual"],
        "versao_nova": info["versao_remota"],
        "sha256_verificado": res_zip["sha256_verificado"],
        "sha256": res_zip["sha256"],
        "arquivos_atualizados": res_zip["arquivos_atualizados"],
        "arquivos_inalterados": res_zip["arquivos_inalterados"],
        "backup_db": backup_nome,
        "mensagem": (
            f"Atualizado de {info['versao_atual']} para {info['versao_remota']} "
            f"({res_zip['arquivos_atualizados']} alterados, {res_zip['arquivos_inalterados']} mantidos · {selo}). "
            "Reinicie o sistema para aplicar."
        ),
    }


def main():
    if "--restaurar" in sys.argv:
        print("=" * 60)
        print("  Restauração de Backup Pré-Atualização — Mini-RIS")
        print("=" * 60)
        idx = sys.argv.index("--restaurar")
        alvo = sys.argv[idx + 1] if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("-") else ""
        res = restaurar_backup_banco(alvo)
        if not res.get("ok"):
            print(f"  [ERRO] {res.get('erro')}")
            sys.exit(1)
        print(f"  [OK] {res.get('mensagem')}")
        print("=" * 60)
        return

    print("=" * 60)
    print("  Atualizador SHA-256 — Registro de Radiologia (Mini-RIS)")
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
    if res.get("sha256"):
        print(f"  SHA-256         : {res['sha256']} ({'VERIFICADO' if res.get('sha256_verificado') else 'calculado'})")
    if res.get("backup_db"):
        print(f"  Backup preventivo salvo em: data/backups/{res['backup_db']}")
    print("=" * 60)


if __name__ == "__main__":
    main()
