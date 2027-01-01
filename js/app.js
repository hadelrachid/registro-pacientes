/* =========================================================
   Clínica Radiológica — app.js (SQLite Local via API)
   Lógica principal: registro com multi-exames e técnico
   editável, consulta, edição, exclusão lógica, painel
   Admin protegido por senha, backups e temas.
   ========================================================= */

/* ===== ESTADO GLOBAL (compartilhado com dashboard.js) ===== */
let conectado = false;
let registros = [];
let identidadeAtual = {
  titulo: 'UPA 24 H - Eugênio de Melo',
  subtitulo: 'Prefeitura de São José dos Campos/SP',
  logo_custom: false,
  pacs_id_ativo: true,
  pacs_id_sigla: 'EM',
  pacs_id_incluir_clinica: true,
  pacs_id_incluir_data: true
};
let cadastrosAtivos = { medico: [], clinica: [], exame: [], tecnico: [] };
let cadastrosTodos = { medico: [], clinica: [], exame: [], tecnico: [] };
let examesSelecionadosForm = [];
let editandoId = null;
let adminToken = '';
try { adminToken = sessionStorage.getItem('adminTokenRadiologia') || ''; } catch (e) {}
let adminAutenticado = false;
let adminSenhaPadrao = true;

let operadorToken = '';
try { operadorToken = localStorage.getItem('operadorTokenRadiologia') || ''; } catch (e) {}
let operadorAtual = null;
let plantaoConfig = { exigir_login: false, duracao_horas: 24, exigir_admin_excluir: false };

/* ===== ELEMENTOS ===== */
const badgeBanco = document.getElementById('badgeBanco');
const infoBackup = document.getElementById('infoBackup');
const btnBackupAgora = document.getElementById('btnBackupAgora');
const btnBaixarDb = document.getElementById('btnBaixarDb');
const aviso = document.getElementById('aviso');
const msg = document.getElementById('msg');
const form = document.getElementById('formulario');
const btnEnviar = document.getElementById('btnEnviar');
const dataHora = document.getElementById('dataHora');
const numero = document.getElementById('numero');
const mesAtualLabel = document.getElementById('mesAtualLabel');
const busca = document.getElementById('busca');
const filtroMes = document.getElementById('filtroMes');
const filtroTecnico = document.getElementById('filtroTecnico');
const filtroClinica = document.getElementById('filtroClinica');
const corpo = document.getElementById('corpo');
const totalEl = document.getElementById('total');
const exibindoEl = document.getElementById('exibindo');
const telaRegistro = document.getElementById('telaRegistro');
const telaConsulta = document.getElementById('telaConsulta');
const telaDashboard = document.getElementById('telaDashboard');
const telaCadastros = document.getElementById('telaCadastros');

const examesMultiBox = document.getElementById('examesMultiBox');
const btnToggleExames = document.getElementById('btnToggleExames');
const btnFecharExames = document.getElementById('btnFecharExames');
const contadorExames = document.getElementById('contadorExames');
const resumoPainelExames = document.getElementById('resumoPainelExames');
const examesSelecionadosEl = document.getElementById('examesSelecionados');
const examesCatTabsEl = document.getElementById('examesCatTabs');
const examesOpcoesEl = document.getElementById('examesOpcoes');
const filtroExamesForm = document.getElementById('filtroExamesForm');
const btnLimparExames = document.getElementById('btnLimparExames');
const incidenciasInput = document.getElementById('incidencias');

const comboTecnicoWrap = document.getElementById('comboTecnicoWrap');
const tecnicoInput = document.getElementById('tecnico');
const btnComboTecnico = document.getElementById('btnComboTecnico');
const menuTecnicos = document.getElementById('menuTecnicos');

const adminLoginBox = document.getElementById('adminLoginBox');
const adminPainelBox = document.getElementById('adminPainelBox');
const formAdminLogin = document.getElementById('formAdminLogin');
const adminSenhaInput = document.getElementById('adminSenhaInput');
const dicaSenhaPadrao = document.getElementById('dicaSenhaPadrao');
const btnToggleTrocarSenha = document.getElementById('btnToggleTrocarSenha');
const formTrocarSenha = document.getElementById('formTrocarSenha');
const btnAdminSair = document.getElementById('btnAdminSair');

/* ===== COMUNICAÇÃO COM A API ===== */
async function api(url, opts = {}) {
  const headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
  if (adminToken) headers['X-Admin-Token'] = adminToken;
  if (operadorToken) headers['X-Operador-Token'] = operadorToken;
  const res = await fetch(url, { ...opts, headers });
  let data = null;
  try {
    data = await res.json();
  } catch (e) {
    throw new Error('Resposta inválida do servidor (HTTP ' + res.status + ').');
  }
  if (res.status === 401 && data && data.requer_plantao) {
    definirOperadorSessao('', null);
    abrirModalPlantao();
  } else if (res.status === 401 && adminAutenticado) {
    definirAdminSessao('', false);
  }
  if (!res.ok || !data.ok) {
    throw new Error((data && data.erro) || ('Erro HTTP ' + res.status));
  }
  return data;
}

async function baixarArquivoAutenticado(url, nomeFallback = 'download') {
  try {
    const headers = {};
    if (adminToken) headers['X-Admin-Token'] = adminToken;
    if (operadorToken) headers['X-Operador-Token'] = operadorToken;
    const res = await fetch(url, { headers });
    if (!res.ok) {
      let msgErro = 'Erro ao baixar arquivo (HTTP ' + res.status + ').';
      try {
        const j = await res.json();
        if (j && j.requer_plantao) {
          definirOperadorSessao('', null);
          abrirModalPlantao();
        }
        if (j && j.erro) msgErro = j.erro;
      } catch (e) {}
      mostrarMsg(msgErro, 'erro');
      return;
    }
    const blob = await res.blob();
    const disp = res.headers.get('Content-Disposition') || '';
    const mNome = disp.match(/filename="([^"]+)"/i);
    const nome = (mNome && mNome[1]) || nomeFallback;
    const blobUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = nome;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
  } catch (err) {
    mostrarMsg('Falha no download: ' + err.message, 'erro');
  }
}

function mostrarMsg(texto, tipo = 'ok') {
  msg.className = 'msg ' + tipo;
  msg.textContent = texto;
}
function limparMsg() {
  msg.className = 'msg';
  msg.textContent = '';
}

/* ===== STATUS DO BANCO E BACKUPS ===== */
function atualizarInfoBackup(backups) {
  if (!backups || !backups.ultimo) {
    infoBackup.textContent = 'Nenhum backup registrado ainda';
    return;
  }
  infoBackup.textContent =
    `Último backup: ${backups.ultimo.data} (${backups.ultimo.tamanho_kb} KB · ${backups.total} salvos)`;
}

function setStatusConectado(statusData) {
  conectado = true;
  badgeBanco.classList.add('conectado');
  badgeBanco.textContent = `🟢 SQLite conectado (${statusData.banco})`;
  aviso.classList.remove('visivel');
  btnEnviar.disabled = false;
  btnBackupAgora.disabled = false;
  btnBaixarDb.disabled = false;
  numero.textContent = statusData.proximo_numero;
  if (mesAtualLabel && statusData.mes_atual) mesAtualLabel.textContent = statusData.mes_atual;
  atualizarInfoBackup(statusData.backups);
}

function setStatusDesconectado() {
  conectado = false;
  badgeBanco.classList.remove('conectado');
  badgeBanco.textContent = '🔴 Servidor SQLite desconectado';
  infoBackup.textContent = 'Execute iniciar.bat para iniciar o sistema';
  aviso.classList.add('visivel');
  btnEnviar.disabled = true;
  btnBackupAgora.disabled = true;
  btnBaixarDb.disabled = true;
  corpo.innerHTML = '<tr><td colspan="10" class="vazio">Servidor local desconectado. Abra pelo arquivo iniciar.bat.</td></tr>';
}

/* ===== ADMIN SESSÃO ===== */
function definirAdminSessao(token, autenticado) {
  adminToken = token || '';
  adminAutenticado = !!autenticado;
  try {
    if (adminToken) sessionStorage.setItem('adminTokenRadiologia', adminToken);
    else sessionStorage.removeItem('adminTokenRadiologia');
  } catch (e) {}
  atualizarTelaAdmin();
}

