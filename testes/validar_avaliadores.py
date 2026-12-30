#!/usr/bin/env python3
"""Runner da matriz de validacao dos avaliadores.

Executa as entradas declaradas em contrato/validacao/<cenario>.json, compara o
vetor observado com o vetor esperado, roda cada entrada duas vezes e calcula as
metricas do plano. Grava evidencia em
protocolo/evidencias/avaliacao/<cenario>/<timestamp>/ sem sobrescrever pasta.

Codigos de saida: 0 quando todos os limites selecionados passam, 1 quando ha
falha de validacao e 2 quando falta ferramenta, referencia, corpus ou
autorizacao.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

RAIZ_PADRAO = Path(__file__).resolve().parent.parent

IDS = {
    "site": [f"S{i:02d}" for i in range(1, 11)],
    "jogo": [f"J{i:02d}" for i in range(1, 11)],
    "app": [f"A{i:02d}" for i in range(1, 11)],
}
ESTADOS = {"PASS", "FAIL", "NAO_OBSERVADO", "ERRO_AVALIADOR"}
CLASSES = {
    "referencia",
    "negativa",
    "variante_semantica",
    "mutante_codigo",
    "nao_observacao",
    "erro_avaliador",
    "implementacao_parcial",
    "legado",
}
TAXONOMIAS = {
    "omissao",
    "comissao",
    "valor_errado",
    "ordem_ou_tempo_errado",
    "persistencia_ou_estado_errado",
    "afordancia_errada",
}
OPERADORES = {
    "negar_condicao",
    "trocar_limite",
    "remover_chamada",
    "trocar_ramo",
    "alterar_constante",
    "ignorar_retorno",
}
STATUS = {"aprovada", "descartada", "triagem", "legado"}
# `README.md` e `auditoria.json` sao metadados e ficam fora do hash para que o
# registro nao dependa do proprio valor que registra. O hash cobre o conteudo
# executavel da referencia ou da fixture.
EXCLUIR_ARVORE = {
    "node_modules",
    "dist",
    ".git",
    "coverage",
    "playwright-report",
    "README.md",
    "auditoria.json",
}
SAIDA_ESPERADA = {"zero", "diferente_de_zero"}


class FalhaMatrix(Exception):
    pass


class Bloqueado(Exception):
    pass


def agora_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def ler_json(caminho: Path):
    return json.loads(caminho.read_text(encoding="utf-8"))


def sha256_arquivo(caminho: Path) -> str:
    resumo = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            resumo.update(bloco)
    return resumo.hexdigest()


def hash_arvore(caminho: Path) -> str:
    raiz = caminho.resolve()
    resumo = hashlib.sha256()
    itens = sorted(
        raiz.rglob("*"),
        key=lambda item: item.relative_to(raiz).as_posix(),
    )
    for item in itens:
        relativo = item.relative_to(raiz)
        if any(parte in EXCLUIR_ARVORE for parte in relativo.parts):
            continue
        if not item.is_file():
            continue
        dados = item.read_bytes()
        resumo.update(relativo.as_posix().encode("utf-8"))
        resumo.update(b"\0")
        resumo.update(str(len(dados)).encode("ascii"))
        resumo.update(b"\0")
        resumo.update(dados)
    return resumo.hexdigest()


def copiar_arvore(origem: Path, destino: Path) -> None:
    shutil.copytree(
        origem,
        destino,
        ignore=shutil.ignore_patterns(*EXCLUIR_ARVORE),
    )


def _ids_do_cenario(cenario: str):
    return IDS[cenario]


def _alvos(entrada):
    criterio = entrada.get("criterio_alvo")
    if criterio is None:
        return []
    if isinstance(criterio, list):
        return [str(item) for item in criterio]
    return [str(criterio)]


def validar_matriz(dados, cenario: str) -> None:
    if not isinstance(dados, dict):
        raise FalhaMatrix("matriz nao e objeto")
    for campo in (
        "cenario",
        "matrix_version",
        "rubric_version",
        "evaluator_version",
        "reference_version",
        "reference_path",
        "reference_sha256",
        "gerado_em",
        "entradas",
    ):
        if campo not in dados:
            raise FalhaMatrix(f"campo obrigatorio ausente: {campo}")
    if dados["cenario"] != cenario:
        raise FalhaMatrix(f"cenario da matriz {dados['cenario']} difere de {cenario}")
    if not isinstance(dados["entradas"], list) or not dados["entradas"]:
        raise FalhaMatrix("matriz sem entradas")
    ids = _ids_do_cenario(cenario)
    vistos = set()
    for entrada in dados["entradas"]:
        if not isinstance(entrada, dict):
            raise FalhaMatrix("entrada nao e objeto")
        for campo in (
            "id",
            "classe",
            "criterio_alvo",
            "fixture",
            "vetor_esperado",
            "acoplamento_declarado",
            "justificativa",
            "saida_esperada",
            "status",
        ):
            if campo not in entrada:
                raise FalhaMatrix(f"entrada sem campo {campo}: {entrada.get('id')}")
        identificador = entrada["id"]
        if identificador in vistos:
            raise FalhaMatrix(f"id repetido: {identificador}")
        vistos.add(identificador)
        if entrada["classe"] not in CLASSES:
            raise FalhaMatrix(f"classe invalida em {identificador}: {entrada['classe']}")
        if entrada["status"] not in STATUS:
            raise FalhaMatrix(f"status invalido em {identificador}: {entrada['status']}")
        if entrada["saida_esperada"] not in SAIDA_ESPERADA:
            raise FalhaMatrix(f"saida_esperada invalida em {identificador}")
        vetor = entrada["vetor_esperado"]
        if not isinstance(vetor, dict) or list(vetor) != ids:
            raise FalhaMatrix(f"vetor esperado incompleto ou fora de ordem em {identificador}")
        for chave, estado in vetor.items():
            if estado not in ESTADOS:
                raise FalhaMatrix(f"estado invalido em {identificador}: {chave}={estado}")
        acoplamento = entrada["acoplamento_declarado"]
        if not isinstance(acoplamento, list):
            raise FalhaMatrix(f"acoplamento_declarado nao e lista em {identificador}")
        for critico in acoplamento:
            if critico not in ids:
                raise FalhaMatrix(f"acoplamento com id invalido em {identificador}")
            if vetor.get(critico) == "PASS":
                raise FalhaMatrix(f"acoplamento {critico} declarado como PASS em {identificador}")
        fixture = entrada["fixture"]
        if not isinstance(fixture, dict) or "tipo" not in fixture:
            raise FalhaMatrix(f"fixture invalida em {identificador}")
        if fixture["tipo"] not in {"referencia", "diretorio", "patch", "alvo_invalido", "timeout"}:
            raise FalhaMatrix(f"tipo de fixture invalido em {identificador}")
        if entrada["classe"] == "variante_semantica":
            if entrada.get("taxonomia") not in TAXONOMIAS:
                raise FalhaMatrix(f"taxonomia invalida em {identificador}")
        if entrada["classe"] == "mutante_codigo":
            if entrada.get("operador") not in OPERADORES:
                raise FalhaMatrix(f"operador invalido em {identificador}")
        if entrada["classe"] in {"variante_semantica", "mutante_codigo"}:
            if len(_alvos(entrada)) != 1:
                raise FalhaMatrix(f"{identificador} deve ter um unico criterio alvo")
            if _alvos(entrada)[0] not in ids:
                raise FalhaMatrix(f"criterio alvo invalido em {identificador}")
        if entrada["classe"] == "erro_avaliador":
            if entrada["saida_esperada"] != "diferente_de_zero":
                raise FalhaMatrix(f"entrada de erro deve exigir saida diferente de zero: {identificador}")
        elif entrada["saida_esperada"] != "zero":
            raise FalhaMatrix(f"entrada normal deve exigir saida zero: {identificador}")


def carregar_matriz(raiz: Path, cenario: str):
    caminho = raiz / "contrato" / "validacao" / f"{cenario}.json"
    if not caminho.exists():
        raise Bloqueado(f"matriz ausente: {caminho}")
    dados = ler_json(caminho)
    validar_matriz(dados, cenario)
    return caminho, dados


def selecionar_entradas(dados, gate: str):
    aprovadas = [entrada for entrada in dados["entradas"] if entrada["status"] == "aprovada"]
    if gate == "vref":
        referencia = [entrada for entrada in aprovadas if entrada["classe"] == "referencia"]
        if not referencia:
            raise FalhaMatrix("matriz sem entrada de referencia aprovada")
        return referencia
    if gate == "v1":
        base = [entrada for entrada in aprovadas if entrada["classe"] in {"referencia", "negativa"}]
        escolhidas = []
        for criterio in _ids_do_cenario(dados["cenario"]):
            candidatas = [
                entrada for entrada in aprovadas
                if entrada["classe"] == "variante_semantica"
                and _alvos(entrada) == [criterio]
            ]
            if not candidatas:
                raise FalhaMatrix(f"gate v1 sem variante aprovada para {criterio}")
            escolhidas.append(sorted(candidatas, key=lambda item: item["id"])[0])
        return base + escolhidas
    if gate == "v2":
        return aprovadas
    raise FalhaMatrix(f"gate invalido: {gate}")


def verificar_fixture(raiz: Path, dados, entrada, alvo: Path, tmp: Path):
    fixture = entrada["fixture"]
    tipo = fixture["tipo"]
    if tipo == "alvo_invalido":
        return tmp / "alvo-inexistente"

    if tipo == "referencia":
        origem = raiz / dados["reference_path"]
        if not origem.is_dir():
            raise Bloqueado(f"referencia ausente: {origem}")
        atual = hash_arvore(origem)
        if atual != dados["reference_sha256"]:
            raise FalhaMatrix(
                f"hash da referencia divergente: {atual} != {dados['reference_sha256']}"
            )
        copiar_arvore(origem, alvo)
        return alvo

    base = raiz / fixture.get("base", dados["reference_path"])
    if not base.is_dir():
        raise Bloqueado(f"base da fixture ausente: {base}")

    if tipo == "diretorio":
        esperado = fixture.get("sha256")
        if not esperado:
            raise FalhaMatrix(f"fixture por diretorio sem sha256: {entrada['id']}")
        atual = hash_arvore(base)
        if atual != esperado:
            raise FalhaMatrix(
                f"hash do diretorio divergente em {entrada['id']}: {atual} != {esperado}"
            )
        copiar_arvore(base, alvo)
        return alvo

    copiar_arvore(base, alvo)

    if tipo == "timeout":
        return alvo

    patch_relativo = fixture.get("patch")
    if not patch_relativo:
        raise FalhaMatrix(f"fixture por patch sem caminho: {entrada['id']}")
    patch = raiz / patch_relativo
    if not patch.is_file():
        raise Bloqueado(f"patch ausente: {patch}")
    esperado = fixture.get("sha256")
    atual = sha256_arquivo(patch)
    if not esperado or atual != esperado:
        raise FalhaMatrix(
            f"hash do patch divergente em {entrada['id']}: {atual} != {esperado}"
        )
    verificacao = subprocess.run(
        ["git", "apply", "--check", "-p1", str(patch)],
        cwd=str(alvo),
        capture_output=True,
        text=True,
    )
    if verificacao.returncode != 0:
        raise FalhaMatrix(
            f"patch nao aplica em {entrada['id']}: {verificacao.stderr.strip()}"
        )
    aplicacao = subprocess.run(
        ["git", "apply", "-p1", str(patch)],
        cwd=str(alvo),
        capture_output=True,
        text=True,
    )
    if aplicacao.returncode != 0:
        raise FalhaMatrix(
            f"falha ao aplicar patch em {entrada['id']}: {aplicacao.stderr.strip()}"
        )
    return alvo


def comando_avaliador(raiz: Path, cenario: str, override):
    if override:
        return Path(override).resolve()
    return raiz / "avaliacao" / cenario / "rodar.mjs"


def executar_avaliador(raiz, cenario, avaliador, alvo, saida, run_id, timeout_ms, log):
    comando = [
        "node",
        str(avaliador),
        "--alvo",
        str(alvo),
        "--saida",
        str(saida),
        "--run-id",
        run_id,
    ]
    if timeout_ms:
        comando.extend(["--timeout", str(timeout_ms)])
    log.append(" ".join(comando))
    processo = subprocess.run(
        comando,
        cwd=str(raiz / "avaliacao" / cenario),
        capture_output=True,
        text=True,
        timeout=1800,
    )
    saida.parent.mkdir(parents=True, exist_ok=True)
    (saida.parent / "stdout.txt").write_text(processo.stdout, encoding="utf-8")
    (saida.parent / "stderr.txt").write_text(processo.stderr, encoding="utf-8")
    preparo = saida.with_suffix(".preparo.json")
    if preparo.exists():
        shutil.move(str(preparo), str(saida.parent / "preparo.json"))
    return processo


def vetor_de(test_results):
    return {item["id"]: item["estado"] for item in test_results["criterios"]}


def validar_resultado(test_results, cenario, esquema):
    if str(RAIZ_PADRAO) not in sys.path:
        sys.path.insert(0, str(RAIZ_PADRAO))
    from consolidar import consolidar as contrato

    contrato.validar_test_results(test_results, esquema)
    ids = _ids_do_cenario(cenario)
    obtidos = [item["id"] for item in test_results["criterios"]]
    if obtidos != ids:
        raise FalhaMatrix(f"test-results fora do protocolo: {obtidos}")


def ambiente(raiz: Path) -> dict:
    def versao(comando):
        try:
            resultado = subprocess.run(comando, capture_output=True, text=True, timeout=30)
            return resultado.stdout.strip().splitlines()[-1] if resultado.stdout.strip() else None
        except Exception:
            return None

    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(raiz), capture_output=True, text=True, timeout=30
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--short"], cwd=str(raiz), capture_output=True, text=True, timeout=30
        ).stdout.strip().splitlines()
    except Exception:
        commit = None
        status = []
    disco = shutil.disk_usage(str(raiz))
    chromium = sorted(
        caminho.name for caminho in (Path.home() / ".cache" / "ms-playwright").glob("chromium-*")
    )
    return {
        "host": socket.gethostname(),
        "sistema": platform.system(),
        "python": platform.python_version(),
        "node": versao(["node", "-v"]),
        "npm": versao(["npm", "-v"]),
        "playwright": versao(["npx", "playwright", "--version"]),
        "chromium": chromium,
        "commit": commit,
        "git_status": status,
        "disco_livre_bytes": disco.free,
        "instante_utc": agora_utc(),
    }


def recalcular_metricas(cenario, entradas, execucoes):
    ids = _ids_do_cenario(cenario)
    metricas = {
        "cenario": cenario,
        "instante_utc": agora_utc(),
        "sensibilidade": {},
        "especificidade": {},
        "sensibilidade_geral": None,
        "especificidade_geral": None,
        "concordancia_exata": None,
        "determinismo": None,
        "disciplina_nao_observacao": None,
        "disciplina_erro": None,
        "cobertura": 0,
        "cobertura_por_criterio": {},
    }

    validas = [
        entrada for entrada in entradas
        if entrada["classe"] in {"variante_semantica", "mutante_codigo"}
        and entrada["status"] == "aprovada"
    ]

    total_detectadas = 0
    total_validas = 0
    for criterio in ids:
        alvo = [entrada for entrada in validas if _alvos(entrada) == [criterio]]
        detectadas = 0
        for entrada in alvo:
            execucao = execucoes.get(entrada["id"])
            if execucao and execucao["run1"].get(criterio) == "FAIL":
                detectadas += 1
        metricas["sensibilidade"][criterio] = {
            "detectadas": detectadas,
            "validas": len(alvo),
            "valor": (detectadas / len(alvo)) if alvo else None,
        }
        total_detectadas += detectadas
        total_validas += len(alvo)

    metricas["sensibilidade_geral"] = (
        total_detectadas / total_validas if total_validas else None
    )

    total_especificidade_ok = 0
    total_especificidade = 0
    for criterio in ids:
        avaliados = 0
        aprovados = 0
        for entrada in entradas:
            if entrada["status"] != "aprovada":
                continue
            if entrada["classe"] == "legado":
                continue
            if entrada["vetor_esperado"].get(criterio) != "PASS":
                continue
            execucao = execucoes.get(entrada["id"])
            if not execucao:
                continue
            avaliados += 1
            if execucao["run1"].get(criterio) == "PASS":
                aprovados += 1
        metricas["especificidade"][criterio] = {
            "aprovados": aprovados,
            "avaliados": avaliados,
            "valor": (aprovados / avaliados) if avaliados else None,
        }
        total_especificidade_ok += aprovados
        total_especificidade += avaliados

    metricas["especificidade_geral"] = (
        total_especificidade_ok / total_especificidade if total_especificidade else None
    )

    executadas = [entrada for entrada in entradas if entrada["id"] in execucoes]
    exatas = 0
    deterministicas = 0
    for entrada in executadas:
        execucao = execucoes[entrada["id"]]
        if (
            execucao["run1"] == entrada["vetor_esperado"]
            and execucao.get("saida_esperada_ok")
        ):
            exatas += 1
        if execucao["run1"] == execucao["run2"]:
            deterministicas += 1
    metricas["concordancia_exata"] = exatas / len(executadas) if executadas else None
    metricas["determinismo"] = deterministicas / len(executadas) if executadas else None

    casos_nao = [
        entrada for entrada in executadas if entrada["classe"] == "nao_observacao"
    ]
    corretos_nao = 0
    for entrada in casos_nao:
        execucao = execucoes[entrada["id"]]
        esperados = [
            criterio for criterio, estado in entrada["vetor_esperado"].items()
            if estado == "NAO_OBSERVADO"
        ]
        if esperados and all(execucao["run1"].get(criterio) == "NAO_OBSERVADO" for criterio in esperados):
            corretos_nao += 1
    metricas["disciplina_nao_observacao"] = (
        corretos_nao / len(casos_nao) if casos_nao else None
    )

    casos_erro = [
        entrada for entrada in executadas if entrada["classe"] == "erro_avaliador"
    ]
    corretos_erro = 0
    for entrada in casos_erro:
        execucao = execucoes[entrada["id"]]
        esperados = [
            criterio for criterio, estado in entrada["vetor_esperado"].items()
            if estado == "ERRO_AVALIADOR"
        ]
        if (
            esperados
            and all(execucao["run1"].get(criterio) == "ERRO_AVALIADOR" for criterio in esperados)
            and not execucao.get("saida1_ok")
            and not execucao.get("saida2_ok")
        ):
            corretos_erro += 1
    metricas["disciplina_erro"] = corretos_erro / len(casos_erro) if casos_erro else None

    cobertos = 0
    for criterio in ids:
        variantes = [
            entrada for entrada in validas
            if entrada["classe"] == "variante_semantica" and _alvos(entrada) == [criterio]
        ]
        mutantes = [
            entrada for entrada in validas
            if entrada["classe"] == "mutante_codigo" and _alvos(entrada) == [criterio]
        ]
        completo = len(variantes) >= 5 and len(mutantes) >= 3
        metricas["cobertura_por_criterio"][criterio] = {
            "variantes": len(variantes),
            "mutantes": len(mutantes),
            "coberto": completo,
        }
        if completo:
            cobertos += 1
    metricas["cobertura"] = cobertos

    return metricas


def limites_do_gate(gate, metricas):
    problemas = []
    if gate == "vref":
        return problemas
    if metricas["determinismo"] != 1.0:
        problemas.append(f"determinismo {metricas['determinismo']}")
    if metricas["concordancia_exata"] != 1.0:
        problemas.append(f"concordancia exata {metricas['concordancia_exata']}")
    if gate == "v2":
        for criterio, dados in metricas["sensibilidade"].items():
            if dados["valor"] != 1.0:
                problemas.append(f"sensibilidade {criterio}: {dados['valor']}")
        for criterio, dados in metricas["especificidade"].items():
            if dados["valor"] != 1.0:
                problemas.append(f"especificidade {criterio}: {dados['valor']}")
        if metricas["disciplina_nao_observacao"] != 1.0:
            problemas.append(
                f"disciplina de nao observacao {metricas['disciplina_nao_observacao']}"
            )
        if metricas["disciplina_erro"] != 1.0:
            problemas.append(f"disciplina de erro {metricas['disciplina_erro']}")
        if metricas["cobertura"] != 10:
            problemas.append(f"cobertura {metricas['cobertura']}/10")
    return problemas


def vetor_antigo(caminho: Path):
    """Le o test-results da etapa 1 e converte para os quatro estados."""
    if not caminho.is_file():
        return None
    try:
        dados = ler_json(caminho)
    except json.JSONDecodeError:
        return None
    vetor = {}
    for item in dados.get("criterios", []):
        identificador = item.get("id")
        if identificador not in IDS["site"]:
            continue
        if item.get("estado") in ESTADOS:
            vetor[identificador] = item["estado"]
        elif item.get("passou") in (0, 1):
            vetor[identificador] = "PASS" if item["passou"] == 1 else "FAIL"
    return vetor if len(vetor) == 10 else None


def executar_corpus(raiz, cenario, avaliador, corpus_dir: Path, pasta: Path, timeout_ms=None):
    """Executa o avaliador sobre o corpus real e compara com o vetor antigo.

    O vetor antigo nao e oraculo: a comparacao e sinal para investigacao. O
    corpus e executado uma vez por versao do avaliador.
    """
    if not corpus_dir.is_dir():
        raise Bloqueado(f"corpus ausente: {corpus_dir}")
    rodadas = sorted(
        caminho for caminho in corpus_dir.iterdir()
        if caminho.is_dir() and (caminho / "source-snapshot").is_dir()
    )
    if not rodadas:
        raise Bloqueado(f"corpus sem source-snapshot: {corpus_dir}")

    destino = pasta / "corpus"
    destino.mkdir(parents=True, exist_ok=True)
    registros = []
    log = []
    for indice, rodada in enumerate(rodadas, start=1):
        identificador = f"CORPUS-{cenario.upper()}-{indice:02d}-P1-R1"
        saida = destino / rodada.name / "test-results.json"
        try:
            processo = executar_avaliador(
                raiz,
                cenario,
                avaliador,
                rodada / "source-snapshot",
                saida,
                identificador,
                timeout_ms,
                log,
            )
            novo = vetor_de(ler_json(saida)) if saida.exists() else None
            antigo = vetor_antigo(rodada / "test-results.json")
            iguais = None
            divergencias = []
            if novo and antigo:
                iguais = sum(1 for chave in IDS[cenario] if novo.get(chave) == antigo.get(chave))
                divergencias = [
                    {
                        "criterio": chave,
                        "antigo": antigo.get(chave),
                        "novo": novo.get(chave),
                    }
                    for chave in IDS[cenario]
                    if novo.get(chave) != antigo.get(chave)
                ]
            registros.append({
                "run_id_original": rodada.name,
                "run_id_avaliacao": identificador,
                "codigo_saida": processo.returncode,
                "vetor": novo,
                "vetor_antigo": antigo,
                "criterios_iguais": iguais,
                "divergencias": divergencias,
            })
        except Exception as erro:
            registros.append({
                "run_id_original": rodada.name,
                "run_id_avaliacao": identificador,
                "erro": str(erro),
            })

    comparaveis = [item for item in registros if item.get("criterios_iguais") is not None]
    total_criterios = sum(10 for _ in comparaveis)
    iguais = sum(item["criterios_iguais"] for item in comparaveis)
    resultado = {
        "cenario": cenario,
        "corpus": str(corpus_dir),
        "rodadas": len(registros),
        "rodadas_comparaveis": len(comparaveis),
        "concordancia_com_vetor_antigo": (iguais / total_criterios) if total_criterios else None,
        "instante_utc": agora_utc(),
        "registros": registros,
    }
    (destino / "corpus.json").write_text(
        json.dumps(resultado, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (destino / "comandos.log").write_text("\n".join(log) + "\n", encoding="utf-8")
    return resultado


def escrever_resumo(caminho: Path, cenario, gate, metricas, problemas, entradas) -> None:
    linhas = [
        f"# Resumo da matriz: {cenario} ({gate})",
        "",
        f"Entradas executadas: {len(entradas)}",
        f"Instante UTC: {metricas['instante_utc']}",
        "",
        "## Limites",
        "",
    ]
    if problemas:
        linhas.extend(f"- {item}" for item in problemas)
    else:
        linhas.append("- todos os limites selecionados passaram")
    linhas.extend([
        "",
        "## Metricas",
        "",
        "| metrica | valor |",
        "|---|---|",
        f"| sensibilidade geral | {metricas['sensibilidade_geral']} |",
        f"| especificidade geral | {metricas['especificidade_geral']} |",
        f"| concordancia exata | {metricas['concordancia_exata']} |",
        f"| determinismo | {metricas['determinismo']} |",
        f"| disciplina de nao observacao | {metricas['disciplina_nao_observacao']} |",
        f"| disciplina de erro | {metricas['disciplina_erro']} |",
        f"| cobertura | {metricas['cobertura']}/10 |",
    ])
    if metricas.get("corpus"):
        linhas.extend([
            "",
            "## Corpus real",
            "",
            f"| rodadas | comparaveis | concordancia com vetor antigo |",
            f"|---|---:|---:|",
            f"| {metricas['corpus']['rodadas']} | {metricas['corpus']['rodadas_comparaveis']} | "
            f"{metricas['corpus']['concordancia_com_vetor_antigo']} |",
        ])
    linhas.extend([
        "",
        "## Cobertura por criterio",
        "",
        "| criterio | variantes | mutantes | coberto |",
        "|---|---:|---:|---|",
    ])
    for criterio, dados in metricas["cobertura_por_criterio"].items():
        linhas.append(
            f"| {criterio} | {dados['variantes']} | {dados['mutantes']} | "
            f"{'sim' if dados['coberto'] else 'nao'} |"
        )
    caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def executar(
    cenario: str,
    gate: str,
    entrada_id,
    raiz: Path,
    avaliador_override,
    dry_run=False,
    corpus=None,
):
    if cenario not in IDS:
        raise FalhaMatrix(f"cenario invalido: {cenario}")
    caminho_matriz, dados = carregar_matriz(raiz, cenario)
    entradas = selecionar_entradas(dados, gate)
    if entrada_id:
        filtradas = [entrada for entrada in entradas if entrada["id"] == entrada_id]
        if not filtradas:
            raise FalhaMatrix(f"entrada {entrada_id} nao esta selecionada no gate {gate}")
        entradas = filtradas

    referencia = raiz / dados["reference_path"]
    if not referencia.is_dir():
        raise Bloqueado(f"referencia ausente: {referencia}")
    avaliador = comando_avaliador(raiz, cenario, avaliador_override)
    if not avaliador.is_file():
        raise Bloqueado(f"avaliador ausente: {avaliador}")
    if shutil.which("node") is None:
        raise Bloqueado("node nao encontrado no PATH")
    if shutil.which("git") is None:
        raise Bloqueado("git nao encontrado no PATH")

    if dry_run:
        for entrada in entradas:
            print(f"{entrada['id']} {entrada['classe']} {entrada['fixture']['tipo']}")
        return 0

    if str(RAIZ_PADRAO) not in sys.path:
        sys.path.insert(0, str(RAIZ_PADRAO))
    from consolidar import consolidar as contrato

    esquema = contrato.carregar_esquema(RAIZ_PADRAO)
    ambiente_dados = ambiente(raiz)

    carimbo = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    pasta = raiz / "protocolo" / "evidencias" / "avaliacao" / cenario / carimbo
    sufixo = 1
    while pasta.exists():
        pasta = raiz / "protocolo" / "evidencias" / "avaliacao" / cenario / f"{carimbo}-{sufixo}"
        sufixo += 1
    pasta.mkdir(parents=True)
    (pasta / "ambiente.json").write_text(
        json.dumps(ambiente_dados, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    log = [f"{agora_utc()} inicio {cenario} {gate}"]

    execucoes = {}
    falhas = []
    with tempfile.TemporaryDirectory(prefix=f"matriz-{cenario}-") as temporario:
        base_tmp = Path(temporario)
        for indice, entrada in enumerate(entradas, start=1):
            identificador = entrada["id"]
            pasta_entrada = pasta / "execucoes" / identificador
            pasta_entrada.mkdir(parents=True, exist_ok=True)
            vetores = {}
            codigos = {}
            for repeticao in (1, 2):
                run_id = f"{identificador}-R{repeticao}"
                alvo = base_tmp / f"alvo-{indice}-{repeticao}"
                saida = pasta_entrada / f"run{repeticao}" / "test-results.json"
                try:
                    alvo = verificar_fixture(raiz, dados, entrada, alvo, base_tmp)
                    processo = executar_avaliador(
                        raiz,
                        cenario,
                        avaliador,
                        alvo,
                        saida,
                        run_id,
                        entrada["fixture"].get("timeout_ms"),
                        log,
                    )
                    codigos[repeticao] = processo.returncode
                    if not saida.exists():
                        falhas.append(f"{identificador} run{repeticao}: avaliador nao gravou resultado")
                        vetores[repeticao] = None
                        continue
                    test_results = ler_json(saida)
                    validar_resultado(test_results, cenario, esquema)
                    vetores[repeticao] = vetor_de(test_results)
                except (FalhaMatrix, Bloqueado) as erro:
                    falhas.append(f"{identificador} run{repeticao}: {erro}")
                    vetores[repeticao] = None
                    codigos[repeticao] = None
                finally:
                    if alvo and Path(alvo).exists() and Path(alvo).is_dir():
                        shutil.rmtree(alvo, ignore_errors=True)

            if vetores.get(1) is None or vetores.get(2) is None:
                continue

            esperado_zero = entrada["saida_esperada"] == "zero"
            saida1_ok = codigos[1] == 0
            saida2_ok = codigos[2] == 0
            if esperado_zero:
                saida_ok = saida1_ok and saida2_ok
            else:
                saida_ok = (not saida1_ok) and (not saida2_ok)
            execucoes[identificador] = {
                "run1": vetores[1],
                "run2": vetores[2],
                "codigo1": codigos[1],
                "codigo2": codigos[2],
                "saida1_ok": saida1_ok,
                "saida2_ok": saida2_ok,
                "saida_esperada_ok": saida_ok,
            }
            if vetores[1] != entrada["vetor_esperado"]:
                falhas.append(
                    f"{identificador}: vetor {vetores[1]} difere do esperado {entrada['vetor_esperado']}"
                )
            if not saida_ok:
                falhas.append(
                    f"{identificador}: codigos {codigos[1]}/{codigos[2]} "
                    f"nao correspondem a {entrada['saida_esperada']}"
                )
            for criterio, estado in vetores[1].items():
                if estado == "NAO_OBSERVADO" and entrada["vetor_esperado"][criterio] != "NAO_OBSERVADO":
                    falhas.append(f"{identificador}: NAO_OBSERVADO fora do declarado em {criterio}")
                if estado == "ERRO_AVALIADOR" and entrada["classe"] != "erro_avaliador":
                    falhas.append(f"{identificador}: ERRO_AVALIADOR fora do previsto em {criterio}")

    metricas = recalcular_metricas(cenario, entradas, execucoes)
    if corpus:
        metricas["corpus"] = executar_corpus(
            raiz, cenario, avaliador, Path(corpus), pasta
        )
    # Em modo de depuracao de uma entrada, os limites de cobertura do gate nao
    # se aplicam: so o vetor, o codigo de saida e o determinismo da entrada.
    problemas = [] if entrada_id else limites_do_gate(gate, metricas)
    if gate == "vref":
        referencia_id = entradas[0]["id"]
        execucao = execucoes.get(referencia_id)
        if not execucao:
            problemas.append("referencia nao executada")
        else:
            vetor = execucao["run1"]
            if any(estado != "PASS" for estado in vetor.values()):
                problemas.append(f"referencia nao esta 10/10: {vetor}")
            if execucao["run1"] != execucao["run2"]:
                problemas.append("referencia nao deterministica")
            if not execucao["saida1_ok"] or not execucao["saida2_ok"]:
                problemas.append("referencia com codigo de saida diferente de zero")

    metricas["falhas"] = falhas
    metricas["gate"] = gate
    metricas["entradas"] = [entrada["id"] for entrada in entradas]
    metricas["execucoes"] = execucoes
    (pasta / "metricas.json").write_text(
        json.dumps(metricas, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    escrever_resumo(pasta / "resumo.md", cenario, gate, metricas, falhas + problemas, entradas)
    log.append(f"{agora_utc()} fim com {len(falhas)} falha(s) e {len(problemas)} problema(s) de limite")
    (pasta / "comandos.log").write_text("\n".join(log) + "\n", encoding="utf-8")

    print(json.dumps({
        "cenario": cenario,
        "gate": gate,
        "entradas": len(entradas),
        "execucoes": len(execucoes),
        "falhas": falhas,
        "problemas": problemas,
        "evidencia": str(pasta),
    }, indent=2, ensure_ascii=False))

    if falhas or problemas:
        return 1
    return 0


def construir_parser():
    parser = argparse.ArgumentParser(description="Runner da matriz de validacao")
    parser.add_argument("--cenario", choices=sorted(IDS))
    parser.add_argument("--todos", action="store_true")
    parser.add_argument("--gate", choices=["vref", "v1", "v2"], default="v2")
    parser.add_argument("--duas-vezes", action="store_true")
    parser.add_argument("--entrada")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--raiz", default=str(RAIZ_PADRAO))
    parser.add_argument("--avaliador")
    parser.add_argument("--corpus", help="diretorio com runs do corpus real")
    return parser


def main(argv=None):
    parser = construir_parser()
    opcoes = parser.parse_args(argv)
    raiz = Path(opcoes.raiz).resolve()
    if not opcoes.cenario and not opcoes.todos:
        parser.error("use --cenario ou --todos")
    if opcoes.corpus and opcoes.todos:
        parser.error("--corpus exige um unico --cenario")
    cenarios = sorted(IDS) if opcoes.todos else [opcoes.cenario]
    try:
        codigos = [
            executar(
                cenario,
                opcoes.gate,
                opcoes.entrada,
                raiz,
                opcoes.avaliador,
                dry_run=opcoes.dry_run,
                corpus=opcoes.corpus,
            )
            for cenario in cenarios
        ]
    except Bloqueado as erro:
        print(f"BLOQUEADO: {erro}", file=sys.stderr)
        return 2
    except FalhaMatrix as erro:
        print(f"REPROVADO: {erro}", file=sys.stderr)
        return 1
    return max(codigos)


if __name__ == "__main__":
    sys.exit(main())
