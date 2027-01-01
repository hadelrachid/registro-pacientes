/* =========================================================
   Clínica Radiológica — estudo.js
   Área de Estudo & Contabilidade (Admin):
   - Analisa Banco Atual ou Excel (.xlsx) / ZIP anual
   - Dia da Semana (Dom–Sáb) + Adultos x Pediatria
   - Rendimento Diário por Técnico (Fechamento do Mês)
   - Matriz Técnico x Tipo de Exame + Cards individuais
   - Gráficos + Exportar Excel + Imprimir Gerencial
   - Fechamento / Arquivamento Anual seguro
   Depende de app.js e dashboard.js (calcularMetricasGerenciais).
   ========================================================= */

let estudoFonteExterno = null;
let estudoFonteNome = 'Banco Atual (SQLite)';
let chartEstudoDiaSemana = null;
let chartEstudoEmpilhado = null;
let chartEstudoRanking = null;

/* ===== SUB-ABAS DO ADMIN ===== */
document.querySelectorAll('.admin-subabas button').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.admin-subabas button').forEach(b => b.classList.remove('ativa'));
    btn.classList.add('ativa');
    const alvo = btn.dataset.subaba;
    document.getElementById('subabaCadastros')?.classList.toggle('ativa', alvo === 'cadastros');
    document.getElementById('subabaEstudo')?.classList.toggle('ativa', alvo === 'estudo');
    document.getElementById('subabaMwl')?.classList.toggle('ativa', alvo === 'mwl');
    document.getElementById('subabaPlantao')?.classList.toggle('ativa', alvo === 'plantao');
    document.getElementById('subabaEncerrar')?.classList.toggle('ativa', alvo === 'encerrar');

    if (alvo === 'estudo') {
      atualizarAreaEstudo();
    } else if (alvo === 'mwl') {
      carregarConfigMwl();
    } else if (alvo === 'plantao') {
      carregarAdminPlantao();
    } else if (alvo === 'encerrar') {
      preencherAnosEncerrar();
      carregarAuditoria();
      carregarBackupsPreUpdate();
    }
  });
});

function obterBaseEstudo() {
  return estudoFonteExterno !== null ? estudoFonteExterno : registros;
}

/* ===== CARREGAR EXCEL / ZIP PARA ESTUDO ===== */
document.getElementById('inputEstudoArquivo')?.addEventListener('change', async (e) => {
  const file = e.target.files?.[0];
  e.target.value = '';
  if (!file) return;

  try {
    const buffer = await file.arrayBuffer();
    const res = await fetch('/api/estudo/importar', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/octet-stream',
        'X-Admin-Token': adminToken || '',
        'X-File-Name': encodeURIComponent(file.name)
      },
      body: buffer
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.erro || 'Erro ao ler arquivo.');
    }
    estudoFonteExterno = data.registros;
    estudoFonteNome = `${file.name} (${data.total} registros)`;
    document.getElementById('estudoFonteLabel').textContent = estudoFonteNome;
    document.getElementById('btnEstudoVoltarBanco').style.display = 'inline-block';
    atualizarAreaEstudo(true);
    mostrarMsg(`Arquivo "${file.name}" carregado na Área de Estudo (${data.total} registros). O banco atual não foi alterado.`, 'ok');
  } catch (err) {
    mostrarMsg('Erro ao carregar arquivo para estudo: ' + err.message, 'erro');
  }
});

document.getElementById('btnEstudoVoltarBanco')?.addEventListener('click', () => {
  estudoFonteExterno = null;
  estudoFonteNome = 'Banco Atual (SQLite)';
  document.getElementById('estudoFonteLabel').textContent = estudoFonteNome;
  document.getElementById('btnEstudoVoltarBanco').style.display = 'none';
  atualizarAreaEstudo(true);
});

/* ===== FILTROS DA ÁREA DE ESTUDO ===== */
function preencherFiltrosEstudo(resetar = false) {
  const selMes = document.getElementById('estudoMes');
  const selTec = document.getElementById('estudoTecnico');
  const selCli = document.getElementById('estudoClinica');
  if (!selMes || !selTec || !selCli) return;

  const base = obterBaseEstudo();
  const meses = new Set(), tecnicos = new Set(), clinicas = new Set();
  base.forEach(r => {
    const m = String(r.data || '').match(/(\d{2})\/(\d{4})/);
    if (m) meses.add(m[1] + '/' + m[2]);
    if (r.tecnico) tecnicos.add(String(r.tecnico).trim());
    if (r.clinica) clinicas.add(String(r.clinica).trim());
  });

  function fill(sel, vals, ordenarFn = null) {
    const atual = resetar ? '' : sel.value;
    while (sel.options.length > 1) sel.remove(1);
    const ordenados = ordenarFn ? ordenarFn(vals) : [...vals].sort();
    ordenados.forEach(v => {
      const opt = document.createElement('option');
      opt.value = v; opt.textContent = v;
      sel.appendChild(opt);
    });
    if (atual && [...vals].includes(atual)) sel.value = atual;
  }

  const sortMeses = typeof ordenarMesesBR === 'function' ? ordenarMesesBR : null;
  fill(selMes, meses, sortMeses);
  fill(selTec, tecnicos);
  fill(selCli, clinicas);
}

function obterFiltradosEstudo() {
  const mes = document.getElementById('estudoMes')?.value || '';
  const tec = document.getElementById('estudoTecnico')?.value || '';
  const cli = document.getElementById('estudoClinica')?.value || '';
  const base = obterBaseEstudo();

  const filtrados = base.filter(r => {
    if (mes) {
      const m = String(r.data || '').match(/(\d{2})\/(\d{4})/);
      if (!m || (m[1] + '/' + m[2]) !== mes) return false;
    }
    if (tec && String(r.tecnico || '').trim() !== tec) return false;
    if (cli && String(r.clinica || '').trim() !== cli) return false;
    return true;
  });

  return { mes, tec, cli, filtrados };
}

