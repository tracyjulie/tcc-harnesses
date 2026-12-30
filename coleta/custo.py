"""Atribuicao do custo oficial do OpenRouter, tokens e provedor efetivo.

O unico caminho de custo da coleta e o ``gen_id`` capturado pelo hook do
9router na resposta das chamadas ``/v1/chat/completions``, ``/v1/messages`` e
``/v1/responses``. Esse identificador e resolvido em ``GET /generation``, de
onde vem o ``total_cost`` e os tokens oficiais. A consulta e repetida por ate
60 s porque o ``/generation`` pode nao estar disponivel no instante seguinte a
resposta. Sem ``gen_id`` nao ha custo: ``custo_usd`` fica nulo e a rodada para,
nunca com zero e nunca por uma fonte alternativa.

As funcoes de analytics permanecem no modulo apenas para testes legados e nao
sao chamadas pelo fluxo de coleta.

A tabela ``usageHistory`` do 9router e apenas estimativa e reserva de tokens:
o ``cost`` dela fica em ``custo_estimado_usd`` e nunca entra em ``custo_usd``.
O ``id`` sequencial dessa tabela nao e ``generation_id`` e nunca e usado em
``/generation``. Com qualquer geracao sem custo oficial, o custo e ``null`` com
motivo declarado, nunca zero.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

BASE_API_PADRAO = "https://openrouter.ai/api/v1"
MARGEM_FIM_S = 5.0
REPETICOES_CAPTURA_CUSTO = 3
INTERVALO_CAPTURA_CUSTO_S = 10.0
CAMPOS_GERACAO = ("id", "created_at", "model", "provider_name", "total_cost",
                  "tokens_prompt", "tokens_completion", "usage")
FRAGMENTOS_MODELO = {
    "gpt-6-luna": "luna",
    "claude-haiku-5-5": "haiku",
    "deepseek-v4.1-flash": "deepseek",
}
MODELOS_EQUIVALENTES = {
    "gpt-6-luna": "openai/gpt-6-luna",
    "claude-haiku-5-5": "anthropic/claude-haiku-5.5",
    "deepseek-v4.1-flash": "deepseek/deepseek-v4.1-flash",
}
VARIAVEL_BANCO_ROUTER = "TCC_LOGS_ROUTER"
VARIAVEL_GENIDS_ROUTER = "TCC_GENIDS_ROUTER"
GENIDS_ARQUIVO_PADRAO = (Path.home() / ".9router" / "observabilidade"
                         / "genids.jsonl")
PADRAO_GEN_ID = re.compile(r"^gen-[A-Za-z0-9-]+$")
ENDPOINTS_GEN_ID = ("v1/chat/completions", "v1/messages", "v1/responses")
RETENTATIVAS_GERACAO_DIRETA = 13
INTERVALO_GERACAO_DIRETA_S = 5.0


class ErroCusto(Exception):
    """Falha de leitura do custo. Nunca vira zero."""


def _parse_utc(valor):
    if not valor:
        raise ErroCusto("instante ausente")
    texto = str(valor)
    for formato in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(texto, formato).replace(
                tzinfo=timezone.utc)
        except ValueError:
            continue
    raise ErroCusto(f"instante invalido: {valor!r}")


def _fmt_utc(momento):
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _num(valor):
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip().replace("US$", "").replace("$", "").strip()
    if not texto:
        return None
    if "," in texto and "." in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif "," in texto:
        texto = texto.replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return None


def _inteiro(valor):
    numero = _num(valor)
    return int(numero) if numero is not None else None


def _requisicao(metodo, url, chave, corpo=None, timeout=60):
    dados = None
    cabecalhos = {
        "Authorization": "Bearer " + chave,
        "User-Agent": "tcc-harnesses-coleta",
        "Accept": "application/json",
    }
    if corpo is not None:
        dados = json.dumps(corpo).encode("utf-8")
        cabecalhos["Content-Type"] = "application/json"
    requisicao = urllib.request.Request(url, data=dados, headers=cabecalhos,
                                        method=metodo)
    try:
        with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
            return json.loads(resposta.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ErroCusto(f"HTTP {e.code} em {url.split('/api/')[-1]}") from None
    except (urllib.error.URLError, OSError) as e:
        raise ErroCusto(f"falha de rede: {type(e).__name__}") from None
    except json.JSONDecodeError:
        raise ErroCusto("resposta nao e JSON") from None


def _post_padrao(caminho, corpo, chave, base_url):
    return _requisicao("POST", base_url + caminho, chave, corpo=corpo)


def _get_padrao(caminho, chave, base_url):
    return _requisicao("GET", base_url + caminho, chave)


def consultar_analytics(inicio_utc, fim_utc, chave, base_url=BASE_API_PADRAO,
                        post=None):
    """Legado: nao e chamada pelo fluxo de coleta de custo."""
    post = post or (lambda caminho, corpo, chave:
                    _post_padrao(caminho, corpo, chave, base_url))
    corpo = {
        "metrics": ["total_usage"],
        "dimensions": ["generation_id", "provider"],
        "time_range": {"start": inicio_utc, "end": fim_utc},
        "limit": 1000,
    }
    resposta = post("/analytics/query", corpo, chave)
    dados = resposta.get("data", resposta) or {}
    linhas = dados.get("data") or []
    meta = dados.get("metadata") or {}
    if not isinstance(linhas, list):
        raise ErroCusto("analytics sem lista de linhas")
    unicas = {}
    for linha in linhas:
        if not isinstance(linha, dict):
            continue
        gid = linha.get("generation_id")
        if gid and gid not in unicas:
            unicas[gid] = linha
    return list(unicas.values()), bool(meta.get("truncated"))


def consultar_geracao(geracao, chave, base_url=BASE_API_PADRAO, get=None):
    get = get or (lambda caminho, chave:
                  _get_padrao(caminho, chave, base_url))
    resposta = get("/generation?id=" + urllib.parse.quote(str(geracao)), chave)
    dados = resposta.get("data", resposta) or {}
    if not isinstance(dados, dict):
        raise ErroCusto("resposta de /generation sem objeto data")
    return {campo: dados.get(campo) for campo in CAMPOS_GERACAO}


def _fragmento_modelo(modelo_id):
    return FRAGMENTOS_MODELO.get(modelo_id)


def caminho_banco_router():
    """Banco de instrumentacao do 9router, conforme a variavel de ambiente."""
    raiz = os.environ.get(VARIAVEL_BANCO_ROUTER)
    if raiz:
        return Path(raiz) / "data.sqlite"
    return Path.home() / ".9router" / "db" / "data.sqlite"


def modelos_equivalentes(modelo_id):
    """Nomes com que o 9router registra o modelo em ``usageHistory``.

    O pedido ao 9router usa ``openrouter/<org>/<slug>``, mas a tabela grava o
    modelo efetivo do provedor (``<org>/<slug>``). Os dois nomes sao aceitos.
    """
    base = MODELOS_EQUIVALENTES.get(modelo_id)
    if not base:
        return set()
    return {base, "openrouter/" + base}


def _abrir_banco_router(banco):
    uri = "file:" + urllib.parse.quote(
        Path(banco).resolve().as_posix(), safe="/:") + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=5)


def _ler_indice_usagehistory(inicio_utc, fim_utc, modelo_id,
                             margem=MARGEM_FIM_S):
    """Le ``usageHistory`` apenas como estimativa e reserva de tokens.

    Devolve ``(geracoes, disponivel)``. ``disponivel`` e falso quando o
    modelo nao tem equivalente, o banco nao existe ou a tabela nao pode ser
    lida; nesse caso nao ha estimativa nem reserva de tokens. O ``cost`` da
    tabela e apenas estimativa e nunca entra no custo oficial; o ``id``
    sequencial da tabela nao e ``generation_id`` do OpenRouter e nunca deve ser
    enviado a ``/generation``.
    """
    equivalentes = sorted(modelos_equivalentes(modelo_id))
    if not equivalentes:
        return [], False
    try:
        inicio = _parse_utc(inicio_utc)
        fim = _parse_utc(fim_utc) + timedelta(seconds=float(margem))
    except ErroCusto:
        return [], False
    banco = caminho_banco_router()
    try:
        if not banco.exists():
            return [], False
        inicio_texto = inicio.strftime("%Y-%m-%dT%H:%M:%S")
        fim_texto = fim.strftime("%Y-%m-%dT%H:%M:%S")
        marcadores = ",".join("?" for _ in equivalentes)
        con = _abrir_banco_router(banco)
        try:
            cur = con.cursor()
            colunas = {c[1] for c in cur.execute(
                "PRAGMA table_info(usageHistory)").fetchall()}
            coluna_id = "id" if "id" in colunas else "rowid"
            if "connectionId" in colunas:
                coluna_conexao = "connectionId"
            elif "connection_id" in colunas:
                coluna_conexao = "connection_id"
            else:
                coluna_conexao = "NULL"
            linhas = cur.execute(
                f"SELECT {coluna_id}, timestamp, provider, model, "
                "promptTokens, completionTokens, cost, tokens, "
                f"{coluna_conexao} "
                "FROM usageHistory "
                f"WHERE model IN ({marcadores}) "
                "AND substr(timestamp,1,19) >= ? "
                "AND substr(timestamp,1,19) <= ?",
                (*equivalentes, inicio_texto, fim_texto)).fetchall()
        finally:
            con.close()
    except (sqlite3.Error, OSError):
        return [], False
    geracoes = []
    for (uso_id, created_at, provider, model, ptok, ctok, cost,
         tokens, conexao) in linhas:
        if model not in equivalentes:
            continue
        try:
            momento = _parse_utc(created_at)
        except ErroCusto:
            continue
        if not inicio <= momento < fim:
            continue
        try:
            extra = json.loads(tokens) if tokens else {}
        except (json.JSONDecodeError, TypeError):
            extra = {}
        if not isinstance(extra, dict):
            extra = {}
        geracoes.append({
            "id": uso_id,
            "created_at": created_at,
            "model": model,
            "provider_name": provider,
            "connection_id": conexao,
            "total_cost": _num(cost),
            "tokens_prompt": _inteiro(ptok),
            "tokens_completion": _inteiro(ctok),
            "cached_tokens": _inteiro(extra.get("cached_tokens")),
            "reasoning_tokens": _inteiro(extra.get("reasoning_tokens")),
            "ambiguo": False,
            "metodo_atribuicao": "estimativa_usagehistory",
        })
    return geracoes, True


def geracoes_usagehistory(inicio_utc, fim_utc, modelo_id,
                          margem=MARGEM_FIM_S):
    """Estimativas da tabela ``usageHistory`` na janela, nunca custo oficial.

    O ``provider`` gravado pelo 9router e o transporte da requisicao, nao o
    provedor upstream. A janela e semiaberta ``[inicio, fim + margem)``. Falha
    de leitura devolve lista vazia; nunca levanta e nunca vira zero.
    """
    return _ler_indice_usagehistory(inicio_utc, fim_utc, modelo_id,
                                    margem=margem)[0]


def _soma_custo_tabela(geracoes):
    valores = [g["total_cost"] for g in geracoes
               if g.get("total_cost") is not None]
    return sum(valores) if valores else None


def _registro_estimativa(geracao):
    return {
        "id": geracao["id"],
        "created_at": geracao["created_at"],
        "model_usagehistory": geracao["model"],
        "provider_transporte": geracao["provider_name"],
        "connection_id": geracao.get("connection_id"),
        "custo_estimado_9router_usd": geracao["total_cost"],
        "tokens_prompt_usagehistory": geracao["tokens_prompt"],
        "tokens_completion_usagehistory": geracao["tokens_completion"],
        "metodo_atribuicao": "estimativa_usagehistory",
    }


def _registro_oficial(detalhe, geracao_id):
    return {
        "id": detalhe.get("id") or geracao_id,
        "generation_id": geracao_id,
        "created_at": detalhe.get("created_at"),
        "model": detalhe.get("model"),
        "provider_name": detalhe.get("provider_name"),
        "total_cost": _num(detalhe.get("total_cost")),
        "tokens_prompt": _inteiro(detalhe.get("tokens_prompt")),
        "tokens_completion": _inteiro(detalhe.get("tokens_completion")),
        "usage_openrouter": detalhe.get("usage"),
        "metodo_atribuicao": "oficial_por_geracao",
    }


def caminho_gen_ids():
    """Arquivo JSONL escrito pelo hook de resposta do 9router."""
    return Path(os.environ.get(VARIAVEL_GENIDS_ROUTER)
                or GENIDS_ARQUIVO_PADRAO)


def ler_gen_ids(inicio_utc, fim_utc, margem=MARGEM_FIM_S, caminho=None,
                excluir=()):
    """Le os ``gen_id`` capturados durante a rodada.

    O arquivo e escrito pelo hook do 9router e contem apenas ``timestamp``,
    ``endpoint`` e ``gen_id``. O filtro temporal e semiaberto e usa apenas o
    horario de captura para separar rodadas. Linhas invalidas, endpoints fora
    dos tres aceitos e identificadores fora do padrao ``gen-[A-Za-z0-9-]+``
    sao ignorados. Devolve a lista sem repeticao, na ordem do arquivo. Arquivo
    ausente devolve lista vazia: sem ``gen_id`` o custo fica nulo.
    """
    try:
        inicio = _parse_utc(inicio_utc)
        fim = _parse_utc(fim_utc) + timedelta(seconds=float(margem))
    except ErroCusto:
        return []
    ignorados = set(excluir or ())
    fonte = Path(caminho) if caminho else caminho_gen_ids()
    try:
        linhas = fonte.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, OSError):
        return []
    vistos = []
    unicos = set()
    for linha in linhas:
        if not linha.strip():
            continue
        try:
            registro = json.loads(linha)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(registro, dict):
            continue
        gen_id = registro.get("gen_id")
        if not isinstance(gen_id, str) or not PADRAO_GEN_ID.match(gen_id):
            continue
        if gen_id in ignorados or gen_id in unicos:
            continue
        endpoint = str(registro.get("endpoint") or "").strip().lstrip("/")
        if endpoint not in ENDPOINTS_GEN_ID:
            continue
        try:
            momento = _parse_utc(registro.get("timestamp"))
        except ErroCusto:
            continue
        if not inicio <= momento < fim:
            continue
        unicos.add(gen_id)
        vistos.append(gen_id)
    return vistos


def _geracoes_por_gen_id(gen_ids, chave, base_url, get, dormir,
                         tentativas=RETENTATIVAS_GERACAO_DIRETA,
                         intervalo=INTERVALO_GERACAO_DIRETA_S):
    """Resolve cada ``gen_id`` em ``/generation`` com retry curto.

    Devolve ``(oficiais, pendentes, erros)``. Um ``gen_id`` so sai da lista de
    pendentes quando ``total_cost`` vem preenchido; ``total_cost`` nulo e
    tratado como ainda nao disponivel. ``dormir`` e injetavel nos testes.
    """
    pendentes = list(dict.fromkeys(gen_ids))
    oficiais = []
    erros = {}
    for tentativa in range(max(1, int(tentativas))):
        for gen_id in list(pendentes):
            try:
                detalhe = consultar_geracao(
                    gen_id, chave, base_url=base_url, get=get)
            except ErroCusto as e:
                erros[gen_id] = str(e)
                continue
            registro = _registro_oficial(detalhe, gen_id)
            if registro["total_cost"] is None:
                erros[gen_id] = "total_cost ausente"
                continue
            oficiais.append(registro)
            pendentes.remove(gen_id)
            erros.pop(gen_id, None)
        if not pendentes:
            break
        if tentativa + 1 < max(1, int(tentativas)):
            dormir(intervalo)
    return oficiais, pendentes, erros


def _tokens_da_estimativa(geracoes):
    entradas = [g["tokens_prompt"] for g in geracoes
                if g.get("tokens_prompt") is not None]
    saidas = [g["tokens_completion"] for g in geracoes
              if g.get("tokens_completion") is not None]
    return (sum(entradas) if entradas else None,
            sum(saidas) if saidas else None)


def atribuir_por_usagehistory(run_id, inicio_utc, fim_utc, modelo_id, janela,
                              estimativa_9router=None,
                              margem=MARGEM_FIM_S):
    """Estimativa pela tabela ``usageHistory`` do 9router. NAO e oficial.

    Esta funcao existe como estimativa e reserva de tokens. Ela nunca consulta
    ``/generation``, nunca usa o ``id`` da tabela como ``generation_id`` e
    nunca devolve ``soma_custo_usd``: o ``cost`` da tabela vai para
    ``custo_estimado_usd``. Quando a tabela nao pode ser lida, aceita
    ``estimativa_9router`` como limite superior declarado. O chamador oficial e
    ``atribuir()``, que usa apenas o ``gen_id`` capturado pelo hook.
    """
    indice, disponivel = _ler_indice_usagehistory(
        inicio_utc, fim_utc, modelo_id, margem=margem)
    estimado = _soma_custo_tabela(indice)
    if estimado is None:
        estimado = _num(estimativa_9router)
    tokens_entrada, tokens_saida = _tokens_da_estimativa(indice)
    if not disponivel:
        motivo = ("tabela usageHistory do 9router indisponivel; "
                  "estimativa apenas, sem custo oficial")
    elif not indice:
        motivo = ("tabela usageHistory do 9router sem geracao na janela; "
                  "estimativa apenas, sem custo oficial")
    else:
        motivo = None
    return montar_custo(
        run_id, inicio_utc, fim_utc, "9router", "estimativa_usagehistory",
        [_registro_estimativa(g) for g in indice], None, estimado,
        tokens_entrada, tokens_saida, False, motivo, janela=janela)


def _analytics_com_retentativa(inicio_utc, fim_utc, management_key,
                               base_url, post, dormir):
    """Legado: nao e chamada pelo fluxo de coleta de custo.

    Repete o analytics enquanto a janela vier vazia.

    O OpenRouter pode levar alguns segundos para expor a geracao. Sao ate
    ``REPETICOES_CAPTURA_CUSTO`` consultas, com ``INTERVALO_CAPTURA_CUSTO_S``
    entre elas. ``dormir`` e injetavel para os testes nao esperarem.
    """
    dormir = dormir or time.sleep
    tentativas = 0
    while True:
        tentativas += 1
        linhas, truncado = consultar_analytics(
            inicio_utc, fim_utc, management_key, base_url=base_url, post=post)
        if linhas or truncado or tentativas >= REPETICOES_CAPTURA_CUSTO:
            return linhas, truncado, tentativas
        dormir(INTERVALO_CAPTURA_CUSTO_S)


def _provedor_observado(registros):
    provedores = {str(g["provider_name"]).strip() for g in registros
                  if g.get("provider_name")}
    if len(provedores) == 1:
        return next(iter(provedores))
    if len(provedores) > 1:
        return "multiplo"
    return None


def _ambiguo_por_provedor(observado, declarado):
    if not observado or not declarado:
        return False
    return str(observado).strip().lower() != str(declarado).strip().lower()


def _ambiguo_por_modelo(modelo, modelo_id):
    fragmento = _fragmento_modelo(modelo_id)
    if not fragmento or not modelo:
        return False
    return fragmento not in str(modelo).lower()


def montar_custo(run_id, inicio_utc, fim_utc, fonte, metodo, geracoes,
                 soma_custo_usd, custo_estimado_usd, tokens_entrada,
                 tokens_saida, ambiguo, motivo, provedor_observado=None,
                 provedor_divergente=False, janela=None):
    return {
        "run_id": run_id,
        "fonte": fonte,
        "metodo": metodo,
        "janela": janela or {
            "inicio_utc": inicio_utc,
            "fim_utc": fim_utc,
        },
        "geracoes": geracoes,
        "soma_custo_usd": soma_custo_usd,
        "custo_estimado_usd": custo_estimado_usd,
        "tokens_entrada": tokens_entrada,
        "tokens_saida": tokens_saida,
        "ambiguo": bool(ambiguo),
        "motivo": motivo,
        "provedor_observado": provedor_observado,
        "provedor_divergente": bool(provedor_divergente),
    }


def atribuir_por_geracoes(run_id, inicio_utc, fim_utc, geracoes,
                          provedor_declarado, modelo_id,
                          provedor_observado=None, custo_estimado_usd=None,
                          janela=None, motivo_vazio=None):
    """Soma geracoes atribuidas por ``gen_id`` e marca ambiguidade."""
    ambiguo = False
    motivos = []
    soma = 0.0
    tem_custo = False
    tokens_entrada = 0
    tokens_saida = 0
    tem_tokens = False
    normalizadas = []
    for geracao in geracoes:
        registro = {
            "id": geracao.get("id"),
            "created_at": geracao.get("created_at"),
            "model": geracao.get("model"),
            "provider_name": geracao.get("provider_name"),
            "total_cost": _num(geracao.get("total_cost")),
            "tokens_prompt": _inteiro(geracao.get("tokens_prompt")),
            "tokens_completion": _inteiro(geracao.get("tokens_completion")),
            "ambiguo": False,
            "metodo_atribuicao": "gen_id_capturado",
        }
        if not registro["created_at"]:
            registro["ambiguo"] = True
            ambiguo = True
            motivos.append("geracao sem created_at")
            registro["metodo_atribuicao"] = "created_at_ausente"
        if _ambiguo_por_modelo(registro["model"], modelo_id):
            registro["ambiguo"] = True
            ambiguo = True
            motivos.append("modelo divergente do protocolo")
        if _ambiguo_por_provedor(registro["provider_name"],
                                 provedor_declarado):
            registro["ambiguo"] = True
            ambiguo = True
            motivos.append("provedor divergente do declarado")
        normalizadas.append(registro)
        if registro["total_cost"] is None:
            ambiguo = True
            motivos.append("geracao sem custo oficial")
        else:
            soma += registro["total_cost"]
            tem_custo = True
        if registro["tokens_prompt"] is not None:
            tokens_entrada += registro["tokens_prompt"]
            tem_tokens = True
        if registro["tokens_completion"] is not None:
            tokens_saida += registro["tokens_completion"]
            tem_tokens = True
    provedores = sorted({str(g["provider_name"]).strip()
                         for g in normalizadas if g.get("provider_name")})
    divergentes_modelo = [g for g in normalizadas
                          if _ambiguo_por_modelo(g.get("model"), modelo_id)]
    if len(provedores) > 1:
        ambiguo = True
        motivos.append("mais de um provedor na rodada: "
                       + ", ".join(provedores))
    if divergentes_modelo:
        ambiguo = True
        vistos = sorted({str(g.get("model")) for g in divergentes_modelo
                         if g.get("model")})
        esperado = MODELOS_EQUIVALENTES.get(modelo_id) or modelo_id
        motivos.append("modelo divergente do protocolo: "
                       + ", ".join(vistos) + f" (esperado {esperado})")
    provedor_divergente = (any("provedor" in motivo for motivo in motivos)
                           or bool(divergentes_modelo))
    if not geracoes:
        return montar_custo(
            run_id, inicio_utc, fim_utc, "openrouter", "nao_coletado", [],
            None, custo_estimado_usd, None, None, False,
            motivo_vazio or "sem gen_id na rodada",
            provedor_observado=provedor_observado, janela=janela)
    if ambiguo:
        return montar_custo(
            run_id, inicio_utc, fim_utc, "openrouter", "nao_coletado",
            normalizadas, None, custo_estimado_usd,
            tokens_entrada if tem_tokens else None,
            tokens_saida if tem_tokens else None,
            True, "; ".join(sorted(set(motivos))),
            provedor_observado=provedor_observado,
            provedor_divergente=provedor_divergente,
            janela=janela)
    return montar_custo(
        run_id, inicio_utc, fim_utc, "openrouter",
        "oficial_por_geracao" if tem_custo else "nao_coletado",
        normalizadas, soma if tem_custo else None, custo_estimado_usd,
        tokens_entrada if tem_tokens else None,
        tokens_saida if tem_tokens else None, False,
        None if tem_custo else "geracao sem custo oficial",
        provedor_observado=provedor_observado,
        provedor_divergente=False, janela=janela)


def atribuir_por_gen_ids(run_id, inicio_utc, fim_utc, gen_ids,
                         provedor_declarado, modelo_id, management_key,
                         base_url=BASE_API_PADRAO, get=None, dormir=None,
                         margem=MARGEM_FIM_S, estimativa_9router=None,
                         tentativas=RETENTATIVAS_GERACAO_DIRETA,
                         intervalo=INTERVALO_GERACAO_DIRETA_S):
    """Custo oficial a partir dos ``gen_id`` capturados pelo hook.

    Consulta ``GET /generation`` com retry curto e exige ``total_cost``
    preenchido. Sem ``gen_id``, sem chave ou com qualquer identificador ainda
    sem custo oficial, devolve custo nulo com motivo; nunca usa analytics e
    nunca devolve zero.
    """
    inicio = _parse_utc(inicio_utc)
    fim = _parse_utc(fim_utc) + timedelta(seconds=float(margem))
    janela = {"inicio_utc": _fmt_utc(inicio), "fim_utc": _fmt_utc(fim),
              "margem_fim_s": float(margem)}
    estimativa = atribuir_por_usagehistory(
        run_id, inicio_utc, fim_utc, modelo_id, janela,
        estimativa_9router=estimativa_9router, margem=margem)
    estimado = estimativa.get("custo_estimado_usd")
    tokens_estimados = (estimativa.get("tokens_entrada"),
                        estimativa.get("tokens_saida"))
    if not management_key:
        return montar_custo(
            run_id, inicio_utc, fim_utc, "openrouter", "nao_coletado", [],
            None, estimado, *tokens_estimados, False,
            "chave de management do OpenRouter ausente; custo oficial nao "
            "consultado", janela=janela)
    if not gen_ids:
        return montar_custo(
            run_id, inicio_utc, fim_utc, "openrouter", "nao_coletado", [],
            None, estimado, *tokens_estimados, False,
            "gen_id nao capturado pelo hook do 9router na rodada; "
            "custo oficial indisponivel", janela=janela)
    dormir = dormir or time.sleep
    oficiais, pendentes, erros = _geracoes_por_gen_id(
        gen_ids, management_key, base_url, get, dormir,
        tentativas=tentativas, intervalo=intervalo)
    if pendentes:
        detalhe = "; ".join(f"{gid} ({erros.get(gid, 'sem detalhe')})"
                            for gid in pendentes)
        return montar_custo(
            run_id, inicio_utc, fim_utc, "openrouter", "nao_coletado",
            oficiais, None, estimado, *tokens_estimados, True,
            "gen_id sem custo oficial no OpenRouter apos "
            f"{int(tentativas)} tentativas: {detalhe}", janela=janela)
    return atribuir_por_geracoes(
        run_id, inicio_utc, fim_utc, oficiais, provedor_declarado, modelo_id,
        provedor_observado=_provedor_observado(oficiais),
        custo_estimado_usd=estimado, janela=janela)


def atribuir(run_id, inicio_utc, fim_utc, fonte, provedor_declarado,
             modelo_id, management_key=None, api_key=None,
             base_url=BASE_API_PADRAO, post=None, get=None,
             margem=MARGEM_FIM_S, estimativa_9router=None,
             consultar_detalhes=True, dormir=None, gen_ids=None,
             gen_ids_caminho=None, tentativas=RETENTATIVAS_GERACAO_DIRETA,
             intervalo=INTERVALO_GERACAO_DIRETA_S):
    """Atribui o custo oficial da rodada a partir do ``gen_id`` do hook.

    O caminho e unico: o hook do 9router captura o ``gen_id`` da resposta e a
    coleta consulta ``GET /generation`` com retry curto. Sem ``gen_id`` nao ha
    custo: ``soma_custo_usd`` fica nulo, o metodo fica ``nao_coletado`` e a
    rodada nao continua. ``post``, ``consultar_detalhes`` e as funcoes de
    analytics existem apenas por compatibilidade com testes legados e nao sao
    usados aqui. ``api_key`` nunca e necessaria para o custo oficial. A tabela
    do 9router permanece apenas como estimativa separada.
    """
    inicio = _parse_utc(inicio_utc)
    fim = _parse_utc(fim_utc) + timedelta(seconds=float(margem))
    janela = {"inicio_utc": _fmt_utc(inicio), "fim_utc": _fmt_utc(fim),
              "margem_fim_s": float(margem)}
    if fonte not in ("openrouter", "9router"):
        return montar_custo(
            run_id, inicio_utc, fim_utc, "indisponivel", "nao_coletado", [],
            None, None, None, None, False, f"fonte desconhecida: {fonte!r}",
            janela=janela)
    if gen_ids is None:
        gen_ids = ler_gen_ids(inicio_utc, fim_utc, margem=margem,
                              caminho=gen_ids_caminho)
    return atribuir_por_gen_ids(
        run_id, inicio_utc, fim_utc, gen_ids, provedor_declarado, modelo_id,
        management_key, base_url=base_url, get=get, dormir=dormir,
        margem=margem, estimativa_9router=estimativa_9router,
        tentativas=tentativas, intervalo=intervalo)


def aplicar_ao_summary(summary, custo):
    """Copia custo oficial e tokens para os campos 12 a 15.

    Somente ``soma_custo_usd`` entra em ``custo_usd``. O estimado do 9router
    fica em ``custo_estimado_usd`` e nunca e promovido a oficial.
    """
    resultado = dict(summary)
    soma = custo.get("soma_custo_usd")
    if soma is None:
        resultado["custo_usd"] = None
        resultado["metodo_custo"] = "nao_coletado"
    else:
        resultado["custo_usd"] = round(float(soma), 9)
        resultado["metodo_custo"] = "oficial_por_geracao"
    resultado["tokens_entrada"] = custo.get("tokens_entrada")
    resultado["tokens_saida"] = custo.get("tokens_saida")
    return resultado


def escrever(run_dir, dados):
    """Grava ``custo.json`` e o torna somente leitura."""
    caminho = Path(run_dir) / "custo.json"
    with caminho.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    try:
        caminho.chmod(0o444)
    except OSError:
        pass
    return caminho


def ler(run_dir):
    caminho = Path(run_dir) / "custo.json"
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroCusto(f"custo ausente: {caminho}") from None
    except (OSError, json.JSONDecodeError) as e:
        raise ErroCusto(f"custo ilegivel: {type(e).__name__}") from None


def sha256(caminho):
    digest = hashlib.sha256()
    with Path(caminho).open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            digest.update(bloco)
    return digest.hexdigest()
