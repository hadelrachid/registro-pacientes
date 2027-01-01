<p align="center">
  <img src="img/banner.svg" alt="Registro de Radiologia — Mini-RIS Portátil & DICOM Worklist" width="100%">
</p>

<p align="center">
  <a href="https://github.com/hadelrachid/registro-pacientes/actions/workflows/ci.yml">
    <img src="https://github.com/hadelrachid/registro-pacientes/actions/workflows/ci.yml/badge.svg" alt="Testes Automatizados (CI)">
  </a>
  <a href="https://github.com/hadelrachid/registro-pacientes/releases/latest">
    <img src="https://img.shields.io/github/v/release/hadelrachid/registro-pacientes?label=Release&color=c9a227" alt="Última Release">
  </a>
  <img src="https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?logo=sqlite&logoColor=white" alt="SQLite WAL">
  <img src="https://img.shields.io/badge/DICOM-MWL%20(C--FIND%20%2F%20C--ECHO)-1f6feb" alt="DICOM MWL">
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/Licen%C3%A7a-MIT-2ea44f" alt="Licença MIT">
  </a>
</p>

<p align="center">
  <strong>🇧🇷 Português</strong> · <a href="README-en.md">🇺🇸 English</a>
</p>

---

## Por que este projeto existe?

Este sistema nasceu na linha de frente da **UPA 24 H — Eugênio de Melo (Prefeitura de São José dos Campos/SP)** para resolver uma dor muito comum em setores de radiologia pública e pequenas clínicas:

> **Planilhas de Excel/Calc usadas como banco de dados travam, corrompem em quedas de energia, perdem histórico e obrigam o técnico a digitar o mesmo paciente duas vezes — no controle interno e no console do Raio-X (DR/CR).**

A proposta aqui é radicalmente prática: um **Mini-RIS leve, offline-first e 100% portátil**, capaz de rodar até a partir de um pendrive em computadores restritos (usando *Python Windows Embeddable*), **sem precisar instalar banco de dados, Docker ou servidores complexos** — e que ainda conversa diretamente com equipamentos **DR** e **CR** via **DICOM Modality Worklist**.

Se você trabalha com saúde pública, radiologia, informática médica ou simplesmente gosta de projetos open-source com impacto real no dia a dia de quem atende pacientes, **você é muito bem-vindo(a) para usar, adaptar e contribuir!**

---

## Stack Tecnológica

Mantivemos a arquitetura intencionalmente enxuta para facilitar a manutenção e baixar a barreira de entrada para novos contribuidores:

| Camada | Tecnologias | Por que escolhemos? |
| :--- | :--- | :--- |
| **Backend & API** | **Python 3.8+** (`http.server`, `sqlite3`, `zipfile`, `xml.etree`) | Roda em modo portátil (*embeddable*) com zero dependências externas para o núcleo. |
| **Banco de Dados** | **SQLite** em modo `WAL` (`synchronous=FULL`) | Um único arquivo `.db`, resistente a quedas de energia e com backups atômicos via `VACUUM INTO`. |
| **Mini-RIS / DICOM** | **pydicom** + **pynetdicom** (100% Python puro) | Servidor **DICOM MWL SCP** (`C-ECHO` + `C-FIND`) compatível com **Vieworks VXvue (DR)** e **Agfa CR 15-X (NX)**. |
| **Exportação Excel** | Gerador **OpenXML (`.xlsx`) puro em Python** | Planilhas já formatadas para impressão A4 (paisagem/retrato, cabeçalho repetido, bordas e 8 abas). |
| **Frontend** | **HTML5, CSS3 e Vanilla JavaScript** + **Chart.js** | Zero etapa de build (`npm`/`webpack`), carregamento instantâneo e 3 temas (Claro, Noturno e Dark). |
| **Qualidade (CI)** | **Python `unittest`** + **GitHub Actions** | **15 suítes automatizadas** em **Windows** e **Ubuntu** cobrindo API, SQLite, backups, segurança, Excel, ZIP, SHA-256, categorias e DICOM MWL real. |

---

## Arquitetura Pragmática & Princípios SOLID

