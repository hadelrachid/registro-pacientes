#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mini-RIS — Servidor DICOM Modality Worklist (MWL SCP)
Compatível com Vieworks VXvue (DR - DX/DR) e Agfa CR 15-X / Agfa NX (CR).
Suporta C-ECHO (Verification) e C-FIND (Modality Worklist 1.2.840.10008.5.1.4.31).
"""

import collections
import datetime
import re
import socket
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
    "host": "127.0.0.1",        # 127.0.0.1 (somente este PC) ou 0.0.0.0 (Rede Local)
    "porta": 4006,
    "ae_title": "UPAMWL",
    "modalidade": "AUTO",       # AUTO | DX | CR | DR
    "station_aet": "",          # fallback legado quando vazio
    "station_name": "UPA_RADIOLOGIA",
    "instituicao": "UPA 24 H - EUGENIO DE MELO",
    "remover_acentos": True,    # True = ASCII puro (ISO_IR 6 — recomendado p/ CR/DR); False = ISO_IR 100 (Latin-1)
    "apenas_pendentes": True,   # True = envia apenas registros com mwl_status='PENDENTE'
    "sps_por_exame": False,     # False = 1 SPS agrupado; True = 1 SPS por exame
    "modo_restrito": False,     # True = aceita apenas Calling AE / IP dos perfis CR e DR
    "perfil_dr": {
        "ativo": True,
        "modalidade": "DX",
        "calling_aet": "VXVUE",
        "station_aet": "VXVUE",
        "station_name": "DR_VXVUE",
        "ip_permitido": "",
    },
    "perfil_cr": {
        "ativo": True,
        "modalidade": "CR",
        "calling_aet": "AGFA_CR15",
        "station_aet": "AGFA_CR15",
        "station_name": "CR_AGFA15X",
        "ip_permitido": "",
    },
}


def detectar_ip_local() -> str:
    """Retorna o endereço IPv4 da rede local desta máquina (sem enviar tráfego externo)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def _limpar_texto_dicom(texto: str, remover_acentos: bool = False, max_len: int = 64) -> str:
    s = str(texto or "").strip()
    if remover_acentos:
        s = unicodedata.normalize("NFD", s)
        s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
        s = s.encode("ascii", "ignore").decode("ascii")
    else:
        s = s.encode("latin-1", "ignore").decode("latin-1")
    return s[:max_len]


def gerar_codigo_exame_estavel(nome_exame: str) -> str:
    limpo = _limpar_texto_dicom(nome_exame, remover_acentos=True, max_len=32).upper()
    cod = re.sub(r"[^A-Z0-9]+", "_", limpo).strip("_")
    return (cod or "EXAME")[:16]


def _match_dicom_wildcard(valor: str, padrao: str, tratar_pn: bool = False) -> bool:
    """Compara string com wildcard DICOM (* e ?), case-insensitive."""
    p = str(padrao or "").strip()
    if tratar_pn:
        p = re.sub(r"\^+", "*", p).strip("*")
        if p:
            p = f"*{p}*"
    if not p or p == "*" or set(p) <= {"*", "^"}:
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
    """Gera AccessionNumber único e estável baseado no ID autoincremento (não repete ao zerar mês)."""
    d, _ = _iso_para_dicom_data_hora(reg.get("data_hora", ""))
    reg_id = int(reg.get("id") or reg.get("numero") or 0)
    return f"{d[:6]}-{reg_id:05d}"


def _criar_item_codigo(nome_exame: str, mapa_codigos: dict, rem: bool) -> "Dataset":
    chave = str(nome_exame or "").strip().upper()
    cod_estavel = (mapa_codigos or {}).get(chave) or gerar_codigo_exame_estavel(chave)
    code_item = Dataset()
    code_item.CodeValue = _limpar_texto_dicom(cod_estavel, True, 16).upper() or "EXAME"
    code_item.CodingSchemeDesignator = "UPA99"
    code_item.CodeMeaning = _limpar_texto_dicom(nome_exame, rem, 64)
    return code_item