function atualizarTelaAdmin() {
  adminLoginBox.style.display = adminAutenticado ? 'none' : 'block';
  adminPainelBox.style.display = adminAutenticado ? 'block' : 'none';
  dicaSenhaPadrao.style.display = adminSenhaPadrao ? 'block' : 'none';
  if (!adminAutenticado) {
    formTrocarSenha.style.display = 'none';
  } else if (adminSenhaPadrao) {
    formTrocarSenha.style.display = 'grid';
    mostrarMsg('Por segurança, altere a senha padrão (1234) antes de usar as funções administrativas.', 'erro');
  }
}

/* ===== IDENTIDADE VISUAL DINÂMICA ===== */
function aplicarIdentidade(ident, bustLogo = false) {
  if (!ident) return;
  identidadeAtual = { ...identidadeAtual, ...ident };
  const h1 = document.getElementById('headerTitulo');
  const sub = document.getElementById('headerSubtitulo');
  if (h1) h1.textContent = identidadeAtual.titulo;
  if (sub) sub.textContent = identidadeAtual.subtitulo;
  document.title = identidadeAtual.subtitulo
    ? `${identidadeAtual.titulo} — ${identidadeAtual.subtitulo}`
    : identidadeAtual.titulo;

  const inputTit = document.getElementById('identTitulo');
  const inputSub = document.getElementById('identSubtitulo');
  if (inputTit) inputTit.value = identidadeAtual.titulo;
  if (inputSub) inputSub.value = identidadeAtual.subtitulo;

  const selPacsAt = document.getElementById('identPacsAtivo');
  const inPacsSig = document.getElementById('identPacsSigla');
  const selPacsCli = document.getElementById('identPacsClinica');
  const selPacsDt = document.getElementById('identPacsData');
  if (selPacsAt) selPacsAt.value = identidadeAtual.pacs_id_ativo !== false ? '1' : '0';
  if (inPacsSig) inPacsSig.value = identidadeAtual.pacs_id_sigla ?? 'EM';
  if (selPacsCli) selPacsCli.value = identidadeAtual.pacs_id_incluir_clinica !== false ? '1' : '0';
  if (selPacsDt) selPacsDt.value = identidadeAtual.pacs_id_incluir_data !== false ? '1' : '0';
  atualizarPreviewIdPacsForm();
  atualizarPreviewIdPacsAdmin();

  if (bustLogo) {
    const urlLogo = '/api/logo?v=' + Date.now();
    const imgHeader = document.getElementById('headerLogo');
    const imgPrev = document.getElementById('previewLogoAdmin');
    const fav = document.getElementById('faviconLink');
    if (imgHeader) imgHeader.src = urlLogo;
    if (imgPrev) imgPrev.src = urlLogo;
    if (fav) fav.href = urlLogo;
  }
}

/* ===== SESSÃO DE PLANTÃO (OPERADOR) ===== */
const plantaoBar = document.getElementById('plantaoBar');
const plantaoBadge = document.getElementById('plantaoBadge');
const btnAbrirLoginPlantao = document.getElementById('btnAbrirLoginPlantao');
const btnSairPlantao = document.getElementById('btnSairPlantao');
const modalPlantao = document.getElementById('modalPlantao');
const formPlantaoLogin = document.getElementById('formPlantaoLogin');
const plantaoUsuarioInput = document.getElementById('plantaoUsuarioInput');
const plantaoSenhaInput = document.getElementById('plantaoSenhaInput');
const modalPlantaoErro = document.getElementById('modalPlantaoErro');
const btnFecharModalPlantao = document.getElementById('btnFecharModalPlantao');

function definirOperadorSessao(token, operador) {
  operadorToken = token || '';
  operadorAtual = operador || null;
  try {
    if (operadorToken) localStorage.setItem('operadorTokenRadiologia', operadorToken);
    else localStorage.removeItem('operadorTokenRadiologia');
  } catch (e) {}
  atualizarBarraPlantao();
}

function aplicarTecnicoDoPlantao() {
  if (operadorAtual && operadorAtual.perfil === 'TECNICO' && tecnicoInput && !tecnicoInput.value.trim()) {
    tecnicoInput.value = operadorAtual.nome;
  }
}

function atualizarBarraPlantao() {
  if (!plantaoBar) return;
  const exigir = !!plantaoConfig.exigir_login;
  if (!exigir && !operadorAtual) {
    plantaoBar.style.display = 'none';
    return;
  }
  plantaoBar.style.display = 'flex';
  if (operadorAtual) {
    const labelPerfil = operadorAtual.perfil === 'TECNICO' ? 'Técnico' : 'Recepção';
    plantaoBadge.classList.add('ativo');
    plantaoBadge.textContent = `🪪 Plantão ativo: ${operadorAtual.nome} (${labelPerfil})`;
    btnAbrirLoginPlantao.textContent = '🔄 Trocar Plantonista';
    btnSairPlantao.style.display = 'inline-block';
    aplicarTecnicoDoPlantao();
  } else {
    plantaoBadge.classList.remove('ativo');
    plantaoBadge.textContent = '🔒 Login de Plantão ativo — Nenhum operador identificado';
    btnAbrirLoginPlantao.textContent = '🔑 Iniciar Plantão';
    btnSairPlantao.style.display = 'none';
  }
}

function abrirModalPlantao() {
  if (!modalPlantao) return;
  if (modalPlantaoErro) { modalPlantaoErro.style.display = 'none'; modalPlantaoErro.textContent = ''; }
  modalPlantao.style.display = 'flex';
  setTimeout(() => plantaoUsuarioInput?.focus(), 40);
}

function fecharModalPlantao() {
  if (modalPlantao) modalPlantao.style.display = 'none';
}

btnAbrirLoginPlantao?.addEventListener('click', abrirModalPlantao);
btnFecharModalPlantao?.addEventListener('click', fecharModalPlantao);

formPlantaoLogin?.addEventListener('submit', async (e) => {
  e.preventDefault();
  if (modalPlantaoErro) { modalPlantaoErro.style.display = 'none'; modalPlantaoErro.textContent = ''; }
  try {
    const res = await api('/api/plantao/login', {
      method: 'POST',
      body: JSON.stringify({
        usuario: plantaoUsuarioInput.value.trim(),
        senha: plantaoSenhaInput.value
      })
    });
    plantaoSenhaInput.value = '';
    definirOperadorSessao(res.token, res.operador);
    fecharModalPlantao();
    if (res.operador?.perfil === 'TECNICO' && tecnicoInput) {
      tecnicoInput.value = res.operador.nome;
    }
    await recarregarRegistros();
    mostrarMsg(`Plantão iniciado para ${res.operador.nome} (sessão válida por ${res.duracao_horas}h).`, 'ok');
  } catch (err) {
    if (modalPlantaoErro) {
      modalPlantaoErro.textContent = err.message;
      modalPlantaoErro.style.display = 'block';
    }
  }
});

btnSairPlantao?.addEventListener('click', async () => {
  try {
    await api('/api/plantao/logout', { method: 'POST', body: '{}' });
  } catch (e) {}
  definirOperadorSessao('', null);
  if (plantaoConfig.exigir_login && !adminAutenticado) {
    registros = [];
    totalEl.textContent = '0';
    render();
    abrirModalPlantao();
  }
  mostrarMsg('Plantão encerrado nesta estação.', 'ok');
});

/* ===== CARREGAMENTO INICIAL ===== */
async function carregarTudo() {
  try {
    const [statusData, identData, adminData, plantaoData, cadAtivosData, cadTodosData] = await Promise.all([
      api('/api/status'),
      api('/api/identidade'),
      api('/api/admin/status'),
      api('/api/plantao/status'),
      api('/api/cadastros'),
      api('/api/cadastros?todos=1')
    ]);

    setStatusConectado(statusData);
    aplicarIdentidade(identData.identidade, false);
    adminSenhaPadrao = !!adminData.senha_padrao;
    definirAdminSessao(adminData.autenticado ? adminToken : '', adminData.autenticado);

    plantaoConfig = plantaoData.config || { exigir_login: false, duracao_horas: 24, exigir_admin_excluir: false };
    definirOperadorSessao(plantaoData.autenticado ? operadorToken : '', plantaoData.operador || null);

    cadastrosAtivos = cadAtivosData.cadastros;
    cadastrosTodos = cadTodosData.cadastros;
    preencherSelects();
    renderMultiExames();
    renderCadastros();

    const podeLerRegistros = !plantaoConfig.exigir_login || plantaoData.autenticado || adminData.autenticado;
    if (podeLerRegistros) {
      const regData = await api('/api/registros');
      registros = regData.registros;
      numero.textContent = regData.proximo_numero;
      totalEl.textContent = registros.length;
    } else {
      registros = [];
      totalEl.textContent = '0';
      abrirModalPlantao();
    }

    preencherFiltros();
    render();

    if (typeof preencherFiltrosDash === 'function') {
      preencherFiltrosDash();
      calcularDashboard();
    }
  } catch (err) {
    setStatusDesconectado();
  }
}

