#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mini-RIS — Servidor DICOM Modality Worklist (MWL SCP)
Compatível com Vieworks VXvue (DR - DX/DR) e Agfa CR 15-X / Agfa NX (CR).
Suporta C-ECHO (Verification) e C-FIND (Modality Worklist 1.2.840.10008.5.1.4.31).
"""

import datetime
import re
import threading
import unicodedata

try:
    from pydicom.dataset import Dataset
    from pydicom.sequence import Sequence
    from pynetdicom import AE, evt
    from pynetdicom.sop_class import ModalityWorklistInformationFind, Verification

    DICOM_DISPONIVEL = True
    DICOM_ERRO_IMPORT = ""
except Exception as _exc:
    DICOM_DISPONIVEL = False
    DICOM_ERRO_IMPORT = str(_exc)


CONFIG_MWL_PADRAO = {
    "ativo": True,
    "host": "127.0.0.1",
    "porta": 4006,
    "ae_title": "UPAMWL",
    "modalidade": "AUTO",       # AUTO | DX | CR | DR
    "station_aet": "",          # opcional (ex: VXVUE ou AGFANX)
    "station_name": "UPA_RADIOLOGIA",
    "instituicao": "UPA 24 H - EUGENIO DE MELO",
    "remover_acentos": False,   # False = ISO_IR 100 (Latin-1); True = ASCII puro
    "apenas_pendentes": True,   # True = envia apenas registros com mwl_status='PENDENTE'
}


def _limpar_texto_dicom(texto: str, remover_acentos: bool = False, max_len: int = 64) -> str:
    s = str(texto or "").strip()
    if remover_acentos:
        s = unicodedata.normalize("NFD", s)
        s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
        s = s.encode("ascii", "ignore").decode("ascii")
    else:
        s = s.encode("latin-1", "ignore").decode("latin-1")
    return s[:max_len]


def _match_dicom_wildcard(valor: str, padrao: str) -> bool:
    """Compara string com wildcard DICOM (* e ?), case-insensitive."""
    p = str(padrao or "").strip()
    if not p or p == "*":
        return True
    v_norm = unicodedata.normalize("NFD", str(valor or ""))
    v_norm = "".join(ch for ch in v_norm if unicodedata.category(ch) != "Mn").lower()
    p_norm = unicodedata.normalize("NFD", p)
    p_norm = "".join(ch for ch in p_norm if unicodedata.category(ch) != "Mn").lower()
    regex = "^" + re.escape(p_norm).replace(r"\*", ".*").replace(r"\?", ".") + "$"
    return re.match(regex, v_norm) is not None


def _match_data_range(data_yyyymmdd: str, filtro: str) -> bool:
    """Suporta YYYYMMDD, YYYYMMDD-YYYYMMDD, -YYYYMMDD, YYYYMMDD- ou vazio."""
    f = str(filtro or "").strip()
    if not f or f == "*":
        return True
    if not data_yyyymmdd:
        return False
    if "-" in f:
        inicio, fim = f.split("-", 1)
        inicio = inicio.strip()
        fim = fim.strip()
        if inicio and data_yyyymmdd < inicio:
            return False
        if fim and data_yyyymmdd > fim:
            return False
        return True
    return data_yyyymmdd == f


def _iso_para_dicom_data_hora(data_hora_iso: str) -> tuple:
    """Converte 'YYYY-MM-DD HH:MM:SS' em ('YYYYMMDD', 'HHMMSS')."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}):(\d{2}))?", str(data_hora_iso or "").strip())
    if not m:
        agora = datetime.datetime.now()
        return agora.strftime("%Y%m%d"), agora.strftime("%H%M%S")
    d = f"{m.group(1)}{m.group(2)}{m.group(3)}"
    t = f"{m.group(4) or '00'}{m.group(5) or '00'}{m.group(6) or '00'}"
    return d, t


def _formatar_data_nasc_dicom(data_nasc: str) -> str:
    s = str(data_nasc or "").strip()
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m_iso:
        return f"{m_iso.group(1)}{m_iso.group(2)}{m_iso.group(3)}"
    m_br = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", s)
    if m_br:
        return f"{m_br.group(3)}{m_br.group(2)}{m_br.group(1)}"
    return ""


