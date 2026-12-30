"""Fila reproduzivel de 81 execucoes por cenario.

Tres ondas de 27 linhas: 3 harnesses x 3 modelos x 3 prompts. A ordem dentro
da onda e sorteada com ``random.Random(semente)``. A mesma semente e o mesmo
protocolo produzem o mesmo arquivo, byte a byte. A fila nao carrega status:
o status fica no livro do executor, em ``runs/_fila/``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

COLUNAS = (
    "ordem", "onda", "run_id", "cenario", "harness", "modelo", "rota",
    "provedor", "prompt", "repeticao", "semente",
)
ONDAS = ("R1", "R2", "R3")
PROMPTS = ("P1", "P2", "P3")
REPETICOES = {"R1": 1, "R2": 2, "R3": 3}
CENARIOS = ("site", "jogo", "app")
HARNESSES = ("opencode", "codex", "claude-code")
SEMENTE_BASE_PADRAO = 20261122
LINHAS_POR_ONDA = 27
LINHAS_POR_CENARIO = 81


class ErroFila(Exception):
    """Entrada invalida: a fila e recusada sem ser gravada."""


def _resolver(raiz):
    return Path(raiz) if raiz is not None else RAIZ


def semente_da_onda(semente_base, onda):
    if onda not in ONDAS:
        raise ErroFila(f"onda invalida: {onda!r}")
    texto = f"{int(semente_base)}:{onda}".encode("utf-8")
    return int(hashlib.sha256(texto).hexdigest()[:8], 16)


def nome_run_id(cenario, harness, rota, prompt, repeticao):
    return (f"{cenario.upper()}-{harness.upper()}-{rota.upper()}-"
            f"{prompt}-R{int(repeticao)}")


def carregar_modelos(raiz):
    caminho = _resolver(raiz) / "protocolo" / "modelos-e-versoes.csv"
    try:
        with caminho.open("r", encoding="utf-8", newline="") as f:
            linhas = list(csv.DictReader(f))
    except FileNotFoundError:
        raise ErroFila(f"arquivo ausente: {caminho}") from None
    except OSError as e:
        raise ErroFila(f"falha ao ler {caminho}: {type(e).__name__}") from None
    pares = []
    for linha in linhas:
        harness = (linha.get("harness") or "").strip()
        modelo = (linha.get("modelo") or "").strip()
        rota = (linha.get("rota") or "").strip()
        provedor = (linha.get("provedor") or "").strip()
        if not harness or not modelo or not rota or not provedor:
            raise ErroFila(f"linha incompleta em {caminho.name}: {linha!r}")
        pares.append({
            "harness_nome": harness,
            "modelo": modelo,
            "rota": rota,
            "provedor": provedor,
        })
    if len(pares) != 9:
        raise ErroFila(
            f"{caminho.name} deve ter 9 pares harness x modelo; tem {len(pares)}")
    return pares


def _harness_id(nome):
    mapa = {"OpenCode": "opencode", "Codex": "codex",
            "Claude Code": "claude-code"}
    if nome not in mapa:
        raise ErroFila(f"harness desconhecido no CSV: {nome!r}")
    return mapa[nome]


def gerar(cenario, semente_base=SEMENTE_BASE_PADRAO, raiz=None):
    """Devolve as 81 linhas do cenario, na ordem de execucao."""
    if cenario not in CENARIOS:
        raise ErroFila(f"cenario desconhecido: {cenario!r}")
    if isinstance(semente_base, bool) or not isinstance(semente_base, int):
        raise ErroFila(f"semente invalida: {semente_base!r}")
    pares = carregar_modelos(raiz)
    linhas = []
    ordem = 1
    for onda in ONDAS:
        semente = semente_da_onda(semente_base, onda)
        repeticao = REPETICOES[onda]
        combinacoes = [
            (par, prompt) for par in pares for prompt in PROMPTS
        ]
        random.Random(semente).shuffle(combinacoes)
        for par, prompt in combinacoes:
            harness = _harness_id(par["harness_nome"])
            linhas.append({
                "ordem": ordem,
                "onda": onda,
                "run_id": nome_run_id(cenario, harness, par["rota"],
                                      prompt, repeticao),
                "cenario": cenario,
                "harness": harness,
                "modelo": par["modelo"],
                "rota": par["rota"],
                "provedor": par["provedor"],
                "prompt": prompt,
                "repeticao": repeticao,
                "semente": semente,
            })
            ordem += 1
    validar(linhas, cenario, raiz)
    return linhas


def _chave_composicao(linha):
    return (linha["harness"], linha["rota"], linha["prompt"])


def validar(linhas, cenario, raiz=None):
    if cenario not in CENARIOS:
        raise ErroFila(f"cenario desconhecido: {cenario!r}")
    if len(linhas) != LINHAS_POR_CENARIO:
        raise ErroFila(
            f"fila de {cenario} deve ter {LINHAS_POR_CENARIO} linhas; "
            f"tem {len(linhas)}")
    if [int(linha["ordem"]) for linha in linhas] != list(range(1, 82)):
        raise ErroFila("ordem deve ir de 1 a 81, sem salto nem repeticao")
    vistos = set()
    por_onda = {onda: [] for onda in ONDAS}
    for linha in linhas:
        if linha["cenario"] != cenario:
            raise ErroFila(f"linha de outro cenario: {linha['run_id']}")
        if linha["onda"] not in ONDAS:
            raise ErroFila(f"onda invalida em {linha['run_id']}")
        if linha["prompt"] not in PROMPTS:
            raise ErroFila(f"prompt invalido em {linha['run_id']}")
        if int(linha["repeticao"]) != REPETICOES[linha["onda"]]:
            raise ErroFila(f"repeticao incoerente com a onda em {linha['run_id']}")
        if linha["harness"] not in HARNESSES:
            raise ErroFila(f"harness invalido em {linha['run_id']}")
        esperado = nome_run_id(cenario, linha["harness"], linha["rota"],
                               linha["prompt"], linha["repeticao"])
        if linha["run_id"] != esperado:
            raise ErroFila(
                f"run_id {linha['run_id']!r} difere do esperado {esperado!r}")
        if linha["run_id"] in vistos:
            raise ErroFila(f"run_id duplicado: {linha['run_id']}")
        vistos.add(linha["run_id"])
        por_onda[linha["onda"]].append(linha)
    for onda, itens in por_onda.items():
        if len(itens) != LINHAS_POR_ONDA:
            raise ErroFila(f"onda {onda} tem {len(itens)} linhas")
        composicao = {_chave_composicao(linha) for linha in itens}
        if len(composicao) != LINHAS_POR_ONDA:
            raise ErroFila(f"onda {onda} repete uma celula")
        if len({linha["semente"] for linha in itens}) != 1:
            raise ErroFila(f"onda {onda} tem mais de uma semente")
    pares = carregar_modelos(raiz)
    aceitos = {(par["modelo"], par["rota"], par["provedor"]) for par in pares}
    for linha in linhas:
        if (linha["modelo"], linha["rota"], linha["provedor"]) not in aceitos:
            raise ErroFila(
                f"par fora de protocolo/modelos-e-versoes.csv: {linha['run_id']}")
    esperado_composicao = {
        (linha["harness"], linha["rota"], linha["prompt"]) for linha in linhas
    }
    if len(esperado_composicao) != 27:
        raise ErroFila("fila nao cobre as 27 celulas de harness x modelo x prompt")
    return True


def para_csv(linhas):
    buffer = io.StringIO()
    escritor = csv.DictWriter(buffer, fieldnames=COLUNAS, lineterminator="\n")
    escritor.writeheader()
    for linha in linhas:
        escritor.writerow({coluna: linha[coluna] for coluna in COLUNAS})
    return buffer.getvalue()


def de_csv(texto, cenario):
    leitor = csv.DictReader(io.StringIO(texto))
    if tuple(leitor.fieldnames or ()) != COLUNAS:
        raise ErroFila(
            f"cabecalho inesperado: {leitor.fieldnames!r}; esperado {COLUNAS!r}")
    linhas = []
    for bruta in leitor:
        linhas.append({coluna: (bruta.get(coluna) or "").strip()
                       for coluna in COLUNAS})
    return linhas


def caminho_fila(cenario, raiz=None):
    return _resolver(raiz) / "dados" / f"fila-{cenario}.csv"


def carregar(cenario, raiz=None):
    caminho = caminho_fila(cenario, raiz)
    try:
        texto = caminho.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ErroFila(f"fila ausente: {caminho}") from None
    except OSError as e:
        raise ErroFila(f"falha ao ler {caminho}: {type(e).__name__}") from None
    linhas = de_csv(texto, cenario)
    validar(linhas, cenario, raiz)
    return linhas


def sha256_arquivo(caminho):
    digest = hashlib.sha256()
    with Path(caminho).open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            digest.update(bloco)
    return digest.hexdigest()


def hash_fila(cenario, raiz=None):
    caminho = caminho_fila(cenario, raiz)
    if not caminho.is_file():
        raise ErroFila(f"fila ausente: {caminho}")
    return sha256_arquivo(caminho)


def escrever(cenario, semente_base=SEMENTE_BASE_PADRAO, raiz=None,
             data_utc=None):
    """Gera e grava a fila. Devolve o caminho e o hash."""
    raiz = _resolver(raiz)
    linhas = gerar(cenario, semente_base, raiz)
    texto = para_csv(linhas)
    # Uma segunda leitura garante que o texto gravado volta ao mesmo objeto.
    if para_csv(de_csv(texto, cenario)) != texto:
        raise ErroFila("serializacao da fila nao e estavel")
    caminho = caminho_fila(cenario, raiz)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8", newline="") as f:
        f.write(texto)
    digest = sha256_arquivo(caminho)
    _atualizar_indice(raiz, cenario, semente_base, digest, data_utc)
    return caminho, digest


def _atualizar_indice(raiz, cenario, semente_base, digest, data_utc=None):
    caminho = raiz / "dados" / "fila.json"
    indice = {"semente_base": semente_base, "filas": {}}
    if caminho.is_file():
        try:
            lido = json.loads(caminho.read_text(encoding="utf-8"))
            if isinstance(lido, dict):
                indice.update(lido)
                if not isinstance(indice.get("filas"), dict):
                    indice["filas"] = {}
        except (OSError, json.JSONDecodeError):
            pass
    indice["semente_base"] = semente_base
    indice["gerado_em_utc"] = data_utc or datetime.now(
        timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    indice["filas"][cenario] = {
        "caminho": f"dados/fila-{cenario}.csv",
        "sha256": digest,
        "n_linhas": LINHAS_POR_CENARIO,
    }
    with caminho.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(indice, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def linha_por_run_id(linhas, run_id):
    for linha in linhas:
        if linha["run_id"] == run_id:
            return linha
    raise ErroFila(f"run_id ausente da fila: {run_id}")


def linhas_da_onda(linhas, onda):
    if onda not in ONDAS:
        raise ErroFila(f"onda invalida: {onda!r}")
    return [linha for linha in linhas if linha["onda"] == onda]


def construir_parser():
    parser = argparse.ArgumentParser(
        description="Gera e verifica a fila reproduzivel de um cenario.")
    parser.add_argument("--cenario", required=True, choices=CENARIOS)
    parser.add_argument("--semente", type=int, default=SEMENTE_BASE_PADRAO)
    parser.add_argument("--verificar", action="store_true",
                        help="apenas verifica a fila existente contra a semente")
    parser.add_argument("--raiz", default=None)
    return parser


def main(argv=None):
    args = construir_parser().parse_args(argv)
    raiz = _resolver(args.raiz)
    try:
        if args.verificar:
            linhas = carregar(args.cenario, raiz)
            esperado = para_csv(gerar(args.cenario, args.semente, raiz))
            atual = caminho_fila(args.cenario, raiz).read_text(encoding="utf-8")
            if atual != esperado:
                print(f"[fila] {args.cenario}: arquivo diverge da semente "
                      f"{args.semente}", file=sys.stderr)
                return 2
            print(f"[fila] {args.cenario}: 81 linhas, hash "
                  f"{hash_fila(args.cenario, raiz)[:16]}, confere")
            return 0
        caminho, digest = escrever(args.cenario, args.semente, raiz)
    except ErroFila as e:
        print(f"[fila] {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"[fila] falha de escrita: {type(e).__name__}", file=sys.stderr)
        return 1
    print(f"[fila] {caminho}: 81 linhas, sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