<p align="center">
  <a href="https://gitdiagram.com/hadelrachid/registro-pacientes?utm_source=readme&utm_medium=picture">
    <img src="https://gitdiagram.com/hadelrachid/registro-pacientes/diagram.png" alt="Diagrama de Arquitetura de hadelrachid/registro-pacientes" width="100%">
  </a>
  <br>
  <sub><em>Clique no diagrama acima para explorar a arquitetura interativa no GitDiagram.</em></sub>
</p>

Em vez de criar dezenas de camadas abstratas difíceis de manter em ambiente hospitalar restrito, aplicamos **SOLID na medida certa** para manter o projeto enxuto (~350 KB de código próprio), portátil e fácil de evoluir:

* **Responsabilidade Única (S):** cada motor crítico vive no seu próprio módulo — `dicom_mwl.py` (DICOM MWL SCP), `exportar_xlsx.py` (gerador OpenXML/ZIP), `atualizar.py` (Auto-Updater SHA-256 + backup/restore), `simulador_console.py` (simulador DR/CR) e `servidor.py` (API HTTP + SQLite + autenticação).
* **Aberto/Fechado (O):** novos equipamentos, fabricantes e modalidades (`DX`, `CR`, `DR`, `CT`, `MR`, `US`, `MG`, `RF`, `OT`) são adicionados diretamente pelo painel Admin na tabela `equipamentos_dicom`, sem alterar uma linha do motor DICOM.
* **Inversão de Dependência (D):** `MiniRisService` não importa nem conhece o SQLite — recebe apenas callbacks injetados (`buscar_registros_fn`, `buscar_codigos_fn`, `buscar_equipamentos_fn`), facilitando testes isolados e futura migração para banco central se necessário.
* **Por que SQLite WAL em vez de MySQL?** Zero instalação (roda até de pendrive sem XAMPP ou serviço de banco), backup atômico em arquivo único (`VACUUM INTO`), altíssima confiabilidade contra quedas de energia e desempenho com folga para o volume de qualquer UPA ou clínica.
* **Conexão em rede sem complicação:** funciona tanto local (`127.0.0.1`) quanto em rede (`0.0.0.0`, liberando a porta **TCP `4006`** no firewall) usando apenas **IP + Porta + AE Title** — **não exige endereço MAC** (MAC só é usado opcionalmente pela TI se quiser fixar o IP via reserva de DHCP no roteador).

---

## O que o sistema já faz (`v1.7.1`)

### 1. Identidade Visual Configurável (White-Label para qualquer Unidade)
* **Título, Subtítulo, Logotipo e Formato de ID PACS personalizáveis** diretamente em **🔐 Admin → 🗄️ Arquivo & Limpeza** (sem editar código).
* **Gerador automático de ID PACS / Worklist:** concatena automaticamente **Sigla da Unidade + Inicial da Clínica (`A` Adulto / `P` Pediatria) + FAA + Data** (ex.: `EM A2213/27/12/2026` ou `EM P2213/27/12/2026`) — evitando colisão de `PatientID` no PACS quando a FAA reinicia todo mês. Congelado na criação (recalculado apenas se a FAA for corrigida), exibido ao vivo no formulário, na aba Consultar e enviado automaticamente no campo `PatientID` da Worklist DICOM para o CR/DR.
* O logotipo enviado (PNG/JPG/WEBP) é **padronizado automaticamente em `256×256px` PNG** e aplicado no cabeçalho, favicon, relatórios impressos/PDF e cabeçalhos das planilhas Excel exportadas — permitindo que qualquer UPA (ex.: *UPA Novo Horizonte*), pronto-socorro ou clínica adapte o sistema em segundos.

