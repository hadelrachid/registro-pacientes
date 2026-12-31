#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gerador de relatórios .xlsx formatados para impressão (Excel e LibreOffice Calc).
100% biblioteca padrão Python (zipfile + OpenXML), zero dependências externas.
"""

import datetime
import io
import re
import zipfile
from xml.sax.saxutils import escape

NOMES_MESES = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]
DIAS_SEMANA_PY = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
DIAS_SEMANA_ORDEM = [6, 0, 1, 2, 3, 4, 5]  # Domingo (6) a Sábado (5) no weekday() do Python
DIAS_SEMANA_CURTOS_PY = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _limpar_xml(texto) -> str:
    return escape(_CTRL_RE.sub("", str(texto if texto is not None else "")))


def _col_letra(idx_0: int) -> str:
    n = idx_0 + 1
    res = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _nome_aba_seguro(nome: str) -> str:
    limpo = re.sub(r"[:\\/?*\[\]]", " ", nome).strip()
    return limpo[:31] or "Planilha"


def _separar_exames(str_exames: str) -> list:
    itens = [s.strip() for s in re.split(r"[,;]", str(str_exames or "")) if s.strip()]
    return itens if itens else ["(sem exame)"]


# ============================================================================
# ESTILOS OPENXML (styles.xml)
# ============================================================================
# Índice dos cellXfs:
#  0: padrão
#  1: título principal (branco negrito 14pt, fundo azul escuro #16233A)
#  2: rótulo de resumo (negrito 10pt, fundo #F0F3F7, borda)
#  3: valor de resumo (10pt, fundo branco, borda, alinhado à esquerda)
#  4: cabeçalho de tabela (branco negrito 10pt, fundo #16233A, borda dourada inferior, centralizado)
#  5: dado esquerda (fundo branco, borda cinza)
#  6: dado centralizado (fundo branco, borda cinza)
#  7: dado esquerda zebra (fundo #F7F9FC, borda cinza)
#  8: dado centralizado zebra (fundo #F7F9FC, borda cinza)
#  9: total esquerda (negrito, fundo dourado suave #FFF8E1, borda)
# 10: total centralizado (negrito, fundo dourado suave #FFF8E1, borda)

STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="4">
    <font><sz val="10"/><color rgb="FF1F2328"/><name val="Calibri"/></font>
    <font><b/><sz val="14"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF16233A"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
  </fonts>
  <fills count="6">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF16233A"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF0F3F7"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF7F9FC"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFF8E1"/><bgColor indexed="64"/></patternFill></fill>
  </fills>
  <borders count="3">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFD0D5DD"/></left>
      <right style="thin"><color rgb="FFD0D5DD"/></right>
      <top style="thin"><color rgb="FFD0D5DD"/></top>
      <bottom style="thin"><color rgb="FFD0D5DD"/></bottom>
      <diagonal/>
    </border>
    <border>
      <left style="thin"><color rgb="FF16233A"/></left>
      <right style="thin"><color rgb="FF16233A"/></right>
      <top style="thin"><color rgb="FF16233A"/></top>
      <bottom style="medium"><color rgb="FFC9A227"/></bottom>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="11">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="2" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center"/>
    </xf>
    <xf numFmtId="0" fontId="2" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center" wrapText="1"/>
    </xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center" wrapText="1"/>
    </xf>
    <xf numFmtId="0" fontId="3" fillId="2" borderId="2" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="center" vertical="center" wrapText="1"/>
    </xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center" wrapText="1"/>
    </xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="center" vertical="center" wrapText="1"/>
    </xf>
    <xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center" wrapText="1"/>
    </xf>
    <xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="center" vertical="center" wrapText="1"/>
    </xf>
    <xf numFmtId="0" fontId="2" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="left" vertical="center"/>
    </xf>
    <xf numFmtId="0" fontId="2" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment horizontal="center" vertical="center"/>
    </xf>
  </cellXfs>
</styleSheet>
"""


