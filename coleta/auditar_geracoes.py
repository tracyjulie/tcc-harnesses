#!/usr/bin/env python3
"""Auditoria oficial de custo e provedor do piloto (somente leitura).

Fonte oficial: OpenRouter.
- ``POST /api/v1/analytics/query`` lista ``generation_id`` e ``provider`` na
  janela (exige management key; nao faz inferencia);
- ``GET /api/v1/generation?id=...`` confirma custo, tokens e ``provider_name``
  por chamada (gratuito).

Nenhuma inferencia e feita. As chaves sao lidas internamente e nunca impressas
nem gravadas. A evidencia contem apenas campos de allowlist (id, created_at,
model, provider_name, total_cost, usage, tokens, run_id, metodo_atribuicao,
ambiguo) e agregados; nao contem header, body, Authorization nem apiKey.

Uso no piloto de 18/11/2026 (com pin de provedor):

    python3 orchestrator/auditar_geracoes.py \
        --inicio 2026-11-18T00:20:32Z --fim 2026-11-18T00:25:51Z \
        --usage-antes 0.00004698 --usage-depois 0.035495243 \
        --custo-9router 0.056216

Reuso em pilotos/coletas futuros: informar a janela e, se disponivel, o
``usage`` da chave antes/depois. Sem esses dois valores, o total oficial e
registrado e a comparacao com a chave fica ``null`` (nunca inventada).

Modo coleta (C1), por etapa, com conciliacao por run:

    python3 orchestrator/auditar_geracoes.py --runs-dir runs --etapa 1

As janelas vem de ``runs/<run_id>/summary.json`` e de todos os
``summary.attempt*.json`` da mesma run, com margem no fim
(``--margem-fim``, padrao 5 s). A evidencia vai para
``protocolo/evidencias/coleta/geracoes-oficiais-etapa<N>-<UTC>.json``; este
script recusa qualquer saida dentro de ``evidencias/piloto/``. Run com geracao
ambigua fica com ``custo_usd: null`` (custo incompleto nao entra no Ec); run
sem geracao tambem fica ``null``. O 9router continua sendo teto: o custo
oficial e o unico usado na analise.
"""

import argparse
import csv
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EVIDENCIAS_PILOTO = RAIZ / "protocolo" / "evidencias" / "piloto"
EVIDENCIAS_COLETA = RAIZ / "protocolo" / "evidencias" / "coleta"
FILA_PADRAO = RAIZ / "dados" / "plano_162_execucoes.csv"
MARGEM_FIM_PADRAO = 5.0
ETAPAS = (1, 2, 3, 4, 5, 6)
ESQUEMA_HASH = "sha256-json-canonico"
CAMPOS_HASH_FILA = ("etapa", "run_id", "cenario", "harness", "modelo_rotulo",
                    "modelo_id", "provedor", "prompt", "repeticao")
BASE_API = "https://openrouter.ai/api/v1"
CHAVE_MANAGEMENT = Path.home() / ".tcc-segredos" / "openrouter-management.key"
CHAVE_INFERENCIA = Path.home() / ".tcc-segredos" / "openrouter.key"

DIVERGENCIA_MAXIMA_USD = 0.0001
MAX_PROFUNDIDADE = 6
CAMPOS_GERACAO = (
    "id", "created_at", "model", "provider_name", "total_cost", "usage",
    "tokens_prompt", "tokens_completion", "cancelled",
)
PROVEDOR_ESPERADO = {"LUNA": "OpenAI", "HAIKU": "Anthropic", "DEEPSEEK": "DeepInfra"}
HARNESS_NOME = {"opencode": "OpenCode", "codex": "Codex", "claude-code": "Claude Code"}
FRAGMENTOS_MODELO = (("LUNA", "luna"), ("HAIKU", "haiku"), ("DEEPSEEK", "deepseek"))


class AuditoriaError(RuntimeError):
    """Falha de leitura ou de janela que impede uma evidencia confiavel."""


