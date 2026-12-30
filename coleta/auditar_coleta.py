#!/usr/bin/env python3
"""Auditoria independente da coleta, somente leitura.

O auditor nao importa codigo do coletor. Ele le fila, run dirs, esquemas e
hashes, recalcula tudo e emite ``APTO`` ou ``NAO APTO``. Codigos de saida:
0 para APTO, 2 para NAO APTO e 1 para erro de uso ou de leitura.

``--autoteste`` gera um corpus sintetico completo, audita e grava o JSON.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

AUDITORIA_VERSAO = "1.0"
CENARIOS = ("site", "jogo", "app")
ONDAS = ("R1", "R2", "R3")
PROMPTS = ("P1", "P2", "P3")
REPETICOES = {"R1": 1, "R2": 2, "R3": 3}
COLUNAS_FILA = ("ordem", "onda", "run_id", "cenario", "harness", "modelo",
                "rota", "provedor", "prompt", "repeticao", "semente")
CAMPOS_SUMMARY = (
    "run_id", "cenario", "harness", "modelo", "provedor", "prompt",
    "repeticao", "inicio_utc", "fim_utc", "status_execucao", "duracao_s",
    "tokens_entrada", "tokens_saida", "custo_usd", "metodo_custo", "build",
    "criterios_aprovados", "criterios_nao_observados", "autonomia",
    "observacoes",
)
CAMPOS_MANIFEST = (
    "manifest_version", "collector_version", "base_commit", "run_id",
    "cenario", "onda", "ordem", "repeticao", "harness", "harness_nome",
    "harness_versao", "modelo", "modelo_id", "modelo_efetivo",
    "provedor_declarado", "provedor_efetivo", "provedor_verificado",
    "roteador", "endpoint", "ferramentas", "parametros_inferencia", "prompt",
    "prompt_arquivo", "prompt_sha256", "prompt_exec_sha256", "inicio_utc",
    "fim_utc", "duracao_s", "status_execucao", "exit_code", "timeout_s",
    "isolamento", "imagem", "imagem_id", "politica_rede",
    "politica_rede_preparacao",
    "limites_conteiner", "ambiente", "starter", "starter_sha256",
    "lockfile_sha256", "node_version", "npm_version", "npm_ci",
    "workspace_sha256", "snapshot_sha256", "snapshot_arquivos", "artefatos",
    "summary_sha256", "events_summary_sha256", "hash_fila", "hash_protocolo",
    "autorizacao_sha256", "preflight", "custo_teto_usd",
    "custo_projetado_usd", "custo_oficial_usd", "metodo_custo", "avisos",
    "redacao",
)
ARTEFATOS = ("prompt.txt", "stdout.log", "stderr.log", "events.jsonl",
             "events-summary.json", "summary.json", "custo.json")
EXTRA_DIRS = {"_fila", "_orcamento", "_autorizacoes", "_testes", "_prd"}
IGNORAR_HASH = {"node_modules", "dist", ".git", "__pycache__", "coverage",
                "prompt.txt"}
# 5.50, 9.50 e 19.00 sao pisos de saldo para abrir cada etapa; 34.00 e o
# teto cumulativo total de gasto do corpus.
TETO_CUMULATIVO_USD = 34.00
PADRAO_RUN_ID = re.compile(r"^[A-Z0-9][A-Z0-9.-]*-R[123]$")
PADRAO_UTC = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
PADROES_SEGREDO = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/-]{8,}"),
    re.compile(r"""(?i)(api[_-]?key|token|secret)\s*[:=]\s*["'][^"']{8,}["']"""),
)
SEGREDO_FALSO = "segredo-" + "falso-de-teste-nao-usar"
STATUS = ("completed", "timeout", "failed")
METODOS = ("oficial_por_geracao", "nao_coletado")
METODOS_CUSTO_OFICIAL = ("oficial_por_geracao",
                         "oficial_por_geracao_usagehistory")
HARNESS_NOME = {"opencode": "OpenCode", "codex": "Codex",
                "claude-code": "Claude Code"}
MODELOS = {
    "gpt-6-luna": {"rotulo": "GPT-6 Luna", "provedor": "OpenAI",
                   "efetivo": "openrouter/openai/gpt-6-luna"},
    "claude-haiku-5-5": {"rotulo": "Claude Haiku 5.5",
                         "provedor": "Anthropic",
                         "efetivo": "openrouter/anthropic/claude-haiku-5.5"},
    "deepseek-v4.1-flash": {"rotulo": "DeepSeek V4.1 Flash",
                            "provedor": "DeepInfra",
                            "efetivo": "openrouter/deepseek/deepseek-v4.1-flash"},
}
VERSOES_HARNESS = {"opencode": "1.18.34", "codex": "0.160.0",
                   "claude-code": "2.1.197"}
ENDPOINTS = {"opencode": "/v1/chat/completions", "codex": "/v1/responses",
             "claude-code": "/v1/messages"}


class ErroAuditoria(Exception):
    """Erro de uso ou de leitura; nao e parecer."""


# --------------------------------------------------------------------------- #
# Hash e JSON
# --------------------------------------------------------------------------- #
def sha256_bytes(dados):
    return hashlib.sha256(dados).hexdigest()


def sha256_arquivo(caminho):
    digest = hashlib.sha256()
    with Path(caminho).open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            digest.update(bloco)
    return digest.hexdigest()


def hash_arvore(diretorio):
    diretorio = Path(diretorio)
    digest = hashlib.sha256()
    arquivos = [
        p for p in diretorio.rglob("*")
        if p.is_file()
        and not (set(p.relative_to(diretorio).parts) & IGNORAR_HASH)
    ]
    for caminho in sorted(arquivos,
                          key=lambda p: p.relative_to(diretorio).as_posix()):
        relativo = caminho.relative_to(diretorio).as_posix()
        digest.update(relativo.encode("utf-8"))
        digest.update(b"\0")
        digest.update(caminho.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def contar_arquivos(diretorio):
    total = 0
    for raiz, pastas, arquivos in __import__("os").walk(diretorio):
        pastas[:] = [p for p in pastas
                     if p not in ("node_modules", "dist", ".git",
                                  "__pycache__", "coverage")]
        total += len(arquivos)
    return total


def hash_canonico(obj):
    texto = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"))
    return sha256_bytes(texto.encode("utf-8"))


def _ler_json(caminho):
    try:
        return json.loads(Path(caminho).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroAuditoria(f"arquivo ausente: {caminho}") from None
    except json.JSONDecodeError as e:
        raise ErroAuditoria(f"JSON invalido em {caminho}: {e.msg}") from None
    except OSError as e:
        raise ErroAuditoria(f"falha ao ler {caminho}: {type(e).__name__}") from None


def _parse_utc(valor):
    try:
        return datetime.strptime(str(valor), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _tipo_ok(valor, tipo):
    if tipo == "null":
        return valor is None
    if tipo == "boolean":
        return isinstance(valor, bool)
    if tipo == "string":
        return isinstance(valor, str)
    if tipo == "integer":
        return isinstance(valor, int) and not isinstance(valor, bool)
    if tipo == "number":
        return isinstance(valor, (int, float)) and not isinstance(valor, bool)
    if tipo == "object":
        return isinstance(valor, dict)
    if tipo == "array":
        return isinstance(valor, list)
    return True


def validar_esquema(valor, esquema, raiz=None, caminho="$"):
    if raiz is None:
        raiz = esquema
    if "$ref" in esquema:
        alvo = raiz
        for parte in esquema["$ref"][2:].split("/"):
            alvo = alvo[parte]
        return validar_esquema(valor, alvo, raiz, caminho)
    if "enum" in esquema:
        if not any(valor == opcao and type(valor) is type(opcao)
                   for opcao in esquema["enum"]):
            raise ValueError(f"{caminho}: valor fora do enum")
    tipo = esquema.get("type")
    if tipo is not None:
        tipos = tipo if isinstance(tipo, list) else [tipo]
        if not any(_tipo_ok(valor, t) for t in tipos):
            raise ValueError(f"{caminho}: tipo invalido")
        if valor is None and "null" in tipos:
            return valor
    if isinstance(valor, dict):
        for campo in esquema.get("required") or []:
            if campo not in valor:
                raise ValueError(f"{caminho}: campo ausente {campo}")
        propriedades = esquema.get("properties") or {}
        if esquema.get("additionalProperties") is False:
            extras = sorted(set(valor) - set(propriedades))
            if extras:
                raise ValueError(f"{caminho}: campo extra {extras[0]}")
        for campo, sub in propriedades.items():
            if campo in valor:
                validar_esquema(valor[campo], sub, raiz, f"{caminho}.{campo}")
    if isinstance(valor, list):
        if len(valor) < (esquema.get("minItems") or 0):
            raise ValueError(f"{caminho}: poucos itens")
        if "maxItems" in esquema and len(valor) > esquema["maxItems"]:
            raise ValueError(f"{caminho}: itens demais")
        itens = esquema.get("items")
        if isinstance(itens, dict):
            for indice, item in enumerate(valor):
                validar_esquema(item, itens, raiz, f"{caminho}[{indice}]")
    if isinstance(valor, str):
        if len(valor) < (esquema.get("minLength") or 0):
            raise ValueError(f"{caminho}: string curta")
        if "pattern" in esquema and not re.search(esquema["pattern"], valor):
            raise ValueError(f"{caminho}: string fora do padrao")
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if "minimum" in esquema and valor < esquema["minimum"]:
            raise ValueError(f"{caminho}: abaixo do minimo")
        if "maximum" in esquema and valor > esquema["maximum"]:
            raise ValueError(f"{caminho}: acima do maximo")
    return valor


# --------------------------------------------------------------------------- #
# Achados
# --------------------------------------------------------------------------- #
class Achados:
    def __init__(self):
        self.itens = []

    def bloquear(self, codigo, onde, detalhe):
        self.itens.append({"codigo": codigo, "onde": str(onde),
                           "detalhe": detalhe, "bloqueante": True})

    def avisar(self, codigo, onde, detalhe):
        self.itens.append({"codigo": codigo, "onde": str(onde),
                           "detalhe": detalhe, "bloqueante": False})

    @property
    def bloqueantes(self):
        return [item for item in self.itens if item["bloqueante"]]

    def falhas(self):
        return [{"codigo": item["codigo"], "onde": item["onde"],
                 "detalhe": item["detalhe"]} for item in self.bloqueantes]


# --------------------------------------------------------------------------- #
# Fila
# --------------------------------------------------------------------------- #
def ler_fila(caminho, achados):
    caminho = Path(caminho)
    try:
        texto = caminho.read_text(encoding="utf-8")
    except OSError as e:
        achados.bloquear("FILA001", caminho, f"fila ilegivel: {type(e).__name__}")
        return []
    leitor = csv.DictReader(io.StringIO(texto))
    if tuple(leitor.fieldnames or ()) != COLUNAS_FILA:
        achados.bloquear("FILA002", caminho,
                         f"cabecalho inesperado: {leitor.fieldnames}")
        return []
    linhas = [{coluna: (bruta.get(coluna) or "").strip()
               for coluna in COLUNAS_FILA} for bruta in leitor]
    return linhas


def conferir_fila(linhas, cenario, achados):
    if len(linhas) != 81:
        achados.bloquear("FILA003", "fila", f"{len(linhas)} linhas, esperado 81")
    ordens = []
    for linha in linhas:
        try:
            ordens.append(int(linha["ordem"]))
        except ValueError:
            achados.bloquear("FILA004", linha["run_id"], "ordem nao inteira")
    if ordens and ordens != list(range(1, 82)):
        achados.bloquear("FILA005", "fila", "ordem fora de 1 a 81")
    vistos = set()
    por_onda = {onda: [] for onda in ONDAS}
    for linha in linhas:
        run_id = linha["run_id"]
        if run_id in vistos:
            achados.bloquear("FILA006", run_id, "run_id duplicado")
        vistos.add(run_id)
        if not PADRAO_RUN_ID.match(run_id):
            achados.bloquear("FILA007", run_id, "run_id fora do padrao")
        if linha["cenario"] != cenario:
            achados.bloquear("FILA008", run_id, "cenario diverge")
        if linha["onda"] not in ONDAS:
            achados.bloquear("FILA009", run_id, "onda invalida")
            continue
        if linha["prompt"] not in PROMPTS:
            achados.bloquear("FILA010", run_id, "prompt invalido")
        if linha["harness"] not in HARNESS_NOME:
            achados.bloquear("FILA011", run_id, "harness invalido")
            continue
        try:
            if int(linha["repeticao"]) != REPETICOES[linha["onda"]]:
                achados.bloquear("FILA012", run_id, "repeticao incoerente")
        except ValueError:
            achados.bloquear("FILA013", run_id, "repeticao nao inteira")
        esperado = (f"{cenario.upper()}-{linha['harness'].upper()}-"
                    f"{linha['rota'].upper()}-{linha['prompt']}-"
                    f"R{linha['repeticao']}")
        if run_id != esperado:
            achados.bloquear("FILA014", run_id, f"esperado {esperado}")
        por_onda[linha["onda"]].append(linha)
    for onda, itens in por_onda.items():
        if len(itens) != 27:
            achados.bloquear("FILA015", onda, f"{len(itens)} linhas, esperado 27")
        composicao = {(l["harness"], l["rota"], l["prompt"]) for l in itens}
        if len(composicao) != 27:
            achados.bloquear("FILA016", onda, "composicao repetida")
        if len({l["semente"] for l in itens}) != 1:
            achados.bloquear("FILA017", onda, "semente divergente na onda")
    return por_onda


# --------------------------------------------------------------------------- #
# Summary e manifesto
# --------------------------------------------------------------------------- #
def conferir_summary(summary, linha, achados):
    if not isinstance(summary, dict):
        achados.bloquear("SUM001", linha["run_id"], "summary nao e objeto")
        return
    if list(summary) != list(CAMPOS_SUMMARY):
        achados.bloquear("SUM002", linha["run_id"],
                         f"campos fora da ordem: {list(summary)}")
    if set(summary) != set(CAMPOS_SUMMARY):
        achados.bloquear("SUM003", linha["run_id"], "summary nao tem 20 campos")
        return
    if not PADRAO_RUN_ID.match(str(summary.get("run_id") or "")):
        achados.bloquear("SUM004", linha["run_id"], "run_id invalido")
    if summary.get("run_id") != linha["run_id"]:
        achados.bloquear("SUM005", linha["run_id"], "run_id diverge da fila")
    if summary.get("cenario") != linha["cenario"]:
        achados.bloquear("SUM006", linha["run_id"], "cenario diverge da fila")
    if summary.get("harness") != HARNESS_NOME.get(linha["harness"]):
        achados.bloquear("SUM007", linha["run_id"], "harness diverge da fila")
    if summary.get("modelo") != linha["rota"]:
        achados.bloquear("SUM008", linha["run_id"], "modelo diverge da fila")
    if summary.get("prompt") != linha["prompt"]:
        achados.bloquear("SUM009", linha["run_id"], "prompt diverge da fila")
    if str(summary.get("repeticao")) != linha["repeticao"]:
        achados.bloquear("SUM010", linha["run_id"], "repeticao diverge da fila")
    if summary.get("status_execucao") not in STATUS:
        achados.bloquear("SUM011", linha["run_id"], "status invalido")
    inicio = _parse_utc(summary.get("inicio_utc"))
    fim = _parse_utc(summary.get("fim_utc"))
    if inicio is None or fim is None:
        achados.bloquear("SUM012", linha["run_id"], "instante UTC invalido")
    elif fim < inicio:
        achados.bloquear("SUM013", linha["run_id"], "fim anterior ao inicio")
    if summary.get("metodo_custo") not in METODOS:
        achados.bloquear("SUM014", linha["run_id"], "metodo_custo invalido")
    custo = summary.get("custo_usd")
    metodo = summary.get("metodo_custo")
    if custo is None and metodo != "nao_coletado":
        achados.bloquear("SUM015", linha["run_id"],
                         "custo nulo com metodo oficial")
    if custo is not None and metodo != "oficial_por_geracao":
        achados.bloquear("SUM016", linha["run_id"],
                         "custo oficial com metodo nao oficial")
    status = summary.get("status_execucao")
    autonomia = summary.get("autonomia")
    if status == "completed" and autonomia != 100:
        achados.bloquear("SUM017", linha["run_id"], "autonomia de completed")
    if status == "timeout" and autonomia != 0:
        achados.bloquear("SUM018", linha["run_id"], "autonomia de timeout")
    if status == "failed" and autonomia is not None:
        achados.bloquear("SUM019", linha["run_id"], "autonomia de failed")
    for campo in ("build", "criterios_aprovados", "criterios_nao_observados"):
        if summary.get(campo) is not None:
            achados.bloquear("SUM020", linha["run_id"],
                             f"{campo} deveria ser null na coleta")
    for campo in ("tokens_entrada", "tokens_saida", "custo_usd"):
        valor = summary.get(campo)
        if valor is not None and (isinstance(valor, bool)
                                  or not isinstance(valor, (int, float))
                                  or valor < 0):
            achados.bloquear("SUM021", linha["run_id"], f"{campo} invalido")


def conferir_manifest(manifesto, linha, run_dir, achados):
    if not isinstance(manifesto, dict):
        achados.bloquear("MAN001", linha["run_id"], "manifesto nao e objeto")
        return
    faltando = [campo for campo in CAMPOS_MANIFEST if campo not in manifesto]
    if faltando:
        achados.bloquear("MAN002", linha["run_id"],
                         "manifesto sem campo: " + ", ".join(faltando))
    extras = sorted(set(manifesto) - set(CAMPOS_MANIFEST))
    if extras:
        achados.bloquear("MAN003", linha["run_id"],
                         "manifesto com campo extra: " + ", ".join(extras))
    if manifesto.get("run_id") != linha["run_id"]:
        achados.bloquear("MAN004", linha["run_id"], "run_id diverge no manifesto")
    resumo = run_dir / "summary.json"
    if resumo.is_file():
        if manifesto.get("summary_sha256") != sha256_arquivo(resumo):
            achados.bloquear("MAN005", linha["run_id"],
                             "summary_sha256 diverge")
    for nome, registro in (manifesto.get("artefatos") or {}).items():
        caminho = run_dir / nome
        if not caminho.is_file():
            achados.bloquear("MAN006", linha["run_id"],
                             f"artefato ausente: {nome}")
            continue
        if registro.get("sha256") != sha256_arquivo(caminho):
            achados.bloquear("MAN007", linha["run_id"],
                             f"hash do artefato diverge: {nome}")
    if manifesto.get("isolamento") != "docker":
        achados.bloquear("MAN008", linha["run_id"],
                         "modo real fora do container")
    if manifesto.get("provedor_declarado") != MODELOS.get(
            linha["rota"], {}).get("provedor"):
        achados.bloquear("MAN009", linha["run_id"],
                         "provedor declarado diverge do protocolo")
    if manifesto.get("provedor_efetivo") != manifesto.get(
            "provedor_declarado") and manifesto.get("provedor_efetivo"):
        try:
            custo_dados = _ler_json(run_dir / "custo.json")
        except ErroAuditoria:
            custo_dados = {}
        avisos = " ".join(str(item) for item in
                          (manifesto.get("avisos") or []))
        if (custo_dados.get("provedor_observado")
                != manifesto.get("provedor_efetivo")
                or "provedor" not in avisos.lower()):
            achados.bloquear("MAN010", linha["run_id"],
                             "desvio de provedor nao declarado")
        else:
            achados.avisar("MAN010", linha["run_id"],
                           "provedor efetivo diverge do declarado")
    if manifesto.get("modelo_efetivo") != MODELOS.get(
            linha["rota"], {}).get("efetivo"):
        achados.bloquear("MAN011", linha["run_id"],
                         "modelo efetivo diverge do protocolo")
    if manifesto.get("hash_fila") and manifesto.get("hash_fila") != (
            sha256_arquivo(run_dir.parent.parent / "dados"
                           / f"fila-{linha['cenario']}.csv")):
        achados.bloquear("MAN012", linha["run_id"], "hash_fila diverge")
    if manifesto.get("autorizacao_sha256") and not re.match(
            r"^[0-9a-f]{64}$", str(manifesto["autorizacao_sha256"])):
        achados.bloquear("MAN013", linha["run_id"],
                         "autorizacao_sha256 invalido")


# --------------------------------------------------------------------------- #
# Prompt, snapshot e custo
# --------------------------------------------------------------------------- #
def conferir_prompt(linha, run_dir, manifesto, somas, achados):
    arquivo = f"prompts/{linha['cenario']}-p{linha['prompt'][1:]}.txt"
    esperado = somas.get(arquivo)
    caminho = run_dir / "prompt.txt"
    if esperado is None:
        achados.bloquear("PRO001", linha["run_id"], f"sem hash em {arquivo}")
        return
    if not caminho.is_file():
        achados.bloquear("PRO002", linha["run_id"], "prompt.txt ausente")
        return
    obtido = sha256_arquivo(caminho)
    if obtido != esperado:
        achados.bloquear("PRO003", linha["run_id"], "prompt adulterado")
    if manifesto.get("prompt_sha256") != esperado:
        achados.bloquear("PRO004", linha["run_id"],
                         "prompt_sha256 diverge do congelado")
    if manifesto.get("prompt_exec_sha256") != esperado:
        achados.bloquear("PRO005", linha["run_id"],
                         "prompt_exec_sha256 diverge do congelado")
    if (run_dir / "snapshot" / "prompt.txt").exists():
        achados.bloquear("PRO006", linha["run_id"],
                         "prompt.txt permaneceu no snapshot")


def conferir_snapshot(linha, run_dir, manifesto, achados):
    snapshot = run_dir / "snapshot"
    if not snapshot.is_dir():
        achados.bloquear("SNP001", linha["run_id"], "snapshot ausente")
        return
    if manifesto.get("snapshot_sha256") != hash_arvore(snapshot):
        achados.bloquear("SNP002", linha["run_id"],
                         "snapshot_sha256 diverge")
    starter = run_dir.parent.parent / "fixtures" / f"{linha['cenario']}-base"
    if starter.is_dir():
        hash_starter = hash_arvore(starter)
        if manifesto.get("starter_sha256") != hash_starter:
            achados.bloquear("SNP003", linha["run_id"],
                             "starter_sha256 diverge")
        if manifesto.get("workspace_sha256") != hash_starter:
            achados.bloquear("SNP004", linha["run_id"],
                             "workspace_sha256 diverge do starter")
    arquivos = contar_arquivos(snapshot)
    if manifesto.get("snapshot_arquivos") != arquivos:
        achados.bloquear("SNP005", linha["run_id"],
                         "snapshot_arquivos diverge")


def conferir_custo(linha, run_dir, summary, manifesto, achados):
    caminho = run_dir / "custo.json"
    if not caminho.is_file():
        achados.bloquear("CUS001", linha["run_id"], "custo.json ausente")
        return
    try:
        dados = _ler_json(caminho)
    except ErroAuditoria as e:
        achados.bloquear("CUS002", linha["run_id"], str(e))
        return
    soma = dados.get("soma_custo_usd")
    summary_custo = summary.get("custo_usd")
    metodo = dados.get("metodo")
    if summary_custo is None:
        if soma is not None:
            achados.bloquear("CUS003", linha["run_id"],
                             "summary nulo com soma oficial")
        if not dados.get("motivo"):
            achados.bloquear("CUS004", linha["run_id"],
                             "custo nulo sem motivo")
        if metodo in METODOS_CUSTO_OFICIAL:
            achados.bloquear(
                "CUS007", linha["run_id"],
                "custo.json declara metodo oficial com custo oficial nulo")
    else:
        if soma is None:
            achados.bloquear("CUS005", linha["run_id"],
                             "summary oficial com soma nula")
        elif abs(float(soma) - float(summary_custo)) > 1e-9:
            achados.bloquear("CUS006", linha["run_id"],
                             "custo do summary diverge da soma")
        if metodo not in METODOS_CUSTO_OFICIAL:
            achados.bloquear(
                "CUS007", linha["run_id"],
                "metodo do custo.json nao oficial para custo no summary; "
                "aceitos: " + ", ".join(METODOS_CUSTO_OFICIAL))
    if dados.get("ambiguo") and soma is not None:
        achados.bloquear("CUS008", linha["run_id"],
                         "atribuicao ambigua com soma")
    if manifesto.get("custo_oficial_usd") != summary_custo:
        achados.bloquear("CUS009", linha["run_id"],
                         "manifesto e summary divergem no custo")
    if manifesto.get("metodo_custo") != summary.get("metodo_custo"):
        achados.bloquear("CUS010", linha["run_id"],
                         "manifesto e summary divergem no metodo")
    if summary.get("tokens_entrada") is not None:
        if dados.get("tokens_entrada") != summary.get("tokens_entrada"):
            achados.bloquear("CUS011", linha["run_id"],
                             "tokens de entrada divergem")
    if summary.get("tokens_saida") is not None:
        if dados.get("tokens_saida") != summary.get("tokens_saida"):
            achados.bloquear("CUS012", linha["run_id"],
                             "tokens de saida divergem")


# --------------------------------------------------------------------------- #
# Segredos e estilo
# --------------------------------------------------------------------------- #
def _arquivos_texto(raiz, pular_runs=True):
    for caminho in Path(raiz).rglob("*"):
        if not caminho.is_file():
            continue
        partes = set(caminho.parts)
        if ".git" in partes or "node_modules" in partes:
            continue
        if pular_runs and "runs" in partes:
            continue
        if caminho.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".pdf",
                                      ".zip", ".gz", ".whl", ".so", ".dylib"):
            continue
        if caminho.stat().st_size > 4 * 1024 * 1024:
            continue
        yield caminho


def conferir_segredos(raiz, achados):
    ocorrencias = 0
    for caminho in _arquivos_texto(raiz, pular_runs=False):
        try:
            texto = caminho.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if SEGREDO_FALSO in texto:
            achados.bloquear("SEG001", caminho, "segredo falso de teste")
            ocorrencias += 1
            continue
        for padrao in PADROES_SEGREDO:
            achados_padrao = padrao.findall(texto)
            if achados_padrao:
                achados.bloquear("SEG002", caminho, "padrao de segredo")
                ocorrencias += len(achados_padrao)
                break
    return {"ocorrencias": ocorrencias}


def conferir_estilo(raiz, achados):
    travessoes = 0
    for sub in ("coleta", "testes", "dados", "protocolo"):
        base = Path(raiz) / sub
        if not base.is_dir():
            continue
        for caminho in base.rglob("*"):
            if not caminho.is_file() or "prompts" in caminho.parts:
                continue
            if caminho.suffix.lower() not in (".py", ".md", ".json", ".csv",
                                              ".txt", ".sh", ".toml", ".yaml",
                                              ".yml"):
                continue
            try:
                texto = caminho.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if "\u2014" in texto or "\u2013" in texto:
                achados.bloquear("EST001", caminho, "travessao U+2014/U+2013")
                travessoes += 1
    return {"travessoes": travessoes}


# --------------------------------------------------------------------------- #
# Orcamento
# --------------------------------------------------------------------------- #
def conferir_orcamento(raiz, summaries, achados):
    """Confere o livro contra o teto cumulativo total de gasto do corpus.

    Os valores de abertura por cenario sao pisos de saldo disponivel, nao cotas
    de gasto. O unico limite de gasto comparado aqui e o teto cumulativo total.
    """
    caminho = Path(raiz) / "runs" / "_orcamento" / "ledger.jsonl"
    if not caminho.is_file():
        achados.bloquear("ORC001", "ledger", "livro de orcamento ausente")
        return {"oficial_usd": None, "pendente": 0, "ambiguo": 0,
                "estimado_9router_usd": 0.0, "n_com_custo": 0,
                "n_sem_custo": len(summaries)}
    total = 0.0
    estimado = 0.0
    fins = {}
    pendentes = 0
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        if not linha.strip():
            continue
        try:
            registro = json.loads(linha)
        except json.JSONDecodeError:
            achados.bloquear("ORC002", "ledger", "linha invalida")
            continue
        if registro.get("evento") not in ("autorizacao", "inicio", "fim",
                                          "conciliacao", "incidente", "parada"):
            achados.bloquear("ORC003", "ledger", "evento invalido")
        valor_estimado = registro.get("custo_estimado_usd")
        if isinstance(valor_estimado, (int, float)) and not isinstance(
                valor_estimado, bool):
            estimado += float(valor_estimado)
        if registro.get("evento") in ("fim", "conciliacao"):
            valor = registro.get("custo_usd")
            if valor is None:
                pendentes += 1
            elif isinstance(valor, (int, float)) and not isinstance(valor, bool):
                total += float(valor)
                if registro.get("evento") == "fim":
                    fins[registro.get("run_id")] = float(valor)
            else:
                achados.bloquear("ORC004", "ledger", "custo invalido")
    if total > TETO_CUMULATIVO_USD + 1e-9:
        achados.bloquear("ORC005", "ledger",
                         f"gasto US$ {total:.6f} acima do teto cumulativo "
                         f"total US$ {TETO_CUMULATIVO_USD:.2f}")
    com_custo = 0
    sem_custo = 0
    ambiguos = 0
    for run_id, custo_summary in summaries.items():
        if custo_summary is None:
            sem_custo += 1
        else:
            com_custo += 1
            if run_id not in fins:
                achados.bloquear("ORC006", run_id, "rodada sem evento fim no livro")
            elif abs(fins[run_id] - float(custo_summary)) > 1e-9:
                achados.bloquear("ORC007", run_id, "custo do livro diverge")
        try:
            custo_json = _ler_json(Path(raiz) / "runs" / run_id / "custo.json")
        except ErroAuditoria:
            custo_json = {}
        if custo_json.get("ambiguo"):
            ambiguos += 1
    return {"oficial_usd": round(total, 9), "pendente": pendentes,
            "ambiguo": ambiguos,
            "estimado_9router_usd": round(estimado, 9),
            "n_com_custo": com_custo, "n_sem_custo": sem_custo}


# --------------------------------------------------------------------------- #
# Auditoria
# --------------------------------------------------------------------------- #
def _somas_prompts(raiz):
    caminho = Path(raiz) / "prompts" / "SHA256SUMS"
    somas = {}
    if not caminho.is_file():
        return somas
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        partes = linha.strip().split(None, 1)
        if len(partes) == 2:
            somas[partes[1].strip().lstrip("*")] = partes[0].lower()
    return somas


def auditar(raiz, cenario, runs_dir=None):
    raiz = Path(raiz).resolve()
    runs_dir = Path(runs_dir).resolve() if runs_dir else raiz / "runs"
    achados = Achados()
    fila_path = raiz / "dados" / f"fila-{cenario}.csv"
    linhas = ler_fila(fila_path, achados)
    por_onda = conferir_fila(linhas, cenario, achados)
    fila_hash = sha256_arquivo(fila_path) if fila_path.is_file() else None

    esperadas = [linha["run_id"] for linha in linhas]
    existentes = set()
    if runs_dir.is_dir():
        for pasta in runs_dir.iterdir():
            if not pasta.is_dir():
                continue
            if pasta.name in EXTRA_DIRS:
                continue
            existentes.add(pasta.name)
    ausentes = sorted(set(esperadas) - existentes)
    extras = sorted(existentes - set(esperadas))
    if ausentes:
        achados.bloquear("RUN001", "runs", f"{len(ausentes)} rodada(s) ausente(s)")
    if extras:
        achados.bloquear("RUN002", "runs", f"{len(extras)} diretorio(s) extra(s)")

    somas = _somas_prompts(raiz)
    resumo_status = {"completed": 0, "timeout": 0, "failed": 0}
    tempos = []
    custos_por_run = {}
    schema_falhas = []
    hashes_falhas = []
    for linha in linhas:
        run_id = linha["run_id"]
        run_dir = runs_dir / run_id
        if not run_dir.is_dir():
            continue
        summary_path = run_dir / "summary.json"
        manifest_path = run_dir / "manifest.json"
        if not summary_path.is_file():
            achados.bloquear("RUN003", run_id, "summary.json ausente")
            continue
        if not manifest_path.is_file():
            achados.bloquear("RUN004", run_id, "manifest.json ausente")
            continue
        try:
            summary = _ler_json(summary_path)
            manifesto = _ler_json(manifest_path)
        except ErroAuditoria as e:
            achados.bloquear("RUN005", run_id, str(e))
            continue
        antes = len(achados.bloqueantes)
        conferir_summary(summary, linha, achados)
        conferir_manifest(manifesto, linha, run_dir, achados)
        conferir_prompt(linha, run_dir, manifesto, somas, achados)
        conferir_snapshot(linha, run_dir, manifesto, achados)
        conferir_custo(linha, run_dir, summary, manifesto, achados)
        if len(achados.bloqueantes) > antes:
            schema_falhas.append(run_id)
        resumo_status[summary.get("status_execucao")] = (
            resumo_status.get(summary.get("status_execucao"), 0) + 1)
        if isinstance(summary.get("duracao_s"), (int, float)):
            tempos.append(float(summary["duracao_s"]))
        custos_por_run[run_id] = summary.get("custo_usd")

    orcamento = conferir_orcamento(raiz, custos_por_run, achados)
    segredos = conferir_segredos(raiz, achados)
    estilo = conferir_estilo(raiz, achados)

    codigos_por_run = {}
    for item in achados.itens:
        codigos_por_run.setdefault(item["onde"], set()).add(item["codigo"])

    def com_prefixo(*prefixos):
        return sorted(run_id for run_id, codigos in codigos_por_run.items()
                      if any(codigo.startswith(prefixo)
                             for codigo in codigos
                             for prefixo in prefixos))

    summary_falhas = com_prefixo("SUM")
    manifest_falhas = com_prefixo("MAN")
    prompt_falhas = com_prefixo("PRO")
    snapshot_falhas = com_prefixo("SNP")
    hash_falhas = sorted(set(prompt_falhas) | set(snapshot_falhas)
                         | set(com_prefixo("MAN005", "MAN006", "MAN007",
                                           "MAN012")))
    total_esperado = len(esperadas)

    elegiveis = len(custos_por_run)
    sucessos = resumo_status.get("completed", 0)
    if tempos:
        ordenados = sorted(tempos)
        mediana = ordenados[len(ordenados) // 2]
        resumo_tempo = {"soma_s": round(sum(tempos), 3),
                        "mediana_s": round(mediana, 3),
                        "min_s": round(min(tempos), 3),
                        "max_s": round(max(tempos), 3)}
    else:
        resumo_tempo = {"soma_s": None, "mediana_s": None, "min_s": None,
                        "max_s": None}

    resultado = {
        "auditoria_version": AUDITORIA_VERSAO,
        "cenario": cenario,
        "base_commit": __import__("os").environ.get("TCC_BASE_COMMIT")
        or "desconhecido",
        "gerado_em_utc": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "fila": {
            "caminho": f"dados/fila-{cenario}.csv",
            "sha256": fila_hash,
            "n_linhas": len(linhas),
            "por_onda": {onda: len(por_onda.get(onda) or []) for onda in ONDAS},
        },
        "runs": {"esperadas": len(esperadas), "encontradas": len(existentes),
                 "ausentes": ausentes, "extras": extras, "duplicadas": []},
        "schema": {"summary_ok": max(0, total_esperado - len(summary_falhas)),
                   "manifest_ok": max(0, total_esperado - len(manifest_falhas)),
                   "falhas": sorted(set(summary_falhas) | set(manifest_falhas))},
        "hashes": {"prompt_ok": max(0, total_esperado - len(prompt_falhas)),
                   "snapshot_ok": max(0, total_esperado - len(snapshot_falhas)),
                   "summary_ok": max(0, total_esperado - len(hash_falhas)),
                   "falhas": hash_falhas},
        "execucao": resumo_status,
        "autonomia": {
            "elegiveis": elegiveis,
            "sucessos": sucessos,
            "taxa": round(100 * sucessos / elegiveis, 2) if elegiveis else None,
        },
        "tempo": resumo_tempo,
        "custo": orcamento,
        "provedor": {"conformes": max(0, len(existentes) - len([
            item for item in achados.itens if item["codigo"] == "MAN010"])),
            "desvios": [
            {"run_id": item["onde"], "detalhe": item["detalhe"]}
            for item in achados.itens if item["codigo"] == "MAN010"]},
        "segredos": segredos,
        "estilo": estilo,
        "achados": achados.falhas(),
        "parecer": "APTO" if not achados.bloqueantes else "NAO APTO",
        "hash_resultado": None,
    }
    base = dict(resultado)
    base["hash_resultado"] = None
    resultado["hash_resultado"] = "sha256:" + hash_canonico(base)
    return resultado


# --------------------------------------------------------------------------- #
# Corpus sintetico de autoteste
# --------------------------------------------------------------------------- #
def _prompt_sintetico(cenario):
    return (f"Tarefa sintetica do cenario {cenario}. Este texto existe apenas "
            "para provar o pipeline de coleta.\n")


def _semear_onda(semente, onda):
    texto = f"{semente}:{onda}".encode("utf-8")
    return int(hashlib.sha256(texto).hexdigest()[:8], 16)


def _linhas_sinteticas(cenario, semente=20261122):
    linhas = []
    ordem = 1
    for onda in ONDAS:
        pares = [(harness, rota) for harness in HARNESS_NOME
                 for rota in MODELOS]
        combinacoes = [(harness, rota, prompt) for harness, rota in pares
                       for prompt in PROMPTS]
        random.Random(_semear_onda(semente, onda)).shuffle(combinacoes)
        for harness, rota, prompt in combinacoes:
            repeticao = REPETICOES[onda]
            run_id = (f"{cenario.upper()}-{harness.upper()}-{rota.upper()}-"
                      f"{prompt}-R{repeticao}")
            linhas.append({
                "ordem": str(ordem), "onda": onda, "run_id": run_id,
                "cenario": cenario, "harness": harness,
                "modelo": MODELOS[rota]["rotulo"], "rota": rota,
                "provedor": MODELOS[rota]["provedor"], "prompt": prompt,
                "repeticao": str(repeticao),
                "semente": str(_semear_onda(semente, onda)),
            })
            ordem += 1
    return linhas


def _escrever_fila(raiz, cenario, linhas):
    pasta = Path(raiz) / "dados"
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / f"fila-{cenario}.csv"
    buffer = io.StringIO()
    escritor = csv.DictWriter(buffer, fieldnames=COLUNAS_FILA,
                              lineterminator="\n")
    escritor.writeheader()
    for linha in linhas:
        escritor.writerow(linha)
    caminho.write_text(buffer.getvalue(), encoding="utf-8", newline="")
    return caminho


def _escrever_json(caminho, dados, ordenado=False):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2,
                  sort_keys=not ordenado)
        f.write("\n")


def _evento_sintetico(harness):
    if harness == "opencode":
        return json.dumps({
            "type": "tool", "part": {
                "tool": "bash",
                "state": {"status": "completed",
                          "input": {"command": "npm test"}, "exit_code": 0},
            },
        })
    if harness == "codex":
        return json.dumps({
            "type": "item.completed",
            "item": {"type": "command_execution", "command": "npm test",
                     "exit_code": 0, "status": "completed"},
        })
    return json.dumps({
        "type": "assistant",
        "message": {"content": [
            {"type": "tool_use", "id": "t1", "name": "Bash",
             "input": {"command": "npm test"}},
        ]},
    })


def gerar_corpus_sintetico(raiz, cenario="site", custo_por_run=0.01,
                           semente=20261122):
    """Gera 81 rodadas sinteticas completas. Usado apenas em teste."""
    raiz = Path(raiz)
    linhas = _linhas_sinteticas(cenario, semente)
    fila_path = _escrever_fila(raiz, cenario, linhas)
    prompt = _prompt_sintetico(cenario)
    prompts = raiz / "prompts"
    prompts.mkdir(parents=True, exist_ok=True)
    for prompt_nivel in PROMPTS:
        caminho = prompts / f"{cenario}-p{prompt_nivel[1:]}.txt"
        caminho.write_text(prompt, encoding="utf-8", newline="\n")
    (prompts / "SHA256SUMS").write_text(
        "".join(f"{sha256_arquivo(prompts / f'{cenario}-p{i}.txt')}  "
                f"prompts/{cenario}-p{i}.txt\n" for i in (1, 2, 3)),
        encoding="utf-8", newline="\n")
    starter = raiz / "fixtures" / f"{cenario}-base"
    (starter / "src").mkdir(parents=True, exist_ok=True)
    (starter / "package.json").write_text(
        '{"name": "starter-sintetico", "version": "1.0.0"}\n',
        encoding="utf-8", newline="\n")
    (starter / "index.html").write_text(
        "<!doctype html><title>starter</title>\n", encoding="utf-8",
        newline="\n")
    (starter / "src" / "main.ts").write_text(
        "export const pronto = true;\n", encoding="utf-8", newline="\n")
    hash_starter = hash_arvore(starter)
    valor_prompt = prompt.encode("utf-8")
    sha_prompt = sha256_bytes(valor_prompt)
    ledger = raiz / "runs" / "_orcamento" / "ledger.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    if ledger.exists():
        ledger.unlink()
    saldo = TETO_CUMULATIVO_USD
    for linha in linhas:
        run_id = linha["run_id"]
        run_dir = raiz / "runs" / run_id
        snapshot = run_dir / "snapshot"
        for caminho in (snapshot / "src").iterdir() if (
                snapshot / "src").is_dir() else []:
            caminho.unlink()
        (snapshot / "src").mkdir(parents=True, exist_ok=True)
        for nome in ("package.json", "index.html"):
            (snapshot / nome).write_bytes((starter / nome).read_bytes())
        (snapshot / "src" / "main.ts").write_bytes(
            (starter / "src" / "main.ts").read_bytes())
        (snapshot / "src" / "gerado.ts").write_text(
            "export const gerado = 'sintetico';\n", encoding="utf-8",
            newline="\n")
        (run_dir / "prompt.txt").write_bytes(valor_prompt)
        (run_dir / "stdout.log").write_text(
            _evento_sintetico(linha["harness"]) + "\n", encoding="utf-8",
            newline="\n")
        (run_dir / "stderr.log").write_text("", encoding="utf-8")
        proibido = _evento_sintetico(linha["harness"])
        evento = {
            "seq": 1, "ts_utc": "2026-11-22T12:00:01Z",
            "tipo": "command_execution",
            "ferramenta": "bash" if linha["harness"] != "claude-code" else "Bash",
            "alvo": None, "comando": "npm test", "resultado": "sucesso",
            "detalhe": None, "raw_linha": 1,
            "raw_sha256": sha256_bytes(proibido.encode("utf-8")),
        }
        with (run_dir / "events.jsonl").open("w", encoding="utf-8",
                                              newline="\n") as f:
            f.write(json.dumps(evento, ensure_ascii=False,
                               sort_keys=True) + "\n")
        agregado = {
            "run_id": run_id, "harness": HARNESS_NOME[linha["harness"]],
            "eventos_lidos": 1, "linhas_invalidas": 0, "tool_calls": 1,
            "test_executions_by_agent": 1,
            "verified_self_corrections": 0, "pedidos_orientacao": 0,
            "tokens_entrada": 100, "tokens_saida": 50,
            "custo_evento_usd": None,
            "ferramentas": {evento["ferramenta"]: 1},
            "arquivos_alterados": ["src/gerado.ts"],
            "fim": {"tipo": "result", "is_error": False},
        }
        _escrever_json(run_dir / "events-summary.json", agregado)
        custo = {
            "run_id": run_id, "fonte": "openrouter",
            "metodo": "oficial_por_geracao",
            "janela": {"inicio_utc": "2026-11-22T12:00:00Z",
                       "fim_utc": "2026-11-22T12:00:10Z"},
            "geracoes": [{
                "id": f"gen-{run_id}", "created_at": "2026-11-22T12:00:05Z",
                "model": MODELOS[linha["rota"]]["efetivo"],
                "provider_name": MODELOS[linha["rota"]]["provedor"],
                "total_cost": custo_por_run, "tokens_prompt": 100,
                "tokens_completion": 50, "ambiguo": False,
                "metodo_atribuicao": "gen_id_capturado",
            }],
            "soma_custo_usd": custo_por_run, "custo_estimado_usd": None,
            "tokens_entrada": 100, "tokens_saida": 50, "ambiguo": False,
            "motivo": None,
            "provedor_observado": MODELOS[linha["rota"]]["provedor"],
            "provedor_divergente": False,
        }
        _escrever_json(run_dir / "custo.json", custo)
        summary = {
            "run_id": run_id, "cenario": cenario,
            "harness": HARNESS_NOME[linha["harness"]],
            "modelo": linha["rota"], "provedor": linha["provedor"],
            "prompt": linha["prompt"], "repeticao": int(linha["repeticao"]),
            "inicio_utc": "2026-11-22T12:00:00Z",
            "fim_utc": "2026-11-22T12:00:10Z",
            "status_execucao": "completed", "duracao_s": 10.0,
            "tokens_entrada": 100, "tokens_saida": 50,
            "custo_usd": custo_por_run, "metodo_custo": "oficial_por_geracao",
            "build": None, "criterios_aprovados": None,
            "criterios_nao_observados": None, "autonomia": 100,
            "observacoes": "corpus sintetico",
        }
        _escrever_json(run_dir / "summary.json", summary, ordenado=True)
        artefatos = {}
        for nome in ARTEFATOS:
            caminho = run_dir / nome
            artefatos[nome] = {"sha256": sha256_arquivo(caminho),
                               "bytes": caminho.stat().st_size}
        manifest = {
            "manifest_version": "1.0", "collector_version": "sintetico",
            "base_commit": "sintetico",
            "run_id": run_id, "cenario": cenario, "onda": linha["onda"],
            "ordem": int(linha["ordem"]),
            "repeticao": int(linha["repeticao"]),
            "harness": linha["harness"],
            "harness_nome": HARNESS_NOME[linha["harness"]],
            "harness_versao": VERSOES_HARNESS[linha["harness"]],
            "modelo": linha["modelo"], "modelo_id": linha["rota"],
            "modelo_efetivo": MODELOS[linha["rota"]]["efetivo"],
            "provedor_declarado": linha["provedor"],
            "provedor_efetivo": MODELOS[linha["rota"]]["provedor"],
            "provedor_verificado": True, "roteador": "openrouter",
            "endpoint": ENDPOINTS[linha["harness"]],
            "ferramentas": ["bash"],
            "parametros_inferencia": {"rotulo_esforco": None},
            "prompt": linha["prompt"],
            "prompt_arquivo": f"prompts/{cenario}-p{linha['prompt'][1:]}.txt",
            "prompt_sha256": sha_prompt, "prompt_exec_sha256": sha_prompt,
            "inicio_utc": "2026-11-22T12:00:00Z",
            "fim_utc": "2026-11-22T12:00:10Z", "duracao_s": 10.0,
            "status_execucao": "completed", "exit_code": 0, "timeout_s": 3600.0,
            "isolamento": "docker", "imagem": "tcc-harness:v1",
            "imagem_id": "sha256:" + "0" * 64,
            "politica_rede": "rede-experimento",
            "politica_rede_preparacao": "host",
            "limites_conteiner": {"cpus": "2", "memory": "4g", "pids": "512"},
            "ambiente": {"TCC_ROTEADOR_KEY": {"presente": True}},
            "starter": f"fixtures/{cenario}-base",
            "starter_sha256": hash_starter,
            "lockfile_sha256": None, "node_version": "v22.23.5",
            "npm_version": "10.9.9",
            "npm_ci": {"ok": True, "exit_code": 0, "duracao_s": 1.0},
            "workspace_sha256": hash_starter,
            "snapshot_sha256": hash_arvore(snapshot),
            "snapshot_arquivos": contar_arquivos(snapshot),
            "artefatos": artefatos,
            "summary_sha256": sha256_arquivo(run_dir / "summary.json"),
            "events_summary_sha256": sha256_arquivo(
                run_dir / "events-summary.json"),
            "hash_fila": sha256_arquivo(fila_path),
            "hash_protocolo": sha256_bytes(b"sintetico"),
            "autorizacao_sha256": sha256_bytes(f"autorizacao-{run_id}".encode()),
            "preflight": [{"nome": "sintetico", "estado": "OK",
                           "motivo": "corpus de teste"}],
            "custo_teto_usd": 0.70, "custo_projetado_usd": 0.01,
            "custo_oficial_usd": custo_por_run,
            "metodo_custo": "oficial_por_geracao", "avisos": [],
            "redacao": {"aplicada": True, "ocorrencias": 0},
        }
        _escrever_json(run_dir / "manifest.json", manifest)
        with ledger.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"ts_utc": "2026-11-22T12:00:00Z",
                                "evento": "inicio", "cenario": cenario,
                                "onda": linha["onda"], "run_id": run_id,
                                "custo_usd": None, "metodo": "nao_coletado",
                                "saldo_apos_usd": saldo},
                               ensure_ascii=False, sort_keys=True) + "\n")
            saldo = round(saldo - custo_por_run, 9)
            f.write(json.dumps({"ts_utc": "2026-11-22T12:00:10Z",
                                "evento": "fim", "cenario": cenario,
                                "onda": linha["onda"], "run_id": run_id,
                                "custo_usd": custo_por_run,
                                "metodo": "oficial_por_geracao",
                                "saldo_apos_usd": saldo},
                               ensure_ascii=False, sort_keys=True) + "\n")
    return {"raiz": raiz, "cenario": cenario, "linhas": len(linhas),
            "fila": fila_path}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def construir_parser():
    parser = argparse.ArgumentParser(
        description="Auditoria independente e somente leitura da coleta.")
    parser.add_argument("--cenario", choices=CENARIOS, default=None)
    parser.add_argument("--raiz", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--runs", default=None)
    parser.add_argument("--saida", default=None)
    parser.add_argument("--autoteste", action="store_true")
    return parser


def main(argv=None):
    args = construir_parser().parse_args(argv)
    if args.autoteste:
        cenario = args.cenario or "site"
        with tempfile.TemporaryDirectory() as tmp:
            gerar_corpus_sintetico(tmp, cenario)
            resultado = auditar(tmp, cenario)
        if resultado["parecer"] != "APTO":
            print(json.dumps(resultado, ensure_ascii=False, indent=2),
                  file=sys.stderr)
            return 2
        if args.saida:
            saida = Path(args.saida)
            saida.parent.mkdir(parents=True, exist_ok=True)
            _escrever_json(saida, resultado)
            print(f"[auditoria] autoteste APTO; evidencia em {saida}")
        else:
            print(json.dumps(resultado, ensure_ascii=False, indent=2))
        return 0
    if not args.cenario:
        print("[auditoria] --cenario e obrigatorio", file=sys.stderr)
        return 1
    try:
        resultado = auditar(args.raiz, args.cenario, args.runs)
    except ErroAuditoria as e:
        print(f"[auditoria] erro de leitura: {e}", file=sys.stderr)
        return 1
    if args.saida:
        saida = Path(args.saida)
        saida.parent.mkdir(parents=True, exist_ok=True)
        _escrever_json(saida, resultado)
    print(f"[auditoria] {args.cenario}: {resultado['parecer']}; "
          f"{len(resultado['achados'])} achado(s) bloqueante(s)")
    return 0 if resultado["parecer"] == "APTO" else 2


if __name__ == "__main__":
    sys.exit(main())
