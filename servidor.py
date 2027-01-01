#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Clínica Radiológica — Servidor Local Portátil (Python stdlib + SQLite)
Compatível com Python 3.8+ (incluindo Windows Embeddable Package).
Zero dependências externas.
"""

import argparse
import datetime
import hashlib
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
import zipfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from atualizar import (
    aplicar_atualizacao,
    criar_backup_pre_update,
    listar_backups_pre_update,
    restaurar_backup_banco,
    verificar_atualizacao,
    verificar_integridade_sqlite,
)
from dicom_mwl import (
    CONFIG_MWL_PADRAO,
    MODALIDADES_VALIDAS,
    MiniRisService,
    detectar_ip_local,
    gerar_codigo_exame_estavel,
    mesclar_config_mwl,
)
from exportar_xlsx import gerar_pacote_anual_zip, gerar_relatorio_xlsx

DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "radiologia.db"
BACKUP_DIR = DATA_DIR / "backups"
ARQUIVOS_DIR = DATA_DIR / "arquivos"
LOGO_CUSTOM_PATH = DATA_DIR / "logo_custom.png"
LOGO_PADRAO_PATH = BASE_DIR / "img" / "logo.png"
EXCEL_ORIGEM = DATA_DIR / "REGISTRO DE PACIENTES.xlsx"

APP_VERSION = "v1.7.2"
IDENTIDADE_PADRAO = {
    "titulo": "UPA 24 H - Eugênio de Melo",
    "subtitulo": "Prefeitura de São José dos Campos/SP",
    "pacs_id_ativo": True,
    "pacs_id_sigla": "EM",
    "pacs_id_incluir_clinica": True,
    "pacs_id_incluir_data": True,
}
PLANTAO_CONFIG_PADRAO = {
    "exigir_login": False,
    "duracao_horas": 24,
    "exigir_admin_excluir": False,
}
MAX_BACKUPS_DIARIOS = 30
MAX_BACKUPS_MANUAIS = 20
BACKUP_DIARIO_INTERVALO_SEG = 15 * 60  # 15 minutos
MAX_JSON_BYTES = 2 * 1024 * 1024  # 2 MB
ADMIN_TOKEN_TTL_SEG = 8 * 3600    # 8 horas (1 plantão)
LOGIN_MAX_FALHAS = 5
LOGIN_BLOQUEIO_SEG = 60

DB_LOCK = threading.RLock()
ADMIN_TOKENS = {}       # token -> timestamp expiração
OPERADOR_TOKENS = {}    # token -> {"id", "usuario", "nome", "perfil", "exp"}
LOGIN_TENTATIVAS = {}   # ip -> {"falhas": int, "bloqueado_ate": float}
_HOSTS_CACHE = {"ts": 0.0, "hosts": set()}
SENHA_ADMIN_PADRAO = "1234"
ALLOWED_STATIC_DIRS = {"css", "js", "img"}
ALLOWED_STATIC_FILES = {"index.html", "favicon.ico"}
INSTANCE_LOCK_FH = None


class PayloadTooLargeError(Exception):
    pass


class UnsupportedMediaTypeError(Exception):
    pass


def adquirir_lock_instancia() -> bool:
    """Impede duas instâncias simultâneas de servidor.py sobre o mesmo diretório data/."""
    global INSTANCE_LOCK_FH
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = DATA_DIR / ".servidor.lock"
    fh = open(lock_path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()}\n")
        fh.flush()
        INSTANCE_LOCK_FH = fh
        return True
    except OSError:
        fh.close()
        return False


def liberar_lock_instancia() -> None:
    global INSTANCE_LOCK_FH
    if INSTANCE_LOCK_FH is not None:
        try:
            if os.name == "nt":
                import msvcrt
                INSTANCE_LOCK_FH.seek(0)
                msvcrt.locking(INSTANCE_LOCK_FH.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(INSTANCE_LOCK_FH.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            INSTANCE_LOCK_FH.close()
        except OSError:
            pass
        INSTANCE_LOCK_FH = None


def _hash_senha(senha: str, salt_hex: str = None) -> str:
    if not salt_hex:
        salt_hex = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), bytes.fromhex(salt_hex), 100_000)
    return f"{salt_hex}${dk.hex()}"


def _verificar_senha(senha: str, armazenado: str) -> bool:
    try:
        salt_hex, hash_hex = armazenado.split("$", 1)
    except ValueError:
        return False
    calculado = _hash_senha(senha, salt_hex).split("$", 1)[1]
    return hmac.compare_digest(calculado, hash_hex)


# ============================================================================
# UTILITÁRIOS
# ============================================================================

def normalizar_texto(s: str) -> str:
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.strip().lower()


def agora_iso() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def iso_para_br(iso_str: str) -> str:
    if not iso_str:
        return ""
    s = str(iso_str).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}:\d{2}))?", s)
    if m:
        y, mo, d, hms = m.group(1), m.group(2), m.group(3), m.group(4) or "00:00:00"
        return f"{d}/{mo}/{y} {hms}"
    return s


def converter_data_excel_para_iso(valor) -> str:
    """Converte serial numérico do Excel, ISO ou DD/MM/AAAA para YYYY-MM-DD HH:MM:SS."""
    if valor is None or str(valor).strip() == "":
        return agora_iso()

    s = str(valor).strip()

    # Já está em formato ISO (YYYY-MM-DD HH:MM:SS ou YYYY-MM-DD)
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?", s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        hh = int(m_iso.group(4) or 0)
        mm = int(m_iso.group(5) or 0)
        ss = int(m_iso.group(6) or 0)
        return f"{y:04d}-{mo:02d}-{d:02d} {hh:02d}:{mm:02d}:{ss:02d}"

    # Formato brasileiro (DD/MM/YYYY HH:MM:SS)
    m_br = re.match(r"^(\d{2})/(\d{2})/(\d{4})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?", s)
    if m_br:
        d, mo, y = int(m_br.group(1)), int(m_br.group(2)), int(m_br.group(3))
        hh = int(m_br.group(4) or 0)
        mm = int(m_br.group(5) or 0)
        ss = int(m_br.group(6) or 0)
        return f"{y:04d}-{mo:02d}-{d:02d} {hh:02d}:{mm:02d}:{ss:02d}"

    # Serial numérico do Excel (base 1899-12-30)
    try:
        serial = float(s.replace(",", "."))
        if serial > 1000:
            base = datetime.datetime(1899, 12, 30)
            dt = base + datetime.timedelta(days=serial)
            return dt.strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        pass

    return agora_iso()


# ============================================================================
# LEITOR XLSX PURO (STDLIB — SEM DEPENDÊNCIAS EXTERNAS)
# ============================================================================

def _col_para_indice(col_ref: str) -> int:
    letras = re.sub(r"[^A-Z]", "", col_ref.upper())
    idx = 0
    for ch in letras:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def ler_xlsx(caminho: Path) -> dict:
    """Lê um arquivo .xlsx usando apenas zipfile + xml.etree.ElementTree."""
    ns = {
        "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    }
    abas = {}
    with zipfile.ZipFile(caminho, "r") as z:
        shared_strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            sst = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in sst.findall("m:si", ns):
                texto = "".join(t.text or "" for t in si.findall(".//m:t", ns))
                shared_strings.append(texto)

        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rel_map = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}

        for sheet in wb.findall(".//m:sheet", ns):
            nome = sheet.attrib["name"]
            rid = sheet.attrib[
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            ]
            target = rel_map[rid].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target

            ws = ET.fromstring(z.read(target))
            linhas = []
            for row in ws.findall(".//m:sheetData/m:row", ns):
                celulas = {}
                max_col = -1
                for c in row.findall("m:c", ns):
                    ref = c.attrib.get("r", "")
                    col_idx = _col_para_indice(ref)
                    if col_idx > max_col:
                        max_col = col_idx
                    tipo = c.attrib.get("t", "")
                    val = ""
                    if tipo == "s":
                        v = c.find("m:v", ns)
                        if v is not None and v.text is not None:
                            idx = int(v.text)
                            val = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
                    elif tipo == "inlineStr":
                        val = "".join(t.text or "" for t in c.findall(".//m:t", ns))
                    else:
                        v = c.find("m:v", ns)
                        if v is not None and v.text is not None:
                            val = v.text
                    celulas[col_idx] = val

                if max_col >= 0:
                    linha = [celulas.get(i, "") for i in range(max_col + 1)]
                    linhas.append(linha)
            abas[nome] = linhas
    return abas


def extrair_registros_de_xlsx_bytes(dados: bytes) -> list:
    """Extrai registros de um arquivo .xlsx (em bytes) para a Área de Estudo sem tocar no banco."""
    abas = ler_xlsx(io.BytesIO(dados))
    abas_norm = {normalizar_texto(nome): (nome, linhas) for nome, linhas in abas.items()}
    alvo = None
    for chave in ("registros do mes", "todos os registros", "registro"):
        if chave in abas_norm:
            alvo = abas_norm[chave][1]
            break
    if alvo is None:
        # fallback: primeira aba com cabeçalho contendo 'paciente' e 'exame'
        for _, linhas in abas.values():
            if linhas:
                cab = " ".join(normalizar_texto(x) for x in linhas[0])
                if "paciente" in cab and "exame" in cab:
                    alvo = linhas
                    break
    if not alvo or len(alvo) < 2:
        return []

    resultado = []
    for idx, linha in enumerate(alvo[1:], start=1):
        if not linha:
            continue
        padded = linha + [""] * (9 - len(linha))
        col0 = str(padded[0]).strip()
        col1 = str(padded[1]).strip()
        col2 = str(padded[2]).strip()
        if normalizar_texto(col1) == "total" or normalizar_texto(col0) == "total":
            continue
        if not col0 and not col2:
            continue
        try:
            num = int(float(col0))
        except ValueError:
            num = idx
        data_iso = converter_data_excel_para_iso(padded[1])
        try:
            incid = max(1, int(float(str(padded[7]).strip() or "1")))
        except ValueError:
            incid = 1
        resultado.append({
            "id": idx,
            "numero": num,
            "data_hora": data_iso,
            "data": iso_para_br(data_iso),
            "nome": col2,
            "faa": str(padded[3]).strip(),
            "medico": str(padded[4]).strip(),
            "clinica": str(padded[5]).strip(),
            "exames": str(padded[6]).strip(),
            "incidencias": incid,
            "tecnico": str(padded[8]).strip(),
        })
    return resultado


def extrair_registros_de_arquivo_estudo(nome_arquivo: str, dados: bytes) -> list:
    """Aceita .xlsx individual ou .zip anual exportado pelo sistema."""
    nome_low = (nome_arquivo or "").lower()
    if nome_low.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(dados), "r") as z:
            nomes_xlsx = sorted(n for n in z.namelist() if n.lower().endswith(".xlsx"))
            # Se houver 00_Resumo_Anual_*.xlsx, ele já contém todos os registros consolidados
            consolidado = [n for n in nomes_xlsx if "resumo_anual" in n.lower()]
            if consolidado:
                regs = extrair_registros_de_xlsx_bytes(z.read(consolidado[0]))
                if regs:
                    return regs
            todos = []
            for nx in nomes_xlsx:
                todos.extend(extrair_registros_de_xlsx_bytes(z.read(nx)))
            return todos
    return extrair_registros_de_xlsx_bytes(dados)


# ============================================================================
# BANCO DE DADOS SQLITE + BACKUPS
# ============================================================================

def abrir_conexao() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = FULL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def inicializar_banco() -> dict:
    """Cria tabelas, recupera automaticamente do backup íntegro mais recente se corrompido e bloqueia se irrecuperável."""
    with DB_LOCK:
        recuperado_de = None
        flag_corrompido = DATA_DIR / ".banco_corrompido.flag"
        corrompido_agora = DB_PATH.is_file() and not verificar_integridade_sqlite(DB_PATH)
        pendente_corrupcao = (not DB_PATH.is_file()) and flag_corrompido.is_file()

        if corrompido_agora or pendente_corrupcao:
            if corrompido_agora:
                ts_cor = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                destino_cor = DATA_DIR / f"radiologia_corrompido_{ts_cor}.db"
                try:
                    DB_PATH.replace(destino_cor)
                except OSError:
                    pass
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                flag_corrompido.write_text(f"{destino_cor.name}\n", encoding="utf-8")

            res_rec = restaurar_backup_banco(
                "",
                db_path=DB_PATH,
                pasta_backups=BACKUP_DIR / "pre-update",
                pasta_fallback=BACKUP_DIR,
            )
            if res_rec.get("ok"):
                recuperado_de = res_rec.get("arquivo_restaurado")
                if flag_corrompido.is_file():
                    try:
                        flag_corrompido.unlink()
                    except OSError:
                        pass
                sys.stderr.write(f"[RECUPERAÇÃO AUTOMÁTICA] Banco restaurado a partir de {recuperado_de}\n")
                sys.stderr.flush()
            else:
                nome_cor = flag_corrompido.read_text(encoding="utf-8").strip() if flag_corrompido.is_file() else "radiologia.db"
                raise RuntimeError(
                    f"Banco de dados corrompido (preservado em '{nome_cor}') e nenhum backup íntegro foi encontrado em data/backups/. "
                    "Inicialização bloqueada para impedir a criação de um banco vazio. Restaure um backup válido ou remova data/.banco_corrompido.flag conscientemente."
                )

        conn = abrir_conexao()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS registros (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    numero INTEGER NOT NULL,
                    data_hora TEXT NOT NULL,
                    nome TEXT NOT NULL,
                    faa TEXT NOT NULL,
                    medico TEXT NOT NULL,
                    clinica TEXT NOT NULL,
                    exames TEXT NOT NULL,
                    incidencias INTEGER NOT NULL DEFAULT 1,
                    tecnico TEXT NOT NULL,
                    criado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                    atualizado_em TEXT,
                    excluido INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_registros_excluido_data
                    ON registros(excluido, data_hora);
                CREATE INDEX IF NOT EXISTS idx_registros_mes_num
                    ON registros(substr(data_hora, 1, 7), numero);

                CREATE TABLE IF NOT EXISTS cadastros (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tipo TEXT NOT NULL CHECK(tipo IN ('medico', 'clinica', 'exame', 'tecnico')),
                    nome TEXT NOT NULL,
                    ativo INTEGER NOT NULL DEFAULT 1,
                    UNIQUE(tipo, nome)
                );

                CREATE TABLE IF NOT EXISTS meta (
                    chave TEXT PRIMARY KEY,
                    valor TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS registro_eventos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    data_hora TEXT NOT NULL,
                    registro_id INTEGER,
                    acao TEXT NOT NULL,
                    operador TEXT NOT NULL DEFAULT '',
                    estacao TEXT NOT NULL DEFAULT 'WEB',
                    detalhes TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_eventos_data ON registro_eventos(data_hora DESC);
                CREATE INDEX IF NOT EXISTS idx_eventos_reg ON registro_eventos(registro_id);

                CREATE TRIGGER IF NOT EXISTS trg_eventos_no_update
                BEFORE UPDATE ON registro_eventos
                BEGIN
                    SELECT RAISE(ABORT, 'registro_eventos e imutavel');
                END;

                CREATE TRIGGER IF NOT EXISTS trg_eventos_no_delete
                BEFORE DELETE ON registro_eventos
                BEGIN
                    SELECT RAISE(ABORT, 'registro_eventos e imutavel');
                END;

                CREATE TABLE IF NOT EXISTS operadores (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    usuario TEXT NOT NULL UNIQUE,
                    nome TEXT NOT NULL,
                    perfil TEXT NOT NULL CHECK(perfil IN ('TECNICO', 'RECEPCAO')),
                    senha_hash TEXT NOT NULL,
                    ativo INTEGER NOT NULL DEFAULT 1,
                    criado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
                );

                CREATE TABLE IF NOT EXISTS equipamentos_dicom (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nome TEXT NOT NULL,
                    fabricante TEXT NOT NULL DEFAULT '',
                    modelo TEXT NOT NULL DEFAULT '',
                    modalidade TEXT NOT NULL DEFAULT 'DX',
                    calling_aet TEXT NOT NULL UNIQUE,
                    station_aet TEXT NOT NULL DEFAULT '',
                    station_name TEXT NOT NULL DEFAULT '',
                    ip_permitido TEXT NOT NULL DEFAULT '',
                    codificacao TEXT NOT NULL DEFAULT 'HERDAR',
                    sps_modo TEXT NOT NULL DEFAULT 'HERDAR',
                    ativo INTEGER NOT NULL DEFAULT 1,
                    observacoes TEXT NOT NULL DEFAULT '',
                    criado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
                );
                """
            )
            conn.commit()

            if not conn.execute("SELECT valor FROM meta WHERE chave = 'admin_senha_hash'").fetchone():
                conn.execute(
                    "INSERT INTO meta (chave, valor) VALUES ('admin_senha_hash', ?)",
                    (_hash_senha(SENHA_ADMIN_PADRAO),),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO meta (chave, valor) VALUES ('admin_senha_padrao', '1')"
                )
                conn.commit()

            # Migração segura de colunas do Mini-RIS (DICOM Worklist)
            colunas_reg = {row["name"] for row in conn.execute("PRAGMA table_info(registros)").fetchall()}
            if "data_nascimento" not in colunas_reg:
                conn.execute("ALTER TABLE registros ADD COLUMN data_nascimento TEXT NOT NULL DEFAULT ''")
            if "sexo" not in colunas_reg:
                conn.execute("ALTER TABLE registros ADD COLUMN sexo TEXT NOT NULL DEFAULT ''")
            if "mwl_status" not in colunas_reg:
                conn.execute("ALTER TABLE registros ADD COLUMN mwl_status TEXT NOT NULL DEFAULT 'PENDENTE'")
            if "status_exame" not in colunas_reg:
                conn.execute("ALTER TABLE registros ADD COLUMN status_exame TEXT NOT NULL DEFAULT 'NAO_INICIADO'")
            if "observacoes" not in colunas_reg:
                conn.execute("ALTER TABLE registros ADD COLUMN observacoes TEXT NOT NULL DEFAULT ''")
            if "patient_id_pacs" not in colunas_reg:
                conn.execute("ALTER TABLE registros ADD COLUMN patient_id_pacs TEXT NOT NULL DEFAULT ''")
                # Preenche registros antigos vazios uma única vez para congelar o ID
                row_id_meta = conn.execute("SELECT valor FROM meta WHERE chave = 'identidade'").fetchone()
                ident_mig = dict(IDENTIDADE_PADRAO)
                if row_id_meta:
                    try:
                        ident_mig.update(json.loads(row_id_meta["valor"]))
                    except Exception:
                        pass
                antigos_sem_pid = conn.execute(
                    "SELECT id, faa, clinica, data_hora FROM registros WHERE patient_id_pacs = ''"
                ).fetchall()
                for r_ant in antigos_sem_pid:
                    pid_calc = formatar_patient_id_pacs(r_ant["faa"], r_ant["clinica"], r_ant["data_hora"], ident=ident_mig)
                    conn.execute("UPDATE registros SET patient_id_pacs = ? WHERE id = ?", (pid_calc, r_ant["id"]))
            if not conn.execute("SELECT valor FROM meta WHERE chave = 'mwl_config'").fetchone():
                conn.execute(
                    "INSERT INTO meta (chave, valor) VALUES ('mwl_config', ?)",
                    (json.dumps(CONFIG_MWL_PADRAO, ensure_ascii=False),),
                )
            if not conn.execute("SELECT valor FROM meta WHERE chave = 'plantao_config'").fetchone():
                conn.execute(
                    "INSERT INTO meta (chave, valor) VALUES ('plantao_config', ?)",
                    (json.dumps(PLANTAO_CONFIG_PADRAO, ensure_ascii=False),),
                )

            # Migração automática dos perfis DR/CR iniciais para a tabela genérica equipamentos_dicom
            qtd_eq = conn.execute("SELECT COUNT(*) FROM equipamentos_dicom").fetchone()[0]
            if qtd_eq == 0:
                row_mwl = conn.execute("SELECT valor FROM meta WHERE chave = 'mwl_config'").fetchone()
                cfg_ini = mesclar_config_mwl(json.loads(row_mwl["valor"]) if row_mwl else {})
                p_dr = cfg_ini.get("perfil_dr") or CONFIG_MWL_PADRAO["perfil_dr"]
                p_cr = cfg_ini.get("perfil_cr") or CONFIG_MWL_PADRAO["perfil_cr"]
                conn.execute(
                    """
                    INSERT OR IGNORE INTO equipamentos_dicom
                        (nome, fabricante, modelo, modalidade, calling_aet, station_aet, station_name, ip_permitido, ativo)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "DR — Vieworks VXvue", "Vieworks", "VXvue",
                        str(p_dr.get("modalidade") or "DX").upper(),
                        str(p_dr.get("calling_aet") or "VXVUE").upper(),
                        str(p_dr.get("station_aet") or "VXVUE").upper(),
                        str(p_dr.get("station_name") or "DR_VXVUE"),
                        str(p_dr.get("ip_permitido") or ""),
                        1 if p_dr.get("ativo", True) else 0,
                    ),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO equipamentos_dicom
                        (nome, fabricante, modelo, modalidade, calling_aet, station_aet, station_name, ip_permitido, ativo)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "CR — Agfa CR 15-X", "Agfa", "CR 15-X / NX",
                        str(p_cr.get("modalidade") or "CR").upper(),
                        str(p_cr.get("calling_aet") or "AGFA_CR15").upper(),
                        str(p_cr.get("station_aet") or "AGFA_CR15").upper(),
                        str(p_cr.get("station_name") or "CR_AGFA15X"),
                        str(p_cr.get("ip_permitido") or ""),
                        1 if p_cr.get("ativo", True) else 0,
                    ),
                )
                conn.commit()

            # Migração segura: código estável + categoria/subcategoria nos cadastros de exames
            colunas_cad = {row["name"] for row in conn.execute("PRAGMA table_info(cadastros)").fetchall()}
            if "codigo" not in colunas_cad:
                conn.execute("ALTER TABLE cadastros ADD COLUMN codigo TEXT NOT NULL DEFAULT ''")
            if "categoria" not in colunas_cad:
                conn.execute("ALTER TABLE cadastros ADD COLUMN categoria TEXT NOT NULL DEFAULT ''")
            if "subcategoria" not in colunas_cad:
                conn.execute("ALTER TABLE cadastros ADD COLUMN subcategoria TEXT NOT NULL DEFAULT ''")
            exames_sem_cod = conn.execute(
                "SELECT id, nome FROM cadastros WHERE tipo = 'exame' AND (codigo IS NULL OR codigo = '')"
            ).fetchall()
            for ex_row in exames_sem_cod:
                conn.execute(
                    "UPDATE cadastros SET codigo = ? WHERE id = ?",
                    (gerar_codigo_exame_estavel(ex_row["nome"]), ex_row["id"]),
                )
            conn.commit()

            # Migração única: define ASCII puro (sem acentos no CR/DR) como padrão na Worklist DICOM
            ja_mig_ascii = conn.execute(
                "SELECT valor FROM meta WHERE chave = 'migracao_mwl_ascii_padrao'"
            ).fetchone()
            if not ja_mig_ascii:
                row_mwl = conn.execute(
                    "SELECT valor FROM meta WHERE chave = 'mwl_config'"
                ).fetchone()
                if row_mwl and row_mwl["valor"]:
                    try:
                        cfg_m = json.loads(row_mwl["valor"])
                        if isinstance(cfg_m, dict):
                            cfg_m["remover_acentos"] = True
                            conn.execute(
                                "INSERT OR REPLACE INTO meta (chave, valor) VALUES ('mwl_config', ?)",
                                (json.dumps(cfg_m, ensure_ascii=False),),
                            )
                    except Exception:
                        pass
                conn.execute(
                    "INSERT OR REPLACE INTO meta (chave, valor) VALUES ('migracao_mwl_ascii_padrao', '1')"
                )
                conn.commit()

            importados = 0
            ja_importado = conn.execute(
                "SELECT valor FROM meta WHERE chave = 'importacao_excel'"
            ).fetchone()

            if not ja_importado and EXCEL_ORIGEM.exists():
                total_atual = conn.execute("SELECT COUNT(*) FROM registros").fetchone()[0]
                if total_atual == 0:
                    importados = importar_excel_para_banco(conn, EXCEL_ORIGEM)
                    conn.execute(
                        "INSERT OR REPLACE INTO meta (chave, valor) VALUES ('importacao_excel', ?)",
                        (f"{agora_iso()} ({importados} registros)",),
                    )
                    conn.commit()
        finally:
            conn.close()

        backup_path = garantir_backup_diario()
        return {"importados": importados, "backup": str(backup_path) if backup_path else None}


def importar_excel_para_banco(conn: sqlite3.Connection, caminho_xlsx: Path) -> int:
    """Importa cadastros e registros da planilha Excel original."""
    abas = ler_xlsx(caminho_xlsx)
    abas_norm = {normalizar_texto(nome): linhas for nome, linhas in abas.items()}

    mapa_cadastros = {
        "medicos": "medico",
        "clinica": "clinica",
        "exames": "exame",
        "tecnicos": "tecnico",
    }

    for aba_chave, tipo in mapa_cadastros.items():
        linhas = abas_norm.get(aba_chave, [])
        for linha in linhas[1:]:  # pula cabeçalho
            if not linha:
                continue
            valor = str(linha[0]).strip()
            if valor:
                conn.execute(
                    "INSERT OR IGNORE INTO cadastros (tipo, nome, ativo) VALUES (?, ?, 1)",
                    (tipo, valor),
                )

    linhas_reg = abas_norm.get("registro", [])
    row_id_meta = conn.execute("SELECT valor FROM meta WHERE chave = 'identidade'").fetchone()
    ident_imp = dict(IDENTIDADE_PADRAO)
    if row_id_meta:
        try:
            ident_imp.update(json.loads(row_id_meta["valor"]))
        except Exception:
            pass
    inseridos = 0
    for linha in linhas_reg[1:]:
        if not linha or str(linha[0]).strip() == "":
            continue
        padded = linha + [""] * (9 - len(linha))
        try:
            num = int(float(str(padded[0]).strip()))
        except ValueError:
            num = inseridos + 1

        data_iso = converter_data_excel_para_iso(padded[1])
        nome = str(padded[2]).strip()
        faa = str(padded[3]).strip()
        medico = str(padded[4]).strip()
        clinica = str(padded[5]).strip()
        exames = str(padded[6]).strip()
        try:
            incid = max(1, int(float(str(padded[7]).strip() or "1")))
        except ValueError:
            incid = 1
        tecnico = str(padded[8]).strip()

        if not nome and not faa:
            continue

        pid_pacs = formatar_patient_id_pacs(faa, clinica, data_iso, ident=ident_imp)
        conn.execute(
            """
            INSERT INTO registros (numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (num, data_iso, nome, faa, pid_pacs, medico, clinica, exames, incid, tecnico),
        )
        # Garante que os valores já usados nos registros existam na tabela de cadastros
        for tipo, val in (("medico", medico), ("clinica", clinica), ("exame", exames), ("tecnico", tecnico)):
            if val:
                conn.execute(
                    "INSERT OR IGNORE INTO cadastros (tipo, nome, ativo) VALUES (?, ?, 1)",
                    (tipo, val),
                )
        inseridos += 1

    return inseridos


def _limpar_backups_antigos() -> None:
    diarios = sorted(BACKUP_DIR.glob("radiologia_????-??-??.db"))
    for velho in diarios[:-MAX_BACKUPS_DIARIOS]:
        try:
            velho.unlink()
        except OSError:
            pass

    manuais = sorted(BACKUP_DIR.glob("radiologia_manual_*.db"))
    for velho in manuais[:-MAX_BACKUPS_MANUAIS]:
        try:
            velho.unlink()
        except OSError:
            pass


def criar_backup(manual: bool = False, data_ref: str = None) -> Path:
    """Cria cópia íntegra do banco usando VACUUM INTO, valida com PRAGMA quick_check e substitui atomicamente."""
    with DB_LOCK:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        agora = datetime.datetime.now()
        if manual:
            nome = f"radiologia_manual_{agora.strftime('%Y-%m-%d_%H-%M-%S')}.db"
        else:
            dia = data_ref or agora.strftime("%Y-%m-%d")
            nome = f"radiologia_{dia}.db"

        destino = BACKUP_DIR / nome
        tmp_destino = BACKUP_DIR / f"{nome}.{secrets.token_hex(4)}.tmp"
        try:
            conn = abrir_conexao()
            try:
                # VACUUM INTO cria uma cópia autocontida e íntegra (incluindo transações no -wal)
                sql_path = str(tmp_destino).replace("'", "''")
                conn.execute(f"VACUUM INTO '{sql_path}'")
            finally:
                conn.close()

            if not verificar_integridade_sqlite(tmp_destino):
                raise RuntimeError("Backup temporário falhou na verificação de integridade (PRAGMA quick_check).")

            os.replace(str(tmp_destino), str(destino))
            _limpar_backups_antigos()
            return destino
        except Exception:
            if tmp_destino.exists():
                try:
                    tmp_destino.unlink()
                except OSError:
                    pass
            raise


def garantir_backup_diario(agora_ts: float = None, intervalo_seg: int = BACKUP_DIARIO_INTERVALO_SEG) -> Path:
    """
    Garante o backup diário em data/backups/radiologia_AAAA-MM-DD.db:
    - Cria imediatamente se ainda não existir hoje.
    - Atualiza atomicamente após >= 15 minutos (validando PRAGMA quick_check antes de substituir).
    - Em caso de falha na atualização, preserva integralmente o último backup válido.
    """
    with DB_LOCK:
        ts_atual = time.time() if agora_ts is None else float(agora_ts)
        hoje = datetime.datetime.fromtimestamp(ts_atual).strftime("%Y-%m-%d")
        destino = BACKUP_DIR / f"radiologia_{hoje}.db"
        if destino.exists():
            idade = ts_atual - destino.stat().st_mtime
            if idade < intervalo_seg:
                return destino
        try:
            return criar_backup(manual=False, data_ref=hoje)
        except Exception as exc:
            sys.stderr.write(f"[AVISO BACKUP DIÁRIO] Falha ao atualizar {destino.name}: {exc}\n")
            sys.stderr.flush()
            if destino.exists():
                return destino
            raise


def listar_info_backups() -> dict:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    arquivos = sorted(
        BACKUP_DIR.glob("radiologia_*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    ultimo = None
    if arquivos:
        st = arquivos[0].stat()
        ultimo = {
            "arquivo": arquivos[0].name,
            "data": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M:%S"),
            "tamanho_kb": round(st.st_size / 1024, 1),
        }
    return {"total": len(arquivos), "ultimo": ultimo}


def formatar_patient_id_pacs(faa: str, clinica: str, data_hora: str, ident: dict = None) -> str:
    """
    Formata o PatientID para PACS/Worklist (ex: 'EM A2213/27/12/2026' ou 'EM P2213/27/12/2026').
    Evita colisão de IDs no PACS quando a numeração da FAA reinicia todo mês.
    """
    faa_limpa = unicodedata.normalize("NFD", str(faa or "").strip())
    faa_limpa = "".join(ch for ch in faa_limpa if unicodedata.category(ch) != "Mn")
    faa_limpa = faa_limpa.encode("ascii", "ignore").decode("ascii").upper()
    if not faa_limpa:
        return ""

    cfg = ident if isinstance(ident, dict) else ler_identidade()
    if not bool(cfg.get("pacs_id_ativo", True)):
        return faa_limpa[:64]

    # Se o operador já digitou a FAA no formato completo com barra de data, não duplica
    if "/" in faa_limpa:
        return faa_limpa[:64]

    sigla = unicodedata.normalize("NFD", str(cfg.get("pacs_id_sigla") or "").strip())
    sigla = "".join(ch for ch in sigla if unicodedata.category(ch) != "Mn")
    sigla = re.sub(r"[^A-Z0-9_-]", "", sigla.upper())[:10]

    cod_cli = ""
    if bool(cfg.get("pacs_id_incluir_clinica", True)):
        cli_norm = normalizar_texto(clinica)
        if "pediat" in cli_norm:
            cod_cli = "P"
        elif "adult" in cli_norm:
            cod_cli = "A"
        else:
            letras = re.sub(r"[^a-z0-9]", "", cli_norm).upper()
            cod_cli = letras[:1]

    data_br = ""
    if bool(cfg.get("pacs_id_incluir_data", True)):
        s_dt = str(data_hora or "").strip()
        m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s_dt)
        if m_iso:
            data_br = f"{m_iso.group(3)}/{m_iso.group(2)}/{m_iso.group(1)}"
        else:
            m_br = re.match(r"^(\d{2}/\d{2}/\d{4})", s_dt)
            if m_br:
                data_br = m_br.group(1)

    miolo = f"{cod_cli}{faa_limpa}"
    if sigla:
        base_id = f"{sigla} {miolo}"
    else:
        base_id = miolo
    if data_br:
        return f"{base_id}/{data_br}"[:64]
    return base_id[:64]


def serializar_registro(row: sqlite3.Row, ident: dict = None) -> dict:
    chaves = row.keys()
    faa_val = row["faa"]
    cli_val = row["clinica"]
    dt_val = row["data_hora"]
    pid_gravado = str(row["patient_id_pacs"] or "").strip() if "patient_id_pacs" in chaves else ""
    pid_final = pid_gravado if pid_gravado else formatar_patient_id_pacs(faa_val, cli_val, dt_val, ident=ident)
    res = {
        "id": row["id"],
        "numero": row["numero"],
        "data_hora": dt_val,
        "data": iso_para_br(dt_val),
        "nome": row["nome"],
        "faa": faa_val,
        "patient_id_pacs": pid_final,
        "medico": row["medico"],
        "clinica": cli_val,
        "exames": row["exames"],
        "incidencias": row["incidencias"],
        "tecnico": row["tecnico"],
        "data_nascimento": row["data_nascimento"] if "data_nascimento" in chaves else "",
        "sexo": row["sexo"] if "sexo" in chaves else "",
        "mwl_status": row["mwl_status"] if "mwl_status" in chaves else "PENDENTE",
        "status_exame": row["status_exame"] if "status_exame" in chaves else "NAO_INICIADO",
        "observacoes": row["observacoes"] if "observacoes" in chaves else "",
    }
    if "excluido" in chaves:
        res["excluido"] = bool(row["excluido"])
    return res


def registrar_evento_auditoria(
    acao: str,
    registro_id=None,
    operador: str = "",
    estacao: str = "WEB",
    detalhes: str = "",
    conn: sqlite3.Connection = None,
) -> None:
    """Grava evento imutável na tabela registro_eventos."""
    fechar = conn is None
    if fechar:
        conn = abrir_conexao()
    try:
        conn.execute(
            """
            INSERT INTO registro_eventos (data_hora, registro_id, acao, operador, estacao, detalhes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (agora_iso(), registro_id, acao, str(operador or "")[:64], str(estacao or "WEB")[:32], str(detalhes or "")[:300]),
        )
        if fechar:
            conn.commit()
    finally:
        if fechar:
            conn.close()


def ler_identidade() -> dict:
    with DB_LOCK:
        conn = abrir_conexao()
        try:
            row = conn.execute("SELECT valor FROM meta WHERE chave = 'identidade'").fetchone()
        finally:
            conn.close()
    dados = dict(IDENTIDADE_PADRAO)
    if row:
        try:
            salvo = json.loads(row["valor"])
            if isinstance(salvo, dict):
                if salvo.get("titulo"):
                    dados["titulo"] = str(salvo["titulo"]).strip()[:80]
                if "subtitulo" in salvo:
                    dados["subtitulo"] = str(salvo["subtitulo"]).strip()[:100]
                if "pacs_id_ativo" in salvo:
                    dados["pacs_id_ativo"] = bool(salvo["pacs_id_ativo"])
                if "pacs_id_sigla" in salvo:
                    sig = unicodedata.normalize("NFD", str(salvo["pacs_id_sigla"] or "").strip())
                    sig = "".join(ch for ch in sig if unicodedata.category(ch) != "Mn")
                    dados["pacs_id_sigla"] = re.sub(r"[^A-Z0-9_-]", "", sig.upper())[:10]
                if "pacs_id_incluir_clinica" in salvo:
                    dados["pacs_id_incluir_clinica"] = bool(salvo["pacs_id_incluir_clinica"])
                if "pacs_id_incluir_data" in salvo:
                    dados["pacs_id_incluir_data"] = bool(salvo["pacs_id_incluir_data"])
        except Exception:
            pass
    dados["logo_custom"] = LOGO_CUSTOM_PATH.is_file()
    return dados


def salvar_identidade(novo: dict) -> dict:
    atual = ler_identidade()
    novo = novo or {}
    titulo = str(novo.get("titulo", atual["titulo"])).strip()[:80]
    subtitulo = str(novo.get("subtitulo", atual["subtitulo"])).strip()[:100]
    if not titulo:
        titulo = IDENTIDADE_PADRAO["titulo"]
    sig_raw = str(novo.get("pacs_id_sigla", atual.get("pacs_id_sigla", "EM"))).strip()
    sig = unicodedata.normalize("NFD", sig_raw)
    sig = "".join(ch for ch in sig if unicodedata.category(ch) != "Mn")
    sig = re.sub(r"[^A-Z0-9_-]", "", sig.upper())[:10]
    payload = {
        "titulo": titulo,
        "subtitulo": subtitulo,
        "pacs_id_ativo": bool(novo.get("pacs_id_ativo", atual.get("pacs_id_ativo", True))),
        "pacs_id_sigla": sig,
        "pacs_id_incluir_clinica": bool(novo.get("pacs_id_incluir_clinica", atual.get("pacs_id_incluir_clinica", True))),
        "pacs_id_incluir_data": bool(novo.get("pacs_id_incluir_data", atual.get("pacs_id_incluir_data", True))),
    }
    with DB_LOCK:
        conn = abrir_conexao()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO meta (chave, valor) VALUES ('identidade', ?)",
                (json.dumps(payload, ensure_ascii=False),),
            )
            conn.commit()
        finally:
            conn.close()
    payload["logo_custom"] = LOGO_CUSTOM_PATH.is_file()
    return payload


def ler_config_plantao() -> dict:
    with DB_LOCK:
        conn = abrir_conexao()
        try:
            row = conn.execute("SELECT valor FROM meta WHERE chave = 'plantao_config'").fetchone()
        finally:
            conn.close()
    cfg = dict(PLANTAO_CONFIG_PADRAO)
    if row:
        try:
            salvo = json.loads(row["valor"])
            if isinstance(salvo, dict):
                cfg["exigir_login"] = bool(salvo.get("exigir_login", False))
                dh = int(salvo.get("duracao_horas", 24))
                cfg["duracao_horas"] = dh if dh in (6, 8, 12, 24) else 24
                cfg["exigir_admin_excluir"] = bool(salvo.get("exigir_admin_excluir", False))
        except Exception:
            pass
    return cfg


def salvar_config_plantao(novo: dict) -> dict:
    atual = ler_config_plantao()
    exigir = bool((novo or {}).get("exigir_login", atual["exigir_login"]))
    try:
        dh = int((novo or {}).get("duracao_horas", atual["duracao_horas"]))
    except (ValueError, TypeError):
        dh = atual["duracao_horas"]
    if dh not in (6, 8, 12, 24):
        dh = 24
    exigir_adm_exc = bool((novo or {}).get("exigir_admin_excluir", atual["exigir_admin_excluir"]))
    payload = {
        "exigir_login": exigir,
        "duracao_horas": dh,
        "exigir_admin_excluir": exigir_adm_exc,
    }
    with DB_LOCK:
        conn = abrir_conexao()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO meta (chave, valor) VALUES ('plantao_config', ?)",
                (json.dumps(payload, ensure_ascii=False),),
            )
            conn.commit()
        finally:
            conn.close()
    return payload


def revogar_tokens_operador(op_id: int) -> None:
    with DB_LOCK:
        for tk in [k for k, v in list(OPERADOR_TOKENS.items()) if v.get("id") == op_id]:
            OPERADOR_TOKENS.pop(tk, None)


def ler_config_mwl() -> dict:
    with DB_LOCK:
        conn = abrir_conexao()
        try:
            row = conn.execute("SELECT valor FROM meta WHERE chave = 'mwl_config'").fetchone()
        finally:
            conn.close()
    if row:
        try:
            return mesclar_config_mwl(json.loads(row["valor"]))
        except Exception:
            pass
    return mesclar_config_mwl({})


def _sanitizar_perfil_mwl(perfil_raw: dict, padrao: dict) -> dict:
    p = {**padrao, **(perfil_raw if isinstance(perfil_raw, dict) else {})}
    mod = str(p.get("modalidade") or padrao["modalidade"]).strip().upper()
    return {
        "ativo": bool(p.get("ativo", True)),
        "modalidade": mod if mod in ("DX", "CR", "DR") else padrao["modalidade"],
        "calling_aet": str(p.get("calling_aet") or padrao["calling_aet"]).strip().upper()[:16],
        "station_aet": str(p.get("station_aet") or padrao["station_aet"]).strip().upper()[:16],
        "station_name": str(p.get("station_name") or padrao["station_name"]).strip()[:16],
        "ip_permitido": str(p.get("ip_permitido") or "").strip()[:45],
    }


def salvar_config_mwl(nova_cfg: dict) -> dict:
    atual = ler_config_mwl()
    combinada = mesclar_config_mwl({**atual, **(nova_cfg or {})})
    combinada["ativo"] = bool(combinada.get("ativo", True))
    host_raw = str(combinada.get("host") or "127.0.0.1").strip()
    combinada["host"] = host_raw if host_raw in ("127.0.0.1", "0.0.0.0") else "127.0.0.1"
    try:
        porta = int(combinada.get("porta") or 4006)
        combinada["porta"] = porta if 1024 <= porta <= 65535 else 4006
    except (ValueError, TypeError):
        combinada["porta"] = 4006
    combinada["ae_title"] = str(combinada.get("ae_title") or "UPAMWL").strip().upper()[:16] or "UPAMWL"
    mod = str(combinada.get("modalidade") or "AUTO").strip().upper()
    combinada["modalidade"] = mod if mod in ("AUTO", "DX", "CR", "DR") else "AUTO"
    combinada["station_aet"] = str(combinada.get("station_aet") or "").strip().upper()[:16]
    combinada["station_name"] = str(combinada.get("station_name") or "UPA_RADIOLOGIA").strip()[:16]
    combinada["instituicao"] = str(combinada.get("instituicao") or "UPA 24 H - EUGENIO DE MELO").strip()[:64]
    combinada["remover_acentos"] = bool(combinada.get("remover_acentos", True))
    combinada["apenas_pendentes"] = bool(combinada.get("apenas_pendentes", True))
    combinada["sps_por_exame"] = bool(combinada.get("sps_por_exame", False))
    combinada["modo_restrito"] = bool(combinada.get("modo_restrito", False))
    combinada["perfil_dr"] = _sanitizar_perfil_mwl(combinada.get("perfil_dr"), CONFIG_MWL_PADRAO["perfil_dr"])
    combinada["perfil_cr"] = _sanitizar_perfil_mwl(combinada.get("perfil_cr"), CONFIG_MWL_PADRAO["perfil_cr"])

    with DB_LOCK:
        conn = abrir_conexao()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO meta (chave, valor) VALUES ('mwl_config', ?)",
                (json.dumps(combinada, ensure_ascii=False),),
            )
            conn.commit()
        finally:
            conn.close()
    return combinada


def buscar_registros_mwl(apenas_pendentes: bool = True) -> list:
    """Retorna registros elegíveis para a Worklist, excluindo sempre exames REALIZADOS ou CANCELADOS."""
    with DB_LOCK:
        conn = abrir_conexao()
        try:
            if apenas_pendentes:
                rows = conn.execute(
                    """
                    SELECT id, numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico,
                           data_nascimento, sexo, mwl_status, status_exame
                    FROM registros
                    WHERE excluido = 0
                      AND mwl_status = 'PENDENTE'
                      AND COALESCE(status_exame, 'NAO_INICIADO') NOT IN ('REALIZADO', 'CANCELADO')
                    ORDER BY data_hora DESC, id DESC
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico,
                           data_nascimento, sexo, mwl_status, status_exame
                    FROM registros
                    WHERE excluido = 0
                      AND COALESCE(status_exame, 'NAO_INICIADO') != 'CANCELADO'
                    ORDER BY data_hora DESC, id DESC
                    """
                ).fetchall()
        finally:
            conn.close()
    ident = ler_identidade()
    return [serializar_registro(r, ident=ident) for r in rows]


def buscar_codigos_exames() -> dict:
    """Retorna mapa {NOME_EXAME_UPPER: CODIGO_ESTAVEL} do catálogo de exames."""
    with DB_LOCK:
        conn = abrir_conexao()
        try:
            rows = conn.execute(
                "SELECT nome, codigo FROM cadastros WHERE tipo = 'exame'"
            ).fetchall()
        finally:
            conn.close()
    return {
        str(r["nome"]).strip().upper(): (str(r["codigo"] or "").strip().upper() or gerar_codigo_exame_estavel(r["nome"]))
        for r in rows
    }


def buscar_equipamentos_mwl(incluir_inativos: bool = False) -> list:
    """Retorna os equipamentos DICOM cadastrados na tabela genérica equipamentos_dicom."""
    with DB_LOCK:
        conn = abrir_conexao()
        try:
            sql = (
                "SELECT id, nome, fabricante, modelo, modalidade, calling_aet, station_aet, station_name, "
                "ip_permitido, codificacao, sps_modo, ativo, observacoes, criado_em "
                "FROM equipamentos_dicom "
                + ("" if incluir_inativos else "WHERE ativo = 1 ")
                + "ORDER BY ativo DESC, modalidade ASC, nome COLLATE NOCASE"
            )
            rows = conn.execute(sql).fetchall()
        finally:
            conn.close()
    return [
        {
            "id": r["id"],
            "nome": r["nome"],
            "fabricante": r["fabricante"],
            "modelo": r["modelo"],
            "modalidade": r["modalidade"],
            "calling_aet": r["calling_aet"],
            "station_aet": r["station_aet"],
            "station_name": r["station_name"],
            "ip_permitido": r["ip_permitido"],
            "codificacao": r["codificacao"],
            "sps_modo": r["sps_modo"],
            "ativo": bool(r["ativo"]),
            "observacoes": r["observacoes"],
            "criado_em": iso_para_br(r["criado_em"]),
        }
        for r in rows
    ]


def sincronizar_perfis_legados_para_equipamentos(cfg: dict) -> None:
    """Mantém retrocompatibilidade quando perfil_dr/perfil_cr são enviados via /api/admin/mwl/config."""
    with DB_LOCK:
        conn = abrir_conexao()
        try:
            for chave, mod_padrao in (("perfil_dr", "DX"), ("perfil_cr", "CR")):
                p = cfg.get(chave)
                if not isinstance(p, dict):
                    continue
                caet = str(p.get("calling_aet") or "").strip().upper()[:16]
                if not caet:
                    continue
                mod = str(p.get("modalidade") or mod_padrao).strip().upper()
                saet = str(p.get("station_aet") or caet).strip().upper()[:16]
                sname = str(p.get("station_name") or "").strip()[:16]
                ip_p = str(p.get("ip_permitido") or "").strip()[:45]
                ativo = 1 if p.get("ativo", True) else 0
                row = conn.execute(
                    "SELECT id FROM equipamentos_dicom WHERE UPPER(calling_aet) = ? OR (modalidade = ? AND id <= 2) ORDER BY id ASC LIMIT 1",
                    (caet, mod),
                ).fetchone()
                if row:
                    conn.execute(
                        """
                        UPDATE equipamentos_dicom
                        SET modalidade = ?, calling_aet = ?, station_aet = ?, station_name = ?, ip_permitido = ?, ativo = ?
                        WHERE id = ?
                        """,
                        (mod, caet, saet, sname, ip_p, ativo, row["id"]),
                    )
            conn.commit()
        finally:
            conn.close()


MINI_RIS = MiniRisService(buscar_registros_mwl, buscar_codigos_exames, buscar_equipamentos_mwl)
SIMULADOR_PROC = None


def iniciar_simulador_se_necessario(http_port: int = 8085, dicom_port: int = 11112) -> dict:
    """Inicia o simulador_console.py em segundo plano caso ainda não esteja rodando."""
    global SIMULADOR_PROC
    url_base = f"http://127.0.0.1:{http_port}"
    url_info = f"{url_base}/api/sim/info"

    def _ativo():
        try:
            with urllib.request.urlopen(url_info, timeout=0.8) as r:
                return r.status == 200
        except Exception:
            return False

    if _ativo():
        return {"ok": True, "url": url_base, "dicom_port": dicom_port, "ja_ativo": True}

    script_sim = BASE_DIR / "simulador_console.py"
    if not script_sim.is_file():
        return {"ok": False, "erro": "Arquivo simulador_console.py não encontrado."}

    with DB_LOCK:
        if not _ativo():
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            SIMULADOR_PROC = subprocess.Popen(
                [
                    sys.executable,
                    str(script_sim),
                    "--http-port", str(http_port),
                    "--dicom-port", str(dicom_port),
                    "--no-browser",
                ],
                cwd=str(BASE_DIR),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )

    for _ in range(25):
        if _ativo():
            return {"ok": True, "url": url_base, "dicom_port": dicom_port, "ja_ativo": False}
        time.sleep(0.2)

    return {"ok": False, "erro": "O simulador não respondeu a tempo na porta 8085."}


def obter_proximo_numero(conn: sqlite3.Connection, mes_iso: str = None) -> int:
    """Retorna o próximo número sequencial dentro do mês (reinicia em 1 a cada mês)."""
    if not mes_iso:
        mes_iso = datetime.datetime.now().strftime("%Y-%m")
    row = conn.execute(
        "SELECT COALESCE(MAX(numero), 0) AS max_num FROM registros WHERE substr(data_hora, 1, 7) = ?",
        (mes_iso,),
    ).fetchone()
    return int(row["max_num"]) + 1


# ============================================================================
# SERVIDOR HTTP + API REST
# ============================================================================

class RadiologiaHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        # Log enxuto no console
        sys.stdout.write(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {format % args}\n")
        sys.stdout.flush()

    def _enviar_json(self, dados: dict, status: int = HTTPStatus.OK):
        corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def _hosts_permitidos(self) -> set:
        agora = time.time()
        if agora - _HOSTS_CACHE["ts"] < 60.0 and _HOSTS_CACHE["hosts"]:
            return _HOSTS_CACHE["hosts"]
        permitidos = {"127.0.0.1", "localhost", "::1"}
        try:
            ip_loc = detectar_ip_local()
            if ip_loc:
                permitidos.add(ip_loc.lower())
        except Exception:
            pass
        try:
            hn = socket.gethostname()
            if hn:
                permitidos.add(hn.lower())
                permitidos.add(f"{hn.lower()}.local")
                for info in socket.getaddrinfo(hn, None):
                    addr = info[4][0]
                    if addr:
                        permitidos.add(addr.split("%")[0].lower())
        except Exception:
            pass
        try:
            srv_addr = self.server.server_address[0]
            if srv_addr and srv_addr != "0.0.0.0":
                permitidos.add(srv_addr.lower())
        except Exception:
            pass
        _HOSTS_CACHE["hosts"] = permitidos
        _HOSTS_CACHE["ts"] = agora
        return permitidos

    def _validar_host_e_origem(self, exigir_same_origin: bool = False) -> bool:
        permitidos = self._hosts_permitidos()
        host_hdr = (self.headers.get("Host") or "").strip()
        if host_hdr:
            host_only = host_hdr.split("]")[0].lstrip("[") if host_hdr.startswith("[") else host_hdr.split(":")[0]
            if host_only.lower() not in permitidos:
                self._enviar_json({"ok": False, "erro": "Host não autorizado."}, HTTPStatus.FORBIDDEN)
                return False

        origin_hdr = (self.headers.get("Origin") or "").strip()
        if origin_hdr:
            try:
                orig_host = (urllib.parse.urlsplit(origin_hdr).hostname or "").lower()
            except Exception:
                orig_host = ""
            if not orig_host or orig_host not in permitidos:
                self._enviar_json({"ok": False, "erro": "Origem (Origin) não autorizada."}, HTTPStatus.FORBIDDEN)
                return False
        return True

    def _ler_json(self) -> dict:
        tamanho = int(self.headers.get("Content-Length", "0") or "0")
        if tamanho <= 0:
            return {}
        if tamanho > MAX_JSON_BYTES:
            raise PayloadTooLargeError("Corpo JSON excede o limite de 2 MB.")
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            raise UnsupportedMediaTypeError("Content-Type deve ser application/json.")
        bruto = self.rfile.read(tamanho)
        return json.loads(bruto.decode("utf-8"))

    def _erro_interno(self, exc: Exception):
        ref = secrets.token_hex(4).upper()
        sys.stderr.write(f"[ERRO {ref}] {type(exc).__name__}: {exc}\n")
        sys.stderr.flush()
        self._enviar_json(
            {"ok": False, "erro": f"Erro interno no servidor (ref: {ref}). Consulte o log local."},
            HTTPStatus.INTERNAL_SERVER_ERROR,
        )

    def _eh_admin(self) -> bool:
        token = (self.headers.get("X-Admin-Token") or "").strip()
        if not token:
            return False
        agora = time.time()
        with DB_LOCK:
            exp = ADMIN_TOKENS.get(token)
            if not exp:
                return False
            if agora > exp:
                ADMIN_TOKENS.pop(token, None)
                return False
            return True

    def _admin_usando_senha_padrao(self) -> bool:
        with DB_LOCK:
            conn = abrir_conexao()
            try:
                row = conn.execute("SELECT valor FROM meta WHERE chave = 'admin_senha_padrao'").fetchone()
            finally:
                conn.close()
        return bool(row and row["valor"] == "1")

    def _exigir_admin(self, permitir_senha_padrao: bool = False) -> bool:
        if not self._eh_admin():
            self._enviar_json(
                {"ok": False, "erro": "Acesso restrito ao administrador. Faça login na aba Admin."},
                HTTPStatus.UNAUTHORIZED,
            )
            return False
        if not permitir_senha_padrao and self._admin_usando_senha_padrao():
            self._enviar_json(
                {
                    "ok": False,
                    "erro": "Por segurança, altere a senha padrão (1234) antes de usar as funções administrativas.",
                    "troca_senha_obrigatoria": True,
                },
                HTTPStatus.FORBIDDEN,
            )
            return False
        return True

    def _obter_operador_atual(self):
        token = (self.headers.get("X-Operador-Token") or "").strip()
        if not token:
            return None
        agora = time.time()
        with DB_LOCK:
            info = OPERADOR_TOKENS.get(token)
            if not info:
                return None
            if agora > info.get("exp", 0):
                OPERADOR_TOKENS.pop(token, None)
                return None
            return dict(info)

    def _exigir_operador(self) -> bool:
        cfg = ler_config_plantao()
        if not cfg.get("exigir_login", False):
            return True
        if self._obter_operador_atual() is not None or self._eh_admin():
            return True
        self._enviar_json(
            {
                "ok": False,
                "erro": "Inicie o plantão (Login de Operador) para realizar esta operação.",
                "requer_plantao": True,
            },
            HTTPStatus.UNAUTHORIZED,
        )
        return False

    def _identificar_ator(self, fallback: str = "") -> str:
        op = self._obter_operador_atual()
        if op:
            return f"{op['perfil']}:{op['nome']} ({op['usuario']})"[:64]
        if self._eh_admin():
            return "ADMIN"
        return str(fallback or "")[:64]

    def _servir_arquivo_estatico(self, caminho_url: str):
        limpo = urllib.parse.unquote(caminho_url.split("?", 1)[0]).lstrip("/")
        if limpo == "":
            limpo = "index.html"

        partes = Path(limpo).parts
        if not partes or ".." in partes:
            self.send_error(HTTPStatus.FORBIDDEN, "Acesso negado")
            return

        permitido = (
            (len(partes) == 1 and partes[0] in ALLOWED_STATIC_FILES)
            or (len(partes) >= 2 and partes[0] in ALLOWED_STATIC_DIRS)
        )
        if not permitido:
            self.send_error(HTTPStatus.FORBIDDEN, "Acesso negado")
            return

        arquivo = (BASE_DIR / limpo).resolve()
        if not str(arquivo).startswith(str(BASE_DIR)) or not arquivo.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Arquivo não encontrado")
            return

        mime, _ = mimetypes.guess_type(str(arquivo))
        if not mime:
            mime = "application/octet-stream"
        if mime.startswith("text/") or mime in ("application/javascript", "application/json"):
            mime += "; charset=utf-8"

        conteudo = arquivo.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(conteudo)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(conteudo)

    # ---------- GET ----------
    def do_GET(self):
        if not self._validar_host_e_origem():
            return
        parsed = urllib.parse.urlsplit(self.path)
        rota = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        try:
            if rota == "/api/status":
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        total = conn.execute(
                            "SELECT COUNT(*) FROM registros WHERE excluido = 0"
                        ).fetchone()[0]
                        prox = obter_proximo_numero(conn)
                        imp = conn.execute(
                            "SELECT valor FROM meta WHERE chave = 'importacao_excel'"
                        ).fetchone()
                    finally:
                        conn.close()
                    bkp = listar_info_backups()
                self._enviar_json({
                    "ok": True,
                    "app": "clinica-radiologica-sqlite",
                    "versao": APP_VERSION,
                    "banco": DB_PATH.name,
                    "total_registros": total,
                    "proximo_numero": prox,
                    "mes_atual": datetime.datetime.now().strftime("%m/%Y"),
                    "backups": bkp,
                    "importacao_excel": imp["valor"] if imp else None,
                })
                return

            if rota == "/api/registros":
                if not self._exigir_operador():
                    return
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        rows = conn.execute(
                            """
                            SELECT id, numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico,
                                   data_nascimento, sexo, mwl_status, status_exame, observacoes
                            FROM registros
                            WHERE excluido = 0
                            ORDER BY substr(data_hora, 1, 7) ASC, numero ASC, id ASC
                            """
                        ).fetchall()
                        prox = obter_proximo_numero(conn)
                    finally:
                        conn.close()
                ident = ler_identidade()
                self._enviar_json({
                    "ok": True,
                    "registros": [serializar_registro(r, ident=ident) for r in rows],
                    "proximo_numero": prox,
                    "mes_atual": datetime.datetime.now().strftime("%m/%Y"),
                })
                return

            if rota == "/api/identidade":
                self._enviar_json({"ok": True, "identidade": ler_identidade()})
                return

            if rota == "/api/logo":
                alvo = LOGO_CUSTOM_PATH if LOGO_CUSTOM_PATH.is_file() else LOGO_PADRAO_PATH
                if not alvo.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "Logo não encontrado")
                    return
                conteudo = alvo.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(conteudo)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(conteudo)
                return

            if rota == "/api/mwl/status":
                st_pub = dict(MINI_RIS.status())
                if not self._eh_admin():
                    st_pub.pop("eventos", None)
                self._enviar_json({"ok": True, "mwl": st_pub})
                return

            if rota == "/api/plantao/status":
                cfg = ler_config_plantao()
                op = self._obter_operador_atual()
                self._enviar_json({
                    "ok": True,
                    "config": cfg,
                    "autenticado": op is not None,
                    "operador": (
                        {
                            "id": op["id"],
                            "usuario": op["usuario"],
                            "nome": op["nome"],
                            "perfil": op["perfil"],
                        }
                        if op else None
                    ),
                })
                return

            if rota == "/api/admin/plantao":
                if not self._exigir_admin():
                    return
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        rows = conn.execute(
                            "SELECT id, usuario, nome, perfil, ativo, criado_em FROM operadores ORDER BY ativo DESC, nome COLLATE NOCASE"
                        ).fetchall()
                    finally:
                        conn.close()
                operadores = [
                    {
                        "id": r["id"],
                        "usuario": r["usuario"],
                        "nome": r["nome"],
                        "perfil": r["perfil"],
                        "ativo": bool(r["ativo"]),
                        "criado_em": iso_para_br(r["criado_em"]),
                    }
                    for r in rows
                ]
                self._enviar_json({
                    "ok": True,
                    "config": ler_config_plantao(),
                    "operadores": operadores,
                })
                return

            if rota == "/api/admin/auditoria":
                if not self._exigir_admin():
                    return
                try:
                    limite = max(1, min(500, int(qs.get("limit", ["100"])[0])))
                except ValueError:
                    limite = 100
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        rows = conn.execute(
                            """
                            SELECT id, data_hora, registro_id, acao, operador, estacao, detalhes
                            FROM registro_eventos
                            ORDER BY id DESC
                            LIMIT ?
                            """,
                            (limite,),
                        ).fetchall()
                    finally:
                        conn.close()
                eventos = [
                    {
                        "id": r["id"],
                        "data_hora": iso_para_br(r["data_hora"]),
                        "registro_id": r["registro_id"],
                        "acao": r["acao"],
                        "operador": r["operador"],
                        "estacao": r["estacao"],
                        "detalhes": r["detalhes"],
                    }
                    for r in rows
                ]
                self._enviar_json({"ok": True, "eventos": eventos})
                return

            if rota == "/api/admin/mwl/config":
                if not self._exigir_admin():
                    return
                self._enviar_json({
                    "ok": True,
                    "mwl": MINI_RIS.status(),
                    "equipamentos": buscar_equipamentos_mwl(incluir_inativos=True),
                })
                return

            if rota == "/api/admin/mwl/equipamentos":
                if not self._exigir_admin():
                    return
                self._enviar_json({
                    "ok": True,
                    "equipamentos": buscar_equipamentos_mwl(incluir_inativos=True),
                })
                return

            if rota == "/api/admin/verificar-atualizacao":
                if not self._exigir_admin():
                    return
                res = verificar_atualizacao(APP_VERSION)
                self._enviar_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_GATEWAY)
                return

            if rota == "/api/admin/backups/pre-update":
                if not self._exigir_admin():
                    return
                lista = listar_backups_pre_update(BACKUP_DIR / "pre-update")
                self._enviar_json({
                    "ok": True,
                    "pasta": "data/backups/pre-update",
                    "backups": lista,
                })
                return

            if rota == "/api/admin/status":
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        padrao = conn.execute(
                            "SELECT valor FROM meta WHERE chave = 'admin_senha_padrao'"
                        ).fetchone()
                    finally:
                        conn.close()
                self._enviar_json({
                    "ok": True,
                    "autenticado": self._eh_admin(),
                    "senha_padrao": (padrao["valor"] == "1") if padrao else True,
                })
                return

            if rota == "/api/cadastros":
                incluir_inativos = qs.get("todos", ["0"])[0] == "1"
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        if incluir_inativos:
                            rows = conn.execute(
                                "SELECT id, tipo, nome, ativo, codigo, categoria, subcategoria FROM cadastros ORDER BY tipo, categoria COLLATE NOCASE, subcategoria COLLATE NOCASE, nome COLLATE NOCASE"
                            ).fetchall()
                        else:
                            rows = conn.execute(
                                "SELECT id, tipo, nome, ativo, codigo, categoria, subcategoria FROM cadastros WHERE ativo = 1 ORDER BY tipo, categoria COLLATE NOCASE, subcategoria COLLATE NOCASE, nome COLLATE NOCASE"
                            ).fetchall()
                    finally:
                        conn.close()
                agrupado = {"medico": [], "clinica": [], "exame": [], "tecnico": []}
                for r in rows:
                    agrupado[r["tipo"]].append({
                        "id": r["id"],
                        "nome": r["nome"],
                        "ativo": bool(r["ativo"]),
                        "codigo": r["codigo"] or "",
                        "categoria": r["categoria"] or "",
                        "subcategoria": r["subcategoria"] or "",
                    })
                self._enviar_json({"ok": True, "cadastros": agrupado})
                return

            if rota == "/api/exportar/ano-zip":
                if not self._exigir_operador():
                    return
                ano = (qs.get("ano", [""])[0] or "").strip()
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        rows = conn.execute(
                            """
                            SELECT id, numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico,
                                   data_nascimento, sexo, excluido
                            FROM registros
                            WHERE excluido = 0
                            ORDER BY substr(data_hora, 1, 7) ASC, numero ASC, id ASC
                            """
                        ).fetchall()
                    finally:
                        conn.close()

                lista = [serializar_registro(r) for r in rows]
                if not ano:
                    anos = sorted({
                        m.group(2)
                        for r in lista
                        for m in [re.search(r"(\d{2})/(\d{4})", str(r.get("data", "")))]
                        if m
                    })
                    ano = anos[-1] if anos else str(datetime.datetime.now().year)

                regs_do_ano = [
                    r for r in lista
                    if re.search(rf"\d{{2}}/{re.escape(ano)}\b", str(r.get("data", "")))
                ]
                if not regs_do_ano:
                    self._enviar_json(
                        {"ok": False, "erro": f"Nenhum registro encontrado para o ano {ano}."},
                        HTTPStatus.NOT_FOUND,
                    )
                    return

                ident = ler_identidade()
                zip_bytes, nome_zip = gerar_pacote_anual_zip(
                    regs_do_ano, ano, titulo=ident["titulo"], subtitulo=ident["subtitulo"]
                )
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="{nome_zip}"')
                self.send_header("Content-Length", str(len(zip_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(zip_bytes)
                return

            if rota == "/api/exportar/excel":
                if not self._exigir_operador():
                    return
                mes = (qs.get("mes", [""])[0] or "").strip()
                tec = (qs.get("tecnico", [""])[0] or "").strip()
                cli = (qs.get("clinica", [""])[0] or "").strip()
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        rows = conn.execute(
                            """
                            SELECT id, numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico,
                                   data_nascimento, sexo, excluido
                            FROM registros
                            WHERE excluido = 0
                            ORDER BY substr(data_hora, 1, 7) ASC, numero ASC, id ASC
                            """
                        ).fetchall()
                    finally:
                        conn.close()

                lista = [serializar_registro(r) for r in rows]
                filtrados = []
                for r in lista:
                    if mes:
                        m = re.search(r"(\d{2})/(\d{4})", str(r.get("data", "")))
                        if not m or f"{m.group(1)}/{m.group(2)}" != mes:
                            continue
                    if tec and str(r.get("tecnico", "")).strip() != tec:
                        continue
                    if cli and str(r.get("clinica", "")).strip() != cli:
                        continue
                    filtrados.append(r)

                ident = ler_identidade()
                xlsx_bytes, nome_arq = gerar_relatorio_xlsx(
                    filtrados, mes=mes, tecnico=tec, clinica=cli,
                    titulo=ident["titulo"], subtitulo=ident["subtitulo"],
                )
                nome_ascii = unicodedata.normalize("NFKD", nome_arq).encode("ascii", "ignore").decode("ascii") or "Relatorio.xlsx"
                self.send_response(HTTPStatus.OK)
                self.send_header(
                    "Content-Type",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
                self.send_header("Content-Disposition", f'attachment; filename="{nome_ascii}"')
                self.send_header("Content-Length", str(len(xlsx_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(xlsx_bytes)
                return

            if rota == "/api/backup/download":
                if ler_config_plantao().get("exigir_login", False):
                    if not self._exigir_admin():
                        return
                with DB_LOCK:
                    fd, tmp_name = tempfile.mkstemp(suffix=".db")
                    os.close(fd)
                    os.unlink(tmp_name)
                    try:
                        conn = abrir_conexao()
                        try:
                            sql_path = tmp_name.replace("'", "''")
                            conn.execute(f"VACUUM INTO '{sql_path}'")
                        finally:
                            conn.close()
                        dados = Path(tmp_name).read_bytes()
                    finally:
                        if os.path.exists(tmp_name):
                            os.unlink(tmp_name)

                nome_arq = f"radiologia_backup_{datetime.datetime.now().strftime('%Y-%m-%d_%H-%M')}.db"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{nome_arq}"')
                self.send_header("Content-Length", str(len(dados)))
                self.end_headers()
                self.wfile.write(dados)
                return

            self._servir_arquivo_estatico(rota)
        except Exception as e:
            self._erro_interno(e)

    # ---------- POST ----------
    def do_POST(self):
        if not self._validar_host_e_origem(exigir_same_origin=True):
            return
        rota = urllib.parse.urlsplit(self.path).path
        try:
            if rota == "/api/estudo/exportar-excel":
                if not self._exigir_admin():
                    return
                body = self._ler_json()
                regs = body.get("registros", [])
                if not isinstance(regs, list) or not regs:
                    self._enviar_json({"ok": False, "erro": "Nenhum registro para exportar."}, HTTPStatus.BAD_REQUEST)
                    return
                mes = str(body.get("mes", "")).strip()
                tec = str(body.get("tecnico", "")).strip()
                cli = str(body.get("clinica", "")).strip()
                ident = ler_identidade()
                xlsx_bytes, nome_arq = gerar_relatorio_xlsx(
                    regs, mes=mes, tecnico=tec, clinica=cli,
                    titulo=ident["titulo"], subtitulo=ident["subtitulo"],
                )
                nome_ascii = unicodedata.normalize("NFKD", nome_arq).encode("ascii", "ignore").decode("ascii") or "Estudo.xlsx"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Disposition", f'attachment; filename="Estudo_{nome_ascii}"')
                self.send_header("Content-Length", str(len(xlsx_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(xlsx_bytes)
                return

            if rota == "/api/estudo/importar":
                if not self._exigir_admin():
                    return
                tamanho = int(self.headers.get("Content-Length", "0") or "0")
                if tamanho <= 0 or tamanho > 30 * 1024 * 1024:
                    self._enviar_json({"ok": False, "erro": "Arquivo vazio ou muito grande (máx. 30 MB)."}, HTTPStatus.BAD_REQUEST)
                    return
                bruto = self.rfile.read(tamanho)
                nome_arq = urllib.parse.unquote(self.headers.get("X-File-Name", "arquivo.xlsx"))
                try:
                    regs = extrair_registros_de_arquivo_estudo(nome_arq, bruto)
                except (zipfile.BadZipFile, ET.ParseError, KeyError):
                    self._enviar_json(
                        {"ok": False, "erro": "Arquivo inválido ou corrompido. Envie um .xlsx ou .zip válido."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                if not regs:
                    self._enviar_json(
                        {"ok": False, "erro": "Nenhum registro válido encontrado no arquivo enviado."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                self._enviar_json({"ok": True, "arquivo": nome_arq, "total": len(regs), "registros": regs})
                return

            if rota == "/api/admin/simulador/abrir":
                if not self._exigir_admin():
                    return
                res = iniciar_simulador_se_necessario()
                self._enviar_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if rota == "/api/admin/mwl/diagnosticar":
                if not self._exigir_admin():
                    return
                body = self._ler_json()
                st_mwl = MINI_RIS.status()
                cfg = st_mwl["config"]
                porta_local = int(cfg.get("porta") or 4006)
                ae_local = str(cfg.get("ae_title") or "UPAMWL")

                resultados = []

                # 1. Auto-teste do próprio servidor Mini-RIS (C-ECHO local)
                if not st_mwl["rodando"]:
                    resultados.append({
                        "alvo": f"Mini-RIS Local (127.0.0.1:{porta_local})",
                        "cor": "vermelho",
                        "ok": False,
                        "ms": 0,
                        "diagnostico": st_mwl["erro"] or "Serviço Mini-RIS está desativado. Ative acima para responder ao DR/CR.",
                    })
                else:
                    t0 = time.perf_counter()
                    try:
                        from pynetdicom import AE as _AE
                        from pynetdicom.sop_class import Verification as _Ver
                        ae_cli = _AE(ae_title="DIAG_MINIRIS")
                        ae_cli.acse_timeout = 4
                        ae_cli.dimse_timeout = 4
                        ae_cli.network_timeout = 4
                        ae_cli.add_requested_context(_Ver)
                        assoc = ae_cli.associate("127.0.0.1", porta_local, ae_title=ae_local)
                        if assoc.is_established:
                            ec = assoc.send_c_echo()
                            assoc.release()
                            ms = round((time.perf_counter() - t0) * 1000, 1)
                            if ec and ec.Status == 0x0000:
                                resultados.append({
                                    "alvo": f"Mini-RIS Local (127.0.0.1:{porta_local} · {ae_local})",
                                    "cor": "verde",
                                    "ok": True,
                                    "ms": ms,
                                    "diagnostico": f"C-ECHO aprovado em {ms} ms! Servidor Worklist pronto para receber consultas do DR e CR.",
                                })
                            else:
                                resultados.append({
                                    "alvo": f"Mini-RIS Local (127.0.0.1:{porta_local})",
                                    "cor": "vermelho",
                                    "ok": False,
                                    "ms": ms,
                                    "diagnostico": f"Conexão aberta, mas C-ECHO retornou erro ({ec}).",
                                })
                        else:
                            resultados.append({
                                "alvo": f"Mini-RIS Local (127.0.0.1:{porta_local})",
                                "cor": "vermelho",
                                "ok": False,
                                "ms": round((time.perf_counter() - t0) * 1000, 1),
                                "diagnostico": "Não foi possível estabelecer associação DICOM na porta local (verifique se outra aplicação ocupa a porta).",
                            })
                    except Exception as exc:
                        resultados.append({
                            "alvo": f"Mini-RIS Local (127.0.0.1:{porta_local})",
                            "cor": "vermelho",
                            "ok": False,
                            "ms": 0,
                            "diagnostico": f"Falha no auto-teste DICOM: {exc}",
                        })

                # 2. Teste de destino remoto opcional (IP/Porta/AE informados ou IPs dos perfis DR/CR)
                host_alvo = str(body.get("host_alvo") or "").strip()
                porta_alvo_raw = body.get("porta_alvo")
                ae_alvo = str(body.get("ae_alvo") or "").strip().upper()

                alvos_remotos = []
                if host_alvo:
                    try:
                        p_alvo = int(porta_alvo_raw or 104)
                    except (ValueError, TypeError):
                        p_alvo = 104
                    alvos_remotos.append(("Destino Testado", host_alvo, p_alvo, ae_alvo or "CONSOLE"))
                else:
                    for eq in buscar_equipamentos_mwl(incluir_inativos=False):
                        ip_p = str(eq.get("ip_permitido") or "").strip()
                        if ip_p:
                            alvos_remotos.append((
                                f"{eq['nome']} ({eq['modalidade']})",
                                ip_p,
                                104,
                                eq.get("station_aet") or eq.get("calling_aet") or "CONSOLE",
                            ))

                if not alvos_remotos:
                    resultados.append({
                        "alvo": "Equipamento DR / CR remoto",
                        "cor": "amarelo",
                        "ok": True,
                        "ms": 0,
                        "diagnostico": "Nenhum IP remoto informado (modo local no mesmo PC). Se quiser testar um IP específico na rede, preencha o campo IP acima.",
                    })
                else:
                    for nome_a, ip_a, porta_a, aet_a in alvos_remotos:
                        t0 = time.perf_counter()
                        try:
                            with socket.create_connection((ip_a, porta_a), timeout=2.5):
                                pass
                            tcp_ms = round((time.perf_counter() - t0) * 1000, 1)
                            # Tenta C-ECHO DICOM no destino
                            echo_ok = False
                            try:
                                from pynetdicom import AE as _AE
                                from pynetdicom.sop_class import Verification as _Ver
                                ae_r = _AE(ae_title=ae_local)
                                ae_r.acse_timeout = 3
                                ae_r.dimse_timeout = 3
                                ae_r.network_timeout = 3
                                ae_r.add_requested_context(_Ver)
                                assoc_r = ae_r.associate(ip_a, porta_a, ae_title=aet_a)
                                if assoc_r.is_established:
                                    ec_r = assoc_r.send_c_echo()
                                    assoc_r.release()
                                    echo_ok = bool(ec_r and ec_r.Status == 0x0000)
                            except Exception:
                                echo_ok = False

                            ms_tot = round((time.perf_counter() - t0) * 1000, 1)
                            if echo_ok:
                                resultados.append({
                                    "alvo": f"{nome_a} ({ip_a}:{porta_a} · {aet_a})",
                                    "cor": "verde",
                                    "ok": True,
                                    "ms": ms_tot,
                                    "diagnostico": f"Conexão TCP + DICOM C-ECHO OK em {ms_tot} ms!",
                                })
                            else:
                                resultados.append({
                                    "alvo": f"{nome_a} ({ip_a}:{porta_a})",
                                    "cor": "amarelo",
                                    "ok": True,
                                    "ms": tcp_ms,
                                    "diagnostico": f"Porta TCP {porta_a} acessível ({tcp_ms} ms), mas não respondeu C-ECHO (verifique AE Title '{aet_a}' ou se a porta é apenas de saída).",
                                })
                        except socket.timeout:
                            resultados.append({
                                "alvo": f"{nome_a} ({ip_a}:{porta_a})",
                                "cor": "vermelho",
                                "ok": False,
                                "ms": round((time.perf_counter() - t0) * 1000, 1),
                                "diagnostico": "Sem resposta (timeout): verifique se o equipamento está ligado, na mesma rede ou se o Firewall está bloqueando a porta.",
                            })
                        except ConnectionRefusedError:
                            resultados.append({
                                "alvo": f"{nome_a} ({ip_a}:{porta_a})",
                                "cor": "vermelho",
                                "ok": False,
                                "ms": round((time.perf_counter() - t0) * 1000, 1),
                                "diagnostico": f"Conexão recusada por {ip_a}: o computador respondeu na rede, mas a porta {porta_a} está fechada ou o software do DR/CR não está escutando nela.",
                            })
                        except socket.gaierror:
                            resultados.append({
                                "alvo": f"{nome_a} ({ip_a}:{porta_a})",
                                "cor": "vermelho",
                                "ok": False,
                                "ms": 0,
                                "diagnostico": f"Endereço '{ip_a}' inválido ou não resolvido na rede.",
                            })
                        except OSError as exc:
                            resultados.append({
                                "alvo": f"{nome_a} ({ip_a}:{porta_a})",
                                "cor": "vermelho",
                                "ok": False,
                                "ms": 0,
                                "diagnostico": f"Falha de rede ao alcançar {ip_a}:{porta_a} ({exc}).",
                            })

                geral_ok = all(r["cor"] != "vermelho" for r in resultados)
                self._enviar_json({
                    "ok": True,
                    "geral_ok": geral_ok,
                    "livro_digital_ok": True,
                    "aviso_livro": "O Livro Digital (SQLite) funciona de forma independente — você pode registrar pacientes normalmente mesmo sem conexão com o DR/CR.",
                    "resultados": resultados,
                })
                return

            if rota == "/api/admin/identidade/logo":
                if not self._exigir_admin():
                    return
                tamanho = int(self.headers.get("Content-Length", "0") or "0")
                if tamanho <= 0 or tamanho > 3 * 1024 * 1024:
                    self._enviar_json({"ok": False, "erro": "Imagem vazia ou maior que 3 MB."}, HTTPStatus.BAD_REQUEST)
                    return
                bruto = self.rfile.read(tamanho)
                if not bruto.startswith(b"\x89PNG\r\n\x1a\n"):
                    self._enviar_json({"ok": False, "erro": "Formato inválido. Envie uma imagem PNG válida."}, HTTPStatus.BAD_REQUEST)
                    return
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                tmp = LOGO_CUSTOM_PATH.with_suffix(".png.tmp")
                tmp.write_bytes(bruto)
                os.replace(str(tmp), str(LOGO_CUSTOM_PATH))
                self._enviar_json({"ok": True, "identidade": ler_identidade()})
                return

            if rota == "/api/admin/atualizar":
                if not self._exigir_admin():
                    return
                def _bkp_com_lock(v_de, v_para):
                    with DB_LOCK:
                        return criar_backup_pre_update(
                            versao_atual=v_de,
                            versao_nova=v_para,
                            db_path=DB_PATH,
                            pasta_destino=BACKUP_DIR / "pre-update",
                        )
                res = aplicar_atualizacao(APP_VERSION, criar_backup_fn=_bkp_com_lock)
                self._enviar_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_GATEWAY)
                return

            if rota == "/api/admin/backups/restaurar":
                if not self._exigir_admin():
                    return
                body = self._ler_json()
                nome_arq = str(body.get("arquivo", "")).strip()
                with DB_LOCK:
                    res = restaurar_backup_banco(
                        nome_arq,
                        db_path=DB_PATH,
                        pasta_backups=BACKUP_DIR / "pre-update",
                    )
                    if res.get("ok"):
                        try:
                            inicializar_banco()
                            conn_chk = abrir_conexao()
                            try:
                                chk = conn_chk.execute("PRAGMA integrity_check").fetchone()
                                if not chk or str(chk[0]).lower() != "ok":
                                    raise RuntimeError(f"PRAGMA integrity_check falhou: {chk}")
                            finally:
                                conn_chk.close()
                        except Exception as exc_mig:
                            copia_seg = res.get("copia_seguranca")
                            if copia_seg:
                                restaurar_backup_banco(
                                    copia_seg,
                                    db_path=DB_PATH,
                                    pasta_backups=BACKUP_DIR / "pre-update",
                                )
                            res = {"ok": False, "erro": f"Falha ao migrar/validar backup restaurado: {exc_mig}"}
                        else:
                            registrar_evento_auditoria(
                                "BACKUP_RESTAURADO",
                                operador="ADMIN",
                                detalhes=f"Restaurado de pre-update/{res.get('arquivo_restaurado')} (migrações aplicadas)",
                            )
                self._enviar_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
                return

            if rota == "/api/admin/limpar-mes":
                if not self._exigir_admin():
                    return
                body = self._ler_json()
                mes_br = str(body.get("mes", "")).strip()
                if not mes_br:
                    mes_br = datetime.datetime.now().strftime("%m/%Y")
                m_mes = re.match(r"^(\d{2})/(\d{4})$", mes_br)
                if not m_mes:
                    self._enviar_json({"ok": False, "erro": "Mês inválido (use MM/AAAA)."}, HTTPStatus.BAD_REQUEST)
                    return
                mes_iso = f"{m_mes.group(2)}-{m_mes.group(1)}"

                with DB_LOCK:
                    bkp_db = criar_backup(manual=True)
                    conn = abrir_conexao()
                    try:
                        cur = conn.execute("DELETE FROM registros WHERE substr(data_hora, 1, 7) = ?", (mes_iso,))
                        removidos = cur.rowcount
                        registrar_evento_auditoria(
                            "MES_LIMPO_EMERGENCIA",
                            operador="ADMIN",
                            detalhes=f"Mês {mes_br} · {removidos} registro(s) removidos · backup={bkp_db.name}",
                            conn=conn,
                        )
                        conn.commit()
                        conn.execute("VACUUM")
                        prox = obter_proximo_numero(conn, mes_iso)
                    finally:
                        conn.close()

                self._enviar_json({
                    "ok": True,
                    "mes": mes_br,
                    "removidos": removidos,
                    "backup_db": bkp_db.name,
                    "proximo_numero": prox,
                })
                return

            if rota == "/api/admin/encerrar-ano":
                if not self._exigir_admin():
                    return
                body = self._ler_json()
                ano = str(body.get("ano", "")).strip()
                if not re.match(r"^\d{4}$", ano):
                    self._enviar_json({"ok": False, "erro": "Informe um ano válido (ex: 2026)."}, HTTPStatus.BAD_REQUEST)
                    return

                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        rows = conn.execute(
                            """
                            SELECT id, numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico,
                                   data_nascimento, sexo, excluido
                            FROM registros
                            WHERE substr(data_hora, 1, 4) = ?
                            ORDER BY substr(data_hora, 1, 7) ASC, numero ASC, id ASC
                            """,
                            (ano,),
                        ).fetchall()
                        ident = ler_identidade()
                        lista = [serializar_registro(r, ident=ident) for r in rows]
                    finally:
                        conn.close()

                    if not lista:
                        self._enviar_json({"ok": False, "erro": f"Nenhum registro encontrado no ano {ano}."}, HTTPStatus.NOT_FOUND)
                        return

                    # 1. Backup completo .db antes de qualquer exclusão
                    bkp_db = criar_backup(manual=True)

                    # 2. Salva ZIP anual formatado (incluindo excluídos marcados, data_nascimento e sexo) em data/arquivos/
                    ARQUIVOS_DIR.mkdir(parents=True, exist_ok=True)
                    zip_bytes, nome_zip = gerar_pacote_anual_zip(
                        lista, ano, titulo=ident["titulo"], subtitulo=ident["subtitulo"]
                    )
                    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                    caminho_zip = ARQUIVOS_DIR / f"Relatorios_Anual_{ano}_{ts}.zip"
                    caminho_zip.write_bytes(zip_bytes)

                    # 3. Remove registros daquele ano do banco ativo e compacta SQLite
                    conn = abrir_conexao()
                    try:
                        cur = conn.execute("DELETE FROM registros WHERE substr(data_hora, 1, 4) = ?", (ano,))
                        removidos = cur.rowcount
                        registrar_evento_auditoria(
                            "ANO_ENCERRADO",
                            operador="ADMIN",
                            detalhes=f"Ano {ano} · {removidos} registro(s) arquivados · zip={caminho_zip.name} · backup={bkp_db.name}",
                            conn=conn,
                        )
                        conn.commit()
                        conn.execute("VACUUM")
                    finally:
                        conn.close()

                self._enviar_json({
                    "ok": True,
                    "ano": ano,
                    "removidos": removidos,
                    "backup_db": bkp_db.name,
                    "arquivo_zip": caminho_zip.name,
                })
                return

            body = self._ler_json()

            if rota == "/api/plantao/login":
                ip_cli = str(self.client_address[0] if self.client_address else "local")
                agora = time.time()
                with DB_LOCK:
                    info_t = LOGIN_TENTATIVAS.get(ip_cli) or {"falhas": 0, "bloqueado_ate": 0.0}
                    if agora < info_t["bloqueado_ate"]:
                        rest = int(info_t["bloqueado_ate"] - agora) + 1
                        self._enviar_json(
                            {"ok": False, "erro": f"Muitas tentativas inválidas. Aguarde {rest}s para tentar novamente."},
                            HTTPStatus.TOO_MANY_REQUESTS,
                        )
                        return

                usuario = str(body.get("usuario", "")).strip().lower()
                senha = str(body.get("senha", ""))
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        row = conn.execute(
                            "SELECT id, usuario, nome, perfil, senha_hash, ativo FROM operadores WHERE LOWER(usuario) = ?",
                            (usuario,),
                        ).fetchone()
                    finally:
                        conn.close()

                if not row or not bool(row["ativo"]) or not _verificar_senha(senha, row["senha_hash"]):
                    with DB_LOCK:
                        info_t = LOGIN_TENTATIVAS.get(ip_cli) or {"falhas": 0, "bloqueado_ate": 0.0}
                        info_t["falhas"] += 1
                        if info_t["falhas"] >= LOGIN_MAX_FALHAS:
                            info_t["bloqueado_ate"] = time.time() + LOGIN_BLOQUEIO_SEG
                            info_t["falhas"] = 0
                        LOGIN_TENTATIVAS[ip_cli] = info_t
                    self._enviar_json({"ok": False, "erro": "Usuário ou PIN/senha de plantão inválidos."}, HTTPStatus.UNAUTHORIZED)
                    return

                cfg_p = ler_config_plantao()
                ttl_seg = int(cfg_p.get("duracao_horas", 24)) * 3600
                token = secrets.token_hex(24)
                exp_ts = time.time() + ttl_seg
                op_info = {
                    "id": row["id"],
                    "usuario": row["usuario"],
                    "nome": row["nome"],
                    "perfil": row["perfil"],
                    "exp": exp_ts,
                }
                with DB_LOCK:
                    LOGIN_TENTATIVAS.pop(ip_cli, None)
                    exp_agora = time.time()
                    for tk in [k for k, v in list(OPERADOR_TOKENS.items()) if v.get("exp", 0) <= exp_agora]:
                        OPERADOR_TOKENS.pop(tk, None)
                    OPERADOR_TOKENS[token] = op_info
                    registrar_evento_auditoria(
                        "PLANTAO_LOGIN",
                        operador=f"{row['perfil']}:{row['nome']} ({row['usuario']})",
                        detalhes=f"Sessão válida por {cfg_p.get('duracao_horas', 24)}h",
                    )
                self._enviar_json({
                    "ok": True,
                    "token": token,
                    "operador": {
                        "id": row["id"],
                        "usuario": row["usuario"],
                        "nome": row["nome"],
                        "perfil": row["perfil"],
                    },
                    "duracao_horas": cfg_p.get("duracao_horas", 24),
                })
                return

            if rota == "/api/plantao/logout":
                token = (self.headers.get("X-Operador-Token") or "").strip()
                op = None
                with DB_LOCK:
                    op = OPERADOR_TOKENS.pop(token, None)
                    if op:
                        registrar_evento_auditoria(
                            "PLANTAO_LOGOUT",
                            operador=f"{op['perfil']}:{op['nome']} ({op['usuario']})",
                            detalhes="Encerramento de plantão",
                        )
                self._enviar_json({"ok": True})
                return

            if rota == "/api/admin/mwl/equipamentos":
                if not self._exigir_admin():
                    return
                nome = str(body.get("nome", "")).strip()[:80]
                fabricante = str(body.get("fabricante", "")).strip()[:50]
                modelo = str(body.get("modelo", "")).strip()[:50]
                modalidade = str(body.get("modalidade", "DX")).strip().upper()
                calling_aet = str(body.get("calling_aet", "")).strip().upper()[:16]
                station_aet = str(body.get("station_aet", "") or calling_aet).strip().upper()[:16]
                station_name = str(body.get("station_name", "") or calling_aet).strip()[:16]
                ip_permitido = str(body.get("ip_permitido", "")).strip()[:45]
                codificacao = str(body.get("codificacao", "HERDAR")).strip().upper()
                sps_modo = str(body.get("sps_modo", "HERDAR")).strip().upper()
                observacoes = str(body.get("observacoes", "")).strip()[:200]

                if not nome or not calling_aet:
                    self._enviar_json({"ok": False, "erro": "Nome do equipamento e Calling AE Title são obrigatórios."}, HTTPStatus.BAD_REQUEST)
                    return
                if modalidade not in MODALIDADES_VALIDAS:
                    self._enviar_json({"ok": False, "erro": f"Modalidade inválida. Use: {', '.join(MODALIDADES_VALIDAS)}."}, HTTPStatus.BAD_REQUEST)
                    return
                if codificacao not in ("HERDAR", "ISO_IR_100", "ASCII"):
                    codificacao = "HERDAR"
                if sps_modo not in ("HERDAR", "AGRUPADO", "INDIVIDUAL"):
                    sps_modo = "HERDAR"

                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        cur = conn.execute(
                            """
                            INSERT INTO equipamentos_dicom
                                (nome, fabricante, modelo, modalidade, calling_aet, station_aet, station_name,
                                 ip_permitido, codificacao, sps_modo, ativo, observacoes)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                            """,
                            (nome, fabricante, modelo, modalidade, calling_aet, station_aet, station_name,
                             ip_permitido, codificacao, sps_modo, observacoes),
                        )
                        eq_id = cur.lastrowid
                        registrar_evento_auditoria(
                            "EQUIPAMENTO_DICOM_CRIADO",
                            operador="ADMIN",
                            detalhes=f"{nome} ({modalidade}) · CallingAE={calling_aet} · IP={ip_permitido or 'qualquer'}",
                            conn=conn,
                        )
                        conn.commit()
                    except sqlite3.IntegrityError:
                        self._enviar_json({"ok": False, "erro": f"Já existe um equipamento com Calling AE Title '{calling_aet}'."}, HTTPStatus.CONFLICT)
                        return
                    finally:
                        conn.close()
                self._enviar_json(
                    {"ok": True, "id": eq_id, "equipamentos": buscar_equipamentos_mwl(incluir_inativos=True)},
                    HTTPStatus.CREATED,
                )
                return

            if rota == "/api/admin/operadores":
                if not self._exigir_admin():
                    return
                usuario = re.sub(r"[^a-z0-9._-]", "", str(body.get("usuario", "")).strip().lower())[:32]
                nome = str(body.get("nome", "")).strip().upper()[:80]
                perfil = str(body.get("perfil", "TECNICO")).strip().upper()
                senha = str(body.get("senha", "")).strip()
                if not usuario or len(usuario) < 2:
                    self._enviar_json({"ok": False, "erro": "Informe um usuário válido (mín. 2 caracteres, letras/números)."}, HTTPStatus.BAD_REQUEST)
                    return
                if not nome:
                    self._enviar_json({"ok": False, "erro": "Informe o nome completo do operador."}, HTTPStatus.BAD_REQUEST)
                    return
                if perfil not in ("TECNICO", "RECEPCAO"):
                    self._enviar_json({"ok": False, "erro": "Perfil inválido (use TECNICO ou RECEPCAO)."}, HTTPStatus.BAD_REQUEST)
                    return
                if len(senha) < 4:
                    self._enviar_json({"ok": False, "erro": "O PIN/senha deve ter pelo menos 4 caracteres."}, HTTPStatus.BAD_REQUEST)
                    return
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        cur = conn.execute(
                            "INSERT INTO operadores (usuario, nome, perfil, senha_hash, ativo) VALUES (?, ?, ?, ?, 1)",
                            (usuario, nome, perfil, _hash_senha(senha)),
                        )
                        op_id = cur.lastrowid
                        registrar_evento_auditoria(
                            "OPERADOR_CRIADO",
                            operador="ADMIN",
                            detalhes=f"{perfil}: {nome} ({usuario})",
                            conn=conn,
                        )
                        conn.commit()
                    except sqlite3.IntegrityError:
                        self._enviar_json({"ok": False, "erro": f"Já existe um operador com o usuário '{usuario}'."}, HTTPStatus.CONFLICT)
                        return
                    finally:
                        conn.close()
                self._enviar_json(
                    {"ok": True, "operador": {"id": op_id, "usuario": usuario, "nome": nome, "perfil": perfil, "ativo": True}},
                    HTTPStatus.CREATED,
                )
                return

            if rota == "/api/registros":
                if not self._exigir_operador():
                    return
                nome = str(body.get("nome", "")).strip().upper()
                faa = str(body.get("faa", "")).strip().upper()
                medico = str(body.get("medico", "")).strip().upper()
                clinica = str(body.get("clinica", "")).strip().upper()
                exames = str(body.get("exames", "")).strip().upper()
                tecnico = str(body.get("tecnico", "")).strip().upper()
                data_nascimento = str(body.get("data_nascimento", "")).strip()[:10]
                sexo = str(body.get("sexo", "")).strip().upper()
                if sexo not in ("M", "F", "O"):
                    sexo = ""
                try:
                    incidencias = int(body.get("incidencias", 1))
                except (ValueError, TypeError):
                    incidencias = 0

                if not (nome and faa and medico and clinica and exames and tecnico) or incidencias < 1:
                    self._enviar_json(
                        {"ok": False, "erro": "Preencha todos os campos obrigatórios corretamente."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                ident_atual = ler_identidade()
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        data_hora = agora_iso()
                        mes_iso = data_hora[:7]
                        numero = obter_proximo_numero(conn, mes_iso)
                        pid_pacs = formatar_patient_id_pacs(faa, clinica, data_hora, ident=ident_atual)
                        cur = conn.execute(
                            """
                            INSERT INTO registros (numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico, data_nascimento, sexo, mwl_status)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDENTE')
                            """,
                            (numero, data_hora, nome, faa, pid_pacs, medico, clinica, exames, incidencias, tecnico, data_nascimento, sexo),
                        )
                        novo_id = cur.lastrowid
                        registrar_evento_auditoria(
                            "REGISTRO_CRIADO",
                            registro_id=novo_id,
                            operador=self._identificar_ator(tecnico),
                            detalhes=f"Nº {numero} · FAA {faa} · ID PACS {pid_pacs} · Exames: {exames}",
                            conn=conn,
                        )
                        conn.commit()
                        novo = conn.execute(
                            """
                            SELECT id, numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico,
                                   data_nascimento, sexo, mwl_status, status_exame, observacoes
                            FROM registros WHERE id = ?
                            """,
                            (novo_id,),
                        ).fetchone()
                        prox = obter_proximo_numero(conn, mes_iso)
                    finally:
                        conn.close()
                    garantir_backup_diario()

                self._enviar_json(
                    {"ok": True, "registro": serializar_registro(novo), "proximo_numero": prox},
                    HTTPStatus.CREATED,
                )
                return

            if rota == "/api/admin/login":
                ip_cli = str(self.client_address[0] if self.client_address else "local")
                agora = time.time()
                with DB_LOCK:
                    info_t = LOGIN_TENTATIVAS.get(ip_cli) or {"falhas": 0, "bloqueado_ate": 0.0}
                    if agora < info_t["bloqueado_ate"]:
                        rest = int(info_t["bloqueado_ate"] - agora) + 1
                        self._enviar_json(
                            {"ok": False, "erro": f"Muitas tentativas inválidas. Aguarde {rest}s para tentar novamente."},
                            HTTPStatus.TOO_MANY_REQUESTS,
                        )
                        return

                senha = str(body.get("senha", ""))
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        row = conn.execute(
                            "SELECT valor FROM meta WHERE chave = 'admin_senha_hash'"
                        ).fetchone()
                        padrao = conn.execute(
                            "SELECT valor FROM meta WHERE chave = 'admin_senha_padrao'"
                        ).fetchone()
                    finally:
                        conn.close()
                if not row or not _verificar_senha(senha, row["valor"]):
                    with DB_LOCK:
                        info_t = LOGIN_TENTATIVAS.get(ip_cli) or {"falhas": 0, "bloqueado_ate": 0.0}
                        info_t["falhas"] += 1
                        if info_t["falhas"] >= LOGIN_MAX_FALHAS:
                            info_t["bloqueado_ate"] = time.time() + LOGIN_BLOQUEIO_SEG
                            info_t["falhas"] = 0
                        LOGIN_TENTATIVAS[ip_cli] = info_t
                    self._enviar_json({"ok": False, "erro": "Senha de administrador incorreta."}, HTTPStatus.UNAUTHORIZED)
                    return

                token = secrets.token_hex(24)
                with DB_LOCK:
                    LOGIN_TENTATIVAS.pop(ip_cli, None)
                    exp_agora = time.time()
                    for tk in [k for k, v in ADMIN_TOKENS.items() if v <= exp_agora]:
                        ADMIN_TOKENS.pop(tk, None)
                    ADMIN_TOKENS[token] = exp_agora + ADMIN_TOKEN_TTL_SEG
                self._enviar_json({
                    "ok": True,
                    "token": token,
                    "senha_padrao": (padrao["valor"] == "1") if padrao else False,
                })
                return

            if rota == "/api/admin/logout":
                token = (self.headers.get("X-Admin-Token") or "").strip()
                with DB_LOCK:
                    ADMIN_TOKENS.pop(token, None)
                self._enviar_json({"ok": True})
                return

            if rota == "/api/admin/senha":
                if not self._exigir_admin(permitir_senha_padrao=True):
                    return
                senha_atual = str(body.get("senha_atual", ""))
                nova_senha = str(body.get("nova_senha", "")).strip()
                if len(nova_senha) < 4:
                    self._enviar_json(
                        {"ok": False, "erro": "A nova senha deve ter pelo menos 4 caracteres."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        row = conn.execute(
                            "SELECT valor FROM meta WHERE chave = 'admin_senha_hash'"
                        ).fetchone()
                        if not row or not _verificar_senha(senha_atual, row["valor"]):
                            self._enviar_json({"ok": False, "erro": "Senha atual incorreta."}, HTTPStatus.UNAUTHORIZED)
                            return
                        conn.execute(
                            "INSERT OR REPLACE INTO meta (chave, valor) VALUES ('admin_senha_hash', ?)",
                            (_hash_senha(nova_senha),),
                        )
                        conn.execute(
                            "INSERT OR REPLACE INTO meta (chave, valor) VALUES ('admin_senha_padrao', '0')"
                        )
                        conn.commit()
                    finally:
                        conn.close()
                    tk_atual = (self.headers.get("X-Admin-Token") or "").strip()
                    for tk in [k for k in list(ADMIN_TOKENS.keys()) if k != tk_atual]:
                        ADMIN_TOKENS.pop(tk, None)
                self._enviar_json({"ok": True})
                return

            if rota == "/api/cadastros":
                if not self._exigir_admin():
                    return
                tipo = str(body.get("tipo", "")).strip().lower()
                nome = str(body.get("nome", "")).strip().upper()
                codigo = str(body.get("codigo", "")).strip().upper()[:16]
                categoria = str(body.get("categoria", "")).strip().upper()[:60] if tipo == "exame" else ""
                subcategoria = str(body.get("subcategoria", "")).strip().upper()[:60] if tipo == "exame" else ""
                if tipo == "exame" and not codigo and nome:
                    codigo = gerar_codigo_exame_estavel(nome)
                if tipo not in ("medico", "clinica", "exame", "tecnico") or not nome:
                    self._enviar_json(
                        {"ok": False, "erro": "Tipo ou nome inválido."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        existente = conn.execute(
                            "SELECT id, ativo, codigo, categoria, subcategoria FROM cadastros WHERE tipo = ? AND LOWER(nome) = LOWER(?)",
                            (tipo, nome),
                        ).fetchone()
                        if existente:
                            cod_final = codigo or existente["codigo"] or (gerar_codigo_exame_estavel(nome) if tipo == "exame" else "")
                            cat_final = categoria if "categoria" in body else (existente["categoria"] or "")
                            sub_final = subcategoria if "subcategoria" in body else (existente["subcategoria"] or "")
                            conn.execute(
                                "UPDATE cadastros SET ativo = 1, nome = ?, codigo = ?, categoria = ?, subcategoria = ? WHERE id = ?",
                                (nome, cod_final, cat_final, sub_final, existente["id"]),
                            )
                            cid = existente["id"]
                        else:
                            cur = conn.execute(
                                "INSERT INTO cadastros (tipo, nome, ativo, codigo, categoria, subcategoria) VALUES (?, ?, 1, ?, ?, ?)",
                                (tipo, nome, codigo, categoria, subcategoria),
                            )
                            cid = cur.lastrowid
                            cod_final = codigo
                            cat_final = categoria
                            sub_final = subcategoria
                        det_cat = f" [{cat_final}/{sub_final}]" if (cat_final or sub_final) else ""
                        registrar_evento_auditoria(
                            "CADASTRO_CRIADO",
                            operador="ADMIN",
                            detalhes=f"{tipo}: {nome}{det_cat}" + (f" ({cod_final})" if cod_final else ""),
                            conn=conn,
                        )
                        conn.commit()
                    finally:
                        conn.close()

                self._enviar_json(
                    {"ok": True, "id": cid, "tipo": tipo, "nome": nome, "codigo": cod_final, "categoria": cat_final, "subcategoria": sub_final},
                    HTTPStatus.CREATED,
                )
                return

            if rota == "/api/backup":
                if not self._exigir_operador():
                    return
                destino = criar_backup(manual=True)
                self._enviar_json({
                    "ok": True,
                    "arquivo": destino.name,
                    "backups": listar_info_backups(),
                })
                return

            self._enviar_json({"ok": False, "erro": "Rota não encontrada."}, HTTPStatus.NOT_FOUND)
        except PayloadTooLargeError as e:
            self._enviar_json({"ok": False, "erro": str(e)}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        except UnsupportedMediaTypeError as e:
            self._enviar_json({"ok": False, "erro": str(e)}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        except json.JSONDecodeError:
            self._enviar_json({"ok": False, "erro": "JSON inválido no corpo da requisição."}, HTTPStatus.BAD_REQUEST)
        except Exception as e:
            self._erro_interno(e)

    # ---------- PUT ----------
    def do_PUT(self):
        if not self._validar_host_e_origem(exigir_same_origin=True):
            return
        rota = urllib.parse.urlsplit(self.path).path
        try:
            body = self._ler_json()

            if rota == "/api/admin/identidade":
                if not self._exigir_admin():
                    return
                ident = salvar_identidade(body)
                self._enviar_json({"ok": True, "identidade": ident})
                return

            if rota == "/api/admin/plantao/config":
                if not self._exigir_admin():
                    return
                quer_ativar = bool(body.get("exigir_login", False))
                if quer_ativar:
                    with DB_LOCK:
                        conn = abrir_conexao()
                        try:
                            qtd_ops = conn.execute("SELECT COUNT(*) FROM operadores WHERE ativo = 1").fetchone()[0]
                        finally:
                            conn.close()
                    if qtd_ops == 0:
                        self._enviar_json(
                            {"ok": False, "erro": "Cadastre pelo menos 1 operador ativo antes de exigir Login de Plantão."},
                            HTTPStatus.BAD_REQUEST,
                        )
                        return
                cfg = salvar_config_plantao(body)
                registrar_evento_auditoria(
                    "PLANTAO_CONFIG_ALTERADA",
                    operador="ADMIN",
                    detalhes=f"exigir_login={cfg['exigir_login']} · {cfg['duracao_horas']}h · admin_excluir={cfg['exigir_admin_excluir']}",
                )
                self._enviar_json({"ok": True, "config": cfg})
                return

            m_op = re.match(r"^/api/admin/operadores/(\d+)$", rota)
            if m_op:
                if not self._exigir_admin():
                    return
                op_id = int(m_op.group(1))
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        atual = conn.execute(
                            "SELECT id, usuario, nome, perfil, ativo FROM operadores WHERE id = ?",
                            (op_id,),
                        ).fetchone()
                        if not atual:
                            self._enviar_json({"ok": False, "erro": "Operador não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        novo_nome = str(body.get("nome", atual["nome"])).strip().upper()[:80]
                        novo_perfil = str(body.get("perfil", atual["perfil"])).strip().upper()
                        novo_ativo = 1 if body.get("ativo", bool(atual["ativo"])) else 0
                        nova_senha = str(body.get("senha", "")).strip() if "senha" in body else ""
                        if not novo_nome:
                            self._enviar_json({"ok": False, "erro": "Nome não pode ficar vazio."}, HTTPStatus.BAD_REQUEST)
                            return
                        if novo_perfil not in ("TECNICO", "RECEPCAO"):
                            self._enviar_json({"ok": False, "erro": "Perfil inválido."}, HTTPStatus.BAD_REQUEST)
                            return
                        if nova_senha:
                            if len(nova_senha) < 4:
                                self._enviar_json({"ok": False, "erro": "O novo PIN/senha deve ter pelo menos 4 caracteres."}, HTTPStatus.BAD_REQUEST)
                                return
                            conn.execute(
                                "UPDATE operadores SET nome = ?, perfil = ?, ativo = ?, senha_hash = ? WHERE id = ?",
                                (novo_nome, novo_perfil, novo_ativo, _hash_senha(nova_senha), op_id),
                            )
                        else:
                            conn.execute(
                                "UPDATE operadores SET nome = ?, perfil = ?, ativo = ? WHERE id = ?",
                                (novo_nome, novo_perfil, novo_ativo, op_id),
                            )
                        registrar_evento_auditoria(
                            "OPERADOR_ATUALIZADO",
                            operador="ADMIN",
                            detalhes=f"{atual['usuario']} -> {novo_perfil} · ativo={bool(novo_ativo)}",
                            conn=conn,
                        )
                        conn.commit()
                    finally:
                        conn.close()
                if not novo_ativo or nova_senha:
                    revogar_tokens_operador(op_id)
                self._enviar_json({
                    "ok": True,
                    "operador": {"id": op_id, "usuario": atual["usuario"], "nome": novo_nome, "perfil": novo_perfil, "ativo": bool(novo_ativo)},
                })
                return

            if rota == "/api/admin/mwl/config":
                if not self._exigir_admin():
                    return
                cfg = salvar_config_mwl(body)
                if "perfil_dr" in body or "perfil_cr" in body:
                    sincronizar_perfis_legados_para_equipamentos(cfg)
                st = MINI_RIS.iniciar(cfg)
                self._enviar_json({
                    "ok": True,
                    "mwl": st,
                    "equipamentos": buscar_equipamentos_mwl(incluir_inativos=True),
                })
                return

            m_eq = re.match(r"^/api/admin/mwl/equipamentos/(\d+)$", rota)
            if m_eq:
                if not self._exigir_admin():
                    return
                eq_id = int(m_eq.group(1))
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        atual = conn.execute("SELECT * FROM equipamentos_dicom WHERE id = ?", (eq_id,)).fetchone()
                        if not atual:
                            self._enviar_json({"ok": False, "erro": "Equipamento DICOM não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        nome = str(body.get("nome", atual["nome"])).strip()[:80]
                        fabricante = str(body.get("fabricante", atual["fabricante"])).strip()[:50]
                        modelo = str(body.get("modelo", atual["modelo"])).strip()[:50]
                        modalidade = str(body.get("modalidade", atual["modalidade"])).strip().upper()
                        calling_aet = str(body.get("calling_aet", atual["calling_aet"])).strip().upper()[:16]
                        station_aet = str(body.get("station_aet", atual["station_aet"])).strip().upper()[:16]
                        station_name = str(body.get("station_name", atual["station_name"])).strip()[:16]
                        ip_permitido = str(body.get("ip_permitido", atual["ip_permitido"])).strip()[:45]
                        codificacao = str(body.get("codificacao", atual["codificacao"])).strip().upper()
                        sps_modo = str(body.get("sps_modo", atual["sps_modo"])).strip().upper()
                        ativo = 1 if body.get("ativo", bool(atual["ativo"])) else 0
                        observacoes = str(body.get("observacoes", atual["observacoes"])).strip()[:200]

                        if not nome or not calling_aet:
                            self._enviar_json({"ok": False, "erro": "Nome e Calling AE Title são obrigatórios."}, HTTPStatus.BAD_REQUEST)
                            return
                        if modalidade not in MODALIDADES_VALIDAS:
                            self._enviar_json({"ok": False, "erro": "Modalidade inválida."}, HTTPStatus.BAD_REQUEST)
                            return
                        if codificacao not in ("HERDAR", "ISO_IR_100", "ASCII"):
                            codificacao = "HERDAR"
                        if sps_modo not in ("HERDAR", "AGRUPADO", "INDIVIDUAL"):
                            sps_modo = "HERDAR"

                        try:
                            conn.execute(
                                """
                                UPDATE equipamentos_dicom
                                SET nome = ?, fabricante = ?, modelo = ?, modalidade = ?, calling_aet = ?,
                                    station_aet = ?, station_name = ?, ip_permitido = ?, codificacao = ?,
                                    sps_modo = ?, ativo = ?, observacoes = ?
                                WHERE id = ?
                                """,
                                (nome, fabricante, modelo, modalidade, calling_aet, station_aet, station_name,
                                 ip_permitido, codificacao, sps_modo, ativo, observacoes, eq_id),
                            )
                        except sqlite3.IntegrityError:
                            self._enviar_json(
                                {"ok": False, "erro": f"Já existe outro equipamento com Calling AE Title '{calling_aet}'."},
                                HTTPStatus.CONFLICT,
                            )
                            return
                        registrar_evento_auditoria(
                            "EQUIPAMENTO_DICOM_ATUALIZADO",
                            operador="ADMIN",
                            detalhes=f"#{eq_id} {nome} ({modalidade}) · CallingAE={calling_aet} · cod={codificacao} · ativo={bool(ativo)}",
                            conn=conn,
                        )
                        conn.commit()
                    finally:
                        conn.close()
                self._enviar_json({"ok": True, "id": eq_id, "equipamentos": buscar_equipamentos_mwl(incluir_inativos=True)})
                return

            m_mwl = re.match(r"^/api/registros/(\d+)/mwl-status$", rota)
            if m_mwl:
                if not self._exigir_operador():
                    return
                reg_id = int(m_mwl.group(1))
                novo_status = str(body.get("mwl_status", "")).strip().upper()
                if novo_status not in ("PENDENTE", "REALIZADO"):
                    self._enviar_json({"ok": False, "erro": "Status inválido (use PENDENTE ou REALIZADO)."}, HTTPStatus.BAD_REQUEST)
                    return
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        cur = conn.execute(
                            "UPDATE registros SET mwl_status = ?, atualizado_em = ? WHERE id = ? AND excluido = 0",
                            (novo_status, agora_iso(), reg_id),
                        )
                        if cur.rowcount == 0:
                            self._enviar_json({"ok": False, "erro": "Registro não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        registrar_evento_auditoria(
                            "STATUS_MWL_ALTERADO",
                            registro_id=reg_id,
                            operador=self._identificar_ator(),
                            detalhes=f"MWL -> {novo_status}",
                            conn=conn,
                        )
                        conn.commit()
                    finally:
                        conn.close()
                self._enviar_json({"ok": True, "id": reg_id, "mwl_status": novo_status})
                return

            m_exec = re.match(r"^/api/registros/(\d+)/execucao$", rota)
            if m_exec:
                if not self._exigir_operador():
                    return
                reg_id = int(m_exec.group(1))
                status_ex = str(body.get("status_exame", "")).strip().upper()
                if status_ex not in ("NAO_INICIADO", "EM_ANDAMENTO", "REALIZADO", "CANCELADO"):
                    self._enviar_json(
                        {"ok": False, "erro": "Status de execução inválido."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                obs = str(body.get("observacoes", "")).strip()[:300] if "observacoes" in body else None
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        novo_mwl = "REALIZADO" if status_ex in ("REALIZADO", "CANCELADO") else "PENDENTE"
                        if obs is not None:
                            cur = conn.execute(
                                "UPDATE registros SET status_exame = ?, mwl_status = ?, observacoes = ?, atualizado_em = ? WHERE id = ? AND excluido = 0",
                                (status_ex, novo_mwl, obs, agora_iso(), reg_id),
                            )
                        else:
                            cur = conn.execute(
                                "UPDATE registros SET status_exame = ?, mwl_status = ?, atualizado_em = ? WHERE id = ? AND excluido = 0",
                                (status_ex, novo_mwl, agora_iso(), reg_id),
                            )
                        if cur.rowcount == 0:
                            self._enviar_json({"ok": False, "erro": "Registro não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        registrar_evento_auditoria(
                            "STATUS_EXAME_ALTERADO",
                            registro_id=reg_id,
                            operador=self._identificar_ator(),
                            detalhes=f"Execução -> {status_ex} (MWL -> {novo_mwl})",
                            conn=conn,
                        )
                        conn.commit()
                    finally:
                        conn.close()
                self._enviar_json({"ok": True, "id": reg_id, "status_exame": status_ex, "mwl_status": novo_mwl})
                return

            m_reg = re.match(r"^/api/registros/(\d+)$", rota)
            if m_reg:
                if not self._exigir_operador():
                    return
                reg_id = int(m_reg.group(1))
                nome = str(body.get("nome", "")).strip().upper()
                faa = str(body.get("faa", "")).strip().upper()
                medico = str(body.get("medico", "")).strip().upper()
                clinica = str(body.get("clinica", "")).strip().upper()
                exames = str(body.get("exames", "")).strip().upper()
                tecnico = str(body.get("tecnico", "")).strip().upper()
                tem_dn = "data_nascimento" in body
                tem_sexo = "sexo" in body
                data_nascimento = str(body.get("data_nascimento", "")).strip()[:10]
                sexo = str(body.get("sexo", "")).strip().upper()
                if sexo not in ("M", "F", "O"):
                    sexo = ""
                try:
                    incidencias = int(body.get("incidencias", 1))
                except (ValueError, TypeError):
                    incidencias = 0

                if not (nome and faa and medico and clinica and exames and tecnico) or incidencias < 1:
                    self._enviar_json(
                        {"ok": False, "erro": "Todos os campos obrigatórios e incidências válidas devem ser preenchidos."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                ident_atual = ler_identidade()
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        anterior = conn.execute(
                            """
                            SELECT data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico, data_nascimento, sexo
                            FROM registros WHERE id = ? AND excluido = 0
                            """,
                            (reg_id,),
                        ).fetchone()
                        if not anterior:
                            self._enviar_json({"ok": False, "erro": "Registro não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        dn_final = data_nascimento if tem_dn else (anterior["data_nascimento"] or "")
                        sexo_final = sexo if tem_sexo else (anterior["sexo"] or "")
                        faa_ant = str(anterior["faa"] or "").strip().upper()
                        pid_ant = str(anterior["patient_id_pacs"] or "").strip()
                        if faa != faa_ant:
                            pid_final = formatar_patient_id_pacs(
                                faa, clinica, anterior["data_hora"], ident=ident_atual
                            )
                        else:
                            pid_final = pid_ant
                        conn.execute(
                            """
                            UPDATE registros
                            SET nome = ?, faa = ?, patient_id_pacs = ?, medico = ?, clinica = ?, exames = ?,
                                incidencias = ?, tecnico = ?, data_nascimento = ?, sexo = ?, atualizado_em = ?
                            WHERE id = ? AND excluido = 0
                            """,
                            (nome, faa, pid_final, medico, clinica, exames, incidencias, tecnico, dn_final, sexo_final, agora_iso(), reg_id),
                        )
                        diffs = []
                        for campo_k, novo_v in (
                            ("nome", nome), ("faa", faa), ("patient_id_pacs", pid_final),
                            ("medico", medico), ("clinica", clinica),
                            ("exames", exames), ("incidencias", incidencias), ("tecnico", tecnico),
                            ("data_nascimento", dn_final), ("sexo", sexo_final),
                        ):
                            ant_v = anterior[campo_k]
                            if str(ant_v) != str(novo_v):
                                diffs.append(f"{campo_k}: '{ant_v}'->'{novo_v}'")
                        det_diff = "; ".join(diffs) if diffs else f"FAA {faa} · sem alterações"
                        registrar_evento_auditoria(
                            "REGISTRO_EDITADO",
                            registro_id=reg_id,
                            operador=self._identificar_ator(tecnico),
                            detalhes=det_diff,
                            conn=conn,
                        )
                        conn.commit()
                        atualizado = conn.execute(
                            """
                            SELECT id, numero, data_hora, nome, faa, patient_id_pacs, medico, clinica, exames, incidencias, tecnico,
                                   data_nascimento, sexo, mwl_status, status_exame, observacoes
                            FROM registros WHERE id = ?
                            """,
                            (reg_id,),
                        ).fetchone()
                    finally:
                        conn.close()
                    garantir_backup_diario()

                self._enviar_json({"ok": True, "registro": serializar_registro(atualizado)})
                return

            m_cad = re.match(r"^/api/cadastros/(\d+)$", rota)
            if m_cad:
                if not self._exigir_admin():
                    return
                cad_id = int(m_cad.group(1))
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        atual = conn.execute(
                            "SELECT id, tipo, nome, ativo, codigo, categoria, subcategoria FROM cadastros WHERE id = ?",
                            (cad_id,),
                        ).fetchone()
                        if not atual:
                            self._enviar_json({"ok": False, "erro": "Cadastro não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        novo_nome = str(body.get("nome", atual["nome"])).strip().upper()
                        novo_ativo = 1 if body.get("ativo", bool(atual["ativo"])) else 0
                        novo_codigo = str(body.get("codigo", atual["codigo"] or "")).strip().upper()[:16]
                        nova_cat = str(body.get("categoria", atual["categoria"] or "")).strip().upper()[:60] if atual["tipo"] == "exame" else ""
                        nova_sub = str(body.get("subcategoria", atual["subcategoria"] or "")).strip().upper()[:60] if atual["tipo"] == "exame" else ""
                        if atual["tipo"] == "exame" and not novo_codigo:
                            novo_codigo = gerar_codigo_exame_estavel(novo_nome)
                        if not novo_nome:
                            self._enviar_json({"ok": False, "erro": "Nome não pode ficar vazio."}, HTTPStatus.BAD_REQUEST)
                            return
                        dup = conn.execute(
                            "SELECT id FROM cadastros WHERE tipo = ? AND LOWER(nome) = LOWER(?) AND id != ?",
                            (atual["tipo"], novo_nome, cad_id),
                        ).fetchone()
                        if dup:
                            self._enviar_json(
                                {"ok": False, "erro": f"Já existe um cadastro '{novo_nome}' neste grupo."},
                                HTTPStatus.CONFLICT,
                            )
                            return
                        try:
                            conn.execute(
                                "UPDATE cadastros SET nome = ?, ativo = ?, codigo = ?, categoria = ?, subcategoria = ? WHERE id = ?",
                                (novo_nome, novo_ativo, novo_codigo, nova_cat, nova_sub, cad_id),
                            )
                        except sqlite3.IntegrityError:
                            self._enviar_json(
                                {"ok": False, "erro": f"Já existe um cadastro '{novo_nome}' neste grupo."},
                                HTTPStatus.CONFLICT,
                            )
                            return
                        det_cat = f" [{nova_cat}/{nova_sub}]" if (nova_cat or nova_sub) else ""
                        registrar_evento_auditoria(
                            "CADASTRO_ATUALIZADO",
                            operador="ADMIN",
                            detalhes=f"{atual['tipo']} #{cad_id}: '{atual['nome']}'->'{novo_nome}'{det_cat} ativo={bool(novo_ativo)}",
                            conn=conn,
                        )
                        conn.commit()
                    finally:
                        conn.close()
                self._enviar_json({
                    "ok": True, "id": cad_id, "nome": novo_nome, "ativo": bool(novo_ativo),
                    "codigo": novo_codigo, "categoria": nova_cat, "subcategoria": nova_sub,
                })
                return

            self._enviar_json({"ok": False, "erro": "Rota não encontrada."}, HTTPStatus.NOT_FOUND)
        except PayloadTooLargeError as e:
            self._enviar_json({"ok": False, "erro": str(e)}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        except UnsupportedMediaTypeError as e:
            self._enviar_json({"ok": False, "erro": str(e)}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        except json.JSONDecodeError:
            self._enviar_json({"ok": False, "erro": "JSON inválido no corpo da requisição."}, HTTPStatus.BAD_REQUEST)
        except sqlite3.IntegrityError:
            self._enviar_json({"ok": False, "erro": "Já existe um item com esse nome."}, HTTPStatus.CONFLICT)
        except Exception as e:
            self._erro_interno(e)

    # ---------- DELETE ----------
    def do_DELETE(self):
        if not self._validar_host_e_origem(exigir_same_origin=True):
            return
        rota = urllib.parse.urlsplit(self.path).path
        try:
            if rota == "/api/admin/identidade/logo":
                if not self._exigir_admin():
                    return
                if LOGO_CUSTOM_PATH.is_file():
                    LOGO_CUSTOM_PATH.unlink()
                self._enviar_json({"ok": True, "identidade": ler_identidade()})
                return

            m_eq = re.match(r"^/api/admin/mwl/equipamentos/(\d+)$", rota)
            if m_eq:
                if not self._exigir_admin():
                    return
                eq_id = int(m_eq.group(1))
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        ant = conn.execute("SELECT nome, calling_aet FROM equipamentos_dicom WHERE id = ?", (eq_id,)).fetchone()
                        if not ant:
                            self._enviar_json({"ok": False, "erro": "Equipamento DICOM não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        conn.execute("DELETE FROM equipamentos_dicom WHERE id = ?", (eq_id,))
                        registrar_evento_auditoria(
                            "EQUIPAMENTO_DICOM_EXCLUIDO",
                            operador="ADMIN",
                            detalhes=f"#{eq_id} {ant['nome']} ({ant['calling_aet']})",
                            conn=conn,
                        )
                        conn.commit()
                    finally:
                        conn.close()
                self._enviar_json({"ok": True, "id": eq_id, "equipamentos": buscar_equipamentos_mwl(incluir_inativos=True)})
                return

            m_op = re.match(r"^/api/admin/operadores/(\d+)$", rota)
            if m_op:
                if not self._exigir_admin():
                    return
                op_id = int(m_op.group(1))
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        row = conn.execute("SELECT usuario, nome FROM operadores WHERE id = ?", (op_id,)).fetchone()
                        if not row:
                            self._enviar_json({"ok": False, "erro": "Operador não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        conn.execute("DELETE FROM operadores WHERE id = ?", (op_id,))
                        registrar_evento_auditoria(
                            "OPERADOR_EXCLUIDO",
                            operador="ADMIN",
                            detalhes=f"{row['nome']} ({row['usuario']})",
                            conn=conn,
                        )
                        conn.commit()
                    finally:
                        conn.close()
                revogar_tokens_operador(op_id)
                self._enviar_json({"ok": True, "id": op_id})
                return

            m_reg = re.match(r"^/api/registros/(\d+)$", rota)
            if m_reg:
                cfg_p = ler_config_plantao()
                if cfg_p.get("exigir_admin_excluir", False):
                    if not self._exigir_admin():
                        return
                elif not self._exigir_operador():
                    return
                reg_id = int(m_reg.group(1))
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        cur = conn.execute(
                            "UPDATE registros SET excluido = 1, atualizado_em = ? WHERE id = ? AND excluido = 0",
                            (agora_iso(), reg_id),
                        )
                        if cur.rowcount == 0:
                            self._enviar_json({"ok": False, "erro": "Registro não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        registrar_evento_auditoria(
                            "REGISTRO_EXCLUIDO",
                            registro_id=reg_id,
                            operador=self._identificar_ator(),
                            detalhes="Exclusão lógica na consulta",
                            conn=conn,
                        )
                        conn.commit()
                        prox = obter_proximo_numero(conn)
                    finally:
                        conn.close()
                    garantir_backup_diario()
                self._enviar_json({"ok": True, "proximo_numero": prox})
                return

            m_cad = re.match(r"^/api/cadastros/(\d+)$", rota)
            if m_cad:
                if not self._exigir_admin():
                    return
                cad_id = int(m_cad.group(1))
                with DB_LOCK:
                    conn = abrir_conexao()
                    try:
                        ant_cad = conn.execute("SELECT tipo, nome FROM cadastros WHERE id = ?", (cad_id,)).fetchone()
                        if not ant_cad:
                            self._enviar_json({"ok": False, "erro": "Cadastro não encontrado."}, HTTPStatus.NOT_FOUND)
                            return
                        conn.execute("DELETE FROM cadastros WHERE id = ?", (cad_id,))
                        registrar_evento_auditoria(
                            "CADASTRO_EXCLUIDO",
                            operador="ADMIN",
                            detalhes=f"{ant_cad['tipo']} #{cad_id}: {ant_cad['nome']}",
                            conn=conn,
                        )
                        conn.commit()
                    finally:
                        conn.close()
                self._enviar_json({"ok": True, "id": cad_id})
                return

            self._enviar_json({"ok": False, "erro": "Rota não encontrada."}, HTTPStatus.NOT_FOUND)
        except PayloadTooLargeError as e:
            self._enviar_json({"ok": False, "erro": str(e)}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        except UnsupportedMediaTypeError as e:
            self._enviar_json({"ok": False, "erro": str(e)}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        except json.JSONDecodeError:
            self._enviar_json({"ok": False, "erro": "JSON inválido no corpo da requisição."}, HTTPStatus.BAD_REQUEST)
        except Exception as e:
            self._erro_interno(e)


# ============================================================================
# INICIALIZAÇÃO
# ============================================================================

def servidor_ja_ativo(host: str, port: int) -> bool:
    try:
        url = f"http://{host}:{port}/api/status"
        with urllib.request.urlopen(url, timeout=1.0) as resp:
            if resp.status == 200:
                dados = json.loads(resp.read().decode("utf-8"))
                return dados.get("app") == "clinica-radiologica-sqlite"
    except Exception:
        return False
    return False


def main():
    parser = argparse.ArgumentParser(description="Servidor local — Clínica Radiológica (SQLite)")
    parser.add_argument("--host", default="127.0.0.1", help="Endereço de escuta (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Porta HTTP (padrão: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Não abrir navegador automaticamente")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"

    if servidor_ja_ativo(args.host, args.port):
        print(f"Sistema já está em execução em {url}. Abrindo navegador...")
        if not args.no_browser:
            webbrowser.open(url)
        return

    if not adquirir_lock_instancia():
        print("[AVISO] Já existe outra instância do servidor usando este banco de dados (data/.servidor.lock).")
        if not args.no_browser:
            webbrowser.open(url)
        return

    info = inicializar_banco()
    mwl_st = MINI_RIS.iniciar(ler_config_mwl())
    print("=" * 60)
    print(f"  UPA 24 H - Eugênio de Melo — Prefeitura de São José dos Campos/SP ({APP_VERSION})")
    print("=" * 60)
    print(f"  Banco de dados : {DB_PATH}")
    if info["importados"] > 0:
        print(f"  Excel importado: {info['importados']} registros trazidos de '{EXCEL_ORIGEM.name}'")
    if info["backup"]:
        print(f"  Backup diário  : {info['backup']}")
    if mwl_st["rodando"]:
        mc = mwl_st["config"]
        print(f"  Mini-RIS MWL   : ATIVO em {mc['host']}:{mc['porta']} (AE Title: {mc['ae_title']} | Mod: {mc['modalidade']})")
    elif mwl_st["erro"]:
        print(f"  Mini-RIS MWL   : ERRO ({mwl_st['erro']})")
    else:
        print("  Mini-RIS MWL   : DESATIVADO")
    print(f"  Endereço Web   : {url}")
    print("  Para encerrar  : feche esta janela ou pressione Ctrl+C")
    print("=" * 60)

    server = ThreadingHTTPServer((args.host, args.port), RadiologiaHandler)

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrando servidor com segurança...")
    finally:
        MINI_RIS.parar()
        if SIMULADOR_PROC is not None and SIMULADOR_PROC.poll() is None:
            try:
                SIMULADOR_PROC.terminate()
            except Exception:
                pass
        server.server_close()
        liberar_lock_instancia()


if __name__ == "__main__":
    main()
