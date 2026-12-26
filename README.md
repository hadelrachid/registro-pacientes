# UPA 24 H - Eugênio de Melo — Registro de Radiologia (`v1.1.0`)

[![Testes Automatizados (CI)](https://github.com/hadelrachid/registro-pacientes/actions/workflows/ci.yml/badge.svg)](https://github.com/hadelrachid/registro-pacientes/actions/workflows/ci.yml)
[![Licença MIT](https://img.shields.io/badge/Licen%C3%A7a-MIT-blue.svg)](LICENSE)

Sistema local e **100% portátil** para registro, consulta, contabilidade e dashboards gerenciais de exames radiológicos — **Prefeitura de São José dos Campos/SP**.

Desenvolvido com **Python (apenas biblioteca padrão)** + **SQLite em modo WAL** + **HTML/CSS/JS** (zero dependências externas, sem necessidade de instalação nos computadores).

---

## Principais Recursos

* **Armazenamento resiliente em SQLite (`data/radiologia.db`):**
  * Modo `WAL` (`synchronous=FULL`), resistente a quedas de energia.
  * Numeração sequencial **mensal** automática (reinicia em `1` a cada novo mês).
  * **Backup automático diário** via `VACUUM INTO` em `data/backups/` (mantém os últimos 30 dias), além de backup manual e download do `.db`.
  * Exclusão lógica nos registros individuais para preservar histórico e auditoria.
* **Registro rápido e padronizado:**
  * Todos os campos de texto são padronizados automaticamente em **MAIÚSCULO**.
  * **Exames com múltipla seleção** em janela retrátil com filtro rápido e sugestão automática de incidências.
  * **Técnico responsável** em combobox editável (seleciona da lista cadastrada ou permite digitar livremente caso não esteja cadastrado).
  * 3 temas visuais: **Claro**, **Noturno** e **Dark**.
* **Dashboards Gerenciais e Exportação Profissional:**
  * KPIs separados de **Adultos Atendidos** e **Pediatria Atendida**, Total de Exames, Incidências e Técnicos Ativos.
  * Contabilização por **Dia da Semana (Domingo a Sábado)** com gráfico empilhado Adulto × Pediatria.
  * **Rendimento Diário por Técnico** totalizado até o fechamento do mês.
  * **Exportação Excel (`.xlsx`)** gerada pelo Python já formatada para impressão A4 (paisagem/retrato, ajuste em 1 página de largura, cabeçalho repetido em todas as folhas e 8 abas, incluindo `Dia da Semana`, `Rendimento Diário` e `Técnico x Exame`).
  * **Exportação Anual em `.zip`:** gera 1 planilha formatada para cada mês do ano + consolidado anual.
* **Área do Administrador (`🔐 Admin`):**
  * Autenticação protegida por senha com hash `PBKDF2-HMAC-SHA256` (senha inicial padrão: `1234`, alterável na própria tela).
  * **Cadastros:** adicionar, renomear, desativar/reativar e excluir Médicos, Clínicas, Exames e Técnicos.
  * **Área de Estudo & Contabilidade:** permite analisar o banco atual ou **recarregar arquivos `.xlsx` / `.zip` antigos para estudo** sem alterar o banco vivo, com matriz `Técnico × Tipo de Exame` e relatório gerencial pronto para impressão/PDF.
  * **Mini-RIS (DICOM Modality Worklist — MWL):** servidor DICOM embutido (`C-ECHO` e `C-FIND`) compatível com **Vieworks VXvue (DR)** e **Agfa CR 15-X / Agfa NX (CR)**, configurável na aba Admin (`AE Title`, porta, modalidade `AUTO`/`DX`/`CR`, fila de pendentes).
  * **Arquivo & Limpeza:** atualização automática via GitHub Releases (preservando `data/` e `python/`), fechamento anual (backup `.db` + `.zip` anual automático antes de limpar) e botão de emergência para zerar registros de teste do mês corrente.

---

## Como Executar

### 1. Em um computador com Python 3.8+ instalado
Clique duas vezes em **`iniciar.bat`** (ou execute `python servidor.py`).  
O navegador abrirá automaticamente em `http://127.0.0.1:8080`.

### 2. Modo 100% Portátil (PC sem Python instalado / Pendrive)
1. Baixe o **Windows embeddable package (64-bit)** no site oficial [python.org](https://www.python.org/downloads/windows/).
2. Extraia o conteúdo dentro de uma subpasta chamada **`python/`** na raiz do projeto (`registro-pacientes/python/python.exe`).
3. Execute **`iniciar.bat`** — ele detecta automaticamente o Python embutido.
4. Opcional: execute **`criar-atalho-area-de-trabalho.bat`** para criar um atalho na Área de Trabalho com o ícone `img/olho.ico`.

---

## Estrutura do Projeto

```text
registro-pacientes/
├── css/
│   └── style.css
├── img/
│   ├── logo.png
│   └── olho.ico
├── js/
│   ├── app.js
│   ├── chart.umd.min.js
│   ├── dashboard.js
│   └── estudo.js
├── exportar_xlsx.py
├── servidor.py
├── index.html
├── iniciar.bat
├── criar-atalho-area-de-trabalho.bat
├── LEIA-ME.txt
├── README.md
└── LICENSE
```

*(As pastas `data/` e `python/` não são versionadas no Git por privacidade/LGPD e portabilidade — veja `.gitignore`.)*

---

## Licença

Este projeto está licenciado sob a **Licença MIT** — veja o arquivo [LICENSE](LICENSE) para mais detalhes.