def _xml_celula(ref: str, valor, estilo: int) -> str:
    if isinstance(valor, bool):
        valor = "Sim" if valor else "Não"
    if isinstance(valor, (int, float)):
        return f'<c r="{ref}" s="{estilo}"><v>{valor}</v></c>'
    texto = _limpar_xml(valor)
    return f'<c r="{ref}" t="inlineStr" s="{estilo}"><is><t xml:space="preserve">{texto}</t></is></c>'


def _construir_sheet_xml(
    linhas: list,
    larguras: list,
    orientacao: str = "portrait",
    congelar_linha: int = 0,
    merges: list = None,
    alturas: dict = None,
    cabecalho_impressao: str = "UPA 24 H - Eugênio de Melo · Prefeitura de São José dos Campos/SP",
) -> str:
    """
    linhas: lista de linhas; cada linha é lista de tuplas (valor, estilo_idx).
    orientacao: 'portrait' ou 'landscape'.
    """
    merges = merges or []
    alturas = alturas or {}

    cols_xml = "".join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(larguras, start=1)
    )

    pane_xml = ""
    if congelar_linha > 0:
        pane_xml = (
            f'<pane ySplit="{congelar_linha}" topLeftCell="A{congelar_linha + 1}" '
            f'activePane="bottomLeft" state="frozen"/>'
        )

    rows_parts = []
    for r_idx, linha in enumerate(linhas, start=1):
        ht = alturas.get(r_idx)
        ht_attr = f' ht="{ht}" customHeight="1"' if ht else ""
        cels = "".join(
            _xml_celula(f"{_col_letra(c_idx)}{r_idx}", val, sty)
            for c_idx, (val, sty) in enumerate(linha)
        )
        rows_parts.append(f'<row r="{r_idx}"{ht_attr}>{cels}</row>')

    merge_xml = ""
    if merges:
        m_tags = "".join(f'<mergeCell ref="{m}"/>' for m in merges)
        merge_xml = f'<mergeCells count="{len(merges)}">{m_tags}</mergeCells>'

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>'
        f'<sheetViews><sheetView tabSelected="0" workbookViewId="0">{pane_xml}</sheetView></sheetViews>'
        '<sheetFormatPr defaultRowHeight="19"/>'
        f"<cols>{cols_xml}</cols>"
        f'<sheetData>{"".join(rows_parts)}</sheetData>'
        f"{merge_xml}"
        '<pageMargins left="0.35" right="0.35" top="0.55" bottom="0.55" header="0.25" footer="0.25"/>'
        f'<pageSetup paperSize="9" orientation="{orientacao}" fitToWidth="1" fitToHeight="0"/>'
        '<headerFooter>'
        f'<oddHeader>&amp;L{_limpar_xml(cabecalho_impressao)}&amp;R&amp;A</oddHeader>'
        '<oddFooter>&amp;LGerado em &amp;D &amp;T&amp;RPágina &amp;P de &amp;N</oddFooter>'
        '</headerFooter>'
        "</worksheet>"
    )


def _montar_aba_agrupamento(titulo_col: str, mapa: dict) -> tuple:
    linhas = [[(titulo_col, 4), ("Qtd. Exames", 4), ("Total Incidências", 4)]]
    alturas = {1: 24}
    total_qtd = 0
    total_inc = 0
    for idx, chave in enumerate(sorted(mapa.keys(), key=lambda x: (-mapa[x]["qtd"], x.lower()))):
        qtd = mapa[chave]["qtd"]
        inc = mapa[chave]["incid"]
        total_qtd += qtd
        total_inc += inc
        zebra = idx % 2 == 1
        linhas.append([
            (chave, 7 if zebra else 5),
            (qtd, 8 if zebra else 6),
            (inc, 8 if zebra else 6),
        ])
        alturas[idx + 2] = 20

    linhas.append([("TOTAL", 9), (total_qtd, 10), (total_inc, 10)])
    alturas[len(linhas)] = 22

    max_nome = max([len(titulo_col)] + [len(k) for k in mapa.keys()])
    larguras = [min(42, max(24, max_nome + 4)), 16, 18]
    xml = _construir_sheet_xml(
        linhas=linhas,
        larguras=larguras,
        orientacao="portrait",
        congelar_linha=1,
        alturas=alturas,
    )
    return xml, True  # True = repetir linha 1 na impressão