### 2. Registro, Livro Digital e Auditoria
* **Numeração mensal automática:** reinicia em `1` a cada novo mês, seguindo o livro de registro radiológico.
* **Exames organizados em Categorias, Subcategorias e Incidências (definidos pelo usuário):** no painel **Admin → Cadastros**, crie livremente sua própria hierarquia (ex.: `ESQUELETO AXIAL → CRÂNIO → CRÂNIO AP / CRÂNIO PA`, `ESQUELETO AXIAL → SEIOS DA FACE → MENTONASO / FRONTONASO`) com autocomplete, botão `📁` para categorizar exames já cadastrados e **códigos DICOM estáveis** (`🏷️`). No formulário de registro, selecione múltiplos exames navegando por abas de categoria, grupos recolhíveis de subcategoria e busca instantânea; na aba **Consultar**, pacientes com 2 ou mais exames aparecem de forma compacta com badge **`+N ▾`** que abre um painel retrátil flutuante com todos os exames em *chips*, mantendo a tabela sempre alinhada.
* **Técnico em combobox editável:** escolha da lista oficial ou digite livremente em caso de plantonista substituto.
* **Separação de Status MWL × Status de Execução:** controle independente entre fila Worklist (`⏳ MWL` / `✅ MWL`) e execução do exame (`Não iniciado`, `Em andamento`, `Realizado`, `Cancelado`).
* **Histórico de Auditoria (`registro_eventos`):** trilha imutável registrando criações, edições, exclusões lógicas e mudanças de status, consultável na aba Admin.
* **Padronização automática em MAIÚSCULO** no formulário e na API (incluindo acentuação).
* **Resiliência de dados:** backup diário automático atualizado **a cada 15 minutos** após novas gravações (`VACUUM INTO` em arquivo temporário + validação `PRAGMA quick_check` + substituição atômica, retenção de 30 dias), backup dedicado pré-atualização (`data/backups/pre-update/` com SHA-256), migração automática ao restaurar backups antigos sem precisar reiniciar e bloqueio seguro caso o banco esteja corrompido sem backup íntegro.

### 3. Mini-RIS — Servidor DICOM Modality Worklist (MWL) Genérico & Simulador
* Servidor **DICOM MWL** embarcado e **agnóstico a fabricante** rodando em paralelo ao servidor web (`127.0.0.1:4006` local ou `0.0.0.0` em rede local, com detecção automática do IP real da máquina).
* **Cadastro dinâmico e ilimitado de equipamentos DICOM:** cadastre quantos consoles e modalidades precisar diretamente em **🔐 Admin → 📡 Mini-RIS** (`DX`, `CR`, `DR`, `CT`, `MR`, `US`, `MG`, `RF`, `OT`), cada um com seu próprio `Calling AE Title`, `Station AE`, `Station Name`, `IP permitido`, **codificação individual** (`ISO_IR 100` ou `ASCII` puro por equipamento!) e **modo `SPS` individual** (agrupado ou 1 etapa por exame). Já vem pré-configurado com **Vieworks VXvue (`DX`)** e **Agfa CR 15-X (`CR`)** como exemplos editáveis.
* Sem limite arbitrário de pendentes (testado com **>500 registros**), filtro AND de `ScheduledStationName`, busca parcial `PersonName` (`MARIA^*`), opção de **1 etapa `SPS` por exame** ou agrupado, `OperatorsName` correto para o técnico e **log ao vivo de conexões DICOM** no painel Admin.
* **Diagnóstico de Conexão (Semáforo 🟢/🟡/🔴) no Admin:** botão **🩺 Testar Conexão** com auto-teste DICOM `C-ECHO` no Mini-RIS + verificação TCP/DICOM em qualquer IP/Porta do CR ou DR, informando a causa exata de falhas (timeout, firewall, porta fechada) e garantindo operação independente do Livro Digital.
* **Simulador Visual Paralelo DR/CR (`abrir-simulador-dr-cr.bat` / `simulador_console.py` / `simulador/index.html`):** pode ser aberto com 1 clique pelo botão **🖥️ Abrir Simulador DR/CR** na aba Admin ou executando `abrir-simulador-dr-cr.bat` (`http://127.0.0.1:8085`). Simula em tempo real o **Vieworks VXvue (`DX`)** — incluindo tela de **Exposure Mode** com mapa anatômico, parâmetros APR (`kVp`/`mAs`), aquisição simulada e overlays DICOM — e o **Agfa CR 15-X (`CR`)**, com Worklist real (`C-FIND`), Auto-Refresh, preenchimento automático dos dados do paciente ao clicar, teste de estresse (20x) e escuta `C-ECHO` na porta `11112` para validar o semáforo de diagnóstico do Admin.
* **Simulador CLI (`simulador_dr_cr.py` / `simular-dr-cr.bat`):** validação estrita automatizada de `C-ECHO`, `C-FIND`, filtros AND e 20 conexões simultâneas.

