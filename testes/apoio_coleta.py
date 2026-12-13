"""Apoio dos testes de coleta. Nao e executado pela suite como teste."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
from pathlib import Path

from coleta import autorizar, contrato, custo, fila, orcamento, preflight

RAIZ_REPO = Path(__file__).resolve().parent.parent


def raiz_temporaria(destino, cenarios=("site",)):
    destino = Path(destino)
    for pasta in ("protocolo", "prompts", "fixtures", "contrato"):
        origem = RAIZ_REPO / pasta
        if origem.is_dir():
            shutil.copytree(origem, destino / pasta)
    (destino / "coleta").mkdir(parents=True, exist_ok=True)
    shutil.copy2(RAIZ_REPO / "coleta" / "manifest.schema.json",
                 destino / "coleta" / "manifest.schema.json")
    (destino / "dados").mkdir(parents=True, exist_ok=True)
    for cenario in cenarios:
        shutil.copy2(RAIZ_REPO / "dados" / f"fila-{cenario}.csv",
                     destino / "dados" / f"fila-{cenario}.csv")
    return destino


def gravar_json(caminho, dados, ordenado=False):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2,
                  sort_keys=not ordenado)
        f.write("\n")


def gate(destino, cenario="site", aprovado=True):
    caminho = Path(destino) / "protocolo" / "evidencias" / "gates" / f"{cenario}.json"
    gravar_json(caminho, {
        "cenario": cenario,
        "gate_minimo": "APTO" if aprovado else "NAO APTO",
        "rubric_version": "1.0",
        "avaliador_versao": "1.0.0",
        "hash_referencia": "sha256:" + "1" * 64,
        "hash_negativa": "sha256:" + "2" * 64,
        "gerado_em_utc": "2026-11-22T12:00:00Z",
    })
    return caminho


def fechamento(destino, cenario="site"):
    caminho = (Path(destino) / "protocolo" / "evidencias" / "gates"
               / f"fechamento-{cenario}.json")
    gravar_json(caminho, {
        "cenario": cenario,
        "fechado": True,
        "coleta": {"aprovado": True},
        "avaliacao": {"aprovado": True},
        "validacao": {"aprovado": True},
        "csv": {"aprovado": True},
        "relatorio": {"aprovado": True},
    })
    return caminho


def segredos(diretorio=None, valor=None):
    """Cria segredos falsos com permissao 600. Devolve o dicionario."""
    if diretorio is None:
        diretorio = Path(os.environ["TCC_SEGREDOS_DIR"])
    diretorio = Path(diretorio)
    diretorio.mkdir(parents=True, exist_ok=True)
    chave = valor or ("chave-" + "falsa-de-teste")
    dados = {
        "roteador": chave + "-router",
        "openrouter": chave + "-or",
        "management": chave + "-mgmt",
    }
    for nome, conteudo in (("9router.key", dados["roteador"]),
                           ("openrouter.key", dados["openrouter"]),
                           ("openrouter-management.key", dados["management"])):
        caminho = diretorio / nome
        caminho.write_text(conteudo, encoding="utf-8")
        caminho.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return dados


def autorizacao(destino, cenario="site", onda="R1", caminho=None, **kwargs):
    destino = Path(destino)
    caminho = Path(caminho) if caminho else (
        destino / "runs" / "_autorizacoes" / f"{cenario}-{onda}.json")
    dados = autorizar.criar(caminho, cenario, onda, raiz=destino, **kwargs)
    return caminho, dados


def executores_falsos(cenario="site", status="completed", stdout=None,
                      stderr=None, tokens=(100, 50), custo_usd=0.01,
                      provedor_divergente=False, erro_preparacao=False):
    """Adaptadores falsos para o pipeline completo, sem Docker e sem rede."""
    estado = {"preparacoes": 0, "harness": 0}

    def preparar(**kwargs):
        estado["preparacoes"] += 1
        if erro_preparacao:
            return {"ok": False, "exit_code": 1, "duracao_s": 0.1,
                    "node_version": None, "npm_version": None,
                    "lockfile_sha256": None}
        workspace = Path(kwargs["workspace"])
        lock = workspace / "package-lock.json"
        return {
            "ok": True, "exit_code": 0, "duracao_s": 0.2,
            "node_version": "v22.23.5", "npm_version": "10.9.9",
            "lockfile_sha256": contrato.sha256_arquivo(lock)
            if lock.is_file() else None,
        }

    def harness(**kwargs):
        estado["harness"] += 1
        run_dir = Path(kwargs["run_dir"])
        linha = stdout
        if linha is None:
            linha = json.dumps({
                "type": "tool", "part": {
                    "tool": "bash",
                    "state": {"status": "completed",
                              "input": {"command": "npm test"},
                              "exit_code": 0},
                },
            }) + "\n"
        (run_dir / "stdout.log").write_text(linha, encoding="utf-8",
                                             newline="\n")
        (run_dir / "stderr.log").write_text(stderr or "", encoding="utf-8",
                                             newline="\n")
        if status == "timeout":
            return {"exit_code": None, "sinal": 9, "duracao_s": 0.3,
                    "timeout": True, "linhas_stdout": 1, "linhas_stderr": 0}
        codigo = 0 if status == "completed" else 1
        return {"exit_code": codigo, "sinal": None, "duracao_s": 0.3,
                "timeout": False, "linhas_stdout": 1, "linhas_stderr": 0}

    def custo_falso(**kwargs):
        provedor = kwargs["provedor_declarado"]
        if provedor_divergente:
            provedor = "OutroProvedor"
        return custo.montar_custo(
            kwargs["run_id"], kwargs["inicio_utc"], kwargs["fim_utc"],
            "openrouter", "oficial_por_geracao",
            [{"id": "gen-1", "created_at": kwargs["inicio_utc"],
              "model": f"modelo/{kwargs['modelo_id']}",
              "provider_name": provedor, "total_cost": custo_usd,
              "tokens_prompt": tokens[0], "tokens_completion": tokens[1],
              "ambiguo": False, "metodo_atribuicao": "gen_id_capturado"}],
            custo_usd, None, tokens[0], tokens[1], False, None,
            provedor_observado=provedor,
            provedor_divergente=provedor_divergente)

    return {"preparar": preparar, "harness": harness, "custo": custo_falso,
            "estado": estado}


def itens_ok():
    return [
        preflight.Item("daemon docker", preflight.OK, "mock"),
        preflight.Item("imagem do harness", preflight.OK, "mock"),
        preflight.Item("plataforma Linux", preflight.OK, "mock"),
        preflight.Item("compatibilidade do par", preflight.OK, "mock"),
        preflight.Item("portao do avaliador", preflight.OK, "mock"),
        preflight.Item("roteador alcancavel", preflight.OK, "mock"),
        preflight.Item("rede do harness", preflight.OK, "mock"),
        preflight.Item("conteineres residuais", preflight.OK, "mock"),
    ]


def contagem_arvore(raiz):
    dados = {}
    for caminho in Path(raiz).rglob("*"):
        if caminho.is_file():
            dados[str(caminho)] = hashlib.sha256(
                caminho.read_bytes()).hexdigest()
    return dados
