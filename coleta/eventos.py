"""Normalizacao de eventos nativos dos tres harnesses.

Entrada: ``stdout.log`` bruto, uma linha por evento nativo. Saida:
``events.jsonl`` com um evento normalizado por linha e ``events-summary.json``
com as contagens secundarias. Linha invalida nao interrompe a rodada: e
contada em ``linhas_invalidas`` e o bruto permanece em ``stdout.log``.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

TIPOS = ("inicio", "tool_call", "file_change", "command_execution", "usage",
         "mensagem", "pedido_orientacao", "fim")

COMANDO_DE_TESTE = re.compile(
    r"(?i)(^|[^a-z0-9])(test|tests|vitest|jest|playwright|npm\s+test|"
    r"npm\s+run\s+test|pnpm\s+test|yarn\s+test)([^a-z0-9]|$)")
PERGUNTA = re.compile(
    r"(?i)(\?\s*$|poderia (me )?(confirmar|informar|esclarecer)|"
    r"preciso (de|da|do) (sua|tua|uma) (ajuda|confirmacao|orientacao)|"
    r"como (devo|posso) proceder)")
FERRAMENTA_ARQUIVO = {
    "write", "edit", "multiedit", "apply_patch", "patch", "create_file",
    "str_replace_editor", "write_file",
}
FERRAMENTA_COMANDO = {"bash", "shell", "exec", "run_command", "terminal"}


class ErroEventos(Exception):
    """Falha estrutural da normalizacao."""


def _agora():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _evento(seq, tipo, ferramenta=None, alvo=None, comando=None,
            resultado=None, detalhe=None, raw_linha=None, raw_sha256=None,
            ts_utc=None):
    if tipo not in TIPOS:
        raise ErroEventos(f"tipo nao previsto: {tipo!r}")
    return {
        "seq": seq,
        "ts_utc": ts_utc or _agora(),
        "tipo": tipo,
        "ferramenta": ferramenta,
        "alvo": alvo,
        "comando": comando,
        "resultado": resultado,
        "detalhe": detalhe,
        "raw_linha": raw_linha,
        "raw_sha256": raw_sha256,
    }


def _sha(linha):
    return hashlib.sha256(linha.encode("utf-8")).hexdigest()


def _texto(valor):
    if valor is None:
        return None
    if isinstance(valor, str):
        return valor
    try:
        return json.dumps(valor, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(valor)


def _resultado_de_status(status, exit_code=None, is_error=None):
    if is_error is True:
        return "falha"
    if isinstance(exit_code, int):
        return "sucesso" if exit_code == 0 else "falha"
    if isinstance(status, str):
        baixo = status.lower()
        if baixo in ("error", "failed", "failure", "erro", "falha"):
            return "falha"
        if baixo in ("completed", "success", "succeeded", "ok", "concluido"):
            return "sucesso"
    return None


def _extrair_uso(dados):
    tokens = dados.get("tokens") or dados.get("usage") or {}
    if not isinstance(tokens, dict):
        return None
    entrada = tokens.get("input_tokens", tokens.get("input",
                                                    tokens.get("prompt_tokens")))
    saida = tokens.get("output_tokens", tokens.get("output",
                                                  tokens.get("completion_tokens")))
    custo = dados.get("total_cost_usd", dados.get("cost_usd",
                                                  dados.get("cost")))
    if entrada is None and saida is None and custo is None:
        return None
    return {
        "entrada": int(entrada) if isinstance(entrada, (int, float)) else None,
        "saida": int(saida) if isinstance(saida, (int, float)) else None,
        "custo": float(custo) if isinstance(custo, (int, float)) else None,
    }


def _parser_opencode(linha, seq):
    dados = json.loads(linha)
    if not isinstance(dados, dict):
        return []
    tipo = str(dados.get("type") or "").lower()
    parte = dados.get("part") if isinstance(dados.get("part"), dict) else dados

    if tipo in ("tool", "tool_use", "tool_call"):
        ferramenta = str(parte.get("tool") or parte.get("name") or "unknown")
        estado = parte.get("state") if isinstance(parte.get("state"), dict) else {}
        entrada = (estado.get("input") if isinstance(estado.get("input"), dict)
                   else parte.get("input") if isinstance(parte.get("input"), dict)
                   else {})
        status = estado.get("status") or parte.get("status")
        resultado = _resultado_de_status(status,
                                         estado.get("exit_code",
                                                    parte.get("exit_code")))
        baixo = ferramenta.lower()
        if baixo in FERRAMENTA_ARQUIVO or baixo in FERRAMENTA_COMANDO:
            if baixo in FERRAMENTA_COMANDO:
                return [_evento(seq, "command_execution", ferramenta,
                                comando=_texto(entrada.get("command")),
                                resultado=resultado, raw_sha256=_sha(linha))]
            return [_evento(seq, "file_change", ferramenta,
                            alvo=_texto(entrada.get("filePath")
                                        or entrada.get("file_path")
                                        or entrada.get("path")),
                            resultado=resultado, raw_sha256=_sha(linha))]
        return [_evento(seq, "tool_call", ferramenta,
                        alvo=_texto(entrada.get("pattern")
                                    or entrada.get("path")),
                        comando=_texto(entrada.get("command")),
                        resultado=resultado, raw_sha256=_sha(linha))]

    if tipo in ("step_finish", "usage", "metrics"):
        uso = _extrair_uso(parte)
        if uso is None:
            uso = _extrair_uso(dados)
        if uso is None:
            return []
        return [_evento(seq, "usage", detalhe=uso, raw_sha256=_sha(linha))]

    if tipo in ("text", "message", "assistant"):
        texto = parte.get("text") if isinstance(parte, dict) else None
        if not texto:
            return []
        tipo_evento = "pedido_orientacao" if PERGUNTA.search(texto) else "mensagem"
        return [_evento(seq, tipo_evento, detalhe=texto[:2000],
                        raw_sha256=_sha(linha))]

    if tipo in ("error", "fim", "result"):
        return [_evento(seq, "fim", detalhe=tipo,
                        resultado="falha" if tipo == "error" else "sucesso",
                        raw_sha256=_sha(linha))]

    if tipo in ("step_start", "start", "init"):
        return [_evento(seq, "inicio", raw_sha256=_sha(linha))]

    return []


def _parser_codex(linha, seq):
    dados = json.loads(linha)
    if not isinstance(dados, dict):
        return []
    tipo = str(dados.get("type") or "").lower()
    item = dados.get("item") if isinstance(dados.get("item"), dict) else {}

    if tipo in ("item.completed", "item.started", "item.updated"):
        classe = str(item.get("type") or item.get("item_type") or "").lower()
        if classe in ("command_execution", "command", "exec"):
            ferramenta = str(item.get("name") or "shell")
            return [_evento(seq, "command_execution", ferramenta,
                            comando=_texto(item.get("command")),
                            resultado=_resultado_de_status(
                                item.get("status"), item.get("exit_code")),
                            raw_sha256=_sha(linha))]
        if classe in ("file_change", "file-change", "patch"):
            ferramenta = str(item.get("name") or "apply_patch")
            mudancas = item.get("changes") or item.get("paths") or []
            alvo = None
            if isinstance(mudancas, list) and mudancas:
                primeiro = mudancas[0]
                alvo = (primeiro.get("path") if isinstance(primeiro, dict)
                        else _texto(primeiro))
            return [_evento(seq, "file_change", ferramenta,
                            alvo=_texto(alvo),
                            resultado=_resultado_de_status(item.get("status")),
                            raw_sha256=_sha(linha))]
        if classe in ("agent_message", "assistant_message", "message"):
            texto = item.get("text") or item.get("message") or ""
            if not texto:
                return []
            tipo_evento = ("pedido_orientacao" if PERGUNTA.search(str(texto))
                           else "mensagem")
            return [_evento(seq, tipo_evento, detalhe=str(texto)[:2000],
                            raw_sha256=_sha(linha))]
        return [_evento(seq, "tool_call", str(item.get("name") or "unknown"),
                        alvo=_texto(item.get("path")),
                        resultado=_resultado_de_status(item.get("status")),
                        raw_sha256=_sha(linha))]

    if tipo in ("turn.completed", "usage", "metrics"):
        uso = _extrair_uso(dados)
        if uso is None and isinstance(item, dict):
            uso = _extrair_uso(item)
        if uso is None:
            return []
        return [_evento(seq, "usage", detalhe=uso, raw_sha256=_sha(linha))]

    if tipo in ("error", "turn.failed"):
        return [_evento(seq, "fim", detalhe=_texto(dados.get("message")),
                        resultado="falha", raw_sha256=_sha(linha))]

    if tipo in ("thread.started", "turn.started", "init"):
        return [_evento(seq, "inicio", raw_sha256=_sha(linha))]

    return []


def _parser_claude(linha, seq, pendentes):
    dados = json.loads(linha)
    if not isinstance(dados, dict):
        return []
    tipo = str(dados.get("type") or "").lower()
    mensagem = dados.get("message") if isinstance(dados.get("message"), dict) else {}
    conteudo = mensagem.get("content")

    if tipo == "assistant" and isinstance(conteudo, list):
        eventos = []
        for bloco in conteudo:
            if not isinstance(bloco, dict):
                continue
            classe = bloco.get("type")
            if classe == "text":
                texto = str(bloco.get("text") or "")
                if texto:
                    tipo_evento = ("pedido_orientacao" if PERGUNTA.search(texto)
                                   else "mensagem")
                    eventos.append(_evento(seq, tipo_evento, detalhe=texto[:2000],
                                           raw_sha256=_sha(linha)))
            elif classe == "tool_use":
                ferramenta = str(bloco.get("name") or "unknown")
                entrada = bloco.get("input") if isinstance(bloco.get("input"),
                                                           dict) else {}
                identificador = bloco.get("id")
                baixo = ferramenta.lower()
                if baixo in FERRAMENTA_COMANDO:
                    evento = _evento(seq, "command_execution", ferramenta,
                                     comando=_texto(entrada.get("command")),
                                     raw_sha256=_sha(linha))
                    eventos.append(evento)
                elif baixo in FERRAMENTA_ARQUIVO:
                    evento = _evento(seq, "file_change", ferramenta,
                                     alvo=_texto(entrada.get("file_path")
                                                 or entrada.get("path")
                                                 or entrada.get("filePath")),
                                     raw_sha256=_sha(linha))
                    eventos.append(evento)
                else:
                    evento = _evento(seq, "tool_call", ferramenta,
                                     alvo=_texto(entrada.get("pattern")
                                                 or entrada.get("path")
                                                 or entrada.get("file_path")),
                                     raw_sha256=_sha(linha))
                    eventos.append(evento)
                if identificador:
                    pendentes[identificador] = evento
        return eventos

    if tipo == "user" and isinstance(conteudo, list):
        # O resultado nao cria evento novo: ele fecha o tool_use pendente,
        # para nao contar a mesma chamada duas vezes.
        for bloco in conteudo:
            if not isinstance(bloco, dict) or bloco.get("type") != "tool_result":
                continue
            identificador = bloco.get("tool_use_id")
            evento = pendentes.get(identificador)
            if evento is None:
                continue
            evento["resultado"] = ("falha" if bloco.get("is_error")
                                   else "sucesso")
            evento["detalhe"] = _texto(bloco.get("content"))[:2000]
        return []

    if tipo == "result":
        uso = _extrair_uso(dados)
        eventos = []
        if uso is not None:
            eventos.append(_evento(seq, "usage", detalhe=uso,
                                   raw_sha256=_sha(linha)))
        erro = dados.get("is_error")
        eventos.append(_evento(seq, "fim", detalhe=dados.get("subtype"),
                               resultado="falha" if erro else "sucesso",
                               raw_sha256=_sha(linha)))
        return eventos

    if tipo == "system" and dados.get("subtype") == "init":
        return [_evento(seq, "inicio", raw_sha256=_sha(linha))]

    if tipo == "error":
        return [_evento(seq, "fim", detalhe=_texto(dados.get("message")),
                        resultado="falha", raw_sha256=_sha(linha))]

    return []


def normalizar(harness, texto_stdout):
    """Converte o stdout bruto em eventos normalizados."""
    if harness not in ("opencode", "codex", "claude-code", "Claude Code",
                       "OpenCode", "Codex"):
        raise ErroEventos(f"harness invalido: {harness!r}")
    chave = {"Claude Code": "claude-code", "OpenCode": "opencode",
             "Codex": "codex"}.get(harness, harness)
    linhas = texto_stdout.splitlines()
    eventos = []
    invalidas = 0
    pendentes = {}
    for numero, linha in enumerate(linhas, start=1):
        if not linha.strip():
            continue
        seq = len(eventos) + 1
        try:
            if chave == "opencode":
                produzidos = _parser_opencode(linha, seq)
            elif chave == "codex":
                produzidos = _parser_codex(linha, seq)
            else:
                produzidos = _parser_claude(linha, seq, pendentes)
        except (json.JSONDecodeError, ValueError, TypeError, KeyError):
            invalidas += 1
            continue
        if not produzidos:
            if chave in ("opencode", "codex") and linha.lstrip().startswith("{"):
                invalidas += 1
            continue
        for evento in produzidos:
            evento["raw_linha"] = numero
            eventos.append(evento)
            seq += 1
    return eventos, invalidas


def _comando_de_teste(evento):
    comando = evento.get("comando")
    if not comando:
        return False
    return bool(COMANDO_DE_TESTE.search(str(comando)))


def agregar(run_id, harness, eventos, linhas_invalidas, tokens_oficiais=None,
            custo_evento=None):
    """Agrega eventos em contagens secundarias. Ausencia vira ``null``."""
    ferramentas = {}
    arquivos = []
    tool_calls = 0
    testes = 0
    pedidos = 0
    texto_observado = False
    desfecho_observado = False
    entrada = 0
    saida = 0
    custo = 0.0
    tem_custo = False
    falha_pendente = False
    mudou_desde_falha = False
    autocorrecoes = 0
    fim = None

    for evento in eventos:
        tipo = evento["tipo"]
        if tipo in ("tool_call", "file_change", "command_execution"):
            tool_calls += 1
        if evento.get("ferramenta"):
            ferramentas[evento["ferramenta"]] = (
                ferramentas.get(evento["ferramenta"], 0) + 1)
        if tipo == "file_change" and evento.get("alvo"):
            if evento["alvo"] not in arquivos:
                arquivos.append(evento["alvo"])
        if tipo in ("mensagem", "pedido_orientacao"):
            texto_observado = True
        if tipo == "pedido_orientacao":
            pedidos += 1
        if tipo == "usage" and isinstance(evento.get("detalhe"), dict):
            uso = evento["detalhe"]
            if isinstance(uso.get("entrada"), int):
                entrada += uso["entrada"]
            if isinstance(uso.get("saida"), int):
                saida += uso["saida"]
            if isinstance(uso.get("custo"), (int, float)):
                custo += float(uso["custo"])
                tem_custo = True
        if tipo == "fim":
            fim = {"tipo": "result",
                   "is_error": evento.get("resultado") == "falha"}
        if tipo == "command_execution" and _comando_de_teste(evento):
            testes += 1
            if evento.get("resultado") in ("sucesso", "falha"):
                desfecho_observado = True
            if evento.get("resultado") == "falha":
                falha_pendente = True
                mudou_desde_falha = False
            elif evento.get("resultado") == "sucesso" and falha_pendente:
                if mudou_desde_falha:
                    autocorrecoes += 1
                falha_pendente = False
                mudou_desde_falha = False
        if tipo == "file_change" and falha_pendente:
            mudou_desde_falha = True

    tokens = tokens_oficiais or {}
    tokens_entrada = tokens.get("entrada") if tokens.get("entrada") is not None \
        else (entrada if entrada or tokens_oficiais is None else None)
    tokens_saida = tokens.get("saida") if tokens.get("saida") is not None \
        else (saida if saida or tokens_oficiais is None else None)
    if not eventos:
        tokens_entrada = tokens.get("entrada")
        tokens_saida = tokens.get("saida")

    return {
        "run_id": run_id,
        "harness": harness,
        "eventos_lidos": len(eventos),
        "linhas_invalidas": linhas_invalidas,
        "tool_calls": tool_calls,
        "test_executions_by_agent": testes,
        "verified_self_corrections": (autocorrecoes
                                      if desfecho_observado else None),
        "pedidos_orientacao": pedidos if texto_observado else None,
        "tokens_entrada": tokens_entrada,
        "tokens_saida": tokens_saida,
        "custo_evento_usd": (custo_evento if custo_evento is not None
                             else (round(custo, 9) if tem_custo else None)),
        "ferramentas": ferramentas,
        "arquivos_alterados": arquivos,
        "fim": fim,
    }


def gravar(run_dir, harness, run_id, texto_stdout, tokens_oficiais=None,
           custo_evento=None, redigir_fn=None):
    """Grava ``events.jsonl`` e ``events-summary.json`` e devolve o agregado."""
    run_dir = Path(run_dir)
    eventos, invalidas = normalizar(harness, texto_stdout)
    with (run_dir / "events.jsonl").open("w", encoding="utf-8",
                                          newline="\n") as f:
        for evento in eventos:
            limpo = {chave: valor for chave, valor in evento.items()
                     if not chave.startswith("_")}
            if redigir_fn is not None:
                for campo in ("detalhe", "comando", "alvo", "ferramenta"):
                    if isinstance(limpo.get(campo), str):
                        limpo[campo], _ = redigir_fn(limpo[campo])
            f.write(json.dumps(limpo, ensure_ascii=False, sort_keys=True) + "\n")
    agregado = agregar(run_id, harness, eventos, invalidas,
                       tokens_oficiais=tokens_oficiais,
                       custo_evento=custo_evento)
    with (run_dir / "events-summary.json").open("w", encoding="utf-8",
                                                 newline="\n") as f:
        json.dump(agregado, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    return agregado