def _montar_dataset_mwl(
    reg: dict,
    cfg: dict,
    modalidade_resp: str,
    station_aet_resp: str,
    station_name_resp: str,
    mapa_codigos: dict = None,
) -> "Dataset":
    rem = bool(cfg.get("remover_acentos", True))
    ds = Dataset()
    ds.SpecificCharacterSet = "ISO_IR 6" if rem else "ISO_IR 100"

    data_dicom, hora_dicom = _iso_para_dicom_data_hora(reg.get("data_hora", ""))
    accession = _gerar_accession(reg)
    reg_id = int(reg.get("id") or 1)

    # Paciente (tags Type 2 sempre presentes; PatientID sempre ASCII estável — usa ID PACS formatado se disponível)
    ds.PatientID = _limpar_texto_dicom(
        reg.get("patient_id_pacs") or reg.get("faa") or str(reg_id),
        True,
        64,
    )
    ds.PatientName = _limpar_texto_dicom(reg.get("nome", ""), rem, 64)
    ds.PatientBirthDate = _formatar_data_nasc_dicom(reg.get("data_nascimento", ""))
    sexo = str(reg.get("sexo", "")).strip().upper()
    ds.PatientSex = sexo if sexo in ("M", "F", "O") else ""
    ds.PatientComments = _limpar_texto_dicom(reg.get("clinica", ""), rem, 64)

    # Estudo / Prescrição
    ds.AccessionNumber = accession
    ds.StudyInstanceUID = f"1.2.826.0.1.3680043.10.5432.{data_dicom}.{reg_id}"
    ds.ReferringPhysicianName = _limpar_texto_dicom(reg.get("medico", ""), rem, 64)
    ds.OperatorsName = _limpar_texto_dicom(reg.get("tecnico", ""), rem, 64)
    ds.InstitutionName = _limpar_texto_dicom(cfg.get("instituicao") or "UPA 24 H - EUGENIO DE MELO", rem, 64)

    exames_lista = [e.strip() for e in re.split(r"[,;]", str(reg.get("exames") or "")) if e.strip()]
    if not exames_lista:
        exames_lista = ["EXAME RADIOLOGICO"]
    exames_str = _limpar_texto_dicom(", ".join(exames_lista), rem, 64)

    ds.RequestedProcedureID = f"RP{reg_id:05d}"
    ds.RequestedProcedureDescription = exames_str
    codigos_todos = [_criar_item_codigo(ex, mapa_codigos, rem) for ex in exames_lista]
    ds.RequestedProcedureCodeSequence = Sequence(codigos_todos)

    # Scheduled Procedure Step Sequence (1 etapa agrupada OU 1 etapa por exame — sem truncamento)
    sps_itens = []
    if bool(cfg.get("sps_por_exame", False)) and len(exames_lista) > 1:
        for idx, ex in enumerate(exames_lista, start=1):
            sps = Dataset()
            sps.Modality = modalidade_resp
            sps.ScheduledStationAETitle = _limpar_texto_dicom(station_aet_resp or "UPAMWL", True, 16)
            sps.ScheduledStationName = _limpar_texto_dicom(station_name_resp or "UPA_RADIOLOGIA", rem, 16)
            sps.ScheduledProcedureStepStartDate = data_dicom
            sps.ScheduledProcedureStepStartTime = hora_dicom
            sps.ScheduledProcedureStepDescription = _limpar_texto_dicom(ex, rem, 64)
            sps.ScheduledProcedureStepID = f"SPS{reg_id:05d}_{idx}"
            sps.ScheduledProcedureStepStatus = "SCHEDULED"
            sps.ScheduledPerformingPhysicianName = ""
            sps.ScheduledProtocolCodeSequence = Sequence([_criar_item_codigo(ex, mapa_codigos, rem)])
            sps_itens.append(sps)
    else:
        sps = Dataset()
        sps.Modality = modalidade_resp
        sps.ScheduledStationAETitle = _limpar_texto_dicom(station_aet_resp or "UPAMWL", True, 16)
        sps.ScheduledStationName = _limpar_texto_dicom(station_name_resp or "UPA_RADIOLOGIA", rem, 16)
        sps.ScheduledProcedureStepStartDate = data_dicom
        sps.ScheduledProcedureStepStartTime = hora_dicom
        sps.ScheduledProcedureStepDescription = exames_str
        sps.ScheduledProcedureStepID = f"SPS{reg_id:05d}"
        sps.ScheduledProcedureStepStatus = "SCHEDULED"
        sps.ScheduledPerformingPhysicianName = ""
        sps.ScheduledProtocolCodeSequence = Sequence(codigos_todos)
        sps_itens.append(sps)

    ds.ScheduledProcedureStepSequence = Sequence(sps_itens)
    return ds


def mesclar_config_mwl(config_salva: dict) -> dict:
    """Faz merge seguro de CONFIG_MWL_PADRAO incluindo sub-dicionários perfil_dr e perfil_cr."""
    base = {
        **CONFIG_MWL_PADRAO,
        "perfil_dr": dict(CONFIG_MWL_PADRAO["perfil_dr"]),
        "perfil_cr": dict(CONFIG_MWL_PADRAO["perfil_cr"]),
    }
    if not isinstance(config_salva, dict):
        return base
    for k, v in config_salva.items():
        if k in ("perfil_dr", "perfil_cr") and isinstance(v, dict):
            base[k] = {**base[k], **v}
        else:
            base[k] = v
    return base