def _gerar_accession(reg: dict) -> str:
    d, _ = _iso_para_dicom_data_hora(reg.get("data_hora", ""))
    num = int(reg.get("numero") or reg.get("id") or 0)
    return f"{d[:6]}-{num:04d}"


def _montar_dataset_mwl(reg: dict, cfg: dict, modalidade_resp: str) -> "Dataset":
    rem = bool(cfg.get("remover_acentos", False))
    ds = Dataset()
    ds.SpecificCharacterSet = "ISO_IR 6" if rem else "ISO_IR 100"

    data_dicom, hora_dicom = _iso_para_dicom_data_hora(reg.get("data_hora", ""))
    accession = _gerar_accession(reg)
    reg_id = int(reg.get("id") or 1)

    # Paciente
    ds.PatientID = _limpar_texto_dicom(reg.get("faa", "") or str(reg_id), rem, 64)
    ds.PatientName = _limpar_texto_dicom(reg.get("nome", ""), rem, 64)
    nasc = _formatar_data_nasc_dicom(reg.get("data_nascimento", ""))
    if nasc:
        ds.PatientBirthDate = nasc
    sexo = str(reg.get("sexo", "")).strip().upper()
    if sexo in ("M", "F", "O"):
        ds.PatientSex = sexo
    clinica = _limpar_texto_dicom(reg.get("clinica", ""), rem, 64)
    if clinica:
        ds.PatientComments = clinica

    # Estudo / Prescrição
    ds.AccessionNumber = accession
    ds.StudyInstanceUID = f"1.2.826.0.1.3680043.10.5432.{data_dicom}.{reg_id}"
    ds.ReferringPhysicianName = _limpar_texto_dicom(reg.get("medico", ""), rem, 64)
    ds.InstitutionName = _limpar_texto_dicom(cfg.get("instituicao") or "UPA 24 H - EUGENIO DE MELO", rem, 64)

    exames_str = _limpar_texto_dicom(reg.get("exames", ""), rem, 64)
    ds.RequestedProcedureID = f"RP{reg_id:05d}"
    ds.RequestedProcedureDescription = exames_str or "EXAME RADIOLOGICO"

    # Sequência obrigatória para VXvue e Agfa NX (Scheduled Procedure Step Sequence)
    sps = Dataset()
    sps.Modality = modalidade_resp
    sps.ScheduledStationAETitle = _limpar_texto_dicom(cfg.get("station_aet") or cfg.get("ae_title") or "UPAMWL", True, 16)
    sps.ScheduledStationName = _limpar_texto_dicom(cfg.get("station_name") or "UPA_RADIOLOGIA", rem, 16)
    sps.ScheduledProcedureStepStartDate = data_dicom
    sps.ScheduledProcedureStepStartTime = hora_dicom
    sps.ScheduledProcedureStepDescription = exames_str or "EXAME RADIOLOGICO"
    sps.ScheduledProcedureStepID = f"SPS{reg_id:05d}"
    sps.ScheduledPerformingPhysicianName = _limpar_texto_dicom(reg.get("tecnico", ""), rem, 64)

    # Protocol Code Sequence (facilita o mapeamento automático de procedimentos no VXvue/Agfa)
    exames_lista = [e.strip() for e in re.split(r"[,;]", str(reg.get("exames") or "")) if e.strip()]
    if not exames_lista:
        exames_lista = ["EXAME"]
    codigos = []
    for ex in exames_lista[:8]:
        code_item = Dataset()
        code_val = re.sub(r"[^A-Z0-9_]", "_", _limpar_texto_dicom(ex, True, 16).upper()).strip("_") or "EXAME"
        code_item.CodeValue = code_val[:16]
        code_item.CodingSchemeDesignator = "UPA99"
        code_item.CodeMeaning = _limpar_texto_dicom(ex, rem, 64)
        codigos.append(code_item)
    sps.ScheduledProtocolCodeSequence = Sequence(codigos)

    ds.ScheduledProcedureStepSequence = Sequence([sps])
    return ds