/* ===== RENDER DA ÁREA DE ESTUDO ===== */
function atualizarAreaEstudo(resetarFiltros = false) {
  preencherFiltrosEstudo(resetarFiltros);
  const { filtrados } = obterFiltradosEstudo();
  const m = calcularMetricasGerenciais(filtrados);

  // KPIs
  const pctAd = m.totalAtend ? ((m.totalAdulto / m.totalAtend) * 100).toFixed(1) + '%' : '0%';
  const pctPed = m.totalAtend ? ((m.totalPediatria / m.totalAtend) * 100).toFixed(1) + '%' : '0%';
  const mediaEx = m.totalAtend ? (m.totalExames / m.totalAtend).toFixed(2) : '0';
  const mediaInc = m.totalExames ? (m.totalIncid / m.totalExames).toFixed(2) : '0';

  document.getElementById('estCardAtend').textContent = m.totalAtend;
  document.getElementById('estCardAdulto').textContent = m.totalAdulto;
  document.getElementById('estCardAdultoPct').textContent = pctAd;
  document.getElementById('estCardPediatria').textContent = m.totalPediatria;
  document.getElementById('estCardPediatriaPct').textContent = pctPed;
  document.getElementById('estCardExames').textContent = m.totalExames;
  document.getElementById('estCardMediaEx').textContent = mediaEx + '/atend.';
  document.getElementById('estCardIncid').textContent = m.totalIncid;
  document.getElementById('estCardMediaInc').textContent = mediaInc + '/exame';
  document.getElementById('estCardTec').textContent = m.tecnicosOrd.length;

  // 1. Dia da Semana (Dom a Sáb)
  renderTabelaDiaSemana('estudoDiaSemanaBody', m);

  // 2. Rendimento Diário por Técnico (Fechamento do Mês)
  renderTabelaRendimentoDiario('estudoDiarioHead', 'estudoDiarioBody', m);

  // 3. Matriz Técnico x Exame
  const head = document.getElementById('matrizEstudoHead');
  const body = document.getElementById('matrizEstudoBody');

  if (m.tecnicosOrd.length === 0) {
    head.innerHTML = '';
    body.innerHTML = '<tr><td class="vazio">Nenhum dado encontrado para os filtros selecionados.</td></tr>';
  } else {
    head.innerHTML = `<tr>
      <th>Técnico</th>
      ${m.examesOrd.map(ex => `<th>${escapeHtml(ex)}</th>`).join('')}
      <th>Total Exames</th>
      <th>Incidências</th>
      <th>% Exames</th>
    </tr>`;

    const linhas = m.tecnicosOrd.map(t => {
      const tEx = m.porTecnico[t].exames || 0;
      const pct = m.totalExames ? ((tEx / m.totalExames) * 100).toFixed(1) + '%' : '0.0%';
      return `<tr>
        <td>${escapeHtml(t)}</td>
        ${m.examesOrd.map(ex => `<td>${(m.matrizTecEx[t] && m.matrizTecEx[t][ex]) || 0}</td>`).join('')}
        <td><strong>${tEx}</strong></td>
        <td>${m.porTecnico[t].incid || 0}</td>
        <td>${pct}</td>
      </tr>`;
    }).join('');

    const totalRow = `<tr class="linha-total">
      <td>TOTAL GERAL</td>
      ${m.examesOrd.map(ex => `<td>${m.porExame[ex] || 0}</td>`).join('')}
      <td>${m.totalExames}</td>
      <td>${m.totalIncid}</td>
      <td>${m.totalExames ? '100.0%' : '0.0%'}</td>
    </tr>`;

    body.innerHTML = linhas + totalRow;
  }

  // 4. Cards individuais por técnico
  const gridTec = document.getElementById('estudoTecnicosGrid');
  if (m.tecnicosOrd.length === 0) {
    gridTec.innerHTML = '<div class="vazio">Nenhum técnico no período selecionado.</div>';
  } else {
    gridTec.innerHTML = m.tecnicosOrd.map(t => {
      const examesTec = Object.entries(m.matrizTecEx[t] || {}).sort((a, b) => b[1] - a[1]);
      const pills = examesTec.map(([ex, qtd]) =>
        `<span class="tec-exame-pill">${escapeHtml(ex)}: <b>${qtd}</b></span>`
      ).join('');
      const pt = m.porTecnico[t];
      return `
        <div class="tec-card">
          <div class="tec-card-topo">
            <strong>${escapeHtml(t)}</strong>
            <span>${pt.atend} pac. · ${pt.exames} ex. · ${pt.incid} inc.</span>
          </div>
          <div class="tec-exame-lista">${pills}</div>
        </div>
      `;
    }).join('');
  }

  desenharGraficosEstudo(m);
}

function desenharGraficosEstudo(m) {
  const cores = ['#c9a227','#2f81f7','#3fb950','#f85149','#a371f7','#db6d28','#56d4dd','#d2a8ff','#f0883e','#79c0ff'];
  const css = getComputedStyle(document.body);
  const textColor = css.getPropertyValue('--text').trim() || '#e6edf3';
  const dimColor = css.getPropertyValue('--text-dim').trim() || '#8b949e';

  // 1. Dia da Semana (Adulto x Pediatria)
  chartEstudoDiaSemana = desenharGraficoDiaSemana('gEstudoDiaSemana', chartEstudoDiaSemana, m);

  // 2. Barras empilhadas: Exames por Técnico quebrado por Tipo de Exame
  const ctx1 = document.getElementById('gEstudoEmpilhado');
  if (chartEstudoEmpilhado) chartEstudoEmpilhado.destroy();
  if (ctx1) {
    const datasets = m.examesOrd.map((ex, i) => ({
      label: ex,
      data: m.tecnicosOrd.map(t => (m.matrizTecEx[t] && m.matrizTecEx[t][ex]) || 0),
      backgroundColor: cores[i % cores.length],
      borderWidth: 1,
      borderColor: '#161b22'
    }));
    chartEstudoEmpilhado = new Chart(ctx1, {
      type: 'bar',
      data: { labels: m.tecnicosOrd, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom', labels: { color: textColor, boxWidth: 12 } },
          title: { display: true, text: 'Exames por Técnico (detalhado por Tipo)', color: textColor, font: { size: 14 } }
        },
        scales: {
          x: { stacked: true, ticks: { color: dimColor }, grid: { color: 'rgba(128,128,128,0.15)' } },
          y: { stacked: true, beginAtZero: true, ticks: { color: dimColor, precision: 0 }, grid: { color: 'rgba(128,128,128,0.15)' } }
        }
      }
    });
  }

  // 3. Ranking de Exames
  const ctx2 = document.getElementById('gEstudoExamesRanking');
  if (chartEstudoRanking) chartEstudoRanking.destroy();
  if (ctx2) {
    chartEstudoRanking = new Chart(ctx2, {
      type: 'bar',
      data: {
        labels: m.examesOrd,
        datasets: [{
          label: 'Quantidade',
          data: m.examesOrd.map(ex => m.porExame[ex] || 0),
          backgroundColor: m.examesOrd.map((_, i) => cores[i % cores.length]),
          borderWidth: 1
        }]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          title: { display: true, text: 'Ranking Geral de Exames Realizados', color: textColor, font: { size: 14 } }
        },
        scales: {
          x: { beginAtZero: true, ticks: { color: dimColor, precision: 0 }, grid: { color: 'rgba(128,128,128,0.15)' } },
          y: { ticks: { color: dimColor }, grid: { color: 'rgba(128,128,128,0.15)' } }
        }
      }
    });
  }
}

['estudoMes', 'estudoTecnico', 'estudoClinica'].forEach(id => {
  document.getElementById(id)?.addEventListener('change', () => atualizarAreaEstudo(false));
});

/* ===== EXPORTAR EXCEL DO ESTUDO (COM TODAS AS MATRIZES) ===== */
document.getElementById('btnEstudoExcel')?.addEventListener('click', async () => {
  const { mes, tec, cli, filtrados } = obterFiltradosEstudo();
  if (filtrados.length === 0) {
    alert('Nenhum registro no estudo para exportar.');
    return;
  }
  try {
    const res = await fetch('/api/estudo/exportar-excel', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Admin-Token': adminToken || ''
      },
      body: JSON.stringify({ registros: filtrados, mes, tecnico: tec, clinica: cli })
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.erro || 'Erro ao exportar Excel.');
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = mes ? `Estudo_${mes.replace('/', '_')}.xlsx` : 'Estudo_Completo.xlsx';
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  } catch (err) {
    mostrarMsg('Erro ao exportar estudo: ' + err.message, 'erro');
  }
});