def _parse_data_br_py(data_str: str):
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})", str(data_str or "").strip())
    if not m:
        return None
    try:
        dt = datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        return dt
    except ValueError:
        return None


def _classificar_clinica_py(nome: str) -> str:
    s = str(nome or "").strip().lower()
    if "adulto" in s:
        return "adulto"
    if "pediatr" in s:
        return "pediatria"
    return "outras"


def _montar_aba_dia_semana(registros: list) -> tuple:
    buckets = {
        wd: {"atend": 0, "adulto": 0, "pediatria": 0, "outras": 0, "exames": 0, "incid": 0}
        for wd in DIAS_SEMANA_ORDEM
    }
    tot = {"atend": 0, "adulto": 0, "pediatria": 0, "outras": 0, "exames": 0, "incid": 0}

    for r in registros:
        dt = _parse_data_br_py(r.get("data", ""))
        if not dt:
            continue
        wd = dt.weekday()
        cli_tipo = _classificar_clinica_py(r.get("clinica", ""))
        qtd_ex = len(_separar_exames(r.get("exames", "")))
        inc = int(r.get("incidencias") or 0)
        for alvo in (buckets[wd], tot):
            alvo["atend"] += 1
            alvo[cli_tipo] += 1
            alvo["exames"] += qtd_ex
            alvo["incid"] += inc

    cab = [
        ("Dia da Semana", 4), ("Atendimentos", 4), ("Adulto", 4), ("Pediatria", 4),
        ("Outras", 4), ("Exames", 4), ("Incidências", 4), ("%", 4),
    ]
    linhas = [cab]
    alturas = {1: 24}

    for idx, wd in enumerate(DIAS_SEMANA_ORDEM):
        b = buckets[wd]
        zebra = idx % 2 == 1
        s_esq = 7 if zebra else 5
        s_cen = 8 if zebra else 6
        pct = f"{(b['atend'] / tot['atend'] * 100):.1f}%" if tot["atend"] else "0.0%"
        linhas.append([
            (DIAS_SEMANA_PY[wd], s_esq), (b["atend"], s_cen), (b["adulto"], s_cen),
            (b["pediatria"], s_cen), (b["outras"], s_cen), (b["exames"], s_cen),
            (b["incid"], s_cen), (pct, s_cen),
        ])
        alturas[idx + 2] = 20

    linhas.append([
        ("TOTAL DO PERÍODO", 9), (tot["atend"], 10), (tot["adulto"], 10),
        (tot["pediatria"], 10), (tot["outras"], 10), (tot["exames"], 10),
        (tot["incid"], 10), ("100.0%" if tot["atend"] else "0.0%", 10),
    ])
    alturas[len(linhas)] = 22

    xml = _construir_sheet_xml(
        linhas=linhas,
        larguras=[20, 14, 12, 12, 11, 12, 13, 10],
        orientacao="portrait",
        congelar_linha=1,
        alturas=alturas,
    )
    return xml, True