class MiniRisService:
    """Gerencia a thread do servidor DICOM MWL SCP em paralelo com o servidor HTTP."""

    def __init__(self, buscar_registros_fn):
        self._buscar_registros_fn = buscar_registros_fn
        self._lock = threading.RLock()
        self._server = None
        self._config = dict(CONFIG_MWL_PADRAO)
        self._erro = ""
        self._rodando = False
        self._total_consultas = 0
        self._ultima_consulta = None

    def _resolver_modalidade(self, mod_pedida: str) -> str:
        cfg_mod = str(self._config.get("modalidade") or "AUTO").upper()
        ped = str(mod_pedida or "").strip().upper()
        if cfg_mod == "AUTO":
            if ped in ("DX", "CR", "DR"):
                return ped
            return "DX"
        if ped and ped != "*" and ped != cfg_mod:
            return ""  # não casa com a modalidade configurada
        return cfg_mod

    def _handle_echo(self, event):
        return 0x0000

    def _handle_find(self, event):
        ds_q = event.identifier
        with self._lock:
            cfg = dict(self._config)
            self._total_consultas += 1
            self._ultima_consulta = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

        q_pid = str(getattr(ds_q, "PatientID", "") or "").strip()
        q_name = str(getattr(ds_q, "PatientName", "") or "").strip()
        q_acc = str(getattr(ds_q, "AccessionNumber", "") or "").strip()

        q_mod = ""
        q_date = ""
        if hasattr(ds_q, "ScheduledProcedureStepSequence") and ds_q.ScheduledProcedureStepSequence:
            sps_q = ds_q.ScheduledProcedureStepSequence[0]
            q_mod = str(getattr(sps_q, "Modality", "") or "").strip()
            q_date = str(getattr(sps_q, "ScheduledProcedureStepStartDate", "") or "").strip()

        modalidade_resp = self._resolver_modalidade(q_mod)
        if not modalidade_resp:
            return

        registros = self._buscar_registros_fn(apenas_pendentes=bool(cfg.get("apenas_pendentes", True)))

        for reg in registros:
            if event.is_cancelled:
                yield (0xFE00, None)
                return

            data_dicom, _ = _iso_para_dicom_data_hora(reg.get("data_hora", ""))
            accession = _gerar_accession(reg)
            pid = str(reg.get("faa") or reg.get("id") or "")
            nome = str(reg.get("nome") or "")

            if not _match_dicom_wildcard(pid, q_pid):
                continue
            if not _match_dicom_wildcard(nome, q_name):
                continue
            if not _match_dicom_wildcard(accession, q_acc):
                continue
            if not _match_data_range(data_dicom, q_date):
                continue

            yield (0xFF00, _montar_dataset_mwl(reg, cfg, modalidade_resp))

    def iniciar(self, config: dict) -> dict:
        with self._lock:
            self.parar()
            self._config = {**CONFIG_MWL_PADRAO, **(config or {})}
            self._erro = ""

            if not self._config.get("ativo"):
                self._rodando = False
                return self.status()

            if not DICOM_DISPONIVEL:
                self._rodando = False
                self._erro = f"Bibliotecas pydicom/pynetdicom indisponíveis: {DICOM_ERRO_IMPORT}"
                return self.status()

            try:
                ae_title = _limpar_texto_dicom(self._config.get("ae_title") or "UPAMWL", True, 16) or "UPAMWL"
                host = str(self._config.get("host") or "127.0.0.1").strip()
                porta = int(self._config.get("porta") or 4006)

                ae = AE(ae_title=ae_title)
                ae.add_supported_context(Verification)
                ae.add_supported_context(ModalityWorklistInformationFind)

                handlers = [
                    (evt.EVT_C_ECHO, self._handle_echo),
                    (evt.EVT_C_FIND, self._handle_find),
                ]
                self._server = ae.start_server((host, porta), block=False, evt_handlers=handlers)
                self._rodando = True
            except Exception as e:
                self._server = None
                self._rodando = False
                self._erro = str(e)

            return self.status()

    def parar(self) -> None:
        with self._lock:
            if self._server is not None:
                try:
                    self._server.shutdown()
                except Exception:
                    pass
                self._server = None
            self._rodando = False

    def status(self) -> dict:
        with self._lock:
            return {
                "disponivel": DICOM_DISPONIVEL,
                "rodando": self._rodando,
                "erro": self._erro,
                "config": dict(self._config),
                "total_consultas": self._total_consultas,
                "ultima_consulta": self._ultima_consulta,
            }