MODALIDADES_VALIDAS = ("DX", "CR", "DR", "CT", "MR", "US", "MG", "RF", "OT")


class MiniRisService:
    """Servidor DICOM Modality Worklist (MWL SCP) genérico e agnóstico a fabricante."""

    def __init__(self, buscar_registros_fn, buscar_codigos_fn=None, buscar_equipamentos_fn=None):
        self._buscar_registros_fn = buscar_registros_fn
        self._buscar_codigos_fn = buscar_codigos_fn
        self._buscar_equipamentos_fn = buscar_equipamentos_fn
        self._lock = threading.RLock()
        self._server = None
        self._config = mesclar_config_mwl({})
        self._erro = ""
        self._rodando = False
        self._total_consultas = 0
        self._total_echos = 0
        self._ultima_consulta = None
        self._log_eventos = collections.deque(maxlen=25)

    def _obter_equipamentos(self, cfg: dict) -> list:
        """
        Retorna lista de equipamentos DICOM ativos.
        Quando buscar_equipamentos_fn está configurada (banco SQLite ativo), NUNCA cai no fallback
        legado perfil_cr/perfil_dr — se estiver vazia ou der erro, retorna [] (fail-closed).
        """
        if callable(self._buscar_equipamentos_fn):
            try:
                lista = self._buscar_equipamentos_fn(incluir_inativos=False)
                return lista if isinstance(lista, list) else []
            except Exception:
                return []
        # Fallback apenas quando instanciado sem banco (testes unitários isolados)
        fallback = []
        for chave, nome_def in (("perfil_cr", "perfil_cr"), ("perfil_dr", "perfil_dr")):
            p = cfg.get(chave) or {}
            if p.get("ativo", True):
                fallback.append({
                    "id": chave,
                    "nome": nome_def,
                    "modalidade": str(p.get("modalidade") or "DX").upper(),
                    "calling_aet": str(p.get("calling_aet") or "").strip().upper(),
                    "station_aet": str(p.get("station_aet") or "").strip().upper(),
                    "station_name": str(p.get("station_name") or "").strip(),
                    "ip_permitido": str(p.get("ip_permitido") or "").strip(),
                    "codificacao": "HERDAR",
                    "sps_modo": "HERDAR",
                    "ativo": True,
                })
        return fallback

    def _registrar_evento(self, tipo: str, calling_aet: str, ip: str, detalhe: str):
        with self._lock:
            self._log_eventos.appendleft({
                "hora": datetime.datetime.now().strftime("%H:%M:%S"),
                "tipo": tipo,
                "calling_aet": calling_aet,
                "ip": ip,
                "detalhe": detalhe,
            })

    def _identificar_perfil(self, cfg: dict, calling_aet: str, ip: str, q_station_aet: str, q_mod: str) -> tuple:
        """
        Identifica qual equipamento DICOM cadastrado está consultando o Mini-RIS.
        - Em modo_restrito=True: exige Calling AE Title autorizado E (se configurado) IP autorizado.
          NUNCA autoriza usando ScheduledStationAETitle informado na query.
        - Em modo_restrito=False: aceita Calling AE, IP ou fallback por modalidade explícita.
        """
        c_aet = str(calling_aet or "").strip().upper()
        q_m = str(q_mod or "").strip().upper()
        restrito = bool(cfg.get("modo_restrito", False))
        equipamentos = self._obter_equipamentos(cfg)

        for eq in equipamentos:
            if not eq.get("ativo", True):
                continue
            p_ip = str(eq.get("ip_permitido") or "").strip()
            p_caet = str(eq.get("calling_aet") or "").strip().upper()
            label = str(eq.get("nome") or eq.get("calling_aet") or "equipamento")

            if restrito:
                if p_caet and c_aet == p_caet and p_ip and ip and ip == p_ip:
                    return label, eq
            else:
                if p_caet and c_aet == p_caet and (not p_ip or not ip or ip == p_ip):
                    return label, eq
                if p_ip and ip == p_ip:
                    return label, eq

        # Fallback por modalidade explícita apenas fora do modo restrito
        if not restrito and q_m in MODALIDADES_VALIDAS:
            for eq in equipamentos:
                if eq.get("ativo", True) and str(eq.get("modalidade") or "").upper() == q_m:
                    return str(eq.get("nome") or eq.get("calling_aet") or q_m), eq

        return None, None

    def _info_requestor(self, event) -> tuple:
        try:
            req = event.assoc.requestor
            aet = str(req.ae_title or "").strip()
            ip = str(req.address or "").strip()
            return aet, ip
        except Exception:
            return "DESCONHECIDO", ""

    def _handle_echo(self, event):
        calling_aet, ip = self._info_requestor(event)
        with self._lock:
            self._total_echos += 1
        self._registrar_evento("C-ECHO", calling_aet, ip, "OK (0x0000)")
        return 0x0000

    def _handle_find(self, event):
        ds_q = event.identifier
        calling_aet, ip = self._info_requestor(event)
        with self._lock:
            cfg = mesclar_config_mwl(self._config)
            self._total_consultas += 1
            self._ultima_consulta = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

        q_pid = str(getattr(ds_q, "PatientID", "") or "").strip()
        q_name = str(getattr(ds_q, "PatientName", "") or "").strip()
        q_acc = str(getattr(ds_q, "AccessionNumber", "") or "").strip()

        # Suporta 1 ou múltiplas entradas em ScheduledProcedureStepSequence na query
        q_mod = ""
        q_date = ""
        q_station_aet = ""
        q_station_name = ""
        if hasattr(ds_q, "ScheduledProcedureStepSequence") and ds_q.ScheduledProcedureStepSequence:
            for sps_q in ds_q.ScheduledProcedureStepSequence:
                if not q_mod:
                    q_mod = str(getattr(sps_q, "Modality", "") or "").strip().upper()
                if not q_date:
                    q_date = str(getattr(sps_q, "ScheduledProcedureStepStartDate", "") or "").strip()
                if not q_station_aet:
                    q_station_aet = str(getattr(sps_q, "ScheduledStationAETitle", "") or "").strip()
                if not q_station_name:
                    q_station_name = str(getattr(sps_q, "ScheduledStationName", "") or "").strip()

        # Identifica equipamento DICOM cadastrado (qualquer modalidade/fabricante)
        perfil_nome, perfil = self._identificar_perfil(cfg, calling_aet, ip, q_station_aet, q_mod)

        if not perfil and bool(cfg.get("modo_restrito", False)):
            self._registrar_evento(
                "C-FIND",
                calling_aet,
                ip,
                "BLOQUEADO (modo restrito: Calling AE/IP não autorizado nos equipamentos cadastrados)",
            )
            return

        cfg_efetiva = dict(cfg)
        if perfil:
            p_ip = str(perfil.get("ip_permitido") or "").strip()
            if p_ip and ip and ip != p_ip:
                self._registrar_evento("C-FIND", calling_aet, ip, f"IP bloqueado para {perfil_nome} (esperado {p_ip})")
                return

            mod_perfil = str(perfil.get("modalidade") or "DX").upper()
            if q_mod and q_mod != "*" and q_mod != mod_perfil:
                self._registrar_evento("C-FIND", calling_aet, ip, f"Mod={q_mod} != {mod_perfil} ({perfil_nome})")
                return
            modalidade_resp = mod_perfil

            p_saet = str(perfil.get("station_aet") or "").strip().upper()
            if p_saet and q_station_aet and q_station_aet != "*" and q_station_aet.upper() != p_saet:
                self._registrar_evento("C-FIND", calling_aet, ip, f"StationAET={q_station_aet} != {p_saet}")
                return
            station_aet_resp = p_saet or (q_station_aet if q_station_aet and q_station_aet != "*" else calling_aet)

            p_sname = str(perfil.get("station_name") or cfg.get("station_name") or "UPA_RADIOLOGIA").strip()
            if q_station_name and q_station_name != "*" and not _match_dicom_wildcard(p_sname, q_station_name):
                self._registrar_evento("C-FIND", calling_aet, ip, f"StationName={q_station_name} != {p_sname}")
                return
            station_name_resp = p_sname

            # Overrides individuais por equipamento (codificação e SPS)
            cod_eq = str(perfil.get("codificacao") or "HERDAR").upper()
            if cod_eq == "ASCII":
                cfg_efetiva["remover_acentos"] = True
            elif cod_eq == "ISO_IR_100":
                cfg_efetiva["remover_acentos"] = False

            sps_eq = str(perfil.get("sps_modo") or "HERDAR").upper()
            if sps_eq == "INDIVIDUAL":
                cfg_efetiva["sps_por_exame"] = True
            elif sps_eq == "AGRUPADO":
                cfg_efetiva["sps_por_exame"] = False
        else:
            # Fallback genérico quando não casou com equipamento cadastrado (apenas fora do modo restrito)
            cfg_mod = str(cfg.get("modalidade") or "AUTO").upper()
            if cfg_mod == "AUTO":
                if q_mod in MODALIDADES_VALIDAS:
                    modalidade_resp = q_mod
                else:
                    self._registrar_evento(
                        "C-FIND",
                        calling_aet,
                        ip,
                        "Cliente não identificado sem Modality — cadastre o Calling AE nos equipamentos DICOM",
                    )
                    return
            else:
                if q_mod and q_mod != "*" and q_mod != cfg_mod:
                    self._registrar_evento("C-FIND", calling_aet, ip, f"Mod={q_mod} ignorada (cfg={cfg_mod})")
                    return
                modalidade_resp = cfg_mod

            cfg_saet = str(cfg.get("station_aet") or "").strip().upper()
            if cfg_saet and q_station_aet and q_station_aet != "*" and q_station_aet.upper() != cfg_saet:
                self._registrar_evento("C-FIND", calling_aet, ip, f"StationAET={q_station_aet} != {cfg_saet}")
                return
            station_aet_resp = cfg_saet or (q_station_aet if q_station_aet and q_station_aet != "*" else (calling_aet or cfg.get("ae_title") or "UPAMWL"))

            cfg_sname = str(cfg.get("station_name") or "UPA_RADIOLOGIA").strip()
            if q_station_name and q_station_name != "*" and not _match_dicom_wildcard(cfg_sname, q_station_name):
                self._registrar_evento("C-FIND", calling_aet, ip, f"StationName={q_station_name} != {cfg_sname}")
                return
            station_name_resp = cfg_sname

        registros = self._buscar_registros_fn(apenas_pendentes=bool(cfg.get("apenas_pendentes", True)))
        mapa_codigos = self._buscar_codigos_fn() if callable(self._buscar_codigos_fn) else {}
        enviados = 0

        for reg in registros:
            if event.is_cancelled:
                self._registrar_evento("C-FIND", calling_aet, ip, f"Cancelado após {enviados} item(ns)")
                yield (0xFE00, None)
                return

            data_dicom, _ = _iso_para_dicom_data_hora(reg.get("data_hora", ""))
            accession = _gerar_accession(reg)
            pid_pacs = str(reg.get("patient_id_pacs") or reg.get("faa") or reg.get("id") or "")
            pid_faa = str(reg.get("faa") or reg.get("id") or "")
            nome = str(reg.get("nome") or "")

            if not (_match_dicom_wildcard(pid_pacs, q_pid) or _match_dicom_wildcard(pid_faa, q_pid)):
                continue
            if not _match_dicom_wildcard(nome, q_name, tratar_pn=True):
                continue
            if not _match_dicom_wildcard(accession, q_acc):
                continue
            if not _match_data_range(data_dicom, q_date):
                continue

            enviados += 1
            yield (
                0xFF00,
                _montar_dataset_mwl(reg, cfg_efetiva, modalidade_resp, station_aet_resp, station_name_resp, mapa_codigos),
            )

        tag_perfil = perfil_nome or "generico"
        self._registrar_evento(
            "C-FIND",
            calling_aet,
            ip,
            f"[{tag_perfil}] Mod={modalidade_resp} · {enviados} paciente(s) enviado(s)",
        )

    def iniciar(self, config: dict) -> dict:
        with self._lock:
            self.parar()
            self._config = mesclar_config_mwl(config)
            self._erro = ""

            if not self._config.get("ativo"):
                self._rodando = False
                return self.status()

            if not DICOM_DISPONIVEL:
                self._rodando = False
                self._erro = (
                    f"Bibliotecas pydicom/pynetdicom indisponíveis ({DICOM_ERRO_IMPORT}). "
                    "Execute instalar.bat para baixar automaticamente o ambiente portátil DICOM."
                )
                return self.status()

            try:
                ae_title = _limpar_texto_dicom(self._config.get("ae_title") or "UPAMWL", True, 16) or "UPAMWL"
                host = str(self._config.get("host") or "127.0.0.1").strip()
                porta = int(self._config.get("porta") or 4006)

                ae = AE(ae_title=ae_title)
                ae.maximum_associations = 20
                ae.acse_timeout = 15
                ae.dimse_timeout = 30
                ae.network_timeout = 30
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
                "ip_local": detectar_ip_local(),
                "config": mesclar_config_mwl(self._config),
                "total_consultas": self._total_consultas,
                "total_echos": self._total_echos,
                "ultima_consulta": self._ultima_consulta,
                "eventos": list(self._log_eventos),
            }
