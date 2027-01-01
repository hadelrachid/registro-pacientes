/* =========================================================
   Clínica Radiológica — dashboard.js
   Dashboard profissional + motor compartilhado de métricas:
   - Dia da Semana (Domingo a Sábado)
   - Adultos x Pediatria
   - Rendimento Diário por Técnico (Fechamento do Mês)
   - Gráficos Chart.js, Exportar Excel (Python) e Impressão
   Depende de app.js (registros, escapeHtml, normalizar, separarExames).
   ========================================================= */

let dashChartDiaSemana, dashChartTecnicos, dashChartClinicas, dashChartExames, dashChartEvolucao;

const DIAS_SEMANA_NOMES = ['Domingo', 'Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado'];
const DIAS_SEMANA_CURTOS = ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb'];

/* ===== MOTOR COMPARTILHADO DE MÉTRICAS (usado também por estudo.js) ===== */
function parseDataBR(str) {
  const m = String(str || '').match(/^(\d{2})\/(\d{2})\/(\d{4})/);
  if (!m) return null;
  const dd = Number(m[1]), mm = Number(m[2]), yyyy = Number(m[3]);
  const dt = new Date(yyyy, mm - 1, dd);
  if (isNaN(dt.getTime())) return null;
  return {
    dd, mm, yyyy,
    chaveData: `${yyyy}-${String(mm).padStart(2, '0')}-${String(dd).padStart(2, '0')}`,
    labelData: `${String(dd).padStart(2, '0')}/${String(mm).padStart(2, '0')}/${yyyy}`,
    diaSemanaIdx: dt.getDay(),
    diaSemanaNome: DIAS_SEMANA_NOMES[dt.getDay()],
    diaSemanaCurto: DIAS_SEMANA_CURTOS[dt.getDay()]
  };
}

function classificarClinica(nomeClinica) {
  const n = normalizar(nomeClinica || '');
  if (n.includes('adulto')) return 'adulto';
  if (n.includes('pediatr')) return 'pediatria';
  return 'outras';
}

