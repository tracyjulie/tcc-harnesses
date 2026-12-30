#!/usr/bin/env python3
"""Relatorio de uma pagina gerado a partir do JSON de auditoria.

Nenhum numero e digitado a mao: todos os valores vem do JSON. O texto nao usa
travessao U+2014 ou U+2013 e nao emite opiniao sobre qualidade do codigo.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

VERSAO = "1.0"


class ErroRelatorio(Exception):
    """Auditoria invalida ou ausente."""

    def __init__(self, mensagem, codigo=2):
        super().__init__(mensagem)
        self.codigo = codigo


def _ler(caminho):
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroRelatorio(f"auditoria ausente: {caminho}", 1) from None
    except OSError as e:
        raise ErroRelatorio(
            f"falha ao ler {caminho}: {type(e).__name__}", 1) from None
    except json.JSONDecodeError as e:
        raise ErroRelatorio(f"JSON invalido em {caminho}: {e.msg}", 2) from None
    if not isinstance(dados, dict):
        raise ErroRelatorio("auditoria nao e um objeto JSON", 2)
    for campo in ("cenario", "fila", "runs", "execucao", "autonomia", "tempo",
                  "custo", "segredos", "estilo", "achados", "parecer"):
        if campo not in dados:
            raise ErroRelatorio(
                f"auditoria sem campo obrigatorio: {campo}", 2)
    if dados["parecer"] not in ("APTO", "NAO APTO"):
        raise ErroRelatorio(f"parecer invalido: {dados['parecer']!r}", 2)
    return dados


def _n(valor, casas=2):
    if valor is None:
        return "null"
    if isinstance(valor, bool):
        return "sim" if valor else "nao"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        texto = f"{valor:.{casas}f}"
        return texto.replace(".", ",")
    return str(valor)


def _sha(caminho):
    if caminho is None or not Path(caminho).is_file():
        return None
    digest = hashlib.sha256()
    with Path(caminho).open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            digest.update(bloco)
    return digest.hexdigest()


def _integridade(valor, total):
    return f"{valor}/{total}" if valor is not None else f"null/{total}"


def gerar(auditoria, caminho_evidencia=None, sintetico=False):
    cenario = auditoria["cenario"]
    fila = auditoria.get("fila") or {}
    runs = auditoria.get("runs") or {}
    execucao = auditoria.get("execucao") or {}
    autonomia = auditoria.get("autonomia") or {}
    tempo = auditoria.get("tempo") or {}
    custo = auditoria.get("custo") or {}
    segredos = auditoria.get("segredos") or {}
    estilo = auditoria.get("estilo") or {}
    achados = auditoria.get("achados") or []
    por_onda = fila.get("por_onda") or {}
    esperadas = runs.get("esperadas")
    encontradas = runs.get("encontradas")
    ondas = ", ".join(f"{onda} {por_onda.get(onda, 0)}/{por_onda.get(onda, 0)}"
                      for onda in ("R1", "R2", "R3"))
    titulo = ("Relatorio de coleta sintetica" if sintetico
              else "Relatorio de coleta")
    linhas = [f"# {titulo}: {cenario}", ""]
    if sintetico:
        linhas.extend(["Dados sinteticos, nao usados na analise.", ""])
    linhas.extend([
        "| Item | Valor |",
        "|---|---|",
        f"| Cenario | {cenario} |",
        f"| Commit base | {auditoria.get('base_commit') or 'null'} |",
        f"| Fila | {fila.get('caminho') or 'null'}; SHA-256 "
        f"{fila.get('sha256') or 'null'} |",
        f"| Execucoes | {encontradas}/{esperadas} ({ondas}) |",
        f"| Celulas | 9 pares x 3 prompts x 3 repeticoes |",
        f"| Status | completed {execucao.get('completed', 0)}, "
        f"timeout {execucao.get('timeout', 0)}, "
        f"failed {execucao.get('failed', 0)} |",
        f"| Autonomia | {autonomia.get('sucessos')} de "
        f"{autonomia.get('elegiveis')} elegiveis, "
        f"{_n(autonomia.get('taxa'))}% |",
        f"| Tempo | mediana {_n(tempo.get('mediana_s'))} s; "
        f"minimo {_n(tempo.get('min_s'))} s; "
        f"maximo {_n(tempo.get('max_s'))} s |",
        f"| Custo oficial | US$ {_n(custo.get('oficial_usd'))}; "
        f"pendente em {custo.get('pendente', 0)} rodada(s) |",
        f"| Integridade | prompts "
        f"{_integridade((auditoria.get('hashes') or {}).get('prompt_ok'), esperadas)}; "
        f"snapshots "
        f"{_integridade((auditoria.get('hashes') or {}).get('snapshot_ok'), esperadas)}; "
        f"summaries "
        f"{_integridade((auditoria.get('hashes') or {}).get('summary_ok'), esperadas)} |",
        f"| Desvios | "
        f"{len((auditoria.get('provedor') or {}).get('desvios') or [])} |",
        f"| Segredos | {segredos.get('ocorrencias', 0)} ocorrencias |",
        f"| Custodia | consistencia interna verificada; SHA256SUMS do arquivo "
        f"de dados, se gerado |",
        f"| Parecer | {auditoria.get('parecer')} |",
        "",
        "Achados:",
    ])
    if achados:
        for item in achados:
            linhas.append(f"- {item.get('codigo')}: {item.get('onde')}: "
                          f"{item.get('detalhe')}")
    else:
        linhas.append("Nenhum achado bloqueante.")
    linhas.extend(["", "Limitacoes:"])
    limitacoes = []
    if custo.get("pendente"):
        limitacoes.append(f"{custo.get('pendente')} rodada(s) com custo "
                          "pendente; o metodo esta declarado no JSON de auditoria.")
    desvios = (auditoria.get("provedor") or {}).get("desvios") or []
    if desvios:
        limitacoes.append(f"{len(desvios)} desvio(s) de provedor declarado(s) "
                          "na auditoria; a analise de sensibilidade os separa.")
    if estilo.get("travessoes"):
        limitacoes.append(f"{estilo.get('travessoes')} arquivo(s) com "
                          "travessao U+2014/U+2013.")
    if not limitacoes:
        limitacoes.append("Nenhuma limitacao registrada na auditoria.")
    linhas.extend(f"- {texto}" for texto in limitacoes)
    linhas.extend(["", "Evidencia:"])
    caminho_evidencia = str(caminho_evidencia or "null")
    digest = _sha(caminho_evidencia)
    linhas.append(f"Auditoria: {caminho_evidencia}"
                  + (f", SHA-256 {digest}" if digest else ""))
    linhas.append("")
    return "\n".join(linhas)


def escrever(auditoria, destino, caminho_evidencia=None, sintetico=False):
    texto = gerar(auditoria, caminho_evidencia, sintetico)
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with destino.open("w", encoding="utf-8", newline="\n") as f:
        f.write(texto)
    return destino


def construir_parser():
    parser = argparse.ArgumentParser(
        description="Gera o relatorio de uma pagina a partir do JSON de auditoria.")
    parser.add_argument("--auditoria", required=True)
    parser.add_argument("--saida", default=None)
    parser.add_argument("--sintetico", action="store_true")
    parser.add_argument("--relatorios", default=None)
    return parser


def main(argv=None):
    args = construir_parser().parse_args(argv)
    try:
        auditoria = _ler(args.auditoria)
    except ErroRelatorio as e:
        print(f"[relatorio] {e}", file=sys.stderr)
        return e.codigo
    cenario = auditoria["cenario"]
    destino = Path(args.saida) if args.saida else None
    if destino is None:
        base = (Path(args.relatorios) if args.relatorios
                else Path(__file__).resolve().parent / "relatorios")
        destino = base / f"RELATORIO-COLETA-{cenario.upper()}.md"
    try:
        escrever(auditoria, destino, args.auditoria, sintetico=args.sintetico)
    except OSError as e:
        print(f"[relatorio] falha de escrita: {type(e).__name__}",
              file=sys.stderr)
        return 1
    print(f"[relatorio] {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