async function recarregarRegistros() {
  const regData = await api('/api/registros');
  registros = regData.registros;
  numero.textContent = regData.proximo_numero;
  if (mesAtualLabel && regData.mes_atual) mesAtualLabel.textContent = regData.mes_atual;
  totalEl.textContent = registros.length;
  preencherFiltros();
  render();
  if (typeof preencherFiltrosDash === 'function') {
    preencherFiltrosDash();
    calcularDashboard();
  }
  if (typeof atualizarAreaEstudo === 'function' && document.getElementById('subabaEstudo')?.classList.contains('ativa')) {
    atualizarAreaEstudo(false);
  }
}

async function recarregarCadastros() {
  const [ativosData, todosData] = await Promise.all([
    api('/api/cadastros'),
    api('/api/cadastros?todos=1')
  ]);
  cadastrosAtivos = ativosData.cadastros;
  cadastrosTodos = todosData.cadastros;
  preencherSelects();
  renderMultiExames();
  renderCadastros();
}

/* ===== BACKUP MANUAL / DOWNLOAD ===== */
btnBackupAgora.addEventListener('click', async () => {
  if (!conectado) return;
  btnBackupAgora.disabled = true;
  const textoOriginal = btnBackupAgora.textContent;
  btnBackupAgora.textContent = '⏳ Salvando...';
  try {
    const res = await api('/api/backup', { method: 'POST', body: '{}' });
    atualizarInfoBackup(res.backups);
    mostrarMsg('Backup salvo com sucesso: ' + res.arquivo, 'ok');
  } catch (err) {
    mostrarMsg('Erro ao gerar backup: ' + err.message, 'erro');
  } finally {
    btnBackupAgora.disabled = false;
    btnBackupAgora.textContent = textoOriginal;
  }
});

btnBaixarDb.addEventListener('click', () => {
  if (!conectado) return;
  baixarArquivoAutenticado('/api/backup/download', 'radiologia_backup.db');
});

/* ===== ABAS ===== */
document.querySelectorAll('.abas button').forEach(b => {
  b.addEventListener('click', () => {
    document.querySelectorAll('.abas button').forEach(x => x.classList.remove('ativa'));
    b.classList.add('ativa');
    const tela = b.dataset.tela;
    telaRegistro.classList.toggle('ativa', tela === 'registro');
    telaConsulta.classList.toggle('ativa', tela === 'consulta');
    telaDashboard.classList.toggle('ativa', tela === 'dashboard');
    telaCadastros.classList.toggle('ativa', tela === 'cadastros');
    limparMsg();

    if (tela === 'consulta' && conectado) {
      preencherFiltros();
      render();
    }
    if (tela === 'dashboard' && conectado && typeof preencherFiltrosDash === 'function') {
      preencherFiltrosDash();
      calcularDashboard();
    }
    if (tela === 'cadastros' && conectado) {
      atualizarTelaAdmin();
      renderCadastros();
    }
  });
});

/* ===== TEMA ===== */
function aplicarTema(tema) {
  document.body.classList.remove('tema-claro', 'tema-noturno', 'tema-dark');
  document.body.classList.add('tema-' + tema);
  document.querySelectorAll('.temas button').forEach(b =>
    b.classList.toggle('ativo', b.dataset.tema === tema));
  try { localStorage.setItem('temaRadiologia', tema); } catch (e) {}
  if (telaDashboard.classList.contains('ativa') && typeof calcularDashboard === 'function') {
    calcularDashboard();
  }
  if (document.getElementById('subabaEstudo')?.classList.contains('ativa') && typeof atualizarAreaEstudo === 'function') {
    atualizarAreaEstudo(false);
  }
}
document.querySelectorAll('.temas button').forEach(b =>
  b.addEventListener('click', () => aplicarTema(b.dataset.tema)));
(function () {
  let salvo = 'dark';
  try { salvo = localStorage.getItem('temaRadiologia') || 'dark'; } catch (e) {}
  aplicarTema(salvo);
})();

function formatarIdPacsLocal(faa, clinica, cfgOverride = null) {
  const cfg = cfgOverride || identidadeAtual || {};
  const faaLimpa = normalizar(faa).toUpperCase().replace(/[^A-Z0-9/_ -]/g, '').trim();
  if (!faaLimpa) return '';
  if (cfg.pacs_id_ativo === false || faaLimpa.includes('/')) return faaLimpa.slice(0, 64);

  const sigla = normalizar(cfg.pacs_id_sigla ?? 'EM').toUpperCase().replace(/[^A-Z0-9_-]/g, '').slice(0, 10);
  let codCli = '';
  if (cfg.pacs_id_incluir_clinica !== false) {
    const cliN = normalizar(clinica);
    if (cliN.includes('pediat')) codCli = 'P';
    else if (cliN.includes('adult')) codCli = 'A';
    else codCli = cliN.replace(/[^a-z0-9]/g, '').toUpperCase().slice(0, 1);
  }
  let dataBr = '';
  if (cfg.pacs_id_incluir_data !== false) {
    const d = new Date();
    const pad = n => String(n).padStart(2, '0');
    dataBr = `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()}`;
  }
  const miolo = `${codCli}${faaLimpa}`;
  const base = sigla ? `${sigla} ${miolo}` : miolo;
  return (dataBr ? `${base}/${dataBr}` : base).slice(0, 64);
}

function atualizarPreviewIdPacsForm() {
  const el = document.getElementById('previewIdPacsForm');
  if (!el) return;
  const faa = document.getElementById('faa')?.value.trim() || '';
  const cli = document.getElementById('clinica')?.value || '';
  if (!faa) {
    el.textContent = '';
    return;
  }
  const idPacs = formatarIdPacsLocal(faa, cli);
  el.textContent = `ID Worklist / PACS: ${idPacs}`;
}

function atualizarPreviewIdPacsAdmin() {
  const el = document.getElementById('previewPacsIdAdmin');
  if (!el) return;
  const cfg = {
    pacs_id_ativo: document.getElementById('identPacsAtivo')?.value === '1',
    pacs_id_sigla: document.getElementById('identPacsSigla')?.value || '',
    pacs_id_incluir_clinica: document.getElementById('identPacsClinica')?.value === '1',
    pacs_id_incluir_data: document.getElementById('identPacsData')?.value === '1'
  };
  const exA = formatarIdPacsLocal('2213', 'ADULTO', cfg);
  const exP = formatarIdPacsLocal('2213', 'PEDIATRIA', cfg);
  el.innerHTML = `Prévia ID PACS → Adulto: <code>${escapeHtml(exA)}</code> · Pediatria: <code>${escapeHtml(exP)}</code>`;
}

document.getElementById('faa')?.addEventListener('input', atualizarPreviewIdPacsForm);
document.getElementById('clinica')?.addEventListener('change', atualizarPreviewIdPacsForm);
['identPacsAtivo', 'identPacsSigla', 'identPacsClinica', 'identPacsData'].forEach(id => {
  document.getElementById(id)?.addEventListener('input', atualizarPreviewIdPacsAdmin);
  document.getElementById(id)?.addEventListener('change', atualizarPreviewIdPacsAdmin);
});