### 4. Dashboards Gerenciais, Área de Estudo & Relatórios
* **KPIs completos:** Atendimentos, **Adultos Atendidos (%)**, **Pediatria Atendida (%)**, Total de Exames, Incidências e Técnicos Ativos.
* **Dia da Semana (Domingo a Sábado):** tabela e gráfico empilhado comparando **Adulto × Pediatria**.
* **Rendimento Diário por Técnico:** produtividade dia a dia totalizada até o fechamento do mês.
* **Área de Estudo & Contabilidade (Admin):** recarregue arquivos `.xlsx` ou `.zip` antigos para análise sem tocar no banco ativo, com matriz **`Técnico × Tipo de Exame`**.
* **Exportação Excel (`.xlsx`) formatada para impressão A4** + **Pacote Anual (`.zip`)** com 1 planilha por mês + consolidado anual.
* **Painel Admin (`🔐 Admin`):** protegido por senha (`PBKDF2-HMAC-SHA256`), com gestão de cadastros, configuração do Mini-RIS, fechamento anual, limpeza de emergência do mês, **atualização automática verificada por `SHA-256`** via GitHub Releases (`registro-pacientes-v*.zip` + `.sha256` + `manifest.json`, atualização delta atômica) e **backup dedicado pré-atualização em `data/backups/pre-update/`** com **restauração automática em caso de falha** e botão de restauração no Admin.

### 5. Segurança & Proteção de Dados Sensíveis de Pacientes (Login de Plantão)
Para proteger os **dados sensíveis de saúde dos pacientes** (nome completo, FAA, data de nascimento, exames solicitados e histórico clínico) em estações compartilhadas de pronto-socorro ou rede local, o sistema conta com controle de acesso projetado especificamente para a rotina de uma **UPA 24 horas**:

* **Login de Plantão Opcional (ativável em `🔐 Admin → 🪪 Plantão`):** vem desativado por padrão para facilitar os testes iniciais em estação única e pode ser ativado a qualquer momento pelo administrador.
* **Separação arquitetural obrigatória (Humano × Equipamento):**
  * **Agenda (autenticação humana por plantão):** técnicos (`TECNICO`) e recepção (`RECEPCAO`) fazem login **uma única vez no início do plantão** (sessão configurável de **6h, 8h, 12h ou 24h**, sem pedir senha a cada paciente). O nome do técnico logado é pré-preenchido automaticamente nos registros e gravado na trilha imutável de auditoria (`registro_eventos`).
  * **Equipamentos CR/DR (identificação técnica DICOM):** o **Agfa CR 15-X** e o **Vieworks VXvue** continuam consultando a Worklist DICOM automaticamente via **Calling AE Title / Modo Restrito**, sem nunca exigir senha humana.
* **Acessibilidade nos campos de senha:** todos os campos de senha possuem botão **olhinho (`👁️` / `🙈`)** para visualizar o que foi digitado e **alerta automático de `CAPS LOCK`**, evitando bloqueios acidentais durante plantões corridos.
* **Proteção contra acesso indevido:** troca obrigatória da senha inicial `1234` no primeiro acesso ao Admin; validação de `Host`, `Origin` e `Content-Type: application/json` contra CSRF/DNS Rebinding; Modo Restrito DICOM *fail-closed* exigindo **Calling AE Title + IP cadastrado**; e, quando o Login de Plantão está ativado, todas as rotas de leitura (`GET /api/registros`), exportação (`Excel`/`ZIP`) e backup exigem sessão autenticada (com download do `.db` restrito ao Administrador). Senhas usam `PBKDF2-HMAC-SHA256`, bloqueio após 5 falhas (`HTTP 429`) e **trilha de auditoria protegida por triggers imutáveis no SQLite**.

---

## Como Instalar e Executar

### Instalação Automática em 1 Clique (Windows — Recomendado)
Não precisa ter Python nem `pip` instalados no computador!

