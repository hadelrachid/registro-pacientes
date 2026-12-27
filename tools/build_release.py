#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Construtor oficial de pacote de atualização (ZIP enxuto + manifest + SHA-256).
Inspirado na arquitetura de releases verificadas por SHA-256.
"""

import argparse
import datetime
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DIST_DIR = BASE_DIR / "dist"

ARQUIVOS_PRODUCAO = [
    "servidor.py",
    "dicom_mwl.py",
    "exportar_xlsx.py",
    "atualizar.py",
    "index.html",
    "iniciar.bat",
    "iniciar-rede.bat",
    "instalar.bat",
    "instalar.ps1",
    "atualizar.bat",
    "criar-atalho-area-de-trabalho.bat",
    "instrucoes-instalacao.txt",
    "LEIA-ME.txt",
    "LICENSE",
    "css/style.css",
    "js/app.js",
    "js/dashboard.js",
    "js/estudo.js",
    "js/chart.umd.min.js",
    "img/logo.png",
    "img/olho.ico",
    "simulador_console.py",
    "simulador_dr_cr.py",
    "simulador/index.html",
    "abrir-simulador-dr-cr.bat",
    "simular-dr-cr.bat",
]


def ler_versao_servidor() -> str:
    txt = (BASE_DIR / "servidor.py").read_text(encoding="utf-8")
    m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', txt)
    if not m:
        raise RuntimeError("APP_VERSION não encontrado em servidor.py")
    return m.group(1).strip()


def ler_versoes_html() -> list:
    txt = (BASE_DIR / "index.html").read_text(encoding="utf-8")
    return sorted(set(re.findall(r"<strong>(v\d+\.\d+\.\d+)</strong>", txt)))


def construir_pacote(tag_esperada: str = "") -> tuple:
    versao = ler_versao_servidor()
    versoes_html = ler_versoes_html()
    if tag_esperada and tag_esperada != versao:
        raise RuntimeError(f"Divergência de versão: tag={tag_esperada} != servidor.py ({versao})")
    if versoes_html and versao not in versoes_html:
        raise RuntimeError(f"Divergência de versão: servidor.py ({versao}) != index.html ({versoes_html})")

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    nome_zip = f"registro-pacientes-{versao}.zip"
    caminho_zip = DIST_DIR / nome_zip
    caminho_sha = DIST_DIR / f"{nome_zip}.sha256"

    manifest = {
        "app": "registro-pacientes",
        "version": versao,
        "built_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": {},
    }

    with zipfile.ZipFile(caminho_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in ARQUIVOS_PRODUCAO:
            fp = BASE_DIR / rel
            if not fp.is_file():
                raise FileNotFoundError(f"Arquivo obrigatório ausente para release: {rel}")
            dados = fp.read_bytes()
            if fp.suffix.lower() in (".bat", ".ps1"):
                dados = dados.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            manifest["files"][rel] = {
                "size": len(dados),
                "sha256": hashlib.sha256(dados).hexdigest(),
            }
            zf.writestr(rel, dados)
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))

    sha_zip = hashlib.sha256(caminho_zip.read_bytes()).hexdigest()
    caminho_sha.write_text(f"{sha_zip}  {nome_zip}\n", encoding="utf-8")
    return caminho_zip, caminho_sha, sha_zip


def main():
    parser = argparse.ArgumentParser(description="Constrói pacote oficial ZIP + SHA-256 do Mini-RIS")
    parser.add_argument("--tag", default="", help="Tag Git esperada (ex: v1.4.0)")
    args = parser.parse_args()
    try:
        zpath, spath, sha = construir_pacote(args.tag.strip())
    except Exception as exc:
        print(f"[ERRO] {exc}", file=sys.stderr)
        sys.exit(1)
    tam_kb = zpath.stat().st_size / 1024
    print(f"[OK] Pacote gerado : {zpath.name} ({tam_kb:.1f} KB)")
    print(f"[OK] Checksum file : {spath.name}")
    print(f"[OK] SHA-256       : {sha}")


if __name__ == "__main__":
    main()