/* ===== UTILITÁRIOS ===== */
function normalizar(s) {
  return String(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').trim().toLowerCase();
}
function escapeHtml(v) {
  return String(v ?? '').replace(/[&<>"']/g, function (c) {
    return ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' })[c];
  });
}
function separarExames(str) {
  return String(str ?? '').split(/[,;]/).map(s => s.trim()).filter(Boolean);
}
function formatarDataHora(d) {
  const pad = n => String(n).padStart(2, '0');
  return pad(d.getDate()) + '/' + pad(d.getMonth() + 1) + '/' + d.getFullYear() +
         ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
}
function atualizarDataHora() { dataHora.textContent = formatarDataHora(new Date()); }
atualizarDataHora();
setInterval(atualizarDataHora, 1000);

/* ===== SELECTS E DATALIST DE TÉCNICOS ===== */
function preencherSelect(id, lista) {
  const sel = document.getElementById(id);
  if (!sel) return;
  const valorAtual = sel.value;
  while (sel.options.length > 1) sel.remove(1);
  lista.forEach(item => {
    const texto = String(item.nome ?? item).trim();
    if (!texto) return;
    const opt = document.createElement('option');
    opt.value = texto;
    opt.textContent = texto;
    sel.appendChild(opt);
  });
  if (valorAtual) sel.value = valorAtual;
}

function preencherDatalistTecnicos(lista) {
  const dl = document.getElementById('datalist-tecnicos');
  if (dl) {
    dl.innerHTML = lista.map(item => {
      const texto = String(item.nome ?? item).trim();
      return texto ? `<option value="${escapeHtml(texto)}">` : '';
    }).join('');
  }
  renderMenuTecnicos(false);
}

/* ===== COMBOBOX EDITÁVEL DE TÉCNICOS ===== */
function renderMenuTecnicos(filtrar = true) {
  if (!menuTecnicos) return;
  const lista = (cadastrosAtivos.tecnico || []).map(x => String(x.nome ?? x).trim()).filter(Boolean);
  const termo = filtrar ? normalizar(tecnicoInput.value) : '';
  const filtrados = termo ? lista.filter(n => normalizar(n).includes(termo)) : lista;

  if (filtrados.length === 0) {
    menuTecnicos.innerHTML = `<li class="combobox-vazio">Nenhum técnico na lista — pode continuar digitando para usar "${escapeHtml(tecnicoInput.value.trim())}"</li>`;
    return;
  }
  const atual = tecnicoInput.value.trim();
  menuTecnicos.innerHTML = filtrados.map(nome =>
    `<li role="option" data-tecnico="${escapeHtml(nome)}" class="${nome === atual ? 'ativo' : ''}">${escapeHtml(nome)}</li>`
  ).join('');
}

function abrirMenuTecnicos(filtrar = false) {
  renderMenuTecnicos(filtrar);
  menuTecnicos.classList.add('aberto');
}
function fecharMenuTecnicos() {
  menuTecnicos.classList.remove('aberto');
}

btnComboTecnico.addEventListener('click', (e) => {
  e.stopPropagation();
  if (menuTecnicos.classList.contains('aberto')) {
    fecharMenuTecnicos();
  } else {
    abrirMenuTecnicos(false);
    tecnicoInput.focus();
  }
});

tecnicoInput.addEventListener('focus', () => abrirMenuTecnicos(false));
tecnicoInput.addEventListener('input', () => abrirMenuTecnicos(true));
tecnicoInput.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') fecharMenuTecnicos();
});

menuTecnicos.addEventListener('mousedown', (e) => {
  const li = e.target.closest('li[data-tecnico]');
  if (!li) return;
  e.preventDefault();
  tecnicoInput.value = li.dataset.tecnico;
  fecharMenuTecnicos();
});

document.addEventListener('click', (e) => {
  if (comboTecnicoWrap && !comboTecnicoWrap.contains(e.target)) {
    fecharMenuTecnicos();
  }
});

function preencherSelects() {
  preencherSelect('medico',  cadastrosAtivos.medico  || []);
  preencherSelect('clinica', cadastrosAtivos.clinica || []);
  preencherDatalistTecnicos(cadastrosAtivos.tecnico || []);
}

/* ===== MULTI-SELEÇÃO DE EXAMES RETRÁTIL (FORMULÁRIO) ===== */
function abrirPainelExames() {
  examesMultiBox.classList.add('aberto');
  btnToggleExames.setAttribute('aria-expanded', 'true');
  setTimeout(() => filtroExamesForm.focus(), 50);
}
function fecharPainelExames() {
  examesMultiBox.classList.remove('aberto');
  btnToggleExames.setAttribute('aria-expanded', 'false');
}

btnToggleExames.addEventListener('click', (e) => {
  if (e.target.closest('button')) return; // remover tag ou limpar não alterna
  if (examesMultiBox.classList.contains('aberto')) fecharPainelExames();
  else abrirPainelExames();
});
btnToggleExames.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault();
    if (examesMultiBox.classList.contains('aberto')) fecharPainelExames();
    else abrirPainelExames();
  }
});
btnFecharExames.addEventListener('click', fecharPainelExames);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && examesMultiBox.classList.contains('aberto')) {
    fecharPainelExames();
  }
});
document.addEventListener('click', (e) => {
  if (!examesMultiBox || !examesMultiBox.classList.contains('aberto')) return;
  const caminho = typeof e.composedPath === 'function' ? e.composedPath() : [];
  if (!examesMultiBox.contains(e.target) && !caminho.includes(examesMultiBox)) {
    fecharPainelExames();
  }
});

let categoriaExameAtiva = '';

if (examesCatTabsEl) {
  examesCatTabsEl.addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-cat]');
    if (!btn) return;
    e.stopPropagation();
    categoriaExameAtiva = btn.dataset.cat;
    renderMultiExames();
  });
}

function renderMultiExames() {
  const qtd = examesSelecionadosForm.length;
  contadorExames.textContent = qtd;
  contadorExames.style.display = qtd > 0 ? 'inline-block' : 'none';
  btnLimparExames.style.display = qtd > 0 ? 'inline-block' : 'none';
  resumoPainelExames.textContent = qtd === 1 ? '1 exame selecionado' : `${qtd} exames selecionados`;

  // Tags selecionadas
  if (qtd === 0) {
    examesSelecionadosEl.innerHTML = '<span class="exames-placeholder">— Selecione um ou mais exames —</span>';
  } else {
    examesSelecionadosEl.innerHTML = examesSelecionadosForm.map(nome => `
      <span class="exame-tag">
        ${escapeHtml(nome)}
        <button type="button" data-remover-exame="${escapeHtml(nome)}" title="Remover">×</button>
      </span>
    `).join('');
  }

  const todosAtivos = cadastrosAtivos.exame || [];
  const categoriasUnicas = [...new Set(todosAtivos.map(x => (x.categoria || '').trim()).filter(Boolean))].sort();
  const temSemCategoria = todosAtivos.some(x => !(x.categoria || '').trim());

  if (examesCatTabsEl) {
    if (categoriasUnicas.length > 0) {
      if (categoriaExameAtiva && categoriaExameAtiva !== '__SEM__' && !categoriasUnicas.includes(categoriaExameAtiva)) {
        categoriaExameAtiva = '';
      }
      if (categoriaExameAtiva === '__SEM__' && !temSemCategoria) {
        categoriaExameAtiva = '';
      }
      const tabs = [
        { val: '', label: 'Todas' },
        ...categoriasUnicas.map(c => ({ val: c, label: c })),
        ...(temSemCategoria ? [{ val: '__SEM__', label: 'Sem categoria' }] : [])
      ];
      examesCatTabsEl.innerHTML = tabs.map(t =>
        `<button type="button" class="exame-cat-tab ${categoriaExameAtiva === t.val ? 'ativa' : ''}" data-cat="${escapeHtml(t.val)}">${escapeHtml(t.label)}</button>`
      ).join('');
      examesCatTabsEl.style.display = 'flex';
    } else {
      categoriaExameAtiva = '';
      examesCatTabsEl.style.display = 'none';
      examesCatTabsEl.innerHTML = '';
    }
  }

  // Filtragem por busca (nome, categoria e subcategoria) e aba de categoria ativa
  const termo = normalizar(filtroExamesForm.value);
  const filtrados = todosAtivos.filter(item => {
    const cat = (item.categoria || '').trim();
    const sub = (item.subcategoria || '').trim();
    if (categoriaExameAtiva === '__SEM__' && cat) return false;
    if (categoriaExameAtiva && categoriaExameAtiva !== '__SEM__' && cat !== categoriaExameAtiva) return false;
    if (termo) {
      const alvo = normalizar([item.nome, cat, sub].join(' '));
      if (!alvo.includes(termo)) return false;
    }
    return true;
  });

  if (filtrados.length === 0) {
    examesOpcoesEl.innerHTML = '<span class="exames-placeholder">Nenhum exame encontrado. Cadastre novos exames na aba Admin.</span>';
    return;
  }

  const temHierarquia = filtrados.some(x => (x.categoria || '').trim() || (x.subcategoria || '').trim());
  if (!temHierarquia) {
    examesOpcoesEl.innerHTML = filtrados.map(item => {
      const sel = examesSelecionadosForm.includes(item.nome);
      return `<button type="button" class="exame-chip ${sel ? 'selecionado' : ''}" data-exame="${escapeHtml(item.nome)}">${sel ? '✓ ' : ''}${escapeHtml(item.nome)}</button>`;
    }).join('');
    return;
  }

  // Agrupa por Categoria › Subcategoria
  const grupos = new Map();
  filtrados.forEach(item => {
    const cat = (item.categoria || '').trim();
    const sub = (item.subcategoria || '').trim();
    const chave = `${cat}|||${sub}`;
    if (!grupos.has(chave)) grupos.set(chave, { cat, sub, itens: [] });
    grupos.get(chave).itens.push(item);
  });

  const ordenados = [...grupos.values()].sort((a, b) => {
    const aVazio = !a.cat && !a.sub ? 1 : 0;
    const bVazio = !b.cat && !b.sub ? 1 : 0;
    if (aVazio !== bVazio) return aVazio - bVazio;
    return `${a.cat} ${a.sub}`.localeCompare(`${b.cat} ${b.sub}`, 'pt-BR');
  });

  examesOpcoesEl.innerHTML = ordenados.map(g => {
    let titulo = '';
    if (g.cat && g.sub) {
      titulo = (categoriaExameAtiva && categoriaExameAtiva !== '__SEM__') ? g.sub : `${g.cat} › ${g.sub}`;
    } else if (g.cat) {
      titulo = g.cat;
    } else if (g.sub) {
      titulo = g.sub;
    } else {
      titulo = 'SEM CATEGORIA';
    }
    const chipsHtml = g.itens.map(item => {
      const sel = examesSelecionadosForm.includes(item.nome);
      return `<button type="button" class="exame-chip ${sel ? 'selecionado' : ''}" data-exame="${escapeHtml(item.nome)}">${sel ? '✓ ' : ''}${escapeHtml(item.nome)}</button>`;
    }).join('');
    return `
      <details open class="exames-subcat-grupo">
        <summary>${escapeHtml(titulo)} <span class="exames-subcat-qtd">(${g.itens.length})</span></summary>
        <div class="exames-subcat-chips">${chipsHtml}</div>
      </details>
    `;
  }).join('');
}