function calcularMetricasGerenciais(filtrados) {
  const porDiaSemana = DIAS_SEMANA_NOMES.map((nome, idx) => ({
    idx, nome, atend: 0, adulto: 0, pediatria: 0, outras: 0, exames: 0, incid: 0
  }));

  const porData = {};       // chaveData -> { labelData, diaSemanaCurto, atend, adulto, pediatria, outras, exames, incid, tec: { t: { atend, exames, incid } } }
  const porTecnico = {};    // t -> { atend, exames, incid }
  const porClinica = {};    // c -> { atend, exames, incid }
  const porExame = {};      // ex -> qtd
  const matrizTecEx = {};   // t -> { ex -> qtd }

  let totalAtend = 0, totalAdulto = 0, totalPediatria = 0, totalOutras = 0;
  let totalExames = 0, totalIncid = 0;

  filtrados.forEach(r => {
    const t = String(r.tecnico || '').trim() || '(sem técnico)';
    const c = String(r.clinica || '').trim() || '(sem clínica)';
    const tipoCli = classificarClinica(c);
    const listaEx = typeof separarExames === 'function'
      ? separarExames(r.exames)
      : String(r.exames || '').split(/[,;]/).map(s => s.trim()).filter(Boolean);
    const examesValidos = listaEx.length ? listaEx : ['(sem exame)'];
    const qtdEx = examesValidos.length;
    const inc = Number(r.incidencias) || 0;

    totalAtend++;
    totalExames += qtdEx;
    totalIncid += inc;
    if (tipoCli === 'adulto') totalAdulto++;
    else if (tipoCli === 'pediatria') totalPediatria++;
    else totalOutras++;

    porTecnico[t] = porTecnico[t] || { atend: 0, exames: 0, incid: 0 };
    porTecnico[t].atend++;
    porTecnico[t].exames += qtdEx;
    porTecnico[t].incid += inc;

    porClinica[c] = porClinica[c] || { atend: 0, exames: 0, incid: 0 };
    porClinica[c].atend++;
    porClinica[c].exames += qtdEx;
    porClinica[c].incid += inc;

    if (!matrizTecEx[t]) matrizTecEx[t] = {};
    examesValidos.forEach(ex => {
      porExame[ex] = (porExame[ex] || 0) + 1;
      matrizTecEx[t][ex] = (matrizTecEx[t][ex] || 0) + 1;
    });

    const dt = parseDataBR(r.data);
    if (dt) {
      const ds = porDiaSemana[dt.diaSemanaIdx];
      ds.atend++;
      ds[tipoCli]++;
      ds.exames += qtdEx;
      ds.incid += inc;

      if (!porData[dt.chaveData]) {
        porData[dt.chaveData] = {
          chaveData: dt.chaveData,
          labelData: dt.labelData,
          diaSemanaCurto: dt.diaSemanaCurto,
          atend: 0, adulto: 0, pediatria: 0, outras: 0, exames: 0, incid: 0,
          tec: {}
        };
      }
      const pd = porData[dt.chaveData];
      pd.atend++;
      pd[tipoCli]++;
      pd.exames += qtdEx;
      pd.incid += inc;
      pd.tec[t] = pd.tec[t] || { atend: 0, exames: 0, incid: 0 };
      pd.tec[t].atend++;
      pd.tec[t].exames += qtdEx;
      pd.tec[t].incid += inc;
    }
  });

  const tecnicosOrd = Object.keys(porTecnico).sort((a, b) =>
    (porTecnico[b].exames - porTecnico[a].exames) || a.localeCompare(b)
  );
  const examesOrd = Object.keys(porExame).sort((a, b) =>
    (porExame[b] - porExame[a]) || a.localeCompare(b)
  );
  const datasOrd = Object.keys(porData).sort().map(k => porData[k]);

  return {
    totalAtend, totalAdulto, totalPediatria, totalOutras, totalExames, totalIncid,
    porDiaSemana, datasOrd, porTecnico, porClinica, porExame, matrizTecEx,
    tecnicosOrd, examesOrd
  };
}

function renderTabelaDiaSemana(tbodyId, m) {
  const tbody = document.getElementById(tbodyId);
  if (!tbody) return;
  if (m.totalAtend === 0) {
    tbody.innerHTML = '<tr><td colspan="8" class="vazio">Nenhum dado no período selecionado.</td></tr>';
    return;
  }
  const linhas = m.porDiaSemana.map(d => {
    const pct = m.totalAtend ? ((d.atend / m.totalAtend) * 100).toFixed(1) + '%' : '0.0%';
    return `<tr>
      <td>${d.nome}</td>
      <td><strong>${d.atend}</strong></td>
      <td>${d.adulto}</td>
      <td>${d.pediatria}</td>
      <td>${d.outras}</td>
      <td>${d.exames}</td>
      <td>${d.incid}</td>
      <td>${pct}</td>
    </tr>`;
  }).join('');

  const totalRow = `<tr class="linha-total">
    <td>TOTAL DO PERÍODO</td>
    <td>${m.totalAtend}</td>
    <td>${m.totalAdulto}</td>
    <td>${m.totalPediatria}</td>
    <td>${m.totalOutras}</td>
    <td>${m.totalExames}</td>
    <td>${m.totalIncid}</td>
    <td>100.0%</td>
  </tr>`;

  tbody.innerHTML = linhas + totalRow;
}

