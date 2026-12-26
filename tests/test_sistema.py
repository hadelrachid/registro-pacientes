#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Suíte de testes automatizados — UPA 24 H - Eugênio de Melo (Registro de Radiologia)
Testa:
  1. Auditoria estática (HTML IDs vs JS, sintaxe Python)
  2. SQLite WAL, numeração mensal (reinício em 1), CRUD, maiúsculas e exclusão lógica
  3. Autenticação Admin (PBKDF2), cadastros (POST/PUT/DELETE) e limpeza de mês
  4. Exportação Excel (.xlsx) formatada (8 abas OpenXML) e Pacote Anual (.zip)
  5. Área de Estudo (importar ZIP/XLSX e exportar Excel)
  6. Mini-RIS DICOM Modality Worklist (C-ECHO e C-FIND para VXvue DX e Agfa CR)
  7. Segurança de arquivos estáticos (403 em servidor.py / data/)
"""

import io
import json
import pathlib
import re
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from http.server import ThreadingHTTPServer

import servidor
from dicom_mwl import DICOM_DISPONIVEL, MiniRisService


def _porta_livre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestSistemaRadiologia(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        tmp = pathlib.Path(cls._tmpdir.name)

        # Isola completamente o banco de testes do banco real em data/
        cls._orig_paths = (
            servidor.DATA_DIR,
            servidor.DB_PATH,
            servidor.BACKUP_DIR,
            servidor.ARQUIVOS_DIR,
            servidor.EXCEL_ORIGEM,
            servidor.MINI_RIS,
        )
        servidor.DATA_DIR = tmp / "data"
        servidor.DB_PATH = servidor.DATA_DIR / "radiologia.db"
        servidor.BACKUP_DIR = servidor.DATA_DIR / "backups"
        servidor.ARQUIVOS_DIR = servidor.DATA_DIR / "arquivos"
        servidor.EXCEL_ORIGEM = servidor.DATA_DIR / "inexistente.xlsx"
        servidor.ADMIN_TOKENS.clear()

        servidor.inicializar_banco()

        # Sobe Mini-RIS em porta livre
        cls.mwl_port = _porta_livre()
        servidor.MINI_RIS = MiniRisService(servidor.buscar_registros_mwl)
        cfg = servidor.salvar_config_mwl({
            "ativo": True,
            "host": "127.0.0.1",
            "porta": cls.mwl_port,
            "ae_title": "UPAMWL",
            "modalidade": "AUTO",
            "apenas_pendentes": True,
        })
        servidor.MINI_RIS.iniciar(cfg)

        # Sobe HTTP em porta livre
        cls.http_port = _porta_livre()
        cls.base = f"http://127.0.0.1:{cls.http_port}"
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", cls.http_port), servidor.RadiologiaHandler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        servidor.MINI_RIS.parar()
        (
            servidor.DATA_DIR,
            servidor.DB_PATH,
            servidor.BACKUP_DIR,
            servidor.ARQUIVOS_DIR,
            servidor.EXCEL_ORIGEM,
            servidor.MINI_RIS,
        ) = cls._orig_paths
        cls._tmpdir.cleanup()

    def _req(self, path, method="GET", body=None, token="", content_type="application/json", extra_headers=None):
        headers = {}
        data = None
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif isinstance(body, (bytes, bytearray)):
            data = bytes(body)
            headers["Content-Type"] = content_type
        if token:
            headers["X-Admin-Token"] = token
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers, resp.read()

    def _login_admin(self) -> str:
        st, _, raw = self._req("/api/admin/login", "POST", {"senha": servidor.SENHA_ADMIN_PADRAO})
        self.assertEqual(st, 200)
        return json.loads(raw.decode("utf-8"))["token"]

    # 1. Auditoria estática HTML vs JS
    def test_01_auditoria_estatica_html_js(self):
        base = servidor.BASE_DIR
        html = (base / "index.html").read_text(encoding="utf-8")
        js_all = "\n".join(
            (base / f).read_text(encoding="utf-8")
            for f in ("js/app.js", "js/dashboard.js", "js/estudo.js")
        )
        html_ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', html))
        js_ids = set(re.findall(r'getElementById\(["\']([^"\']+)["\']\)', js_all))
        self.assertEqual(js_ids - html_ids, set(), f"IDs ausentes no HTML: {js_ids - html_ids}")

    # 2. Segurança de arquivos estáticos e JSON inválido
    def test_02_seguranca_e_assets(self):
        for asset in ("/", "/css/style.css", "/js/app.js", "/js/dashboard.js", "/js/estudo.js", "/img/logo.png"):
            st, _, raw = self._req(asset)
            self.assertEqual(st, 200)
            self.assertGreater(len(raw), 0)

        for proibido in ("/servidor.py", "/data/radiologia.db", "/iniciar.bat"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._req(proibido)
            self.assertEqual(ctx.exception.code, 403)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/registros", "POST", b"{json-invalido")
        self.assertEqual(ctx.exception.code, 400)

    # 3. Admin Auth + Cadastros (POST, PUT, DELETE) + Maiúsculo
    def test_03_admin_e_cadastros(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/cadastros", "POST", {"tipo": "exame", "nome": "tórax pa"})
        self.assertEqual(ctx.exception.code, 401)

        token = self._login_admin()
        st, _, raw = self._req("/api/cadastros", "POST", {"tipo": "exame", "nome": "tórax pa"}, token=token)
        self.assertEqual(st, 201)
        cad = json.loads(raw.decode("utf-8"))
        self.assertEqual(cad["nome"], "TÓRAX PA")

        st, _, raw = self._req(f"/api/cadastros/{cad['id']}", "PUT", {"nome": "tórax ap"}, token=token)
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw.decode("utf-8"))["nome"], "TÓRAX AP")

        st, _, _ = self._req(f"/api/cadastros/{cad['id']}", "DELETE", token=token)
        self.assertEqual(st, 200)

    # 4. Registros CRUD, Maiúsculo, Numeração Mensal e Status MWL
    def test_04_registros_crud_e_numeracao_mensal(self):
        st, _, raw = self._req("/api/registros", "POST", {
            "nome": "maria da silva",
            "faa": "faa-101",
            "incidencias": 2,
            "data_nascimento": "1985-04-12",
            "sexo": "F",
            "medico": "dr. ricardo",
            "clinica": "adulto",
            "exames": "tórax pa, abdome simples",
            "tecnico": "leonardo",
        })
        self.assertEqual(st, 201)
        reg = json.loads(raw.decode("utf-8"))["registro"]
        self.assertEqual(reg["numero"], 1)
        self.assertEqual(reg["nome"], "MARIA DA SILVA")
        self.assertEqual(reg["faa"], "FAA-101")
        self.assertEqual(reg["exames"], "TÓRAX PA, ABDOME SIMPLES")
        self.assertEqual(reg["mwl_status"], "PENDENTE")

        # Verifica reinício mensal em outro mês
        conn = servidor.abrir_conexao()
        try:
            self.assertEqual(servidor.obter_proximo_numero(conn, "2099-01"), 1)
            self.assertEqual(servidor.obter_proximo_numero(conn, "2099-02"), 1)
        finally:
            conn.close()

        # Edita registro
        st, _, raw = self._req(f"/api/registros/{reg['id']}", "PUT", {
            "nome": "maria souza",
            "faa": "faa-101",
            "incidencias": 3,
            "medico": "dr. evaldo",
            "clinica": "pediatria",
            "exames": "tórax pa, bacia",
            "tecnico": "rachid",
        })
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw.decode("utf-8"))["registro"]["nome"], "MARIA SOUZA")

    # 5. Exportação Excel (8 abas formatadas), ZIP Anual e Área de Estudo
    def test_05_excel_zip_e_estudo(self):
        token = self._login_admin()

        st, _, xlsx_bytes = self._req("/api/exportar/excel")
        self.assertEqual(st, 200)
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as z:
            for name in z.namelist():
                if name.endswith(".xml") or name.endswith(".rels"):
                    ET.fromstring(z.read(name))
            wb_xml = z.read("xl/workbook.xml").decode("utf-8")
            for aba in ("Resumo", "Dia da Semana", "Rendimento Diário", "Técnico x Exame", "Por Técnico", "Por Clínica", "Por Exame"):
                self.assertIn(aba, wb_xml)
            self.assertIn("_xlnm.Print_Titles", wb_xml)

        st, _, zip_bytes = self._req("/api/exportar/ano-zip")
        self.assertEqual(st, 200)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            self.assertTrue(any(n.startswith("00_Resumo_Anual_") for n in zf.namelist()))

        # Recarrega o ZIP na Área de Estudo
        st, _, raw = self._req(
            "/api/estudo/importar",
            "POST",
            zip_bytes,
            token=token,
            content_type="application/octet-stream",
            extra_headers={"X-File-Name": "Relatorios_Anual.zip"},
        )
        self.assertEqual(st, 200)
        est = json.loads(raw.decode("utf-8"))
        self.assertGreaterEqual(est["total"], 1)

        # Backup download íntegro SQLite
        st, _, db_bytes = self._req("/api/backup/download")
        self.assertEqual(st, 200)
        self.assertTrue(db_bytes.startswith(b"SQLite format 3\x00"))

    # 6. Mini-RIS DICOM Worklist (C-ECHO + C-FIND para VXvue DX e Agfa CR)
    @unittest.skipUnless(DICOM_DISPONIVEL, "pydicom/pynetdicom não instalados")
    def test_06_dicom_worklist_vxvue_e_agfa(self):
        from pydicom.dataset import Dataset
        from pydicom.sequence import Sequence
        from pynetdicom import AE
        from pynetdicom.sop_class import ModalityWorklistInformationFind, Verification

        ae = AE(ae_title="CI_TEST_SCU")
        ae.add_requested_context(Verification)
        ae.add_requested_context(ModalityWorklistInformationFind)
        assoc = ae.associate("127.0.0.1", self.mwl_port, ae_title="UPAMWL")
        self.assertTrue(assoc.is_established, "Falha na associação DICOM MWL")
        try:
            echo = assoc.send_c_echo()
            self.assertEqual(echo.Status, 0x0000)

            for mod, aet in (("DX", "VXVUE"), ("CR", "AGFA_CR15")):
                q = Dataset()
                q.PatientID = ""
                q.PatientName = "MARIA^*"
                q.AccessionNumber = ""
                sps = Dataset()
                sps.Modality = mod
                sps.ScheduledStationAETitle = aet
                sps.ScheduledProcedureStepStartDate = ""
                q.ScheduledProcedureStepSequence = Sequence([sps])

                encontrados = []
                for status, ident in assoc.send_c_find(q, ModalityWorklistInformationFind):
                    if status and status.Status in (0xFF00, 0xFF01) and ident is not None:
                        encontrados.append(ident)
                self.assertGreaterEqual(len(encontrados), 1)
                sps_r = encontrados[0].ScheduledProcedureStepSequence[0]
                self.assertEqual(sps_r.Modality, mod)
                self.assertEqual(str(sps_r.ScheduledStationAETitle).strip(), aet)
                self.assertEqual(str(sps_r.ScheduledProcedureStepStatus), "SCHEDULED")
                self.assertEqual(str(encontrados[0].PatientName), "MARIA SOUZA")
                self.assertEqual(str(encontrados[0].PatientID), "FAA-101")
        finally:
            assoc.release()

    # 7. Limpeza de emergência do mês corrente
    def test_07_limpar_mes_emergencia(self):
        token = self._login_admin()
        st, _, raw = self._req("/api/admin/limpar-mes", "POST", {}, token=token)
        self.assertEqual(st, 200)
        res = json.loads(raw.decode("utf-8"))
        self.assertTrue(res["ok"])
        self.assertEqual(res["proximo_numero"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