function alternarExameForm(nome) {
  const qtdAntes = examesSelecionadosForm.length;
  const idx = examesSelecionadosForm.indexOf(nome);
  if (idx >= 0) {
    examesSelecionadosForm.splice(idx, 1);
  } else {
    examesSelecionadosForm.push(nome);
  }
  const qtdDepois = examesSelecionadosForm.length;
  // Sugere incidências automaticamente se o campo acompanhava a quantidade anterior
  const valAtual = Number(incidenciasInput.value) || 1;
  if (qtdDepois > 0 && (valAtual === qtdAntes || valAtual < qtdDepois)) {
    incidenciasInput.value = qtdDepois;
  }
  renderMultiExames();
}

examesOpcoesEl.addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-exame]');
  if (!btn) return;
  e.stopPropagation();
  const scrollAntes = examesOpcoesEl.scrollTop;
  alternarExameForm(btn.dataset.exame);
  examesOpcoesEl.scrollTop = scrollAntes;
});

examesSelecionadosEl.addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-remover-exame]');
  if (!btn) return;
  e.stopPropagation();
  alternarExameForm(btn.dataset.removerExame);
});

filtroExamesForm.addEventListener('input', renderMultiExames);

btnLimparExames.addEventListener('click', (e) => {
  e.stopPropagation();
  examesSelecionadosForm = [];
  incidenciasInput.value = 1;
  renderMultiExames();
});

/* ===== HELPERS DE EDIÇÃO INLINE ===== */
function montarSelectInline(campo, tipo, valorAtual) {
  const opcoes = (cadastrosAtivos[tipo] || []).map(x => x.nome);
  const atual = String(valorAtual ?? '').trim();
  if (atual && !opcoes.includes(atual)) opcoes.unshift(atual);
  const optsHtml = opcoes.map(v =>
    `<option value="${escapeHtml(v)}"${v === atual ? ' selected' : ''}>${escapeHtml(v)}</option>`
  ).join('');
  return `<select data-campo="${campo}">${optsHtml}</select>`;
}

function montarExamesInline(valorAtual) {
  const selecionados = separarExames(valorAtual);
  const opcoes = [...new Set([...(cadastrosAtivos.exame || []).map(x => x.nome), ...selecionados])];
  const itens = opcoes.map(nome => {
    const checked = selecionados.includes(nome) ? ' checked' : '';
    return `<label><input type="checkbox" data-exame-inline value="${escapeHtml(nome)}"${checked}> ${escapeHtml(nome)}</label>`;
  }).join('');
  return `<div class="exames-inline">${itens}</div>`;
}

/* ===== ENVIO DE NOVO REGISTRO ===== */
form.addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!conectado) {
    mostrarMsg('Servidor SQLite desconectado. Abra pelo iniciar.bat.', 'erro');
    return;
  }
  const dados = {
    nome:            document.getElementById('nome').value.trim().toUpperCase(),
    faa:             document.getElementById('faa').value.trim().toUpperCase(),
    incidencias:     Number(incidenciasInput.value),
    data_nascimento: document.getElementById('dataNascimento')?.value || '',
    sexo:            document.getElementById('sexo')?.value || '',
    medico:          document.getElementById('medico').value.toUpperCase(),
    clinica:         document.getElementById('clinica').value.toUpperCase(),
    exames:          examesSelecionadosForm.join(', ').toUpperCase(),
    tecnico:         document.getElementById('tecnico').value.trim().toUpperCase()
  };
  if (!dados.nome || !dados.faa || !dados.medico || !dados.clinica || !dados.tecnico) {
    mostrarMsg('Preencha todos os campos obrigatórios.', 'erro');
    return;
  }
  if (examesSelecionadosForm.length === 0) {
    mostrarMsg('Selecione pelo menos um exame.', 'erro');
    return;
  }

  btnEnviar.disabled = true;
  btnEnviar.textContent = 'Registrando...';
  limparMsg();

  try {
    const res = await api('/api/registros', {
      method: 'POST',
      body: JSON.stringify(dados)
    });
    mostrarMsg('Paciente registrado com Nº ' + res.registro.numero + '.', 'ok');
    form.reset();
    examesSelecionadosForm = [];
    filtroExamesForm.value = '';
    incidenciasInput.value = 1;
    fecharPainelExames();
    renderMultiExames();
    aplicarTecnicoDoPlantao();
    await recarregarRegistros();
    document.getElementById('nome').focus();
  } catch (err) {
    mostrarMsg('Erro: ' + err.message, 'erro');
  } finally {
    btnEnviar.disabled = false;
    btnEnviar.textContent = 'Registrar Paciente';
  }
});

/* ===== CONSULTA ===== */
let filtroMesInicializado = false;

function obterMesAtualBR() {
  const d = new Date();
  return String(d.getMonth() + 1).padStart(2, '0') + '/' + d.getFullYear();
}

function ordenarMesesBR(lista) {
  return [...lista].sort((a, b) => {
    const [ma, ya] = a.split('/').map(Number);
    const [mb, yb] = b.split('/').map(Number);
    return (yb * 100 + mb) - (ya * 100 + ma);
  });
}

function preencherFiltros() {
  const mesAtual = obterMesAtualBR();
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
  preencher(filtroMes, meses, ordenarMesesBR);
  if (!filtroMesInicializado) {
    filtroMes.value = mesAtual;
    filtroMesInicializado = true;
  }
  preencher(filtroTecnico, tecnicos);
  preencher(filtroClinica, clinicas);
}

/* ===== POPOVER RETRÁTIL DE EXAMES NA CONSULTA ===== */
let popoverExamesEl = null;
let popoverExamesBtnAtivo = null;

function garantirPopoverExames() {
  if (popoverExamesEl) return popoverExamesEl;
  popoverExamesEl = document.createElement('div');
  popoverExamesEl.className = 'exames-popover-flutuante';
  popoverExamesEl.setAttribute('role', 'dialog');
  popoverExamesEl.setAttribute('aria-label', 'Exames do paciente');
  document.body.appendChild(popoverExamesEl);
  popoverExamesEl.addEventListener('click', (e) => {
    if (e.target.closest('.exames-popover-fechar')) fecharPopoverExames();
  });
  return popoverExamesEl;
}