function renderTabelaRendimentoDiario(headId, bodyId, m) {
  const head = document.getElementById(headId);
  const body = document.getElementById(bodyId);
  if (!head || !body) return;

  if (m.datasOrd.length === 0) {
    head.innerHTML = '';
    body.innerHTML = '<tr><td class="vazio">Nenhum atendimento diário no período selecionado.</td></tr>';
    return;
  }

  head.innerHTML = `<tr>
    <th>Data / Dia</th>
    <th>Adulto</th>
    <th>Pediatria</th>
    ${m.tecnicosOrd.map(t => `<th>${escapeHtml(t)}</th>`).join('')}
    <th>Total Dia (Pac.)</th>
    <th>Exames</th>
    <th>Incid.</th>
  </tr>`;

  const linhas = m.datasOrd.map(d => `<tr>
    <td>${d.labelData} (${d.diaSemanaCurto})</td>
    <td>${d.adulto}</td>
    <td>${d.pediatria}</td>
    ${m.tecnicosOrd.map(t => {
      const info = d.tec[t];
      if (!info) return '<td>0</td>';
      const sub = info.exames !== info.atend ? `<span class="cel-sub">${info.exames} ex.</span>` : '';
      return `<td><strong>${info.atend}</strong>${sub}</td>`;
    }).join('')}
    <td><strong>${d.atend}</strong></td>
    <td>${d.exames}</td>
    <td>${d.incid}</td>
  </tr>`).join('');

  const fechamento = `<tr class="linha-total">
    <td>FECHAMENTO DO MÊS (TOTAL)</td>
    <td>${m.totalAdulto}</td>
    <td>${m.totalPediatria}</td>
    ${m.tecnicosOrd.map(t => {
      const pt = m.porTecnico[t];
      return `<td>${pt.atend}<span class="cel-sub">${pt.exames} ex.</span></td>`;
    }).join('')}
    <td>${m.totalAtend}</td>
    <td>${m.totalExames}</td>
    <td>${m.totalIncid}</td>
  </tr>`;

  body.innerHTML = linhas + fechamento;
}

function desenharGraficoDiaSemana(canvasId, chartInstance, m) {
  const ctx = document.getElementById(canvasId);
  if (!ctx) return null;
  if (chartInstance) chartInstance.destroy();

  const css = getComputedStyle(document.body);
  const textColor = css.getPropertyValue('--text').trim() || '#e6edf3';
  const dimColor = css.getPropertyValue('--text-dim').trim() || '#8b949e';

  const datasets = [
    {
      label: 'Adulto',
      data: m.porDiaSemana.map(d => d.adulto),
      backgroundColor: '#2f81f7',
      borderRadius: 4
    },
    {
      label: 'Pediatria',
      data: m.porDiaSemana.map(d => d.pediatria),
      backgroundColor: '#3fb950',
      borderRadius: 4
    }
  ];
  if (m.totalOutras > 0) {
    datasets.push({
      label: 'Outras',
      data: m.porDiaSemana.map(d => d.outras),
      backgroundColor: '#c9a227',
      borderRadius: 4
    });
  }

  return new Chart(ctx, {
    type: 'bar',
    data: { labels: DIAS_SEMANA_NOMES, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { position: 'bottom', labels: { color: textColor, boxWidth: 12 } },
        title: { display: true, text: 'Atendimentos por Dia da Semana (Adulto × Pediatria)', color: textColor, font: { size: 14 } }
      },
      scales: {
        x: { stacked: true, ticks: { color: dimColor }, grid: { color: 'rgba(128,128,128,0.15)' } },
        y: { stacked: true, beginAtZero: true, ticks: { color: dimColor, precision: 0 }, grid: { color: 'rgba(128,128,128,0.15)' } }
      }
    }
  });
}

/* ===== FILTROS DO DASHBOARD ===== */
let dashMesInicializado = false;

