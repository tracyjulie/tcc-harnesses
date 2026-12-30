"""Gerador determinístico de dois CSV sintéticos completos.

Produz um arquivo para o cenário ``site`` e outro para o cenário ``jogo``,
com 81 linhas e 27 células cada, sem ``random`` e sem data do sistema. Os
dados são sintéticos, não foram coletados e não podem ser citados como
resultado do trabalho. O único uso previsto é exercitar a cobertura completa
e o portão de QP3 na suíte de análise.
"""

from __future__ import annotations

import argparse
import csv
import io
from datetime import datetime, timedelta
from pathlib import Path

COLUNAS = [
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
]

HARNESSES = ("OpenCode", "Codex", "Claude Code")
MODELOS = (
    ("gpt-6-luna", "OpenAI"),
    ("claude-haiku-5-5", "Anthropic"),
    ("deepseek-v4.1-flash", "DeepInfra"),
)
PROMPTS = ("P1", "P2", "P3")
REPETICOES = (1, 2, 3)
CRITERIOS = {
    "site": [f"S{numero:02d}" for numero in range(1, 11)],
    "jogo": [f"J{numero:02d}" for numero in range(1, 11)],
}
CRITERIO_BUILD = {"site": "S01", "jogo": "J01"}
BASE = datetime(2026, 11, 23, 6, 0, 0)
OBSERVACOES = "fixture sintetica; nao e resultado do estudo"


def run_id_esperado(cenario, harness, modelo, prompt, repeticao):
    return (
        f"{cenario.upper()}-{harness.upper().replace(' ', '-')}-"
        f"{modelo.upper()}-{prompt}-R{repeticao}"
    )


def _aprovados(cenario, harness_indice, modelo_indice, prompt_indice,
               repeticao):
    identificadores = CRITERIOS[cenario]
    inicio = (harness_indice + modelo_indice + prompt_indice + repeticao) % 10
    quantidade = 5 + (
        harness_indice * 3 + modelo_indice * 5 + prompt_indice * 7
        + repeticao * 2) % 6
    escolhidos = {
        identificadores[(inicio + passo) % 10] for passo in range(quantidade)}
    return sorted(escolhidos)


def gerar_linhas(cenario):
    linhas = []
    indice_global = 0
    for harness_indice, harness in enumerate(HARNESSES):
        for modelo_indice, (modelo, provedor) in enumerate(MODELOS):
            for prompt_indice, prompt in enumerate(PROMPTS):
                for repeticao in REPETICOES:
                    aprovados = _aprovados(
                        cenario, harness_indice, modelo_indice, prompt_indice,
                        repeticao)
                    build = (
                        "aprovado" if CRITERIO_BUILD[cenario] in aprovados
                        else "reprovado")
                    restantes = 10 - len(aprovados)
                    nao_observados = (
                        1 if restantes > 0 and (
                            harness_indice + modelo_indice + prompt_indice
                            + repeticao) % 4 == 0 else 0)
                    duracao = 120 + 10 * (
                        harness_indice * 9 + modelo_indice * 3
                        + prompt_indice) + 5 * repeticao
                    inicio = BASE + timedelta(minutes=20 * indice_global)
                    fim = inicio + timedelta(seconds=duracao)
                    tokens_entrada = 9000 + 500 * (
                        harness_indice * 9 + modelo_indice * 3
                        + prompt_indice) + 120 * repeticao
                    tokens_saida = 2000 + 100 * (
                        harness_indice * 9 + modelo_indice * 3
                        + prompt_indice) + 40 * repeticao
                    custo = (
                        0.01 * (harness_indice + 1)
                        + 0.002 * (modelo_indice + 1)
                        + 0.001 * prompt_indice
                        + 0.0005 * repeticao)
                    linhas.append([
                        run_id_esperado(
                            cenario, harness, modelo, prompt, repeticao),
                        cenario,
                        harness,
                        modelo,
                        provedor,
                        prompt,
                        repeticao,
                        inicio.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        fim.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "completed",
                        duracao,
                        tokens_entrada,
                        tokens_saida,
                        f"{custo:.4f}",
                        "oficial_por_geracao",
                        build,
                        ";".join(aprovados),
                        nao_observados,
                        "100.0",
                        OBSERVACOES,
                    ])
                    indice_global += 1
    linhas.sort(key=lambda linha: linha[0])
    return linhas


def _texto(linhas):
    buffer = io.StringIO(newline="")
    escritor = csv.writer(buffer, lineterminator="\n")
    escritor.writerow(COLUNAS)
    for linha in linhas:
        escritor.writerow(linha)
    return buffer.getvalue()


def gerar(destino):
    """Grava os dois CSV no diretório e devolve os caminhos ordenados."""
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    caminhos = []
    for cenario in ("jogo", "site"):
        caminho = destino / f"multicenario-{cenario}.csv"
        caminho.write_bytes(_texto(gerar_linhas(cenario)).encode("utf-8"))
        caminhos.append(caminho)
    return sorted(caminhos)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Gera dois CSV sintéticos completos para a suíte de "
                    "análise. Dados sintéticos, não coletados.")
    parser.add_argument("--destino", required=True, metavar="DIRETORIO")
    args = parser.parse_args(argv)
    for caminho in gerar(args.destino):
        print(caminho)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
