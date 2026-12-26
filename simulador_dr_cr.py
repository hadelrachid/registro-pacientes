#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Simulador de Consoles DR (Vieworks VXvue) e CR (Agfa CR 15-X / Agfa NX)
Testa com validações estritas (falha se vier vazio ou fora do padrão):
  1. DICOM C-ECHO (Verification)
  2. Vieworks VXvue (Modality=DX, Calling/StationAET=VXVUE, StationName=DR_VXVUE)
  3. Agfa CR 15-X / Agfa NX (Modality=CR e consulta sem Modality -> deve retornar CR!)
  4. Filtro AND de ScheduledStationName (estação inexistente -> 0 resultados)
  5. Busca parcial com formato DICOM PersonName (ex: MARIA^*)
  6. Teste de persistência e concorrência (20 conexões simultâneas DR + CR)
"""

import argparse
import concurrent.futures
import sys
import time

from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
from pynetdicom import AE
from pynetdicom.sop_class import ModalityWorklistInformationFind, Verification


def criar_query(
    modalidade: str,
    station_aet: str,
    nome: str = "",
    data_filtro: str = "",
    station_name: str = "",
) -> Dataset:
    q = Dataset()
    q.PatientID = ""
    q.PatientName = nome
    q.PatientBirthDate = ""
    q.PatientSex = ""
    q.AccessionNumber = ""
    q.ReferringPhysicianName = ""
    q.OperatorsName = ""
    q.StudyInstanceUID = ""
    q.RequestedProcedureDescription = ""

    sps = Dataset()
    sps.Modality = modalidade
    sps.ScheduledStationAETitle = station_aet
    sps.ScheduledStationName = station_name
    sps.ScheduledProcedureStepStartDate = data_filtro
    sps.ScheduledProcedureStepStartTime = ""
    sps.ScheduledProcedureStepDescription = ""
    sps.ScheduledProcedureStepID = ""
    sps.ScheduledProcedureStepStatus = ""
    sps.ScheduledPerformingPhysicianName = ""
    q.ScheduledProcedureStepSequence = Sequence([sps])
    return q


def executar_consulta(
    host: str,
    porta: int,
    called_aet: str,
    calling_aet: str,
    modalidade: str,
    nome: str = "",
    station_name: str = "",
) -> tuple:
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

        q = criar_query(modalidade, calling_aet, nome=nome, station_name=station_name)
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
    for ds in itens[:8]:
        sps = ds.ScheduledProcedureStepSequence[0]
        print(
            f"  {str(getattr(ds, 'PatientID', ''))[:12]:12s} | "
            f"{str(getattr(ds, 'AccessionNumber', ''))[:13]:13s} | "
            f"{str(getattr(sps, 'Modality', ''))[:3]:3s} | "
            f"{str(getattr(sps, 'ScheduledStationAETitle', ''))[:10]:10s} | "
            f"{str(getattr(ds, 'PatientName', ''))[:28]:28s} | "
            f"{str(getattr(sps, 'ScheduledProcedureStepDescription', ''))}"
        )
    if len(itens) > 8:
        print(f"  ... e mais {len(itens) - 8} paciente(s)")


def main():
    parser = argparse.ArgumentParser(description="Simulador de Console DR (VXvue) e CR (Agfa CR 15-X)")
    parser.add_argument("--host", default="127.0.0.1", help="IP do servidor Mini-RIS (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=4006, help="Porta DICOM MWL (padrão: 4006)")
    parser.add_argument("--ae-title", default="UPAMWL", help="AE Title do Mini-RIS (padrão: UPAMWL)")
    parser.add_argument("--estresse", type=int, default=20, help="Qtd. de conexões simultâneas no teste de persistência")
    args = parser.parse_args()

    print("=" * 72)
    print("  SIMULADOR DR (Vieworks VXvue) & CR (Agfa CR 15-X / Agfa NX)")
    print(f"  Destino: {args.host}:{args.port} | Called AE Title: {args.ae_title}")
    print("=" * 72)

    # 1. Vieworks VXvue (DR / DX) — falha se não houver pacientes!
    itens_vx, ms_vx = executar_consulta(args.host, args.port, args.ae_title, "VXVUE", "DX", station_name="DR_VXVUE")
    imprimir_tabela("1) Vieworks VXvue (DR — Modality=DX)", itens_vx, ms_vx)
    assert len(itens_vx) >= 1, "ERRO: Worklist VXvue retornou 0 pacientes! Cadastre ao menos 1 paciente pendente."
    sps_vx = itens_vx[0].ScheduledProcedureStepSequence[0]
    assert str(sps_vx.Modality) == "DX"
    assert str(sps_vx.ScheduledStationAETitle).strip() == "VXVUE"
    assert str(sps_vx.ScheduledStationName).strip() == "DR_VXVUE"
    assert str(sps_vx.ScheduledProcedureStepStatus) == "SCHEDULED"
    assert str(getattr(sps_vx, "ScheduledPerformingPhysicianName", "")) == "", "Técnico não deve ir em PerformingPhysicianName!"
    assert str(getattr(itens_vx[0], "OperatorsName", "")) != "", "OperatorsName (técnico) ausente!"
    print("  [OK] Validação estrita VXvue aprovada (DX, VXVUE, DR_VXVUE, SCHEDULED, OperatorsName)")

    # 2. Agfa CR 15-X / Agfa NX (CR) — inclusive consultando SEM Modality ('')!
    itens_agfa, ms_agfa = executar_consulta(args.host, args.port, args.ae_title, "AGFA_CR15", "")
    imprimir_tabela("2) Agfa CR 15-X / NX (consulta sem Modality -> perfil CR)", itens_agfa, ms_agfa)
    assert len(itens_agfa) >= 1, "ERRO: Worklist Agfa CR retornou 0 pacientes!"
    sps_cr = itens_agfa[0].ScheduledProcedureStepSequence[0]
    assert str(sps_cr.Modality) == "CR", f"Perfil CR deveria responder CR mesmo sem Modality, veio {sps_cr.Modality}"
    assert str(sps_cr.ScheduledStationAETitle).strip() == "AGFA_CR15"
    assert hasattr(itens_agfa[0], "PatientBirthDate") and hasattr(itens_agfa[0], "PatientSex")
    assert hasattr(itens_agfa[0], "RequestedProcedureCodeSequence")
    print("  [OK] Validação estrita Agfa CR 15-X aprovada (perfil CR sem Modality -> CR, Type 2 tags OK)")

    # 3. Filtro AND de StationName inexistente -> deve retornar 0
    itens_zero, ms_zero = executar_consulta(args.host, args.port, args.ae_title, "VXVUE", "DX", station_name="SALA_INEXISTENTE")
    assert len(itens_zero) == 0, f"Esperava 0 para StationName inexistente, veio {len(itens_zero)}"
    print(f"\n=== 3) Filtro AND StationName inexistente -> 0 resultados em {ms_zero:.1f} ms [OK] ===")

    # 4. Busca parcial PersonName (estilo VXvue/Agfa: PRIMEIRO_NOME^*)
    primeiro_termo = str(itens_vx[0].PatientName).split()[0]
    itens_busca, ms_busca = executar_consulta(
        args.host, args.port, args.ae_title, "VXVUE", "DX", nome=f"{primeiro_termo}^*"
    )
    assert len(itens_busca) >= 1, f"Busca parcial '{primeiro_termo}^*' não retornou resultados!"
    print(f"\n=== 4) Busca parcial PersonName ('{primeiro_termo}^*') -> {len(itens_busca)} resultado(s) em {ms_busca:.1f} ms [OK] ===")

    # 5. Teste de Persistência e Concorrência (Auto-Refresh simultâneo DR + CR)
    n = max(2, args.estresse)
    print(f"\n=== 5) Teste de Persistência & Concorrência ({n} conexões simultâneas DR + CR) ===")
    t_inicio = time.perf_counter()
    tempos = []
    falhas = []

    def _worker(i):
        if i % 2 == 0:
            res, ms = executar_consulta(args.host, args.port, args.ae_title, "VXVUE", "DX")
        else:
            res, ms = executar_consulta(args.host, args.port, args.ae_title, "AGFA_CR15", "CR")
        assert len(res) >= 1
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

    print("\n✅ TODOS OS TESTES ESTRITOS DE PROTOCOLO E PERSISTÊNCIA FORAM APROVADOS!")


if __name__ == "__main__":
    main()