function fecharPopoverExames() {
  if (popoverExamesEl) popoverExamesEl.classList.remove('aberto');
  if (popoverExamesBtnAtivo) {
    popoverExamesBtnAtivo.setAttribute('aria-expanded', 'false');
    popoverExamesBtnAtivo = null;
  }
}

function abrirPopoverExames(btn, examesStr, nomePaciente) {
  if (popoverExamesBtnAtivo === btn) {
    fecharPopoverExames();
    return;
  }
  fecharPopoverExames();
  const pop = garantirPopoverExames();
  const lista = separarExames(examesStr);
  pop.innerHTML = `
    <div class="exames-popover-topo">
      <strong>Exames (${lista.length})${nomePaciente ? ' · ' + escapeHtml(nomePaciente.slice(0, 22)) : ''}</strong>
      <button type="button" class="exames-popover-fechar" title="Fechar">×</button>
    </div>
    <div class="exames-popover-lista">
      ${lista.map(ex => `<span class="exame-chip-consulta">${escapeHtml(ex)}</span>`).join('')}
    </div>
  `;
  pop.classList.add('aberto');
  btn.setAttribute('aria-expanded', 'true');
  popoverExamesBtnAtivo = btn;

  const rect = btn.getBoundingClientRect();
  const popRect = pop.getBoundingClientRect();
  let top = rect.bottom + 6;
  if (top + popRect.height > window.innerHeight - 12) {
    top = Math.max(12, rect.top - popRect.height - 6);
  }
  let left = rect.left;
  if (left + popRect.width > window.innerWidth - 12) {
    left = Math.max(12, window.innerWidth - popRect.width - 12);
  }
  pop.style.top = `${top}px`;
  pop.style.left = `${left}px`;
}

document.addEventListener('click', (e) => {
  if (!popoverExamesEl || !popoverExamesEl.classList.contains('aberto')) return;
  if (popoverExamesEl.contains(e.target) || e.target.closest('button[data-acao="ver-exames"]')) return;
  fecharPopoverExames();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') fecharPopoverExames();
});
window.addEventListener('scroll', fecharPopoverExames, true);
window.addEventListener('resize', fecharPopoverExames);

function renderExamesCelula(examesStr) {
  const lista = separarExames(examesStr);
  const completo = lista.join(', ');
  if (lista.length <= 1) {
    return `<span class="exame-unico" title="${escapeHtml(completo)}">${escapeHtml(lista[0] || '')}</span>`;
  }
  const extras = lista.length - 1;
  return `
    <div class="exames-celula-wrap">
      <span class="exame-resumo" title="${escapeHtml(completo)}">${escapeHtml(lista[0])}</span>
      <button type="button" class="btn-exames-mais" data-acao="ver-exames" aria-expanded="false" title="Ver todos os ${lista.length} exames: ${escapeHtml(completo)}">+${extras} ▾</button>
    </div>
  `;
}

