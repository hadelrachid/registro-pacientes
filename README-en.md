<p align="center">
  <img src="img/banner.svg" alt="Radiology Registration — Portable Mini-RIS & DICOM Worklist" width="100%">
</p>

<p align="center">
  <a href="https://github.com/hadelrachid/registro-pacientes/actions/workflows/ci.yml">
    <img src="https://github.com/hadelrachid/registro-pacientes/actions/workflows/ci.yml/badge.svg" alt="Automated Tests (CI)">
  </a>
  <a href="https://github.com/hadelrachid/registro-pacientes/releases/latest">
    <img src="https://img.shields.io/github/v/release/hadelrachid/registro-pacientes?label=Release&color=c9a227" alt="Latest Release">
  </a>
  <img src="https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?logo=sqlite&logoColor=white" alt="SQLite WAL">
  <img src="https://img.shields.io/badge/DICOM-MWL%20(C--FIND%20%2F%20C--ECHO)-1f6feb" alt="DICOM MWL">
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-MIT-2ea44f" alt="MIT License">
  </a>
</p>

<p align="center">
  <a href="README.md">🇧🇷 Português</a> · <strong>🇺🇸 English</strong>
</p>

---

## Why does this project exist?

This system was born on the front lines of **UPA 24 H — Eugênio de Melo (São José dos Campos/SP, Brazil)** to solve a very common pain point in public radiology departments and small imaging clinics:

> **Excel/Calc spreadsheets used as databases freeze, corrupt during power outages, lose history, and force radiologic technologists to type the same patient twice — once in the internal logbook and again on the X-ray console (DR/CR).**

The proposal is radically practical: a **lightweight, offline-first, 100% portable Mini-RIS** that can even run straight from a USB flash drive on restricted Windows workstations (using *Python Windows Embeddable*), **without installing database servers, Docker, or complex infrastructure** — while speaking directly to **DR**, **CR**, and other imaging modalities via **DICOM Modality Worklist (MWL)**.

If you work in public healthcare, radiology, medical informatics, or simply enjoy open-source software with real-world impact on patient care, **you are very welcome to use, adapt, and contribute!**

---

## Tech Stack

We kept the architecture intentionally lean to make maintenance easy and lower the barrier to entry for contributors:

| Layer | Technologies | Why we chose it |
| :--- | :--- | :--- |
| **Backend & API** | **Python 3.8+** (`http.server`, `sqlite3`, `zipfile`, `xml.etree`) | Runs in portable (*embeddable*) mode with zero external dependencies for the core. |
| **Database** | **SQLite** in `WAL` mode (`synchronous=FULL`) | Single `.db` file, resilient to power loss, with atomic backups via `VACUUM INTO`. |
| **Mini-RIS / DICOM** | **pydicom** + **pynetdicom** (100% pure Python) | Generic **DICOM MWL SCP** server (`C-ECHO` + `C-FIND`) compatible with **Vieworks VXvue (DR)**, **Agfa CR 15-X (NX)**, and other modalities. |
| **Excel Export** | **Pure-Python OpenXML (`.xlsx`) generator** | Print-ready A4 spreadsheets (landscape/portrait, repeated headers, borders, and 8 tabs). |
| **Frontend** | **HTML5, CSS3, Vanilla JavaScript** + **Chart.js** | Zero build step (`npm`/`webpack`), instant load, and 3 themes (Light, Night, Dark). |
| **Quality (CI)** | **Python `unittest`** + **GitHub Actions** | **15 automated test suites** on **Windows** and **Ubuntu** covering API, SQLite, backups, security, Excel, ZIP, SHA-256 updates, exam categories, and real DICOM MWL. |

---

## Pragmatic Architecture & SOLID Principles