function preencherFiltrosDash() {
  const dashMes = document.getElementById('dashMes');
  const dashTecnico = document.getElementById('dashTecnico');
  const dashClinica = document.getElementById('dashClinica');
  if (!dashMes || !dashTecnico || !dashClinica) return;

  const mesAtual = typeof obterMesAtualBR === 'function'
    ? obterMesAtualBR()
    : (String(new Date().getMonth() + 1).padStart(2, '0') + '/' + new Date().getFullYear());
  const meses = new Set([mesAtual]), tecnicos = new Set(), clinicas = new Set();
  registros.forEach(r => {
    if (r.data && typeof r.data === 'string') {
      const m = r.data.match(/(\d{2})\/(\d{4})/);
      if (m) meses.add(m[1] + '/' + m[2]);
    }
    if (r.tecnico) tecnicos.add(String(r.tecnico).trim());
    if (r.clinica) clinicas.add(String(r.clinica).trim());
  });

  function preencher(sel, valores, ordenarFn = null) {
    const atual = sel.value;
    while (sel.options.length > 1) sel.remove(1);
    const ordenados = ordenarFn ? ordenarFn(valores) : [...valores].sort();
    ordenados.forEach(v => {
      const opt = document.createElement('option');
      opt.value = v; opt.textContent = v;
      sel.appendChild(opt);
    });
    if (atual && [...valores].includes(atual)) sel.value = atual;
  }
  const sortMeses = typeof ordenarMesesBR === 'function' ? ordenarMesesBR : null;
  preencher(dashMes, meses, sortMeses);
  if (!dashMesInicializado) {
    dashMes.value = mesAtual;
    dashMesInicializado = true;
  }
  preencher(dashTecnico, tecnicos);
  preencher(dashClinica, clinicas);
}

/* ===== CÁLCULO E RENDER DO DASHBOARD ===== */
function obterFiltradosDash() {
  const mes = document.getElementById('dashMes')?.value || '';
  const tec = document.getElementById('dashTecnico')?.value || '';
  const cli = document.getElementById('dashClinica')?.value || '';

  return {
    mes,
    tec,
    cli,
    filtrados: registros.filter(r => {
      if (mes) {
        const m = String(r.data).match(/(\d{2})\/(\d{4})/);
        if (!m || (m[1] + '/' + m[2]) !== mes) return false;
      }
      if (tec && String(r.tecnico).trim() !== tec) return false;
      if (cli && String(r.clinica).trim() !== cli) return false;
      return true;
    })
  };
}

function calcularDashboard() {
  const dashMes = document.getElementById('dashMes');
  if (!dashMes) return;

  const { filtrados } = obterFiltradosDash();
  const m = calcularMetricasGerenciais(filtrados);

  // KPIs
  const media = m.totalAtend ? (m.totalIncid / m.totalAtend).toFixed(2) : '0';
  const pctAd = m.totalAtend ? ((m.totalAdulto / m.totalAtend) * 100).toFixed(1) + '%' : '0%';
  const pctPed = m.totalAtend ? ((m.totalPediatria / m.totalAtend) * 100).toFixed(1) + '%' : '0%';

  document.getElementById('cardTotal').textContent = m.totalAtend;
  document.getElementById('cardAdulto').textContent = m.totalAdulto;
  document.getElementById('cardAdultoPct').textContent = pctAd;
  document.getElementById('cardPediatria').textContent = m.totalPediatria;
  document.getElementById('cardPediatriaPct').textContent = pctPed;
  document.getElementById('cardExames').textContent = m.totalExames;
  document.getElementById('cardIncid').textContent = m.totalIncid;
  document.getElementById('cardMedia').textContent = 'Média: ' + media + '/atend.';
  document.getElementById('cardTecnicos').textContent = m.tecnicosOrd.length;

  // Mapas para os gráficos
  const mapaTec = {};
  m.tecnicosOrd.forEach(t => { mapaTec[t] = m.porTecnico[t].atend; });
  const mapaCli = {};
  Object.keys(m.porClinica).forEach(c => { mapaCli[c] = m.porClinica[c].atend; });
  const mapaDia = {};
  m.datasOrd.forEach(d => { mapaDia[`${d.labelData.slice(0, 5)} (${d.diaSemanaCurto})`] = d.atend; });

  dashChartDiaSemana = desenharGraficoDiaSemana('gDiaSemana', dashChartDiaSemana, m);
  dashChartTecnicos  = desenharGrafico('gTecnicos', dashChartTecnicos, 'bar', 'Atendimentos por Técnico', mapaTec);
  dashChartClinicas  = desenharGrafico('gClinicas', dashChartClinicas, 'doughnut', 'Atendimentos por Clínica', mapaCli);
  dashChartExames    = desenharGrafico('gExames', dashChartExames, 'bar', 'Exames por Tipo', m.porExame);
  dashChartEvolucao  = desenharGrafico('gEvolucao', dashChartEvolucao, 'line', 'Evolução Diária de Atendimentos', mapaDia, true);

  // Tabelas profissionais
  renderTabelaDiaSemana('dashDiaSemanaBody', m);
  renderTabelaRendimentoDiario('dashDiarioHead', 'dashDiarioBody', m);
}

