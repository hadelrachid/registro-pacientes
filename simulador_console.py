#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Simulador Visual Paralelo de Console DR (Vieworks VXvue) & CR (Agfa CR 15-X)
- Interface Web própria em http://127.0.0.1:8085
- Faz consultas DICOM C-ECHO e C-FIND reais no Mini-RIS (127.0.0.1:4006)
- Escuta DICOM C-ECHO na porta 11112 para responder ao Diagnóstico de Conexão do Admin!
"""

import argparse
import concurrent.futures
import json
import sys
import threading
import time
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
from pynetdicom import AE, evt
from pynetdicom.sop_class import ModalityWorklistInformationFind, Verification

SIM_HTML = BASE_DIR / "simulador" / "index.html"


def _serializar_item_dicom(ds: Dataset) -> dict:
    sps_seq = list(getattr(ds, "ScheduledProcedureStepSequence", []) or [])
    sps = sps_seq[0] if sps_seq else Dataset()
    codigos = []
    descricoes = []
    for etapa in sps_seq:
        desc_e = str(getattr(etapa, "ScheduledProcedureStepDescription", "") or "").strip()
        if desc_e and desc_e not in descricoes:
            descricoes.append(desc_e)
        if getattr(etapa, "ScheduledProtocolCodeSequence", None):
            for c in etapa.ScheduledProtocolCodeSequence:
                codigos.append({
                    "code": str(getattr(c, "CodeValue", "") or ""),
                    "meaning": str(getattr(c, "CodeMeaning", "") or ""),
                })
    return {
        "patient_id": str(getattr(ds, "PatientID", "") or ""),
        "patient_name": str(getattr(ds, "PatientName", "") or ""),
        "birth_date": str(getattr(ds, "PatientBirthDate", "") or ""),
        "sex": str(getattr(ds, "PatientSex", "") or ""),
        "comments": str(getattr(ds, "PatientComments", "") or ""),
        "accession": str(getattr(ds, "AccessionNumber", "") or ""),
        "study_uid": str(getattr(ds, "StudyInstanceUID", "") or ""),
        "referring_physician": str(getattr(ds, "ReferringPhysicianName", "") or ""),
        "operator": str(getattr(ds, "OperatorsName", "") or ""),
        "institution": str(getattr(ds, "InstitutionName", "") or ""),
        "modality": str(getattr(sps, "Modality", "") or ""),
        "station_aet": str(getattr(sps, "ScheduledStationAETitle", "") or ""),
        "station_name": str(getattr(sps, "ScheduledStationName", "") or ""),
        "start_date": str(getattr(sps, "ScheduledProcedureStepStartDate", "") or ""),
        "start_time": str(getattr(sps, "ScheduledProcedureStepStartTime", "") or ""),
        "description": ", ".join(descricoes) if descricoes else str(getattr(sps, "ScheduledProcedureStepDescription", "") or ""),
        "sps_id": str(getattr(sps, "ScheduledProcedureStepID", "") or ""),
        "sps_status": str(getattr(sps, "ScheduledProcedureStepStatus", "") or ""),
        "protocol_codes": codigos,
        "sps_count": len(sps_seq),
    }


def _consultar_mwl(host: str, porta: int, called_aet: str, calling_aet: str, modalidade: str, nome: str = "", pid: str = "") -> dict:
    t0 = time.perf_counter()
    ae = AE(ae_title=calling_aet)
    ae.acse_timeout = 6
    ae.dimse_timeout = 10
    ae.network_timeout = 10
    ae.add_requested_context(Verification)
    ae.add_requested_context(ModalityWorklistInformationFind)

    assoc = ae.associate(host, porta, ae_title=called_aet)
    if not assoc.is_established:
        return {
            "ok": False,
            "erro": f"Não foi possível conectar ao Mini-RIS em {host}:{porta} (AE={called_aet}). Verifique se iniciar.bat está rodando.",
            "ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    try:
        ec = assoc.send_c_echo()
        if not ec or ec.Status != 0x0000:
            return {"ok": False, "erro": f"C-ECHO recusado ({ec}).", "ms": round((time.perf_counter() - t0) * 1000, 1)}

        q = Dataset()
        q.PatientID = pid
        q.PatientName = nome
        q.PatientBirthDate = ""
        q.PatientSex = ""
        q.AccessionNumber = ""
        q.ReferringPhysicianName = ""
        q.OperatorsName = ""
        q.StudyInstanceUID = ""
        sps = Dataset()
        sps.Modality = modalidade
        sps.ScheduledStationAETitle = calling_aet
        sps.ScheduledProcedureStepStartDate = ""
        sps.ScheduledProcedureStepDescription = ""
        sps.ScheduledProcedureStepStatus = ""
        q.ScheduledProcedureStepSequence = Sequence([sps])

        itens = []
        status_final = 0x0000
        for status, ident in assoc.send_c_find(q, ModalityWorklistInformationFind):
            if status is None:
                return {"ok": False, "erro": "C-FIND interrompido sem resposta do servidor.", "ms": round((time.perf_counter() - t0) * 1000, 1)}
            if status.Status in (0xFF00, 0xFF01) and ident is not None:
                itens.append(_serializar_item_dicom(ident))
            else:
                status_final = status.Status

        if status_final != 0x0000:
            return {"ok": False, "erro": f"C-FIND retornou status de erro DICOM: 0x{status_final:04X}", "ms": round((time.perf_counter() - t0) * 1000, 1)}

        return {
            "ok": True,
            "ms": round((time.perf_counter() - t0) * 1000, 1),
            "total": len(itens),
            "itens": itens,
        }
    finally:
        assoc.release()


class SimuladorHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    dicom_listen_port = 11112

    def log_message(self, format, *args):
        pass

    def _json(self, dados: dict, status: int = HTTPStatus.OK):
        raw = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _ler_json(self) -> dict:
        tam = int(self.headers.get("Content-Length", "0") or "0")
        return json.loads(self.rfile.read(tam).decode("utf-8")) if tam > 0 else {}

    def do_GET(self):
        rota = urllib.parse.urlsplit(self.path).path
        if rota in ("/", "/index.html"):
            if not SIM_HTML.is_file():
                self.send_error(HTTPStatus.NOT_FOUND, "simulador/index.html não encontrado")
                return
            raw = SIM_HTML.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if rota == "/api/sim/info":
            self._json({"ok": True, "dicom_listen_port": self.dicom_listen_port})
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        rota = urllib.parse.urlsplit(self.path).path
        try:
            body = self._ler_json()
            host = str(body.get("host") or "127.0.0.1").strip()
            porta = int(body.get("porta") or 4006)
            called_aet = str(body.get("called_aet") or "UPAMWL").strip().upper()
            calling_aet = str(body.get("calling_aet") or "VXVUE").strip().upper()
            raw_mod = body.get("modalidade", "DX")
            modalidade = str("" if raw_mod is None else raw_mod).strip().upper()

            if rota == "/api/sim/worklist":
                nome = str(body.get("nome") or "").strip()
                pid = str(body.get("pid") or "").strip()
                res = _consultar_mwl(host, porta, called_aet, calling_aet, modalidade, nome=nome, pid=pid)
                self._json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_GATEWAY)
                return

            if rota == "/api/sim/estresse":
                n = max(2, min(40, int(body.get("n") or 20)))
                t0 = time.perf_counter()
                tempos = []
                erros = []

                def _w(i):
                    aet_i = "VXVUE" if i % 2 == 0 else "AGFA_CR15"
                    mod_i = "DX" if i % 2 == 0 else "CR"
                    r = _consultar_mwl(host, porta, called_aet, aet_i, mod_i)
                    if not r.get("ok"):
                        raise RuntimeError(r.get("erro"))
                    return r["ms"]

                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    for f in concurrent.futures.as_completed([pool.submit(_w, i) for i in range(n)]):
                        try:
                            tempos.append(f.result())
                        except Exception as e:
                            erros.append(str(e))

                self._json({
                    "ok": len(erros) == 0,
                    "total": n,
                    "sucesso": len(tempos),
                    "falhas": len(erros),
                    "media_ms": round(sum(tempos) / len(tempos), 1) if tempos else 0,
                    "pico_ms": round(max(tempos), 1) if tempos else 0,
                    "duracao_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "primeiro_erro": erros[0] if erros else "",
                })
                return

            self._json({"ok": False, "erro": "Rota não encontrada."}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._json({"ok": False, "erro": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)


def main():
    parser = argparse.ArgumentParser(description="Simulador Visual DR/CR (Vieworks VXvue & Agfa CR 15-X)")
    parser.add_argument("--http-port", type=int, default=8085)
    parser.add_argument("--dicom-port", type=int, default=11112)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    # Sobe SCP C-ECHO paralelo para responder ao Diagnóstico de Conexão do Admin!
    ae_scp = AE(ae_title="VXVUE")
    ae_scp.add_supported_context(Verification)
    dicom_srv = ae_scp.start_server(
        ("127.0.0.1", args.dicom_port),
        block=False,
        evt_handlers=[(evt.EVT_C_ECHO, lambda event: 0x0000)],
    )

    SimuladorHandler.dicom_listen_port = args.dicom_port
    httpd = ThreadingHTTPServer(("127.0.0.1", args.http_port), SimuladorHandler)
    url = f"http://127.0.0.1:{args.http_port}"

    print("=" * 64)
    print("  SIMULADOR VISUAL DE CONSOLE DR (VXvue) & CR (Agfa CR 15-X)")
    print("=" * 64)
    print(f"  Interface Web   : {url}")
    print(f"  Escuta C-ECHO   : 127.0.0.1:{args.dicom_port} (teste no Admin -> Diagnostico!)")
    print("=" * 64)

    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        dicom_srv.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()