def _montar_aba_rendimento_diario(registros: list) -> tuple:
    por_data = {}
    tot_tec = {}
    tot_atend = tot_ad = tot_ped = tot_ex = tot_inc = 0

    for r in registros:
        dt = _parse_data_br_py(r.get("data", ""))
        if not dt:
            continue
        chave = dt.isoformat()
        t = str(r.get("tecnico") or "").strip() or "(sem técnico)"
        cli_tipo = _classificar_clinica_py(r.get("clinica", ""))
        qtd_ex = len(_separar_exames(r.get("exames", "")))
        inc = int(r.get("incidencias") or 0)

        if chave not in por_data:
            por_data[chave] = {
                "label": f"{dt.strftime('%d/%m/%Y')} ({DIAS_SEMANA_CURTOS_PY[dt.weekday()]})",
                "adulto": 0, "pediatria": 0, "atend": 0, "exames": 0, "incid": 0, "tec": {},
            }
        pd = por_data[chave]
        pd["atend"] += 1
        pd["exames"] += qtd_ex
        pd["incid"] += inc
        if cli_tipo == "adulto":
            pd["adulto"] += 1
            tot_ad += 1
        elif cli_tipo == "pediatria":
            pd["pediatria"] += 1
            tot_ped += 1
        pd["tec"][t] = pd["tec"].get(t, 0) + 1
        tot_tec[t] = tot_tec.get(t, 0) + 1
        tot_atend += 1
        tot_ex += qtd_ex
        tot_inc += inc

    tecnicos_ord = sorted(tot_tec.keys(), key=lambda x: (-tot_tec[x], x.lower()))
    cab = [("Data / Dia", 4), ("Adulto", 4), ("Pediatria", 4)] + [(t, 4) for t in tecnicos_ord] + [
        ("Total Pac.", 4), ("Exames", 4), ("Incid.", 4),
    ]
    linhas = [cab]
    alturas = {1: 24}

    for idx, chave in enumerate(sorted(por_data.keys())):
        pd = por_data[chave]
        zebra = idx % 2 == 1
        s_esq = 7 if zebra else 5
        s_cen = 8 if zebra else 6
        row = [(pd["label"], s_esq), (pd["adulto"], s_cen), (pd["pediatria"], s_cen)]
        for t in tecnicos_ord:
            row.append((pd["tec"].get(t, 0), s_cen))
        row.extend([(pd["atend"], s_cen), (pd["exames"], s_cen), (pd["incid"], s_cen)])
        linhas.append(row)
        alturas[idx + 2] = 20

    row_tot = [("FECHAMENTO DO MÊS (TOTAL)", 9), (tot_ad, 10), (tot_ped, 10)]
    for t in tecnicos_ord:
        row_tot.append((tot_tec.get(t, 0), 10))
    row_tot.extend([(tot_atend, 10), (tot_ex, 10), (tot_inc, 10)])
    linhas.append(row_tot)
    alturas[len(linhas)] = 22

    larguras = [20, 10, 11] + [min(18, max(12, len(t) + 3)) for t in tecnicos_ord] + [12, 10, 10]
    xml = _construir_sheet_xml(
        linhas=linhas,
        larguras=larguras,
        orientacao="landscape",
        congelar_linha=1,
        alturas=alturas,
    )
    return xml, True


def _montar_aba_matriz_tecnico_exame(registros: list) -> tuple:
    """Monta matriz cruzada: linhas = Técnicos, colunas = Tipos de Exame + Totais."""
    tecnicos_set = set()
    exames_set = set()
    contagem = {}  # (tecnico, exame) -> qtd
    tot_tec_exames = {}
    tot_tec_incid = {}
    tot_exame = {}
    total_geral_exames = 0
    total_geral_incid = 0

    for r in registros:
        t = str(r.get("tecnico") or "").strip() or "(sem técnico)"
        lista_ex = _separar_exames(r.get("exames", ""))
        inc = int(r.get("incidencias") or 0)
        tecnicos_set.add(t)
        tot_tec_incid[t] = tot_tec_incid.get(t, 0) + inc
        total_geral_incid += inc
        for ex in lista_ex:
            exames_set.add(ex)
            contagem[(t, ex)] = contagem.get((t, ex), 0) + 1
            tot_tec_exames[t] = tot_tec_exames.get(t, 0) + 1
            tot_exame[ex] = tot_exame.get(ex, 0) + 1
            total_geral_exames += 1

    exames_ord = sorted(exames_set, key=lambda e: (-tot_exame.get(e, 0), e.lower()))
    tecnicos_ord = sorted(tecnicos_set, key=lambda t: (-tot_tec_exames.get(t, 0), t.lower()))

    cab = [("Técnico", 4)] + [(ex, 4) for ex in exames_ord] + [("Total Exames", 4), ("Incidências", 4), ("% Exames", 4)]
    linhas = [cab]
    alturas = {1: 26}

    for idx, t in enumerate(tecnicos_ord):
        zebra = idx % 2 == 1
        s_esq = 7 if zebra else 5
        s_cen = 8 if zebra else 6
        t_ex = tot_tec_exames.get(t, 0)
        pct = f"{(t_ex / total_geral_exames * 100):.1f}%" if total_geral_exames else "0.0%"
        row = [(t, s_esq)]
        for ex in exames_ord:
            row.append((contagem.get((t, ex), 0), s_cen))
        row.append((t_ex, s_cen))
        row.append((tot_tec_incid.get(t, 0), s_cen))
        row.append((pct, s_cen))
        linhas.append(row)
        alturas[idx + 2] = 20

    row_total = [("TOTAL GERAL", 9)]
    for ex in exames_ord:
        row_total.append((tot_exame.get(ex, 0), 10))
    row_total.append((total_geral_exames, 10))
    row_total.append((total_geral_incid, 10))
    row_total.append(("100.0%" if total_geral_exames else "0.0%", 10))
    linhas.append(row_total)
    alturas[len(linhas)] = 22

    larguras = [22] + [min(20, max(12, len(ex) + 3)) for ex in exames_ord] + [14, 13, 11]
    xml = _construir_sheet_xml(
        linhas=linhas,
        larguras=larguras,
        orientacao="landscape",
        congelar_linha=1,
        alturas=alturas,
    )
    return xml, True