function desenharGrafico(canvasId, chartInstance, tipo, titulo, dados, manterOrdem) {
  const ctx = document.getElementById(canvasId);
  if (!ctx) return null;

  let labels = Object.keys(dados);
  let values = Object.values(dados);

  if (!manterOrdem) {
    const ordenado = labels.map((l, i) => ({ l, v: values[i] })).sort((a, b) => b.v - a.v);
    labels = ordenado.map(o => o.l);
    values = ordenado.map(o => o.v);
  }

  if (chartInstance) chartInstance.destroy();

  const cores = ['#c9a227','#2f81f7','#3fb950','#f85149','#a371f7','#db6d28','#56d4dd','#d2a8ff'];
  const css = getComputedStyle(document.body);
  const textColor = css.getPropertyValue('--text').trim() || '#e6edf3';
  const dimColor = css.getPropertyValue('--text-dim').trim() || '#8b949e';

  return new Chart(ctx, {
    type: tipo,
    data: {
      labels: labels,
      datasets: [{
        label: titulo,
        data: values,
        backgroundColor: tipo === 'line' ? 'rgba(201,162,39,0.2)' : cores,
        borderColor: tipo === 'line' ? '#c9a227' : '#30363d',
        borderWidth: 2,
        fill: tipo === 'line',
        tension: 0.3
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: tipo === 'doughnut', position: 'bottom', labels: { color: textColor } },
        title: { display: true, text: titulo, color: textColor, font: { size: 14 } }
      },
      scales: tipo === 'doughnut' ? {} : {
        y: { beginAtZero: true, ticks: { color: dimColor, precision: 0 }, grid: { color: 'rgba(128,128,128,0.15)' } },
        x: { ticks: { color: dimColor }, grid: { color: 'rgba(128,128,128,0.15)' } }
      }
    }
  });
}

/* ===== EVENTOS ===== */
document.addEventListener('DOMContentLoaded', () => {
  const btn = document.getElementById('btnAtualizarDash');
  if (btn) btn.addEventListener('click', calcularDashboard);
  ['dashMes', 'dashTecnico', 'dashClinica'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('change', calcularDashboard);
  });
});

document.getElementById('btnExportarExcel')?.addEventListener('click', exportarExcel);
document.getElementById('btnExportarAnoZip')?.addEventListener('click', exportarAnoZip);

function exportarExcel() {
  const { mes, tec, cli, filtrados } = obterFiltradosDash();

  if (filtrados.length === 0) {
    alert('Nenhum registro encontrado para exportar.');
    return;
  }

  const params = new URLSearchParams();
  if (mes) params.set('mes', mes);
  if (tec) params.set('tecnico', tec);
  if (cli) params.set('clinica', cli);

  baixarArquivoAutenticado('/api/exportar/excel?' + params.toString(), 'Relatorio_Radiologia.xlsx');
}

function exportarAnoZip() {
  const anosDisponiveis = [...new Set(
    registros
      .map(r => {
        const m = String(r.data || '').match(/(\d{2})\/(\d{4})/);
        return m ? m[2] : null;
      })
      .filter(Boolean)
  )].sort();

  if (anosDisponiveis.length === 0) {
    alert('Nenhum registro disponível para exportar.');
    return;
  }

  const mesSel = document.getElementById('dashMes')?.value || '';
  let ano = mesSel.includes('/') ? mesSel.split('/')[1] : anosDisponiveis[anosDisponiveis.length - 1];

  if (!mesSel && anosDisponiveis.length > 1) {
    const escolhido = prompt(
      'Qual ano deseja exportar em ZIP? Disponíveis: ' + anosDisponiveis.join(', '),
      ano
    );
    if (!escolhido) return;
    ano = escolhido.trim();
  }

  baixarArquivoAutenticado('/api/exportar/ano-zip?ano=' + encodeURIComponent(ano), `Relatorios_Anual_${ano}.zip`);
}

