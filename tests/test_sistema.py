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
            servidor.LOGO_CUSTOM_PATH,
            servidor.EXCEL_ORIGEM,
            servidor.MINI_RIS,
        )
        servidor.DATA_DIR = tmp / "data"
        servidor.DB_PATH = servidor.DATA_DIR / "radiologia.db"
        servidor.BACKUP_DIR = servidor.DATA_DIR / "backups"
        servidor.ARQUIVOS_DIR = servidor.DATA_DIR / "arquivos"
        servidor.LOGO_CUSTOM_PATH = servidor.DATA_DIR / "logo_custom.png"
        servidor.EXCEL_ORIGEM = servidor.DATA_DIR / "inexistente.xlsx"
        servidor.ADMIN_TOKENS.clear()

        servidor.inicializar_banco()

        # Sobe Mini-RIS em porta livre
        cls.mwl_port = _porta_livre()
        servidor.MINI_RIS = MiniRisService(
            servidor.buscar_registros_mwl,
            servidor.buscar_codigos_exames,
            servidor.buscar_equipamentos_mwl,
        )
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
            servidor.LOGO_CUSTOM_PATH,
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
        senha_teste = getattr(self.__class__, "_admin_senha_atual", servidor.SENHA_ADMIN_PADRAO)
        st, _, raw = self._req("/api/admin/login", "POST", {"senha": senha_teste})
        self.assertEqual(st, 200)
        dados = json.loads(raw.decode("utf-8"))
        tk = dados["token"]
        if dados.get("senha_padrao"):
            # Confirma bloqueio 403 enquanto senha padrão (1234) não for trocada
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._req("/api/admin/auditoria?limit=5", token=tk)
            self.assertEqual(ctx.exception.code, 403)
            self.assertTrue(json.loads(ctx.exception.read().decode()).get("troca_senha_obrigatoria"))
            # Altera para senha forte para os testes seguintes
            nova = "AdminTeste!2026"
            st_s, _, _ = self._req("/api/admin/senha", "POST", {"senha_atual": senha_teste, "nova_senha": nova}, token=tk)
            self.assertEqual(st_s, 200)
            self.__class__._admin_senha_atual = nova
        return tk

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

        # Backup download íntegro SQLite + validação real de restauração (PRAGMA integrity_check)
        st, _, db_bytes = self._req("/api/backup/download")
        self.assertEqual(st, 200)
        self.assertTrue(db_bytes.startswith(b"SQLite format 3\x00"))
        import sqlite3
        bkp_file = pathlib.Path(self._tmpdir.name) / "restore_check.db"
        bkp_file.write_bytes(db_bytes)
        conn_bkp = sqlite3.connect(str(bkp_file))
        try:
            self.assertEqual(conn_bkp.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertGreaterEqual(conn_bkp.execute("SELECT COUNT(*) FROM registros").fetchone()[0], 1)
            self.assertGreaterEqual(conn_bkp.execute("SELECT COUNT(*) FROM registro_eventos").fetchone()[0], 1)
        finally:
            conn_bkp.close()

    # 6. Mini-RIS DICOM Worklist (Perfis independentes VXvue DX e Agfa CR, StationName, OperatorsName, SPS individual e >500 pendentes)
    @unittest.skipUnless(DICOM_DISPONIVEL, "pydicom/pynetdicom não instalados")
    def test_06_dicom_worklist_vxvue_e_agfa(self):
        from pydicom.dataset import Dataset
        from pydicom.sequence import Sequence
        from pynetdicom import AE
        from pynetdicom.sop_class import ModalityWorklistInformationFind, Verification

        def _query(calling_aet, mod="", station_aet="", station_name="", nome=""):
            ae = AE(ae_title=calling_aet)
            ae.add_requested_context(Verification)
            ae.add_requested_context(ModalityWorklistInformationFind)
            assoc = ae.associate("127.0.0.1", self.mwl_port, ae_title="UPAMWL")
            self.assertTrue(assoc.is_established, f"Falha na associação {calling_aet}")
            try:
                self.assertEqual(assoc.send_c_echo().Status, 0x0000)
                q = Dataset()
                q.PatientID = ""
                q.PatientName = nome
                q.AccessionNumber = ""
                sps = Dataset()
                sps.Modality = mod
                sps.ScheduledStationAETitle = station_aet
                sps.ScheduledStationName = station_name
                sps.ScheduledProcedureStepStartDate = ""
                q.ScheduledProcedureStepSequence = Sequence([sps])
                itens = []
                for status, ident in assoc.send_c_find(q, ModalityWorklistInformationFind):
                    if status and status.Status in (0xFF00, 0xFF01) and ident is not None:
                        itens.append(ident)
                return itens
            finally:
                assoc.release()

        # 6a) Perfil DR (VXvue) com busca parcial PersonName e StationName válido
        itens_dr = _query("VXVUE", mod="DX", station_aet="VXVUE", station_name="DR_VXVUE", nome="MARIA^*")
        self.assertGreaterEqual(len(itens_dr), 1)
        sps_dr = itens_dr[0].ScheduledProcedureStepSequence[0]
        self.assertEqual(str(sps_dr.Modality), "DX")
        self.assertEqual(str(sps_dr.ScheduledStationAETitle).strip(), "VXVUE")
        self.assertEqual(str(sps_dr.ScheduledProcedureStepStatus), "SCHEDULED")
        self.assertEqual(str(getattr(sps_dr, "ScheduledPerformingPhysicianName", "")), "")
        self.assertEqual(str(getattr(itens_dr[0], "OperatorsName", "")), "RACHID")

        # 6b) Perfil CR (Agfa CR 15-X) consultando SEM Modality -> deve responder CR (não DX!)
        itens_cr = _query("AGFA_CR15", mod="", station_aet="AGFA_CR15")
        self.assertGreaterEqual(len(itens_cr), 1)
        self.assertEqual(str(itens_cr[0].ScheduledProcedureStepSequence[0].Modality), "CR")

        # 6c) Filtro StationName inexistente -> 0 resultados
        self.assertEqual(len(_query("VXVUE", mod="DX", station_name="OUTRA_SALA")), 0)

        # 6d) Modo SPS individual por exame (MARIA SOUZA tem 2 exames: TÓRAX PA, BACIA)
        token = self._login_admin()
        self._req("/api/admin/mwl/config", "PUT", {"sps_por_exame": True, "porta": self.mwl_port}, token=token)
        itens_sps = _query("VXVUE", mod="DX", nome="MARIA^*")
        self.assertEqual(len(itens_sps[0].ScheduledProcedureStepSequence), 2)
        self._req("/api/admin/mwl/config", "PUT", {"sps_por_exame": False, "porta": self.mwl_port}, token=token)

        # 6e) Mais de 500 registros pendentes (520) -> nenhum descartado!
        conn = servidor.abrir_conexao()
        try:
            agora = servidor.agora_iso()
            conn.executemany(
                """
                INSERT INTO registros (numero, data_hora, nome, faa, medico, clinica, exames, incidencias, tecnico, mwl_status)
                VALUES (?, ?, ?, ?, 'DR TESTE', 'ADULTO', 'TÓRAX PA', 1, 'LEONARDO', 'PENDENTE')
                """,
                [(i + 10, agora, f"PACIENTE LOTE {i}", f"LOTE-{i}") for i in range(520)],
            )
            conn.commit()
        finally:
            conn.close()

        todos_cr = _query("AGFA_CR15", mod="CR")
        self.assertGreaterEqual(len(todos_cr), 521, "Limite arbitrário descartou registros pendentes!")

        # 6f) Diagnóstico de conexão (local verde + porta fechada vermelho + livro digital sempre ativo)
        st, _, raw = self._req(
            "/api/admin/mwl/diagnosticar",
            "POST",
            {"host_alvo": "127.0.0.1", "porta_alvo": _porta_livre(), "ae_alvo": "VXVUE"},
            token=token,
        )
        self.assertEqual(st, 200)
        diag = json.loads(raw.decode("utf-8"))
        self.assertTrue(diag["livro_digital_ok"])
        self.assertEqual(diag["resultados"][0]["cor"], "verde")
        self.assertEqual(diag["resultados"][1]["cor"], "vermelho")

        # 6g) Modo Restrito DICOM exige Calling AE + IP cadastrado; bloqueia sem IP e bloqueia INTRUSO
        self._req("/api/admin/mwl/config", "PUT", {"modo_restrito": True, "porta": self.mwl_port}, token=token)
        self.assertEqual(len(_query("INTRUSO_AE", mod="DX")), 0)
        # Sem IP cadastrado no VXVUE, modo restrito bloqueia!
        self.assertEqual(len(_query("VXVUE", mod="DX")), 0)
        # Configura IP 127.0.0.1 no VXVUE -> agora autoriza!
        self._req("/api/admin/mwl/config", "PUT", {
            "modo_restrito": True, "porta": self.mwl_port,
            "perfil_dr": {"ip_permitido": "127.0.0.1"},
        }, token=token)
        self.assertGreaterEqual(len(_query("VXVUE", mod="DX")), 1)
        self._req("/api/admin/mwl/config", "PUT", {
            "modo_restrito": False, "porta": self.mwl_port,
            "perfil_dr": {"ip_permitido": ""},
        }, token=token)

        dez_exames = ", ".join(f"EXAME_{i}" for i in range(1, 11))
        self._req("/api/registros", "POST", {
            "nome": "PACIENTE DEZ EXAMES", "faa": "FAA-10EX", "incidencias": 10,
            "medico": "DR TESTE", "clinica": "ADULTO", "exames": dez_exames, "tecnico": "RACHID",
        })
        itens_10 = _query("VXVUE", mod="DX", nome="PACIENTE DEZ EXAMES*")
        self.assertEqual(len(itens_10), 1)
        self.assertEqual(len(itens_10[0].RequestedProcedureCodeSequence), 10)
        self.assertEqual(len(itens_10[0].ScheduledProcedureStepSequence[0].ScheduledProtocolCodeSequence), 10)

    # 7. Identidade Visual (White-label), Status de Execução, Auditoria e Limpeza de Emergência
    def test_07_identidade_auditoria_e_limpar_mes(self):
        token = self._login_admin()

        # Identidade (título/subtítulo + upload e restauração de logo PNG)
        st, _, raw = self._req(
            "/api/admin/identidade",
            "PUT",
            {"titulo": "UPA 24 H - Novo Horizonte", "subtitulo": "Prefeitura Teste"},
            token=token,
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw.decode())["identidade"]["titulo"], "UPA 24 H - Novo Horizonte")

        png_minimo = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        st, _, raw = self._req(
            "/api/admin/identidade/logo",
            "POST",
            png_minimo,
            token=token,
            content_type="image/png",
        )
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw.decode())["identidade"]["logo_custom"])
        st, _, logo_bytes = self._req("/api/logo")
        self.assertEqual(st, 200)
        self.assertEqual(logo_bytes, png_minimo)

        st, _, raw = self._req("/api/admin/identidade/logo", "DELETE", token=token)
        self.assertEqual(st, 200)
        self.assertFalse(json.loads(raw.decode())["identidade"]["logo_custom"])

        # Status de Execução separado do MWL + Auditoria (registro_eventos)
        st, _, _ = self._req("/api/registros/1/execucao", "PUT", {"status_exame": "REALIZADO"})
        self.assertEqual(st, 200)
        st, _, raw = self._req("/api/admin/auditoria?limit=50", token=token)
        self.assertEqual(st, 200)
        acoes = {e["acao"] for e in json.loads(raw.decode())["eventos"]}
        self.assertIn("REGISTRO_CRIADO", acoes)
        self.assertIn("STATUS_EXAME_ALTERADO", acoes)

        # Triggers de imutabilidade em registro_eventos (UPDATE e DELETE devem falhar!)
        import sqlite3
        conn_im = servidor.abrir_conexao()
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                conn_im.execute("UPDATE registro_eventos SET detalhes = 'adulterado'")
            with self.assertRaises(sqlite3.IntegrityError):
                conn_im.execute("DELETE FROM registro_eventos")
        finally:
            conn_im.close()

        # Limite de payload JSON (>2 MB -> 413), compatível com Windows e Linux (sem BrokenPipe)
        import http.client
        hc = http.client.HTTPConnection("127.0.0.1", self.http_port, timeout=5)
        try:
            hc.putrequest("POST", "/api/registros")
            hc.putheader("Content-Type", "application/json")
            hc.putheader("Content-Length", str(2 * 1024 * 1024 + 10))
            hc.endheaders()
            resp_413 = hc.getresponse()
            self.assertEqual(resp_413.status, 413)
        finally:
            hc.close()

        # Limpeza de emergência do mês corrente
        st, _, raw = self._req("/api/admin/limpar-mes", "POST", {}, token=token)
        self.assertEqual(st, 200)
        res = json.loads(raw.decode("utf-8"))
        self.assertTrue(res["ok"])
        self.assertEqual(res["proximo_numero"], 1)

    # 8. Login de Plantão opcional (Operadores, Sessão 24h, Auditoria e Separação DICOM)
    def test_08_login_plantao_e_operadores(self):
        token_adm = self._login_admin()

        # Padrão: desativado
        st, _, raw = self._req("/api/plantao/status")
        self.assertEqual(st, 200)
        self.assertFalse(json.loads(raw.decode())["config"]["exigir_login"])

        # Não permite ativar sem operador ativo cadastrado
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/admin/plantao/config", "PUT", {"exigir_login": True, "duracao_horas": 24}, token=token_adm)
        self.assertEqual(ctx.exception.code, 400)

        # Cadastra operador técnico
        st, _, raw = self._req(
            "/api/admin/operadores",
            "POST",
            {"usuario": "rachid", "nome": "Rachid Silva", "perfil": "TECNICO", "senha": "4321"},
            token=token_adm,
        )
        self.assertEqual(st, 201)
        op_id = json.loads(raw.decode())["operador"]["id"]

        # Ativa Login de Plantão (24h) + exigir Admin para excluir
        st, _, raw = self._req(
            "/api/admin/plantao/config",
            "PUT",
            {"exigir_login": True, "duracao_horas": 24, "exigir_admin_excluir": True},
            token=token_adm,
        )
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw.decode())["config"]["exigir_login"])

        # Criar registro sem login de operador deve retornar 401 com requer_plantao
        payload_reg = {
            "nome": "PACIENTE PLANTAO",
            "faa": "FAA-900",
            "medico": "DR TESTE",
            "clinica": "ADULTO",
            "exames": "TORAX PA",
            "incidencias": 1,
            "tecnico": "RACHID SILVA",
        }
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/registros", "POST", payload_reg)
        self.assertEqual(ctx.exception.code, 401)
        self.assertTrue(json.loads(ctx.exception.read().decode()).get("requer_plantao"))

        # Proteção das rotas GET de leitura/exportação/backup quando Login de Plantão está ativo
        for rota_prot in ("/api/registros", "/api/exportar/excel", "/api/backup/download"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._req(rota_prot)
            self.assertEqual(ctx.exception.code, 401, f"Esperado 401 em {rota_prot}")

        # Login de Plantão do operador
        st, _, raw = self._req("/api/plantao/login", "POST", {"usuario": "rachid", "senha": "4321"})
        self.assertEqual(st, 200)
        op_data = json.loads(raw.decode())
        op_token = op_data["token"]
        self.assertEqual(op_data["operador"]["perfil"], "TECNICO")

        # Cria registro autenticado como operador
        st, _, raw = self._req(
            "/api/registros",
            "POST",
            payload_reg,
            extra_headers={"X-Operador-Token": op_token},
        )
        self.assertEqual(st, 201)
        reg_id = json.loads(raw.decode())["registro"]["id"]

        # Operador logado consegue ler registros e exportar Excel, mas baixar .db exige Admin
        st, _, _ = self._req("/api/registros", extra_headers={"X-Operador-Token": op_token})
        self.assertEqual(st, 200)
        st, _, _ = self._req("/api/exportar/excel", extra_headers={"X-Operador-Token": op_token})
        self.assertEqual(st, 200)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/backup/download", extra_headers={"X-Operador-Token": op_token})
        self.assertEqual(ctx.exception.code, 401)
        st, _, _ = self._req("/api/backup/download", token=token_adm)
        self.assertEqual(st, 200)

        # Auditoria deve registrar o operador real
        st, _, raw = self._req("/api/admin/auditoria?limit=10", token=token_adm)
        eventos = json.loads(raw.decode())["eventos"]
        self.assertTrue(any(e["acao"] == "REGISTRO_CRIADO" and "RACHID SILVA" in e["operador"] for e in eventos))

        # Com exigir_admin_excluir=True, operador comum não pode excluir (401), mas Admin pode (200)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req(f"/api/registros/{reg_id}", "DELETE", extra_headers={"X-Operador-Token": op_token})
        self.assertEqual(ctx.exception.code, 401)

        st, _, _ = self._req(f"/api/registros/{reg_id}", "DELETE", token=token_adm)
        self.assertEqual(st, 200)

        # Logout do plantão e desativação limpa
        st, _, _ = self._req("/api/plantao/logout", "POST", {}, extra_headers={"X-Operador-Token": op_token})
        self.assertEqual(st, 200)
        st, _, _ = self._req("/api/admin/plantao/config", "PUT", {"exigir_login": False, "exigir_admin_excluir": False}, token=token_adm)
        self.assertEqual(st, 200)
        st, _, _ = self._req(f"/api/admin/operadores/{op_id}", "DELETE", token=token_adm)
        self.assertEqual(st, 200)

    # 9. Auto-Updater com verificação SHA-256, manifest.json, delta e proteção de data/ e python/
    def test_09_updater_sha256(self):
        import hashlib
        import io
        import zipfile
        from pathlib import Path
        import atualizar

        with tempfile.TemporaryDirectory(prefix="upd_sha_") as td:
            base = Path(td)
            (base / "data").mkdir()
            (base / "python").mkdir()
            (base / "data" / "radiologia.db").write_bytes(b"DB_ORIGINAL_INTACTO")
            (base / "python" / "python.exe").write_bytes(b"PY_ORIGINAL_INTACTO")
            (base / "igual.txt").write_bytes(b"MESMO_CONTEUDO")
            (base / "mudou.txt").write_bytes(b"VERSAO_ANTIGA")

            # Monta ZIP oficial com manifest.json + tentativa maliciosa de sobrescrever data/ e python/
            buf = io.BytesIO()
            man = {
                "version": "v1.4.0",
                "files": {
                    "igual.txt": {"sha256": hashlib.sha256(b"MESMO_CONTEUDO").hexdigest()},
                    "mudou.txt": {"sha256": hashlib.sha256(b"VERSAO_NOVA").hexdigest()},
                },
            }
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("igual.txt", b"MESMO_CONTEUDO")
                zf.writestr("mudou.txt", b"VERSAO_NOVA")
                zf.writestr("data/radiologia.db", b"SOBRESCRITO")
                zf.writestr("python/python.exe", b"SOBRESCRITO")
                zf.writestr("manifest.json", json.dumps(man))
            zip_bytes = buf.getvalue()
            sha_ok = hashlib.sha256(zip_bytes).hexdigest()

            # 1. SHA-256 errado deve abortar sem tocar em nenhum arquivo
            res_bad = atualizar.aplicar_pacote_zip(zip_bytes, base_dir=base, sha256_esperado="0" * 64)
            self.assertFalse(res_bad["ok"])
            self.assertEqual((base / "mudou.txt").read_bytes(), b"VERSAO_ANTIGA")

            # 2. SHA-256 válido aplica atualização delta e protege data/ e python/
            res_ok = atualizar.aplicar_pacote_zip(zip_bytes, base_dir=base, sha256_esperado=f"{sha_ok}  registro-pacientes-v1.4.0.zip")
            self.assertTrue(res_ok["ok"])
            self.assertTrue(res_ok["sha256_verificado"])
            self.assertEqual(res_ok["arquivos_atualizados"], 1)
            self.assertEqual(res_ok["arquivos_inalterados"], 1)
            self.assertEqual((base / "mudou.txt").read_bytes(), b"VERSAO_NOVA")
            self.assertEqual((base / "data" / "radiologia.db").read_bytes(), b"DB_ORIGINAL_INTACTO")
            self.assertEqual((base / "python" / "python.exe").read_bytes(), b"PY_ORIGINAL_INTACTO")
            self.assertFalse((base / "manifest.json").exists())

        # 3. Backup dedicado em data/backups/pre-update/ + restauração via API Admin
        token_adm = self._login_admin()
        st, _, raw = self._req(
            "/api/registros",
            "POST",
            {
                "nome": "PACIENTE PRE UPDATE",
                "faa": "FAA-PRE1",
                "medico": "DR TESTE",
                "clinica": "ADULTO",
                "exames": "TORAX PA",
                "incidencias": 1,
                "tecnico": "RACHID",
            },
        )
        self.assertEqual(st, 201)

        bkp_path = atualizar.criar_backup_pre_update(
            versao_atual="v1.4.0",
            versao_nova="v1.4.1",
            db_path=servidor.DB_PATH,
            pasta_destino=servidor.BACKUP_DIR / "pre-update",
        )
        self.assertIsNotNone(bkp_path)
        self.assertTrue(bkp_path.is_file())
        self.assertTrue(bkp_path.with_suffix(".db.sha256").is_file())

        st, _, raw = self._req("/api/admin/backups/pre-update", token=token_adm)
        self.assertEqual(st, 200)
        bkp_lista = json.loads(raw.decode())["backups"]
        self.assertTrue(any(b["arquivo"] == bkp_path.name and b["tem_sha256"] for b in bkp_lista))

        # Simula perda/limpeza do banco após o backup e restaura pelo endpoint Admin
        st, _, _ = self._req("/api/admin/limpar-mes", "POST", {}, token=token_adm)
        self.assertEqual(st, 200)
        st, _, raw = self._req("/api/registros")
        self.assertEqual(len(json.loads(raw.decode())["registros"]), 0)

        st, _, raw = self._req(
            "/api/admin/backups/restaurar",
            "POST",
            {"arquivo": bkp_path.name},
            token=token_adm,
        )
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw.decode())["ok"])

        st, _, raw = self._req("/api/registros")
        nomes_rest = [r["nome"] for r in json.loads(raw.decode())["registros"]]
        self.assertIn("PACIENTE PRE UPDATE", nomes_rest)

    # 10. Hardening das auditorias externas (Modo Restrito, fila MWL, DN/Sexo, CSRF/Origin, log público e corrupção)
    def test_10_auditoria_hardening_seguranca_e_fluxo(self):
        token_adm = self._login_admin()

        # 1. Proteção contra Host/Origin malicioso e Content-Type text/plain (CSRF)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/registros", extra_headers={"Host": "evil.example"})
        self.assertEqual(ctx.exception.code, 403)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/registros", extra_headers={"Origin": "http://evil.example"})
        self.assertEqual(ctx.exception.code, 403)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/registros", "POST", b'{"nome":"X"}', content_type="text/plain")
        self.assertEqual(ctx.exception.code, 415)

        # 2. /api/mwl/status público não expõe "eventos" (IPs/AE Titles), mas Admin recebe
        st, _, raw = self._req("/api/mwl/status")
        self.assertEqual(st, 200)
        self.assertNotIn("eventos", json.loads(raw.decode())["mwl"])
        st, _, raw = self._req("/api/mwl/status", token=token_adm)
        self.assertEqual(st, 200)
        self.assertIn("eventos", json.loads(raw.decode())["mwl"])

        # 2b. Host com o nome da máquina (hostname) deve ser aceito (200)
        import socket as _sock
        st, _, _ = self._req("/api/status", extra_headers={"Host": _sock.gethostname()})
        self.assertEqual(st, 200)

        # 3. Edição de data_nascimento e sexo + auditoria antes->depois
        st, _, raw = self._req(
            "/api/registros",
            "POST",
            {
                "nome": "PACIENTE HARDENING",
                "faa": "FAA-H1",
                "medico": "DR TESTE",
                "clinica": "ADULTO",
                "exames": "TORAX PA",
                "incidencias": 1,
                "tecnico": "RACHID",
                "data_nascimento": "1990-01-01",
                "sexo": "M",
            },
        )
        self.assertEqual(st, 201)
        reg_id = json.loads(raw.decode())["registro"]["id"]

        st, _, raw = self._req(
            f"/api/registros/{reg_id}",
            "PUT",
            {
                "nome": "PACIENTE HARDENING",
                "faa": "FAA-H1",
                "medico": "DR TESTE",
                "clinica": "ADULTO",
                "exames": "TORAX PA",
                "incidencias": 1,
                "tecnico": "RACHID",
                "data_nascimento": "1992-05-20",
                "sexo": "F",
            },
        )
        self.assertEqual(st, 200)
        reg_ed = json.loads(raw.decode())["registro"]
        self.assertEqual(reg_ed["data_nascimento"], "1992-05-20")
        self.assertEqual(reg_ed["sexo"], "F")

        # 4. Exame CANCELADO some da fila e voltar para NAO_INICIADO devolve à fila (mwl_status=PENDENTE)
        self.assertTrue(any(r["id"] == reg_id for r in servidor.buscar_registros_mwl(True)))
        st, _, _ = self._req(f"/api/registros/{reg_id}/execucao", "PUT", {"status_exame": "CANCELADO"})
        self.assertEqual(st, 200)
        self.assertFalse(any(r["id"] == reg_id for r in servidor.buscar_registros_mwl(True)))
        st, _, raw = self._req(f"/api/registros/{reg_id}/execucao", "PUT", {"status_exame": "NAO_INICIADO"})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw.decode())["mwl_status"], "PENDENTE")
        self.assertTrue(any(r["id"] == reg_id for r in servidor.buscar_registros_mwl(True)))

        # 5. Modo Restrito DICOM: exige Calling AE + IP (bloqueia INTRUSO e bloqueia VXVUE sem IP)
        from dicom_mwl import MiniRisService, CONFIG_MWL_PADRAO, mesclar_config_mwl
        cfg_r = mesclar_config_mwl({"modo_restrito": True})
        svc = MiniRisService(lambda _: [])
        p_nome, p_cfg = svc._identificar_perfil(cfg_r, "INTRUSO", "127.0.0.1", "VXVUE", "DX")
        self.assertIsNone(p_nome)
        self.assertIsNone(p_cfg)
        # VXVUE sem ip_permitido também deve ser rejeitado no modo restrito
        p_sem_ip, _ = svc._identificar_perfil(cfg_r, "VXVUE", "127.0.0.1", "VXVUE", "DX")
        self.assertIsNone(p_sem_ip)
        # Com ip_permitido batendo, autoriza!
        cfg_r_ip = mesclar_config_mwl({"modo_restrito": True, "perfil_dr": {"ip_permitido": "127.0.0.1"}})
        p_nome_ok, _ = svc._identificar_perfil(cfg_r_ip, "VXVUE", "127.0.0.1", "VXVUE", "DX")
        self.assertEqual(p_nome_ok, "perfil_dr")

        # 6. Auditoria de edição contém diff antes->depois
        st, _, raw = self._req("/api/admin/auditoria?limit=20", token=token_adm)
        evs = json.loads(raw.decode())["eventos"]
        self.assertTrue(any(e["acao"] == "REGISTRO_EDITADO" and "1990-01-01" in e["detalhes"] and "1992-05-20" in e["detalhes"] for e in evs))

        # 7. Banco corrompido sem backup deve bloquear na 1ª E na 2ª tentativa (nunca abrir vazio!)
        import os as _os
        import sqlite3 as _sq
        from pathlib import Path as _P
        import atualizar as _upd

        with tempfile.TemporaryDirectory(prefix="cor_test_") as td_cor:
            orig_d, orig_db, orig_b = servidor.DATA_DIR, servidor.DB_PATH, servidor.BACKUP_DIR
            try:
                servidor.DATA_DIR = _P(td_cor) / "data"
                servidor.DB_PATH = servidor.DATA_DIR / "radiologia.db"
                servidor.BACKUP_DIR = servidor.DATA_DIR / "backups"
                servidor.DATA_DIR.mkdir(parents=True, exist_ok=True)
                servidor.DB_PATH.write_bytes(b"NAO_EH_SQLITE_CORROMPIDO")
                with self.assertRaises(RuntimeError):
                    servidor.inicializar_banco()
                # 2ª tentativa deve continuar bloqueando!
                with self.assertRaises(RuntimeError):
                    servidor.inicializar_banco()
                self.assertFalse(servidor.DB_PATH.exists())
            finally:
                servidor.DATA_DIR, servidor.DB_PATH, servidor.BACKUP_DIR = orig_d, orig_db, orig_b

        # 8. Recuperação automática escolhe o backup íntegro MAIS RECENTE entre pre-update e backups/
        with tempfile.TemporaryDirectory(prefix="rec_recent_") as td_rec:
            p_base = _P(td_rec)
            p_pre = p_base / "pre-update"
            p_bkp = p_base / "backups"
            p_pre.mkdir()
            p_bkp.mkdir()
            db_velho = p_pre / "radiologia_pre_update_v1_para_v2_2026-01-01.db"
            db_novo = p_bkp / "radiologia_manual_2026-01-02.db"
            for arq_db, val in ((db_velho, "VELHO"), (db_novo, "NOVO")):
                c = _sq.connect(str(arq_db))
                c.execute("CREATE TABLE t (v TEXT)")
                c.execute("INSERT INTO t VALUES (?)", (val,))
                c.commit()
                c.close()
            _os.utime(db_velho, (1_700_000_000, 1_700_000_000))
            _os.utime(db_novo, (1_800_000_000, 1_800_000_000))
            alvo_db = p_base / "radiologia.db"
            res_rec = _upd.restaurar_backup_banco("", db_path=alvo_db, pasta_backups=p_pre, pasta_fallback=p_bkp)
            self.assertTrue(res_rec["ok"])
            self.assertEqual(res_rec["arquivo_restaurado"], db_novo.name)
            c = _sq.connect(str(alvo_db))
            self.assertEqual(c.execute("SELECT v FROM t").fetchone()[0], "NOVO")
            c.close()

        # 9. Concatenação configurável de ID PACS / Worklist (EM A2213/27/12/2026 e EM P2213/27/12/2026)
        pid_a = servidor.formatar_patient_id_pacs(
            "2213", "ADULTO", "2026-12-27 00:11:00",
            ident={"pacs_id_ativo": True, "pacs_id_sigla": "EM", "pacs_id_incluir_clinica": True, "pacs_id_incluir_data": True},
        )
        pid_p = servidor.formatar_patient_id_pacs(
            "2213", "PEDIATRIA", "2026-12-27 00:11:00",
            ident={"pacs_id_ativo": True, "pacs_id_sigla": "EM", "pacs_id_incluir_clinica": True, "pacs_id_incluir_data": True},
        )
        self.assertEqual(pid_a, "EM A2213/27/12/2026")
        self.assertEqual(pid_p, "EM P2213/27/12/2026")

        # Atualiza sigla no Admin para NH e verifica na resposta da API e no dataset DICOM
        st, _, raw = self._req(
            "/api/admin/identidade",
            "PUT",
            {"titulo": "UPA Novo Horizonte", "pacs_id_ativo": True, "pacs_id_sigla": "NH", "pacs_id_incluir_clinica": True, "pacs_id_incluir_data": True},
            token=token_adm,
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw.decode())["identidade"]["pacs_id_sigla"], "NH")

        if DICOM_DISPONIVEL:
            from dicom_mwl import _montar_dataset_mwl
            ds_pacs = _montar_dataset_mwl(
                {"id": 1, "numero": 1, "data_hora": "2026-12-27 00:11:00", "nome": "JOAO", "faa": "2213", "patient_id_pacs": "EM A2213/27/12/2026", "clinica": "ADULTO", "exames": "TORAX PA"},
                mesclar_config_mwl({}), "DX", "VXVUE", "DR_VXVUE",
            )
            self.assertEqual(str(ds_pacs.PatientID), "EM A2213/27/12/2026")

    # 11. Mini-RIS Genérico: cadastro ilimitado de equipamentos/modalidades (US, CT, DX, CR) e overrides individuais
    def test_11_mwl_generico_multi_equipamentos(self):
        token_adm = self._login_admin()

        # Migração automática criou os 2 equipamentos iniciais (DX e CR)
        st, _, raw = self._req("/api/admin/mwl/equipamentos", token=token_adm)
        self.assertEqual(st, 200)
        eqs_ini = json.loads(raw.decode())["equipamentos"]
        self.assertGreaterEqual(len(eqs_ini), 2)

        # Cadastra 3º equipamento (Ultrassom US com ISO_IR_100) e 4º (Tomógrafo CT com ASCII + SPS individual)
        st, _, raw = self._req(
            "/api/admin/mwl/equipamentos",
            "POST",
            {
                "nome": "Ultrassom Sala 3",
                "fabricante": "Mindray",
                "modalidade": "US",
                "calling_aet": "US_SALA3",
                "station_aet": "US_SALA3",
                "station_name": "US_SALA3",
                "codificacao": "ISO_IR_100",
                "sps_modo": "AGRUPADO",
            },
            token=token_adm,
        )
        self.assertEqual(st, 201)
        us_id = json.loads(raw.decode())["id"]

        st, _, raw = self._req(
            "/api/admin/mwl/equipamentos",
            "POST",
            {
                "nome": "Tomógrafo GE",
                "fabricante": "GE",
                "modalidade": "CT",
                "calling_aet": "CT_GE",
                "station_aet": "CT_GE",
                "station_name": "CT_SALA1",
                "codificacao": "ASCII",
                "sps_modo": "INDIVIDUAL",
            },
            token=token_adm,
        )
        self.assertEqual(st, 201)
        ct_id = json.loads(raw.decode())["id"]

        # Cria paciente acentuado com 2 exames
        st, _, raw = self._req(
            "/api/registros",
            "POST",
            {
                "nome": "JOÃO DA CONCEIÇÃO",
                "faa": "9988",
                "medico": "DR LUÍS",
                "clinica": "ADULTO",
                "exames": "TÓRAX PA, ABDÔMEN",
                "incidencias": 2,
                "tecnico": "ANDRÉ",
            },
        )
        self.assertEqual(st, 201)

        if DICOM_DISPONIVEL:
            from pynetdicom import AE
            from pynetdicom.sop_class import ModalityWorklistInformationFind
            from pydicom.dataset import Dataset

            def _cfind_eq(calling_aet, mod):
                ae = AE(ae_title=calling_aet)
                ae.add_requested_context(ModalityWorklistInformationFind)
                assoc = ae.associate("127.0.0.1", self.mwl_port, ae_title="UPAMWL")
                self.assertTrue(assoc.is_established)
                q = Dataset()
                q.PatientName = "*JOAO*"
                q.PatientID = ""
                sps = Dataset()
                sps.Modality = mod
                sps.ScheduledStationAETitle = calling_aet
                q.ScheduledProcedureStepSequence = [sps]
                res = []
                for status, ident in assoc.send_c_find(q, ModalityWorklistInformationFind):
                    if status and status.Status in (0xFF00, 0xFF01) and ident:
                        res.append(ident)
                assoc.release()
                return res

            # US recebe Modality=US com ISO_IR 100 (preservando acento) e 1 SPS agrupado
            itens_us = _cfind_eq("US_SALA3", "US")
            self.assertGreaterEqual(len(itens_us), 1)
            self.assertEqual(str(itens_us[0].SpecificCharacterSet), "ISO_IR 100")
            self.assertIn("JOÃO", str(itens_us[0].PatientName))
            self.assertEqual(str(itens_us[0].ScheduledProcedureStepSequence[0].Modality), "US")
            self.assertEqual(len(itens_us[0].ScheduledProcedureStepSequence), 1)

            # CT recebe Modality=CT com ISO_IR 6 (ASCII sem acento) e 2 SPS individuais!
            itens_ct = _cfind_eq("CT_GE", "CT")
            self.assertGreaterEqual(len(itens_ct), 1)
            self.assertEqual(str(itens_ct[0].SpecificCharacterSet), "ISO_IR 6")
            self.assertIn("JOAO DA CONCEICAO", str(itens_ct[0].PatientName))
            self.assertEqual(str(itens_ct[0].ScheduledProcedureStepSequence[0].Modality), "CT")
            self.assertEqual(len(itens_ct[0].ScheduledProcedureStepSequence), 2)

        # Limpa equipamentos extras criados no teste
        st, _, _ = self._req(f"/api/admin/mwl/equipamentos/{us_id}", "DELETE", token=token_adm)
        self.assertEqual(st, 200)
        st, _, _ = self._req(f"/api/admin/mwl/equipamentos/{ct_id}", "DELETE", token=token_adm)
        self.assertEqual(st, 200)

    # 12. Correções v1.6.1: fail-closed sem equipamentos, patient_id_pacs congelado, encerrar-ano completo e SHA-256 obrigatório
    def test_12_hardening_v161(self):
        token_adm = self._login_admin()

        # 1. Desativar TODOS os equipamentos NÃO pode cair no fallback perfil_dr/perfil_cr
        from dicom_mwl import MiniRisService, mesclar_config_mwl
        svc_vazio = MiniRisService(lambda _: [], buscar_equipamentos_fn=lambda incluir_inativos=False: [])
        cfg_r = mesclar_config_mwl({"modo_restrito": True, "perfil_dr": {"ip_permitido": "127.0.0.1"}})
        self.assertEqual(svc_vazio._obter_equipamentos(cfg_r), [])
        p_nome, _ = svc_vazio._identificar_perfil(cfg_r, "VXVUE", "127.0.0.1", "VXVUE", "DX")
        self.assertIsNone(p_nome)

        # 2. patient_id_pacs congelado na criação: editar clínica ou sigla da unidade NÃO muda o ID já gerado
        self._req(
            "/api/admin/identidade", "PUT",
            {"titulo": "UPA Eugênio", "pacs_id_ativo": True, "pacs_id_sigla": "EM", "pacs_id_incluir_clinica": True, "pacs_id_incluir_data": True},
            token=token_adm,
        )
        st, _, raw = self._req("/api/registros", "POST", {
            "nome": "PACIENTE CONGELADO", "faa": "222", "medico": "DR TESTE",
            "clinica": "ADULTO", "exames": "TORAX PA", "incidencias": 1,
            "tecnico": "RACHID", "data_nascimento": "1985-04-12", "sexo": "M",
        })
        self.assertEqual(st, 201)
        reg_criado = json.loads(raw.decode())["registro"]
        pid_original = reg_criado["patient_id_pacs"]
        self.assertTrue(pid_original.startswith("EM A222/"), pid_original)

        # Edita clínica para PEDIATRIA e muda sigla da unidade para NH -> patient_id_pacs deve permanecer idêntico!
        self._req(f"/api/registros/{reg_criado['id']}", "PUT", {
            "nome": "PACIENTE CONGELADO", "faa": "222", "medico": "DR TESTE",
            "clinica": "PEDIATRIA", "exames": "TORAX PA", "incidencias": 1, "tecnico": "RACHID",
        })
        self._req(
            "/api/admin/identidade", "PUT",
            {"titulo": "UPA Novo Horizonte", "pacs_id_ativo": True, "pacs_id_sigla": "NH", "pacs_id_incluir_clinica": True, "pacs_id_incluir_data": True},
            token=token_adm,
        )
        st, _, raw = self._req("/api/registros")
        reg_depois = next(r for r in json.loads(raw.decode())["registros"] if r["id"] == reg_criado["id"])
        self.assertEqual(reg_depois["patient_id_pacs"], pid_original)

        # 3. encerrar-ano inclui excluídos logicamente, data_nascimento e sexo no ZIP anual
        st, _, raw = self._req("/api/registros", "POST", {
            "nome": "PACIENTE EXCLUIDO ZIP", "faa": "333", "medico": "DR TESTE",
            "clinica": "ADULTO", "exames": "BACIA", "incidencias": 1,
            "tecnico": "RACHID", "data_nascimento": "1977-08-09", "sexo": "F",
        })
        exc_id = json.loads(raw.decode())["registro"]["id"]
        self._req(f"/api/registros/{exc_id}", "DELETE", token=token_adm)

        ano_atual = str(servidor.datetime.datetime.now().year)
        st, _, raw = self._req("/api/admin/encerrar-ano", "POST", {"ano": ano_atual}, token=token_adm)
        self.assertEqual(st, 200)
        arq_zip = servidor.ARQUIVOS_DIR / json.loads(raw.decode())["arquivo_zip"]
        self.assertTrue(arq_zip.is_file())
        import zipfile
        with zipfile.ZipFile(arq_zip, "r") as zf:
            resumo_nome = next(n for n in zf.namelist() if "Resumo_Anual" in n)
            abas = servidor.ler_xlsx(io.BytesIO(zf.read(resumo_nome)))
            linhas_reg = abas.get("Todos os Registros") or []
            texto_linhas = "\n".join(" ".join(str(c) for c in row) for row in linhas_reg)
            self.assertIn("PACIENTE EXCLUIDO ZIP", texto_linhas)
            self.assertIn("EXCLUÍDO", texto_linhas)
            self.assertIn("1977-08-09", texto_linhas)

        # 4. atualizar.py aborta quando a release não possui arquivo .sha256
        import atualizar
        orig_verif = atualizar.verificar_atualizacao
        try:
            atualizar.verificar_atualizacao = lambda v=None: {
                "ok": True, "disponivel": True, "versao_atual": "v1.6.0",
                "versao_remota": "v9.9.9", "zip_url": "https://example.invalid/x.zip",
                "sha256_url": "", "sha256_disponivel": False,
            }
            res_sem_sha = atualizar.aplicar_atualizacao("v1.6.0")
            self.assertFalse(res_sem_sha["ok"])
            self.assertIn("sha256", res_sem_sha["erro"].lower())
        finally:
            atualizar.verificar_atualizacao = orig_verif

    # 13. Correções cirúrgicas v1.6.2: restauração com migração, correção de FAA, estatísticas sem excluídos e import Excel
    def test_13_correcoes_v162(self):
        import sqlite3
        from exportar_xlsx import gerar_relatorio_xlsx
        token_adm = self._login_admin()

        # Restaura sigla para EM
        self._req(
            "/api/admin/identidade", "PUT",
            {"titulo": "UPA Eugênio", "pacs_id_ativo": True, "pacs_id_sigla": "EM", "pacs_id_incluir_clinica": True, "pacs_id_incluir_data": True},
            token=token_adm,
        )

        # 1. Corrigir FAA recalcula patient_id_pacs preservando data original e registra na auditoria
        st, _, raw = self._req("/api/registros", "POST", {
            "nome": "PACIENTE FAA EDIT", "faa": "100", "medico": "DR TESTE",
            "clinica": "ADULTO", "exames": "TORAX PA", "incidencias": 1, "tecnico": "RACHID",
        })
        self.assertEqual(st, 201)
        reg = json.loads(raw.decode())["registro"]
        data_orig = reg["patient_id_pacs"].split("/", 1)[1]
        self.assertEqual(reg["patient_id_pacs"], f"EM A100/{data_orig}")

        # Muda FAA 100 -> 101
        st, _, raw = self._req(f"/api/registros/{reg['id']}", "PUT", {
            "nome": "PACIENTE FAA EDIT", "faa": "101", "medico": "DR TESTE",
            "clinica": "ADULTO", "exames": "TORAX PA", "incidencias": 1, "tecnico": "RACHID",
        })
        self.assertEqual(st, 200)
        reg_novo = json.loads(raw.decode())["registro"]
        self.assertEqual(reg_novo["patient_id_pacs"], f"EM A101/{data_orig}")

        st, _, raw = self._req("/api/admin/auditoria?limit=10", token=token_adm)
        evs = json.loads(raw.decode())["eventos"]
        self.assertTrue(any(
            e["acao"] == "REGISTRO_EDITADO"
            and f"EM A100/{data_orig}" in e["detalhes"]
            and f"EM A101/{data_orig}" in e["detalhes"]
            for e in evs
        ))

        # 2. Estatísticas do Excel/ZIP NÃO contam excluídos, mas a aba Todos os Registros lista ambos
        regs_mix = [
            {"numero": 1, "data": "29/12/2026 10:00:00", "nome": "ATIVO 1", "faa": "10", "medico": "DR A", "clinica": "ADULTO", "exames": "TORAX PA", "incidencias": 2, "tecnico": "RACHID", "excluido": False},
            {"numero": 2, "data": "29/12/2026 10:05:00", "nome": "EXCLUIDO 1", "faa": "11", "medico": "DR A", "clinica": "ADULTO", "exames": "BACIA", "incidencias": 3, "tecnico": "RACHID", "excluido": True},
        ]
        xlsx_bytes, _ = gerar_relatorio_xlsx(regs_mix)
        abas = servidor.ler_xlsx(io.BytesIO(xlsx_bytes))
        resumo_linhas = abas["Resumo"]
        mapa_resumo = {str(l[0]): str(l[1]) for l in resumo_linhas if len(l) >= 2}
        self.assertEqual(mapa_resumo.get("Total de atendimentos"), "1")
        self.assertEqual(mapa_resumo.get("Total de incidências"), "2")
        txt_todos = "\n".join(" ".join(str(c) for c in row) for row in abas["Todos os Registros"])
        self.assertIn("ATIVO 1", txt_todos)
        self.assertIn("EXCLUIDO 1", txt_todos)
        self.assertIn("EXCLUÍDO", txt_todos)

        # 3. Restauração de backup antigo (sem coluna patient_id_pacs) aplica migrações sem reiniciar
        pasta_pre = servidor.BACKUP_DIR / "pre-update"
        pasta_pre.mkdir(parents=True, exist_ok=True)
        bkp_antigo = pasta_pre / "radiologia_pre_update_v1.4.0_para_v1.6.2_2026-01-01_00-00-00.db"
        conn_old = sqlite3.connect(str(bkp_antigo))
        conn_old.executescript(
            """
            CREATE TABLE registros (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                numero INTEGER NOT NULL,
                data_hora TEXT NOT NULL,
                nome TEXT NOT NULL,
                faa TEXT NOT NULL,
                medico TEXT NOT NULL,
                clinica TEXT NOT NULL,
                exames TEXT NOT NULL,
                incidencias INTEGER NOT NULL DEFAULT 1,
                tecnico TEXT NOT NULL,
                criado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                atualizado_em TEXT,
                excluido INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE cadastros (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo TEXT NOT NULL,
                nome TEXT NOT NULL,
                ativo INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE meta (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
            INSERT INTO registros (numero, data_hora, nome, faa, medico, clinica, exames, incidencias, tecnico)
            VALUES (1, '2026-01-15 08:30:00', 'LEGADO BACKUP', '555', 'DR ANTIGO', 'ADULTO', 'TORAX PA', 1, 'RACHID');
            """
        )
        # Mantém a senha admin atual no backup para o token continuar válido após restaurar
        conn_cur = servidor.abrir_conexao()
        try:
            for ch in ("admin_senha_hash", "admin_senha_padrao"):
                r_m = conn_cur.execute("SELECT valor FROM meta WHERE chave = ?", (ch,)).fetchone()
                if r_m:
                    conn_old.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES (?, ?)", (ch, r_m["valor"]))
        finally:
            conn_cur.close()
        conn_old.commit()
        conn_old.close()

        st, _, raw = self._req(
            "/api/admin/backups/restaurar", "POST", {"arquivo": bkp_antigo.name}, token=token_adm
        )
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw.decode())["ok"])

        # Sem reiniciar, GET /api/registros e buscar_registros_mwl() devem funcionar com patient_id_pacs migrado!
        st, _, raw = self._req("/api/registros")
        self.assertEqual(st, 200)
        regs_rest = json.loads(raw.decode())["registros"]
        self.assertEqual(len(regs_rest), 1)
        self.assertEqual(regs_rest[0]["nome"], "LEGADO BACKUP")
        self.assertEqual(regs_rest[0]["patient_id_pacs"], "EM A555/15/01/2026")
        self.assertEqual(len(servidor.buscar_registros_mwl(True)), 1)

        # 4. Importação inicial do Excel grava patient_id_pacs na inserção (e preserva se já tiver '/')
        with tempfile.TemporaryDirectory(prefix="imp_xlsx_") as td_imp:
            xlsx_imp_bytes, _ = gerar_relatorio_xlsx([
                {"numero": 1, "data": "20/02/2026 09:00:00", "nome": "EXCEL PAC 1", "faa": "777", "medico": "DR A", "clinica": "PEDIATRIA", "exames": "TORAX AP", "incidencias": 1, "tecnico": "RACHID"},
                {"numero": 2, "data": "20/02/2026 09:10:00", "nome": "EXCEL PAC 2", "faa": "EM A888/20/02/2026", "medico": "DR A", "clinica": "ADULTO", "exames": "BACIA", "incidencias": 1, "tecnico": "RACHID"},
            ])
            # Re-empacota renomeando a aba para "Registro" como na planilha original
            import zipfile as _zf
            from pathlib import Path as _P
            arq_orig = _P(td_imp) / "origem.xlsx"
            with _zf.ZipFile(io.BytesIO(xlsx_imp_bytes), "r") as zin, _zf.ZipFile(arq_orig, "w") as zout:
                for item in zin.infolist():
                    data_i = zin.read(item.filename)
                    if item.filename == "xl/workbook.xml":
                        data_i = data_i.replace(b'name="Todos os Registros"', b'name="Registro"')
                    zout.writestr(item, data_i)
            conn_imp = servidor.abrir_conexao()
            try:
                qtd_imp = servidor.importar_excel_para_banco(conn_imp, arq_orig)
                conn_imp.commit()
                self.assertEqual(qtd_imp, 2)
                rows_imp = conn_imp.execute(
                    "SELECT nome, patient_id_pacs FROM registros WHERE nome LIKE 'EXCEL PAC %' ORDER BY nome"
                ).fetchall()
                self.assertEqual(rows_imp[0]["patient_id_pacs"], "EM P777/20/02/2026")
                self.assertEqual(rows_imp[1]["patient_id_pacs"], "EM A888/20/02/2026")
            finally:
                conn_imp.close()

    # 14. Backup diário incremental por janela de 15 minutos, PRAGMA quick_check e concorrência
    def test_14_backup_diario_janela_15min(self):
        import concurrent.futures
        import os as _os
        import sqlite3
        import time as _time

        t0 = _time.time()
        # Garante limpeza de backup do dia no ambiente de testes para medir do zero
        hoje = servidor.datetime.datetime.fromtimestamp(t0).strftime("%Y-%m-%d")
        arq_bkp = servidor.BACKUP_DIR / f"radiologia_{hoje}.db"
        if arq_bkp.exists():
            arq_bkp.unlink()

        # 1. Primeiro backup do dia é criado imediatamente
        b1 = servidor.garantir_backup_diario(agora_ts=t0)
        self.assertEqual(b1, arq_bkp)
        self.assertTrue(arq_bkp.is_file())
        self.assertTrue(servidor.verificar_integridade_sqlite(arq_bkp))

        # Insere novo registro no banco após o 1º backup
        st, _, _ = self._req("/api/registros", "POST", {
            "nome": "PACIENTE POS BACKUP 15MIN", "faa": "901", "medico": "DR TESTE",
            "clinica": "ADULTO", "exames": "TORAX PA", "incidencias": 1, "tecnico": "RACHID",
        })
        self.assertEqual(st, 201)

        # 2. Antes dos 15 minutos (ex: +5 min), NÃO regenera o backup diário
        _os.utime(arq_bkp, (t0, t0))
        mtime_antes = arq_bkp.stat().st_mtime
        servidor.garantir_backup_diario(agora_ts=t0 + 300)
        self.assertEqual(arq_bkp.stat().st_mtime, mtime_antes)
        c_old = sqlite3.connect(str(arq_bkp))
        try:
            achou_antes = c_old.execute(
                "SELECT COUNT(*) FROM registros WHERE nome = 'PACIENTE POS BACKUP 15MIN'"
            ).fetchone()[0]
        finally:
            c_old.close()
        self.assertEqual(achou_antes, 0)

        # 3. Após >= 15 minutos (+901s), atualiza atomicamente incorporando o novo registro
        servidor.garantir_backup_diario(agora_ts=t0 + 901)
        c_new = sqlite3.connect(str(arq_bkp))
        try:
            achou_depois = c_new.execute(
                "SELECT COUNT(*) FROM registros WHERE nome = 'PACIENTE POS BACKUP 15MIN'"
            ).fetchone()[0]
            chk = c_new.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            c_new.close()
        self.assertEqual(achou_depois, 1)
        self.assertEqual(str(chk).lower(), "ok")

        # 4. Backup temporário inválido (falha no PRAGMA quick_check) NÃO substitui o backup válido
        bytes_validos = arq_bkp.read_bytes()
        _os.utime(arq_bkp, (t0, t0))
        orig_verif = servidor.verificar_integridade_sqlite
        try:
            servidor.verificar_integridade_sqlite = lambda p: False
            res_fail = servidor.garantir_backup_diario(agora_ts=t0 + 2000)
            self.assertEqual(res_fail, arq_bkp)
            self.assertEqual(arq_bkp.read_bytes(), bytes_validos)
        finally:
            servidor.verificar_integridade_sqlite = orig_verif

        # 5. Duas solicitações concorrentes de atualização não corrompem o backup
        _os.utime(arq_bkp, (t0, t0))
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(servidor.garantir_backup_diario, t0 + 3000)
            f2 = pool.submit(servidor.garantir_backup_diario, t0 + 3000)
            self.assertEqual(f1.result(), arq_bkp)
            self.assertEqual(f2.result(), arq_bkp)
        self.assertTrue(servidor.verificar_integridade_sqlite(arq_bkp))

    # 15. Categorias e subcategorias de exames definidas pelo usuário (Admin -> Formulário)
    def test_15_categorias_subcategorias_exames(self):
        token_adm = self._login_admin()

        # 1. Cadastra exames com categoria e subcategoria (testando normalização em maiúsculas e acentos)
        st, _, raw = self._req(
            "/api/cadastros",
            "POST",
            {
                "tipo": "exame",
                "nome": "Crânio AP",
                "categoria": "Esqueleto Axial",
                "subcategoria": "Crânio",
            },
            token=token_adm,
        )
        self.assertEqual(st, 201)
        item1 = json.loads(raw.decode())
        self.assertEqual(item1["nome"], "CRÂNIO AP")
        self.assertEqual(item1["categoria"], "ESQUELETO AXIAL")
        self.assertEqual(item1["subcategoria"], "CRÂNIO")
        self.assertTrue(bool(item1["codigo"]))

        st, _, raw = self._req(
            "/api/cadastros",
            "POST",
            {
                "tipo": "exame",
                "nome": "Mentonaso",
                "categoria": "Esqueleto Axial",
                "subcategoria": "Seios da Face",
            },
            token=token_adm,
        )
        self.assertEqual(st, 201)
        item2 = json.loads(raw.decode())
        self.assertEqual(item2["categoria"], "ESQUELETO AXIAL")
        self.assertEqual(item2["subcategoria"], "SEIOS DA FACE")

        # 2. Atualiza categoria e subcategoria de um exame existente via PUT sem perder código DICOM
        cod_original = item1["codigo"]
        st, _, _ = self._req(
            f"/api/cadastros/{item1['id']}",
            "PUT",
            {"categoria": "ESQUELETO APENDICULAR", "subcategoria": "MEMBROS SUPERIORES"},
            token=token_adm,
        )
        self.assertEqual(st, 200)

        # 3. GET /api/cadastros retorna categoria, subcategoria e preserva o código DICOM
        st, _, raw = self._req("/api/cadastros?todos=1")
        self.assertEqual(st, 200)
        exames = json.loads(raw.decode())["cadastros"]["exame"]
        achado1 = next(x for x in exames if x["id"] == item1["id"])
        achado2 = next(x for x in exames if x["id"] == item2["id"])
        self.assertEqual(achado1["categoria"], "ESQUELETO APENDICULAR")
        self.assertEqual(achado1["subcategoria"], "MEMBROS SUPERIORES")
        self.assertEqual(achado1["codigo"], cod_original)
        self.assertEqual(achado2["categoria"], "ESQUELETO AXIAL")
        self.assertEqual(achado2["subcategoria"], "SEIOS DA FACE")

        # 4. Tipos que não são exame ignoram categoria/subcategoria (mantêm vazio)
        st, _, raw = self._req(
            "/api/cadastros",
            "POST",
            {"tipo": "medico", "nome": "DR CAT TESTE", "categoria": "QUALQUER", "subcategoria": "SUB"},
            token=token_adm,
        )
        self.assertEqual(st, 201)
        med = json.loads(raw.decode())
        self.assertEqual(med["categoria"], "")
        self.assertEqual(med["subcategoria"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