def _montar_aba_registros(regs: list) -> tuple:
    cabecalho = [
        ("Nº", 4), ("Data / Hora", 4), ("Paciente", 4), ("FAA", 4),
        ("Médico", 4), ("Clínica", 4), ("Exames", 4), ("Incid.", 4), ("Técnico", 4),
        ("Nascimento", 4), ("Sexo", 4), ("Status", 4),
    ]
    linhas = [cabecalho]
    alturas = {1: 24}
    total_inc = 0
    qtd_ativos = 0
    qtd_excluidos = 0

    for idx, r in enumerate(regs):
        zebra = idx % 2 == 1
        s_esq = 7 if zebra else 5
        s_cen = 8 if zebra else 6
        inc = int(r.get("incidencias") or 0)
        eh_exc = bool(r.get("excluido"))
        if eh_exc:
            qtd_excluidos += 1
        else:
            qtd_ativos += 1
            total_inc += inc
        status_reg = "EXCLUÍDO" if eh_exc else "ATIVO"
        linhas.append([
            (int(r.get("numero") or 0), s_cen),
            (r.get("data", ""), s_cen),
            (r.get("nome", ""), s_esq),
            (str(r.get("faa", "")), s_cen),
            (r.get("medico", ""), s_esq),
            (r.get("clinica", ""), s_cen),
            (r.get("exames", ""), s_esq),
            (inc, s_cen),
            (r.get("tecnico", ""), s_esq),
            (str(r.get("data_nascimento", "") or ""), s_cen),
            (str(r.get("sexo", "") or ""), s_cen),
            (status_reg, s_cen),
        ])
        # Altura adaptativa se houver vários exames
        n_ex = len(str(r.get("exames", "")))
        alturas[idx + 2] = 30 if n_ex > 34 else 20

    resumo_tot = f"{qtd_ativos} atendimento(s)" + (f" ({qtd_excluidos} excluído(s))" if qtd_excluidos else "")
    linhas.append([
        ("", 9), ("TOTAL", 10), (resumo_tot, 9), ("", 9),
        ("", 9), ("", 9), ("", 9), (total_inc, 10), ("", 9),
        ("", 9), ("", 9), ("", 9),
    ])
    alturas[len(linhas)] = 22

    larguras = [7, 19, 30, 11, 18, 13, 28, 8, 17, 12, 6, 11]
    xml = _construir_sheet_xml(
        linhas=linhas,
        larguras=larguras,
        orientacao="landscape",
        congelar_linha=1,
        alturas=alturas,
    )
    return xml, True