function render() {
  fecharPopoverExames();
  const termo = normalizar(busca.value);
  const mes = filtroMes.value;
  const tec = filtroTecnico.value;
  const cli = filtroClinica.value;

  const filtrados = registros.filter(r => {
    if (mes) {
      const m = String(r.data).match(/(\d{2})\/(\d{4})/);
      if (!m || (m[1] + '/' + m[2]) !== mes) return false;
    }
    if (tec && String(r.tecnico).trim() !== tec) return false;
    if (cli && String(r.clinica).trim() !== cli) return false;
    if (termo) {
      const alvo = normalizar([r.numero, r.nome, r.faa, r.patient_id_pacs || '', r.medico, r.tecnico, r.exames, r.clinica].join(' '));
      if (!alvo.includes(termo)) return false;
    }
    return true;
  });

  exibindoEl.textContent = filtrados.length;

  if (filtrados.length === 0) {
    corpo.innerHTML = '<tr><td colspan="10" class="vazio">Nenhum registro encontrado.</td></tr>';
    return;
  }

  corpo.innerHTML = filtrados.map(r => {
    const id = r.id;
    const editando = (editandoId === id);
    return `
      <tr data-id="${id}">
        <td>${escapeHtml(r.numero)}</td>
        <td>${escapeHtml(r.data)}</td>
        <td>${editando
          ? `<input type="text" data-campo="nome" value="${escapeHtml(r.nome)}">
             <div style="display:flex;gap:4px;margin-top:4px;">
               <input type="date" data-campo="data_nascimento" value="${escapeHtml(r.data_nascimento || '')}" title="Data de Nascimento" style="font-size:11px;padding:4px 6px;">
               <select data-campo="sexo" title="Sexo" style="width:72px;font-size:11px;padding:4px 6px;">
                 <option value="">Sexo</option>
                 <option value="M"${r.sexo === 'M' ? ' selected' : ''}>M</option>
                 <option value="F"${r.sexo === 'F' ? ' selected' : ''}>F</option>
                 <option value="O"${r.sexo === 'O' ? ' selected' : ''}>O</option>
               </select>
             </div>`
          : escapeHtml(r.nome)}</td>
        <td>${editando
          ? `<input type="text" data-campo="faa" value="${escapeHtml(r.faa)}">`
          : `<div>${escapeHtml(r.faa)}</div>${r.patient_id_pacs && r.patient_id_pacs !== r.faa ? `<div class="id-pacs-sub" title="ID enviado na Worklist DICOM para o PACS">${escapeHtml(r.patient_id_pacs)}</div>` : ''}`}</td>
        <td>${editando ? montarSelectInline('medico', 'medico', r.medico) : escapeHtml(r.medico)}</td>
        <td>${editando ? montarSelectInline('clinica', 'clinica', r.clinica) : escapeHtml(r.clinica)}</td>
        <td>${editando ? montarExamesInline(r.exames) : renderExamesCelula(r.exames)}</td>
        <td>${editando ? `<input type="number" data-campo="incidencias" value="${escapeHtml(r.incidencias)}" min="1" step="1">` : escapeHtml(r.incidencias)}</td>
        <td>${editando ? `<input type="text" list="datalist-tecnicos" data-campo="tecnico" value="${escapeHtml(r.tecnico)}">` : escapeHtml(r.tecnico)}</td>
        <td>
          <div class="acoes">
            ${editando
              ? `<button class="btn-salvar" data-acao="salvar">Salvar</button>
                 <button class="btn-cancelar" data-acao="cancelar">Cancelar</button>`
              : `<select class="sel-status-exame" data-acao="execucao" title="Status de execução do exame">
                   <option value="NAO_INICIADO"${(r.status_exame || 'NAO_INICIADO') === 'NAO_INICIADO' ? ' selected' : ''}>⬜ Não iniciado</option>
                   <option value="EM_ANDAMENTO"${r.status_exame === 'EM_ANDAMENTO' ? ' selected' : ''}>🔵 Em andamento</option>
                   <option value="REALIZADO"${r.status_exame === 'REALIZADO' ? ' selected' : ''}>🟢 Realizado</option>
                   <option value="CANCELADO"${r.status_exame === 'CANCELADO' ? ' selected' : ''}>🔴 Cancelado</option>
                 </select>
                 <button class="${r.mwl_status === 'REALIZADO' ? 'btn-mwl-ok' : 'btn-mwl-pendente'}" data-acao="mwl" data-mwl="${escapeHtml(r.mwl_status || 'PENDENTE')}" title="Status na fila Worklist DICOM (clique para alternar)">${r.mwl_status === 'REALIZADO' ? '✅ MWL' : '⏳ MWL'}</button>
                 <button class="btn-editar" data-acao="editar">Editar</button>
                 <button class="btn-excluir" data-acao="excluir">Excluir</button>`}
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

corpo.addEventListener('click', async (e) => {
  const btn = e.target.closest('button');
  if (!btn) return;
  const tr = btn.closest('tr');
  const id = Number(tr.dataset.id);
  const acao = btn.dataset.acao;

  if (acao === 'ver-exames') {
    const reg = registros.find(r => r.id === id);
    if (reg) abrirPopoverExames(btn, reg.exames, reg.nome);
  } else if (acao === 'editar') {
    editandoId = id;
    render();
  } else if (acao === 'cancelar') {
    editandoId = null;
    render();
  } else if (acao === 'salvar') {
    await salvarLinha(tr, id);
  } else if (acao === 'excluir') {
    if (confirm('Excluir este registro da listagem? (Fica preservado no histórico interno do SQLite)')) {
      await excluirLinha(id);
    }
  } else if (acao === 'mwl') {
    const atual = btn.dataset.mwl || 'PENDENTE';
    const proximo = atual === 'REALIZADO' ? 'PENDENTE' : 'REALIZADO';
    try {
      await api('/api/registros/' + id + '/mwl-status', {
        method: 'PUT',
        body: JSON.stringify({ mwl_status: proximo })
      });
      await recarregarRegistros();
      mostrarMsg(`Status Worklist alterado para ${proximo}.`, 'ok');
    } catch (err) {
      mostrarMsg('Erro ao alterar status Worklist: ' + err.message, 'erro');
    }
  }
});

corpo.addEventListener('change', async (e) => {
  const sel = e.target.closest('select[data-acao="execucao"]');
  if (!sel) return;
  const tr = sel.closest('tr');
  const id = Number(tr.dataset.id);
  try {
    await api('/api/registros/' + id + '/execucao', {
      method: 'PUT',
      body: JSON.stringify({ status_exame: sel.value })
    });
    const reg = registros.find(r => r.id === id);
    if (reg) {
      reg.status_exame = sel.value;
      reg.mwl_status = (sel.value === 'REALIZADO' || sel.value === 'CANCELADO') ? 'REALIZADO' : 'PENDENTE';
      render();
    }
    mostrarMsg('Status de execução atualizado.', 'ok');
  } catch (err) {
    mostrarMsg('Erro ao atualizar status de execução: ' + err.message, 'erro');
  }
});

async function salvarLinha(tr, id) {
  const campo = nome => tr.querySelector(`[data-campo="${nome}"]`).value.trim();
  const examesMarcados = [...tr.querySelectorAll('input[data-exame-inline]:checked')]
    .map(el => el.value.trim()).filter(Boolean);

  if (examesMarcados.length === 0) {
    mostrarMsg('Selecione pelo menos um exame ao editar.', 'erro');
    return;
  }

  const dados = {
    nome: campo('nome').toUpperCase(),
    faa: campo('faa').toUpperCase(),
    data_nascimento: campo('data_nascimento'),
    sexo: campo('sexo').toUpperCase(),
    medico: campo('medico').toUpperCase(),
    clinica: campo('clinica').toUpperCase(),
    exames: examesMarcados.join(', ').toUpperCase(),
    incidencias: Number(campo('incidencias')),
    tecnico: campo('tecnico').toUpperCase()
  };
  if (!dados.nome || !dados.faa || !dados.tecnico || !dados.incidencias || dados.incidencias < 1) {
    mostrarMsg('Nome, FAA, técnico e incidências válidas são obrigatórios.', 'erro');
    return;
  }
  try {
    await api('/api/registros/' + id, {
      method: 'PUT',
      body: JSON.stringify(dados)
    });
    editandoId = null;
    await recarregarRegistros();
    mostrarMsg('Registro atualizado.', 'ok');
  } catch (err) {
    mostrarMsg('Erro ao salvar: ' + err.message, 'erro');
  }
}

async function excluirLinha(id) {
  try {
    await api('/api/registros/' + id, { method: 'DELETE' });
    editandoId = null;
    await recarregarRegistros();
    mostrarMsg('Registro excluído.', 'ok');
  } catch (err) {
    mostrarMsg('Erro ao excluir: ' + err.message, 'erro');
  }
}

busca.addEventListener('input', render);
filtroMes.addEventListener('change', render);
filtroTecnico.addEventListener('change', render);
filtroClinica.addEventListener('change', render);

/* ===== ADMIN: LOGIN, SENHA E CADASTROS ===== */
formAdminLogin.addEventListener('submit', async (e) => {
  e.preventDefault();
  limparMsg();
  try {
    const res = await api('/api/admin/login', {
      method: 'POST',
      body: JSON.stringify({ senha: adminSenhaInput.value })
    });
    adminSenhaInput.value = '';
    adminSenhaPadrao = !!res.senha_padrao;
    definirAdminSessao(res.token, true);
    if (!adminSenhaPadrao) {
      await recarregarCadastros();
      await recarregarRegistros();
      mostrarMsg('Login de administrador realizado.', 'ok');
    }
  } catch (err) {
    mostrarMsg(err.message, 'erro');
  }
});

btnAdminSair.addEventListener('click', async () => {
  try {
    await api('/api/admin/logout', { method: 'POST', body: '{}' });
  } catch (e) {}
  definirAdminSessao('', false);
  mostrarMsg('Sessão de administrador encerrada.', 'ok');
});

btnToggleTrocarSenha.addEventListener('click', () => {
  const visivel = formTrocarSenha.style.display !== 'none';
  formTrocarSenha.style.display = visivel ? 'none' : 'grid';
});

formTrocarSenha.addEventListener('submit', async (e) => {
  e.preventDefault();
  limparMsg();
  const senhaAtual = document.getElementById('senhaAtual').value;
  const senhaNova = document.getElementById('senhaNova').value;
  try {
    await api('/api/admin/senha', {
      method: 'POST',
      body: JSON.stringify({ senha_atual: senhaAtual, nova_senha: senhaNova })
    });
    formTrocarSenha.reset();
    formTrocarSenha.style.display = 'none';
    adminSenhaPadrao = false;
    atualizarTelaAdmin();
    await recarregarCadastros();
    await recarregarRegistros();
    mostrarMsg('Senha de administrador alterada com sucesso. Painel liberado!', 'ok');
  } catch (err) {
    mostrarMsg(err.message, 'erro');
  }
});

function renderCadastros() {
  ['medico', 'clinica', 'exame', 'tecnico'].forEach(tipo => {
    const ul = document.getElementById('lista-' + tipo);
    if (!ul) return;
    const itens = cadastrosTodos[tipo] || [];

    if (tipo === 'exame') {
      const dlCats = document.getElementById('datalist-exame-cats');
      const dlSubs = document.getElementById('datalist-exame-subcats');
      if (dlCats) {
        const cats = [...new Set(itens.map(x => (x.categoria || '').trim()).filter(Boolean))].sort();
        dlCats.innerHTML = cats.map(c => `<option value="${escapeHtml(c)}">`).join('');
      }
      if (dlSubs) {
        const subs = [...new Set(itens.map(x => (x.subcategoria || '').trim()).filter(Boolean))].sort();
        dlSubs.innerHTML = subs.map(s => `<option value="${escapeHtml(s)}">`).join('');
      }
    }

    if (itens.length === 0) {
      ul.innerHTML = '<li class="cadastro-item inativo"><span>Nenhum item cadastrado</span></li>';
      return;
    }

    const renderItemHtml = (item) => {
      const codHtml = (tipo === 'exame' && item.codigo)
        ? `<span class="cad-codigo-badge" title="Código DICOM estável">${escapeHtml(item.codigo)}</span>`
        : '';
      const btnCat = tipo === 'exame'
        ? `<button type="button" data-acao="categoria" title="Definir Categoria / Subcategoria">📁</button>`
        : '';
      const btnCod = tipo === 'exame'
        ? `<button type="button" data-acao="codigo" title="Editar código DICOM do exame">🏷️</button>`
        : '';
      return `
      <li class="cadastro-item ${item.ativo ? '' : 'inativo'}" data-id="${item.id}" data-nome="${escapeHtml(item.nome)}" data-codigo="${escapeHtml(item.codigo || '')}" data-categoria="${escapeHtml(item.categoria || '')}" data-subcategoria="${escapeHtml(item.subcategoria || '')}" data-ativo="${item.ativo ? '1' : '0'}">
        <span>${escapeHtml(item.nome)}${codHtml}</span>
        <div class="cadastro-acoes">
          ${btnCat}
          ${btnCod}
          <button type="button" data-acao="renomear" title="Editar nome">✏️</button>
          <button type="button" data-acao="toggle">${item.ativo ? 'Desativar' : 'Reativar'}</button>
          <button type="button" data-acao="excluir" class="btn-cad-excluir" title="Excluir permanentemente">🗑️</button>
        </div>
      </li>
    `;
    };

    const temHierarquia = tipo === 'exame' && itens.some(x => (x.categoria || '').trim() || (x.subcategoria || '').trim());
    if (!temHierarquia) {
      ul.innerHTML = itens.map(renderItemHtml).join('');
      return;
    }

    // Ordena: categorias definidas primeiro, "Sem categoria" por último
    const ordenados = [...itens].sort((a, b) => {
      const ac = (a.categoria || '').trim();
      const bc = (b.categoria || '').trim();
      const asub = (a.subcategoria || '').trim();
      const bsub = (b.subcategoria || '').trim();
      const aVazio = !ac && !asub ? 1 : 0;
      const bVazio = !bc && !bsub ? 1 : 0;
      if (aVazio !== bVazio) return aVazio - bVazio;
      const cmp = `${ac}|||${asub}|||${a.nome}`.localeCompare(`${bc}|||${bsub}|||${b.nome}`, 'pt-BR');
      return cmp;
    });

    let html = '';
    let catAtual = null;
    let subAtual = null;
    ordenados.forEach(item => {
      const cat = (item.categoria || '').trim() || 'SEM CATEGORIA';
      const sub = (item.subcategoria || '').trim();
      if (cat !== catAtual) {
        catAtual = cat;
        subAtual = null;
        html += `<li class="cad-grupo-titulo">📁 ${escapeHtml(cat)}</li>`;
      }
      if (sub && sub !== subAtual) {
        subAtual = sub;
        html += `<li class="cad-subgrupo-titulo">↳ ${escapeHtml(sub)}</li>`;
      } else if (!sub && subAtual !== '') {
        subAtual = '';
      }
      html += renderItemHtml(item);
    });
    ul.innerHTML = html;
  });
}

document.querySelectorAll('.cadastro-form').forEach(f => {
  f.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!conectado || !adminAutenticado) return;
    const tipo = f.dataset.tipo;
    let payload = { tipo };
    let inputNome = null;
    if (tipo === 'exame') {
      inputNome = document.getElementById('exameNomeInput');
      const cat = (document.getElementById('exameCatInput')?.value || '').trim().toUpperCase();
      const subcat = (document.getElementById('exameSubcatInput')?.value || '').trim().toUpperCase();
      const nome = (inputNome?.value || '').trim().toUpperCase();
      if (!nome) return;
      payload = { tipo, nome, categoria: cat, subcategoria: subcat };
    } else {
      inputNome = f.querySelector('input');
      const nome = (inputNome?.value || '').trim().toUpperCase();
      if (!nome) return;
      payload = { tipo, nome };
    }
    try {
      await api('/api/cadastros', {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      if (inputNome) {
        inputNome.value = '';
        inputNome.focus();
      }
      await recarregarCadastros();
      mostrarMsg('Item adicionado com sucesso.', 'ok');
    } catch (err) {
      mostrarMsg('Erro ao cadastrar: ' + err.message, 'erro');
    }
  });
});

telaCadastros.addEventListener('click', async (e) => {
  const btn = e.target.closest('button[data-acao]');
  if (!btn || !adminAutenticado) return;
  const li = btn.closest('li');
  const id = Number(li.dataset.id);
  const acao = btn.dataset.acao;

  if (acao === 'toggle') {
    const ativoAtual = li.dataset.ativo === '1';
    try {
      await api('/api/cadastros/' + id, {
        method: 'PUT',
        body: JSON.stringify({ ativo: !ativoAtual })
      });
      await recarregarCadastros();
      mostrarMsg(ativoAtual ? 'Item desativado.' : 'Item reativado.', 'ok');
    } catch (err) {
      mostrarMsg('Erro ao atualizar cadastro: ' + err.message, 'erro');
    }
  } else if (acao === 'categoria') {
    const catAtual = li.dataset.categoria || '';
    const subAtual = li.dataset.subcategoria || '';
    const novaCat = prompt('Categoria do exame (ex: ESQUELETO AXIAL — deixe vazio para remover):', catAtual);
    if (novaCat === null) return;
    const novaSub = prompt('Subcategoria do exame (ex: CRÂNIO, SEIOS DA FACE — opcional):', subAtual);
    if (novaSub === null) return;
    try {
      await api('/api/cadastros/' + id, {
        method: 'PUT',
        body: JSON.stringify({
          categoria: novaCat.trim().toUpperCase().slice(0, 60),
          subcategoria: novaSub.trim().toUpperCase().slice(0, 60)
        })
      });
      await recarregarCadastros();
      mostrarMsg('Categoria/subcategoria atualizada.', 'ok');
    } catch (err) {
      mostrarMsg('Erro ao atualizar categoria: ' + err.message, 'erro');
    }
  } else if (acao === 'codigo') {
    const codAtual = li.dataset.codigo || '';
    const novoCod = prompt('Código DICOM estável do exame (máx. 16 caracteres, ex: TORAX_PA):', codAtual);
    if (novoCod === null) return;
    const limpo = novoCod.trim().toUpperCase().slice(0, 16);
    if (!limpo || limpo === codAtual) return;
    try {
      await api('/api/cadastros/' + id, {
        method: 'PUT',
        body: JSON.stringify({ codigo: limpo })
      });
      await recarregarCadastros();
      mostrarMsg('Código DICOM atualizado para "' + limpo + '".', 'ok');
    } catch (err) {
      mostrarMsg('Erro ao atualizar código: ' + err.message, 'erro');
    }
  } else if (acao === 'renomear') {
    const nomeAtual = li.dataset.nome || '';
    const novoNome = prompt('Editar nome do item:', nomeAtual);
    if (novoNome === null) return;
    const limpo = novoNome.trim().toUpperCase();
    if (!limpo || limpo === nomeAtual) return;
    try {
      await api('/api/cadastros/' + id, {
        method: 'PUT',
        body: JSON.stringify({ nome: limpo })
      });
      await recarregarCadastros();
      mostrarMsg('Item atualizado para "' + limpo + '".', 'ok');
    } catch (err) {
      mostrarMsg('Erro ao renomear: ' + err.message, 'erro');
    }
  } else if (acao === 'excluir') {
    const nomeItem = li.dataset.nome || '';
    if (!confirm(`Excluir "${nomeItem}" da lista de seleção?\n(Os registros já salvos anteriormente não serão afetados.)`)) return;
    try {
      await api('/api/cadastros/' + id, { method: 'DELETE' });
      await recarregarCadastros();
      mostrarMsg('Item "' + nomeItem + '" excluído da lista.', 'ok');
    } catch (err) {
      mostrarMsg('Erro ao excluir item: ' + err.message, 'erro');
    }
  }
});

/* ===== MAIÚSCULO EM TEMPO REAL NOS CAMPOS DE TEXTO ===== */
function forcarMaiusculoInput(el) {
  if (!el) return;
  el.addEventListener('input', () => {
    const pos = el.selectionStart;
    const up = el.value.toUpperCase();
    if (el.value !== up) {
      el.value = up;
      try { el.setSelectionRange(pos, pos); } catch (e) {}
    }
  });
}
['nome', 'faa', 'tecnico'].forEach(id => forcarMaiusculoInput(document.getElementById(id)));
document.querySelectorAll('.cadastro-form input').forEach(forcarMaiusculoInput);

/* ===== OLHINHO NOS CAMPOS DE SENHA + AVISO CAPS LOCK ===== */
function ativarOlhoSenhas() {
  document.querySelectorAll('input[type="password"]').forEach(input => {
    if (input.dataset.olhoAtivo) return;
    input.dataset.olhoAtivo = '1';

    const wrap = document.createElement('div');
    wrap.className = 'senha-wrap';
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    const capsTag = document.createElement('span');
    capsTag.className = 'capslock-tag';
    capsTag.textContent = 'CAPS LOCK';
    wrap.appendChild(capsTag);

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn-ver-senha';
    btn.setAttribute('aria-label', 'Mostrar ou ocultar senha');
    btn.setAttribute('aria-pressed', 'false');
    btn.title = 'Mostrar senha';
    btn.textContent = '👁️';
    wrap.appendChild(btn);

    btn.addEventListener('click', () => {
      const mostrar = input.type === 'password';
      input.type = mostrar ? 'text' : 'password';
      btn.setAttribute('aria-pressed', mostrar ? 'true' : 'false');
      btn.title = mostrar ? 'Ocultar senha' : 'Mostrar senha';
      btn.textContent = mostrar ? '🙈' : '👁️';
      input.focus();
    });

    const atualizarCaps = (e) => {
      if (typeof e.getModifierState === 'function') {
        wrap.classList.toggle('capslock-ativo', e.getModifierState('CapsLock'));
      }
    };
    input.addEventListener('keydown', atualizarCaps);
    input.addEventListener('keyup', atualizarCaps);
    input.addEventListener('blur', () => wrap.classList.remove('capslock-ativo'));
  });
}
ativarOlhoSenhas();

/* ===== INICIALIZAÇÃO ===== */
carregarTudo();