<p align="center">
  <a href="https://gitdiagram.com/hadelrachid/registro-pacientes?utm_source=readme&utm_medium=picture">
    <img src="https://gitdiagram.com/hadelrachid/registro-pacientes/diagram.png" alt="Architecture diagram of hadelrachid/registro-pacientes" width="100%">
  </a>
  <br>
  <sub><em>Click the diagram above to explore the interactive architecture on GitDiagram.</em></sub>
</p>

Instead of creating dozens of abstract layers that are hard to maintain in restricted hospital environments, we apply **SOLID pragmatically** to keep the project compact (~350 KB of source code), portable, and easy to evolve:

* **Single Responsibility (S):** each critical engine lives in its own module — `dicom_mwl.py` (DICOM MWL SCP), `exportar_xlsx.py` (OpenXML/ZIP generator), `atualizar.py` (SHA-256 Auto-Updater + backup/restore), `simulador_console.py` (DR/CR simulator), and `servidor.py` (HTTP API + SQLite + auth).
* **Open/Closed (O):** new equipment, vendors, and modalities (`DX`, `CR`, `DR`, `CT`, `MR`, `US`, `MG`, `RF`, `OT`) are added directly from the Admin UI in the `equipamentos_dicom` table without touching a single line of the DICOM engine.
* **Dependency Inversion (D):** `MiniRisService` neither imports nor knows SQLite — it receives injected callbacks (`buscar_registros_fn`, `buscar_codigos_fn`, `buscar_equipamentos_fn`), making isolated testing and future migration to a central database straightforward.
* **Why SQLite WAL instead of MySQL?** Zero installation (runs from a USB drive without XAMPP or DB services), single-file atomic backups (`VACUUM INTO`), high power-loss resilience, and plenty of performance for any urgent-care unit or clinic.
* **Hassle-free network mode:** works both locally (`127.0.0.1`) and over LAN (`0.0.0.0`, opening **TCP port `4006`** in the firewall) using only **IP + Port + AE Title** — **no MAC address required** (MAC is only optionally used by IT for router DHCP IP reservation).

---

## Features (`v1.7.1`)

### 1. White-Label Unit Branding & PACS PatientID Generator
* **Customizable Title, Subtitle, Logo, and PACS ID Format** directly in **🔐 Admin → 🗄️ Arquivo & Limpeza** (no code edits).
* **Automatic PACS / Worklist ID Generator:** automatically formats **Unit Prefix + Clinic Initial (`A` Adult / `P` Pediatric) + FAA + Date** (e.g., `EM A2213/27/12/2026` or `EM P2213/27/12/2026`) — preventing `PatientID` collisions in the PACS when monthly FAA numbering resets. Frozen on creation (recalculated only if the FAA itself is corrected), previewed live in the form, displayed in Consultation, and sent in DICOM `PatientID`.
* Uploaded logos (PNG/JPG/WEBP) are **automatically standardized to `256×256px` PNG** and applied to the header, favicon, print/PDF reports, and Excel exports.

### 2. Digital Logbook, Multi-Exam Picker & Immutable Audit Trail
* **Automatic monthly numbering:** resets to `1` every new month, matching traditional radiology logbooks.
* **User-defined Exam Categories, Subcategories & Views (Multi-Exam Picker):** in **Admin → Cadastros**, build your own hierarchy freely (e.g., `ESQUELETO AXIAL → CRÂNIO → CRÂNIO AP / CRÂNIO PA`, `ESQUELETO AXIAL → SEIOS DA FACE → MENTONASO / FRONTONASO`) with autocomplete, a `📁` button to categorize existing exams, and editable **stable DICOM procedure codes** (`🏷️`). In the registration form, browse by category tabs, collapsible subcategory groups, and instant search; in **Consultation**, records with 2+ exams stay compact with a **`+N ▾`** badge that opens a floating popover listing all exams as chips.
* **Editable technologist combobox:** pick from the official list or type freely for substitute staff.
* **Independent MWL Status × Exam Execution Status:** separate controls for Worklist queue (`⏳ MWL` / `✅ MWL`) and execution state (`Não iniciado`, `Em andamento`, `Realizado`, `Cancelado`), automatically removing completed/canceled exams from the Worklist and restoring them if reopened.
* **Immutable Audit Trail (`registro_eventos`):** protected by SQLite `BEFORE UPDATE` / `BEFORE DELETE` triggers, recording creations, edits (before → after diff), logical deletions, status changes, and administrative actions.
* **Data Resilience:** automatic daily backup updated **every 15 minutes** after new writes (`VACUUM INTO` to temp file + `PRAGMA quick_check` validation + atomic `os.replace`, 30-day retention), dedicated pre-update backups (`data/backups/pre-update/` with SHA-256), automatic schema migration on backup restore without restart, and safe startup blocking if the database is corrupted with no valid backup.