def gerar_relatorio_xlsx(
    registros: list,
    mes: str = "",
    tecnico: str = "",
    clinica: str = "",
    titulo: str = "UPA 24 H - Eugênio de Melo",
    subtitulo: str = "Prefeitura de São José dos Campos/SP",
) -> tuple:
    """
    Gera o arquivo .xlsx completo em memória (bytes) formatado para impressão.
    Retorna (bytes_xlsx, nome_arquivo).
    """
    # Estatísticas contabilizam exclusivamente registros ATIVOS (excluídos ficam só no histórico)
    ativos = [r for r in registros if not r.get("excluido")]

    por_tecnico = {}
    por_clinica = {}
    por_exame = {}
    total_incid = 0

    for r in ativos:
        t = str(r.get("tecnico") or "").strip() or "(sem técnico)"
        c = str(r.get("clinica") or "").strip() or "(sem clínica)"
        exames_lista = _separar_exames(r.get("exames", ""))
        inc = int(r.get("incidencias") or 0)
        total_incid += inc

        por_tecnico.setdefault(t, {"qtd": 0, "incid": 0})
        por_tecnico[t]["qtd"] += 1
        por_tecnico[t]["incid"] += inc

        por_clinica.setdefault(c, {"qtd": 0, "incid": 0})
        por_clinica[c]["qtd"] += 1
        por_clinica[c]["incid"] += inc

        inc_por_exame = inc if len(exames_lista) == 1 else 1
        for ex in exames_lista:
            por_exame.setdefault(ex, {"qtd": 0, "incid": 0})
            por_exame[ex]["qtd"] += 1
            por_exame[ex]["incid"] += inc_por_exame

    total_atend = len(ativos)
    media_incid = round(total_incid / total_atend, 2) if total_atend else 0
    referencia = mes or "Todos os meses"
    gerado_em = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    cab_texto = f"{titulo} · {subtitulo}" if subtitulo else titulo
    titulo_planilha = f"{titulo} — {subtitulo}".upper() if subtitulo else titulo.upper()

    # 1. Aba Resumo
    linhas_resumo = [
        [(titulo_planilha, 1), ("", 1)],
        [("Período de referência", 2), (referencia, 3)],
        [("Filtro Técnico", 2), (tecnico or "Todos", 3)],
        [("Filtro Clínica", 2), (clinica or "Todas", 3)],
        [("Gerado em", 2), (gerado_em, 3)],
        [("", 0), ("", 0)],
        [("Indicador", 4), ("Valor", 4)],
        [("Total de atendimentos", 5), (total_atend, 6)],
        [("Total de incidências", 7), (total_incid, 8)],
        [("Média de incidências por atendimento", 5), (media_incid, 6)],
        [("Técnicos ativos no período", 7), (len(por_tecnico), 8)],
    ]
    xml_resumo = _construir_sheet_xml(
        linhas=linhas_resumo,
        larguras=[38, 26],
        orientacao="portrait",
        merges=["A1:B1"],
        alturas={1: 30, 7: 24, 8: 21, 9: 21, 10: 21, 11: 21},
        cabecalho_impressao=cab_texto,
    )

    abas = [
        ("Resumo", xml_resumo, False),
        ("Dia da Semana", *_montar_aba_dia_semana(ativos)),
        ("Rendimento Diário", *_montar_aba_rendimento_diario(ativos)),
        ("Técnico x Exame", *_montar_aba_matriz_tecnico_exame(ativos)),
        ("Por Técnico", *_montar_aba_agrupamento("Técnico", por_tecnico)),
        ("Por Clínica", *_montar_aba_agrupamento("Clínica", por_clinica)),
        ("Por Exame", *_montar_aba_agrupamento("Exame", por_exame)),
        ("Registros do Mês" if mes else "Todos os Registros", *_montar_aba_registros(registros)),
    ]

    # Se exportar todos os meses, gera também uma aba por mês formatada em paisagem
    if not mes:
        por_mes = {}
        for r in registros:
            m = re.search(r"(\d{2})/(\d{4})", str(r.get("data", "")))
            if not m:
                continue
            chave = f"{m.group(2)}-{m.group(1)}"
            por_mes.setdefault(chave, []).append(r)

        for chave in sorted(por_mes.keys()):
            yyyy, mm = chave.split("-")
            nome_mes = NOMES_MESES[int(mm) - 1] if 1 <= int(mm) <= 12 else mm
            nome_aba = _nome_aba_seguro(f"{nome_mes} {yyyy}")
            abas.append((nome_aba, *_montar_aba_registros(por_mes[chave])))

    # Empacotamento ZIP OpenXML
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        overrides = [
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
        ]
        sheets_xml_tags = []
        rels_tags = [
            '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        ]
        defined_names = []

        for idx, (nome, sheet_xml, repetir_cabecalho) in enumerate(abas, start=1):
            nome_seg = _nome_aba_seguro(nome)
            overrides.append(
                f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
            sheets_xml_tags.append(
                f'<sheet name="{_limpar_xml(nome_seg)}" sheetId="{idx}" r:id="rId{idx}"/>'
            )
            rels_tags.append(
                f'<Relationship Id="rId{idx}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{idx}.xml"/>'
            )
            if repetir_cabecalho:
                nome_quoted = nome_seg.replace("'", "''")
                defined_names.append(
                    f'<definedName name="_xlnm.Print_Titles" localSheetId="{idx - 1}">'
                    f"'{_limpar_xml(nome_quoted)}'!$1:$1</definedName>"
                )
            z.writestr(f"xl/worksheets/sheet{idx}.xml", sheet_xml.encode("utf-8"))

        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'{"".join(overrides)}'
            "</Types>"
        )
        root_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        )
        defined_xml = f'<definedNames>{"".join(defined_names)}</definedNames>' if defined_names else ""
        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets>{"".join(sheets_xml_tags)}</sheets>'
            f"{defined_xml}"
            "</workbook>"
        )
        wb_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'{"".join(rels_tags)}'
            "</Relationships>"
        )

        z.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        z.writestr("_rels/.rels", root_rels.encode("utf-8"))
        z.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels.encode("utf-8"))
        z.writestr("xl/styles.xml", STYLES_XML.encode("utf-8"))

    nome_arquivo = "Relatorio_Completo.xlsx"
    if mes and "/" in mes:
        mm, yyyy = mes.split("/", 1)
        try:
            nome_mes = NOMES_MESES[int(mm) - 1]
        except (ValueError, IndexError):
            nome_mes = mm
        nome_arquivo = f"Relatorio_{nome_mes}_{yyyy}.xlsx"

    return buf.getvalue(), nome_arquivo


