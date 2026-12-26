#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Simulador de Consoles DR (Vieworks VXvue) e CR (Agfa CR 15-X / Agfa NX)
Testa:
  1. DICOM C-ECHO (Verification)
  2. DICOM C-FIND perfil Vieworks VXvue (Modality=DX, StationAET=VXVUE)
  3. DICOM C-FIND perfil Agfa CR 15-X (Modality=CR, StationAET=AGFA_CR15)
  4. Busca parcial com formato DICOM PersonName (ex: *MARIA*^)
  5. Teste de persistência e concorrência (Auto-Refresh simultâneo DR + CR)
"""

import argparse
import concurrent.futures
import sys
import time

from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
from pynetdicom import AE
from pynetdicom.sop_class import ModalityWorklistInformationFind, Verification


def criar_query(modalidade: str, station_aet: str, nome: str = "", data_filtro: str = "") -> Dataset:
    q = Dataset()
    q.PatientID = ""
    q.PatientName = nome
    q.PatientBirthDate = ""
    q.PatientSex = ""
    q.AccessionNumber = ""
    q.ReferringPhysicianName = ""
    q.StudyInstanceUID = ""
    q.RequestedProcedureDescription = ""

    sps = Dataset()
    sps.Modality = modalidade
    sps.ScheduledStationAETitle = station_aet
    sps.ScheduledStationName = ""
    sps.ScheduledProcedureStepStartDate = data_filtro
    sps.ScheduledProcedureStepStartTime = ""
    sps.ScheduledProcedureStepDescription = ""
    sps.ScheduledProcedureStepID = ""
    sps.ScheduledProcedureStepStatus = ""
    q.ScheduledProcedureStepSequence = Sequence([sps])
    return q


def executar_consulta(host: str, porta: int, called_aet: str, calling_aet: str, modalidade: str, nome: str = "") -> tuple:
    t0 = time.perf_counter()
    ae = AE(ae_title=calling_aet)
    ae.acse_timeout = 10
    ae.dimse_timeout = 15
    ae.network_timeout = 15
    ae.add_requested_context(Verification)
    ae.add_requested_context(ModalityWorklistInformationFind)

    assoc = ae.associate(host, porta, ae_title=called_aet)
    if not assoc.is_established:
        raise RuntimeError(f"Falha ao conectar em {host}:{porta} (AE={called_aet})")

    try:
        echo = assoc.send_c_echo()
        if not echo or echo.Status != 0x0000:
            raise RuntimeError(f"C-ECHO falhou: {echo}")

        q = criar_query(modalidade, calling_aet, nome=nome)
        itens = []
        for status, ident in assoc.send_c_find(q, ModalityWorklistInformationFind):
            if status and status.Status in (0xFF00, 0xFF01) and ident is not None:
                itens.append(ident)
        ms = (time.perf_counter() - t0) * 1000.0
        return itens, ms
    finally:
        assoc.release()


def imprimir_tabela(titulo: str, itens: list, ms: float):
    print(f"\n=== {titulo} ({len(itens)} paciente(s) · {ms:.1f} ms) ===")
    if not itens:
        print("  (nenhum paciente pendente encontrado)")
        return
    print(f"  {'ID (FAA)':12s} | {'ACCESSION':13s} | {'MOD':3s} | {'AET':10s} | {'PACIENTE':28s} | EXAMES")
    print("  " + "-" * 100)
    for ds in itens[:10]:
        sps = ds.ScheduledProcedureStepSequence[0]
        print(
            f"  {str(getattr(ds, 'PatientID', ''))[:12]:12s} | "
            f"{str(getattr(ds, 'AccessionNumber', ''))[:13]:13s} | "
            f"{str(getattr(sps, 'Modality', ''))[:3]:3s} | "
            f"{str(getattr(sps, 'ScheduledStationAETitle', ''))[:10]:10s} | "
            f"{str(getattr(ds, 'PatientName', ''))[:28]:28s} | "
            f"{str(getattr(sps, 'ScheduledProcedureStepDescription', ''))}"
        )
    if len(itens) > 10:
        print(f"  ... e mais {len(itens) - 10} paciente(s)")


def main():
    parser = argparse.ArgumentParser(description="Simulador de Console DR (VXvue) e CR (Agfa CR 15-X)")
    parser.add_argument("--host", default="127.0.0.1", help="IP do servidor Mini-RIS (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=4006, help="Porta DICOM MWL (padrão: 4006)")
    parser.add_argument("--ae-title", default="UPAMWL", help="AE Title do Mini-RIS (padrão: UPAMWL)")
    parser.add_argument("--estresse", type=int, default=20, help="Qtd. de conexões simultâneas no teste de persistência (padrão: 20)")
    args = parser.parse_args()

    print("=" * 72)
    print("  SIMULADOR DR (Vieworks VXvue) & CR (Agfa CR 15-X / Agfa NX)")
    print(f"  Destino: {args.host}:{args.port} | Called AE Title: {args.ae_title}")
    print("=" * 72)

    # 1. Vieworks VXvue (DR / DX)
    itens_vx, ms_vx = executar_consulta(args.host, args.port, args.ae_title, "VXVUE", "DX")
    imprimir_tabela("1) Vieworks VXvue (DR — Modality=DX)", itens_vx, ms_vx)
    if itens_vx:
        sps0 = itens_vx[0].ScheduledProcedureStepSequence[0]
        assert str(sps0.Modality) == "DX", "Modalidade esperada: DX"
        assert str(sps0.ScheduledStationAETitle).strip() == "VXVUE", "StationAET deveria ecoar VXVUE"
        assert str(sps0.ScheduledProcedureStepStatus) == "SCHEDULED", "Status deveria ser SCHEDULED"
        print("  [OK] Validação estrita VXvue aprovada (Mod=DX, StationAET=VXVUE, Status=SCHEDULED)")

    # 2. Agfa CR 15-X / Agfa NX (CR)
    itens_agfa, ms_agfa = executar_consulta(args.host, args.port, args.ae_title, "AGFA_CR15", "CR")
    imprimir_tabela("2) Agfa CR 15-X / Agfa NX (Modality=CR)", itens_agfa, ms_agfa)
    if itens_agfa:
        sps0 = itens_agfa[0].ScheduledProcedureStepSequence[0]
        assert str(sps0.Modality) == "CR", "Modalidade esperada: CR"
        assert str(sps0.ScheduledStationAETitle).strip() == "AGFA_CR15", "StationAET deveria ecoar AGFA_CR15"
        assert hasattr(itens_agfa[0], "PatientBirthDate"), "Tag Type 2 PatientBirthDate ausente"
        assert hasattr(itens_agfa[0], "PatientSex"), "Tag Type 2 PatientSex ausente"
        assert hasattr(itens_agfa[0], "RequestedProcedureCodeSequence"), "RequestedProcedureCodeSequence ausente"
        print("  [OK] Validação estrita Agfa NX aprovada (Mod=CR, StationAET=AGFA_CR15, Type 2 tags OK)")

    # 3. Busca parcial PersonName (estilo VXvue/Agfa: PRIMEIRO_NOME^*)
    if itens_vx:
        primeiro_termo = str(itens_vx[0].PatientName).split()[0]
        itens_busca, ms_busca = executar_consulta(
            args.host, args.port, args.ae_title, "VXVUE", "DX", nome=f"{primeiro_termo}^*"
        )
        assert len(itens_busca) >= 1, f"Busca parcial '{primeiro_termo}^*' não retornou resultados!"
        print(f"\n=== 3) Busca parcial PersonName ('{primeiro_termo}^*') -> {len(itens_busca)} resultado(s) em {ms_busca:.1f} ms [OK] ===")

    # 4. Teste de Persistência e Concorrência (Auto-Refresh simultâneo DR + CR)
    n = max(2, args.estresse)
    print(f"\n=== 4) Teste de Persistência & Concorrência ({n} conexões simultâneas DR + CR) ===")
    t_inicio = time.perf_counter()
    tempos = []
    falhas = []

    def _worker(i):
        if i % 2 == 0:
            _, ms = executar_consulta(args.host, args.port, args.ae_title, "VXVUE", "DX")
        else:
            _, ms = executar_consulta(args.host, args.port, args.ae_title, "AGFA_CR15", "CR")
        return ms

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_worker, i) for i in range(n)]
        for f in concurrent.futures.as_completed(futs):
            try:
                tempos.append(f.result())
            except Exception as exc:
                falhas.append(str(exc))

    duracao_total = (time.perf_counter() - t_inicio) * 1000.0
    media_ms = (sum(tempos) / len(tempos)) if tempos else 0.0
    max_ms = max(tempos) if tempos else 0.0
    print(f"  Sucesso : {len(tempos)}/{n} ({(len(tempos)/n*100):.1f}%)")
    print(f"  Latência: média {media_ms:.1f} ms | pico {max_ms:.1f} ms | total {duracao_total:.1f} ms")

    if falhas:
        print("  [FALHAS]:", falhas[:5])
        sys.exit(1)

    print("\n✅ TODOS OS TESTES DE PROTOCOLO E PERSISTÊNCIA FORAM APROVADOS!")


if __name__ == "__main__":
    main()