1. Baixe o código (botão **Code → Download ZIP** ou a última [Release](https://github.com/hadelrachid/registro-pacientes/releases/latest)) e extraia a pasta.
2. Dê duplo clique em **`instalar.bat`**.
   * Ele baixa automaticamente o **Python 3.12 Embeddable (64-bit)**, instala **`pydicom`** e **`pynetdicom`** dentro da própria pasta `python/`, permite definir o **Nome da sua Unidade**, cria o **atalho com ícone de olho na Área de Trabalho** e já abre o sistema!
3. **Para levar offline em pendrive** (para computadores da UPA sem internet): rode `instalar.bat` uma única vez em um PC com internet e copie a pasta inteira para o pendrive.

*(Senha inicial do Admin: `1234` — altere no primeiro acesso.)*

### Em ambiente de desenvolvimento (Linux / macOS / Windows com Python 3.8+)
```bash
git clone https://github.com/hadelrachid/registro-pacientes.git
cd registro-pacientes
python -m pip install pydicom pynetdicom   # opcional: habilita o Mini-RIS DICOM
python servidor.py
```
Acesse `http://127.0.0.1:8080` (ou clique duas vezes em `iniciar.bat` no Windows; use `iniciar-rede.bat` se quiser liberar acesso na rede local).

### Testando o Mini-RIS com o Simulador Visual DR/CR (sem precisar do equipamento físico)
Você pode validar toda a comunicação DICOM Worklist (`C-ECHO` + `C-FIND`) no próprio computador antes de ligar no Raio-X real:

1. Inicie o sistema normalmente (`iniciar.bat`).
2. Abra **🔐 Admin → 📡 Mini-RIS (Worklist)** e clique em **🖥️ Abrir Simulador DR/CR** (ou dê duplo clique em **`abrir-simulador-dr-cr.bat`**).
3. No simulador (`http://127.0.0.1:8085`), alterne entre **Vieworks VXvue (DR / `DX`)** e **Agfa CR 15-X (`CR`)**, clique em **Atualizar Worklist**, selecione um paciente registrado no Livro Digital e teste a simulação de exposição!

---

## Roadmap & Oportunidades para Escalar (Devs são bem-vindos!)

Queremos evoluir este projeto para que **qualquer UPA, pronto-socorro ou clínica** possa ter um Mini-RIS confiável e gratuito. Algumas frentes abertas onde contribuições farão enorme diferença:

* [ ] **DICOM MPPS (Modality Performed Procedure Step):** receber automaticamente do DR/CR a confirmação de que o exame foi finalizado e atualizar `mwl_status = 'REALIZADO'` sem intervenção manual.
* [ ] **Integração com PACS / Orthanc (`C-STORE` / `Q/R`):** vincular estudos finalizados e abrir miniaturas/estudos direto pela aba de consulta.
* [ ] **Modo Multi-Estação (Rede Local):** sincronização em tempo real entre recepção no guichê e múltiplas salas de exame (autenticação individual por plantão e trilha imutável de auditoria já disponíveis).
* [ ] **Integração HL7 v2 (`ORM^O01`) & APIs de Prontuário (e-SUS / MV / Tasy):** importar pedidos automaticamente do prontuário eletrônico da unidade.
* [ ] **Modularização do backend (`backend/`):** separar `servidor.py` em camadas menores (`db`, `auth`, `routes`, `backups`) à medida que novas integrações crescerem.
* [ ] **Internacionalização (PT-BR / EN / ES)** e empacotamento opcional em desktop nativo (**Tauri** ou executável único).

---

## Como Contribuir

Contribuições de todos os níveis são bem-vindas — desde correções de bugs e melhorias de acessibilidade até novos recursos DICOM/HL7!

> **🤖 Usando Inteligência Artificial para ajudar no desenvolvimento ou auditoria?**  
> Recomendamos utilizar o projeto [**Update-Project**](https://github.com/hadelrachid/update-project) para consolidar e mapear o código-fonte atualizado antes de enviar contexto para uma IA (ChatGPT, Claude, Gemini etc.). Isso garante que a IA audite o código **real** do projeto — evitando alucinações, invenção de rotas inexistentes ou quebras de compatibilidade.

1. Faça um **Fork** do repositório e crie uma branch para sua melhoria:
   ```bash
   git checkout -b feat/minha-melhoria
   ```
2. Execute a suíte de testes automatizados (roda em ~2 segundos usando banco isolado em memória/temp):
   ```bash
   python -m unittest discover -s tests -p "test_*.py" -v
   ```
3. Garanta que o CI passe e abra um **Pull Request** descrevendo claramente o problema resolvido e como testar.

Tem uma ideia, sugestão clínica ou encontrou um bug em algum modelo de DR/CR? Abra uma [**Issue**](https://github.com/hadelrachid/registro-pacientes/issues)!

---

## Licença

Distribuído sob a **Licença MIT** — livre para uso, modificação e distribuição em instituições públicas e privadas. Veja [LICENSE](LICENSE) para detalhes.
