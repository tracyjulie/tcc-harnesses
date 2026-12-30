"""Contrato unico da coleta.

Define os 20 campos do ``summary``, os enums do ciclo de execucao, o hash
canonico e um validador do subconjunto de JSON Schema usado no repositorio.
O validador roda com a biblioteca padrao: o ambiente nao tem ``jsonschema``.

O contrato e somente leitura. Nenhum campo novo entra no ``summary`` sem
emenda de protocolo. Dados tecnicos ficam no manifesto e nos eventos.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

CAMPOS_SUMMARY = (
    "run_id",
    "cenario",
    "harness",
    "modelo",
    "provedor",
    "prompt",
    "repeticao",
    "inicio_utc",
    "fim_utc",
    "status_execucao",
    "duracao_s",
    "tokens_entrada",
    "tokens_saida",
    "custo_usd",
    "metodo_custo",
    "build",
    "criterios_aprovados",
    "criterios_nao_observados",
    "autonomia",
    "observacoes",
)

STATUS_EXECUCAO = ("completed", "timeout", "failed")
METODOS_CUSTO = ("oficial_por_geracao", "nao_coletado")
CENARIOS = ("site",)
HARNESSES_NOME = ("OpenCode", "Codex", "Claude Code")
PROMPTS = ("P1", "P2", "P3")
REPETICOES = (1, 2, 3)
ESTADOS = ("PASS", "FAIL", "NAO_OBSERVADO", "ERRO_AVALIADOR")

PADRAO_RUN_ID = re.compile(r"^[A-Z0-9][A-Z0-9.-]*-R[123]$")
PADRAO_UTC = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")

IGNORAR_HASH = ("node_modules", "dist", ".git", "__pycache__", "coverage",
                "prompt.txt")


class ErroContrato(Exception):
    """Registro fora do contrato. A rodada e recusada sem gravar."""


# --------------------------------------------------------------------------- #
# Hash canonico
# --------------------------------------------------------------------------- #
def sha256_bytes(dados):
    return hashlib.sha256(dados).hexdigest()


def sha256_texto(texto):
    return sha256_bytes(texto.encode("utf-8"))


def sha256_arquivo(caminho):
    digest = hashlib.sha256()
    with Path(caminho).open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            digest.update(bloco)
    return digest.hexdigest()


def hash_json_canonico(obj):
    texto = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"))
    return sha256_texto(texto)


def hash_arvore(diretorio, ignorar=IGNORAR_HASH):
    """SHA-256 estavel de uma arvore: caminho relativo e bytes de cada arquivo."""
    diretorio = Path(diretorio)
    if not diretorio.is_dir():
        raise ErroContrato(f"diretorio ausente: {diretorio}")
    partes_ignoradas = set(ignorar)
    digest = hashlib.sha256()
    arquivos = [
        p for p in diretorio.rglob("*")
        if p.is_file()
        and not (set(p.relative_to(diretorio).parts) & partes_ignoradas)
    ]
    for caminho in sorted(arquivos,
                          key=lambda p: p.relative_to(diretorio).as_posix()):
        relativo = caminho.relative_to(diretorio).as_posix()
        digest.update(relativo.encode("utf-8"))
        digest.update(b"\0")
        digest.update(caminho.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


# --------------------------------------------------------------------------- #
# Validador de JSON Schema (subconjunto)
# --------------------------------------------------------------------------- #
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


def _resolver_ref(ref, raiz):
    if not ref.startswith("#/"):
        raise ErroContrato(f"referencia nao local nao suportada: {ref}")
    alvo = raiz
    for parte in ref[2:].split("/"):
        parte = parte.replace("~1", "/").replace("~0", "~")
        if not isinstance(alvo, dict) or parte not in alvo:
            raise ErroContrato(f"referencia inexistente: {ref}")
        alvo = alvo[parte]
    return alvo


def validar_esquema(valor, esquema, raiz_esquema=None, caminho="$"):
    """Valida ``valor`` contra o subconjunto de JSON Schema usado no repositorio."""
    if raiz_esquema is None:
        raiz_esquema = esquema
    if not isinstance(esquema, dict):
        raise ErroContrato(f"{caminho}: esquema invalido")

    if "$ref" in esquema:
        return validar_esquema(valor, _resolver_ref(esquema["$ref"], raiz_esquema),
                               raiz_esquema, caminho)

    if "enum" in esquema:
        opcoes = esquema["enum"]
        if not any(valor == opcao and type(valor) is type(opcao)
                   for opcao in opcoes):
            raise ErroContrato(
                f"{caminho}: valor {valor!r} fora do enum {opcoes!r}")

    tipo = esquema.get("type")
    if tipo is not None:
        tipos = tipo if isinstance(tipo, list) else [tipo]
        if not any(_tipo_ok(valor, t) for t in tipos):
            raise ErroContrato(
                f"{caminho}: tipo {type(valor).__name__} nao aceito; "
                f"esperado {tipos!r}")
        if valor is None and "null" in tipos:
            return valor

    if isinstance(valor, dict):
        requeridos = esquema.get("required") or []
        for campo in requeridos:
            if campo not in valor:
                raise ErroContrato(f"{caminho}: campo obrigatorio ausente: {campo}")
        propriedades = esquema.get("properties") or {}
        if esquema.get("additionalProperties") is False:
            extras = sorted(set(valor) - set(propriedades))
            if extras:
                raise ErroContrato(
                    f"{caminho}: campo nao previsto: {', '.join(extras)}")
        for campo, subesquema in propriedades.items():
            if campo in valor:
                validar_esquema(valor[campo], subesquema, raiz_esquema,
                                f"{caminho}.{campo}")

    if isinstance(valor, list):
        if "minItems" in esquema and len(valor) < esquema["minItems"]:
            raise ErroContrato(f"{caminho}: menos itens que o minimo")
        if "maxItems" in esquema and len(valor) > esquema["maxItems"]:
            raise ErroContrato(f"{caminho}: mais itens que o maximo")
        itens = esquema.get("items")
        if isinstance(itens, dict):
            for indice, item in enumerate(valor):
                validar_esquema(item, itens, raiz_esquema,
                                f"{caminho}[{indice}]")

    if isinstance(valor, str):
        if "minLength" in esquema and len(valor) < esquema["minLength"]:
            raise ErroContrato(f"{caminho}: string menor que o minimo")
        if "pattern" in esquema and not re.search(esquema["pattern"], valor):
            raise ErroContrato(f"{caminho}: string fora do padrao")

    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if "minimum" in esquema and valor < esquema["minimum"]:
            raise ErroContrato(f"{caminho}: valor abaixo do minimo")
        if "maximum" in esquema and valor > esquema["maximum"]:
            raise ErroContrato(f"{caminho}: valor acima do maximo")

    return valor


# --------------------------------------------------------------------------- #
# Esquemas do repositorio
# --------------------------------------------------------------------------- #
def _ler_json(caminho):
    caminho = Path(caminho)
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroContrato(f"arquivo ausente: {caminho}") from None
    except json.JSONDecodeError as e:
        raise ErroContrato(f"JSON invalido em {caminho}: {e.msg}") from None
    except OSError as e:
        raise ErroContrato(f"falha ao ler {caminho}: {type(e).__name__}") from None


def carregar_esquema(raiz=None):
    return _ler_json(Path(raiz or RAIZ) / "contrato" / "esquema.json")


def carregar_esquema_manifesto(raiz=None):
    return _ler_json(Path(raiz or RAIZ) / "coleta" / "manifest.schema.json")


def _ordenar(summary):
    if not isinstance(summary, dict):
        raise ErroContrato("summary nao e um objeto JSON")
    faltando = [campo for campo in CAMPOS_SUMMARY if campo not in summary]
    if faltando:
        raise ErroContrato(
            "summary sem campo obrigatorio: " + ", ".join(faltando))
    extras = [campo for campo in summary if campo not in CAMPOS_SUMMARY]
    if extras:
        raise ErroContrato(
            "summary com campo nao previsto: " + ", ".join(sorted(extras)))
    return {campo: summary[campo] for campo in CAMPOS_SUMMARY}


def _parse_utc(valor):
    try:
        return datetime.strptime(valor, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except (TypeError, ValueError):
        raise ErroContrato(f"instante UTC invalido: {valor!r}") from None


def validar_summary(summary, esquema=None):
    """Valida e devolve o summary na ordem do dicionario.

    Levanta ``ErroContrato`` para campo extra, tipo invalido, ``run_id`` fora
    do padrao, ``repeticao`` fora de 1 a 3, ``status_execucao`` fora do enum,
    ``autonomia`` fora de 0 a 100 e incoerencia entre custo e metodo.
    """
    ordenado = _ordenar(summary)
    if esquema is None:
        esquema = carregar_esquema()
    validar_esquema(ordenado, esquema["$defs"]["summary"], esquema)

    if not PADRAO_RUN_ID.match(ordenado["run_id"]):
        raise ErroContrato(f"run_id fora do padrao: {ordenado['run_id']!r}")
    if ordenado["cenario"] not in CENARIOS:
        raise ErroContrato(f"cenario invalido: {ordenado['cenario']!r}")
    if ordenado["harness"] not in HARNESSES_NOME:
        raise ErroContrato(f"harness invalido: {ordenado['harness']!r}")
    if ordenado["prompt"] not in PROMPTS:
        raise ErroContrato(f"prompt invalido: {ordenado['prompt']!r}")
    if ordenado["repeticao"] not in REPETICOES:
        raise ErroContrato(f"repeticao invalida: {ordenado['repeticao']!r}")
    if ordenado["status_execucao"] not in STATUS_EXECUCAO:
        raise ErroContrato(
            f"status_execucao invalido: {ordenado['status_execucao']!r}")
    if ordenado["metodo_custo"] not in METODOS_CUSTO:
        raise ErroContrato(
            f"metodo_custo invalido: {ordenado['metodo_custo']!r}")

    inicio = _parse_utc(ordenado["inicio_utc"])
    fim = _parse_utc(ordenado["fim_utc"])
    if fim < inicio:
        raise ErroContrato("fim_utc anterior a inicio_utc")

    if ordenado["custo_usd"] is None:
        if ordenado["metodo_custo"] != "nao_coletado":
            raise ErroContrato(
                "custo_usd nulo exige metodo_custo nao_coletado")
    else:
        if ordenado["metodo_custo"] != "oficial_por_geracao":
            raise ErroContrato(
                "custo_usd nao nulo exige metodo_custo oficial_por_geracao")

    status = ordenado["status_execucao"]
    autonomia = ordenado["autonomia"]
    if status == "completed" and autonomia != 100:
        raise ErroContrato("status completed exige autonomia 100")
    if status == "timeout" and autonomia != 0:
        raise ErroContrato("status timeout exige autonomia 0")
    if status == "failed" and autonomia is not None:
        raise ErroContrato("status failed exige autonomia null")

    if ordenado["build"] is not None:
        raise ErroContrato("build deve ser null na coleta")
    if ordenado["criterios_aprovados"] is not None:
        raise ErroContrato("criterios_aprovados deve ser null na coleta")
    if ordenado["criterios_nao_observados"] is not None:
        raise ErroContrato("criterios_nao_observados deve ser null na coleta")

    return ordenado


def validar_manifesto(manifesto, esquema=None):
    if esquema is None:
        esquema = carregar_esquema_manifesto()
    validar_esquema(manifesto, esquema, esquema)
    if not PADRAO_RUN_ID.match(str(manifesto.get("run_id") or "")):
        raise ErroContrato(f"manifesto com run_id invalido: {manifesto.get('run_id')!r}")
    return manifesto


def serializar_json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
