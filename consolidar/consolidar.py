"""Consolida `summary.json` e `test-results.json` em um CSV por cenário.

Lê uma pasta de rodadas (ou uma única rodada), valida os dois arquivos contra
`contrato/esquema.json`, confere as invariantes semânticas do contrato, deriva
os campos 16 a 18 do dicionário e grava um CSV com exatamente 20 colunas e uma
linha por execução avaliada.

Regras de integridade: a junção entre `summary` e `test-results` é feita pelo
`run_id`; nenhuma rodada sem avaliação gera linha; `null` é gravado
literalmente e nunca vira zero; os quatro estados nunca são colapsados; o CSV
nunca é sobrescrito; entradas são somente leitura e o destino não pode ficar
dentro delas. A gravação do CSV e do metadado é atômica.
"""

from __future__ import annotations

import argparse
import csv
import errno
import hashlib
import io
import json
import math
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

CONSOLIDADOR_VERSAO = "1.0.0"

CAMPOS = [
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

ESTADOS = ("PASS", "FAIL", "NAO_OBSERVADO", "ERRO_AVALIADOR")
CENARIOS = ("site", "jogo", "app")
IDENTIFICADOR_CRITERIO = {"site": "S", "jogo": "J", "app": "A"}
PREFIXO_CENARIO = {"site": "SITE", "jogo": "JOGO", "app": "APP"}

ARQUIVO_SUMMARY = "summary.json"
ARQUIVO_RESULTADOS = "test-results.json"
FONTE_COLOCALIZADA = "co-localizado"
FONTE_VERSIONADA = "diretorio-versionado"

FORMATO_UTC = "%Y-%m-%dT%H:%M:%SZ"


class ErroConsolidacao(Exception):
    """Entrada inválida: a consolidação é recusada sem gravar arquivo."""


def resolver_raiz():
    """Raiz do repositório, com `TCC_HARNESSES_RAIZ` como alternativa."""
    bruto = os.environ.get("TCC_HARNESSES_RAIZ")
    return Path(bruto).expanduser().resolve() if bruto else RAIZ


# ---------------------------------------------------------------------------
# Leitura estrita de JSON
# ---------------------------------------------------------------------------


def _pares_sem_duplicata(pares, caminho):
    vistos = set()
    for chave, _valor in pares:
        if chave in vistos:
            raise ErroConsolidacao(
                f"chave duplicada {chave!r} em {caminho}")
        vistos.add(chave)
    return dict(pares)


def _constante_proibida(nome, caminho):
    raise ErroConsolidacao(
        f"valor não finito {nome!r} em {caminho}; "
        "NaN e Infinity são recusados")


def _conferir_finitos(valor, caminho):
    if isinstance(valor, float) and not math.isfinite(valor):
        raise ErroConsolidacao(
            f"valor não finito em {caminho}; NaN e Infinity são recusados")
    if isinstance(valor, dict):
        for chave, item in valor.items():
            _conferir_finitos(item, f"{caminho}.{chave}")
    elif isinstance(valor, list):
        for indice, item in enumerate(valor):
            _conferir_finitos(item, f"{caminho}[{indice}]")


def _ler_json(caminho):
    caminho = Path(caminho)
    if caminho.is_symlink():
        raise ErroConsolidacao(f"symlink recusado: {caminho}")
    try:
        texto = caminho.read_text(encoding="utf-8")
    except FileNotFoundError as e:
        raise ErroConsolidacao(f"arquivo ausente: {caminho}") from e
    except UnicodeDecodeError as e:
        raise ErroConsolidacao(
            f"JSON fora de UTF-8 em {caminho}: {e}") from e
    except OSError as e:
        raise ErroConsolidacao(f"arquivo ilegível em {caminho}: {e}") from e
    try:
        dados = json.loads(
            texto,
            object_pairs_hook=lambda pares: _pares_sem_duplicata(pares, caminho),
            parse_constant=lambda nome: _constante_proibida(nome, caminho),
        )
    except json.JSONDecodeError as e:
        raise ErroConsolidacao(f"JSON inválido em {caminho}: {e}") from e
    _conferir_finitos(dados, caminho)
    return dados


# ---------------------------------------------------------------------------
# Validação por subconjunto de JSON Schema (biblioteca padrão; jsonschema não
# está instalado no ambiente)
# ---------------------------------------------------------------------------


def _tipo_ok(valor, tipo):
    if tipo == "null":
        return valor is None
    if tipo == "boolean":
        return isinstance(valor, bool)
    if tipo == "string":
        return isinstance(valor, str)
    if tipo == "integer":
        return isinstance(valor, int) and not isinstance(valor, bool)
    if tipo == "number":
        return isinstance(valor, (int, float)) and not isinstance(valor, bool)
    if tipo == "object":
        return isinstance(valor, dict)
    if tipo == "array":
        return isinstance(valor, list)
    raise ErroConsolidacao(f"esquema: tipo desconhecido {tipo!r}")


def _resolver_ref(ref, raiz_esquema):
    if not ref.startswith("#/"):
        raise ErroConsolidacao(f"esquema: referência não local {ref!r}")
    alvo = raiz_esquema
    for parte in ref[2:].split("/"):
        if not isinstance(alvo, dict) or parte not in alvo:
            raise ErroConsolidacao(f"esquema: referência quebrada {ref!r}")
        alvo = alvo[parte]
    return alvo


def validar(valor, esquema, raiz_esquema=None, caminho="$"):
    """Valida `valor` contra o subconjunto de JSON Schema usado no contrato."""
    if raiz_esquema is None:
        raiz_esquema = esquema
    if "$ref" in esquema:
        return validar(valor, _resolver_ref(esquema["$ref"], raiz_esquema),
                       raiz_esquema, caminho)

    if "type" in esquema:
        tipos = esquema["type"]
        tipos = [tipos] if isinstance(tipos, str) else list(tipos)
        if not any(_tipo_ok(valor, tipo) for tipo in tipos):
            raise ErroConsolidacao(
                f"{caminho}: esperado {'/'.join(tipos)}, recebido "
                f"{type(valor).__name__}")

    if "enum" in esquema:
        if not any(_igual(valor, opcao) for opcao in esquema["enum"]):
            raise ErroConsolidacao(
                f"{caminho}: valor {valor!r} fora do enum "
                f"{esquema['enum']!r}")

    if isinstance(valor, str):
        if "minLength" in esquema and len(valor) < esquema["minLength"]:
            raise ErroConsolidacao(
                f"{caminho}: string menor que {esquema['minLength']} "
                "caractere(s)")
        if "pattern" in esquema and re.search(esquema["pattern"], valor) is None:
            raise ErroConsolidacao(
                f"{caminho}: {valor!r} não casa com {esquema['pattern']!r}")

    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if "minimum" in esquema and valor < esquema["minimum"]:
            raise ErroConsolidacao(
                f"{caminho}: {valor!r} abaixo do mínimo "
                f"{esquema['minimum']!r}")
        if "maximum" in esquema and valor > esquema["maximum"]:
            raise ErroConsolidacao(
                f"{caminho}: {valor!r} acima do máximo "
                f"{esquema['maximum']!r}")

    if isinstance(valor, dict):
        for exigido in esquema.get("required", []):
            if exigido not in valor:
                raise ErroConsolidacao(
                    f"{caminho}: campo obrigatório ausente {exigido!r}")
        propriedades = esquema.get("properties", {})
        if esquema.get("additionalProperties") is False:
            extras = sorted(set(valor) - set(propriedades))
            if extras:
                raise ErroConsolidacao(
                    f"{caminho}: campo não previsto no contrato {extras[0]!r}")
        for chave, subesquema in propriedades.items():
            if chave in valor:
                validar(valor[chave], subesquema, raiz_esquema,
                        f"{caminho}.{chave}")

    if isinstance(valor, list):
        if "minItems" in esquema and len(valor) < esquema["minItems"]:
            raise ErroConsolidacao(
                f"{caminho}: {len(valor)} item(ns), mínimo "
                f"{esquema['minItems']}")
        if "maxItems" in esquema and len(valor) > esquema["maxItems"]:
            raise ErroConsolidacao(
                f"{caminho}: {len(valor)} item(ns), máximo "
                f"{esquema['maxItems']}")
        if "items" in esquema:
            for indice, item in enumerate(valor):
                validar(item, esquema["items"], raiz_esquema,
                        f"{caminho}[{indice}]")

    return True


def _igual(valor, opcao):
    if isinstance(valor, bool) or isinstance(opcao, bool):
        return type(valor) is type(opcao) and valor == opcao
    return valor == opcao


def carregar_esquema(raiz=None):
    caminho = Path(raiz or RAIZ) / "contrato" / "esquema.json"
    return _ler_json(caminho)


def validar_summary(summary, esquema, caminho="$"):
    return validar(summary, {"$ref": "#/$defs/summary"}, esquema, caminho)


def validar_test_results(resultados, esquema, caminho="$"):
    return validar(resultados, esquema, esquema, caminho)


def carregar_protocolo(cenario, raiz=None):
    """Devolve `(ids ordenados, rubric_version)` do protocolo do cenário."""
    if cenario not in CENARIOS:
        raise ErroConsolidacao(f"cenário desconhecido: {cenario!r}")
    caminho = Path(raiz or RAIZ) / "protocolo" / f"criterios-{cenario}.json"
    protocolo = _ler_json(caminho)
    if protocolo.get("cenario") not in (None, cenario):
        raise ErroConsolidacao(
            f"{caminho}: cenário {protocolo.get('cenario')!r} não é "
            f"{cenario!r}")
    criterios = protocolo.get("criterios")
    if not isinstance(criterios, list) or len(criterios) != 10:
        raise ErroConsolidacao(
            f"{caminho}: protocolo deve listar exatamente 10 critérios")
    ids = [criterio.get("id") if isinstance(criterio, dict) else None
           for criterio in criterios]
    if any(not isinstance(identificador, str) for identificador in ids):
        raise ErroConsolidacao(
            f"{caminho}: critério sem identificador textual")
    if len(set(ids)) != 10:
        raise ErroConsolidacao(f"{caminho}: critérios repetidos no protocolo")
    prefixo = IDENTIFICADOR_CRITERIO[cenario]
    esperados = {f"{prefixo}{numero:02d}" for numero in range(1, 11)}
    if set(ids) != esperados:
        faltando = sorted(esperados - set(ids))
        extras = sorted(set(ids) - esperados)
        raise ErroConsolidacao(
            f"{caminho}: critérios divergentes do padrão {prefixo}01 a "
            f"{prefixo}10; faltando={faltando!r} extras={extras!r}")
    rubric_version = protocolo.get("rubric_version")
    if not isinstance(rubric_version, str) or not rubric_version:
        raise ErroConsolidacao(f"{caminho}: rubric_version ausente")
    return sorted(ids), rubric_version


# ---------------------------------------------------------------------------
# Descoberta de rodadas e de avaliações
# ---------------------------------------------------------------------------


def _recusar_symlink(caminho):
    if Path(caminho).is_symlink():
        raise ErroConsolidacao(f"symlink recusado na descoberta: {caminho}")


def descobrir_rodadas(runs):
    """Descobre pastas de rodada; não lê `test-results` nesta etapa.

    Considera apenas subpastas imediatas, ignora nomes que começam com ponto e
    recusa symlinks. Uma pasta passada diretamente é tratada como rodada.
    """
    pasta = Path(runs).expanduser()
    _recusar_symlink(pasta)
    if not pasta.is_dir():
        raise ErroConsolidacao(f"pasta de rodadas não encontrada: {pasta}")

    tem_summary = (pasta / ARQUIVO_SUMMARY).exists()
    tem_resultados = (pasta / ARQUIVO_RESULTADOS).exists()
    if tem_summary or tem_resultados:
        candidatas = [pasta]
    else:
        candidatas = []
        for filha in sorted(pasta.iterdir(), key=lambda item: item.name):
            if filha.name.startswith("."):
                continue
            _recusar_symlink(filha)
            if filha.is_dir() and (filha / ARQUIVO_SUMMARY).exists():
                candidatas.append(filha)

    if not candidatas:
        raise ErroConsolidacao(
            f"nenhuma rodada com {ARQUIVO_SUMMARY} encontrada em {pasta}")

    for rodada in candidatas:
        if not (rodada / ARQUIVO_SUMMARY).is_file():
            raise ErroConsolidacao(
                f"rodada sem {ARQUIVO_SUMMARY}: {rodada.name}")
        _recusar_symlink(rodada / ARQUIVO_SUMMARY)
    return candidatas


def indexar_avaliacoes(avaliacoes, esquema):
    """Indexa `test-results.json` por `run_id` numa árvore versionada."""
    raiz = Path(avaliacoes).expanduser()
    _recusar_symlink(raiz)
    if not raiz.is_dir():
        raise ErroConsolidacao(
            f"pasta de avaliações não encontrada: {raiz}")

    encontrados = {}
    for diretorio, subdiretorios, arquivos in os.walk(raiz, followlinks=False):
        atual = Path(diretorio)
        for nome in list(subdiretorios):
            caminho = atual / nome
            if caminho.is_symlink():
                raise ErroConsolidacao(
                    "symlink recusado na descoberta de avaliações: "
                    f"{caminho}")
        for nome in arquivos:
            if nome != ARQUIVO_RESULTADOS:
                continue
            caminho = atual / nome
            _recusar_symlink(caminho)
            dados = _ler_json(caminho)
            validar_test_results(dados, esquema, f"{atual.name}")
            run_id = dados.get("run_id")
            if not isinstance(run_id, str) or not run_id:
                raise ErroConsolidacao(
                    f"{caminho}: test-results sem run_id textual")
            if run_id in encontrados:
                anterior = encontrados[run_id][0]
                raise ErroConsolidacao(
                    f"run_id duplicado entre avaliações: {run_id!r} em "
                    f"{anterior} e {caminho}")
            encontrados[run_id] = (caminho, dados)
    return encontrados


# ---------------------------------------------------------------------------
# Validação semântica
# ---------------------------------------------------------------------------


def _reconstruir_run_id(cenario, harness, modelo, prompt, repeticao):
    return "-".join((
        PREFIXO_CENARIO[cenario],
        str(harness).upper().replace(" ", "-"),
        str(modelo).upper(),
        str(prompt),
        f"R{repeticao}",
    ))


def _conferir_instantes(summary, run_id):
    try:
        inicio = datetime.strptime(summary["inicio_utc"], FORMATO_UTC)
        fim = datetime.strptime(summary["fim_utc"], FORMATO_UTC)
    except ValueError as e:
        raise ErroConsolidacao(
            f"{run_id}: instante UTC inválido em inicio_utc ou fim_utc") from e
    if inicio > fim:
        raise ErroConsolidacao(
            f"{run_id}: inicio_utc {summary['inicio_utc']} posterior a "
            f"fim_utc {summary['fim_utc']}")


def _conferir_autonomia(summary, run_id):
    status = summary["status_execucao"]
    autonomia = summary["autonomia"]
    if status == "completed" and autonomia != 100:
        raise ErroConsolidacao(
            f"{run_id}: status_execucao completed exige autonomia 100; "
            f"recebido {autonomia!r}")
    if status == "timeout" and autonomia != 0:
        raise ErroConsolidacao(
            f"{run_id}: status_execucao timeout exige autonomia 0; "
            f"recebido {autonomia!r}")
    if status == "failed" and autonomia is not None:
        raise ErroConsolidacao(
            f"{run_id}: status_execucao failed exige autonomia null; "
            f"recebido {autonomia!r}")


def _conferir_custo(summary, run_id):
    custo = summary["custo_usd"]
    metodo = summary["metodo_custo"]
    if custo is None and metodo != "nao_coletado":
        raise ErroConsolidacao(
            f"{run_id}: custo_usd null exige metodo_custo nao_coletado; "
            f"recebido {metodo!r}")
    if custo is not None and metodo == "nao_coletado":
        raise ErroConsolidacao(
            f"{run_id}: custo_usd {custo!r} exige método de custo oficial; "
            "metodo_custo nao_coletado é incoerente")


def validar_semantica_summary(summary, cenario, run_id):
    """Confere as invariantes semânticas do summary além do esquema."""
    if not run_id.startswith(f"{PREFIXO_CENARIO[cenario]}-"):
        raise ErroConsolidacao(
            f"{run_id}: run_id não começa com o prefixo "
            f"{PREFIXO_CENARIO[cenario]}-")
    sufixo = f"-{summary['prompt']}-R{summary['repeticao']}"
    if not run_id.endswith(sufixo):
        raise ErroConsolidacao(
            f"{run_id}: run_id não termina com {sufixo!r} do prompt e da "
            "repetição")
    esperado = _reconstruir_run_id(
        cenario, summary["harness"], summary["modelo"], summary["prompt"],
        summary["repeticao"])
    if run_id != esperado:
        raise ErroConsolidacao(
            f"{run_id}: run_id incoerente com cenário, harness, modelo, "
            f"prompt e repetição; esperado {esperado!r}")

    for campo, valor in summary.items():
        if campo == "criterios_aprovados":
            continue
        if isinstance(valor, str) and not valor.strip():
            raise ErroConsolidacao(
                f"{run_id}: campo {campo} vazio; vazio só é aceito em "
                "criterios_aprovados")

    _conferir_instantes(summary, run_id)
    _conferir_autonomia(summary, run_id)
    _conferir_custo(summary, run_id)


def validar_semantica_test_results(dados, cenario, ids_protocolo,
                                   rubric_version, rotulo):
    """Confere as invariantes semânticas dos dez critérios."""
    if dados["rubric_version"] != rubric_version:
        raise ErroConsolidacao(
            f"{rotulo}: rubric_version {dados['rubric_version']!r} difere da "
            f"régua congelada {rubric_version!r}")
    criterios = dados["criterios"]
    ids = [criterio["id"] for criterio in criterios]
    if len(set(ids)) != len(ids):
        raise ErroConsolidacao(f"{rotulo}: critério repetido em {ids!r}")
    if set(ids) != set(ids_protocolo):
        faltando = sorted(set(ids_protocolo) - set(ids))
        extras = sorted(set(ids) - set(ids_protocolo))
        raise ErroConsolidacao(
            f"{rotulo}: critérios divergentes do protocolo; "
            f"faltando={faltando!r} extras={extras!r}")
    prefixo = IDENTIFICADOR_CRITERIO[cenario]
    for identificador in ids:
        if not identificador.startswith(prefixo):
            raise ErroConsolidacao(
                f"{rotulo}: critério {identificador!r} não pertence ao "
                f"cenário {cenario!r} (prefixo {prefixo})")

    for criterio in criterios:
        estado = criterio["estado"]
        evidencia = criterio["evidencia"]
        if not isinstance(evidencia, str) or not evidencia.strip():
            raise ErroConsolidacao(
                f"{rotulo}: critério {criterio['id']} sem evidência no estado "
                f"{estado}")
        observado_em = criterio["observado_em"]
        if estado in ("PASS", "FAIL") and observado_em is None:
            raise ErroConsolidacao(
                f"{rotulo}: critério {criterio['id']} em {estado} sem "
                "observado_em")
        if (estado in ("NAO_OBSERVADO", "ERRO_AVALIADOR")
                and observado_em is not None):
            raise ErroConsolidacao(
                f"{rotulo}: critério {criterio['id']} em {estado} com "
                "observado_em preenchido")


def derivar(estados, prefixo):
    """Deriva build, lista de aprovados e contagem de não observados."""
    aprovados = ";".join(sorted(
        identificador for identificador, estado in estados.items()
        if estado == "PASS"))
    nao_observados = sum(
        1 for estado in estados.values() if estado == "NAO_OBSERVADO")
    estado_build = estados[f"{prefixo}01"]
    if estado_build == "PASS":
        build = "aprovado"
    elif estado_build == "FAIL":
        build = "reprovado"
    else:
        build = None
    return build, aprovados, nao_observados


def _conferir_derivado(summary, campo, derivado, run_id):
    existente = summary.get(campo)
    if existente is not None and existente != derivado:
        raise ErroConsolidacao(
            f"{run_id}: {campo} no summary é {existente!r}, mas a derivação "
            f"do test-results é {derivado!r}")


# ---------------------------------------------------------------------------
# Leitura de uma rodada
# ---------------------------------------------------------------------------


def _ler_rodada(pasta, cenario, esquema):
    summary = _ler_json(Path(pasta) / ARQUIVO_SUMMARY)
    validar_summary(summary, esquema, f"{Path(pasta).name}.summary")
    if summary["cenario"] != cenario:
        raise ErroConsolidacao(
            f"{Path(pasta).name}: summary.cenario "
            f"{summary['cenario']!r} não é {cenario!r}")
    run_id = summary["run_id"]
    if Path(pasta).name != run_id:
        raise ErroConsolidacao(
            f"{run_id}: nome da pasta da rodada é {Path(pasta).name!r}, "
            "diferente do run_id")
    validar_semantica_summary(summary, cenario, run_id)
    return summary


def _ler_avaliacao(caminho, esquema):
    dados = _ler_json(caminho)
    validar_test_results(dados, esquema, f"{Path(caminho).parent.name}")
    return dados


def _montar_linha(summary, dados, cenario, ids_protocolo, rubric_version):
    run_id = summary["run_id"]
    validar_semantica_test_results(
        dados, cenario, ids_protocolo, rubric_version, run_id)
    if dados["run_id"] != run_id:
        raise ErroConsolidacao(
            f"{run_id}: run_id do test-results é {dados['run_id']!r}")

    estados = {criterio["id"]: criterio["estado"]
               for criterio in dados["criterios"]}
    build, aprovados, nao_observados = derivar(
        estados, IDENTIFICADOR_CRITERIO[cenario])
    _conferir_derivado(summary, "build", build, run_id)
    _conferir_derivado(summary, "criterios_aprovados", aprovados, run_id)
    _conferir_derivado(
        summary, "criterios_nao_observados", nao_observados, run_id)

    linha = {campo: summary[campo] for campo in CAMPOS}
    linha["build"] = build
    linha["criterios_aprovados"] = aprovados
    linha["criterios_nao_observados"] = nao_observados

    return {
        "linha": linha,
        "run_id": run_id,
        "evaluator_version": dados["evaluator_version"],
        "erros_avaliador": sum(
            1 for estado in estados.values() if estado == "ERRO_AVALIADOR"),
    }


# ---------------------------------------------------------------------------
# Representação do CSV
# ---------------------------------------------------------------------------


def _celula(valor):
    """Representação estável de uma célula; `None` vira `null` literal."""
    if valor is None:
        return "null"
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        if not math.isfinite(valor):
            raise ErroConsolidacao(f"valor não finito no CSV: {valor!r}")
        texto = format(Decimal(repr(valor)), "f")
        if "." in texto:
            texto = texto.rstrip("0").rstrip(".")
        if texto in ("", "-0"):
            texto = "0"
        return texto
    return str(valor)


def gerar_csv(linhas):
    """Gera os bytes do CSV com 20 colunas, `\\n` e UTF-8 sem BOM."""
    buffer = io.StringIO(newline="")
    escritor = csv.writer(buffer, lineterminator="\n")
    escritor.writerow(CAMPOS)
    for linha in linhas:
        escritor.writerow([_celula(linha[campo]) for campo in CAMPOS])
    return buffer.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# Destino, colisão e gravação atômica
# ---------------------------------------------------------------------------


def _sanitizar_nome(valor):
    return re.sub(r"[^A-Za-z0-9.]+", "-", str(valor)).strip("-") or "sem-versao"


def _resolver_destino(saida, cenario):
    caminho = Path(saida).expanduser()
    if caminho.exists():
        if caminho.is_dir():
            return caminho / f"resultados-{cenario}.csv"
        return caminho
    if caminho.suffix.lower() == ".csv":
        return caminho
    return caminho / f"resultados-{cenario}.csv"


def _dentro(caminho, raiz):
    try:
        Path(caminho).relative_to(raiz)
        return True
    except ValueError:
        return False


def _conferir_destino(destino, meta, runs, avaliacoes, entradas):
    destino = Path(destino).expanduser().resolve()
    destino_meta = Path(meta).expanduser().resolve()
    origens = [Path(runs).expanduser().resolve()]
    if avaliacoes is not None:
        origens.append(Path(avaliacoes).expanduser().resolve())
    for origem in origens:
        if _dentro(destino, origem) or _dentro(destino_meta, origem):
            raise ErroConsolidacao(
                f"destino {destino} fica dentro da entrada {origem}; "
                "a consolidação não escreve dentro de runs ou de avaliações")
    if destino in entradas or destino_meta in entradas:
        raise ErroConsolidacao(
            f"destino {destino} é igual a um arquivo de entrada")


def _caminho_meta(destino):
    return Path(destino).with_name(Path(destino).name + ".meta.json")


def _escolher_par_livre(saida, versao_avaliador, versao_regua, agora):
    """Devolve `(csv, meta)` ainda inexistentes, sem criar nada."""
    original = Path(saida)
    if not original.exists() and not _caminho_meta(original).exists():
        return original, _caminho_meta(original)

    base = (
        f"{original.stem}-{_sanitizar_nome(versao_avaliador)}"
        f"-r{_sanitizar_nome(versao_regua)}-{agora}"
    )
    contador = 1
    while True:
        sufixo = "" if contador == 1 else f"-{contador}"
        candidato = original.with_name(f"{base}{sufixo}{original.suffix}")
        if not candidato.exists() and not _caminho_meta(candidato).exists():
            return candidato, _caminho_meta(candidato)
        contador += 1


def _gravar_temporario(diretorio, dados):
    descritor, nome = tempfile.mkstemp(
        prefix=".consolidar-", suffix=".tmp", dir=str(diretorio))
    caminho = Path(nome)
    try:
        with os.fdopen(descritor, "wb") as arquivo:
            arquivo.write(dados)
            arquivo.flush()
            os.fsync(arquivo.fileno())
    except BaseException:
        caminho.unlink(missing_ok=True)
        raise
    return caminho


def _publicar(temporario, destino):
    """Publica o temporário com criação exclusiva e remove o temporário."""
    temporario = Path(temporario)
    destino = Path(destino)
    try:
        try:
            os.link(temporario, destino)
        except FileExistsError as e:
            raise ErroConsolidacao(
                f"destino já existe e não será sobrescrito: {destino}") from e
        except OSError as e:
            if e.errno not in (errno.EPERM, errno.ENOTSUP,
                               errno.EOPNOTSUPP, errno.EXDEV):
                raise ErroConsolidacao(
                    f"falha ao publicar {destino}: {e}") from e
            # Portabilidade: criação exclusiva sem link físico.
            try:
                with destino.open("xb") as arquivo:
                    arquivo.write(temporario.read_bytes())
                    arquivo.flush()
                    os.fsync(arquivo.fileno())
            except FileExistsError as e:
                raise ErroConsolidacao(
                    f"destino já existe e não será sobrescrito: {destino}"
                ) from e
    finally:
        temporario.unlink(missing_ok=True)


def _meta(cenario, linhas, versao_avaliador, versao_regua, csv_bytes,
          erros_avaliador, fonte_avaliacoes, nome_csv):
    return {
        "consolidator_version": CONSOLIDADOR_VERSAO,
        "cenario": cenario,
        "evaluator_version": versao_avaliador,
        "rubric_version": versao_regua,
        "gerado_utc": datetime.now(timezone.utc).strftime(FORMATO_UTC),
        "rodadas": [linha["run_id"] for linha in linhas],
        "linhas": len(linhas),
        "colunas": len(CAMPOS),
        "sha256_csv": hashlib.sha256(csv_bytes).hexdigest(),
        "criterios_erro_avaliador": erros_avaliador,
        "fonte_avaliacoes": fonte_avaliacoes,
        "csv": nome_csv,
    }


# ---------------------------------------------------------------------------
# Consolidação
# ---------------------------------------------------------------------------


def consolidar(cenario, runs, saida, dry_run=False, raiz=None, avaliacoes=None):
    """Consolida as rodadas e devolve as linhas, os bytes e o metadado."""
    if cenario not in CENARIOS:
        raise ErroConsolidacao(f"cenário desconhecido: {cenario!r}")
    raiz_resolvida = Path(raiz).resolve() if raiz else resolver_raiz()
    esquema = carregar_esquema(raiz_resolvida)
    ids_protocolo, rubric_version = carregar_protocolo(
        cenario, raiz_resolvida)

    pastas = descobrir_rodadas(runs)
    por_run = {pasta.name: pasta for pasta in pastas}
    summaries = {}
    entradas = {
        (raiz_resolvida / "contrato" / "esquema.json").resolve(),
        (raiz_resolvida / "protocolo" /
         f"criterios-{cenario}.json").resolve(),
    }
    for pasta in pastas:
        summary = _ler_rodada(pasta, cenario, esquema)
        run_id = summary["run_id"]
        if run_id in summaries:
            raise ErroConsolidacao(
                f"run_id duplicado entre rodadas: {run_id!r}")
        summaries[run_id] = summary
        entradas.add((Path(pasta) / ARQUIVO_SUMMARY).resolve())

    avaliacoes_indexadas = None
    fonte_avaliacoes = FONTE_COLOCALIZADA
    if avaliacoes is not None:
        fonte_avaliacoes = FONTE_VERSIONADA
        avaliacoes_indexadas = indexar_avaliacoes(avaliacoes, esquema)
        for caminho, _dados in avaliacoes_indexadas.values():
            entradas.add(Path(caminho).resolve())
        orfaos = sorted(set(avaliacoes_indexadas) - set(summaries))
        if orfaos:
            caminho = avaliacoes_indexadas[orfaos[0]][0]
            raise ErroConsolidacao(
                f"test-results sem rodada correspondente: {orfaos[0]!r} em "
                f"{caminho}")

    registros = []
    for run_id in sorted(summaries):
        summary = summaries[run_id]
        if avaliacoes_indexadas is None:
            caminho = por_run[run_id] / ARQUIVO_RESULTADOS
            _recusar_symlink(caminho)
            if not caminho.is_file():
                raise ErroConsolidacao(
                    f"rodada sem {ARQUIVO_RESULTADOS}: {run_id!r}; "
                    "consolidação recusada (nada é preenchido com zero)")
            entradas.add(caminho.resolve())
            dados = _ler_avaliacao(caminho, esquema)
        else:
            if run_id not in avaliacoes_indexadas:
                raise ErroConsolidacao(
                    f"rodada sem test-results: {run_id!r}; consolidação "
                    "recusada (nada é preenchido com zero)")
            dados = avaliacoes_indexadas[run_id][1]

        registros.append(_montar_linha(
            summary, dados, cenario, ids_protocolo, rubric_version))

    versoes = {registro["evaluator_version"] for registro in registros}
    if len(versoes) != 1:
        raise ErroConsolidacao(
            "rodadas com versões de avaliador diferentes: "
            f"{sorted(versoes)!r}; o lote não mistura versões")
    versao_avaliador = versoes.pop()

    registros.sort(key=lambda registro: registro["run_id"])
    linhas = [registro["linha"] for registro in registros]
    csv_bytes = gerar_csv(linhas)
    erros_avaliador = sum(
        registro["erros_avaliador"] for registro in registros)
    sha256 = hashlib.sha256(csv_bytes).hexdigest()

    destino = _resolver_destino(saida, cenario)
    meta_caminho = _caminho_meta(destino)
    _conferir_destino(destino, meta_caminho, runs, avaliacoes, entradas)

    if dry_run:
        return {
            "cenario": cenario,
            "linhas": linhas,
            "csv": csv_bytes,
            "evaluator_version": versao_avaliador,
            "rubric_version": rubric_version,
            "consolidator_version": CONSOLIDADOR_VERSAO,
            "criterios_erro_avaliador": erros_avaliador,
            "fonte_avaliacoes": fonte_avaliacoes,
            "destino": None,
            "meta": _meta(
                cenario, linhas, versao_avaliador, rubric_version, csv_bytes,
                erros_avaliador, fonte_avaliacoes, destino.name),
            "meta_caminho": None,
            "sha256_csv": sha256,
        }

    agora = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destino, meta_caminho = _escolher_par_livre(
        destino, versao_avaliador, rubric_version, agora)
    diretorio = destino.parent
    diretorio.mkdir(parents=True, exist_ok=True)

    meta = _meta(
        cenario, linhas, versao_avaliador, rubric_version, csv_bytes,
        erros_avaliador, fonte_avaliacoes, destino.name)
    meta_bytes = (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode(
        "utf-8")

    temporario_csv = _gravar_temporario(diretorio, csv_bytes)
    try:
        _publicar(temporario_csv, destino)
    except BaseException:
        temporario_csv.unlink(missing_ok=True)
        raise
    temporario_meta = None
    try:
        temporario_meta = _gravar_temporario(diretorio, meta_bytes)
        _publicar(temporario_meta, meta_caminho)
    except BaseException:
        if temporario_meta is not None:
            temporario_meta.unlink(missing_ok=True)
        destino.unlink(missing_ok=True)
        meta_caminho.unlink(missing_ok=True)
        raise

    return {
        "cenario": cenario,
        "linhas": linhas,
        "csv": csv_bytes,
        "evaluator_version": versao_avaliador,
        "rubric_version": rubric_version,
        "consolidator_version": CONSOLIDADOR_VERSAO,
        "criterios_erro_avaliador": erros_avaliador,
        "fonte_avaliacoes": fonte_avaliacoes,
        "destino": destino,
        "meta": meta,
        "meta_caminho": meta_caminho,
        "sha256_csv": sha256,
    }


# ---------------------------------------------------------------------------
# Linha de comando
# ---------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, mensagem):
        self.print_usage(sys.stderr)
        self.exit(2, f"[consolidar] recusado: {mensagem}\n")


def construir_parser():
    parser = _Parser(
        description="Consolida summary e test-results em CSV de 20 colunas.")
    parser.add_argument("--cenario", required=True, choices=CENARIOS,
                        help="cenário do protocolo: site, jogo ou app")
    parser.add_argument("--runs", required=True,
                        help="pasta de rodadas (ou uma rodada) com summary.json")
    parser.add_argument("--avaliacoes",
                        help="pasta versionada de test-results, indexada por "
                             "run_id; quando ausente, cada rodada traz o seu")
    parser.add_argument("--saida", required=True,
                        help="arquivo CSV ou diretório de destino; nunca "
                             "sobrescreve arquivo existente")
    parser.add_argument("--dry-run", action="store_true",
                        help="valida e monta o CSV em memória, sem gravar nada")
    return parser


def main(argv=None, raiz=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    args = construir_parser().parse_args(argv)
    try:
        resultado = consolidar(
            args.cenario, args.runs, args.saida,
            dry_run=args.dry_run, raiz=raiz, avaliacoes=args.avaliacoes)
    except ErroConsolidacao as e:
        print(f"[consolidar] recusado: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"[consolidar] recusado: falha de escrita: {e}", file=sys.stderr)
        return 2

    if args.dry_run:
        print(f"[consolidar] dry-run: cenário {resultado['cenario']}")
        print(f"[consolidar] linhas: {len(resultado['linhas'])}")
        print(f"[consolidar] colunas: {len(CAMPOS)}")
        print(f"[consolidar] avaliador: {resultado['evaluator_version']}")
        print(f"[consolidar] régua: {resultado['rubric_version']}")
        print(f"[consolidar] consolidador: {CONSOLIDADOR_VERSAO}")
        print(f"[consolidar] sha256: {resultado['sha256_csv']}")
        print("[consolidar] nada foi gravado")
        return 0

    print(f"[consolidar] {len(resultado['linhas'])} linha(s), "
          f"{len(CAMPOS)} colunas")
    print(f"[consolidar] csv: {resultado['destino']}")
    print(f"[consolidar] meta: {resultado['meta_caminho']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