def gerar_pacote_anual_zip(
    registros: list,
    ano: str,
    titulo: str = "UPA 24 H - Eugênio de Melo",
    subtitulo: str = "Prefeitura de São José dos Campos/SP",
) -> tuple:
    """
    Gera um arquivo .zip contendo:
      - 00_Resumo_Anual_<ano>.xlsx (consolidado do ano + abas mensais)
      - 01_Janeiro_<ano>.xlsx ... 12_Dezembro_<ano>.xlsx (um Excel formatado por mês)
    Retorna (bytes_zip, nome_arquivo_zip).
    """
    regs_ano = []
    por_mes = {}
    for r in registros:
        m = re.search(r"(\d{2})/(\d{4})", str(r.get("data", "")))
        if not m or m.group(2) != str(ano):
            continue
        mm = m.group(1)
        regs_ano.append(r)
        por_mes.setdefault(mm, []).append(r)

    buf_zip = io.BytesIO()
    with zipfile.ZipFile(buf_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        # 1. Consolidado anual
        anual_bytes, _ = gerar_relatorio_xlsx(regs_ano, mes="", titulo=titulo, subtitulo=subtitulo)
        zf.writestr(f"00_Resumo_Anual_{ano}.xlsx", anual_bytes)

        # 2. Um arquivo Excel formatado para cada mês com registros
        for mm in sorted(por_mes.keys()):
            try:
                nome_mes = NOMES_MESES[int(mm) - 1]
            except (ValueError, IndexError):
                nome_mes = mm
            mes_bytes, _ = gerar_relatorio_xlsx(por_mes[mm], mes=f"{mm}/{ano}", titulo=titulo, subtitulo=subtitulo)
            zf.writestr(f"{mm}_{nome_mes}_{ano}.xlsx", mes_bytes)

    return buf_zip.getvalue(), f"Relatorios_Anual_{ano}.zip"
