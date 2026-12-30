"""Coletor de uma rodada: fila, autorizacao, pre-voo, container e registro.

``--dry-run`` imprime run_id, comando, pre-voo e custo projetado, sem executar
processo, acessar a rede ou escrever em ``runs/``. O modo real exige
autorizacao vinculada a fila e ao protocolo, pre-voo sem ``FALHA``, imagem por
ID e saldo remanescente do teto cumulativo suficiente. Toda recusa ocorre antes
do harness.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

if __package__ in (None, ""):  # `python coleta/coletor.py`
    sys.path.insert(0, str(RAIZ))
    from coleta import (ambiente, autorizar, contrato, custo, eventos, execucao,
                        fila, orcamento, preflight)
    from coleta.adapters import HARNESSES, especificacao, obter
else:
    from . import (ambiente, autorizar, contrato, custo, eventos, execucao,
                   fila, orcamento, preflight)
    from .adapters import HARNESSES, especificacao, obter

COLETOR_VERSAO = "3.2"
MANIFEST_VERSION = "1.1"
TIMEOUT_PADRAO_S = 3600
IGNORAR_COPIA = ("node_modules", "dist", ".git", "__pycache__", "coverage")


def resolver_raiz():
    bruto = os.environ.get("TCC_HARNESSES_RAIZ")
    return Path(bruto).expanduser().resolve() if bruto else RAIZ


def construir_parser():
    parser = argparse.ArgumentParser(
        description="Coleta uma rodada do experimento (fila, pre-voo, teto e container).")
    parser.add_argument("--cenario", required=True, choices=preflight.CENARIOS,
                        help="cenario do protocolo")
    parser.add_argument("--harness", required=True, choices=HARNESSES,
                        help="harness do tratamento")
    parser.add_argument("--modelo", required=True,
                        help="rotulo ou rota em protocolo/modelos-e-versoes.csv")
    parser.add_argument("--prompt", required=True,
                        help="nivel do prompt: P1, P2 ou P3")
    parser.add_argument("--repeticao", required=True, type=int,
                        choices=preflight.REPETICOES,
                        help="repeticao R1, R2 ou R3")
    parser.add_argument("--dry-run", action="store_true",
                        help="valida e imprime sem processo, rede ou escrita em runs/")
    parser.add_argument("--teto", type=float, default=None,
                        help="teto por rodada em USD; so pode reduzir o teto do cenario")
    parser.add_argument("--isolamento", choices=("local", "docker"),
                        default="docker",
                        help="docker (unico aceito no modo real)")
    parser.add_argument("--autorizacao", default=None,
                        help="arquivo de autorizacao fora do Git")
    parser.add_argument("--autorizo-gasto", action="store_true",
                        help="flag historica; sozinha nao autoriza o modo real")
    parser.add_argument("--timeout", type=float, default=TIMEOUT_PADRAO_S,
                        help="timeout do processo do harness em segundos")
    parser.add_argument("--base-commit", default=os.environ.get("TCC_BASE_COMMIT")
                        or "desconhecido")
    return parser


def _args_da_linha(linha):
    return argparse.Namespace(
        cenario=linha["cenario"],
        harness=linha["harness"],
        modelo=linha["rota"],
        prompt=linha["prompt"],
        repeticao=int(linha["repeticao"]),
        dry_run=False,
        teto=None,
        isolamento="docker",
        autorizacao=None,
        autorizo_gasto=False,
        timeout=TIMEOUT_PADRAO_S,
        base_commit=os.environ.get("TCC_BASE_COMMIT") or "desconhecido",
    )


def modelo_cli(harness, modelo_efetivo):
    """Identificador que o CLI recebe. O run_id continua usando a rota."""
    if harness == "opencode":
        return f"tcc/{modelo_efetivo}"
    return modelo_efetivo


def preparar_celula(args, raiz):
    prompt = preflight.normalizar_prompt(args.prompt)
    par = preflight.validar_par(raiz, args.harness, args.modelo)
    info = preflight.resolver_prompt(raiz, args.cenario, prompt)
    criterios = preflight.validar_criterios(raiz, args.cenario, prompt)
    teto_cenario, teto_efetivo = preflight.resolver_teto(
        raiz, args.cenario, args.teto)
    projetado, fonte_custo = preflight.projetar_custo(raiz)
    efetivo = par.get("modelo_efetivo") or par["rota"]
    comando = obter(args.harness).build_command(
        modelo_cli(args.harness, efetivo))
    run_id = fila.nome_run_id(args.cenario, args.harness, par["rota"],
                              prompt, args.repeticao)
    try:
        linhas = fila.carregar(args.cenario, raiz)
        linha = fila.linha_por_run_id(linhas, run_id)
    except fila.ErroFila as e:
        raise preflight.ErroColeta(str(e)) from None
    if (linha["harness"] != args.harness
            or linha["rota"] != par["rota"]
            or linha["prompt"] != prompt
            or int(linha["repeticao"]) != int(args.repeticao)):
        raise preflight.ErroColeta(
            f"linha da fila nao corresponde a celula pedida: {run_id}")
    imagem = preflight.carregar_imagem(raiz)
    roteador = ambiente.ler_roteador(raiz)
    return {
        "cenario": args.cenario,
        "harness": args.harness,
        "par": par,
        "prompt": prompt,
        "prompt_info": info,
        "criterios": criterios,
        "rubric_version": criterios["rubric_version"],
        "comando": comando,
        "run_id": run_id,
        "linha": linha,
        "onda": linha["onda"],
        "ordem": int(linha["ordem"]),
        "teto_cenario": teto_cenario,
        "teto_efetivo": teto_efetivo,
        "custo_projetado": projetado,
        "fonte_custo": fonte_custo,
        "isolamento": args.isolamento,
        "imagem": imagem["referencia"],
        "imagem_id": imagem["id"],
        "starter": Path(raiz) / "fixtures" / f"{args.cenario}-base",
        "roteador": roteador,
        "endpoint": par["endpoint"] or especificacao(args.harness).get("endpoint"),
        "especificacao": especificacao(args.harness),
        "base_commit": getattr(args, "base_commit", "desconhecido"),
        "timeout_s": getattr(args, "timeout", TIMEOUT_PADRAO_S),
    }


def preparar_celula_linha(linha, raiz):
    return preparar_celula(_args_da_linha(linha), raiz)


def _remover_entrada(caminho):
    """Remove arquivo, symlink ou diretorio sem seguir o destino do link."""
    if caminho.is_symlink() or not caminho.is_dir():
        caminho.unlink()
    else:
        shutil.rmtree(caminho)


def _remover_ignorado(caminho):
    try:
        _remover_entrada(caminho)
    except FileNotFoundError:
        return True
    except OSError as e:
        print(f"[coleta] falha ao remover {caminho.name} do snapshot: "
              f"{type(e).__name__}", file=sys.stderr)
        return False
    return True


def limpar_snapshot(diretorio):
    """Remove do snapshot as entradas de ``IGNORAR_COPIA``, em qualquer nivel.

    Symlink e removido como link, sem tocar no destino. Devolve os caminhos
    relativos removidos. Falha de remocao e registrada e nao interrompe a
    rodada; nesse caso a entrada permanece na arvore e entra no hash.
    """
    diretorio = Path(diretorio)
    removidos = []
    for raiz, pastas, arquivos in os.walk(diretorio, topdown=True,
                                         followlinks=False):
        raiz = Path(raiz)
        manter = []
        for nome in pastas:
            alvo = raiz / nome
            if nome not in IGNORAR_COPIA:
                manter.append(nome)
                continue
            if _remover_ignorado(alvo):
                removidos.append(alvo.relative_to(diretorio).as_posix())
            else:
                manter.append(nome)
        pastas[:] = manter
        for nome in arquivos:
            if nome not in IGNORAR_COPIA:
                continue
            alvo = raiz / nome
            if _remover_ignorado(alvo):
                removidos.append(alvo.relative_to(diretorio).as_posix())
    return removidos


def _agora():
    return datetime.now(timezone.utc)


def _fmt_utc(momento):
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _gravar_json(caminho, dados):
    with Path(caminho).open("w", encoding="utf-8", newline="\n") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _sha(caminho):
    return contrato.sha256_arquivo(caminho)


def _observacao(status, exit_code, sinal=None, extra=None):
    partes = []
    if status == "timeout":
        partes.append("timeout do processo do harness")
    elif exit_code is not None:
        partes.append(f"exit_code={exit_code}")
    else:
        partes.append("sem codigo de saida")
    if sinal:
        partes.append(f"sinal={sinal}")
    if extra:
        partes.append(extra)
    return "; ".join(partes)


def classificar_falha(stderr_text, status):
    """Rotulo factual da falha, sem inventar status fora do enum."""
    if status == "timeout":
        return "timeout"
    texto = (stderr_text or "").lower()
    if any(marca in texto for marca in ("429", "rate limit", "quota",
                                        "overloaded", "too many requests")):
        return "erro de provedor (limite de uso)"
    if any(marca in texto for marca in ("401", "403", "unauthorized",
                                        "forbidden", "invalid api key")):
        return "erro de autenticacao do provedor"
    if any(marca in texto for marca in ("econnrefused", "connection refused",
                                        "network is unreachable",
                                        "temporary failure in name resolution")):
        return "erro de rede do provedor"
    return "erro de harness"


def _summary(celula, args, inicio, fim, duracao, status, exit_code,
             tokens=None, custo_usd=None, metodo="nao_coletado",
             observacao=None):
    if status == "completed":
        autonomia = 100
    elif status == "timeout":
        autonomia = 0
    else:
        autonomia = None
    return {
        "run_id": celula["run_id"],
        "cenario": celula["cenario"],
        "harness": celula["par"]["harness_nome"],
        "modelo": celula["par"]["rota"],
        "provedor": celula["par"]["provedor"],
        "prompt": celula["prompt"],
        "repeticao": int(args.repeticao),
        "inicio_utc": _fmt_utc(inicio),
        "fim_utc": _fmt_utc(fim),
        "status_execucao": status,
        "duracao_s": round(float(duracao), 3),
        "tokens_entrada": (tokens or {}).get("entrada"),
        "tokens_saida": (tokens or {}).get("saida"),
        "custo_usd": custo_usd,
        "metodo_custo": metodo,
        "build": None,
        "criterios_aprovados": None,
        "criterios_nao_observados": None,
        "autonomia": autonomia,
        "observacoes": observacao or _observacao(status, exit_code),
    }


def _artefatos(run_dir, nomes):
    dados = {}
    for nome in nomes:
        caminho = Path(run_dir) / nome
        if caminho.is_file():
            dados[nome] = {"sha256": _sha(caminho),
                           "bytes": caminho.stat().st_size}
    return dados


def _preparar_workspace(celula, run_dir, segredos, executores, redigir_fn):
    home = ambiente.preparar_home(run_dir, celula["roteador"],
                                  celula["par"]["modelo_efetivo"]
                                  or celula["par"]["rota"])
    config = ambiente.preparar_config_roteador(run_dir, celula["roteador"])
    padrao = executores.get("preparar")
    if padrao is not None:
        return padrao(run_id=celula["run_id"], imagem=celula["imagem"],
                      workspace=run_dir / "snapshot", home=home,
                      config=config, run_dir=run_dir)
    return execucao.preparar_workspace(
        celula["run_id"], celula["imagem"], run_dir / "snapshot", home,
        config, run_dir, timeout=execucao.TIMEOUT_PREPARACAO_S,
        redigir_fn=redigir_fn)


def _executar_harness(celula, run_dir, env, executores, redigir_fn):
    padrao = executores.get("harness")
    home = run_dir / "home"
    config = run_dir / "tcc"
    if padrao is not None:
        return padrao(run_id=celula["run_id"], imagem=celula["imagem"],
                      workspace=run_dir / "snapshot", home=home,
                      config=config, comando=celula["comando"], env=env,
                      timeout=celula["timeout_s"], run_dir=run_dir)
    return execucao.executar_harness(
        celula["run_id"], celula["imagem"], run_dir / "snapshot", home,
        config, celula["comando"], env, celula["timeout_s"], run_dir,
        redigir_fn=redigir_fn)


def _atribuir_custo(celula, run_dir, inicio, fim, segredos, executores):
    padrao = executores.get("custo")
    fonte = celula["par"].get("roteador") or celula["roteador"]["fonte_custo"]
    if padrao is not None:
        return padrao(run_id=celula["run_id"], inicio_utc=_fmt_utc(inicio),
                      fim_utc=_fmt_utc(fim), fonte=fonte,
                      provedor_declarado=celula["par"]["provedor"],
                      modelo_id=celula["par"]["rota"])
    return custo.atribuir(
        celula["run_id"], _fmt_utc(inicio), _fmt_utc(fim), fonte,
        celula["par"]["provedor"], celula["par"]["rota"],
        management_key=segredos.get("management"),
        api_key=segredos.get("openrouter"),
        estimativa_9router=None)


def _resultado_timeout(resultado):
    return bool(resultado.get("timeout"))


def executar_rodada(celula, args, raiz, autorizacao=None,
                    autorizacao_sha256=None, segredos=None, executores=None,
                    preflight_itens=None):
    """Executa uma rodada completa e devolve 0 (completed) ou 1 (falha)."""
    raiz = Path(raiz)
    executores = dict(executores or {})
    segredos = dict(segredos or {})
    run_dir = raiz / "runs" / celula["run_id"]
    if run_dir.exists():
        print(f"[coleta] rodada ja existe, nao sera sobrescrita: {run_dir}",
              file=sys.stderr)
        return 2
    snapshot = run_dir / "snapshot"
    try:
        run_dir.mkdir(parents=True)
        shutil.copytree(celula["starter"], snapshot,
                        ignore=shutil.ignore_patterns(*IGNORAR_COPIA))
    except OSError as e:
        print(f"[coleta] falha ao preparar workspace: {type(e).__name__}",
              file=sys.stderr)
        shutil.rmtree(run_dir, ignore_errors=True)
        return 2

    item_workspace = preflight.verificar_workspace(
        raiz, celula["cenario"], snapshot)
    print(f"  [{item_workspace.estado}] {item_workspace.nome}: {item_workspace.motivo}")
    if item_workspace.falhou:
        shutil.rmtree(run_dir, ignore_errors=True)
        print("[coleta] workspace recusado; nada foi executado", file=sys.stderr)
        return 2

    workspace_sha256 = contrato.hash_arvore(snapshot)
    starter_sha256 = contrato.hash_arvore(celula["starter"])
    prompt_bytes = celula["prompt_info"]["bytes"]
    try:
        (snapshot / "prompt.txt").write_bytes(prompt_bytes)
        (run_dir / "prompt.txt").write_bytes(prompt_bytes)
    except OSError as e:
        shutil.rmtree(run_dir, ignore_errors=True)
        print(f"[coleta] falha ao gravar prompt.txt: {type(e).__name__}",
              file=sys.stderr)
        return 2
    try:
        prompt_exec_sha256 = _sha(snapshot / "prompt.txt")
    except OSError as e:
        shutil.rmtree(run_dir, ignore_errors=True)
        print(f"[coleta] prompt.txt ilegivel ({type(e).__name__}); "
              "nada foi executado", file=sys.stderr)
        return 2
    if prompt_exec_sha256 != celula["prompt_info"]["sha256"]:
        shutil.rmtree(run_dir, ignore_errors=True)
        print(f"[coleta] prompt executado {prompt_exec_sha256} difere do "
              f"congelado {celula['prompt_info']['sha256']}; nada foi executado",
              file=sys.stderr)
        return 2

    valores = ambiente.valores_sensiveis(segredos)
    redigir_fn = lambda texto: ambiente.redigir(texto, valores)
    env = ambiente.montar_ambiente(celula["roteador"], segredos,
                                   celula["harness"])
    manifest_env = ambiente.manifesto_ambiente(env)

    orcamento.registrar(raiz, "inicio", celula["cenario"], celula["onda"],
                        run_id=celula["run_id"])

    inicio = _agora()
    t0 = time.monotonic()
    status = "failed"
    exit_code = None
    sinal = None
    duracao = 0.0
    tokens = {"entrada": None, "saida": None}
    custo_dados = None
    avisos = []
    preparacao = None
    redacao_ocorrencias = 0

    try:
        preparacao = _preparar_workspace(celula, run_dir, segredos,
                                        executores, redigir_fn)
    except Exception as e:  # falha de infraestrutura vira status failed
        preparacao = {"ok": False, "exit_code": None, "duracao_s": None,
                      "node_version": None, "npm_version": None,
                      "lockfile_sha256": None,
                      "erro": type(e).__name__}

    if not preparacao.get("ok"):
        duracao = float(preparacao.get("duracao_s") or 0.0)
        exit_code = preparacao.get("exit_code")
        (run_dir / "stdout.log").write_text("", encoding="utf-8")
        (run_dir / "stderr.log").write_text(
            "falha de preparacao do workspace\n", encoding="utf-8")
        eventos.gravar(run_dir, celula["harness"], celula["run_id"], "",
                       redigir_fn=redigir_fn)
        custo_dados = custo.montar_custo(
            celula["run_id"], _fmt_utc(inicio), _fmt_utc(_agora()), "indisponivel",
            "nao_coletado", [], None, None, None, None, False,
            "npm ci falhou; harness nao executado")
        custo.escrever(run_dir, custo_dados)
        observacao = ("npm ci falhou" if exit_code is None
                      else f"npm ci falhou; exit_code={exit_code}")
    else:
        try:
            resultado = _executar_harness(celula, run_dir, env, executores,
                                          redigir_fn)
        except Exception as e:
            resultado = {"exit_code": None, "sinal": None, "duracao_s": 0.0,
                         "timeout": False, "erro": type(e).__name__}
        duracao = float(resultado.get("duracao_s") or 0.0)
        exit_code = resultado.get("exit_code")
        sinal = resultado.get("sinal")
        if _resultado_timeout(resultado):
            status = "timeout"
            execucao.remover_conteiner(f"{celula['run_id']}-run")
        elif exit_code == 0:
            status = "completed"
        else:
            status = "failed"
        # Defesa em profundidade: mesmo que o adaptador grave o bruto, os
        # logs finais passam pela redacao antes de qualquer derivacao.
        for nome in ("stdout.log", "stderr.log"):
            caminho_log = run_dir / nome
            if not caminho_log.is_file():
                continue
            try:
                bruto = caminho_log.read_text(encoding="utf-8",
                                              errors="replace")
            except OSError:
                continue
            limpo, ocorrencias = redigir_fn(bruto)
            if ocorrencias:
                redacao_ocorrencias += ocorrencias
                caminho_log.write_text(limpo, encoding="utf-8",
                                       newline="\n")
        try:
            texto_stdout = (run_dir / "stdout.log").read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            texto_stdout = ""
        try:
            texto_stderr = (run_dir / "stderr.log").read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            texto_stderr = ""
        agregado = eventos.gravar(run_dir, celula["harness"], celula["run_id"],
                                  texto_stdout, redigir_fn=redigir_fn)
        tokens = {"entrada": agregado.get("tokens_entrada"),
                  "saida": agregado.get("tokens_saida")}
        custo_dados = _atribuir_custo(celula, run_dir, inicio, _agora(),
                                      segredos, executores)
        custo.escrever(run_dir, custo_dados)
        if custo_dados.get("provedor_divergente"):
            avisos.append("provedor efetivo diverge do declarado")
        if custo_dados.get("ambiguo"):
            avisos.append("atribuicao de custo ambigua")
        if status == "completed" and custo_dados.get("soma_custo_usd") is None:
            avisos.append("gen_id nao capturado; custo oficial indisponivel")
            print("[coleta] gen_id nao capturado pelo hook do 9router; "
                  "rodada sem custo oficial", file=sys.stderr)
        observacao = _observacao(status, exit_code, sinal)
        if status == "failed":
            observacao += "; " + classificar_falha(texto_stderr, status)

    fim = _agora()
    try:
        (snapshot / "prompt.txt").unlink()
    except (FileNotFoundError, OSError):
        pass
    limpar_snapshot(snapshot)
    snapshot_sha256 = contrato.hash_arvore(snapshot)
    snapshot_arquivos = execucao.contar_arquivos(snapshot)

    if custo_dados is not None:
        tokens = {"entrada": custo_dados.get("tokens_entrada"),
                  "saida": custo_dados.get("tokens_saida")}
        custo_usd = custo_dados.get("soma_custo_usd")
        metodo_detalhado = custo_dados.get("metodo") or "nao_coletado"
        if custo_usd is None:
            metodo = "nao_coletado"
        elif metodo_detalhado in contrato.METODOS_CUSTO:
            metodo = metodo_detalhado
        else:
            # O summary so admite o par binario do contrato. O metodo detalhado
            # (oficial_por_geracao) permanece tambem no custo.json.
            metodo = "oficial_por_geracao"
    else:
        custo_usd = None
        metodo = "nao_coletado"

    # Sem evidencia do upstream, o provedor efetivo fica nulo e nao confirmado.
    # So o ``provider_name`` oficial de /generation confirma o provedor; a
    # tabela usageHistory do 9router e apenas estimativa.
    provedor_efetivo = None
    provedor_verificado = False
    if custo_dados is not None:
        observado = custo_dados.get("provedor_observado")
        if observado not in (None, "multiplo"):
            provedor_efetivo = observado
            provedor_verificado = True

    summary = _summary(celula, args, inicio, fim, duracao, status, exit_code,
                       tokens=tokens, custo_usd=custo_usd, metodo=metodo,
                       observacao=observacao)
    if provedor_verificado and provedor_efetivo:
        summary["provedor"] = provedor_efetivo
    try:
        summary = contrato.validar_summary(summary)
    except contrato.ErroContrato as e:
        print(f"[coleta] summary fora do contrato: {e}", file=sys.stderr)
        shutil.rmtree(run_dir, ignore_errors=True)
        return 1
    _gravar_json(run_dir / "summary.json", summary)
    summary_sha256 = _sha(run_dir / "summary.json")
    events_summary_sha256 = _sha(run_dir / "events-summary.json")

    coleta = celula["par"].get("roteador") or celula["roteador"]["fonte_custo"]
    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "collector_version": COLETOR_VERSAO,
        "base_commit": celula.get("base_commit") or "desconhecido",
        "run_id": celula["run_id"],
        "cenario": celula["cenario"],
        "onda": celula["onda"],
        "ordem": celula["ordem"],
        "repeticao": int(args.repeticao),
        "harness": celula["harness"],
        "harness_nome": celula["par"]["harness_nome"],
        "harness_versao": celula["par"].get("versao") or "nao_carimbada",
        "modelo": celula["par"]["modelo"],
        "modelo_id": celula["par"]["rota"],
        "modelo_efetivo": (celula["par"].get("modelo_efetivo")
                           or celula["par"]["rota"]),
        "provedor_declarado": celula["par"]["provedor"],
        "provedor_efetivo": provedor_efetivo,
        "provedor_verificado": provedor_verificado,
        "roteador": coleta,
        "endpoint": celula["endpoint"],
        "ferramentas": list(celula["especificacao"].get("ferramentas") or []),
        "parametros_inferencia": {
            "rotulo_esforco": None,
            "modelo_cli": modelo_cli(celula["harness"],
                                     celula["par"].get("modelo_efetivo")
                                     or celula["par"]["rota"]),
            "observacao": "nao exposto pelo CLI; rotulos nao sao equivalentes",
        },
        "prompt": celula["prompt"],
        "prompt_arquivo": celula["prompt_info"]["arquivo"],
        "prompt_sha256": celula["prompt_info"]["sha256"],
        "prompt_exec_sha256": prompt_exec_sha256,
        "inicio_utc": _fmt_utc(inicio),
        "fim_utc": _fmt_utc(fim),
        "duracao_s": round(duracao, 3),
        "status_execucao": status,
        "exit_code": exit_code,
        "timeout_s": float(celula["timeout_s"]),
        "isolamento": celula["isolamento"],
        "imagem": celula["imagem"],
        "imagem_id": celula["imagem_id"],
        "politica_rede": execucao.REDE_HARNESS,
        "politica_rede_preparacao": execucao.REDE_PREPARACAO,
        "limites_conteiner": dict(execucao.LIMITES),
        "ambiente": manifest_env,
        "starter": f"fixtures/{celula['cenario']}-base",
        "starter_sha256": starter_sha256,
        "lockfile_sha256": (preparacao or {}).get("lockfile_sha256"),
        "node_version": (preparacao or {}).get("node_version"),
        "npm_version": (preparacao or {}).get("npm_version"),
        "npm_ci": {
            "ok": bool((preparacao or {}).get("ok")),
            "exit_code": (preparacao or {}).get("exit_code"),
            "duracao_s": (preparacao or {}).get("duracao_s"),
        },
        "workspace_sha256": workspace_sha256,
        "snapshot_sha256": snapshot_sha256,
        "snapshot_arquivos": snapshot_arquivos,
        "artefatos": {},
        "summary_sha256": summary_sha256,
        "events_summary_sha256": events_summary_sha256,
        "hash_fila": fila.hash_fila(celula["cenario"], raiz),
        "hash_protocolo": autorizar.hash_protocolo(raiz),
        "autorizacao_sha256": autorizacao_sha256 or "",
        "preflight": [
            {"nome": item.nome, "estado": item.estado, "motivo": item.motivo}
            for item in (preflight_itens or [])
        ],
        "custo_teto_usd": celula["teto_efetivo"],
        "custo_projetado_usd": celula["custo_projetado"],
        "custo_oficial_usd": custo_usd,
        "metodo_custo": metodo,
        "avisos": avisos,
        "redacao": {"aplicada": bool(valores),
                    "ocorrencias": redacao_ocorrencias},
    }
    manifest["artefatos"] = _artefatos(
        run_dir, ("prompt.txt", "stdout.log", "stderr.log", "events.jsonl",
                  "events-summary.json", "summary.json", "custo.json",
                  "npm-ci.log", "npm-ci.stderr.log"))
    try:
        contrato.validar_manifesto(manifest)
    except contrato.ErroContrato as e:
        print(f"[coleta] manifesto fora do contrato: {e}", file=sys.stderr)
        shutil.rmtree(run_dir, ignore_errors=True)
        return 1
    _gravar_json(run_dir / "manifest.json", manifest)
    escritos = ("prompt.txt", "summary.json", "manifest.json", "custo.json")
    for nome in escritos:
        try:
            (run_dir / nome).chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        except OSError:
            pass

    orcamento.registrar(
        raiz, "fim", celula["cenario"], celula["onda"],
        run_id=celula["run_id"], custo_usd=custo_usd,
        custo_estimado_usd=(custo_dados or {}).get("custo_estimado_usd"),
        metodo=metodo if custo_usd is not None else "nao_coletado",
        motivo=(custo_dados or {}).get("motivo"))
    if custo_usd is not None and custo_usd > celula["teto_cenario"]:
        orcamento.incidente(
            raiz, celula["cenario"], celula["onda"],
            f"custo oficial US$ {custo_usd:.6f} excedeu o teto por rodada")

    print(f"[coleta] {celula['run_id']}: {status} em {duracao:.3f} s; "
          f"registro em {run_dir}")
    if status == "completed" and custo_usd is None:
        return 1
    return 0 if status == "completed" else 1


def imprimir_cabecalho(celula, args, itens):
    modo = "dry-run" if args.dry_run else "real"
    par = celula["par"]
    print(f"=== coleta ({modo}) ===")
    print(f"run_id: {celula['run_id']}")
    print(f"onda: {celula['onda']} ordem {celula['ordem']}")
    print(f"celula: {celula['cenario']} x {par['harness_nome']} x "
          f"{par['modelo']} ({par['rota']}, {par['provedor']}) x "
          f"{celula['prompt']} x R{args.repeticao}")
    print(f"prompt: {celula['prompt_info']['arquivo']} "
          f"sha256 {celula['prompt_info']['sha256'][:16]}")
    print(f"comando: {celula['comando']}")
    print(f"isolamento: docker (imagem {celula['imagem']}, ID "
          f"{celula['imagem_id'][:19]})")
    print("pre-voo:")
    preflight.imprimir(itens)
    print(f"custo projetado: US$ {celula['custo_projetado']:.6f} "
          f"({celula['fonte_custo']})")
    print(f"teto efetivo: US$ {celula['teto_efetivo']:.2f} "
          f"(cenario US$ {celula['teto_cenario']:.2f})")


def _segredos_para_custo(segredos):
    return {
        "management": segredos.get("management"),
        "openrouter": segredos.get("openrouter"),
    }


def main(argv=None, raiz=None, segredos=None, executores=None,
         autorizacao=None, preflight_itens=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    args = construir_parser().parse_args(argv)
    raiz = Path(raiz).resolve() if raiz is not None else resolver_raiz()

    try:
        celula = preparar_celula(args, raiz)
    except preflight.ErroColeta as e:
        print(f"[coleta] entrada recusada: {e}", file=sys.stderr)
        return 2
    except ambiente.ErroAmbiente as e:
        print(f"[coleta] ambiente recusado: {e}", file=sys.stderr)
        return 2
    except fila.ErroFila as e:
        print(f"[coleta] fila recusada: {e}", file=sys.stderr)
        return 2

    dados_autorizacao = None
    hash_autorizacao = None
    if not args.dry_run:
        if args.isolamento != "docker":
            print("[coleta] modo real aceita apenas --isolamento docker; "
                  "nada foi executado", file=sys.stderr)
            return 2
        if not autorizacao:
            if not args.autorizacao:
                print("[coleta] modo real exige --autorizacao valida; "
                      "--autorizo-gasto sozinho nao autoriza e nada foi executado",
                      file=sys.stderr)
                return 2
            try:
                dados_autorizacao = autorizar.carregar(args.autorizacao)
                autorizar.validar(dados_autorizacao, raiz,
                                  linha=celula["linha"])
            except autorizar.ErroAutorizacao as e:
                print(f"[coleta] autorizacao recusada: {e}", file=sys.stderr)
                return 2
        else:
            dados_autorizacao = autorizacao
            try:
                autorizar.validar(dados_autorizacao, raiz,
                                  linha=celula["linha"])
            except autorizar.ErroAutorizacao as e:
                print(f"[coleta] autorizacao recusada: {e}", file=sys.stderr)
                return 2
            hash_autorizacao = autorizacao.get("_sha256")
        teto_autorizado = float(dados_autorizacao["teto_por_rodada_usd"])
        if celula["custo_projetado"] > teto_autorizado:
            print(f"[coleta] orcamento recusou: projecao US$ "
                  f"{celula['custo_projetado']:.6f} acima do teto autorizado "
                  f"US$ {teto_autorizado:.6f}; nada foi executado",
                  file=sys.stderr)
            return 2
        ok, motivo = orcamento.cabe_no_teto(
            raiz, celula["cenario"],
            min(celula["teto_efetivo"], teto_autorizado))
        if not ok:
            print(f"[coleta] orcamento recusou: {motivo}; nada foi executado",
                  file=sys.stderr)
            return 2
        if segredos is None:
            try:
                segredos = ambiente.carregar_segredos()
            except ambiente.ErroAmbiente as e:
                print(f"[coleta] ambiente recusado: {e}; nada foi executado",
                      file=sys.stderr)
                return 2

    modo = "dry-run" if args.dry_run else "real"
    itens = preflight_itens
    if itens is None:
        itens = preflight.executar(
            args.cenario, args.harness, args.modelo, celula["prompt"],
            args.repeticao, raiz=raiz, modo=modo, workspace=None,
            teto=args.teto, custo_projetado=celula["custo_projetado"],
            isolamento=args.isolamento)

    imprimir_cabecalho(celula, args, itens)

    falhas = [item for item in itens if item.falhou]
    if falhas:
        print(f"resultado: RECUSADO: pre-voo com {len(falhas)} falha(s); "
              "nada foi executado")
        return 2

    if not args.dry_run and args.isolamento == "docker":
        bloqueios = preflight.bloqueios_isolamento(itens)
        if bloqueios:
            print("resultado: RECUSADO: isolamento docker nao verificado: "
                  + "; ".join(f"{i.nome}: {i.motivo}" for i in bloqueios))
            return 2

    if args.dry_run:
        print("resultado: APTO: nenhum processo executado, rede nao acessada, "
              "nada gravado em runs/")
        return 0

    # Consumo atomico imediatamente antes de criar o run dir.
    if autorizacao is None and args.autorizacao:
        try:
            dados_autorizacao, hash_autorizacao = autorizar.consumir(
                args.autorizacao, raiz, linha=celula["linha"])
        except autorizar.ErroAutorizacao as e:
            print(f"[coleta] autorizacao recusada: {e}", file=sys.stderr)
            return 2
    autorizacao_sha256 = hash_autorizacao or autorizar._hash_canonico(
        dados_autorizacao or {})
    return executar_rodada(
        celula, args, raiz, autorizacao=dados_autorizacao,
        autorizacao_sha256=autorizacao_sha256, segredos=segredos,
        executores=executores, preflight_itens=itens)


if __name__ == "__main__":
    sys.exit(main())