document.getElementById('btnImprimir')?.addEventListener('click', imprimirRelatorio);

function imprimirRelatorio() {
  const { mes, filtrados } = obterFiltradosDash();
  if (filtrados.length === 0) { alert('Nenhum registro para imprimir.'); return; }

  const m = calcularMetricasGerenciais(filtrados);
  const referencia = escapeHtml(mes || 'Todos os meses');

  const linhasDiaSem = m.porDiaSemana.map(d => {
    const pct = m.totalAtend ? ((d.atend / m.totalAtend) * 100).toFixed(1) + '%' : '0.0%';
    return `<tr><td style="text-align:left;font-weight:bold;">${d.nome}</td><td>${d.atend}</td><td>${d.adulto}</td><td>${d.pediatria}</td><td>${d.outras}</td><td>${d.exames}</td><td>${d.incid}</td><td>${pct}</td></tr>`;
  }).join('') + `<tr style="background:#fff8e1;font-weight:bold;"><td style="text-align:left;">TOTAL</td><td>${m.totalAtend}</td><td>${m.totalAdulto}</td><td>${m.totalPediatria}</td><td>${m.totalOutras}</td><td>${m.totalExames}</td><td>${m.totalIncid}</td><td>100.0%</td></tr>`;

  const colsTec = m.tecnicosOrd.map(t => `<th>${escapeHtml(t)}</th>`).join('');
  const linhasDiario = m.datasOrd.map(d => `<tr>
    <td style="text-align:left;font-weight:bold;">${d.labelData} (${d.diaSemanaCurto})</td>
    <td>${d.adulto}</td><td>${d.pediatria}</td>
    ${m.tecnicosOrd.map(t => `<td>${d.tec[t] ? d.tec[t].atend : 0}</td>`).join('')}
    <td><strong>${d.atend}</strong></td><td>${d.exames}</td><td>${d.incid}</td>
  </tr>`).join('') + `<tr style="background:#fff8e1;font-weight:bold;">
    <td style="text-align:left;">FECHAMENTO DO MÊS</td>
    <td>${m.totalAdulto}</td><td>${m.totalPediatria}</td>
    ${m.tecnicosOrd.map(t => `<td>${m.porTecnico[t].atend}</td>`).join('')}
    <td>${m.totalAtend}</td><td>${m.totalExames}</td><td>${m.totalIncid}</td>
  </tr>`;

  const linhasReg = filtrados.map(r => `
    <tr>
      <td>${escapeHtml(r.numero)}</td><td>${escapeHtml(r.data)}</td>
      <td style="text-align:left;">${escapeHtml(r.nome)}</td><td>${escapeHtml(r.faa)}</td>
      <td style="text-align:left;">${escapeHtml(r.medico)}</td><td>${escapeHtml(r.clinica)}</td>
      <td style="text-align:left;">${escapeHtml(r.exames)}</td><td>${escapeHtml(r.incidencias)}</td>
      <td style="text-align:left;">${escapeHtml(r.tecnico)}</td>
    </tr>
  `).join('');

  const html = `
    <!DOCTYPE html>
    <html lang="pt-BR">
    <head>
      <meta charset="UTF-8">
      <title>Relatório ${referencia}</title>
      <style>
        * { box-sizing: border-box; }
        body { font-family: Arial, sans-serif; margin: 18px; color: #1f2328; }
        .print-header { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
        .print-header img { width: 48px; height: 48px; object-fit: contain; }
        h1 { font-size: 18px; margin: 0 0 2px; color: #16233a; }
        .org { font-size: 12px; font-weight: 600; color: #444; margin: 0 0 4px; }
        h2 { font-size: 13px; margin: 20px 0 8px; border-bottom: 2px solid #c9a227; padding-bottom: 4px; color: #16233a; }
        .sub { color: #555; font-size: 11px; margin-bottom: 16px; }
        .cards { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; margin-bottom: 16px; }
        .card { border: 1px solid #d0d5dd; border-radius: 6px; padding: 8px; text-align: center; }
        .card span { display: block; font-size: 9px; color: #555; text-transform: uppercase; }
        .card strong { display: block; font-size: 18px; color: #16233a; margin-top: 2px; }
        table { width: 100%; border-collapse: collapse; font-size: 10px; margin-bottom: 14px; }
        th { background: #16233a; color: #fff; text-align: center; padding: 5px; border: 1px solid #16233a; }
        td { padding: 5px; border: 1px solid #d0d5dd; text-align: center; }
        tr:nth-child(even) td { background: #f7f9fc; }
        @page { size: A4 landscape; margin: 10mm; }
        @media print { h2 { page-break-after: avoid; } tr { page-break-inside: avoid; } }
      </style>
    </head>
    <body>
      <div class="print-header">
        <img src="${window.location.origin}/api/logo" alt="Logo">
        <div>
          <h1>${escapeHtml(identidadeAtual?.titulo || 'UPA 24 H - Eugênio de Melo')} — Relatório Mensal</h1>
          <div class="org">${escapeHtml(identidadeAtual?.subtitulo || '')}</div>
          <div class="sub" style="margin-bottom:0;">Período: <strong>${referencia}</strong> · Gerado em ${escapeHtml(new Date().toLocaleString('pt-BR'))}</div>
        </div>
      </div>

      <div class="cards">
        <div class="card"><span>Atendimentos</span><strong>${m.totalAtend}</strong></div>
        <div class="card"><span>Adultos</span><strong>${m.totalAdulto}</strong></div>
        <div class="card"><span>Pediatria</span><strong>${m.totalPediatria}</strong></div>
        <div class="card"><span>Total Exames</span><strong>${m.totalExames}</strong></div>
        <div class="card"><span>Incidências</span><strong>${m.totalIncid}</strong></div>
        <div class="card"><span>Técnicos</span><strong>${m.tecnicosOrd.length}</strong></div>
      </div>

      <h2>Atendimentos por Dia da Semana (Domingo a Sábado)</h2>
      <table>
        <thead><tr><th style="text-align:left;">Dia</th><th>Atend.</th><th>Adulto</th><th>Pediatria</th><th>Outras</th><th>Exames</th><th>Incid.</th><th>%</th></tr></thead>
        <tbody>${linhasDiaSem}</tbody>
      </table>

      <h2>Rendimento Diário por Técnico (Fechamento do Mês)</h2>
      <table>
        <thead><tr><th style="text-align:left;">Data / Dia</th><th>Adulto</th><th>Pediatria</th>${colsTec}<th>Total Pac.</th><th>Exames</th><th>Incid.</th></tr></thead>
        <tbody>${linhasDiario}</tbody>
      </table>

      <h2>Registros do Período</h2>
      <table>
        <thead><tr><th>Nº</th><th>Data/Hora</th><th style="text-align:left;">Paciente</th><th>FAA</th><th style="text-align:left;">Médico</th><th>Clínica</th><th style="text-align:left;">Exames</th><th>Incid.</th><th style="text-align:left;">Técnico</th></tr></thead>
        <tbody>${linhasReg}</tbody>
      </table>
    </body>
    </html>
  `;

  const janela = window.open('', '_blank');
  if (!janela) {
    alert('O navegador bloqueou a janela de impressão. Permita pop-ups para este endereço e tente novamente.');
    return;
  }
  janela.document.write(html);
  janela.document.close();
  janela.onload = () => janela.print();
}