/* ===== IMPRIMIR RELATÓRIO GERENCIAL DE ESTUDO ===== */
document.getElementById('btnEstudoImprimir')?.addEventListener('click', () => {
  const { mes, tec, cli, filtrados } = obterFiltradosEstudo();
  if (filtrados.length === 0) {
    alert('Nenhum registro para imprimir.');
    return;
  }
  const m = calcularMetricasGerenciais(filtrados);
  const periodo = escapeHtml(mes || 'Todos os meses');
  const fonte = escapeHtml(estudoFonteNome);

  const linhasDiaSem = m.porDiaSemana.map(d => {
    const pct = m.totalAtend ? ((d.atend / m.totalAtend) * 100).toFixed(1) + '%' : '0.0%';
    return `<tr><td style="text-align:left;font-weight:bold;">${d.nome}</td><td>${d.atend}</td><td>${d.adulto}</td><td>${d.pediatria}</td><td>${d.outras}</td><td>${d.exames}</td><td>${d.incid}</td><td>${pct}</td></tr>`;
  }).join('') + `<tr style="background:#fff8e1;font-weight:bold;"><td style="text-align:left;">TOTAL DO PERÍODO</td><td>${m.totalAtend}</td><td>${m.totalAdulto}</td><td>${m.totalPediatria}</td><td>${m.totalOutras}</td><td>${m.totalExames}</td><td>${m.totalIncid}</td><td>100.0%</td></tr>`;

  const colsTec = m.tecnicosOrd.map(t => `<th>${escapeHtml(t)}</th>`).join('');
  const linhasDiario = m.datasOrd.map(d => `<tr>
    <td style="text-align:left;font-weight:bold;">${d.labelData} (${d.diaSemanaCurto})</td>
    <td>${d.adulto}</td><td>${d.pediatria}</td>
    ${m.tecnicosOrd.map(t => `<td>${d.tec[t] ? d.tec[t].atend : 0}</td>`).join('')}
    <td><strong>${d.atend}</strong></td><td>${d.exames}</td><td>${d.incid}</td>
  </tr>`).join('') + `<tr style="background:#fff8e1;font-weight:bold;">
    <td style="text-align:left;">FECHAMENTO DO MÊS (TOTAL)</td>
    <td>${m.totalAdulto}</td><td>${m.totalPediatria}</td>
    ${m.tecnicosOrd.map(t => `<td>${m.porTecnico[t].atend}</td>`).join('')}
    <td>${m.totalAtend}</td><td>${m.totalExames}</td><td>${m.totalIncid}</td>
  </tr>`;

  const headCols = m.examesOrd.map(ex => `<th>${escapeHtml(ex)}</th>`).join('');
  const linhasMatriz = m.tecnicosOrd.map(t => {
    const tEx = m.porTecnico[t].exames || 0;
    const pct = m.totalExames ? ((tEx / m.totalExames) * 100).toFixed(1) + '%' : '0.0%';
    return `<tr>
      <td style="text-align:left;font-weight:bold;">${escapeHtml(t)}</td>
      ${m.examesOrd.map(ex => `<td>${(m.matrizTecEx[t] && m.matrizTecEx[t][ex]) || 0}</td>`).join('')}
      <td><strong>${tEx}</strong></td>
      <td>${m.porTecnico[t].incid || 0}</td>
      <td>${pct}</td>
    </tr>`;
  }).join('') + `<tr style="background:#fff8e1;font-weight:bold;">
    <td style="text-align:left;">TOTAL GERAL</td>
    ${m.examesOrd.map(ex => `<td>${m.porExame[ex] || 0}</td>`).join('')}
    <td>${m.totalExames}</td>
    <td>${m.totalIncid}</td>
    <td>100.0%</td>
  </tr>`;

  const html = `
    <!DOCTYPE html>
    <html lang="pt-BR">
    <head>
      <meta charset="UTF-8">
      <title>Relatório Gerencial — ${periodo}</title>
      <style>
        * { box-sizing: border-box; }
        body { font-family: Arial, sans-serif; margin: 18px; color: #1f2328; }
        .print-header { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
        .print-header img { width: 48px; height: 48px; object-fit: contain; }
        h1 { font-size: 18px; margin: 0 0 2px; color: #16233a; }
        .org { font-size: 12px; font-weight: 600; color: #444; margin: 0 0 4px; }
        h2 { font-size: 13px; margin: 18px 0 8px; border-bottom: 2px solid #c9a227; padding-bottom: 4px; color: #16233a; }
        .sub { font-size: 11px; color: #555; margin-bottom: 14px; }
        .cards { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; margin-bottom: 14px; }
        .card { border: 1px solid #d0d5dd; border-radius: 6px; padding: 8px; text-align: center; }
        .card span { display: block; font-size: 9px; color: #555; text-transform: uppercase; }
        .card strong { display: block; font-size: 18px; color: #16233a; margin-top: 2px; }
        table { width: 100%; border-collapse: collapse; font-size: 10px; margin-bottom: 14px; }
        th { background: #16233a; color: #fff; padding: 5px; border: 1px solid #16233a; text-align: center; }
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
          <h1>${escapeHtml(identidadeAtual?.titulo || 'UPA 24 H - Eugênio de Melo')} — Relatório Gerencial e Contabilidade</h1>
          <div class="org">${escapeHtml(identidadeAtual?.subtitulo || '')}</div>
          <div class="sub" style="margin-bottom:0;">
            Período: <strong>${periodo}</strong> · Fonte: <strong>${fonte}</strong>
            ${tec ? ' · Técnico: <strong>' + escapeHtml(tec) + '</strong>' : ''}
            ${cli ? ' · Clínica: <strong>' + escapeHtml(cli) + '</strong>' : ''}
            · Emitido em ${escapeHtml(new Date().toLocaleString('pt-BR'))}
          </div>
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
        <thead><tr><th style="text-align:left;">Dia da Semana</th><th>Atend.</th><th>Adulto</th><th>Pediatria</th><th>Outras</th><th>Exames</th><th>Incid.</th><th>%</th></tr></thead>
        <tbody>${linhasDiaSem}</tbody>
      </table>

      <h2>Rendimento Diário por Técnico (Fechamento do Mês)</h2>
      <table>
        <thead><tr><th style="text-align:left;">Data / Dia</th><th>Adulto</th><th>Pediatria</th>${colsTec}<th>Total Pac.</th><th>Exames</th><th>Incid.</th></tr></thead>
        <tbody>${linhasDiario}</tbody>
      </table>

      <h2>Matriz: Exames por Técnico (Técnico × Tipo de Exame)</h2>
      <table>
        <thead><tr><th style="text-align:left;">Técnico</th>${headCols}<th>Total Exames</th><th>Incid.</th><th>%</th></tr></thead>
        <tbody>${linhasMatriz}</tbody>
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
});

/* ===== ENCERRAMENTO / ARQUIVAMENTO ANUAL ===== */
function preencherAnosEncerrar() {
  const mesAtualTxt = document.getElementById('mesAtualLabel')?.textContent || '';
  const lblMes = document.getElementById('labelMesCorrente');
  if (lblMes && mesAtualTxt) lblMes.textContent = mesAtualTxt;

  const sel = document.getElementById('selectAnoEncerrar');
  if (!sel) return;
  const anos = [...new Set(
    registros
      .map(r => {
        const m = String(r.data || '').match(/(\d{2})\/(\d{4})/);
        return m ? m[2] : null;
      })
      .filter(Boolean)
  )].sort();

  while (sel.options.length > 1) sel.remove(1);
  anos.forEach(a => {
    const opt = document.createElement('option');
    opt.value = a;
    opt.textContent = a;
    sel.appendChild(opt);
  });
  if (anos.length > 0) sel.value = anos[0];
}

document.getElementById('btnBaixarZipAntes')?.addEventListener('click', () => {
  const ano = document.getElementById('selectAnoEncerrar')?.value;
  if (!ano) { alert('Selecione um ano.'); return; }
  baixarArquivoAutenticado('/api/exportar/ano-zip?ano=' + encodeURIComponent(ano), `Relatorios_Anual_${ano}.zip`);
});

document.getElementById('btnExecutarEncerramento')?.addEventListener('click', async () => {
  const ano = document.getElementById('selectAnoEncerrar')?.value;
  if (!ano) { alert('Selecione um ano para arquivar.'); return; }

  const confirm1 = confirm(
    `Arquivar e zerar o ano ${ano} do banco ativo?\n\n` +
    `O sistema vai salvar automaticamente:\n` +
    `1) Backup completo .db em data/backups/\n` +
    `2) Pacote .zip com todos os meses em Excel em data/arquivos/\n\n` +
    `Só depois disso os registros de ${ano} serão removidos do banco ativo.`
  );
  if (!confirm1) return;

  const confirm2 = prompt(`Para confirmar o arquivamento do ano ${ano}, digite ${ano}:`);
  if (confirm2 !== ano) {
    mostrarMsg('Arquivamento cancelado.', 'erro');
    return;
  }

  try {
    const res = await api('/api/admin/encerrar-ano', {
      method: 'POST',
      body: JSON.stringify({ ano })
    });
    await recarregarRegistros();
    preencherAnosEncerrar();
    atualizarAreaEstudo(true);
    mostrarMsg(
      `Ano ${res.ano} arquivado (${res.removidos} registros). Backup: ${res.backup_db} · ZIP salvo em data/arquivos/${res.arquivo_zip}`,
      'ok'
    );
  } catch (err) {
    mostrarMsg('Erro ao encerrar ano: ' + err.message, 'erro');
  }
});

/* ===== EMERGÊNCIA: LIMPAR TODOS OS REGISTROS DO MÊS CORRENTE ===== */
document.getElementById('btnLimparMesAtual')?.addEventListener('click', async () => {
  const mesAtual = document.getElementById('mesAtualLabel')?.textContent?.trim() || '';
  if (!mesAtual || !mesAtual.includes('/')) {
    alert('Não foi possível identificar o mês corrente.');
    return;
  }

  const ok1 = confirm(
    `🚨 ATENÇÃO — AÇÃO DE EMERGÊNCIA!\n\n` +
    `Isso vai APAGAR TODOS os registros do mês ${mesAtual} e reiniciar a contagem para Nº 1.\n` +
    `(Os cadastros de médicos, clínicas, exames e técnicos serão mantidos e um backup .db será criado antes.)\n\n` +
    `Deseja continuar?`
  );
  if (!ok1) return;

  const confirmTexto = prompt(`Para confirmar que deseja zerar o mês ${mesAtual}, digite APAGAR:`);
  if (!confirmTexto || confirmTexto.trim().toUpperCase() !== 'APAGAR') {
    mostrarMsg('Limpeza do mês cancelada.', 'erro');
    return;
  }

  try {
    const res = await api('/api/admin/limpar-mes', {
      method: 'POST',
      body: JSON.stringify({ mes: mesAtual })
    });
    await recarregarRegistros();
    preencherAnosEncerrar();
    atualizarAreaEstudo(true);
    mostrarMsg(
      `Mês ${res.mes} zerado (${res.removidos} registro(s) removidos). Próximo registro: Nº ${res.proximo_numero}. Backup de segurança: ${res.backup_db}`,
      'ok'
    );
  } catch (err) {
    mostrarMsg('Erro ao limpar mês: ' + err.message, 'erro');
  }
});

/* ===== ATUALIZAÇÃO VIA GITHUB (ADMIN) ===== */
let ultimaVersaoRemota = '';

document.getElementById('btnVerificarUpdate')?.addEventListener('click', async () => {
  const btnVer = document.getElementById('btnVerificarUpdate');
  const btnApl = document.getElementById('btnAplicarUpdate');
  const statusEl = document.getElementById('statusUpdateLabel');
  const notasEl = document.getElementById('notasUpdateBox');
  const versaoEl = document.getElementById('versaoInstaladaLabel');

  btnVer.disabled = true;
  btnVer.textContent = '⏳ Verificando...';
  statusEl.className = 'update-status';
  statusEl.textContent = 'Consultando GitHub...';
  notasEl.style.display = 'none';
  btnApl.disabled = true;

  try {
    const res = await api('/api/admin/verificar-atualizacao');
    if (versaoEl && res.versao_atual) versaoEl.textContent = res.versao_atual;
    if (res.disponivel) {
      ultimaVersaoRemota = res.versao_remota;
      statusEl.className = 'update-status disponivel';
      const seloSha = res.sha256_disponivel ? ' · 🛡️ SHA-256' : '';
      statusEl.textContent = `Nova versão disponível: ${res.versao_remota}${seloSha}!`;
      if (res.notas) {
        notasEl.textContent = res.notas;
        notasEl.style.display = 'block';
      }
      btnApl.disabled = false;
      mostrarMsg(`Atualização ${res.versao_remota} encontrada no GitHub!`, 'ok');
    } else {
      ultimaVersaoRemota = '';
      statusEl.textContent = `Você já está na versão mais recente (${res.versao_remota}).`;
      mostrarMsg('O sistema já está atualizado.', 'ok');
    }
  } catch (err) {
    statusEl.textContent = err.message;
    mostrarMsg(err.message, 'erro');
  } finally {
    btnVer.disabled = false;
    btnVer.textContent = '🔍 Verificar atualização';
  }
});

document.getElementById('btnAplicarUpdate')?.addEventListener('click', async () => {
  const alvo = ultimaVersaoRemota || 'mais recente';
  if (!confirm(
    `Atualizar o sistema para a versão ${alvo}?\n\n` +
    `Um backup automático do banco de pacientes será salvo em data/backups/ antes da atualização.\n` +
    `Seus dados em data/ não serão apagados.`
  )) return;

  const btnApl = document.getElementById('btnAplicarUpdate');
  const statusEl = document.getElementById('statusUpdateLabel');
  btnApl.disabled = true;
  btnApl.textContent = '⏳ Baixando e aplicando...';
  statusEl.textContent = 'Baixando atualização do GitHub...';

  try {
    const res = await api('/api/admin/atualizar', { method: 'POST', body: '{}' });
    statusEl.className = 'update-status disponivel';
    statusEl.textContent = res.mensagem + ' Feche o servidor e abra o atalho novamente.';
    await carregarBackupsPreUpdate();
    mostrarMsg(res.mensagem, 'ok');
    alert(
      `✅ ${res.mensagem}\n\n` +
      (res.backup_db ? `Backup preventivo: data/backups/${res.backup_db}\n\n` : '') +
      `Feche a janela do servidor (iniciar.bat) e abra o atalho novamente para usar a nova versão.`
    );
  } catch (err) {
    statusEl.textContent = 'Erro na atualização: ' + err.message;
    mostrarMsg('Erro ao atualizar: ' + err.message, 'erro');
    btnApl.disabled = false;
  } finally {
    btnApl.textContent = '⬇️ Atualizar agora';
  }
});

/* ===== MINI-RIS (DICOM WORKLIST) ===== */
function renderStatusMwl(mwl) {
  const badge = document.getElementById('badgeMwlStatus');
  const resumo = document.getElementById('mwlResumoInfo');
  if (!mwl || !badge) return;
  const cfg = mwl.config || {};

  if (mwl.rodando) {
    badge.className = 'badge-banco conectado';
    badge.textContent = `🟢 Ativo em ${cfg.host}:${cfg.porta} (${cfg.ae_title})`;
  } else if (mwl.erro) {
    badge.className = 'badge-banco';
    badge.textContent = `🔴 Erro: ${mwl.erro}`;
  } else {
    badge.className = 'badge-banco';
    badge.textContent = '⚪ Desativado';
  }

  if (resumo) {
    const ult = mwl.ultima_consulta ? ` · Última consulta do DR/CR: ${mwl.ultima_consulta} (${mwl.total_consultas} no total)` : ' · Nenhuma consulta recebida nesta sessão';
    resumo.innerHTML = `Compatível com <strong>Vieworks VXvue (DR)</strong> e <strong>Agfa CR 15-X / Agfa NX (CR)</strong>${escapeHtml(ult)}.`;
  }

  document.getElementById('mwlAtivo').value = cfg.ativo ? '1' : '0';
  document.getElementById('mwlHost').value = cfg.host === '0.0.0.0' ? '0.0.0.0' : '127.0.0.1';
  document.getElementById('mwlAeTitle').value = cfg.ae_title || 'UPAMWL';
  document.getElementById('mwlPorta').value = cfg.porta || 4006;
  document.getElementById('mwlModalidade').value = cfg.modalidade || 'AUTO';
  document.getElementById('mwlApenasPendentes').value = cfg.apenas_pendentes ? '1' : '0';
  document.getElementById('mwlSpsPorExame').value = cfg.sps_por_exame ? '1' : '0';
  document.getElementById('mwlRemoverAcentos').value = cfg.remover_acentos ? '1' : '0';
  const elRestr = document.getElementById('mwlModoRestrito');
  if (elRestr) elRestr.value = cfg.modo_restrito ? '1' : '0';

  const dr = cfg.perfil_dr || {};
  const cr = cfg.perfil_cr || {};
  const ipReal = mwl.ip_local || '127.0.0.1';
  const ipGuia = cfg.host === '0.0.0.0' ? ipReal : '127.0.0.1';
  const elIpReal = document.getElementById('guiaIpReal');
  if (elIpReal) elIpReal.textContent = ipReal;
  const elIpVx = document.getElementById('guiaIpVx');
  if (elIpVx) elIpVx.textContent = ipGuia;
  const elPortaVx = document.getElementById('guiaPortaVx');
  if (elPortaVx) elPortaVx.textContent = cfg.porta || 4006;
  const elAetVx = document.getElementById('guiaAetVx');
  if (elAetVx) elAetVx.textContent = cfg.ae_title || 'UPAMWL';

  const ulEv = document.getElementById('mwlEventosLista');
  if (ulEv) {
    const evs = mwl.eventos || [];
    if (evs.length === 0) {
      ulEv.innerHTML = '<li class="mwl-evento-vazio">Nenhuma conexão DICOM recebida nesta sessão.</li>';
    } else {
      ulEv.innerHTML = evs.map(ev =>
        `<li>[${escapeHtml(ev.hora)}] <strong>${escapeHtml(ev.tipo)}</strong> · AE=${escapeHtml(ev.calling_aet)} (${escapeHtml(ev.ip)}) — ${escapeHtml(ev.detalhe)}</li>`
      ).join('');
    }
  }
}

document.getElementById('btnAtualizarLogMwl')?.addEventListener('click', carregarConfigMwl);

document.getElementById('btnAbrirSimulador')?.addEventListener('click', async () => {
  const btn = document.getElementById('btnAbrirSimulador');
  btn.disabled = true;
  btn.textContent = '⏳ Iniciando simulador...';
  try {
    const res = await api('/api/admin/simulador/abrir', { method: 'POST', body: '{}' });
    // Preenche automaticamente os campos de diagnóstico para testar o simulador com 1 clique
    const elHost = document.getElementById('diagHostAlvo');
    const elPorta = document.getElementById('diagPortaAlvo');
    const elAe = document.getElementById('diagAeAlvo');
    if (elHost && !elHost.value.trim()) elHost.value = '127.0.0.1';
    if (elPorta && !elPorta.value.trim()) elPorta.value = String(res.dicom_port || 11112);
    if (elAe && !elAe.value.trim()) elAe.value = 'VXVUE';

    const aba = window.open(res.url, '_blank');
    if (!aba) {
      mostrarMsg(`Simulador iniciado em ${res.url} (permita pop-ups ou abra o endereço manualmente).`, 'ok');
    } else {
      mostrarMsg(`Simulador DR/CR aberto em ${res.url} (escuta C-ECHO na porta ${res.dicom_port}).`, 'ok');
    }
  } catch (err) {
    mostrarMsg('Erro ao iniciar simulador: ' + err.message, 'erro');
  } finally {
    btn.disabled = false;
    btn.textContent = '🖥️ Abrir Simulador DR/CR';
  }
});

document.getElementById('btnDiagnosticarMwl')?.addEventListener('click', async () => {
  const btn = document.getElementById('btnDiagnosticarMwl');
  const badge = document.getElementById('badgeDiagGeral');
  const lista = document.getElementById('mwlDiagResultados');
  const hostAlvo = document.getElementById('diagHostAlvo')?.value.trim() || '';
  const portaAlvo = document.getElementById('diagPortaAlvo')?.value.trim() || '';
  const aeAlvo = document.getElementById('diagAeAlvo')?.value.trim().toUpperCase() || '';

  btn.disabled = true;
  btn.textContent = '⏳ Testando...';
  badge.className = 'badge-diag amarelo';
  badge.textContent = '🟡 Testando conexão...';
  lista.innerHTML = '';

  try {
    const res = await api('/api/admin/mwl/diagnosticar', {
      method: 'POST',
      body: JSON.stringify({
        host_alvo: hostAlvo,
        porta_alvo: portaAlvo ? Number(portaAlvo) : null,
        ae_alvo: aeAlvo
      })
    });

    const temVermelho = (res.resultados || []).some(r => r.cor === 'vermelho');
    if (!temVermelho) {
      badge.className = 'badge-diag verde';
      badge.textContent = '🟢 Conexão OK';
    } else {
      badge.className = 'badge-diag vermelho';
      badge.textContent = '🔴 Falha detectada (Livro Digital ativo)';
    }

    const icones = { verde: '🟢', amarelo: '🟡', vermelho: '🔴' };
    lista.innerHTML = (res.resultados || []).map(r => `
      <li class="mwl-diag-item ${escapeHtml(r.cor)}">
        <strong>${icones[r.cor] || '⚪'} ${escapeHtml(r.alvo)}</strong>
        <span>${escapeHtml(r.diagnostico)}</span>
      </li>
    `).join('') + `
      <li class="mwl-diag-item verde">
        <strong>📘 Livro Digital (SQLite)</strong>
        <span>${escapeHtml(res.aviso_livro)}</span>
      </li>
    `;
    carregarConfigMwl();
  } catch (err) {
    badge.className = 'badge-diag vermelho';
    badge.textContent = '🔴 Erro no teste';
    lista.innerHTML = `<li class="mwl-diag-item vermelho"><strong>🔴 Erro</strong><span>${escapeHtml(err.message)}</span></li>`;
  } finally {
    btn.disabled = false;
    btn.textContent = '🩺 Testar Conexão';
  }
});

let equipamentosDicomCache = [];

function renderEquipamentosDicom(lista) {
  equipamentosDicomCache = Array.isArray(lista) ? lista : [];
  const ul = document.getElementById('listaEquipamentosDicom');
  if (!ul) return;
  if (!equipamentosDicomCache.length) {
    ul.innerHTML = '<li class="cadastro-item inativo"><span>Nenhum equipamento DICOM cadastrado.</span></li>';
    return;
  }
  ul.innerHTML = equipamentosDicomCache.map(eq => {
    const detalhes = [
      `AE: ${eq.calling_aet}`,
      eq.station_name ? `Estação: ${eq.station_name}` : '',
      eq.ip_permitido ? `IP: ${eq.ip_permitido}` : 'Qualquer IP',
      eq.codificacao && eq.codificacao !== 'HERDAR' ? `Cod: ${eq.codificacao}` : '',
      eq.sps_modo && eq.sps_modo !== 'HERDAR' ? `SPS: ${eq.sps_modo}` : ''
    ].filter(Boolean).join(' · ');
    return `
      <li class="cadastro-item ${eq.ativo ? '' : 'inativo'}" data-eq-id="${eq.id}">
        <span>
          <strong>${escapeHtml(eq.nome)}</strong>
          <span class="op-perfil-badge">${escapeHtml(eq.modalidade)}</span>
          <div style="font-size:11px;opacity:.78;margin-top:2px;">${escapeHtml(detalhes)}</div>
        </span>
        <div class="cadastro-acoes">
          ${eq.ip_permitido ? `<button type="button" data-eq-acao="testar" title="Testar conexão com este equipamento">🩺</button>` : ''}
          <button type="button" data-eq-acao="editar" title="Editar equipamento">✏️</button>
          <button type="button" data-eq-acao="toggle">${eq.ativo ? 'Desativar' : 'Reativar'}</button>
          <button type="button" data-eq-acao="excluir" class="btn-cad-excluir" title="Excluir equipamento">🗑️</button>
        </div>
      </li>
    `;
  }).join('');
}

function limparFormEquipamento() {
  const f = document.getElementById('formEquipamentoDicom');
  if (f) f.reset();
  const hid = document.getElementById('eqEditId');
  if (hid) hid.value = '';
  const btn = document.getElementById('btnSalvarEquipamento');
  if (btn) btn.textContent = '＋ Adicionar Equipamento';
  const btnCanc = document.getElementById('btnCancelarEditEq');
  if (btnCanc) btnCanc.style.display = 'none';
}

document.getElementById('btnCancelarEditEq')?.addEventListener('click', limparFormEquipamento);

document.getElementById('formEquipamentoDicom')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!adminAutenticado) return;
  const editId = document.getElementById('eqEditId')?.value || '';
  const payload = {
    nome: document.getElementById('eqNome').value.trim(),
    fabricante: document.getElementById('eqFabricante').value.trim(),
    modalidade: document.getElementById('eqModalidade').value,
    calling_aet: document.getElementById('eqCallingAet').value.trim().toUpperCase(),
    station_aet: document.getElementById('eqStationAet').value.trim().toUpperCase(),
    station_name: document.getElementById('eqStationName').value.trim(),
    ip_permitido: document.getElementById('eqIpPermitido').value.trim(),
    codificacao: document.getElementById('eqCodificacao').value,
    sps_modo: document.getElementById('eqSpsModo').value
  };
  try {
    const res = editId
      ? await api('/api/admin/mwl/equipamentos/' + editId, { method: 'PUT', body: JSON.stringify(payload) })
      : await api('/api/admin/mwl/equipamentos', { method: 'POST', body: JSON.stringify(payload) });
    renderEquipamentosDicom(res.equipamentos || []);
    limparFormEquipamento();
    mostrarMsg(editId ? 'Equipamento DICOM atualizado!' : 'Novo equipamento DICOM cadastrado!', 'ok');
  } catch (err) {
    mostrarMsg('Erro ao salvar equipamento: ' + err.message, 'erro');
  }
});

document.getElementById('listaEquipamentosDicom')?.addEventListener('click', async (e) => {
  const btn = e.target.closest('button[data-eq-acao]');
  if (!btn || !adminAutenticado) return;
  const li = btn.closest('li[data-eq-id]');
  if (!li) return;
  const id = Number(li.dataset.eqId);
  const eq = equipamentosDicomCache.find(x => x.id === id);
  if (!eq) return;
  const acao = btn.dataset.eqAcao;

  if (acao === 'editar') {
    document.getElementById('eqEditId').value = String(eq.id);
    document.getElementById('eqNome').value = eq.nome || '';
    document.getElementById('eqFabricante').value = eq.fabricante || '';
    document.getElementById('eqModalidade').value = eq.modalidade || 'DX';
    document.getElementById('eqCallingAet').value = eq.calling_aet || '';
    document.getElementById('eqStationAet').value = eq.station_aet || '';
    document.getElementById('eqStationName').value = eq.station_name || '';
    document.getElementById('eqIpPermitido').value = eq.ip_permitido || '';
    document.getElementById('eqCodificacao').value = eq.codificacao || 'HERDAR';
    document.getElementById('eqSpsModo').value = eq.sps_modo || 'HERDAR';
    document.getElementById('btnSalvarEquipamento').textContent = '💾 Salvar Alterações';
    document.getElementById('btnCancelarEditEq').style.display = 'inline-block';
    document.getElementById('eqNome').focus();
  } else if (acao === 'testar') {
    const elHost = document.getElementById('diagHostAlvo');
    const elPorta = document.getElementById('diagPortaAlvo');
    const elAe = document.getElementById('diagAeAlvo');
    if (elHost) elHost.value = eq.ip_permitido || '';
    if (elPorta) elPorta.value = '104';
    if (elAe) elAe.value = eq.station_aet || eq.calling_aet || '';
    document.getElementById('btnDiagnosticarMwl')?.click();
  } else if (acao === 'toggle') {
    try {
      const res = await api('/api/admin/mwl/equipamentos/' + id, {
        method: 'PUT',
        body: JSON.stringify({ ativo: !eq.ativo })
      });
      renderEquipamentosDicom(res.equipamentos || []);
      mostrarMsg(eq.ativo ? `Equipamento "${eq.nome}" desativado.` : `Equipamento "${eq.nome}" reativado.`, 'ok');
    } catch (err) {
      mostrarMsg(err.message, 'erro');
    }
  } else if (acao === 'excluir') {
    if (!confirm(`Excluir o equipamento DICOM "${eq.nome}" (${eq.calling_aet})?`)) return;
    try {
      const res = await api('/api/admin/mwl/equipamentos/' + id, { method: 'DELETE' });
      renderEquipamentosDicom(res.equipamentos || []);
      mostrarMsg(`Equipamento "${eq.nome}" excluído.`, 'ok');
    } catch (err) {
      mostrarMsg(err.message, 'erro');
    }
  }
});

async function carregarConfigMwl() {
  try {
    const res = await api('/api/admin/mwl/config');
    renderStatusMwl(res.mwl);
    if (res.equipamentos) renderEquipamentosDicom(res.equipamentos);
  } catch (err) {
    mostrarMsg('Erro ao carregar configuração Mini-RIS: ' + err.message, 'erro');
  }
}

document.getElementById('formMwlConfig')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const payload = {
    ativo: document.getElementById('mwlAtivo').value === '1',
    host: document.getElementById('mwlHost').value,
    ae_title: document.getElementById('mwlAeTitle').value.trim().toUpperCase(),
    porta: Number(document.getElementById('mwlPorta').value),
    modalidade: document.getElementById('mwlModalidade').value,
    apenas_pendentes: document.getElementById('mwlApenasPendentes').value === '1',
    sps_por_exame: document.getElementById('mwlSpsPorExame').value === '1',
    remover_acentos: document.getElementById('mwlRemoverAcentos').value === '1',
    modo_restrito: document.getElementById('mwlModoRestrito')?.value === '1'
  };
  try {
    const res = await api('/api/admin/mwl/config', {
      method: 'PUT',
      body: JSON.stringify(payload)
    });
    renderStatusMwl(res.mwl);
    if (res.equipamentos) renderEquipamentosDicom(res.equipamentos);
    mostrarMsg('Configuração do servidor Mini-RIS salva e aplicada!', 'ok');
  } catch (err) {
    mostrarMsg('Erro ao salvar Mini-RIS: ' + err.message, 'erro');
  }
});

/* ===== IDENTIDADE VISUAL (TÍTULO, LOGOTIPO 256x256 E ID PACS) ===== */
document.getElementById('formIdentidade')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const titulo = document.getElementById('identTitulo').value.trim();
  const subtitulo = document.getElementById('identSubtitulo').value.trim();
  if (!titulo) return;
  const payload = {
    titulo,
    subtitulo,
    pacs_id_ativo: document.getElementById('identPacsAtivo')?.value === '1',
    pacs_id_sigla: (document.getElementById('identPacsSigla')?.value || '').trim().toUpperCase(),
    pacs_id_incluir_clinica: document.getElementById('identPacsClinica')?.value === '1',
    pacs_id_incluir_data: document.getElementById('identPacsData')?.value === '1'
  };
  try {
    const res = await api('/api/admin/identidade', {
      method: 'PUT',
      body: JSON.stringify(payload)
    });
    aplicarIdentidade(res.identidade, false);
    await recarregarRegistros();
    mostrarMsg('Identidade visual e formato do ID PACS atualizados com sucesso!', 'ok');
  } catch (err) {
    mostrarMsg('Erro ao salvar identidade: ' + err.message, 'erro');
  }
});

function redimensionarLogoParaPng256(file) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      try {
        const size = 256;
        const canvas = document.createElement('canvas');
        canvas.width = size;
        canvas.height = size;
        const ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, size, size);
        const escala = Math.min(size / img.width, size / img.height);
        const w = img.width * escala;
        const h = img.height * escala;
        ctx.drawImage(img, (size - w) / 2, (size - h) / 2, w, h);
        canvas.toBlob(blob => {
          URL.revokeObjectURL(url);
          if (!blob) reject(new Error('Falha ao converter logotipo para PNG.'));
          else resolve(blob);
        }, 'image/png');
      } catch (err) {
        URL.revokeObjectURL(url);
        reject(err);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error('Não foi possível ler a imagem selecionada.'));
    };
    img.src = url;
  });
}

document.getElementById('inputLogoUpload')?.addEventListener('change', async (e) => {
  const file = e.target.files?.[0];
  e.target.value = '';
  if (!file) return;
  try {
    const pngBlob = await redimensionarLogoParaPng256(file);
    const buffer = await pngBlob.arrayBuffer();
    const res = await fetch('/api/admin/identidade/logo', {
      method: 'POST',
      headers: {
        'Content-Type': 'image/png',
        'X-Admin-Token': adminToken || ''
      },
      body: buffer
    });
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.erro || 'Erro ao enviar logotipo.');
    aplicarIdentidade(data.identidade, true);
    mostrarMsg('Logotipo atualizado (padronizado em 256×256px PNG)!', 'ok');
  } catch (err) {
    mostrarMsg('Erro ao enviar logotipo: ' + err.message, 'erro');
  }
});

document.getElementById('btnRestaurarLogo')?.addEventListener('click', async () => {
  if (!confirm('Restaurar o logotipo padrão?')) return;
  try {
    const res = await api('/api/admin/identidade/logo', { method: 'DELETE' });
    aplicarIdentidade(res.identidade, true);
    mostrarMsg('Logotipo padrão restaurado.', 'ok');
  } catch (err) {
    mostrarMsg('Erro ao restaurar logotipo: ' + err.message, 'erro');
  }
});

/* ===== AUDITORIA DE EVENTOS (ETAPA 3) ===== */
async function carregarAuditoria() {
  const ul = document.getElementById('listaAuditoriaEventos');
  if (!ul || !adminAutenticado) return;
  try {
    const res = await api('/api/admin/auditoria?limit=80');
    const evs = res.eventos || [];
    if (evs.length === 0) {
      ul.innerHTML = '<li class="mwl-evento-vazio">Nenhum evento de auditoria registrado ainda.</li>';
      return;
    }
    ul.innerHTML = evs.map(ev =>
      `<li>[${escapeHtml(ev.data_hora)}] <strong>${escapeHtml(ev.acao)}</strong>` +
      `${ev.registro_id ? ' (ID #' + ev.registro_id + ')' : ''}` +
      `${ev.operador ? ' · ' + escapeHtml(ev.operador) : ''} — ${escapeHtml(ev.detalhes)}</li>`
    ).join('');
  } catch (err) {
    ul.innerHTML = `<li class="mwl-evento-vazio">Erro ao carregar auditoria: ${escapeHtml(err.message)}</li>`;
  }
}

document.getElementById('btnAtualizarAuditoria')?.addEventListener('click', carregarAuditoria);

/* ===== BACKUPS PRÉ-ATUALIZAÇÃO (RESTAURAÇÃO) ===== */
async function carregarBackupsPreUpdate() {
  const sel = document.getElementById('selectBackupPreUpdate');
  if (!sel || !adminAutenticado) return;
  try {
    const res = await api('/api/admin/backups/pre-update');
    const lista = res.backups || [];
    if (!lista.length) {
      sel.innerHTML = '<option value="">— Nenhum backup em data/backups/pre-update/ —</option>';
      return;
    }
    sel.innerHTML = lista.map(b =>
      `<option value="${escapeHtml(b.arquivo)}">${escapeHtml(b.data)} · ${escapeHtml(b.arquivo)} (${b.tamanho_kb} KB${b.tem_sha256 ? ' · SHA-256' : ''})</option>`
    ).join('');
  } catch (err) {
    sel.innerHTML = `<option value="">Erro ao listar backups: ${escapeHtml(err.message)}</option>`;
  }
}

document.getElementById('btnAtualizarListaPreUpdate')?.addEventListener('click', carregarBackupsPreUpdate);

document.getElementById('btnRestaurarPreUpdate')?.addEventListener('click', async () => {
  const sel = document.getElementById('selectBackupPreUpdate');
  const arquivo = sel?.value || '';
  if (!arquivo) {
    mostrarMsg('Nenhum backup pré-atualização selecionado para restaurar.', 'erro');
    return;
  }
  if (!confirm(
    `Restaurar o banco de dados a partir de "${arquivo}"?\n\n` +
    `O banco atual será salvo como cópia de segurança em data/backups/pre-update/ antes da restauração.`
  )) return;

  try {
    const res = await api('/api/admin/backups/restaurar', {
      method: 'POST',
      body: JSON.stringify({ arquivo })
    });
    mostrarMsg(res.mensagem || 'Backup restaurado com sucesso!', 'ok');
    await recarregarRegistros();
    await recarregarCadastros();
    await carregarBackupsPreUpdate();
    await carregarAuditoria();
  } catch (err) {
    mostrarMsg('Erro ao restaurar backup: ' + err.message, 'erro');
  }
});

/* ===== CONTROLE DE PLANTÃO & OPERADORES (ADMIN) ===== */
async function carregarAdminPlantao() {
  if (!adminAutenticado) return;
  try {
    const res = await api('/api/admin/plantao');
    const cfg = res.config || { exigir_login: false, duracao_horas: 24, exigir_admin_excluir: false };
    plantaoConfig = cfg;
    atualizarBarraPlantao();

    const selEx = document.getElementById('plantaoExigirLogin');
    const selDur = document.getElementById('plantaoDuracaoHoras');
    const selAdm = document.getElementById('plantaoExigirAdminExcluir');
    if (selEx) selEx.value = cfg.exigir_login ? '1' : '0';
    if (selDur) selDur.value = String(cfg.duracao_horas || 24);
    if (selAdm) selAdm.value = cfg.exigir_admin_excluir ? '1' : '0';

    renderListaOperadores(res.operadores || []);
  } catch (err) {
    mostrarMsg('Erro ao carregar configurações de plantão: ' + err.message, 'erro');
  }
}

function renderListaOperadores(lista) {
  const ul = document.getElementById('listaOperadores');
  if (!ul) return;
  if (!lista.length) {
    ul.innerHTML = '<li class="cadastro-item inativo"><span>Nenhum operador cadastrado ainda.</span></li>';
    return;
  }
  ul.innerHTML = lista.map(op => {
    const labelPerfil = op.perfil === 'TECNICO' ? 'TÉCNICO' : 'RECEPÇÃO';
    return `
      <li class="cadastro-item ${op.ativo ? '' : 'inativo'}" data-op-id="${op.id}" data-op-usuario="${escapeHtml(op.usuario)}" data-op-nome="${escapeHtml(op.nome)}" data-op-ativo="${op.ativo ? '1' : '0'}">
        <span>
          <strong>${escapeHtml(op.nome)}</strong>
          <small style="opacity:.75;">(@${escapeHtml(op.usuario)})</small>
          <span class="op-perfil-badge">${labelPerfil}</span>
        </span>
        <div class="cadastro-acoes">
          <button type="button" data-op-acao="pin" title="Redefinir PIN/Senha">🔑</button>
          <button type="button" data-op-acao="toggle">${op.ativo ? 'Desativar' : 'Reativar'}</button>
          <button type="button" data-op-acao="excluir" class="btn-cad-excluir" title="Excluir operador">🗑️</button>
        </div>
      </li>
    `;
  }).join('');
}

document.getElementById('formPlantaoConfig')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!adminAutenticado) return;
  try {
    const res = await api('/api/admin/plantao/config', {
      method: 'PUT',
      body: JSON.stringify({
        exigir_login: document.getElementById('plantaoExigirLogin').value === '1',
        duracao_horas: Number(document.getElementById('plantaoDuracaoHoras').value || 24),
        exigir_admin_excluir: document.getElementById('plantaoExigirAdminExcluir').value === '1'
      })
    });
    plantaoConfig = res.config;
    atualizarBarraPlantao();
    mostrarMsg(
      plantaoConfig.exigir_login
        ? `Login de Plantão ATIVADO (sessão de ${plantaoConfig.duracao_horas}h). CR/DR continuam livres via DICOM.`
        : 'Login de Plantão DESATIVADO (modo estação livre).',
      'ok'
    );
  } catch (err) {
    mostrarMsg(err.message, 'erro');
    carregarAdminPlantao();
  }
});

document.getElementById('formNovoOperador')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!adminAutenticado) return;
  const usuario = document.getElementById('opUsuario').value.trim().toLowerCase();
  const nome = document.getElementById('opNome').value.trim().toUpperCase();
  const perfil = document.getElementById('opPerfil').value;
  const senha = document.getElementById('opSenha').value;
  try {
    await api('/api/admin/operadores', {
      method: 'POST',
      body: JSON.stringify({ usuario, nome, perfil, senha })
    });
    e.target.reset();
    await carregarAdminPlantao();
    mostrarMsg(`Operador "${nome}" (@${usuario}) cadastrado com sucesso.`, 'ok');
  } catch (err) {
    mostrarMsg(err.message, 'erro');
  }
});

document.getElementById('listaOperadores')?.addEventListener('click', async (e) => {
  const btn = e.target.closest('button[data-op-acao]');
  if (!btn || !adminAutenticado) return;
  const li = btn.closest('li[data-op-id]');
  if (!li) return;
  const id = Number(li.dataset.opId);
  const acao = btn.dataset.opAcao;
  const nome = li.dataset.opNome || '';

  if (acao === 'toggle') {
    const ativoAtual = li.dataset.opAtivo === '1';
    try {
      await api('/api/admin/operadores/' + id, {
        method: 'PUT',
        body: JSON.stringify({ ativo: !ativoAtual })
      });
      await carregarAdminPlantao();
      mostrarMsg(ativoAtual ? `Operador "${nome}" desativado.` : `Operador "${nome}" reativado.`, 'ok');
    } catch (err) {
      mostrarMsg(err.message, 'erro');
    }
  } else if (acao === 'pin') {
    const novoPin = prompt(`Novo PIN/senha para "${nome}" (mín. 4 caracteres):`);
    if (novoPin === null) return;
    if (novoPin.trim().length < 4) {
      mostrarMsg('O PIN/senha deve ter pelo menos 4 caracteres.', 'erro');
      return;
    }
    try {
      await api('/api/admin/operadores/' + id, {
        method: 'PUT',
        body: JSON.stringify({ senha: novoPin.trim() })
      });
      mostrarMsg(`PIN/senha de "${nome}" atualizado. Sessões anteriores foram revogadas.`, 'ok');
    } catch (err) {
      mostrarMsg(err.message, 'erro');
    }
  } else if (acao === 'excluir') {
    if (!confirm(`Excluir permanentemente o operador "${nome}"?`)) return;
    try {
      await api('/api/admin/operadores/' + id, { method: 'DELETE' });
      await carregarAdminPlantao();
      mostrarMsg(`Operador "${nome}" excluído.`, 'ok');
    } catch (err) {
      mostrarMsg(err.message, 'erro');
    }
  }
});
