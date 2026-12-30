"""Executor de fila: uma onda de 27 rodadas, em ordem, com parada segura.

Seleciona apenas linhas pendentes, respeita a ordem da fila, registra o status
em ``runs/_fila/status.jsonl`` e para por orcamento, autorizacao, incidente ou
rodada concluida sem custo oficial. Rodada ``failed`` ou ``timeout`` e
registrada e a fila continua; rodada ``completed`` sem ``custo_usd`` para a
onda, porque o dado de custo falta mesmo com o processo concluido.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):  # `python coleta/executar_fila.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from coleta import ambiente, autorizar, coletor, fila, orcamento, preflight
else:
    from . import ambiente, autorizar, coletor, fila, orcamento, preflight

RAIZ = Path(__file__).resolve().parent.parent


class ErroFilaExecucao(Exception):
    """Parada por autorizacao, orcamento, corrupcao ou incidente."""


def caminho_status(raiz=None):
    return Path(raiz or RAIZ) / "runs" / "_fila" / "status.jsonl"


def ler_status(raiz=None):
    caminho = caminho_status(raiz)
    if not caminho.is_file():
        return []
    registros = []
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        if not linha.strip():
            continue
        try:
            registro = json.loads(linha)
        except json.JSONDecodeError:
            raise ErroFilaExecucao("status.jsonl com linha invalida") from None
        if isinstance(registro, dict):
            registros.append(registro)
    return registros


def registrar_status(raiz, linha, status, exit_code=None, motivo=None):
    caminho = caminho_status(raiz)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    registro = {
        "ts_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cenario": linha["cenario"],
        "onda": linha["onda"],
        "ordem": int(linha["ordem"]),
        "run_id": linha["run_id"],
        "status": status,
        "exit_code": exit_code,
        "motivo": motivo,
    }
    with orcamento.travar(caminho.with_name(caminho.name + ".lock")):
        with caminho.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(registro, ensure_ascii=False,
                               sort_keys=True) + "\n")
    return registro


def _concluidas(raiz):
    return {registro.get("run_id") for registro in ler_status(raiz)
            if registro.get("status") in ("completed", "failed", "timeout")}


def pendentes(linhas, raiz):
    """Linhas sem run dir e sem status. Run dir sem status e corrupcao."""
    concluidas = _concluidas(raiz)
    saida = []
    for linha in linhas:
        run_dir = Path(raiz) / "runs" / linha["run_id"]
        if run_dir.exists():
            if linha["run_id"] not in concluidas:
                raise ErroFilaExecucao(
                    f"run dir existe sem status: {linha['run_id']}")
            continue
        if linha["run_id"] in concluidas:
            continue
        saida.append(linha)
    return saida


def _status_do_summary(run_dir):
    caminho = Path(run_dir) / "summary.json"
    try:
        summary = json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, None
    except (OSError, json.JSONDecodeError):
        return "failed", None
    return summary.get("status_execucao"), None


def construir_parser():
    parser = argparse.ArgumentParser(
        description="Executa uma onda da fila de um cenario.")
    parser.add_argument("--cenario", required=True, choices=preflight.CENARIOS)
    parser.add_argument("--onda", required=True, choices=("R1", "R2", "R3"))
    parser.add_argument("--autorizacao", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--timeout", type=float,
                        default=coletor.TIMEOUT_PADRAO_S)
    parser.add_argument("--base-commit",
                        default=__import__("os").environ.get("TCC_BASE_COMMIT")
                        or "desconhecido")
    parser.add_argument("--raiz", default=None)
    return parser


def main(argv=None, raiz=None, segredos=None, executores=None,
         autorizacao=None, preflight_itens=None):
    args = construir_parser().parse_args(argv)
    raiz = Path(raiz).resolve() if raiz is not None else Path(
        args.raiz).resolve() if args.raiz else RAIZ

    try:
        linhas = fila.carregar(args.cenario, raiz)
        da_onda = fila.linhas_da_onda(linhas, args.onda)
        restantes = pendentes(da_onda, raiz)
    except (fila.ErroFila, ErroFilaExecucao) as e:
        print(f"[fila] {e}", file=sys.stderr)
        return 2

    if args.dry_run:
        print(f"[fila] {args.cenario} {args.onda}: "
              f"{len(restantes)} de {len(da_onda)} pendentes")
        for linha in restantes:
            print(f"  {linha['ordem']:>2} {linha['run_id']}")
        print("resultado: dry-run; nenhum processo executado, "
              "nenhuma escrita em runs/")
        return 0

    if not restantes:
        print(f"[fila] {args.cenario} {args.onda}: nenhuma linha pendente")
        return 0

    if len(restantes) != len(da_onda):
        print(f"[fila] {len(da_onda) - len(restantes)} linha(s) da onda ja "
              f"concluida(s); seguindo apenas com as pendentes")

    dados = autorizacao
    hash_autorizacao = None
    if dados is None:
        if not args.autorizacao:
            print("[fila] modo real exige --autorizacao valida; nada foi executado",
                  file=sys.stderr)
            return 2
        try:
            dados, hash_autorizacao = autorizar.consumir(
                args.autorizacao, raiz, linha=restantes[0])
        except autorizar.ErroAutorizacao as e:
            print(f"[fila] autorizacao recusada: {e}", file=sys.stderr)
            return 2
    else:
        hash_autorizacao = hash_autorizacao or autorizar._hash_canonico(dados)
    try:
        autorizar.validar(dados, raiz, linha=restantes[0])
    except autorizar.ErroAutorizacao as e:
        print(f"[fila] autorizacao recusada: {e}", file=sys.stderr)
        return 2
    if segredos is None:
        try:
            segredos = ambiente.carregar_segredos()
        except ambiente.ErroAmbiente as e:
            print(f"[fila] ambiente recusado: {e}; nada foi executado",
                  file=sys.stderr)
            return 2

    houve_falha = False
    teto_autorizado = float(dados["teto_por_rodada_usd"])
    for linha in restantes:
        try:
            celula = coletor.preparar_celula_linha(linha, raiz)
        except (preflight.ErroColeta, fila.ErroFila,
                ambiente.ErroAmbiente) as e:
            registrar_status(raiz, linha, "parada", motivo=str(e))
            orcamento.parar(raiz, args.cenario, args.onda, str(e),
                            run_id=linha["run_id"])
            print(f"[fila] parada por entrada: {e}", file=sys.stderr)
            return 2
        celula["base_commit"] = args.base_commit
        if celula["custo_projetado"] > teto_autorizado:
            motivo = (f"projecao US$ {celula['custo_projetado']:.6f} acima "
                      f"do teto autorizado US$ {teto_autorizado:.6f}")
            registrar_status(raiz, linha, "parada", motivo=motivo)
            orcamento.parar(raiz, args.cenario, args.onda, motivo,
                            run_id=linha["run_id"])
            print(f"[fila] parada por orcamento: {motivo}", file=sys.stderr)
            return 2
        ok, motivo = orcamento.cabe_no_teto(
            raiz, args.cenario,
            min(celula["teto_efetivo"], teto_autorizado))
        if not ok:
            registrar_status(raiz, linha, "parada", motivo=motivo)
            orcamento.parar(raiz, args.cenario, args.onda, motivo,
                            run_id=linha["run_id"])
            print(f"[fila] parada por orcamento: {motivo}", file=sys.stderr)
            return 2
        itens = preflight_itens
        if itens is None:
            itens = preflight.executar(
                linha["cenario"], linha["harness"], linha["rota"],
                linha["prompt"], int(linha["repeticao"]), raiz=raiz,
                modo="real", workspace=None, teto=None,
                custo_projetado=celula["custo_projetado"],
                isolamento="docker")
        falhas = [item for item in itens if item.falhou]
        if falhas:
            motivo = "; ".join(f"{item.nome}: {item.motivo}"
                               for item in falhas)
            registrar_status(raiz, linha, "parada", motivo=motivo)
            orcamento.parar(raiz, args.cenario, args.onda, motivo,
                            run_id=linha["run_id"])
            print(f"[fila] parada por pre-voo: {motivo}", file=sys.stderr)
            return 2
        bloqueios = preflight.bloqueios_isolamento(itens)
        if bloqueios:
            motivo = "; ".join(f"{item.nome}: {item.motivo}"
                               for item in bloqueios)
            registrar_status(raiz, linha, "parada", motivo=motivo)
            orcamento.parar(raiz, args.cenario, args.onda, motivo,
                            run_id=linha["run_id"])
            print(f"[fila] parada por isolamento: {motivo}", file=sys.stderr)
            return 2
        args_linha = coletor._args_da_linha(linha)
        args_linha.timeout = args.timeout
        args_linha.base_commit = args.base_commit
        codigo = coletor.executar_rodada(
            celula, args_linha, raiz, autorizacao=dados,
            autorizacao_sha256=hash_autorizacao, segredos=segredos,
            executores=executores, preflight_itens=itens)
        if codigo == 2:
            registrar_status(raiz, linha, "parada",
                             motivo="recusa do coletor antes do harness")
            orcamento.parar(raiz, args.cenario, args.onda,
                            "recusa do coletor antes do harness",
                            run_id=linha["run_id"])
            return 2
        status, _ = _status_do_summary(raiz / "runs" / linha["run_id"])
        status = status or ("completed" if codigo == 0 else "failed")
        registrar_status(raiz, linha, status, exit_code=codigo)
        try:
            summary = json.loads((raiz / "runs" / linha["run_id"]
                                  / "summary.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            summary = {}
        custo_run = summary.get("custo_usd")
        if status == "completed" and custo_run is None:
            motivo = "gen_id nao capturado; custo oficial ausente"
            orcamento.parar(raiz, args.cenario, args.onda, motivo,
                            run_id=linha["run_id"])
            print(f"[fila] parada por custo ausente: {motivo}",
                  file=sys.stderr)
            return 2
        limite_run = min(teto_autorizado,
                         float(celula["teto_cenario"]))
        if custo_run is not None and float(custo_run) > limite_run:
            motivo = (f"custo oficial US$ {float(custo_run):.6f} excedeu o "
                      f"teto por rodada US$ {limite_run:.6f}")
            orcamento.parar(raiz, args.cenario, args.onda, motivo,
                            run_id=linha["run_id"])
            print(f"[fila] parada por custo: {motivo}", file=sys.stderr)
            return 2
        if status in ("failed", "timeout"):
            houve_falha = True
    return 1 if houve_falha else 0


if __name__ == "__main__":
    sys.exit(main())