### 3. Mini-RIS — Generic DICOM Modality Worklist (MWL) & DR/CR Simulator
* Embedded, **vendor-agnostic DICOM MWL SCP** running alongside the web server (`127.0.0.1:4006` local or `0.0.0.0` LAN, with automatic local IP detection).
* **Unlimited Dynamic Equipment Registry:** register as many consoles and modalities as needed in **🔐 Admin → 📡 Mini-RIS** (`DX`, `CR`, `DR`, `CT`, `MR`, `US`, `MG`, `RF`, `OT`), each with its own `Calling AE Title`, `Station AE`, `Station Name`, `Allowed IP`, **per-device character encoding** (`ISO_IR 100` Latin-1 or pure `ASCII`), and **per-device `SPS` mode** (grouped or 1 SPS per exam). Pre-seeded with **Vieworks VXvue (`DX`)** and **Agfa CR 15-X (`CR`)** as editable examples.
* **Fail-Closed Strict Mode:** requires both authorized `Calling AE Title` **and** registered `IP` (never trusts client-supplied `ScheduledStationAETitle` and never falls back to legacy defaults if all devices are disabled).
* **Live Connection Diagnostics (🟢/🟡/🔴):** one-click `C-ECHO` self-test + remote TCP/DICOM check for any CR/DR IP and port, while the Digital Logbook continues working independently offline.
* **Parallel Visual DR/CR Simulator (`abrir-simulador-dr-cr.bat` / `simulador_console.py` / `simulador/index.html`):** launches a local web console (`http://127.0.0.1:8085`) performing real `C-ECHO` and `C-FIND` Worklist queries, plus a visual exposure walkthrough and 20x concurrency stress test. *(Note: the simulator validates real DICOM MWL communication; it does not generate clinical DICOM images or send C-STORE to a PACS.)*

### 4. Management Dashboards, Study Area & Print-Ready Excel
* **Complete KPIs:** Total Exams, **Adults (%)**, **Pediatrics (%)**, Procedures, Incidences, and Active Technologists.
* **Day of Week (Sun–Sat)** stacked chart & table (Adult vs. Pediatric) + **Daily Technologist Yield** through month-end closing.
* **Study & Accounting Area (Admin):** reload archived `.xlsx` or `.zip` files in memory without touching the live database, including a **`Technologist × Exam Type`** matrix.
* **Print-Ready A4 Excel (`.xlsx`)** + **Annual Archive (`.zip`)** (1 formatted spreadsheet per month + annual summary; logically deleted records are preserved and flagged as `EXCLUÍDO` in the historical listing while excluded from all statistical totals and averages).
* **Admin Panel (`🔐 Admin`):** protected with `PBKDF2-HMAC-SHA256`, mandatory change of default `1234` password on first login, and **SHA-256 verified delta Auto-Updater** via GitHub Releases.