# --------------------------------------------------------------------------- #
# HTTP (sem imprimir chave, header ou body)
# --------------------------------------------------------------------------- #
def _post_json(caminho, corpo, chave, timeout=60):
    requisicao = urllib.request.Request(
        BASE_API + caminho,
        data=json.dumps(corpo).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + chave,
            "Content-Type": "application/json",
            "User-Agent": "tcc-harnesses-audit",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
            return json.loads(resposta.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise AuditoriaError(f"HTTP {e.code} em {caminho}") from None
    except (urllib.error.URLError, OSError) as e:
        raise AuditoriaError(f"falha de rede em {caminho}: {type(e).__name__}") from None
    except json.JSONDecodeError:
        raise AuditoriaError(f"resposta invalida em {caminho}") from None


def _get_json(caminho, chave, timeout=30):
    requisicao = urllib.request.Request(
        BASE_API + caminho,
        headers={
            "Authorization": "Bearer " + chave,
            "Accept": "application/json",
            "User-Agent": "tcc-harnesses-audit",
        },
    )
    try:
        with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
            return json.loads(resposta.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise AuditoriaError(f"HTTP {e.code} em {caminho}") from None
    except (urllib.error.URLError, OSError) as e:
        raise AuditoriaError(f"falha de rede em {caminho}: {type(e).__name__}") from None
    except json.JSONDecodeError:
        raise AuditoriaError(f"resposta invalida em {caminho}") from None


def _ler_chave(caminho):
    """Le a chave internamente. Nunca imprime, copia ou registra o conteudo."""
    try:
        texto = Path(caminho).expanduser().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return texto or None


# --------------------------------------------------------------------------- #
# Tempo e atribuicao
# --------------------------------------------------------------------------- #
def _parse_iso(valor):
    texto = str(valor or "").strip()
    if not texto:
        raise AuditoriaError("timestamp ausente")
    if texto.endswith("Z"):
        texto = texto[:-1] + "+00:00"
    momento = datetime.fromisoformat(texto)
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(timezone.utc)


def _fmt_utc(momento):
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _num(valor):
    """Numero normalizado; aceita int, float e string com ponto ou virgula.

    Mesma semantica de `analisar._moeda` para que auditoria e analise cheguem
    ao mesmo veredito (separadores: so um deles => decimal; os dois => o
    ultimo e o decimal).
    """
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    if not isinstance(valor, str):
        return None
    texto = valor.strip()
    if not texto:
        return None
    if "," in texto and "." in texto:
        if texto.rfind(",") > texto.rfind("."):
            texto = texto.replace(".", "").replace(",", ".")
        else:
            texto = texto.replace(",", "")
    elif "," in texto:
        texto = texto.replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return None


def rotulo_do_modelo(modelo):
    """Mapeia o slug observado (com sufixo de data) para o rotulo do piloto."""
    texto = str(modelo or "").lower()
    for rotulo, fragmento in FRAGMENTOS_MODELO:
        if fragmento in texto:
            return rotulo
    return None


def carregar_janelas(resumo_dir):
    janelas = []
    for caminho in sorted(Path(resumo_dir).glob("PILOTO-*/resumo.json")):
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not all(dados.get(c) for c in ("run_id", "inicio_utc", "fim_utc")):
            continue
        janelas.append({
            "run_id": dados["run_id"],
            "inicio_utc": dados["inicio_utc"],
            "fim_utc": dados["fim_utc"],
            "harness": dados.get("harness"),
            "modelo": dados.get("modelo"),
        })
    janelas.sort(key=lambda j: (_parse_iso(j["inicio_utc"]), j["run_id"]))
    return janelas


def atribuir_run(created_at, janelas):
    """Atribui um instante a uma run por ``[inicio, fim)``.

    Devolve ``(run_id, metodo, ambiguo)``. Sobreposicao ou instante fora de
    todas as janelas nao e forcado: a geracao fica ambigua ou nao atribuida.
    """
    if not created_at:
        return None, "created_at_ausente", True
    try:
        instante = _parse_iso(created_at)
    except (AuditoriaError, ValueError):
        return None, "created_at_invalido", True
    candidatas = []
    for janela in janelas:
        try:
            inicio = _parse_iso(janela["inicio_utc"])
            fim = _parse_iso(janela["fim_utc"])
        except (AuditoriaError, ValueError):
            continue
        if inicio <= instante < fim:
            candidatas.append((fim - inicio, janela))
    if not candidatas:
        return None, "nao_atribuido", False
    if len(candidatas) > 1:
        candidatas.sort(key=lambda par: par[0])
        return candidatas[0][1]["run_id"], "ambiguo_sobreposicao", True
    return candidatas[0][1]["run_id"], "janela_semiaberta", False


def _janela_por_run(janelas, run_id):
    for janela in janelas:
        if janela.get("run_id") == run_id:
            return janela
    return {}


# --------------------------------------------------------------------------- #
# Modo coleta: janelas por run (summary.json + summary.attempt*.json)
# --------------------------------------------------------------------------- #
def hash_json(obj):
    """SHA-256 do JSON canonico (mesma regra nos hashes de entrada)."""
    texto = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"))
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _fmt_utc_ms(momento):
    """UTC com microssegundos quando existirem (nao perde a fracao da janela)."""
    momento = momento.astimezone(timezone.utc)
    if momento.microsecond:
        return momento.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return momento.strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolver_fila(fila):
    caminho = Path(fila)
    return caminho if caminho.is_absolute() else RAIZ / caminho


def _ler_fila(fila, etapa=None, cenario=None):
    caminho = _resolver_fila(fila)
    with caminho.open("r", encoding="utf-8", newline="") as f:
        leitor = csv.DictReader(f)
        campos = set(leitor.fieldnames or ())
        linhas = list(leitor)
    if "etapa" in campos and etapa is not None:
        linhas = [linha for linha in linhas
                  if str(linha.get("etapa") or "").strip() == str(etapa)]
    if "cenario" in campos and cenario is not None:
        linhas = [linha for linha in linhas
                  if str(linha.get("cenario") or "").strip() == str(cenario)]
    return linhas


def _projecao_fila(linha):
    """Aceita a fila antiga (etapa) e a fila do plano (cenario)."""
    if "rota" in linha or "cenario" in linha:
        return {
            "etapa": (linha.get("etapa") or ""),
            "run_id": (linha.get("run_id") or "").strip(),
            "cenario": (linha.get("cenario") or "").strip(),
            "harness": (linha.get("harness") or "").strip(),
            "modelo_rotulo": (linha.get("modelo") or "").strip(),
            "modelo_id": (linha.get("rota") or "").strip(),
            "provedor": (linha.get("provedor") or "").strip(),
            "prompt": (linha.get("prompt") or "").strip(),
            "repeticao": (linha.get("repeticao") or "").strip(),
        }
    return {campo: (linha.get(campo) or "").strip() for campo in CAMPOS_HASH_FILA}


def _campo(dados, *nomes):
    for nome in nomes:
        valor = dados.get(nome)
        if valor is not None:
            return valor
    return None


def _arquivos_resumo(run_dir):
    """``summary.json`` seguido dos ``summary.attempt*.json`` em ordem numerica."""
    caminhos = []
    principal = run_dir / "summary.json"
    if principal.exists():
        caminhos.append(principal)
    tentativas = []
    for caminho in run_dir.glob("summary.attempt*.json"):
        achado = re.search(r"attempt(\d+)$", caminho.stem)
        tentativas.append((int(achado.group(1)) if achado else 0, caminho))
    caminhos.extend(caminho for _, caminho in sorted(tentativas))
    arquivos = []
    for caminho in caminhos:
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(dados, dict):
            arquivos.append((caminho, dados))
    return arquivos


def _janelas_sobrepostas(janelas):
    sobrepostas = []
    for i, a in enumerate(janelas):
        for b in janelas[i + 1:]:
            try:
                a_ini, a_fim = _parse_iso(a["inicio_utc"]), _parse_iso(a["fim_utc"])
                b_ini, b_fim = _parse_iso(b["inicio_utc"]), _parse_iso(b["fim_utc"])
            except (AuditoriaError, ValueError):
                continue
            if a_ini < b_fim and b_ini < a_fim:
                sobrepostas.append({
                    "a": {"run_id": a["run_id"], "arquivo": a.get("arquivo"),
                          "inicio_utc": a["inicio_utc"], "fim_utc": a["fim_utc"]},
                    "b": {"run_id": b["run_id"], "arquivo": b.get("arquivo"),
                          "inicio_utc": b["inicio_utc"], "fim_utc": b["fim_utc"]},
                })
    return sobrepostas


def carregar_janelas_runs(runs_dir, etapa=None, fila=FILA_PADRAO,
                          margem_fim=MARGEM_FIM_PADRAO, cenario=None):
    """Janelas de todas as runs de uma etapa ou cenario.

    Le ``summary.json`` e todos os ``summary.attempt*.json`` de cada run da
    fila. Aceita os nomes do dicionario (``inicio_utc``, ``fim_utc``,
    ``status_execucao``, ``custo_usd``, ``modelo``, ``provedor``) e os nomes
    antigos do piloto. A janela e ``[inicio, fim + margem_fim)``.
    """
    fila = _resolver_fila(fila)
    linhas = _ler_fila(fila, etapa, cenario)
    margem = timedelta(seconds=float(margem_fim))
    runs, janelas = [], []
    ausentes, sem_janela = [], []
    for linha in linhas:
        run_id = (linha.get("run_id") or "").strip()
        run_dir = Path(runs_dir) / run_id
        arquivos = _arquivos_resumo(run_dir)
        if not (run_dir / "summary.json").exists() or not arquivos:
            ausentes.append(run_id)
            continue
        principal, tentativas = None, []
        validas = []
        for caminho, dados in arquivos:
            inicio_bruto = _campo(dados, "inicio_utc", "started_at_utc")
            fim_bruto = _campo(dados, "fim_utc", "finished_at_utc")
            registro = {
                "arquivo": caminho.name,
                "principal": caminho.name == "summary.json",
                "runtime_status": _campo(dados, "status_execucao",
                                         "runtime_status"),
                "custo_9router_usd": _num(_campo(dados, "custo_usd",
                                                 "cost_usd")),
                "inicio_utc": inicio_bruto,
                "fim_utc": fim_bruto,
            }
            try:
                inicio = _parse_iso(inicio_bruto)
                fim = _parse_iso(fim_bruto) + margem
            except (AuditoriaError, ValueError):
                registro["janela_valida"] = False
                tentativas.append(registro)
                continue
            registro["janela_valida"] = True
            janela = {
                "run_id": run_id,
                "arquivo": caminho.name,
                "inicio_utc": _fmt_utc_ms(inicio),
                "fim_utc": _fmt_utc_ms(fim),
                "harness": _campo(dados, "harness") or linha.get("harness"),
                "modelo": (_campo(dados, "modelo", "model_label")
                           or linha.get("modelo_rotulo")
                           or linha.get("modelo")),
            }
            validas.append(janela)
            tentativas.append(registro)
            if registro["principal"]:
                principal = janela
        base = next((dados for caminho, dados in arquivos
                     if caminho.name == "summary.json"), {})
        custos = [t["custo_9router_usd"] for t in tentativas
                  if t["custo_9router_usd"] is not None]
        run = {
            "run_id": run_id,
            "cenario": _campo(base, "cenario", "scenario") or linha.get("cenario"),
            "harness": _campo(base, "harness") or linha.get("harness"),
            "modelo": (_campo(base, "modelo", "model_label")
                       or linha.get("modelo_rotulo") or linha.get("modelo")),
            "provider": _campo(base, "provedor", "provider") or linha.get("provedor"),
            "runtime_status": _campo(base, "status_execucao", "runtime_status"),
            "summary_sha256": (hash_json(base) if base else None),
            "janela": principal or (validas[0] if validas else None),
            "tentativas": tentativas,
            "n_tentativas": len(tentativas),
            "custo_9router_usd": round(sum(custos), 12) if custos else None,
            "arquivos": {caminho.name: hash_json(dados)
                         for caminho, dados in arquivos},
        }
        runs.append(run)
        if not validas:
            sem_janela.append(run_id)
            continue
        janelas.extend(validas)
    janelas.sort(key=lambda j: (_parse_iso(j["inicio_utc"]), j["run_id"],
                                j["arquivo"]))
    return {
        "runs": runs,
        "janelas": janelas,
        "runs_dir": str(Path(runs_dir).resolve()),
        "runs_ausentes": sorted(ausentes),
        "runs_sem_janela": sorted(sem_janela),
        "janelas_sobrepostas": _janelas_sobrepostas(janelas),
        "linhas": linhas,
        "hash_fila": {
            "caminho": str(fila),
            "etapa": str(etapa) if etapa is not None else "cenario",
            "cenario": str(cenario) if cenario is not None else None,
            "n_linhas": len(linhas),
            "campos": list(CAMPOS_HASH_FILA),
            "sha256": hash_json([_projecao_fila(l) for l in linhas]),
        },
    }


def caminho_saida_coleta(saida, etapa, carimbo, base=None):
    """Resolve a saida do modo coleta e recusa qualquer caminho fora dele."""
    base = Path(base if base is not None else EVIDENCIAS_COLETA).resolve()
    if saida is None:
        return base / f"geracoes-oficiais-etapa{etapa}-{carimbo}.json"
    alvo = Path(saida)
    alvo = (alvo if alvo.is_absolute() else RAIZ / alvo).resolve()
    if "piloto" in [parte.lower() for parte in alvo.parts]:
        raise AuditoriaError("saida recusada: nunca gravar em evidencias/piloto/")
    try:
        alvo.relative_to(base)
    except ValueError:
        raise AuditoriaError(
            "saida recusada: o modo coleta grava apenas em "
            f"{base}") from None
    if alvo.suffix != ".json":
        raise AuditoriaError("saida recusada: use um arquivo .json")
    return alvo


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
CAMPOS_CHAVE_SEM_ID = ("created_at", "model", "provider_name", "provider",
                       "total_cost", "usage", "total_usage", "request_count",
                       "tokens", "tokens_total")
CAMPOS_NUMERICOS_CHAVE = ("total_cost", "usage", "total_usage",
                          "request_count", "tokens_total")


def chave_sem_id(linha):
    """Chave estavel para linha sem ``generation_id``.

    Usa ``id``/``request_id`` bruto quando existir; senao, a tupla canonica
    de todos os campos seguros, com numeros normalizados. Linhas sem esses
    identificadores e com a mesma tupla sao indistinguiveis: ao fundir
    sub-janelas, a repeticao e contada em ``duplicadas_sem_id`` em vez de
    desaparecer sem registro.
    """
    for campo in ("id", "request_id"):
        valor = linha.get(campo)
        if valor not in (None, ""):
            return "id:" + str(valor)
    dados = {}
    for campo in CAMPOS_CHAVE_SEM_ID:
        if campo not in linha:
            continue
        valor = linha.get(campo)
        if campo in CAMPOS_NUMERICOS_CHAVE:
            valor = _num(valor)
        elif campo == "tokens" and isinstance(valor, dict):
            valor = {c: _num(valor.get(c))
                     for c in ("prompt", "completion", "total")}
        dados[campo] = valor
    return "tupla:" + json.dumps(dados, sort_keys=True, ensure_ascii=False,
                                 separators=(",", ":"), default=str)


def _deduplicar(linhas):
    """Separa por ``generation_id`` (id deduplica) e devolve as anonimas."""
    vistas = {}
    sem_id = []
    for linha in linhas:
        gid = linha.get("generation_id")
        if not gid:
            sem_id.append(linha)
            continue
        if gid not in vistas:
            vistas[gid] = linha
    return list(vistas.values()), sem_id


def _fundir_sem_id(esquerda, direita):
    """Funde anonimas de duas sub-janelas contando repeticoes por chave.

    Dentro de uma mesma resposta as linhas sao preservadas (duas chamadas
    legitimas identicas continuam duas). Entre sub-janelas, a mesma chave e
    contada no maximo o numero de ocorrencias do lado que mais a tem, e a
    diferenca vai para ``duplicadas_sem_id``: nada e descartado em silencio.
    """
    perfil = {}
    for linha in esquerda:
        perfil.setdefault(chave_sem_id(linha), []).append(linha)
    perfil_direita = {}
    for linha in direita:
        perfil_direita.setdefault(chave_sem_id(linha), []).append(linha)
    saida, duplicadas = [], 0
    chaves = sorted(set(perfil) | set(perfil_direita))
    for chave in chaves:
        lado_esq = perfil.get(chave, [])
        lado_dir = perfil_direita.get(chave, [])
        if len(lado_dir) > len(lado_esq):
            saida.extend(lado_dir)
            duplicadas += len(lado_esq)
        else:
            saida.extend(lado_esq)
            duplicadas += len(lado_dir)
    return saida, duplicadas


def consultar_analytics(chave, inicio, fim, post=None, profundidade=0):
    """Lista generation_id/provider na janela; subdivide se ``truncated``.

    Devolve ``(linhas, paginas, sem_id, truncado_final, duplicadas_sem_id)``.
    """
    post = post or _post_json
    corpo = {
        "metrics": ["total_usage", "request_count", "tokens_total"],
        "dimensions": ["generation_id", "provider"],
        "time_range": {"start": inicio, "end": fim},
        "limit": 1000,
    }
    resposta = post("/analytics/query", corpo, chave)
    dados = resposta.get("data", resposta) or {}
    linhas = dados.get("data") or []
    meta = dados.get("metadata") or {}
    truncado = bool(meta.get("truncated"))
    if not truncado:
        linhas, sem_id = _deduplicar(linhas)
        return linhas, 1, sem_id, False, 0
    if profundidade >= MAX_PROFUNDIDADE:
        raise AuditoriaError("analytics truncado mesmo apos subdividir a janela")
    try:
        a, b = _parse_iso(inicio), _parse_iso(fim)
    except (AuditoriaError, ValueError):
        raise AuditoriaError("janela invalida para paginacao") from None
    total_segundos = int((b - a).total_seconds())
    if total_segundos < 2:
        raise AuditoriaError("janela de 1 s ainda truncada; reduza o limite por outro meio")
    meio = a + timedelta(seconds=max(1, total_segundos // 2))
    f_meio = _fmt_utc(meio)
    esquerda, pag_esq, sem_esq, _, dup_esq = consultar_analytics(
        chave, _fmt_utc(a), f_meio, post, profundidade + 1)
    direita, pag_dir, sem_dir, _, dup_dir = consultar_analytics(
        chave, f_meio, _fmt_utc(b), post, profundidade + 1)
    unicas, _ = _deduplicar(esquerda + direita)
    sem_id, dup_fusao = _fundir_sem_id(sem_esq, sem_dir)
    return (unicas, 1 + pag_esq + pag_dir, sem_id, False,
            dup_esq + dup_dir + dup_fusao)


def consultar_geracao(chave, geracao, get=None):
    get = get or _get_json
    resposta = get("/generation?id=" + urllib.parse.quote(str(geracao)), chave)
    dados = resposta.get("data", resposta) or {}
    if not isinstance(dados, dict):
        raise AuditoriaError("resposta de /generation sem objeto data")
    return {campo: dados.get(campo) for campo in CAMPOS_GERACAO}


# --------------------------------------------------------------------------- #
# Evidencia
# --------------------------------------------------------------------------- #
def montar_geracoes(linhas, detalhes, janelas):
    """Combina analytics + /generation e atribui cada geracao a uma run.

    ``linhas`` sao as linhas da analytics; ``detalhes`` mapeia generation_id
    para o dicionario de ``consultar_geracao`` (pode estar vazio).
    """
    saida = []
    for linha in sorted(linhas, key=lambda l: str(l.get("generation_id") or "")):
        gid = linha.get("generation_id")
        detalhe = detalhes.get(gid) or {}
        created_at = detalhe.get("created_at")
        run_id, metodo, ambiguo = atribuir_run(created_at, janelas)
        modelo = detalhe.get("model")
        rotulo = rotulo_do_modelo(modelo)
        if run_id and rotulo:
            janela = _janela_por_run(janelas, run_id)
            if janela.get("modelo") and rotulo != janela["modelo"]:
                ambiguo = True
                metodo = "janela_semiaberta_modelo_divergente"
        custo = _num(detalhe.get("total_cost"))
        origem = "generation"
        if custo is None:
            custo = _num(linha.get("total_usage"))
            origem = "analytics"
        tokens_prompt = _num(detalhe.get("tokens_prompt"))
        tokens_completion = _num(detalhe.get("tokens_completion"))
        tokens_total = _num(linha.get("tokens_total"))
        if tokens_total is None and tokens_prompt is not None and tokens_completion is not None:
            tokens_total = tokens_prompt + tokens_completion
        saida.append({
            "id": gid,
            "created_at": created_at,
            "model": modelo,
            "provider_name": detalhe.get("provider_name") or linha.get("provider"),
            "total_cost": custo,
            "usage": _num(detalhe.get("usage")),
            "tokens": {
                "prompt": tokens_prompt,
                "completion": tokens_completion,
                "total": tokens_total,
            },
            "run_id": run_id,
            "metodo_atribuicao": metodo,
            "ambiguo": bool(ambiguo),
            "origem_custo": origem,
        })
    return saida


def _par_do_run(janela):
    harness = HARNESS_NOME.get(janela.get("harness"), janela.get("harness") or "?")
    return f"{harness} x {janela.get('modelo') or '?'}"


def montar_evidencia(geracoes, janelas, usage_antes=None, usage_depois=None,
                     custo_9router=None, analytics=None):
    """Agrega as geracoes e produz o documento de evidencia (allowlist)."""
    soma = round(sum(g["total_cost"] for g in geracoes
                     if isinstance(g.get("total_cost"), (int, float))), 12)
    n_com_custo = sum(1 for g in geracoes
                      if isinstance(g.get("total_cost"), (int, float)))
    tokens_total = round(sum((g.get("tokens") or {}).get("total") or 0
                             for g in geracoes), 6)
    variacao = None
    if usage_antes is not None and usage_depois is not None:
        variacao = round(float(usage_depois) - float(usage_antes), 12)
    divergencia = (round(abs(soma - variacao), 12)
                   if variacao is not None else None)

    por_provider = {}
    custo_provider = Counter()
    n_provider = Counter()
    por_modelo = {}
    por_run = {}
    por_par = {}
    meta_runs = {j["run_id"]: j for j in janelas}
    for janela in janelas:
        par = _par_do_run(janela)
        por_par.setdefault(par, {"n": 0, "custo_total_usd": 0.0,
                                 "custo_modelo_usd": 0.0, "tokens_total": 0.0,
                                 "run_ids": []})
        por_par[par]["run_ids"].append(janela["run_id"])
    for g in geracoes:
        custo = g.get("total_cost") if isinstance(g.get("total_cost"), (int, float)) else 0.0
        tokens = (g.get("tokens") or {}).get("total") or 0
        provider = g.get("provider_name") or "ausente"
        n_provider[provider] += 1
        custo_provider[provider] += custo
        rotulo = rotulo_do_modelo(g.get("model")) or "fora_do_escopo"
        registro = por_modelo.setdefault(rotulo, {
            "n": 0, "custo_usd": 0.0, "tokens_total": 0.0, "modelos_observados": []})
        registro["n"] += 1
        registro["custo_usd"] += custo
        registro["tokens_total"] += tokens
        if g.get("model") and g["model"] not in registro["modelos_observados"]:
            registro["modelos_observados"].append(g["model"])
        if g.get("run_id"):
            run = por_run.setdefault(g["run_id"], {
                "n": 0, "custo_usd": 0.0, "tokens_total": 0.0, "ambiguas": 0})
            run["n"] += 1
            run["custo_usd"] += custo
            run["tokens_total"] += tokens
            if g.get("ambiguo"):
                run["ambiguas"] += 1
            janela = meta_runs.get(g["run_id"])
            if janela:
                par = _par_do_run(janela)
                por_par[par]["n"] += 1
                por_par[par]["custo_total_usd"] += custo
                por_par[par]["tokens_total"] += tokens
                if rotulo == janela.get("modelo"):
                    por_par[par]["custo_modelo_usd"] += custo
    for provider, n in n_provider.items():
        por_provider[provider] = {"n": n,
                                  "custo_usd": round(custo_provider[provider], 12)}
    for registro in por_modelo.values():
        registro["custo_usd"] = round(registro["custo_usd"], 12)
        registro["tokens_total"] = round(registro["tokens_total"], 6)
    for registro in por_run.values():
        registro["custo_usd"] = round(registro["custo_usd"], 12)
        registro["tokens_total"] = round(registro["tokens_total"], 6)
    for registro in por_par.values():
        registro["custo_total_usd"] = round(registro["custo_total_usd"], 12)
        registro["custo_modelo_usd"] = round(registro["custo_modelo_usd"], 12)
        registro["custo_deslocado_usd"] = round(
            registro["custo_total_usd"] - registro["custo_modelo_usd"], 12)
        registro["tokens_total"] = round(registro["tokens_total"], 6)
    soma_analytics = None
    if analytics and analytics.get("linhas"):
        soma_analytics = round(sum(_num(l.get("total_usage")) or 0
                                   for l in analytics["linhas"]), 12)
    return {
        "fonte": "OpenRouter: POST /api/v1/analytics/query + GET /api/v1/generation",
        "gerado_em_utc": _fmt_utc(datetime.now(timezone.utc)),
        "janela": {
            "inicio_utc": analytics.get("inicio") if analytics else None,
            "fim_utc": analytics.get("fim") if analytics else None,
        },
        "criterio": {
            "fonte_oficial": "total_cost/usage de GET /api/v1/generation",
            "divergencia_maxima_usd": DIVERGENCIA_MAXIMA_USD,
            "estimativa_9router": "limite superior; nao e criterio de falha",
        },
        "usage_chave": {
            "antes": usage_antes,
            "depois": usage_depois,
            "variacao_usd": variacao,
        },
        "analytics": {
            "paginas": (analytics or {}).get("paginas"),
            "linhas": len((analytics or {}).get("linhas") or []),
            "linhas_sem_generation_id": len((analytics or {}).get("sem_id") or []),
            "soma_total_usage_usd": soma_analytics,
            "truncated": False,
        },
        "runs": _runs_seguras(janelas),
        "totais": {
            "n_geracoes": len(geracoes),
            "n_com_custo": n_com_custo,
            "soma_total_cost_usd": soma,
            "soma_tokens_total": tokens_total,
            "variacao_chave_usd": variacao,
            "divergencia_vs_chave_usd": divergencia,
            "dentro_do_criterio": (divergencia is not None
                                   and divergencia <= DIVERGENCIA_MAXIMA_USD),
            "custo_9router_usd": custo_9router,
            "divergencia_9router_usd": (round(float(custo_9router) - soma, 12)
                                        if custo_9router is not None else None),
            "razao_9router_oficial": (round(float(custo_9router) / soma, 6)
                                      if custo_9router is not None and soma else None),
            "n_ambiguas": sum(1 for g in geracoes if g.get("ambiguo")),
            "n_nao_atribuidas": sum(1 for g in geracoes if not g.get("run_id")),
        },
        "por_provider": dict(sorted(por_provider.items())),
        "por_modelo": dict(sorted(por_modelo.items())),
        "por_run": dict(sorted(por_run.items())),
        "por_par": dict(sorted(por_par.items())),
        "geracoes": geracoes,
    }


def _runs_seguras(janelas):
    """Copia apenas os campos de janela usados na atribuicao."""
    return [{campo: janela.get(campo)
             for campo in ("run_id", "inicio_utc", "fim_utc", "harness", "modelo")}
            for janela in janelas]


def _custo_9router_do_resumo(base):
    for caminho in sorted(Path(base).glob("resumo-piloto-*.json"), reverse=True):
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        valor = _num(dados.get("custo_piloto_nesta_invocacao_usd"))
        if valor is not None:
            return valor, str(caminho)
    return None, None


# --------------------------------------------------------------------------- #
# Evidencia do modo coleta (conciliacao por run)
# --------------------------------------------------------------------------- #
def _soma_custos(geracoes):
    return round(sum(g["total_cost"] for g in geracoes
                     if isinstance(g.get("total_cost"), (int, float))), 12)


def linha_analytics(linha, geracoes_por_id):
    """Linha canonica da analytics para a evidencia (allowlist, numeros float).

    So campos seguros e necessarios para recompor os totais: identificador,
    data/modelo/provedor, custo/usage e tokens. Nada de header, chave ou body.
    """
    gid = linha.get("generation_id") or None
    detalhe = geracoes_por_id.get(gid) or {}
    total_usage = _num(linha.get("total_usage"))
    tokens = detalhe.get("tokens") or {}
    total_tokens = _num(tokens.get("total"))
    if total_tokens is None:
        total_tokens = _num(linha.get("tokens_total"))
    total_cost = _num(detalhe.get("total_cost"))
    return {
        "generation_id": gid,
        "created_at": detalhe.get("created_at"),
        "model": detalhe.get("model"),
        "provider_name": detalhe.get("provider_name") or linha.get("provider"),
        "total_cost": total_cost if total_cost is not None else total_usage,
        "usage": _num(detalhe.get("usage")),
        "total_usage": total_usage,
        "tokens": {
            "prompt": _num(tokens.get("prompt")),
            "completion": _num(tokens.get("completion")),
            "total": total_tokens,
        },
    }


def resumo_analytics(linhas):
    """Somas/counts recompostos a partir das linhas canonicas (nunca string)."""
    com_id = [l for l in linhas if l.get("generation_id")]
    sem_id = [l for l in linhas if not l.get("generation_id")]
    return {
        "n_linhas": len(linhas),
        "linhas_sem_generation_id": len(sem_id),
        "soma_total_usage_usd": round(sum(_num(l.get("total_usage")) or 0
                                          for l in com_id), 12),
        "soma_sem_generation_id_usd": round(sum(_num(l.get("total_usage")) or 0
                                                for l in sem_id), 12),
    }


def hash_do_resultado(evidencia):
    """SHA-256 dos campos derivados (runs, custo, fechamento, totais, resumo).

    Detecta edicao acidental dos campos derivados; nao e assinatura: quem
    recomputa o arquivo inteiro pode refazer o hash.
    """
    analytics = evidencia.get("analytics") or {}
    return hash_json({
        "runs": evidencia.get("runs"),
        "custo_por_run": evidencia.get("custo_por_run"),
        "fechamento": evidencia.get("fechamento"),
        "totais": evidencia.get("totais"),
        "analytics": {c: v for c, v in analytics.items() if c != "linhas"},
    })


def montar_evidencia_coleta(geracoes, carregado, analytics=None, usage_antes=None,
                            usage_depois=None, custo_9router=None, etapa=None,
                            janela_consulta=None):
    """Agrega a coleta por run; custo incompleto nunca vira custo da run."""
    custo_estrito = Counter()
    custo_ambiguo = Counter()
    n_estrito = Counter()
    n_ambiguo = Counter()
    tokens_estrito = Counter()
    custo_sem_atribuicao = 0.0
    custo_ambiguo_sem_run = 0.0
    n_sem_atribuicao = 0
    n_ambiguo_sem_run = 0
    n_sem_custo = 0
    falta_custo_estrito = Counter()
    for g in geracoes:
        custo = g.get("total_cost")
        tem_custo = isinstance(custo, (int, float)) and not isinstance(custo, bool)
        if not tem_custo:
            n_sem_custo += 1
            custo = 0.0
        run_id = g.get("run_id")
        tokens = (g.get("tokens") or {}).get("total") or 0
        if g.get("ambiguo"):
            n_ambiguo[run_id] += 1
            if run_id:
                custo_ambiguo[run_id] += custo
            else:
                custo_ambiguo_sem_run += custo
                n_ambiguo_sem_run += 1
            continue
        if not run_id:
            custo_sem_atribuicao += custo
            n_sem_atribuicao += 1
            continue
        n_estrito[run_id] += 1
        custo_estrito[run_id] += custo
        tokens_estrito[run_id] += tokens
        if not tem_custo:
            falta_custo_estrito[run_id] += 1

    por_id = {g.get("id"): g for g in geracoes if g.get("id")}
    linhas_analytics = []
    if analytics:
        linhas_analytics = [linha_analytics(l, por_id)
                            for l in analytics.get("linhas") or []]
        linhas_analytics += [linha_analytics(l, por_id)
                             for l in analytics.get("sem_id") or []]
    resumo = resumo_analytics(linhas_analytics)

    runs = []
    for run in carregado["runs"]:
        run_id = run["run_id"]
        completo = falta_custo_estrito[run_id] == 0
        tem_geracao = n_estrito[run_id] > 0
        custo_usd = None
        if tem_geracao and completo and n_ambiguo[run_id] == 0:
            custo_usd = round(custo_estrito[run_id], 12)
        runs.append({
            "run_id": run_id,
            "cenario": run.get("cenario"),
            "harness": run.get("harness"),
            "modelo": run.get("modelo"),
            "provider": run.get("provider"),
            "runtime_status": run.get("runtime_status"),
            "janela": run.get("janela"),
            "n_tentativas": run.get("n_tentativas"),
            "tentativas": run.get("tentativas"),
            "summary_sha256": run.get("summary_sha256"),
            "custo_9router_usd": run.get("custo_9router_usd"),
            "custo_usd": custo_usd,
            "custo_estrito_usd": round(custo_estrito[run_id], 12),
            "custo_ambiguo_usd": round(custo_ambiguo[run_id], 12),
            "n_geracoes": n_estrito[run_id],
            "ambiguas": n_ambiguo[run_id],
            "tokens_total": round(tokens_estrito[run_id], 6),
            "custo_incompleto": not completo,
        })

    soma_por_run = round(sum(custo_estrito.values()), 12)
    ambiguas = round(sum(custo_ambiguo.values()) + custo_ambiguo_sem_run, 12)
    linhas_sem_id = resumo["linhas_sem_generation_id"]
    custo_sem_id = resumo["soma_sem_generation_id_usd"]
    nao_atribuidas = round(custo_sem_atribuicao + custo_sem_id, 12)
    total = round(_soma_custos(geracoes) + custo_sem_id, 12)
    componentes = round(soma_por_run + ambiguas + nao_atribuidas, 12)
    diferenca = round(total - componentes, 12)

    por_provider, por_modelo = {}, {}
    for g in geracoes:
        custo = g.get("total_cost") if isinstance(g.get("total_cost"), (int, float)) else 0.0
        provider = g.get("provider_name") or "ausente"
        registro = por_provider.setdefault(provider, {"n": 0, "custo_usd": 0.0})
        registro["n"] += 1
        registro["custo_usd"] += custo
        rotulo = rotulo_do_modelo(g.get("model")) or "fora_do_escopo"
        modelo = por_modelo.setdefault(rotulo, {
            "n": 0, "custo_usd": 0.0, "n_ambiguas": 0, "modelos_observados": []})
        modelo["n"] += 1
        modelo["custo_usd"] += custo
        if g.get("ambiguo"):
            modelo["n_ambiguas"] += 1
        if g.get("model") and g["model"] not in modelo["modelos_observados"]:
            modelo["modelos_observados"].append(g["model"])
    for registro in list(por_provider.values()) + list(por_modelo.values()):
        registro["custo_usd"] = round(registro["custo_usd"], 12)

    if custo_9router is None:
        custos_9router = [r["custo_9router_usd"] for r in runs
                          if r.get("custo_9router_usd") is not None]
        custo_9router = round(sum(custos_9router), 12) if custos_9router else None

    duplicadas_sem_id = (analytics or {}).get("duplicadas_sem_id")
    if not isinstance(duplicadas_sem_id, int) or isinstance(duplicadas_sem_id, bool):
        duplicadas_sem_id = 0
    analytics_limpo = {
        "paginas": (analytics or {}).get("paginas"),
        "truncated": False,
        **resumo,
        "duplicadas_sem_id": duplicadas_sem_id,
        "linhas": linhas_analytics,
    }

    evidencia = {
        "fonte": ("OpenRouter: POST /api/v1/analytics/query + "
                  "GET /api/v1/generation (modo coleta)"),
        "modo": "coleta",
        "etapa": etapa,
        "gerado_em_utc": _fmt_utc(datetime.now(timezone.utc)),
        "janela_consulta": janela_consulta,
        "criterio": {
            "fonte_oficial": "total_cost/usage de GET /api/v1/generation",
            "divergencia_maxima_usd": DIVERGENCIA_MAXIMA_USD,
            "estimativa_9router": "teto; nao e criterio de falha",
            "atribuicao": ("janelas [started_at_utc, finished_at_utc + margem_fim) "
                           "de summary.json e de todos os summary.attempt*.json"),
            "ambiguidade": ("run com geracao ambigua tem custo_usd null; o valor "
                            "estrito e o ambiguo ficam registrados a parte"),
            "run_sem_summary": ("ausente da atribuicao; as geracoes ficam nao "
                                "atribuidas"),
            "linha_sem_generation_id": ("custo da analytics entra como nao "
                                       "atribuido"),
            "hash": ESQUEMA_HASH,
        },
        "usage_chave": {
            "antes": usage_antes,
            "depois": usage_depois,
            "variacao_usd": (round(float(usage_depois) - float(usage_antes), 12)
                             if usage_antes is not None and usage_depois is not None
                             else None),
        },
        "analytics": analytics_limpo,
        "runs": runs,
        "runs_ausentes": carregado["runs_ausentes"],
        "runs_sem_janela": carregado["runs_sem_janela"],
        "janelas_sobrepostas": carregado["janelas_sobrepostas"],
        "totais": {
            "n_geracoes": len(geracoes) + linhas_sem_id,
            "n_sem_generation_id": linhas_sem_id,
            "n_atribuidas_estritas": sum(n_estrito.values()),
            "n_atribuidas_ambiguas": sum(n_ambiguo.values()),
            "n_nao_atribuidas": n_sem_atribuicao + linhas_sem_id,
            "n_ambiguas_sem_run": n_ambiguo_sem_run,
            "n_sem_custo": n_sem_custo,
            "soma_atribuidas_estritas_usd": soma_por_run,
            "soma_atribuidas_ambiguas_usd": ambiguas,
            "soma_nao_atribuidas_usd": nao_atribuidas,
            "soma_total_usd": total,
            "n_runs": len(runs),
            "n_runs_com_custo": sum(1 for r in runs if r["custo_usd"] is not None),
            "n_runs_ausentes": len(carregado["runs_ausentes"]),
            "n_runs_sem_janela": len(carregado["runs_sem_janela"]),
            "n_tentativas": sum(r.get("n_tentativas") or 0 for r in runs),
            "custo_9router_usd": custo_9router,
            "razao_9router_oficial": (round(float(custo_9router) / total, 6)
                                      if custo_9router is not None and total else None),
        },
        "fechamento": {
            "soma_por_run_usd": soma_por_run,
            "ambiguas_usd": ambiguas,
            "nao_atribuidas_usd": nao_atribuidas,
            "componentes_usd": componentes,
            "total_usd": total,
            "diferenca_usd": diferenca,
            "confere": abs(diferenca) <= 1e-9,
        },
        "custo_por_run": {r["run_id"]: r["custo_usd"] for r in runs},
        "por_provider": dict(sorted(por_provider.items())),
        "por_modelo": dict(sorted(por_modelo.items())),
        "hash_entradas": {
            "esquema": ESQUEMA_HASH,
            "runs_dir": carregado.get("runs_dir"),
            "fila": carregado["hash_fila"],
            "summaries": {r["run_id"]: r["arquivos"] for r in carregado["runs"]},
            "geracoes": {"n": len(geracoes), "sha256": hash_json(geracoes)},
            "analytics": {"n": len(linhas_analytics),
                          "sha256": hash_json(linhas_analytics)},
        },
        "geracoes": geracoes,
    }
    evidencia["hash_resultado"] = hash_do_resultado(evidencia)
    return evidencia


def _perto(a, b):
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= 1e-9
    return a == b


def _hash_fila_evidencia(fila):
    """Recomputa o hash da fila registrado na evidencia (mesma projecao)."""
    caminho = Path(fila.get("caminho") or "")
    campos = fila.get("campos") or []
    with caminho.open("r", encoding="utf-8", newline="") as f:
        brutas = list(csv.DictReader(f))
    linhas = [_projecao_fila(linha) for linha in brutas]
    if fila.get("cenario"):
        linhas = [l for l in linhas if l.get("cenario") == str(fila["cenario"])]
    elif fila.get("etapa") is not None:
        linhas = [l for l in linhas if l.get("etapa") == str(fila["etapa"])]
    return hash_json([{c: (l.get(c) or "") for c in campos} for l in linhas])


def conferir_evidencia_coleta(evidencia):
    """Revalida a evidencia de coleta como `analisar.verificar_entradas`.

    Confere os hashes de entrada (geracoes, summaries, analytics e fila,
    quando o arquivo existe), exige o resumo da analytics e o
    ``hash_resultado``, e recomputa custo por run, ``custo_por_run``,
    ``fechamento`` e ``totais``. Devolve ``(ok, motivo)``; nada e gravado se
    qualquer item divergir ou faltar. A evidencia pressupoe o repositorio com
    ``runs/``: arquivo ausente e rejeicao, nunca aviso.
    """
    if not isinstance(evidencia, dict) or evidencia.get("modo") != "coleta":
        return False, "evidencia nao e do modo coleta"
    entradas = evidencia.get("hash_entradas")
    if not isinstance(entradas, dict):
        return False, "hash_entradas ausente"
    brutas = evidencia.get("geracoes")
    if not isinstance(brutas, list):
        return False, "geracoes ausente"
    registrado = entradas.get("geracoes") or {}
    if registrado.get("n") != len(brutas) or \
            registrado.get("sha256") != hash_json(brutas):
        return False, "hash das geracoes diverge"
    geracoes = [g for g in brutas if isinstance(g, dict)]
    custo, falta, amb, n_run = {}, set(), Counter(), Counter()
    estrito = ambiguo = nao = total = 0.0
    n_nao = n_amb = n_amb_sem_run = n_sem_custo = 0
    for g in geracoes:
        valor = _num(g.get("total_cost"))
        if valor is None:
            n_sem_custo += 1
            valor = 0.0
        total += valor
        run_id = g.get("run_id")
        if g.get("ambiguo"):
            n_amb += 1
            ambiguo += valor
            if run_id:
                amb[run_id] += 1
                custo.setdefault(run_id, 0.0)
            else:
                n_amb_sem_run += 1
            continue
        if not run_id:
            n_nao += 1
            nao += valor
            continue
        estrito += valor
        n_run[run_id] += 1
        custo[run_id] = custo.get(run_id, 0.0) + valor
        if _num(g.get("total_cost")) is None:
            falta.add(run_id)
    analytics = evidencia.get("analytics") or {}
    linhas = analytics.get("linhas")
    if not isinstance(linhas, list):
        return False, ("analytics.linhas ausente (evidencia anterior ao formato "
                       "de coleta)")
    entradas = evidencia.get("hash_entradas") or {}
    resumo_registrado = resumo_analytics(linhas)
    hash_analytics = entradas.get("analytics") or {}
    if hash_analytics.get("n") != len(linhas) or \
            hash_analytics.get("sha256") != hash_json(linhas):
        return False, "hash da analytics diverge"
    for campo in ("n_linhas", "linhas_sem_generation_id",
                  "soma_total_usage_usd", "soma_sem_generation_id_usd"):
        if not _perto(analytics.get(campo), resumo_registrado[campo]):
            return False, f"analytics.{campo} difere do recalculado"
    sem_id = resumo_registrado["soma_sem_generation_id_usd"]
    n_sem_id = resumo_registrado["linhas_sem_generation_id"]
    nao += sem_id
    total += sem_id

    runs = [r for r in evidencia.get("runs") or [] if isinstance(r, dict)]
    summaries = entradas.get("summaries") or {}
    runs_dir = entradas.get("runs_dir")
    if summaries and not runs_dir:
        return False, ("runs_dir ausente na evidencia: sem o repositorio com "
                       "runs/ a evidencia nao pode ser conferida")
    for run in runs:
        run_id = run.get("run_id")
        hashes = summaries.get(run_id)
        if not isinstance(hashes, dict):
            return False, f"summary de {run_id} fora do hash"
        if run.get("summary_sha256") not in hashes.values():
            return False, f"hash do summary de {run_id} diverge"
        if "summary.json" not in hashes:
            return False, f"summaries de {run_id} sem summary.json"
        base = Path(runs_dir) / str(run_id)
        for nome, esperado in sorted(hashes.items()):
            caminho_resumo = base / nome
            if not caminho_resumo.exists():
                return False, f"{run_id}/{nome} ausente no disco"
            try:
                conteudo = json.loads(caminho_resumo.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return False, f"{run_id}/{nome} ilegivel"
            if not isinstance(conteudo, dict) or hash_json(conteudo) != esperado:
                return False, f"hash de {run_id}/{nome} diverge"
            if nome == "summary.json" and esperado != run.get("summary_sha256"):
                return False, f"hash de {run_id}/summary.json difere do summary_sha256"
    fila = entradas.get("fila")
    if not isinstance(fila, dict) or not fila.get("caminho") \
            or not fila.get("sha256"):
        return False, ("hash_entradas.fila ausente: a evidencia precisa "
                       "registrar caminho e hash da fila")
    caminho_fila = str(fila.get("caminho"))
    if not Path(caminho_fila).exists():
        return False, "fila registrada ausente no disco"
    try:
        if _hash_fila_evidencia(fila) != fila.get("sha256"):
            return False, "hash da fila diverge"
    except OSError:
        return False, "fila registrada ilegivel"
    ids = [r.get("run_id") for r in runs]
    recalculado = {}
    for run_id in set(custo) | set(ids):
        if run_id is None:
            continue
        completo = (n_run[run_id] > 0 and run_id not in falta
                    and amb[run_id] == 0)
        recalculado[run_id] = (round(custo.get(run_id, 0.0), 12)
                               if completo else None)
    for run in runs:
        run_id = run.get("run_id")
        if not _perto(run.get("custo_usd"), recalculado.get(run_id)):
            return False, f"custo_usd de {run_id} difere do recalculado"
    por_run = evidencia.get("custo_por_run")
    if not isinstance(por_run, dict):
        return False, "custo_por_run ausente"
    for run_id, valor in por_run.items():
        if not _perto(valor, recalculado.get(run_id)):
            return False, f"custo_por_run[{run_id}] difere do recalculado"
    for run_id in recalculado:
        if run_id not in por_run:
            return False, f"custo_por_run sem a run {run_id}"

    estrito, ambiguo = round(estrito, 12), round(ambiguo, 12)
    nao, total = round(nao, 12), round(total, 12)
    componentes = round(estrito + ambiguo + nao, 12)
    if abs(componentes - total) > 1e-9:
        return False, "estrito + ambiguo + nao atribuido difere do total"
    fechamento = evidencia.get("fechamento") or {}
    if fechamento.get("confere") is not True:
        return False, "fechamento nao confere"
    for campo, esperado in (("soma_por_run_usd", estrito),
                            ("ambiguas_usd", ambiguo),
                            ("nao_atribuidas_usd", nao),
                            ("componentes_usd", componentes),
                            ("total_usd", total),
                            ("diferenca_usd", round(total - componentes, 12))):
        if not _perto(fechamento.get(campo), esperado):
            return False, f"fechamento.{campo} difere do recalculado"
    totais = evidencia.get("totais") or {}
    for campo, esperado in (("n_geracoes", len(geracoes) + n_sem_id),
                            ("n_sem_generation_id", n_sem_id),
                            ("n_atribuidas_estritas", sum(n_run.values())),
                            ("n_atribuidas_ambiguas", n_amb),
                            ("n_nao_atribuidas", n_nao + n_sem_id),
                            ("n_ambiguas_sem_run", n_amb_sem_run),
                            ("n_sem_custo", n_sem_custo),
                            ("soma_atribuidas_estritas_usd", estrito),
                            ("soma_atribuidas_ambiguas_usd", ambiguo),
                            ("soma_nao_atribuidas_usd", nao),
                            ("soma_total_usd", total)):
        if campo in totais and not _perto(totais.get(campo), esperado):
            return False, f"totais.{campo} difere do recalculado"
    if evidencia.get("hash_resultado") != hash_do_resultado(evidencia):
        return False, "hash_resultado diverge do recalculado"
    return True, "ok"


def gravar_evidencia_coleta(evidencia, destino):
    """Grava a evidencia so se o fechamento conferir; nunca em `piloto/`."""
    destino = Path(destino)
    if "piloto" in [parte.lower() for parte in destino.resolve().parts]:
        return False, "saida recusada: nunca gravar em evidencias/piloto/"
    if destino.suffix != ".json":
        return False, "saida recusada: use um arquivo .json"
    ok, motivo = conferir_evidencia_coleta(evidencia)
    if not ok:
        return False, motivo
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(evidencia, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    return True, "ok"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _parser():
    p = argparse.ArgumentParser(
        description="Auditoria oficial de custo/provedor (somente leitura, sem inferencia).")
    p.add_argument("--inicio", default=None,
                   help="inicio UTC, ex. 2026-11-18T00:20:32Z (obrigatorio sem --runs-dir)")
    p.add_argument("--fim", default=None,
                   help="fim UTC, ex. 2026-11-18T00:25:51Z (obrigatorio sem --runs-dir)")
    p.add_argument("--usage-antes", type=float, default=None,
                   help="usage da chave antes da janela (se disponivel)")
    p.add_argument("--usage-depois", type=float, default=None,
                   help="usage da chave depois da janela (se disponivel)")
    p.add_argument("--custo-9router", type=float, default=None,
                   help="estimativa do 9router; padrao: resumo-piloto mais recente "
                        "(modo coleta: soma dos custos das runs)")
    p.add_argument("--resumo-dir", default=str(EVIDENCIAS_PILOTO),
                   help="diretorio com PILOTO-*/resumo.json")
    p.add_argument("--runs-dir", default=None,
                   help="modo coleta: diretorio com <run_id>/summary.json")
    p.add_argument("--etapa", type=int, choices=ETAPAS, default=None,
                   help="etapa da fila antiga (1-6), junto com --runs-dir")
    p.add_argument("--cenario", choices=("site", "jogo", "app"), default=None,
                   help="cenario da fila do plano, junto com --runs-dir")
    p.add_argument("--fila", default=None,
                   help="fila reproduzivel usada para as runs")
    p.add_argument("--margem-fim", type=float, default=MARGEM_FIM_PADRAO,
                   help="segundos somados a finished_at_utc (padrao 5)")
    p.add_argument("--saida", default=None,
                   help="arquivo de evidencia; no modo coleta, apenas em "
                        "protocolo/evidencias/coleta/")
    p.add_argument("--espera", type=float, default=0.05,
                   help="intervalo entre GET /generation (segundos)")
    p.add_argument("--sem-generation", action="store_true",
                   help="nao consulta /generation; usa apenas a analytics")
    return p


def _principal_coleta(args, destino):
    """Coleta por etapa: janelas das runs + analytics + custo oficial por run."""
    try:
        carregado = carregar_janelas_runs(
            args.runs_dir, args.etapa, args.fila, args.margem_fim,
            cenario=args.cenario)
    except (OSError, AuditoriaError) as e:
        print(f"[auditoria] janelas nao carregadas: {e}", file=sys.stderr)
        return 1
    if not carregado["janelas"]:
        print("[auditoria] nenhuma janela valida na etapa; evidencia nao gravada",
              file=sys.stderr)
        return 1
    try:
        inicio = _parse_iso(args.inicio) if args.inicio else min(
            _parse_iso(j["inicio_utc"]) for j in carregado["janelas"])
        fim = _parse_iso(args.fim) if args.fim else max(
            _parse_iso(j["fim_utc"]) for j in carregado["janelas"])
    except (AuditoriaError, ValueError) as e:
        print(f"[auditoria] janela de consulta invalida: {e}", file=sys.stderr)
        return 1
    janela_consulta = {
        "inicio_utc": _fmt_utc(inicio),
        "fim_utc": _fmt_utc(fim),
        "origem": "argumentos" if (args.inicio or args.fim) else "runs",
        "margem_fim_seconds": args.margem_fim,
    }
    management = _ler_chave(CHAVE_MANAGEMENT)
    if not management:
        print("[auditoria] management key ausente; nada foi consultado", file=sys.stderr)
        return 2
    try:
        linhas, paginas, sem_id, _, duplicadas_sem_id = consultar_analytics(
            management, janela_consulta["inicio_utc"], janela_consulta["fim_utc"])
    except AuditoriaError as e:
        print(f"[auditoria] analytics falhou: {e}", file=sys.stderr)
        return 1
    if not linhas:
        print("[auditoria] analytics retornou zero geracoes; evidencia nao gravada",
              file=sys.stderr)
        return 1
    detalhes, falhas, inferencia = {}, 0, None
    if not args.sem_generation:
        for i, linha in enumerate(linhas):
            if args.espera > 0 and i:
                time.sleep(args.espera)
            gid = linha.get("generation_id")
            try:
                detalhes[gid] = consultar_geracao(management, gid)
                continue
            except AuditoriaError:
                if inferencia is None:
                    inferencia = _ler_chave(CHAVE_INFERENCIA)
                if inferencia:
                    try:
                        detalhes[gid] = consultar_geracao(inferencia, gid)
                        continue
                    except AuditoriaError:
                        pass
            falhas += 1
    geracoes = montar_geracoes(linhas, detalhes, carregado["janelas"])
    evidencia = montar_evidencia_coleta(
        geracoes, carregado,
        analytics={"paginas": paginas, "linhas": linhas, "sem_id": sem_id,
                   "duplicadas_sem_id": duplicadas_sem_id},
        usage_antes=args.usage_antes, usage_depois=args.usage_depois,
        custo_9router=args.custo_9router,
        etapa=args.etapa if args.etapa is not None else args.cenario,
        janela_consulta=janela_consulta)
    gravou, motivo = gravar_evidencia_coleta(evidencia, destino)
    if not gravou:
        print(f"[auditoria] evidencia NAO gravada: {motivo}", file=sys.stderr)
        return 1
    totais = evidencia["totais"]
    print(f"[auditoria] etapa/cenario {args.etapa if args.etapa is not None else args.cenario}: "
          f"{totais['n_geracoes']} geracoes; "
          f"{len(evidencia['runs'])} run(s); {totais['n_tentativas']} tentativa(s)")
    print(f"[auditoria] oficial: US$ {totais['soma_total_usd']:.9f}; "
          f"por run: US$ {evidencia['fechamento']['soma_por_run_usd']:.9f}; "
          f"ambiguas: US$ {evidencia['fechamento']['ambiguas_usd']:.9f}; "
          f"nao atribuidas: US$ {evidencia['fechamento']['nao_atribuidas_usd']:.9f}")
    print("[auditoria] fechamento: " + ("confere" if evidencia["fechamento"]["confere"]
                                        else "DIVERGE"))
    if evidencia["runs_ausentes"]:
        print("[auditoria] runs ausentes: " + ", ".join(evidencia["runs_ausentes"]),
              file=sys.stderr)
    if evidencia["runs_sem_janela"]:
        print("[auditoria] runs sem janela: " + ", ".join(evidencia["runs_sem_janela"]),
              file=sys.stderr)
    if evidencia["janelas_sobrepostas"]:
        print(f"[auditoria] {len(evidencia['janelas_sobrepostas'])} janela(s) "
              "sobreposta(s)", file=sys.stderr)
    if falhas:
        print(f"[auditoria] {falhas} geracao(oes) sem /generation; custo veio da analytics",
              file=sys.stderr)
    print(f"[auditoria] evidencia: {destino}")
    return 0


def principal(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    if args.runs_dir:
        if args.etapa is None and args.cenario is None:
            parser.error("--etapa ou --cenario e obrigatorio com --runs-dir")
        if args.fila is None:
            if args.cenario:
                args.fila = str(RAIZ / "dados" / f"fila-{args.cenario}.csv")
            else:
                args.fila = str(FILA_PADRAO)
        carimbo = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        rotulo = args.etapa if args.etapa is not None else args.cenario
        try:
            destino = caminho_saida_coleta(args.saida, rotulo, carimbo)
        except AuditoriaError as e:
            print(f"[auditoria] {e}", file=sys.stderr)
            return 2
        return _principal_coleta(args, destino)
    if not args.inicio or not args.fim:
        parser.error("--inicio e --fim sao obrigatorios sem --runs-dir")
    return _principal_piloto(args)


def _principal_piloto(args):
    management = _ler_chave(CHAVE_MANAGEMENT)
    if not management:
        print("[auditoria] management key ausente; nada foi consultado", file=sys.stderr)
        return 2
    try:
        linhas, paginas, sem_id, _, _ = consultar_analytics(
            management, args.inicio, args.fim)
    except AuditoriaError as e:
        print(f"[auditoria] analytics falhou: {e}", file=sys.stderr)
        return 1
    if not linhas:
        print("[auditoria] analytics retornou zero geracoes; evidencia nao gravada",
              file=sys.stderr)
        return 1
    detalhes = {}
    falhas = 0
    inferencia = None
    if not args.sem_generation:
        for i, linha in enumerate(linhas):
            if args.espera > 0 and i:
                time.sleep(args.espera)
            gid = linha.get("generation_id")
            try:
                detalhes[gid] = consultar_geracao(management, gid)
                continue
            except AuditoriaError:
                if inferencia is None:
                    inferencia = _ler_chave(CHAVE_INFERENCIA)
                if inferencia:
                    try:
                        detalhes[gid] = consultar_geracao(inferencia, gid)
                        continue
                    except AuditoriaError:
                        pass
            falhas += 1
    janelas = carregar_janelas(args.resumo_dir)
    if not janelas:
        print("[auditoria] nenhum resumo.json com inicio/fim; atribuicao impossivel",
              file=sys.stderr)
        return 1
    custo_9router = args.custo_9router
    if custo_9router is None:
        custo_9router, _ = _custo_9router_do_resumo(args.resumo_dir)
    geracoes = montar_geracoes(linhas, detalhes, janelas)
    evidencia = montar_evidencia(
        geracoes, janelas,
        usage_antes=args.usage_antes, usage_depois=args.usage_depois,
        custo_9router=custo_9router,
        analytics={"inicio": args.inicio, "fim": args.fim, "paginas": paginas,
                   "linhas": linhas, "sem_id": sem_id})
    carimbo = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    saida = Path(args.saida) if args.saida else (
        Path(args.resumo_dir) / f"geracoes-oficiais-{carimbo}.json")
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(evidencia, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")

    totais = evidencia["totais"]
    print(f"[auditoria] analytics: {totais['n_geracoes']} geracoes; "
          f"{paginas} pagina(s); {len(sem_id)} linha(s) sem generation_id")
    print(f"[auditoria] oficial: US$ {totais['soma_total_cost_usd']:.9f}")
    if totais["variacao_chave_usd"] is None:
        print("[auditoria] variacao da chave: null (nao informada)")
    else:
        print(f"[auditoria] chave: US$ {totais['variacao_chave_usd']:.9f}; "
              f"divergencia US$ {totais['divergencia_vs_chave_usd']:.12f}")
    if custo_9router is not None:
        print(f"[auditoria] 9router: US$ {custo_9router:.6f} "
              f"({totais['razao_9router_oficial']:.3f}x o oficial; limite superior)")
    print("[auditoria] providers: " + ", ".join(
        f"{k}={v['n']}" for k, v in evidencia["por_provider"].items()))
    print("[auditoria] modelos: " + ", ".join(
        f"{k}={v['n']}" for k, v in evidencia["por_modelo"].items()))
    print(f"[auditoria] atribuidas: {totais['n_geracoes'] - totais['n_nao_atribuidas']}; "
          f"ambiguas: {totais['n_ambiguas']}; nao atribuidas: {totais['n_nao_atribuidas']}")
    if falhas:
        print(f"[auditoria] {falhas} geracao(oes) sem /generation; custo veio da analytics",
              file=sys.stderr)
    print(f"[auditoria] evidencia: {saida}")
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