### 5. Patient Data Protection & Shift Login (24h Urgent-Care Architecture)
* **Optional Shift Login (`🔐 Admin → 🪪 Plantão`):** off by default for quick local testing; when enabled, technologists (`TECNICO`) and reception (`RECEPCAO`) sign in **once per shift** (6h, 8h, 12h, or 24h session — no password prompt per patient), while CR/DR modalities keep querying DICOM MWL via technical identity (`Calling AE + IP`), never human passwords.
* **Password Accessibility:** all password fields feature a show/hide eye toggle (`👁️` / `🙈`) and real-time `CAPS LOCK` warning.
* **Web Hardening:** `Host` and `Origin` validation, strict `Content-Type: application/json`, 2 MB JSON payload limit (`413`), login rate-limiting (`429`), and authenticated `Blob` downloads when Shift Login is active.

---

## Installation & Quick Start

### 1-Click Automatic Installer (Windows — Recommended)
No pre-installed Python or `pip` required!

1. Download the code (**Code → Download ZIP** or the latest [Release](https://github.com/hadelrachid/registro-pacientes/releases/latest)) and extract the folder.
2. Double-click **`instalar.bat`** (or even **`iniciar.bat`**, which auto-installs on first run if `python\` is missing).
   * Automatically downloads **Python 3.12 Embeddable (64-bit)**, installs **`pydicom`** and **`pynetdicom`** inside `python/`, lets you configure your **Unit Name**, creates the **`registro-pacientes-atalho.lnk`** shortcut with an eye icon on your Desktop and project folder, and launches the app!
3. **Offline USB deployment:** run `instalar.bat` once on any PC with internet, then copy the entire folder to a USB drive — it runs 100% offline.

*(Default initial Admin password: `1234` — mandatory change on first login.)*

### Development Environment (Linux / macOS / Windows with Python 3.8+)
```bash
git clone https://github.com/hadelrachid/registro-pacientes.git
cd registro-pacientes
python -m pip install pydicom pynetdicom   # optional: enables DICOM Mini-RIS
python servidor.py
```
Open `http://127.0.0.1:8080` (or use `iniciar-rede.bat` on Windows for LAN access).

---

## Roadmap & Opportunities to Scale

* [ ] **DICOM MPPS (Modality Performed Procedure Step):** automatically receive exam completion notifications from DR/CR consoles and update `mwl_status = 'REALIZADO'`.
* [ ] **PACS / Orthanc Integration (`C-STORE` / `Q/R`):** link completed studies and preview thumbnails directly from Consultation.
* [ ] **Multi-Station LAN Mode:** real-time reception-to-exam-room workflow across multiple rooms.
* [ ] **HL7 v2 (`ORM^O01`) & EHR APIs (e-SUS / MV / Tasy):** import exam orders directly from the hospital EHR.
* [ ] **Progressive Backend Modularization (`backend/`):** split `servidor.py` into smaller layers (`db`, `auth`, `routes`, `backups`) as integrations grow.
* [ ] **Internationalization (PT-BR / EN / ES)** and optional native desktop packaging (**Tauri**).

---

## How to Contribute

Contributions of all levels are welcome — from bug fixes and accessibility improvements to new DICOM/HL7 features!

> **🤖 Using AI to help develop or audit this project?**  
> We strongly recommend using [**Update-Project**](https://github.com/hadelrachid/update-project) to consolidate and map the up-to-date codebase before feeding context to an AI assistant (ChatGPT, Claude, Gemini, etc.). This ensures the AI audits the **actual** code — preventing hallucinations, invented routes, or breaking changes.

1. **Fork** the repository and create a branch for your change:
   ```bash
   git checkout -b feat/my-improvement
   ```
2. Run the full automated test suite (runs in isolated temp storage):
   ```bash
   python -m unittest discover -s tests -p "test_*.py" -v
   ```
3. Make sure CI passes and open a **Pull Request** describing the problem solved and how to test it.

Found a bug or have a clinical/DICOM suggestion? Open an [**Issue**](https://github.com/hadelrachid/registro-pacientes/issues)!

---

## License

Distributed under the **MIT License** — free to use, modify, and distribute in public and private institutions. See [LICENSE](LICENSE) for details.
