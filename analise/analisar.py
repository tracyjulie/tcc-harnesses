"""Análise descritiva do CSV consolidado (20 colunas do dicionário).

Lê um ou mais CSV gerados pela consolidação, no máximo um por cenário, valida
a entrada contra o dicionário, o protocolo e o mapeamento critério × prompt e
produz, sem dependências externas:

- `descritiva.csv` e `descritiva.md`: tabela por célula
  (cenário × harness × modelo × prompt) com `n` real, nulos, média, mediana,
  amplitude, mínimo e máximo para B, A, autonomia, tempo e custo; build como
  proporção de aprovados; critérios não observados contados à parte; estado
  da célula, provedores e desvios.
- `repeticoes.csv` e `repeticoes.md`: uma linha por execução, com os valores
  de R1, R2 e R3, a classe de falha e a presença de avaliação.
- `comparacoes-*.csv` e `comparacoes.md`: comparações pré-especificadas
  (harness dentro de modelo × cenário × prompt; prompt dentro do cenário;
  cenário contra a referência), com custo e tempo na mesma base.
- `cobertura.csv` e `cobertura-faltantes.csv`: cobertura de 81 linhas e 27
  células por cenário, com a lista de execuções ausentes.
- `sensibilidade.csv`, `sensibilidade.md` e `por-provedor.csv`: quatro
  conjuntos de sensibilidade e separação por provedor observado.
- `distribuicao-falhas.csv` e `distribuicao-falhas.md`: partição operacional
  das rodadas em sete classes de falha.
- `variacao-repeticao.csv` e `variacao-repeticao.md`: valores de R1, R2 e R3
  por célula e métrica, com lacunas explícitas.
- `interacao-harness-modelo.csv` e `interacao-harness-modelo.md`: gerados
  apenas quando pelo menos dois cenários estão completos para análise.
- `limitacoes.md`: limitações do contrato de 20 colunas e do desenho.
- `figuras/*.svg`: mapas de calor de grade fixa 3 × 3 de B e de A por cenário
  e prompt, A e B lado a lado, perfil A/B entre prompts, mapa de critérios por
  célula, dispersões A/B × custo e A/B × tempo, distribuição de falhas,
  repetições R1/R2/R3, fronteiras de Pareto, sensibilidade ao prompt e as
  figuras exploratórias de co-falha, não observados e custo por critério
  aprovado, desenhadas por código e com rodapé obrigatório.
- `manifesto.json`: versão da análise, hashes de entrada e saída, cobertura,
  estado de QP3 e lista de arquivos.

Regras aplicadas: `null` nunca vira zero; nenhuma célula com `n < 3` recebe
média sem aviso explícito; nada é estimado; A e B são reportados
separadamente, com denominador de A vindo do mapeamento critério × prompt;
não há índice composto nem intervalo de confiança por célula. Entrada
inválida recusa a execução com código 2 e nenhum arquivo é gravado.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import io
import json
import math
import os
import re
import sys
from datetime import datetime
from pathlib import Path

ANALISE_VERSAO = "1.2.0"

FRASE_SEM_INDICE = "Sem índice composto; leitura descritiva."
TEXTO_CELULA_VAZIA = "célula vazia = null/sem dado"

RAIZ = Path(__file__).resolve().parent.parent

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

CENARIOS = ("site", "jogo", "app")
PROMPTS = ("P1", "P2", "P3")
HARNESSES = ("OpenCode", "Codex", "Claude Code")
STATUS = ("completed", "timeout", "failed")
BUILDS = ("aprovado", "reprovado")
ROTAS_ESPERADAS = ("gpt-6-luna", "claude-haiku-5-5", "deepseek-v4.1-flash")
CRITERIO_BUILD = {"site": "S01", "jogo": "J01", "app": "A01"}
PREFIXO_CRITERIO = {"site": "S", "jogo": "J", "app": "A"}
LINHAS_ESPERADAS = 81
CELULAS_ESPERADAS = 27
RE_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
RE_ID_CRITERIO = re.compile(r"^[SJA][0-9]{2}$")

NOTA_MANIFESTO = (
    "Tabelas e figuras geradas por código a partir do CSV consolidado. "
    "Sem índice composto, sem intervalo de confiança por célula e sem valor "
    "estimado. null permanece null."
)

# (chave interna, rótulo na tabela)
METRICAS = (
    ("B", "B"),
    ("A", "A"),
    ("autonomia", "autonomia"),
    ("tempo_s", "tempo_s"),
    ("custo_usd", "custo_usd"),
)

ROTULOS = {
    "B": "B · referência (0 a 100)",
    "A": "A · aderência (0 a 100)",
    "autonomia": "autonomia (0 a 100)",
    "tempo_s": "tempo (segundos por execução)",
    "custo_usd": "custo (USD por execução)",
}

PALETA = ("#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#8c564b")

# Cores fixas por harness e formas fixas por modelo, para que a mesma série
# tenha a mesma identidade visual em todas as figuras.
CORES_HARNESS = {
    "OpenCode": "#1f77b4",
    "Codex": "#d62728",
    "Claude Code": "#2ca02c",
}

FORMAS_MODELO = {
    "gpt-6-luna": "circulo",
    "claude-haiku-5-5": "quadrado",
    "deepseek-v4.1-flash": "triangulo",
}

ABREV_HARNESS = {
    "OpenCode": "OC",
    "Codex": "CX",
    "Claude Code": "CC",
}

ABREV_MODELO = {
    "gpt-6-luna": "LUNA",
    "claude-haiku-5-5": "HAIKU",
    "deepseek-v4.1-flash": "DS",
}

CLASSES_EXPLORATORIAS = (
    "co-falha",
    "nao-observado",
    "custo-por-criterio",
)

CORES_CLASSE = {
    "sem_avaliacao": "#6c757d",
    "falha_processo": "#a63636",
    "timeout": "#d9822b",
    "falha_build": "#8c6d31",
    "nao_observado": "#4d7ea8",
    "deficit_funcional": "#7b5aa6",
    "completo": "#3f8f5b",
}

NOMES_EIXO = {
    "custo_usd": "custo",
    "tempo_s": "tempo",
}

CLASSES_FALHA = (
    "sem_avaliacao",
    "falha_processo",
    "timeout",
    "falha_build",
    "nao_observado",
    "deficit_funcional",
    "completo",
)

# Conjuntos da análise de sensibilidade, na ordem fixa da tabela.
CONJUNTOS_SENSIBILIDADE = (
    ("principal", "nenhuma linha excluída"),
    ("sem_falha_execucao", "exclui status_execucao = failed"),
    ("sem_desvio_provedor",
     "exclui linha cujo provedor difere do provedor esperado"),
    ("sensibilidade",
     "exclui status_execucao = failed e provedor divergente do esperado"),
)

CABECALHO_REPETICOES = [
    "run_id",
    "cenario",
    "harness",
    "modelo",
    "provedor",
    "prompt",
    "repeticao",
    "status_execucao",
    "B",
    "A",
    "autonomia",
    "tempo_s",
    "custo_usd",
    "build",
    "criterios_aprovados",
    "criterios_nao_observados",
    "classe_falha",
    "desvio_provedor",
    "avaliacao_presente",
    "observacoes",
]

CABECALHO_COBERTURA = [
    "cenario",
    "linhas_esperadas",
    "linhas_observadas",
    "linhas_faltantes",
    "celulas_esperadas",
    "celulas_observadas",
    "celulas_completas",
    "celulas_incompletas",
    "B_nulos",
    "A_nulos",
    "status_completed",
    "status_timeout",
    "status_failed",
    "sem_avaliacao",
    "completo_para_analise",
    "observacao",
]

CABECALHO_FALTANTES = [
    "cenario",
    "harness",
    "modelo",
    "prompt",
    "repeticao",
    "run_id_esperado",
    "motivo",
]

CABECALHO_CENARIO = [
    "comparacao",
    "cenario",
    "metrica",
    "n",
    "nulos",
    "media",
    "mediana",
    "amplitude",
    "minimo",
    "maximo",
    "referencia",
    "diferenca_media_para_referencia",
    "base",
    "aviso",
]

CABECALHO_SENSIBILIDADE = [
    "conjunto",
    "cenario",
    "metrica",
    "n",
    "nulos",
    "media",
    "mediana",
    "amplitude",
    "minimo",
    "maximo",
    "motivo_exclusao",
    "aviso",
]

CABECALHO_PROVEDOR = [
    "cenario",
    "modelo",
    "provedor",
    "provedor_esperado",
    "desvio",
    "metrica",
    "n",
    "nulos",
    "media",
    "mediana",
    "amplitude",
    "minimo",
    "maximo",
    "aviso",
]

CABECALHO_DISTRIBUICAO = [
    "cenario",
    "harness",
    "modelo",
    "prompt",
    "classe",
    "n",
    "n_rodadas",
    "proporcao",
    "base",
]

CABECALHO_VARIACAO = [
    "cenario",
    "harness",
    "modelo",
    "prompt",
    "metrica",
    "n_R1",
    "n_R2",
    "n_R3",
    "media_R1",
    "media_R2",
    "media_R3",
    "amplitude_entre_repeticoes",
    "nulos_R1",
    "nulos_R2",
    "nulos_R3",
    "aviso",
]

CABECALHO_INTERACAO = [
    "cenario",
    "modelo",
    "prompt",
    "metrica",
    "harness_menor",
    "media_menor",
    "harness_maior",
    "media_maior",
    "amplitude_entre_harnesses",
    "n_harnesses",
    "aviso",
]

BASE = "por_execucao"


def _rodape_versao():
    return "\n".join([
        "",
        "---",
        "",
        f"Versão da análise: `{ANALISE_VERSAO}`. Arquivo gerado por "
        "`analise/analisar.py` a partir do CSV consolidado.",
        "",
    ])


def _run_id_esperado(cenario, harness, modelo, prompt, repeticao):
    return (
        f"{cenario.upper()}-{harness.upper().replace(' ', '-')}-"
        f"{modelo.upper()}-{prompt}-R{repeticao}"
    )


def _aviso_estatistica(estatistica, rotulo="média descritiva"):
    """Aviso descritivo padrão para `n = 0` ou `n < 3`."""
    if estatistica["n"] == 0:
        return "n=0 (sem observação)"
    if estatistica["n"] < 3:
        return (f"n={estatistica['n']} < 3 "
                f"({rotulo}, sem inferência)")
    return None


def _resumo(grupo, metrica, rotulo="média descritiva"):
    estatistica = _estatisticas(_valores(grupo, metrica))
    return estatistica, _aviso_estatistica(estatistica, rotulo)


class ErroAnalise(Exception):
    """Entrada inválida: a análise é recusada sem gravar tabelas ou figuras."""


def resolver_raiz(raiz=None):
    if raiz is not None:
        return Path(raiz).resolve()
    bruto = os.environ.get("TCC_HARNESSES_RAIZ")
    return Path(bruto).expanduser().resolve() if bruto else RAIZ


# ---------------------------------------------------------------------------
# Leitura e validação da entrada
# ---------------------------------------------------------------------------


def _fmt(valor):
    """Representação decimal estável; `null` para ausência de observação."""
    if valor is None:
        return "null"
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        return f"{valor:.10g}"
    return str(valor)


def _fmt_casas(valor, casas):
    if valor is None:
        return "null"
    return f"{valor:.{casas}f}"


def _fmt_tick(valor, metrica):
    if metrica == "custo_usd":
        return _fmt_casas(valor, 4)
    if metrica == "tempo_s":
        return _fmt_casas(valor, 0)
    return _fmt_casas(valor, 0)


def _ler_json(caminho, descricao):
    caminho = Path(caminho)
    try:
        bruto = caminho.read_bytes()
    except FileNotFoundError as e:
        raise ErroAnalise(f"{descricao} não encontrado: {caminho}") from e
    except OSError as e:
        raise ErroAnalise(f"{descricao} ilegível em {caminho}: {e}") from e
    try:
        return json.loads(bruto.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise ErroAnalise(f"{descricao} não está em UTF-8: {caminho}") from e
    except json.JSONDecodeError as e:
        raise ErroAnalise(f"{descricao} inválido em {caminho}: {e}") from e


def _normalizar_nivel(chave):
    texto = str(chave)
    if texto in PROMPTS:
        return texto
    if texto in ("1", "2", "3"):
        return f"P{texto}"
    return None


def _carregar_mapeamento(caminho):
    dados = _ler_json(caminho, "mapeamento")
    if not isinstance(dados, dict):
        raise ErroAnalise(f"{caminho}: raiz do mapeamento não é objeto")
    bruto = dados.get("mapeamento")
    if not isinstance(bruto, dict):
        raise ErroAnalise(f"{caminho}: campo 'mapeamento' ausente")

    faltando = [cenario for cenario in CENARIOS if cenario not in bruto]
    extras = sorted(set(bruto) - set(CENARIOS))
    if faltando:
        raise ErroAnalise(
            f"{caminho}: mapeamento sem o cenário {faltando[0]!r}")
    if extras:
        raise ErroAnalise(
            f"{caminho}: mapeamento com cenário não previsto {extras[0]!r}")

    normalizado = {}
    for cenario in CENARIOS:
        niveis = bruto[cenario]
        if not isinstance(niveis, dict):
            raise ErroAnalise(
                f"{caminho}: mapeamento de {cenario!r} não é objeto")
        normalizado[cenario] = {}
        for chave, criterios in niveis.items():
            nivel = _normalizar_nivel(chave)
            if nivel is None:
                raise ErroAnalise(
                    f"{caminho}: nível de prompt não previsto {chave!r} "
                    f"em {cenario!r}")
            if nivel in normalizado[cenario]:
                raise ErroAnalise(
                    f"{caminho}: nível {nivel} repetido em {cenario!r}")
            if not isinstance(criterios, list) or not criterios:
                raise ErroAnalise(
                    f"{caminho}: prompt {nivel} de {cenario!r} sem critérios")
            vistos = set()
            for item in criterios:
                if not isinstance(item, str) or not RE_ID_CRITERIO.fullmatch(
                        item):
                    raise ErroAnalise(
                        f"{caminho}: id inválido {item!r} no prompt "
                        f"{nivel} de {cenario!r}")
                if item in vistos:
                    raise ErroAnalise(
                        f"{caminho}: id repetido {item!r} no prompt "
                        f"{nivel} de {cenario!r}")
                vistos.add(item)
            normalizado[cenario][nivel] = list(criterios)
        for nivel in PROMPTS:
            if nivel not in normalizado[cenario]:
                raise ErroAnalise(
                    f"{caminho}: cenário {cenario!r} sem o nível {nivel}")
    return normalizado


def _carregar_criterios(caminho, cenario):
    dados = _ler_json(caminho, f"critérios de {cenario}")
    if not isinstance(dados, dict):
        raise ErroAnalise(f"{caminho}: raiz do protocolo não é objeto")
    rubric_version = dados.get("rubric_version")
    if not isinstance(rubric_version, str) or not rubric_version.strip():
        raise ErroAnalise(f"{caminho}: rubric_version ausente ou vazio")
    criterios = dados.get("criterios")
    if not isinstance(criterios, list) or len(criterios) != 10:
        raise ErroAnalise(
            f"{caminho}: protocolo deve listar exatamente 10 critérios")
    ids = []
    for criterio in criterios:
        if not isinstance(criterio, dict):
            raise ErroAnalise(f"{caminho}: critério não é objeto")
        identificador = criterio.get("id")
        if not isinstance(identificador, str) or not RE_ID_CRITERIO.fullmatch(
                identificador):
            raise ErroAnalise(
                f"{caminho}: id de critério inválido {identificador!r}")
        if identificador[0] != PREFIXO_CRITERIO[cenario]:
            raise ErroAnalise(
                f"{caminho}: id {identificador!r} não pertence ao cenário "
                f"{cenario!r}")
        ids.append(identificador)
    if len(set(ids)) != 10:
        raise ErroAnalise(f"{caminho}: critérios repetidos no protocolo")
    if CRITERIO_BUILD[cenario] not in ids:
        raise ErroAnalise(
            f"{caminho}: critério de build {CRITERIO_BUILD[cenario]} ausente")
    return ids, rubric_version


def _carregar_rotas(caminho):
    try:
        bruto = Path(caminho).read_bytes()
    except FileNotFoundError as e:
        raise ErroAnalise(f"modelos e versões não encontrado: {caminho}") from e
    except OSError as e:
        raise ErroAnalise(
            f"modelos e versões ilegível em {caminho}: {e}") from e
    try:
        texto = bruto.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ErroAnalise(
            f"modelos e versões não está em UTF-8: {caminho}") from e

    leitor = csv.DictReader(io.StringIO(texto, newline=""))
    if leitor.fieldnames is None or "rota" not in leitor.fieldnames \
            or "provedor" not in leitor.fieldnames:
        raise ErroAnalise(
            f"{caminho}: colunas obrigatórias 'rota' e 'provedor' ausentes")
    rotas = {}
    for numero, linha in enumerate(leitor, start=2):
        rota = (linha.get("rota") or "").strip()
        provedor = (linha.get("provedor") or "").strip()
        if not rota or not provedor:
            raise ErroAnalise(
                f"{caminho}: linha {numero}: rota ou provedor vazio")
        if rota in rotas and rotas[rota] != provedor:
            raise ErroAnalise(
                f"{caminho}: rota {rota!r} com provedores divergentes "
                f"{rotas[rota]!r} e {provedor!r}")
        rotas[rota] = provedor

    faltando = [rota for rota in ROTAS_ESPERADAS if rota not in rotas]
    extras = sorted(set(rotas) - set(ROTAS_ESPERADAS))
    if faltando:
        raise ErroAnalise(
            f"{caminho}: rota obrigatória ausente {faltando[0]!r}")
    if extras:
        raise ErroAnalise(
            f"{caminho}: rota não prevista {extras[0]!r}")
    return rotas


def carregar_protocolo(raiz=None):
    """Valida e devolve mapeamento, critérios e provedores esperados.

    Estrutura devolvida:
    ``{"mapeamento": {cenario: {P1: [...], ...}},
       "cenarios": {cenario: {"criterios": [...], "rubric_version": "..."}},
       "rotas": {rota: provedor}}``.
    Toda divergência recusa a execução.
    """
    raiz = resolver_raiz(raiz)
    pasta = raiz / "protocolo"
    mapeamento = _carregar_mapeamento(
        pasta / "mapeamento-criterio-prompt.json")

    cenarios = {}
    for cenario in CENARIOS:
        criterios, rubric_version = _carregar_criterios(
            pasta / f"criterios-{cenario}.json", cenario)
        cenarios[cenario] = {
            "criterios": criterios,
            "rubric_version": rubric_version,
        }
        protocolo_ids = set(criterios)
        for nivel, lista in mapeamento[cenario].items():
            fora = sorted(set(lista) - protocolo_ids)
            if fora:
                raise ErroAnalise(
                    f"mapeamento: id {fora[0]!r} do prompt {nivel} de "
                    f"{cenario!r} não pertence ao protocolo do cenário")

    rotas = _carregar_rotas(pasta / "modelos-e-versoes.csv")
    return {
        "mapeamento": mapeamento,
        "cenarios": cenarios,
        "rotas": rotas,
    }


def carregar_mapeamento(raiz=None):
    """Compatibilidade: devolve apenas o mapeamento normalizado."""
    return carregar_protocolo(raiz)["mapeamento"]


def _texto(registro, campo, linha, *, permite_null=False):
    valor = registro[campo]
    if valor == "":
        raise ErroAnalise(
            f"linha {linha}: célula vazia em {campo!r}; use 'null' para "
            "não observado")
    if valor == "null":
        if permite_null:
            return None
        raise ErroAnalise(
            f"linha {linha}: campo {campo!r} não aceita null no contrato")
    if valor.strip().lower() == "null":
        raise ErroAnalise(
            f"linha {linha}: campo {campo!r}: use 'null' em minúsculas")
    return valor


def _numero(registro, campo, linha, *, inteiro=False, permite_null=False,
            minimo=None, maximo=None):
    bruto = _texto(registro, campo, linha, permite_null=permite_null)
    if bruto is None:
        return None
    try:
        valor = float(bruto)
    except ValueError as e:
        raise ErroAnalise(
            f"linha {linha}: {campo}={bruto!r} não é número") from e
    if not math.isfinite(valor):
        raise ErroAnalise(f"linha {linha}: {campo}={bruto!r} não é finito")
    if inteiro:
        if valor != int(valor):
            raise ErroAnalise(
                f"linha {linha}: {campo}={bruto!r} não é inteiro")
        valor = int(valor)
    if minimo is not None and valor < minimo:
        raise ErroAnalise(
            f"linha {linha}: {campo}={bruto!r} abaixo do mínimo {minimo}")
    if maximo is not None and valor > maximo:
        raise ErroAnalise(
            f"linha {linha}: {campo}={bruto!r} acima do máximo {maximo}")
    return valor


def _data(registro, campo, linha):
    bruto = _texto(registro, campo, linha)
    if RE_DATA.fullmatch(bruto) is None:
        raise ErroAnalise(
            f"linha {linha}: {campo}={bruto!r} fora do formato "
            "YYYY-MM-DDTHH:MM:SSZ")
    try:
        return datetime.strptime(bruto, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as e:
        raise ErroAnalise(
            f"linha {linha}: {campo}={bruto!r} não é data válida") from e


def _lista_aprovados(registro, linha):
    """Lê `criterios_aprovados` como lista de ids; `null` vira None.

    String vazia é lista vazia: nenhum critério passou, o que é uma observação
    (0 aprovados), não ausência de avaliação.
    """
    bruto = registro["criterios_aprovados"]
    if bruto == "":
        return []
    if bruto == "null":
        return None
    if bruto.strip().lower() == "null":
        raise ErroAnalise(
            f"linha {linha}: criterios_aprovados: use 'null' em minúsculas")
    ids = bruto.split(";")
    for item in ids:
        if RE_ID_CRITERIO.fullmatch(item) is None:
            raise ErroAnalise(
                f"linha {linha}: id inválido em criterios_aprovados: "
                f"{item!r}")
    if len(set(ids)) != len(ids):
        repetidos = sorted({item for item in ids if ids.count(item) > 1})
        raise ErroAnalise(
            f"linha {linha}: id repetido em criterios_aprovados: "
            f"{repetidos[0]!r}")
    if ids != sorted(ids):
        raise ErroAnalise(
            f"linha {linha}: criterios_aprovados fora da ordem lexicográfica")
    return ids


def _solicitados(mapeamento, cenario, prompt):
    """Ids pedidos explicitamente pelo prompt; None se o prompt não consta."""
    criterios = mapeamento.get(cenario, {}).get(prompt)
    return list(criterios) if criterios else None


def _valor_a(aprovados, solicitados, nao_observados):
    """A = 100 × |aprovados ∩ solicitados| / |solicitados|.

    `None` quando não houve avaliação (`criterios_aprovados` nulo), quando o
    prompt não está no mapeamento ou quando há `NAO_OBSERVADO` na rodada. O
    contrato de 20 colunas não identifica quais critérios são
    `NAO_OBSERVADO`; tratar a ausência como reprovação violaria a regra de
    que não observado nunca vira zero. Lista vazia de aprovados, sem
    `NAO_OBSERVADO`, produz 0, nunca `null`.
    """
    if aprovados is None or not solicitados:
        return None
    if nao_observados is None or nao_observados > 0:
        return None
    return 100.0 * len(set(aprovados) & set(solicitados)) / len(solicitados)


def _validar_registro(registro, protocolo):
    """Valida uma linha do CSV e deriva B, A, tempo e sinalizadores."""
    linha = registro["_linha"]
    run_id = _texto(registro, "run_id", linha)
    cenario = _texto(registro, "cenario", linha)
    if cenario not in CENARIOS:
        raise ErroAnalise(
            f"linha {linha}: cenário inválido {cenario!r}")
    harness = _texto(registro, "harness", linha)
    if harness not in HARNESSES:
        raise ErroAnalise(
            f"linha {linha}: harness inválido {harness!r}")
    modelo = _texto(registro, "modelo", linha)
    if modelo not in protocolo["rotas"]:
        raise ErroAnalise(
            f"linha {linha}: modelo {modelo!r} não é rota do protocolo")
    provedor = _texto(registro, "provedor", linha)
    prompt = _texto(registro, "prompt", linha)
    if prompt not in PROMPTS:
        raise ErroAnalise(f"linha {linha}: prompt inválido {prompt!r}")

    registro["repeticao"] = _numero(
        registro, "repeticao", linha, inteiro=True, minimo=1, maximo=3)

    inicio = _data(registro, "inicio_utc", linha)
    fim = _data(registro, "fim_utc", linha)
    if fim < inicio:
        raise ErroAnalise(
            f"linha {linha}: fim_utc anterior a inicio_utc")

    status = _texto(registro, "status_execucao", linha)
    if status not in STATUS:
        raise ErroAnalise(
            f"linha {linha}: status_execucao inválido {status!r}")

    registro["duracao_s"] = _numero(
        registro, "duracao_s", linha, minimo=0)
    registro["tokens_entrada"] = _numero(
        registro, "tokens_entrada", linha, inteiro=True, permite_null=True,
        minimo=0)
    registro["tokens_saida"] = _numero(
        registro, "tokens_saida", linha, inteiro=True, permite_null=True,
        minimo=0)
    registro["custo_usd"] = _numero(
        registro, "custo_usd", linha, permite_null=True, minimo=0)
    _texto(registro, "metodo_custo", linha)

    build = _texto(registro, "build", linha, permite_null=True)
    if build is not None and build not in BUILDS:
        raise ErroAnalise(f"linha {linha}: build inválido {build!r}")
    registro["build"] = build

    aprovados = _lista_aprovados(registro, linha)
    registro["aprovados_ids"] = aprovados
    registro["criterios_nao_observados"] = _numero(
        registro, "criterios_nao_observados", linha, inteiro=True,
        permite_null=True, minimo=0, maximo=10)
    registro["autonomia"] = _numero(
        registro, "autonomia", linha, permite_null=True,
        minimo=0, maximo=100)
    registro["observacoes"] = _texto(
        registro, "observacoes", linha, permite_null=True)

    esperado = _run_id_esperado(
        cenario, harness, modelo, prompt, registro["repeticao"])
    if run_id != esperado:
        raise ErroAnalise(
            f"linha {linha}: run_id {run_id!r} não é a composição canônica "
            f"{esperado!r}")

    ids_protocolo = set(protocolo["cenarios"][cenario]["criterios"])
    if aprovados is not None:
        fora = [item for item in aprovados if item not in ids_protocolo]
        if fora:
            raise ErroAnalise(
                f"linha {linha}: id {fora[0]!r} fora do protocolo do "
                f"cenário {cenario!r}")
        if len(aprovados) > 10:
            raise ErroAnalise(
                f"linha {linha}: criterios_aprovados com {len(aprovados)} "
                "ids; máximo 10")

    nao_observados = registro["criterios_nao_observados"]
    if aprovados is None:
        if build is not None or nao_observados is not None:
            raise ErroAnalise(
                f"linha {linha}: com criterios_aprovados null, build e "
                "criterios_nao_observados também devem ser null")
    else:
        if nao_observados is None:
            raise ErroAnalise(
                f"linha {linha}: criterios_nao_observados não pode ser null "
                "quando criterios_aprovados está preenchido")
        if len(aprovados) + nao_observados > 10:
            raise ErroAnalise(
                f"linha {linha}: aprovados e não observados somam "
                f"{len(aprovados) + nao_observados}; máximo 10")
        id_build = CRITERIO_BUILD[cenario]
        contem_build = id_build in aprovados
        if build == "aprovado" and not contem_build:
            raise ErroAnalise(
                f"linha {linha}: build aprovado sem o critério "
                f"{id_build} em criterios_aprovados")
        if build == "reprovado" and contem_build:
            raise ErroAnalise(
                f"linha {linha}: build reprovado com o critério "
                f"{id_build} em criterios_aprovados")
        if contem_build and build != "aprovado":
            raise ErroAnalise(
                f"linha {linha}: critério {id_build} aprovado exige "
                "build aprovado")

    autonomia = registro["autonomia"]
    if status == "completed" and autonomia != 100:
        raise ErroAnalise(
            f"linha {linha}: autonomia deve ser 100 para status completed")
    if status == "timeout" and autonomia != 0:
        raise ErroAnalise(
            f"linha {linha}: autonomia deve ser 0 para status timeout")
    if status == "failed" and autonomia is not None:
        raise ErroAnalise(
            f"linha {linha}: autonomia deve ser null para status failed")

    registro["status_execucao"] = status
    registro["provedor_esperado"] = protocolo["rotas"][modelo]
    registro["desvio_provedor"] = provedor != registro["provedor_esperado"]
    solicitados = _solicitados(
        protocolo["mapeamento"], cenario, prompt)
    registro["aprovados_contagem"] = (
        None if aprovados is None else len(aprovados))
    registro["B"] = (None if aprovados is None
                     else 100.0 * len(aprovados) / 10.0)
    registro["A"] = _valor_a(
        aprovados, solicitados, registro["criterios_nao_observados"])
    registro["tempo_s"] = registro["duracao_s"]
    if build == "aprovado":
        registro["build_num"] = 1
    elif build == "reprovado":
        registro["build_num"] = 0
    else:
        registro["build_num"] = None


def ler_csv(caminho, protocolo):
    """Lê e valida o CSV; devolve bytes e registros derivados.

    `protocolo` é a estrutura devolvida por `carregar_protocolo`. A recusa
    sempre levanta `ErroAnalise` com linha e campo, sem gravar nada.
    """
    caminho = Path(caminho)
    try:
        bruto = caminho.read_bytes()
    except FileNotFoundError as e:
        raise ErroAnalise(f"CSV não encontrado: {caminho}") from e
    except OSError as e:
        raise ErroAnalise(f"CSV ilegível em {caminho}: {e}") from e
    if bruto.startswith(b"\xef\xbb\xbf"):
        raise ErroAnalise(
            f"{caminho.name}: BOM UTF-8 não é aceito; grave o CSV em UTF-8 "
            "sem BOM")
    if b"\r" in bruto:
        raise ErroAnalise(
            f"{caminho.name}: quebra de linha CRLF não é aceita; use \\n")
    try:
        texto = bruto.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ErroAnalise(f"CSV não está em UTF-8: {caminho.name}") from e

    leitor = csv.reader(io.StringIO(texto, newline=""))
    try:
        cabecalho = next(leitor)
    except StopIteration as e:
        raise ErroAnalise(f"CSV vazio: {caminho.name}") from e

    duplicadas = sorted({c for c in cabecalho if cabecalho.count(c) > 1})
    if duplicadas:
        raise ErroAnalise(
            f"{caminho.name}: coluna repetida no cabeçalho: "
            + ", ".join(duplicadas))
    faltando = [coluna for coluna in COLUNAS if coluna not in cabecalho]
    if faltando:
        raise ErroAnalise(
            f"{caminho.name}: coluna obrigatória ausente: "
            + ", ".join(faltando))
    extras = [coluna for coluna in cabecalho if coluna not in COLUNAS]
    if extras:
        raise ErroAnalise(
            f"{caminho.name}: coluna não prevista no contrato: "
            + ", ".join(extras))
    if cabecalho != COLUNAS:
        raise ErroAnalise(
            f"{caminho.name}: cabeçalho fora da ordem do dicionário")

    registros = []
    vistos = set()
    combinacoes = set()
    for numero, campos in enumerate(leitor, start=2):
        if not campos:
            raise ErroAnalise(f"linha {numero}: linha vazia")
        if len(campos) != len(COLUNAS):
            raise ErroAnalise(
                f"linha {numero}: {len(campos)} campo(s), esperado "
                f"{len(COLUNAS)}")
        registro = dict(zip(COLUNAS, campos))
        registro["_linha"] = numero
        _validar_registro(registro, protocolo)

        run_id = registro["run_id"]
        if run_id in vistos:
            raise ErroAnalise(f"linha {numero}: run_id repetido {run_id!r}")
        vistos.add(run_id)
        combinacao = (registro["cenario"], registro["harness"],
                      registro["modelo"], registro["prompt"],
                      registro["repeticao"])
        if combinacao in combinacoes:
            raise ErroAnalise(
                f"linha {numero}: duas linhas para a mesma célula e "
                f"repetição {combinacao!r}")
        combinacoes.add(combinacao)
        registros.append(registro)

    if not registros:
        raise ErroAnalise(f"CSV sem linha de dados: {caminho.name}")

    cenarios = sorted({registro["cenario"] for registro in registros})
    if len(cenarios) != 1:
        raise ErroAnalise(
            f"{caminho.name}: CSV mistura cenários {cenarios!r}; "
            "a consolidação produz um CSV por cenário")

    registros.sort(key=lambda registro: registro["run_id"])
    return bruto, registros


# ---------------------------------------------------------------------------
# Estatística descritiva (sem inferência)
# ---------------------------------------------------------------------------


def _estatisticas(valores):
    ordenados = sorted(valores)
    total = len(ordenados)
    if total == 0:
        return {
            "n": 0, "media": None, "mediana": None, "amplitude": None,
            "minimo": None, "maximo": None,
        }
    media = sum(ordenados) / total
    meio = total // 2
    if total % 2:
        mediana = ordenados[meio]
    else:
        mediana = (ordenados[meio - 1] + ordenados[meio]) / 2.0
    return {
        "n": total,
        "media": media,
        "mediana": mediana,
        "amplitude": ordenados[-1] - ordenados[0],
        "minimo": ordenados[0],
        "maximo": ordenados[-1],
    }


def tabela_descritiva(registros):
    chaves = sorted({
        (registro["cenario"], registro["harness"], registro["modelo"],
         registro["prompt"])
        for registro in registros
    })
    linhas = []
    for cenario, harness, modelo, prompt in chaves:
        grupo = [
            registro for registro in registros
            if (registro["cenario"], registro["harness"], registro["modelo"],
                registro["prompt"]) == (cenario, harness, modelo, prompt)
        ]
        linha = {
            "cenario": cenario,
            "harness": harness,
            "modelo": modelo,
            "prompt": prompt,
            "n_rodadas": len(grupo),
        }
        avisos = []
        for metrica, nome in METRICAS:
            valores = [registro[metrica] for registro in grupo
                       if registro[metrica] is not None]
            estatistica = _estatisticas(valores)
            nulos = len(grupo) - estatistica["n"]
            linha[f"n_{nome}"] = estatistica["n"]
            linha[f"nulos_{nome}"] = nulos
            linha[f"media_{nome}"] = estatistica["media"]
            linha[f"mediana_{nome}"] = estatistica["mediana"]
            linha[f"amplitude_{nome}"] = estatistica["amplitude"]
            linha[f"minimo_{nome}"] = estatistica["minimo"]
            linha[f"maximo_{nome}"] = estatistica["maximo"]
            if estatistica["n"] == 0:
                avisos.append(f"{nome}: n=0 (sem observação)")
            elif estatistica["n"] < 3:
                avisos.append(
                    f"{nome}: n={estatistica['n']} < 3 "
                    "(média descritiva, sem inferência)")

        builds = [registro["build_num"] for registro in grupo
                  if registro["build_num"] is not None]
        linha["build_observados"] = len(builds)
        linha["build_aprovados"] = sum(builds)
        linha["build_proporcao"] = (
            sum(builds) / len(builds) if builds else None)
        linha["build_nulos"] = len(grupo) - len(builds)
        if not builds:
            avisos.append("build: sem observação")
        elif len(builds) < 3:
            avisos.append(
                f"build: n={len(builds)} < 3 "
                "(proporção descritiva, sem inferência)")

        nao_observados = [
            registro["criterios_nao_observados"] for registro in grupo
            if registro["criterios_nao_observados"] is not None
        ]
        linha["nao_observados_observados"] = len(nao_observados)
        linha["nao_observados_total"] = (
            sum(nao_observados) if nao_observados else None)
        linha["nao_observados_media"] = (
            sum(nao_observados) / len(nao_observados)
            if nao_observados else None)
        linha["nao_observados_nulos"] = (
            len(grupo) - len(nao_observados))
        if not nao_observados:
            avisos.append("criterios_nao_observados: sem observação")
        elif len(nao_observados) < 3:
            avisos.append(
                f"criterios_nao_observados: n={len(nao_observados)} < 3 "
                "(contagem descritiva, sem inferência)")

        linha["n_esperado"] = 3
        linha["celula_completa"] = (
            len(grupo) == 3
            and all(registro["B"] is not None for registro in grupo))
        linha["n_status_completed"] = sum(
            1 for registro in grupo
            if registro["status_execucao"] == "completed")
        linha["n_status_timeout"] = sum(
            1 for registro in grupo
            if registro["status_execucao"] == "timeout")
        linha["n_status_failed"] = sum(
            1 for registro in grupo
            if registro["status_execucao"] == "failed")
        linha["n_sem_avaliacao"] = sum(
            1 for registro in grupo if registro["aprovados_ids"] is None)
        provedores = sorted({registro["provedor"] for registro in grupo})
        linha["provedores"] = ";".join(provedores) if provedores else None
        linha["n_desvio_provedor"] = sum(
            1 for registro in grupo if registro["desvio_provedor"])

        if len(grupo) < 3:
            avisos.insert(
                0, f"celula: n_rodadas={len(grupo)} < 3")
        if linha["n_B"] == 0:
            avisos.insert(0, "celula: sem observação de B")

        linha["avisos"] = " | ".join(avisos)
        linhas.append(linha)

    return linhas


# ---------------------------------------------------------------------------
# Comparações pré-especificadas
# ---------------------------------------------------------------------------


def _valores(registros, metrica):
    return [registro[metrica] for registro in registros
            if registro[metrica] is not None]


def _linha_metrica(registros, metrica):
    estatistica = _estatisticas(_valores(registros, metrica))
    return (
        estatistica["n"],
        len(registros) - estatistica["n"],
        estatistica["media"],
        estatistica["mediana"],
    )


def comparacoes_harness(registros):
    """Efeito do harness dentro de modelo × cenário × prompt."""
    grupos = {}
    for registro in registros:
        chave = (registro["cenario"], registro["modelo"], registro["prompt"])
        grupos.setdefault(chave, []).append(registro)

    longas = []
    amplitudes = []
    for cenario, modelo, prompt in sorted(grupos):
        grupo = grupos[(cenario, modelo, prompt)]
        harnesses = sorted({registro["harness"] for registro in grupo})
        for metrica, nome in METRICAS:
            medias = []
            for harness in harnesses:
                registros_harness = [
                    registro for registro in grupo
                    if registro["harness"] == harness]
                n, nulos, media, mediana = _linha_metrica(
                    registros_harness, metrica)
                if n == 0:
                    continue
                longas.append({
                    "comparacao": "harness",
                    "cenario": cenario,
                    "modelo": modelo,
                    "prompt": prompt,
                    "metrica": nome,
                    "grupo": harness,
                    "n": n,
                    "nulos": nulos,
                    "media": media,
                    "mediana": mediana,
                    "base": "por_execucao",
                })
                medias.append((media, harness))
            if len(medias) >= 2:
                menor = min(medias)
                maior = max(medias)
                amplitudes.append({
                    "comparacao": "harness",
                    "cenario": cenario,
                    "modelo": modelo,
                    "prompt": prompt,
                    "metrica": nome,
                    "n_grupos": len(medias),
                    "menor_grupo": menor[1],
                    "menor_media": menor[0],
                    "maior_grupo": maior[1],
                    "maior_media": maior[0],
                    "amplitude_media": maior[0] - menor[0],
                    "base": "por_execucao",
                })
    return longas, amplitudes


def comparacoes_prompt(registros):
    """Efeito do prompt dentro de cada cenário, separando A de B."""
    grupos = {}
    for registro in registros:
        grupos.setdefault(registro["cenario"], []).append(registro)

    longas = []
    amplitudes = []
    for cenario in sorted(grupos):
        grupo = grupos[cenario]
        prompts = sorted({registro["prompt"] for registro in grupo})
        for metrica, nome in METRICAS:
            medias = []
            for prompt in prompts:
                registros_prompt = [
                    registro for registro in grupo
                    if registro["prompt"] == prompt]
                n, nulos, media, mediana = _linha_metrica(
                    registros_prompt, metrica)
                if n == 0:
                    continue
                longas.append({
                    "comparacao": "prompt",
                    "cenario": cenario,
                    "metrica": nome,
                    "grupo": prompt,
                    "n": n,
                    "nulos": nulos,
                    "media": media,
                    "mediana": mediana,
                    "base": "por_execucao",
                })
                medias.append((media, prompt))
            if len(medias) >= 2:
                menor = min(medias)
                maior = max(medias)
                amplitudes.append({
                    "comparacao": "prompt",
                    "cenario": cenario,
                    "metrica": nome,
                    "n_grupos": len(medias),
                    "menor_grupo": menor[1],
                    "menor_media": menor[0],
                    "maior_grupo": maior[1],
                    "maior_media": maior[0],
                    "amplitude_media": maior[0] - menor[0],
                    "base": "por_execucao",
                })
    return longas, amplitudes


# ---------------------------------------------------------------------------
# Repetições, cobertura, cenários, sensibilidade e distribuições
# ---------------------------------------------------------------------------


def classe_falha(registro):
    """Partição operacional da seção 9.8, na ordem de precedência."""
    if registro["aprovados_ids"] is None:
        return "sem_avaliacao"
    if registro["status_execucao"] == "failed":
        return "falha_processo"
    if registro["status_execucao"] == "timeout":
        return "timeout"
    if registro["build"] == "reprovado":
        return "falha_build"
    if (registro["criterios_nao_observados"] or 0) > 0:
        return "nao_observado"
    if registro["B"] is not None and registro["B"] < 100:
        return "deficit_funcional"
    return "completo"


def tabela_repeticoes(registros):
    """Uma linha por execução, ordenada por `run_id`."""
    linhas = []
    for registro in sorted(registros, key=lambda item: item["run_id"]):
        linhas.append({
            "run_id": registro["run_id"],
            "cenario": registro["cenario"],
            "harness": registro["harness"],
            "modelo": registro["modelo"],
            "provedor": registro["provedor"],
            "prompt": registro["prompt"],
            "repeticao": registro["repeticao"],
            "status_execucao": registro["status_execucao"],
            "B": registro["B"],
            "A": registro["A"],
            "autonomia": registro["autonomia"],
            "tempo_s": registro["tempo_s"],
            "custo_usd": registro["custo_usd"],
            "build": registro["build"],
            "criterios_aprovados": (
                None if registro["aprovados_ids"] is None
                else registro["criterios_aprovados"]),
            "criterios_nao_observados": registro["criterios_nao_observados"],
            "classe_falha": classe_falha(registro),
            "desvio_provedor": registro["desvio_provedor"],
            "avaliacao_presente": registro["aprovados_ids"] is not None,
            "observacoes": registro["observacoes"],
        })
    return linhas


def _celulas_observadas(grupo):
    return {(registro["harness"], registro["modelo"], registro["prompt"])
            for registro in grupo}


def tabela_cobertura(registros, protocolo):
    """Cobertura por cenário e lista de execuções esperadas e ausentes."""
    linhas = []
    faltantes = []
    for cenario in sorted({registro["cenario"] for registro in registros}):
        grupo = [registro for registro in registros
                 if registro["cenario"] == cenario]
        observadas = _celulas_observadas(grupo)
        completas = 0
        for chave in sorted(observadas):
            celula = [
                registro for registro in grupo
                if (registro["harness"], registro["modelo"],
                    registro["prompt"]) == chave]
            if len(celula) == 3 and all(
                    registro["B"] is not None for registro in celula):
                completas += 1
        b_nulos = sum(1 for registro in grupo if registro["B"] is None)
        a_nulos = sum(1 for registro in grupo if registro["A"] is None)
        linhas_faltantes = LINHAS_ESPERADAS - len(grupo)
        completo = (
            len(grupo) == LINHAS_ESPERADAS
            and completas == CELULAS_ESPERADAS
            and b_nulos == 0
            and a_nulos == 0)
        if completo:
            observacao = (
                "completo para análise: 81 linhas, 27 células completas, "
                "sem nulos em B e A")
        else:
            observacao = (
                f"parcial: {len(grupo)}/{LINHAS_ESPERADAS} linhas, "
                f"{completas}/{CELULAS_ESPERADAS} células completas, "
                f"B_nulos={b_nulos}, A_nulos={a_nulos}")
        linhas.append({
            "cenario": cenario,
            "linhas_esperadas": LINHAS_ESPERADAS,
            "linhas_observadas": len(grupo),
            "linhas_faltantes": linhas_faltantes,
            "celulas_esperadas": CELULAS_ESPERADAS,
            "celulas_observadas": len(observadas),
            "celulas_completas": completas,
            "celulas_incompletas": len(observadas) - completas,
            "B_nulos": b_nulos,
            "A_nulos": a_nulos,
            "status_completed": sum(
                1 for registro in grupo
                if registro["status_execucao"] == "completed"),
            "status_timeout": sum(
                1 for registro in grupo
                if registro["status_execucao"] == "timeout"),
            "status_failed": sum(
                1 for registro in grupo
                if registro["status_execucao"] == "failed"),
            "sem_avaliacao": sum(
                1 for registro in grupo if registro["aprovados_ids"] is None),
            "completo_para_analise": completo,
            "observacao": observacao,
        })

        presentes = {
            (registro["harness"], registro["modelo"], registro["prompt"],
             registro["repeticao"]) for registro in grupo}
        modelos = sorted(protocolo["rotas"])
        for harness in HARNESSES:
            for modelo in modelos:
                for prompt in PROMPTS:
                    for repeticao in (1, 2, 3):
                        chave = (harness, modelo, prompt, repeticao)
                        if chave in presentes:
                            continue
                        faltantes.append({
                            "cenario": cenario,
                            "harness": harness,
                            "modelo": modelo,
                            "prompt": prompt,
                            "repeticao": repeticao,
                            "run_id_esperado": _run_id_esperado(
                                cenario, harness, modelo, prompt, repeticao),
                            "motivo": "ausente",
                        })
    faltantes.sort(key=lambda linha: (
        linha["cenario"], linha["run_id_esperado"]))
    return linhas, faltantes


def comparacoes_cenario(registros):
    """Comparação descritiva entre cenários, com referência declarada."""
    cenarios = sorted({registro["cenario"] for registro in registros})
    referencia = "site" if "site" in cenarios else (cenarios[0] if cenarios
                                                    else None)
    medias = {}
    linhas = []
    for cenario in cenarios:
        grupo = [registro for registro in registros
                 if registro["cenario"] == cenario]
        for metrica, nome in METRICAS:
            estatistica, aviso = _resumo(grupo, metrica)
            medias[(cenario, nome)] = estatistica["media"]
            linhas.append({
                "comparacao": "cenario",
                "cenario": cenario,
                "metrica": nome,
                "n": estatistica["n"],
                "nulos": len(grupo) - estatistica["n"],
                "media": estatistica["media"],
                "mediana": estatistica["mediana"],
                "amplitude": estatistica["amplitude"],
                "minimo": estatistica["minimo"],
                "maximo": estatistica["maximo"],
                "referencia": referencia,
                "diferenca_media_para_referencia": None,
                "base": BASE,
                "aviso": aviso,
            })
    if len(cenarios) >= 2:
        for linha in linhas:
            media = linha["media"]
            media_ref = medias.get((referencia, linha["metrica"]))
            if (linha["cenario"] != referencia and media is not None
                    and media_ref is not None):
                linha["diferenca_media_para_referencia"] = media - media_ref
    return linhas


def _filtro_conjunto(conjunto, registro):
    if conjunto == "principal":
        return True
    if conjunto == "sem_falha_execucao":
        return registro["status_execucao"] != "failed"
    if conjunto == "sem_desvio_provedor":
        return not registro["desvio_provedor"]
    return (registro["status_execucao"] != "failed"
            and not registro["desvio_provedor"])


def tabela_sensibilidade(registros):
    cenarios = sorted({registro["cenario"] for registro in registros})
    linhas = []
    for conjunto, motivo in CONJUNTOS_SENSIBILIDADE:
        filtrados = [
            registro for registro in registros
            if _filtro_conjunto(conjunto, registro)]
        for cenario in cenarios + ["total"]:
            grupo = (filtrados if cenario == "total"
                     else [registro for registro in filtrados
                           if registro["cenario"] == cenario])
            for metrica, nome in METRICAS:
                estatistica, aviso = _resumo(grupo, metrica)
                linhas.append({
                    "conjunto": conjunto,
                    "cenario": cenario,
                    "metrica": nome,
                    "n": estatistica["n"],
                    "nulos": len(grupo) - estatistica["n"],
                    "media": estatistica["media"],
                    "mediana": estatistica["mediana"],
                    "amplitude": estatistica["amplitude"],
                    "minimo": estatistica["minimo"],
                    "maximo": estatistica["maximo"],
                    "motivo_exclusao": motivo,
                    "aviso": aviso,
                })
    return linhas


def tabela_por_provedor(registros, protocolo):
    grupos = {}
    for registro in registros:
        chave = (registro["cenario"], registro["modelo"],
                 registro["provedor"])
        grupos.setdefault(chave, []).append(registro)

    linhas = []
    for cenario, modelo, provedor in sorted(grupos):
        grupo = grupos[(cenario, modelo, provedor)]
        esperado = protocolo["rotas"][modelo]
        desvio = provedor != esperado
        for metrica, nome in METRICAS:
            estatistica, aviso = _resumo(grupo, metrica)
            linhas.append({
                "cenario": cenario,
                "modelo": modelo,
                "provedor": provedor,
                "provedor_esperado": esperado,
                "desvio": desvio,
                "metrica": nome,
                "n": estatistica["n"],
                "nulos": len(grupo) - estatistica["n"],
                "media": estatistica["media"],
                "mediana": estatistica["mediana"],
                "amplitude": estatistica["amplitude"],
                "minimo": estatistica["minimo"],
                "maximo": estatistica["maximo"],
                "aviso": aviso,
            })
    return linhas


def tabela_distribuicao_falhas(registros):
    chaves = sorted({
        (registro["cenario"], registro["harness"], registro["modelo"],
         registro["prompt"])
        for registro in registros
    })
    linhas = []
    for cenario, harness, modelo, prompt in chaves:
        grupo = [
            registro for registro in registros
            if (registro["cenario"], registro["harness"], registro["modelo"],
                registro["prompt"]) == (cenario, harness, modelo, prompt)
        ]
        contagens = {classe: 0 for classe in CLASSES_FALHA}
        for registro in grupo:
            contagens[classe_falha(registro)] += 1
        if sum(contagens.values()) != len(grupo):
            raise ErroAnalise(
                "partição de falhas incoerente na célula "
                f"{cenario}/{harness}/{modelo}/{prompt}")
        for classe in CLASSES_FALHA:
            linhas.append({
                "cenario": cenario,
                "harness": harness,
                "modelo": modelo,
                "prompt": prompt,
                "classe": classe,
                "n": contagens[classe],
                "n_rodadas": len(grupo),
                "proporcao": contagens[classe] / len(grupo),
                "base": "por_rodada",
            })
    return linhas


def tabela_variacao_repeticao(registros):
    chaves = sorted({
        (registro["cenario"], registro["harness"], registro["modelo"],
         registro["prompt"])
        for registro in registros
    })
    linhas = []
    for cenario, harness, modelo, prompt in chaves:
        grupo = [
            registro for registro in registros
            if (registro["cenario"], registro["harness"], registro["modelo"],
                registro["prompt"]) == (cenario, harness, modelo, prompt)
        ]
        por_repeticoes = {registro["repeticao"]: registro
                          for registro in grupo}
        for metrica, nome in METRICAS:
            valores = {}
            for repeticao in (1, 2, 3):
                registro = por_repeticoes.get(repeticao)
                valores[repeticao] = (
                    None if registro is None else registro[metrica])
            avisos = []
            for repeticao in (1, 2, 3):
                if repeticao not in por_repeticoes:
                    avisos.append(f"R{repeticao} ausente")
                elif valores[repeticao] is None:
                    avisos.append(
                        f"R{repeticao} sem observação de {nome}")
            nao_nulos = [valor for valor in valores.values()
                         if valor is not None]
            if len(nao_nulos) >= 2:
                amplitude = max(nao_nulos) - min(nao_nulos)
            else:
                amplitude = None
                avisos.append("menos de duas médias não nulas")
            linhas.append({
                "cenario": cenario,
                "harness": harness,
                "modelo": modelo,
                "prompt": prompt,
                "metrica": nome,
                "n_R1": 1 if valores[1] is not None else 0,
                "n_R2": 1 if valores[2] is not None else 0,
                "n_R3": 1 if valores[3] is not None else 0,
                "media_R1": valores[1],
                "media_R2": valores[2],
                "media_R3": valores[3],
                "amplitude_entre_repeticoes": amplitude,
                "nulos_R1": (
                    1 if 1 in por_repeticoes and valores[1] is None else 0),
                "nulos_R2": (
                    1 if 2 in por_repeticoes and valores[2] is None else 0),
                "nulos_R3": (
                    1 if 3 in por_repeticoes and valores[3] is None else 0),
                "aviso": " | ".join(avisos) if avisos else None,
            })
    return linhas


def tabela_interacao_harness_modelo(registros):
    grupos = {}
    for registro in registros:
        chave = (registro["cenario"], registro["modelo"], registro["prompt"])
        grupos.setdefault(chave, []).append(registro)

    linhas = []
    for cenario, modelo, prompt in sorted(grupos):
        grupo = grupos[(cenario, modelo, prompt)]
        harnesses = sorted({registro["harness"] for registro in grupo})
        for metrica, nome in METRICAS:
            medias = {}
            for harness in harnesses:
                celula = [registro for registro in grupo
                          if registro["harness"] == harness]
                estatistica = _estatisticas(_valores(celula, metrica))
                if estatistica["n"] > 0:
                    medias[harness] = estatistica
            if len(medias) < 2:
                continue
            ordenadas = sorted(
                ((estatistica["media"], harness, estatistica["n"])
                 for harness, estatistica in medias.items()),
                key=lambda item: (item[0], item[1]))
            menor, maior = ordenadas[0], ordenadas[-1]
            avisos = []
            for harness, estatistica in sorted(medias.items()):
                if estatistica["n"] < 3:
                    avisos.append(
                        f"{harness}: n={estatistica['n']} < 3")
            if len(medias) < len(HARNESSES):
                avisos.append("menos de três harnesses")
            linhas.append({
                "cenario": cenario,
                "modelo": modelo,
                "prompt": prompt,
                "metrica": nome,
                "harness_menor": menor[1],
                "media_menor": menor[0],
                "harness_maior": maior[1],
                "media_maior": maior[0],
                "amplitude_entre_harnesses": maior[0] - menor[0],
                "n_harnesses": len(medias),
                "aviso": " | ".join(avisos) if avisos else None,
            })
    return linhas


# ---------------------------------------------------------------------------
# CSV e Markdown
# ---------------------------------------------------------------------------


CABECALHO_DESCRITIVA = (
    ["cenario", "harness", "modelo", "prompt", "n_rodadas"]
    + [
        f"{estatistica}_{nome}"
        for metrica, nome in METRICAS
        for estatistica in (
            "n", "nulos", "media", "mediana", "amplitude", "minimo", "maximo")
    ]
    + [
        "build_observados", "build_aprovados", "build_proporcao",
        "build_nulos",
        "nao_observados_observados", "nao_observados_total",
        "nao_observados_media", "nao_observados_nulos",
        "n_esperado", "celula_completa", "n_status_completed",
        "n_status_timeout", "n_status_failed", "n_sem_avaliacao",
        "provedores", "n_desvio_provedor",
        "avisos",
    ]
)


def _csv_bytes(cabecalho, linhas):
    buffer = io.StringIO(newline="")
    escritor = csv.writer(buffer, lineterminator="\n")
    escritor.writerow(cabecalho)
    for linha in linhas:
        escritor.writerow([_fmt(linha.get(coluna)) for coluna in cabecalho])
    return buffer.getvalue().encode("utf-8")


def _md_linha(valores):
    celulas = []
    for valor in valores:
        texto = "" if valor is None else _fmt(valor)
        celulas.append(texto.replace("|", "\\|"))
    return "| " + " | ".join(celulas) + " |"


def _md_cabecalho(colunas):
    return "\n".join([
        _md_linha(colunas),
        "| " + " | ".join("---" for _ in colunas) + " |",
    ])


def _avisos_de(linha, prefixo):
    """Separa os avisos da célula que pertencem a uma métrica."""
    avisos = [aviso for aviso in linha["avisos"].split(" | ") if aviso]
    return "; ".join(aviso for aviso in avisos
                     if aviso.startswith(f"{prefixo}:"))


def markdown_descritiva(linhas):
    partes = [
        "# Tabela descritiva por célula",
        "",
        "Gerada por `analise/analisar.py` a partir do CSV consolidado. "
        "Cada célula é cenário × harness × modelo × prompt.",
        "",
        "- `null` é ausência de observação; nunca foi convertido em zero.",
        "- `B = 100 × critérios aprovados / 10`. "
        "`A = 100 × |aprovados ∩ solicitados| / |solicitados|`, cruzando "
        "com o mapeamento critério × prompt; fica `null` sem avaliação, "
        "sem prompt no mapeamento ou quando a rodada tem "
        "`criterios_nao_observados > 0`, porque o contrato não identifica "
        "quais critérios são `NAO_OBSERVADO`.",
        "- `criterios_aprovados` é lido como lista de ids; lista vazia é "
        "zero aprovados (observado), não `null`.",
        "- Não há índice composto nem intervalo de confiança por célula.",
        "- Célula com `n < 3` recebe o aviso explícito na coluna `avisos`; "
        "a média continua sendo apenas descritiva.",
        "- `build` é a proporção de aprovados entre os builds observados.",
        "- `criterios_nao_observados` é contado à parte e nunca somado a "
        "`criterios_aprovados`.",
        "",
    ]
    for metrica, nome in METRICAS:
        partes.append(f"## {ROTULOS[nome]}")
        partes.append("")
        partes.append(_md_cabecalho([
            "cenário", "harness", "modelo", "prompt", "n", "nulos",
            "média", "mediana", "amplitude", "mínimo", "máximo", "aviso"]))
        for linha in linhas:
            partes.append(_md_linha([
                linha["cenario"], linha["harness"], linha["modelo"],
                linha["prompt"], linha[f"n_{nome}"], linha[f"nulos_{nome}"],
                linha[f"media_{nome}"], linha[f"mediana_{nome}"],
                linha[f"amplitude_{nome}"], linha[f"minimo_{nome}"],
                linha[f"maximo_{nome}"], _avisos_de(linha, nome),
            ]))
        partes.append("")

    partes.append("## build · proporção de aprovados")
    partes.append("")
    partes.append(_md_cabecalho([
        "cenário", "harness", "modelo", "prompt", "observados",
        "aprovados", "proporção", "nulos", "aviso"]))
    for linha in linhas:
        partes.append(_md_linha([
            linha["cenario"], linha["harness"], linha["modelo"],
            linha["prompt"], linha["build_observados"],
            linha["build_aprovados"], linha["build_proporcao"],
            linha["build_nulos"], _avisos_de(linha, "build"),
        ]))
    partes.append("")

    partes.append("## critérios não observados · contagem à parte")
    partes.append("")
    partes.append(_md_cabecalho([
        "cenário", "harness", "modelo", "prompt", "observados", "total",
        "média por execução", "nulos", "aviso"]))
    for linha in linhas:
        partes.append(_md_linha([
            linha["cenario"], linha["harness"], linha["modelo"],
            linha["prompt"], linha["nao_observados_observados"],
            linha["nao_observados_total"], linha["nao_observados_media"],
            linha["nao_observados_nulos"],
            _avisos_de(linha, "criterios_nao_observados"),
        ]))
    partes.append("")

    partes.append("## estado da célula")
    partes.append("")
    partes.append(
        "`n_esperado` é 3 para toda célula do desenho. "
        "`celula_completa` é `true` quando há três linhas e B não nulo nas "
        "três. A coluna `avisos` reúne os avisos da célula e das métricas.")
    partes.append("")
    partes.append(_md_cabecalho([
        "cenário", "harness", "modelo", "prompt", "n_esperado",
        "n_rodadas", "completa", "completed", "timeout", "failed",
        "sem_avaliação", "provedores", "desvio_provedor", "avisos"]))
    for linha in linhas:
        partes.append(_md_linha([
            linha["cenario"], linha["harness"], linha["modelo"],
            linha["prompt"], linha["n_esperado"], linha["n_rodadas"],
            linha["celula_completa"], linha["n_status_completed"],
            linha["n_status_timeout"], linha["n_status_failed"],
            linha["n_sem_avaliacao"], linha["provedores"],
            linha["n_desvio_provedor"],
            linha["avisos"] if linha["avisos"] else None,
        ]))
    partes.append("")
    partes.append(_rodape_versao())
    return "\n".join(partes)


def markdown_comparacoes(harness_longas, harness_amplitudes,
                         prompt_longas, prompt_amplitudes, cenario_linhas=(),
                         referencia=None):
    partes = [
        "# Comparações pré-especificadas",
        "",
        "Somente descrição: sem teste de hipótese, sem intervalo de confiança "
        "por célula e sem índice composto. Tempo (segundos) e custo (USD) "
        "aparecem na mesma base, por execução; médias de células com `n` "
        "diferente não são somadas como se fossem equivalentes.",
        "",
        "## Efeito do harness dentro de modelo × cenário × prompt",
        "",
        _md_cabecalho([
            "cenário", "modelo", "prompt", "métrica", "harness", "n",
            "nulos", "média", "mediana"]),
    ]
    for linha in harness_longas:
        partes.append(_md_linha([
            linha["cenario"], linha["modelo"], linha["prompt"],
            linha["metrica"], linha["grupo"], linha["n"], linha["nulos"],
            linha["media"], linha["mediana"]]))
    partes.append("")
    partes.append("### Amplitude entre harnesses na mesma célula")
    partes.append("")
    partes.append(_md_cabecalho([
        "cenário", "modelo", "prompt", "métrica", "grupos", "menor",
        "média menor", "maior", "média maior", "amplitude"]))
    for linha in harness_amplitudes:
        partes.append(_md_linha([
            linha["cenario"], linha["modelo"], linha["prompt"],
            linha["metrica"], linha["n_grupos"], linha["menor_grupo"],
            linha["menor_media"], linha["maior_grupo"],
            linha["maior_media"], linha["amplitude_media"]]))
    partes.append("")

    partes.append("## Efeito do prompt dentro de cada cenário")
    partes.append("")
    partes.append("A aderência (`A`) e a referência (`B`) aparecem em linhas "
                  "separadas. Quando `A` não é derivável do CSV, a linha não "
                  "é emitida para aquele prompt.")
    partes.append("")
    partes.append(_md_cabecalho([
        "cenário", "métrica", "prompt", "n", "nulos", "média", "mediana"]))
    for linha in prompt_longas:
        partes.append(_md_linha([
            linha["cenario"], linha["metrica"], linha["grupo"], linha["n"],
            linha["nulos"], linha["media"], linha["mediana"]]))
    partes.append("")
    partes.append("### Amplitude entre prompts no mesmo cenário")
    partes.append("")
    partes.append(_md_cabecalho([
        "cenário", "métrica", "grupos", "menor", "média menor", "maior",
        "média maior", "amplitude"]))
    for linha in prompt_amplitudes:
        partes.append(_md_linha([
            linha["cenario"], linha["metrica"], linha["n_grupos"],
            linha["menor_grupo"], linha["menor_media"], linha["maior_grupo"],
            linha["maior_media"], linha["amplitude_media"]]))
    partes.append("")

    partes.append("## Comparação entre cenários")
    partes.append("")
    partes.append(
        "A referência é o cenário `site` quando presente; caso contrário, "
        "o primeiro cenário em ordem alfabética. A diferença é a média do "
        "cenário menos a média da referência, e fica `null` para a própria "
        "referência e quando há um único cenário.")
    partes.append("")
    partes.append(
        "Tipo de sistema e complexidade estão confundidos entre cenários. "
        "Qualquer diferença entre cenários não pode ser atribuída apenas à "
        "complexidade nem apenas ao tipo de sistema.")
    partes.append("")
    partes.append(_md_cabecalho([
        "cenário", "métrica", "n", "nulos", "média", "mediana",
        "amplitude", "mínimo", "máximo", "referência",
        "diferença para a referência", "aviso"]))
    for linha in cenario_linhas:
        partes.append(_md_linha([
            linha["cenario"], linha["metrica"], linha["n"], linha["nulos"],
            linha["media"], linha["mediana"], linha["amplitude"],
            linha["minimo"], linha["maximo"], linha["referencia"],
            linha["diferenca_media_para_referencia"], linha["aviso"]]))
    partes.append("")
    partes.append(_rodape_versao())
    return "\n".join(partes)


# ---------------------------------------------------------------------------
# Markdown das tabelas descritivas adicionais
# ---------------------------------------------------------------------------


def markdown_repeticoes(linhas):
    partes = [
        "# Repetições por execução",
        "",
        "Uma linha por execução, ordenada por `run_id`. Esta tabela expõe "
        "diretamente os valores de R1, R2 e R3, sem agregação.",
        "",
        "- `B`, `A`, `autonomia` e `custo_usd` são numéricos ou `null`.",
        "- `tempo_s` é sempre numérico, porque `duracao_s` é obrigatório.",
        "- `avaliacao_presente` é `false` quando `criterios_aprovados` é "
        "`null`.",
        "- `classe_falha` segue a partição da seção 9.8 do plano.",
        "",
        _md_cabecalho([
            "run_id", "cenário", "harness", "modelo", "provedor", "prompt",
            "repetição", "status", "B", "A", "autonomia", "tempo_s",
            "custo_usd", "build", "aprovados", "não observados",
            "classe_falha", "desvio_provedor", "avaliação", "observações"]),
    ]
    for linha in linhas:
        partes.append(_md_linha([
            linha["run_id"], linha["cenario"], linha["harness"],
            linha["modelo"], linha["provedor"], linha["prompt"],
            linha["repeticao"], linha["status_execucao"], linha["B"],
            linha["A"], linha["autonomia"], linha["tempo_s"],
            linha["custo_usd"], linha["build"], linha["criterios_aprovados"],
            linha["criterios_nao_observados"], linha["classe_falha"],
            linha["desvio_provedor"], linha["avaliacao_presente"],
            linha["observacoes"],
        ]))
    partes.append("")
    partes.append(_rodape_versao())
    return "\n".join(partes)


def markdown_sensibilidade(linhas, registros):
    cenarios = sorted({registro["cenario"] for registro in registros})
    contagens = []
    for cenario in cenarios + ["total"]:
        grupo = (registros if cenario == "total"
                 else [registro for registro in registros
                       if registro["cenario"] == cenario])
        failed = sum(1 for registro in grupo
                     if registro["status_execucao"] == "failed")
        desvio = sum(1 for registro in grupo if registro["desvio_provedor"])
        combinado = sum(
            1 for registro in grupo
            if registro["status_execucao"] == "failed"
            or registro["desvio_provedor"])
        contagens.append({
            "cenario": cenario,
            "principal": len(grupo),
            "failed": failed,
            "desvio": desvio,
            "combinado": combinado,
        })

    partes = [
        "# Análise de sensibilidade",
        "",
        "Quatro conjuntos sobre as mesmas linhas do CSV, sem imputação e sem "
        "substituição da tabela principal.",
        "",
        "## Linhas excluídas por motivo e cenário",
        "",
        _md_cabecalho([
            "cenário", "linhas no principal", "excluídas por failed",
            "excluídas por desvio de provedor",
            "excluídas pela combinação"]),
    ]
    for contagem in contagens:
        partes.append(_md_linha([
            contagem["cenario"], contagem["principal"], contagem["failed"],
            contagem["desvio"], contagem["combinado"]]))
    partes.append("")

    partes.append("## Estatísticas por conjunto, cenário e métrica")
    partes.append("")
    partes.append(_md_cabecalho([
        "conjunto", "cenário", "métrica", "n", "nulos", "média", "mediana",
        "amplitude", "mínimo", "máximo", "aviso"]))
    for linha in linhas:
        partes.append(_md_linha([
            linha["conjunto"], linha["cenario"], linha["metrica"],
            linha["n"], linha["nulos"], linha["media"], linha["mediana"],
            linha["amplitude"], linha["minimo"], linha["maximo"],
            linha["aviso"]]))
    partes.append("")
    partes.append("## Leitura obrigatória")
    partes.append("")
    partes.append(
        "- `failed` é usado como proxy de falha de execução ou de "
        "infraestrutura. `timeout` permanece elegível, porque é um resultado "
        "previsto do experimento.")
    partes.append(
        "- O conjunto `principal` não é substituído pelo conjunto de "
        "sensibilidade. A tabela principal permanece a leitura de referência.")
    partes.append(
        "- A análise por provedor não equivale à análise por roteador. O "
        "roteador específico não está representado no contrato de 20 colunas.")
    partes.append(
        "- Nenhum valor foi imputado, estimado ou convertido de `null` para "
        "zero.")
    partes.append("")
    partes.append(_rodape_versao())
    return "\n".join(partes)


def markdown_distribuicao_falhas(linhas):
    partes = [
        "# Distribuição de falhas por célula",
        "",
        "Cada linha recebe a primeira classe aplicável, na ordem de "
        "precedência: `sem_avaliacao`, `falha_processo`, `timeout`, "
        "`falha_build`, `nao_observado`, `deficit_funcional` e `completo`.",
        "",
        "A classificação é uma partição operacional, não um julgamento "
        "adicional de qualidade. As contagens de cada célula somam o número "
        "de rodadas da célula, e `proporcao` é a contagem dividida por esse "
        "número.",
        "",
        _md_cabecalho([
            "cenário", "harness", "modelo", "prompt", "classe", "n",
            "n_rodadas", "proporção"]),
    ]
    for linha in linhas:
        partes.append(_md_linha([
            linha["cenario"], linha["harness"], linha["modelo"],
            linha["prompt"], linha["classe"], linha["n"],
            linha["n_rodadas"], linha["proporcao"]]))
    partes.append("")
    partes.append(_rodape_versao())
    return "\n".join(partes)


def markdown_variacao_repeticao(linhas):
    partes = [
        "# Variação entre repetições",
        "",
        "As repetições R1, R2 e R3 são da mesma tarefa, não de tarefas "
        "independentes. A leitura é descritiva e não sustenta generalização "
        "para outro contexto.",
        "",
        "- `n_Ri` é 0 ou 1, porque duplicatas são recusadas.",
        "- `media_Ri` é o valor da repetição ou `null`.",
        "- `amplitude_entre_repeticoes` fica `null` quando há menos de duas "
        "médias não nulas.",
        "- A coluna `aviso` registra repetição ausente ou métrica sem "
        "observação.",
        "",
        _md_cabecalho([
            "cenário", "harness", "modelo", "prompt", "métrica",
            "n_R1", "n_R2", "n_R3", "média_R1", "média_R2", "média_R3",
            "amplitude", "nulos_R1", "nulos_R2", "nulos_R3", "aviso"]),
    ]
    for linha in linhas:
        partes.append(_md_linha([
            linha["cenario"], linha["harness"], linha["modelo"],
            linha["prompt"], linha["metrica"], linha["n_R1"], linha["n_R2"],
            linha["n_R3"], linha["media_R1"], linha["media_R2"],
            linha["media_R3"], linha["amplitude_entre_repeticoes"],
            linha["nulos_R1"], linha["nulos_R2"], linha["nulos_R3"],
            linha["aviso"]]))
    partes.append("")
    partes.append(_rodape_versao())
    return "\n".join(partes)


def markdown_interacao_harness_modelo(linhas):
    partes = [
        "# Interação entre harness e modelo",
        "",
        "Este arquivo só é gerado quando pelo menos dois cenários têm "
        "`completo_para_analise = true`.",
        "",
        "A análise é exploratória. Não há teste de hipótese, valor-p, "
        "intervalo de confiança por célula nem índice composto. A leitura "
        "descreve a amplitude entre harnesses dentro de modelo, cenário e "
        "prompt, sem atribuir significância estatística.",
        "",
        "Consideram-se apenas grupos com pelo menos duas médias não nulas. "
        "`n_harnesses` é o número de harnesses com média não nula na célula.",
        "",
        _md_cabecalho([
            "cenário", "modelo", "prompt", "métrica", "harness menor",
            "média menor", "harness maior", "média maior", "amplitude",
            "n_harnesses", "aviso"]),
    ]
    for linha in linhas:
        partes.append(_md_linha([
            linha["cenario"], linha["modelo"], linha["prompt"],
            linha["metrica"], linha["harness_menor"], linha["media_menor"],
            linha["harness_maior"], linha["media_maior"],
            linha["amplitude_entre_harnesses"], linha["n_harnesses"],
            linha["aviso"]]))
    partes.append("")
    partes.append(_rodape_versao())
    return "\n".join(partes)


def markdown_limitacoes(registros, cobertura_linhas, entradas, avisos,
                        qp3_investigada, qp3_motivo):
    cenarios = sorted({registro["cenario"] for registro in registros})
    partes = [
        "# Limitações da análise",
        "",
        "Arquivo determinístico, gerado a partir do CSV consolidado. As "
        "limitações abaixo são declaradas para que nenhuma leitura exceda o "
        "que o contrato de 20 colunas permite observar.",
        "",
        "## 1. Cobertura por cenário",
        "",
        _md_cabecalho([
            "cenário", "linhas esperadas", "linhas observadas",
            "linhas faltantes", "células esperadas", "células observadas",
            "células completas", "células incompletas"]),
    ]
    for linha in cobertura_linhas:
        partes.append(_md_linha([
            linha["cenario"], linha["linhas_esperadas"],
            linha["linhas_observadas"], linha["linhas_faltantes"],
            linha["celulas_esperadas"], linha["celulas_observadas"],
            linha["celulas_completas"], linha["celulas_incompletas"]]))
    partes.append("")

    partes.append("## 2. Campos nulos por métrica e cenário")
    partes.append("")
    partes.append(_md_cabecalho([
        "cenário", "linhas", "B nulos", "A nulos", "autonomia nulos",
        "tempo nulos", "custo nulos"]))
    for cenario in cenarios:
        grupo = [registro for registro in registros
                 if registro["cenario"] == cenario]
        partes.append(_md_linha([
            cenario, len(grupo),
            sum(1 for registro in grupo if registro["B"] is None),
            sum(1 for registro in grupo if registro["A"] is None),
            sum(1 for registro in grupo if registro["autonomia"] is None),
            sum(1 for registro in grupo if registro["tempo_s"] is None),
            sum(1 for registro in grupo if registro["custo_usd"] is None)]))
    partes.append("")

    partes.append("## 3. Critérios não observados")
    partes.append("")
    partes.append(_md_cabecalho([
        "cenário", "linhas com contagem", "total", "média por execução"]))
    for cenario in cenarios:
        valores = [
            registro["criterios_nao_observados"]
            for registro in registros
            if registro["cenario"] == cenario
            and registro["criterios_nao_observados"] is not None
        ]
        partes.append(_md_linha([
            cenario, len(valores), sum(valores) if valores else None,
            (sum(valores) / len(valores)) if valores else None]))
    partes.append("")
    partes.append(
        "A contagem de critérios não observados é reportada à parte e nunca "
        "somada a `criterios_aprovados`.")
    partes.append("")
    partes.append(
        "Quando `criterios_nao_observados > 0`, a métrica A fica `null` "
        "(indeterminada), porque o contrato de 20 colunas não identifica "
        "quais critérios são `NAO_OBSERVADO`; não se converte o não "
        "observado em zero nem em reprovação. A taxa por critério das "
        "figuras usa apenas rodadas sem `NAO_OBSERVADO`, e o `n` da célula "
        "pode ser menor que 3. B permanece `100 × aprovados / 10`, com a "
        "contagem de não observados reportada à parte.")
    partes.append("")

    partes.append("## 4. Estado de QP3")
    partes.append("")
    if qp3_investigada:
        partes.append(
            "QP3 é investigada: pelo menos dois cenários têm "
            "`completo_para_analise = true`. A análise de interação é "
            "exploratória e não inclui teste de hipótese.")
    else:
        partes.append(
            "QP3 não é investigada: " + qp3_motivo + ". Os arquivos "
            "`interacao-harness-modelo.csv` e `interacao-harness-modelo.md` "
            "não são gerados.")
    partes.append("")

    partes.append("## 5. Lacunas do contrato de 20 colunas")
    partes.append("")
    partes.append(
        "- Não há ids dos critérios não observados; existe apenas a "
        "contagem.")
    partes.append(
        "- Não há contagem de `ERRO_AVALIADOR` separada das demais "
        "reprovações.")
    partes.append(
        "- Não há roteador efetivo por chamada; a coluna `provedor` registra "
        "o provedor, não o roteador.")
    partes.append(
        "- Não há contagem de chamadas de ferramenta por execução.")
    partes.append("")

    partes.append("## 6. Consequência para B e A")
    partes.append("")
    partes.append(
        "B e A não distinguem `FAIL` de `ERRO_AVALIADOR`. Fica registrada a "
        "pré-condição de que a consolidação não produza linhas com "
        "`ERRO_AVALIADOR` para a análise. A correção da consolidação está "
        "fora do escopo desta análise.")
    partes.append("")

    partes.append("## 7. Proporção de ciclos de autocorreção")
    partes.append("")
    partes.append(
        "A proporção de ciclos de autocorreção NÃO é calculável com o "
        "contrato de 20 colunas: não há campo de eventos, contagem de "
        "chamadas de ferramenta ou desfecho de teste por rodada. Nenhuma "
        "figura de autocorreção é criada e nenhum valor é estimado; a "
        "inclusão exige contrato novo.")
    partes.append("")

    partes.append("## 8. Roteador")
    partes.append("")
    partes.append(
        "O roteador específico não está representado no contrato. A análise "
        "de sensibilidade usa o provedor como tipo de integração disponível "
        "e não equivale à análise por roteador.")
    partes.append("")

    partes.append("## 9. Intervalo de confiança")
    partes.append("")
    partes.append(
        "Nenhum intervalo de confiança por célula é calculado. O `n` por "
        "célula é 3, e a leitura das médias é apenas descritiva.")
    partes.append("")

    partes.append("## 10. Índice composto")
    partes.append("")
    partes.append(
        "Nenhum índice composto é calculado. Qualidade, autonomia, tempo e "
        "custo permanecem em colunas separadas.")
    partes.append("")

    partes.append("## 11. Meta de entrada")
    partes.append("")
    for entrada in entradas:
        meta = entrada["meta"]
        if meta is None:
            partes.append(
                f"- `{entrada['arquivo']}`: meta ausente; sha256, linhas e "
                "rodadas não foram conferidos contra o arquivo irmão.")
        else:
            partes.append(
                f"- `{entrada['arquivo']}`: meta presente; "
                f"`evaluator_version={meta['evaluator_version']}`, "
                f"`rubric_version={meta['rubric_version']}`, "
                "`gerado_utc` presente: "
                f"{'sim' if meta['gerado_utc_presente'] else 'não'} "
                "(a data não é repetida nos artefatos).")
    partes.append("")

    partes.append("## 12. Avisos coletados")
    partes.append("")
    if avisos:
        for aviso in avisos:
            partes.append(f"- {aviso}")
    else:
        partes.append("- Nenhum aviso coletado na validação.")
    partes.append("")

    partes.append("## 13. Figuras exploratórias e limites adicionais")
    partes.append("")
    partes.append(
        "- `co-falha-<cenario>.svg` deriva FAIL como complemento de PASS "
        "apenas nas rodadas com `criterios_aprovados` não nulo e "
        "`criterios_nao_observados` igual a zero. Rodadas com "
        "`NAO_OBSERVADO` ou sem avaliação são excluídas e o total excluído "
        "aparece no rodapé; quais critérios são `NAO_OBSERVADO` não é "
        "inferido.")
    partes.append(
        "- `nao-observado-<cenario>.svg` calcula a taxa por harness e por "
        "célula com numerador igual à soma de `criterios_nao_observados` e "
        "denominador igual a rodadas com contagem não nula × 10. A taxa por "
        "critério não é "
        "calculada porque o contrato não identifica quais critérios são "
        "`NAO_OBSERVADO`.")
    partes.append(
        "- `custo-por-criterio-<cenario>.svg` é uma razão descritiva entre "
        "custo não nulo e critérios aprovados nas mesmas rodadas. NÃO é "
        "índice composto, medida de eficiência ou ranking.")
    partes.append(
        "- As figuras de A declaram o denominador de cada prompt e não "
        "comparam A entre prompts sem ele. A e B permanecem separados; não "
        "há índice A−B.")
    partes.append(
        "- As figuras exploratórias trazem a palavra `exploratória` no "
        "título e no `<desc>` e não sustentam inferência.")
    partes.append("")

    partes.append("## 14. Versão e reprodução")
    partes.append("")
    partes.append(
        f"Versão da análise: `{ANALISE_VERSAO}`.")
    partes.append("")
    partes.append(
        "Comando de reprodução, a partir da raiz do repositório, sem "
        "caminhos absolutos:")
    partes.append("")
    partes.append("```text")
    partes.append(
        "python3 analise/analisar.py --csv resultados-<cenario>.csv "
        "--saida <diretorio>")
    partes.append("```")
    partes.append(_rodape_versao())
    return "\n".join(partes)


# ---------------------------------------------------------------------------
# Figuras SVG desenhadas por código
# ---------------------------------------------------------------------------


def _cor_b(valor):
    if valor is None:
        return "#e6e6e6"
    t = max(0.0, min(100.0, valor)) / 100.0
    vermelho = round(247 + (8 - 247) * t)
    verde = round(251 + (48 - 251) * t)
    azul = round(255 + (107 - 255) * t)
    return f"#{vermelho:02x}{verde:02x}{azul:02x}"


def _fonte_curta(contexto):
    """Fonte declarada sem caminho absoluto: nome do CSV e SHA-256 completo."""
    return "; ".join(
        f"{entrada['arquivo']} (SHA-256 {entrada['sha256']})"
        for entrada in contexto["entradas"])


def _denominadores_texto(contexto, cenario=None):
    """Denominador de A por prompt, sempre lido do mapeamento do protocolo."""
    denominadores = contexto["denominadores"]
    if cenario:
        cenarios = [cenario]
    else:
        cenarios = sorted({
            registro["cenario"] for registro in contexto["registros"]})
    partes = []
    for nome in cenarios:
        valores = denominadores[nome]
        partes.append(
            f"{nome}: " + ", ".join(
                f"{prompt}={valores[prompt]}" for prompt in PROMPTS))
    return "; ".join(partes)


def _escala_rodape(escala):
    if escala == "0-100":
        return "escala 0–100: sim (eixo vertical)."
    if escala == "0-100-percentual":
        return ("escala 0–100: sim (percentual; cor e valor das células "
                "em 0–100).")
    return f"escala 0–100: não se aplica; {escala}"


def _resumo_n_celulas(registros):
    grupos = {}
    for registro in registros:
        chave = (
            registro["cenario"], registro["harness"], registro["modelo"],
            registro["prompt"])
        grupos.setdefault(chave, []).append(registro)
    contagens = {}
    for chave in sorted(grupos):
        nomes = "/".join(chave[1:])
        contagens.setdefault(len(grupos[chave]), []).append(nomes)
    partes = [
        f"{n} rodada(s) em {len(nomes)} célula(s)"
        for n, nomes in sorted(contagens.items())
    ]
    return partes, contagens


def _linhas_rodape(contexto, registros, *, cenario=None, escala="0-100",
                   inclui_repeticoes=False, extras=(), aviso_a=None):
    """Rodapé obrigatório de toda figura, em linhas determinísticas.

    Cobre n real por célula, nulos de B/A/custo/tempo, total de
    NAO_OBSERVADO, denominador de A por prompt, escala, repetições, versão,
    CSV de origem com SHA-256 completo, a frase exigida e a regra de célula
    vazia. `extras` recebe declarações específicas da figura.
    """
    linhas = []
    if registros:
        partes, contagens = _resumo_n_celulas(registros)
        linhas.append(
            "n por célula: " + "; ".join(partes)
            + f"; total={len(registros)} rodada(s) no escopo.")
        incompletas = []
        for n, nomes in sorted(contagens.items()):
            if n != 3:
                incompletas.extend(nomes)
        if incompletas:
            linhas.append(
                "células incompletas (n real): "
                + "; ".join(incompletas) + ".")
        else:
            linhas.append("células incompletas: nenhuma.")
    else:
        linhas.append("n por célula: sem célula observada.")

    nulos = ", ".join(
        f"{nome}={sum(1 for registro in registros if registro[metrica] is None)}"
        for metrica, nome in METRICAS)
    linhas.append(
        "null por execução: " + nulos + " (contagem no escopo da figura).")

    nao_observados = sum(
        registro["criterios_nao_observados"] for registro in registros
        if registro["criterios_nao_observados"] is not None)
    linhas.append(
        f"NAO_OBSERVADO: {nao_observados} (soma de "
        f"criterios_nao_observados nas {len(registros)} rodada(s) do "
        "escopo).")
    linhas.append(
        "denominador de A: " + _denominadores_texto(contexto, cenario)
        + " (critérios pedidos no prompt, lidos do mapeamento).")
    if aviso_a:
        linhas.append(aviso_a)
    linhas.append(_escala_rodape(escala))
    if inclui_repeticoes:
        linhas.append(
            "pontos R1, R2 e R3 expostos, inclusive valores iguais; "
            "ausência = null explícito.")
    linhas.extend(extras)
    linhas.append(f"Versão da análise: {ANALISE_VERSAO}.")
    linhas.append(
        "Fonte: CSV consolidado " + _fonte_curta(contexto) + ".")
    linhas.append(FRASE_SEM_INDICE)
    linhas.append(TEXTO_CELULA_VAZIA + ".")
    return linhas


def _quebrar_linha(texto, limite=148):
    """Quebra determinística por espaços, sem cortar palavras ou o SHA."""
    palavras = texto.split(" ")
    linhas = []
    atual = ""
    for palavra in palavras:
        candidata = palavra if not atual else atual + " " + palavra
        if len(candidata) <= limite or not atual:
            atual = candidata
        else:
            linhas.append(atual)
            atual = palavra
    if atual:
        linhas.append(atual)
    return linhas


def _linhas_quebradas(linhas, limite=148):
    resultado = []
    for linha in linhas:
        resultado.extend(_quebrar_linha(linha, limite))
    return resultado


def _altura_rodape(linhas, limite=148):
    return len(_linhas_quebradas(linhas, limite)) * 13 + 20


def _svg_rodape(largura, y, linhas):
    quebradas = _linhas_quebradas(linhas)
    elementos = [
        f'<line x1="24" y1="{_fmt(y)}" x2="{_fmt(largura - 24)}" '
        f'y2="{_fmt(y)}" stroke="#cccccc" stroke-width="1"/>',
    ]
    for indice, texto in enumerate(quebradas, start=1):
        elementos.append(_texto_svg(
            24, y + 13 * indice, texto, tamanho=9, ancora="start",
            cor="#333333"))
    return elementos


def _svg_inicio(largura, altura, titulo, descricao, contexto):
    descricao_completa = (
        f"{descricao} Versão da análise: {ANALISE_VERSAO}. "
        f"Fonte: {_fonte_curta(contexto)}. {FRASE_SEM_INDICE} "
        f"{TEXTO_CELULA_VAZIA}.")
    return [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{largura}" '
        f'height="{altura}" viewBox="0 0 {largura} {altura}" '
        'role="img" aria-labelledby="titulo descricao">',
        f'<title id="titulo">{html.escape(titulo, quote=True)} '
        f"(versão {ANALISE_VERSAO})</title>",
        f'<desc id="descricao">'
        f'{html.escape(descricao_completa, quote=True)}</desc>',
        f'<rect width="{largura}" height="{altura}" fill="#ffffff"/>',
    ]


def _svg_grupo(classe, rotulo, conteudo):
    """Agrupa elementos com um `<title>` acessível próprio."""
    return [
        f'<g class="{classe}">',
        f'<title>{html.escape(rotulo, quote=True)}</title>',
        *conteudo,
        "</g>",
    ]


def _marcador(x, y, forma, raio, cor):
    """Marcador determinístico com forma fixa por modelo."""
    if forma == "quadrado":
        return (
            f'<rect data-forma="quadrado" x="{_fmt(x - raio)}" '
            f'y="{_fmt(y - raio)}" '
            f'width="{_fmt(2 * raio)}" height="{_fmt(2 * raio)}" '
            f'fill="{cor}" stroke="#ffffff" stroke-width="1"/>')
    if forma == "triangulo":
        pontos = (f"{_fmt(x)},{_fmt(y - raio)} "
                  f"{_fmt(x + raio)},{_fmt(y + raio)} "
                  f"{_fmt(x - raio)},{_fmt(y + raio)}")
        return (
            f'<polygon data-forma="triangulo" points="{pontos}" '
            f'fill="{cor}" stroke="#ffffff" stroke-width="1"/>')
    return (
        f'<circle data-forma="circulo" cx="{_fmt(x)}" cy="{_fmt(y)}" '
        f'r="{_fmt(raio)}" fill="{cor}" stroke="#ffffff" '
        'stroke-width="1"/>')


def _texto_svg(x, y, texto, *, tamanho=12, ancora="middle", cor="#111111",
               peso="normal"):
    return (
        f'<text x="{_fmt(x)}" y="{_fmt(y)}" font-family="sans-serif" '
        f'font-size="{tamanho}" text-anchor="{ancora}" fill="{cor}" '
        f'font-weight="{peso}">{html.escape(str(texto), quote=True)}</text>')


def svg_calor(cenario, prompt, descritiva, contexto, metrica="B"):
    """Mapa de calor de B ou A com grade fixa de 3 harnesses por 3 modelos.

    As linhas seguem a ordem dos modelos do protocolo e as colunas seguem a
    ordem fixa dos harnesses. Célula sem observação usa cor neutra, o texto
    `sem dado` e `n=0`; nenhum valor é imputado. Para A, o denominador do
    prompt vem do mapeamento e aparece no título, no subtítulo e no rodapé.
    """
    celulas = {
        (linha["harness"], linha["modelo"]): linha
        for linha in descritiva
        if linha["cenario"] == cenario and linha["prompt"] == prompt
    }
    harnesses = list(HARNESSES)
    modelos = list(ROTAS_ESPERADAS)
    denominador = contexto["denominadores"][cenario][prompt]

    largura_celula = 176
    altura_celula = 92
    esquerda = 224
    topo = 152
    direita = 28
    largura = esquerda + len(harnesses) * largura_celula + direita

    titulo = f"{metrica} por harness e modelo: {cenario}, {prompt}"
    if metrica == "A":
        titulo += f" · A({prompt}) · denominador {denominador}"
    descricao = (
        "Mapa de calor com grade fixa de 3 harnesses por 3 modelos na ordem "
        "do protocolo. Cada célula mostra a média de "
        f"{metrica} e o n real. Célula sem observação aparece com cor "
        "neutra, texto sem dado e n=0.")
    if metrica == "A":
        descricao += (
            f" A é calculada apenas entre os {denominador} critérios pedidos "
            f"explicitamente em {prompt}, conforme o mapeamento critério × "
            "prompt; critério fora do mapeamento não entra em A.")

    escopo = _escopo_prompt(contexto, cenario, prompt)
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        extras=(
            f"{metrica} na célula = média das repetições; "
            f"n = repetições com {metrica} não nulo.",
        ))
    altura_conteudo = topo + len(modelos) * altura_celula + 20
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15, peso="bold"))
    subtitulo = (
        f"grade fixa 3 × 3 · valor = média de {metrica} na célula · "
        f"texto inferior = n de {metrica}")
    if metrica == "A":
        subtitulo += f" · A({prompt}) usa {denominador} critérios pedidos"
    partes.append(_texto_svg(
        largura / 2, 58, subtitulo, tamanho=11, cor="#555555"))

    for coluna, harness in enumerate(harnesses):
        x = esquerda + coluna * largura_celula + largura_celula / 2
        partes.append(_texto_svg(x, topo - 20, harness, tamanho=12,
                                 peso="bold"))
    for linha_indice, modelo in enumerate(modelos):
        y = topo + linha_indice * altura_celula + altura_celula / 2
        partes.append(_texto_svg(esquerda - 16, y + 4, modelo, tamanho=12,
                                 ancora="end"))

    for linha_indice, modelo in enumerate(modelos):
        for coluna, harness in enumerate(harnesses):
            x = esquerda + coluna * largura_celula
            y = topo + linha_indice * altura_celula
            celula = celulas.get((harness, modelo))
            media = celula[f"media_{metrica}"] if celula else None
            n = celula[f"n_{metrica}"] if celula else 0
            preenchimento = _cor_b(media)
            cor_texto = "#ffffff" if media is not None and media >= 55 \
                else "#111111"
            rotulo = (
                f"cenário={cenario}; harness={harness}; modelo={modelo}; "
                f"prompt={prompt}; "
                f"{metrica}="
                f"{_fmt_casas(media, 1) if media is not None else 'null'}; "
                f"n={n}")
            partes.extend(_svg_grupo("celula", rotulo, [
                f'<rect x="{_fmt(x + 3)}" y="{_fmt(y + 3)}" '
                f'width="{largura_celula - 6}" '
                f'height="{altura_celula - 6}" rx="4" '
                f'fill="{preenchimento}" stroke="#ffffff" stroke-width="2"/>',
                _texto_svg(
                    x + largura_celula / 2, y + altura_celula / 2 - 6,
                    _fmt_casas(media, 1) if media is not None else "sem dado",
                    tamanho=18 if media is not None else 14,
                    cor=cor_texto, peso="bold"),
                _texto_svg(
                    x + largura_celula / 2, y + altura_celula / 2 + 20,
                    f"n={n}", tamanho=11, cor=cor_texto),
            ]))

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def _limites(valores):
    menor = min(valores)
    maior = max(valores)
    if menor == maior:
        margem = max(abs(menor) * 0.05, 0.001)
        return menor - margem, maior + margem
    margem = (maior - menor) * 0.08
    return menor - margem, maior + margem


def _ticks(menor, maior, quantidade=5):
    if maior == menor:
        return [menor]
    return [menor + (maior - menor) * i / (quantidade - 1)
            for i in range(quantidade)]


def svg_dispersao(descritiva, metrica_x, rotulo_x, titulo, contexto,
                  metrica_y="B"):
    """Dispersão de B ou A contra custo/tempo, um ponto por célula.

    O rótulo acessível de cada ponto traz cenário, harness, modelo, prompt,
    valor da métrica vertical, valor do eixo horizontal e n. O rodapé lista
    os denominadores de A quando a métrica vertical é A.
    """
    pontos = [
        linha for linha in descritiva
        if linha[f"media_{metrica_x}"] is not None
        and linha[f"media_{metrica_y}"] is not None
    ]
    pontos.sort(key=lambda linha: (
        linha["cenario"], linha["harness"], linha["modelo"],
        linha["prompt"]))

    largura = 900
    topo = 96
    plot_largura = 700
    plot_altura = 360
    altura_conteudo = topo + plot_altura + 96
    nome_eixo = NOMES_EIXO[metrica_x]

    descricao = (
        f"Dispersão de {metrica_y} contra {nome_eixo}, com um ponto por "
        f"célula que tenha {metrica_y} e o valor do eixo horizontal não "
        "nulos. As cores distinguem o harness e o rótulo acessível de cada "
        "ponto traz cenário, harness, modelo, prompt, os dois valores e n.")
    if metrica_y == "A":
        descricao += (
            " A não é comparável entre prompts sem o denominador; os três "
            "denominadores do cenário aparecem no rodapé.")

    rodape = _linhas_rodape(
        contexto, contexto["registros"],
        escala=(f"eixo horizontal em {nome_eixo}; eixo vertical em 0–100."),
        aviso_a=(
            "A não é comparável entre prompts sem o denominador; "
            "os três denominadores estão declarados acima."
            if metrica_y == "A" else None),
        extras=(
            "cada ponto é uma célula cenário × harness × modelo × prompt; "
            "eixos em médias por execução.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "cada ponto é uma célula cenário × harness × modelo × prompt; "
        "eixos em médias por execução",
        tamanho=11, cor="#555555"))

    if not pontos:
        partes.append(_texto_svg(
            largura / 2, topo + plot_altura / 2, "sem observações",
            tamanho=14, cor="#777777"))
        partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
        partes.append("</svg>")
        return "\n".join(partes) + "\n"

    xs = [linha[f"media_{metrica_x}"] for linha in pontos]
    x0, x1 = _limites(xs)
    y0, y1 = 0.0, 100.0

    def px(valor):
        return 120 + (valor - x0) / (x1 - x0) * plot_largura

    def py(valor):
        return topo + plot_altura - (valor - y0) / (y1 - y0) * plot_altura

    for tick in _ticks(x0, x1):
        x = px(tick)
        partes.append(
            f'<line x1="{_fmt(x)}" y1="{topo}" x2="{_fmt(x)}" '
            f'y2="{topo + plot_altura}" stroke="#e6e6e6" stroke-width="1"/>')
        partes.append(_texto_svg(x, topo + plot_altura + 20,
                                 _fmt_tick(tick, metrica_x), tamanho=10))
    for tick in _ticks(y0, y1):
        y = py(tick)
        partes.append(
            f'<line x1="120" y1="{_fmt(y)}" '
            f'x2="{120 + plot_largura}" y2="{_fmt(y)}" '
            'stroke="#e6e6e6" stroke-width="1"/>')
        partes.append(_texto_svg(110, y + 4,
                                 _fmt_tick(tick, metrica_y), tamanho=10,
                                 ancora="end"))

    partes.append(
        f'<line x1="120" y1="{topo + plot_altura}" '
        f'x2="{120 + plot_largura}" y2="{topo + plot_altura}" '
        'stroke="#333333" stroke-width="1"/>')
    partes.append(
        f'<line x1="120" y1="{topo}" x2="120" '
        f'y2="{topo + plot_altura}" stroke="#333333" stroke-width="1"/>')
    partes.append(_texto_svg(
        120 + plot_largura / 2, topo + plot_altura + 48, rotulo_x,
        tamanho=12, peso="bold"))
    meio_y = topo + plot_altura / 2
    partes.append(
        f'<text x="30" y="{_fmt(meio_y)}" font-family="sans-serif" '
        f'font-size="12" text-anchor="middle" fill="#111111" '
        'font-weight="bold" '
        f'transform="rotate(-90 30 {_fmt(meio_y)})">'
        f'{ROTULOS[metrica_y]}</text>')

    cores = {harness: CORES_HARNESS.get(harness, PALETA[i % len(PALETA)])
             for i, harness in enumerate(HARNESSES)}
    casas = 4 if metrica_x == "custo_usd" else 1
    for linha in pontos:
        x = px(linha[f"media_{metrica_x}"])
        y = py(linha[f"media_{metrica_y}"])
        rotulo = (
            f"cenário={linha['cenario']}; harness={linha['harness']}; "
            f"modelo={linha['modelo']}; prompt={linha['prompt']}; "
            f"{metrica_y}={_fmt_casas(linha[f'media_{metrica_y}'], 2)}; "
            f"{nome_eixo}={_fmt_casas(linha[f'media_{metrica_x}'], casas)}; "
            f"n_{metrica_y}={linha[f'n_{metrica_y}']}; "
            f"n_{nome_eixo}={linha[f'n_{metrica_x}']}")
        partes.extend(_svg_grupo("ponto", rotulo, [
            _marcador(x, y, "circulo", 5.5, cores[linha["harness"]]),
        ]))

    legenda_y = topo + plot_altura + 72
    legenda_x = 120
    for harness in HARNESSES:
        partes.append(
            f'<rect x="{legenda_x}" y="{legenda_y - 10}" width="12" '
            f'height="12" fill="{cores[harness]}"/>')
        partes.append(_texto_svg(
            legenda_x + 18, legenda_y, harness, tamanho=11,
            ancora="start"))
        legenda_x += 34 + 8 * len(harness)

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def _ticks_inteiros(maior, alvo=5):
    """Marcas inteiras para contagens, sem casas decimais ambíguas."""
    if maior <= 0:
        return [0, 1]
    passo = max(1, math.ceil(maior / alvo))
    limite = passo * math.ceil(maior / passo)
    return list(range(0, limite + passo, passo))


def _contraste(fundo):
    """Cor de texto legível sobre a cor de preenchimento informada."""
    vermelho = int(fundo[1:3], 16)
    verde = int(fundo[3:5], 16)
    azul = int(fundo[5:7], 16)
    luminancia = 0.299 * vermelho + 0.587 * verde + 0.114 * azul
    return "#111111" if luminancia > 150 else "#ffffff"


def svg_falhas(cenario, distribuicao, contexto):
    """Barras empilhadas por harness com as sete classes da seção 9.8.

    A orientação por harness foi mantida por ser a leitura mais direta das
    sete classes empilhadas; a legenda lista todas as classes e cada segmento
    traz contagem e proporção no rótulo acessível.
    """
    linhas = [linha for linha in distribuicao if linha["cenario"] == cenario]
    contagens = {
        harness: {classe: 0 for classe in CLASSES_FALHA}
        for harness in HARNESSES
    }
    rodadas = {harness: 0 for harness in HARNESSES}
    for linha in linhas:
        harness = linha["harness"]
        if harness not in contagens:
            continue
        contagens[harness][linha["classe"]] += linha["n"]
        rodadas[harness] += linha["n"]

    totais_classe = {
        classe: sum(contagens[harness][classe] for harness in HARNESSES)
        for classe in CLASSES_FALHA
    }

    largura = 900
    esquerda = 92
    topo = 112
    plot_largura = 660
    plot_altura = 340
    marcador = _ticks_inteiros(max(rodadas.values()) if rodadas else 0)
    limite = marcador[-1] if marcador else 0

    titulo = f"Distribuição de falhas por harness: {cenario}"
    descricao = (
        "Barras empilhadas por harness com as sete classes da partição "
        "operacional, na ordem de precedência. Cada segmento traz contagem e "
        "proporção no rótulo acessível; a legenda lista todas as classes. "
        "A orientação por harness foi escolhida por deixar a partição de "
        "cada harness imediatamente comparável.")
    escopo = [registro for registro in contexto["registros"]
              if registro["cenario"] == cenario]
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        escala="eixo vertical em contagem de rodadas.",
        extras=(
            "partição operacional das rodadas; não é julgamento adicional "
            "de qualidade.",))
    altura_conteudo = 580
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "soma das sete classes = rodadas observadas do harness no cenário · "
        "classes na ordem de precedência",
        tamanho=11, cor="#555555"))

    def py(valor):
        if limite <= 0:
            return topo + plot_altura
        return topo + plot_altura - valor / limite * plot_altura

    for tick in marcador:
        y = py(tick)
        partes.append(
            f'<line x1="{esquerda}" y1="{_fmt(y)}" '
            f'x2="{esquerda + plot_largura}" y2="{_fmt(y)}" '
            'stroke="#e6e6e6" stroke-width="1"/>')
        partes.append(_texto_svg(esquerda - 10, y + 4, tick, tamanho=10,
                                 ancora="end"))
    partes.append(
        f'<line x1="{esquerda}" y1="{topo + plot_altura}" '
        f'x2="{esquerda + plot_largura}" y2="{topo + plot_altura}" '
        'stroke="#333333" stroke-width="1"/>')
    partes.append(
        f'<line x1="{esquerda}" y1="{topo}" x2="{esquerda}" '
        f'y2="{topo + plot_altura}" stroke="#333333" stroke-width="1"/>')
    meio_y = topo + plot_altura / 2
    partes.append(
        f'<text x="24" y="{_fmt(meio_y)}" font-family="sans-serif" '
        f'font-size="12" text-anchor="middle" fill="#111111" '
        'font-weight="bold" '
        f'transform="rotate(-90 24 {_fmt(meio_y)})">'
        'rodadas observadas</text>')

    largura_barra = 120
    passo = plot_largura / len(HARNESSES)
    for indice, harness in enumerate(HARNESSES):
        centro = esquerda + passo * indice + passo / 2
        x = centro - largura_barra / 2
        total = rodadas[harness]
        partes.append(_texto_svg(centro, topo + plot_altura + 22, harness,
                                 tamanho=12, peso="bold"))
        if total == 0:
            partes.append(
                f'<rect x="{_fmt(x)}" y="{_fmt(topo + plot_altura - 2)}" '
                f'width="{largura_barra}" height="2" fill="#bbbbbb"/>')
            partes.append(_texto_svg(
                centro, topo + plot_altura + 40, "sem rodada", tamanho=11,
                cor="#555555"))
            continue
        acumulado = 0
        for classe in CLASSES_FALHA:
            n = contagens[harness][classe]
            if n == 0:
                continue
            base_y = py(acumulado)
            topo_y = py(acumulado + n)
            altura_segmento = base_y - topo_y
            proporcao = n / total
            rotulo = (
                f"cenário={cenario}; harness={harness}; classe={classe}; "
                f"n={n}; rodadas={total}; "
                f"proporção={_fmt_casas(proporcao, 3)}")
            conteudo = [
                f'<rect x="{_fmt(x)}" y="{_fmt(topo_y)}" '
                f'width="{largura_barra}" height="{_fmt(altura_segmento)}" '
                f'fill="{CORES_CLASSE[classe]}" stroke="#ffffff" '
                'stroke-width="1"/>',
            ]
            if altura_segmento >= 15:
                cor_texto = _contraste(CORES_CLASSE[classe])
                texto = (f"{n} ({_fmt_casas(proporcao, 2)})"
                         if altura_segmento >= 28 else str(n))
                conteudo.append(_texto_svg(
                    centro, (topo_y + base_y) / 2 + 4, texto, tamanho=10,
                    cor=cor_texto))
            partes.extend(_svg_grupo("segmento", rotulo, conteudo))
            acumulado += n
        partes.append(_texto_svg(
            centro, topo + plot_altura + 40, f"rodadas={total}", tamanho=11,
            cor="#555555"))

    legenda_y = 530
    for indice, classe in enumerate(CLASSES_FALHA):
        coluna = indice % 4
        linha_indice = indice // 4
        x = 60 + coluna * 214
        y = legenda_y + linha_indice * 24
        partes.append(
            f'<rect x="{x}" y="{y - 10}" width="12" height="12" '
            f'fill="{CORES_CLASSE[classe]}"/>')
        partes.append(_texto_svg(
            x + 18, y, f"{classe} (n={totais_classe[classe]})", tamanho=11,
            ancora="start"))
    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def svg_variacao_repeticao(cenario, variacao, contexto):
    """Três painéis de B entre R1, R2 e R3, com lacunas explícitas.

    A figura preserva a leitura original de B por prompt. A figura
    `repeticoes-<cenario>.svg` acrescenta A e B no mesmo desenho.
    """
    linhas = {
        (linha["harness"], linha["modelo"], linha["prompt"]): linha
        for linha in variacao
        if linha["cenario"] == cenario and linha["metrica"] == "B"
    }

    largura = 960
    topo = 78
    altura_painel = 230
    espaco_painel = 24
    esquerda = 100
    plot_largura = 800
    plot_altura = 120
    altura_conteudo = 920

    titulo = f"Variação de B entre R1, R2 e R3: {cenario}"
    descricao = (
        "Três painéis, um por prompt. Uma linha por célula, com marcadores "
        "apenas nos valores não nulos, cores por harness e formas por "
        "modelo. Linha interrompida e marca na base do painel indicam valor "
        "null.")
    escopo = [registro for registro in contexto["registros"]
              if registro["cenario"] == cenario]
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario, inclui_repeticoes=True,
        extras=(
            "esta figura mostra apenas B; repeticoes-"
            f"{cenario}.svg mostra A e B com os três pontos.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "eixo horizontal R1, R2 e R3 · eixo vertical B · cores por harness e "
        "formas por modelo",
        tamanho=11, cor="#555555"))

    for indice_prompt, prompt in enumerate(PROMPTS):
        painel_topo = topo + indice_prompt * (altura_painel + espaco_painel)
        plot_topo = painel_topo + 30
        base_y = plot_topo + plot_altura
        trilho = base_y + 10

        partes.append(
            f'<rect x="12" y="{_fmt(painel_topo)}" width="936" '
            f'height="{altura_painel - 6}" fill="#fcfcfc" stroke="#dddddd" '
            'stroke-width="1"/>')
        partes.append(_texto_svg(
            28, painel_topo + 20, f"prompt {prompt}", tamanho=13,
            ancora="start", peso="bold"))

        for valor in (0, 25, 50, 75, 100):
            y = base_y - valor / 100.0 * plot_altura
            partes.append(
                f'<line x1="{esquerda}" y1="{_fmt(y)}" '
                f'x2="{esquerda + plot_largura}" y2="{_fmt(y)}" '
                'stroke="#e6e6e6" stroke-width="1"/>')
            partes.append(_texto_svg(
                esquerda - 10, y + 4, valor, tamanho=10, ancora="end"))

        posicoes = {
            1: esquerda + plot_largura / 6.0,
            2: esquerda + plot_largura / 2.0,
            3: esquerda + plot_largura * 5.0 / 6.0,
        }
        for repeticao, x in posicoes.items():
            partes.append(
                f'<line x1="{_fmt(x)}" y1="{_fmt(plot_topo)}" '
                f'x2="{_fmt(x)}" y2="{_fmt(base_y)}" '
                'stroke="#eeeeee" stroke-width="1"/>')
            partes.append(_texto_svg(
                x, painel_topo + altura_painel - 12, f"R{repeticao}",
                tamanho=11, peso="bold"))

        for indice_harness, harness in enumerate(HARNESSES):
            cor = CORES_HARNESS[harness]
            for indice_modelo, modelo in enumerate(ROTAS_ESPERADAS):
                linha = linhas.get((harness, modelo, prompt))
                if linha is None:
                    continue
                forma = FORMAS_MODELO[modelo]
                valores = {
                    repeticao: linha[f"media_R{repeticao}"]
                    for repeticao in (1, 2, 3)
                }

                for repeticao in (1, 2):
                    valor_a = valores[repeticao]
                    valor_b = valores[repeticao + 1]
                    if valor_a is None or valor_b is None:
                        continue
                    x_a = posicoes[repeticao]
                    x_b = posicoes[repeticao + 1]
                    y_a = base_y - valor_a / 100.0 * plot_altura
                    y_b = base_y - valor_b / 100.0 * plot_altura
                    partes.append(
                        f'<line x1="{_fmt(x_a)}" y1="{_fmt(y_a)}" '
                        f'x2="{_fmt(x_b)}" y2="{_fmt(y_b)}" '
                        f'stroke="{cor}" stroke-width="1.5"/>')

                canal = indice_harness * 3 + indice_modelo
                for repeticao in (1, 2, 3):
                    x = posicoes[repeticao]
                    valor = valores[repeticao]
                    if valor is not None:
                        y = base_y - valor / 100.0 * plot_altura
                        rotulo = (
                            f"cenário={cenario}; harness={harness}; "
                            f"modelo={modelo}; prompt={prompt}; "
                            f"R{repeticao}={_fmt_casas(valor, 1)}")
                        partes.extend(_svg_grupo("marcador", rotulo, [
                            _marcador(x, y, forma, 4.5, cor),
                        ]))
                    else:
                        y = trilho + canal * 4
                        rotulo = (
                            f"cenário={cenario}; harness={harness}; "
                            f"modelo={modelo}; prompt={prompt}; "
                            f"R{repeticao}=null")
                        partes.extend(_svg_grupo("lacuna", rotulo, [
                            f'<circle cx="{_fmt(x)}" cy="{_fmt(y)}" r="3" '
                            f'fill="#ffffff" stroke="{cor}" '
                            'stroke-width="1"/>',
                            f'<line x1="{_fmt(x - 4)}" y1="{_fmt(y)}" '
                            f'x2="{_fmt(x + 4)}" y2="{_fmt(y)}" '
                            f'stroke="{cor}" stroke-width="1"/>',
                        ]))

    legenda_y = topo + 3 * (altura_painel + espaco_painel) + 8
    x_atual = esquerda
    partes.append(_texto_svg(
        x_atual - 24, legenda_y, "harness:", tamanho=11, ancora="end"))
    for harness in HARNESSES:
        partes.append(
            f'<rect x="{_fmt(x_atual)}" y="{_fmt(legenda_y - 10)}" '
            f'width="12" height="12" fill="{CORES_HARNESS[harness]}"/>')
        partes.append(_texto_svg(
            x_atual + 18, legenda_y, harness, tamanho=11, ancora="start"))
        x_atual += 34 + 8 * len(harness)

    x_atual = esquerda
    legenda_modelos = legenda_y + 26
    partes.append(_texto_svg(
        x_atual - 24, legenda_modelos, "modelo:", tamanho=11, ancora="end"))
    for modelo in ROTAS_ESPERADAS:
        partes.extend([
            _marcador(x_atual + 6, legenda_modelos - 4,
                      FORMAS_MODELO[modelo], 5, "#555555"),
            _texto_svg(x_atual + 18, legenda_modelos, modelo, tamanho=11,
                       ancora="start"),
        ])
        x_atual += 34 + 8 * len(modelo)

    partes.append(_texto_svg(
        largura / 2, altura_conteudo - 22,
        "linha interrompida e marca na base do painel = valor null "
        "(sem observação)",
        tamanho=10, cor="#555555"))
    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


# ---------------------------------------------------------------------------
# Orquestração e gravação
# ---------------------------------------------------------------------------


def _escopo_cenario(contexto, cenario):
    return [registro for registro in contexto["registros"]
            if registro["cenario"] == cenario]


def _escopo_prompt(contexto, cenario, prompt):
    return [
        registro for registro in contexto["registros"]
        if registro["cenario"] == cenario and registro["prompt"] == prompt
    ]


def _index_descritiva(descritiva, cenario, prompt):
    return {
        (linha["harness"], linha["modelo"]): linha
        for linha in descritiva
        if linha["cenario"] == cenario and linha["prompt"] == prompt
    }


def _cor_custo(valor, maximo):
    """Verde proporcional para custo por critério (escala não 0–100)."""
    if valor is None or maximo <= 0:
        return "#e6e6e6"
    t = max(0.0, min(1.0, valor / maximo))
    vermelho = round(240 + (198 - 240) * t)
    verde = round(246 + (232 - 246) * t)
    azul = round(238 + (206 - 238) * t)
    return f"#{vermelho:02x}{verde:02x}{azul:02x}"


def _fronteira_pareto(pontos):
    """Fronteira não dominada: maximiza y e minimiza x.

    Um ponto é dominado se outro tem x menor ou igual, y maior ou igual e é
    estritamente melhor em pelo menos um eixo. Não há ranking único.
    """
    nao_dominados = []
    for ponto in pontos:
        dominado = False
        for outro in pontos:
            if outro["indice"] == ponto["indice"]:
                continue
            if (outro["x"] <= ponto["x"] and outro["y"] >= ponto["y"]
                    and (outro["x"] < ponto["x"]
                         or outro["y"] > ponto["y"])):
                dominado = True
                break
        if not dominado:
            nao_dominados.append(ponto)
    nao_dominados.sort(key=lambda ponto: (ponto["x"], ponto["y"]))
    return nao_dominados


def svg_A_B(cenario, prompt, descritiva, contexto):
    """Dois painéis 3 × 3 independentes: A à esquerda e B à direita."""
    celulas = _index_descritiva(descritiva, cenario, prompt)
    denominador = contexto["denominadores"][cenario][prompt]
    harnesses = list(HARNESSES)
    modelos = list(ROTAS_ESPERADAS)

    largura_celula = 150
    altura_celula = 96
    esquerda = 200
    largura_painel = esquerda + len(harnesses) * largura_celula + 16
    gap = 44
    largura = 40 + 2 * largura_painel + gap
    topo = 168
    altura_conteudo = topo + len(modelos) * altura_celula + 24

    titulo = f"A e B lado a lado por célula: {cenario}, {prompt}"
    descricao = (
        "Dois painéis independentes de grade fixa 3 × 3. O painel esquerdo "
        "mostra A e o painel direito mostra B; cada célula traz o valor e o "
        "n real. Não há índice A−B, diferença numérica, média ponderada nem "
        f"ranking. A({prompt}) usa {denominador} critérios pedidos.")
    escopo = _escopo_prompt(contexto, cenario, prompt)
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        extras=(
            "A e B são reportados separadamente; nenhuma diferença A−B ou "
            "índice composto é calculada.",
            f"A({prompt}) = aprovados entre os {denominador} critérios explicitamente "
            "pedidos no prompt.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "A e B em painéis separados · valor da célula e n real · "
        "sem índice A−B",
        tamanho=11, cor="#555555"))

    def desenhar_painel(x0, metrica, titulo_painel, subtitulo):
        partes.append(_texto_svg(
            x0 + largura_painel / 2, topo - 58, titulo_painel, tamanho=13,
            peso="bold"))
        partes.append(_texto_svg(
            x0 + largura_painel / 2, topo - 38, subtitulo, tamanho=10,
            cor="#555555"))
        for coluna, harness in enumerate(harnesses):
            x = x0 + esquerda + coluna * largura_celula + largura_celula / 2
            partes.append(_texto_svg(
                x, topo - 16, ABREV_HARNESS[harness], tamanho=11,
                peso="bold"))
        for linha_indice, modelo in enumerate(modelos):
            y = topo + linha_indice * altura_celula + altura_celula / 2
            partes.append(_texto_svg(
                x0 + esquerda - 12, y + 4, modelo, tamanho=10,
                ancora="end"))
        for linha_indice, modelo in enumerate(modelos):
            for coluna, harness in enumerate(harnesses):
                x = x0 + esquerda + coluna * largura_celula
                y = topo + linha_indice * altura_celula
                linha = celulas.get((harness, modelo))
                valor = linha[f"media_{metrica}"] if linha else None
                n = linha[f"n_{metrica}"] if linha else 0
                preenchimento = _cor_b(valor)
                cor_texto = _contraste(preenchimento)
                rotulo = (
                    f"cenário={cenario}; harness={harness}; "
                    f"modelo={modelo}; prompt={prompt}; {metrica}="
                    f"{_fmt_casas(valor, 1) if valor is not None else 'null'}"
                    f"; n={n}")
                partes.extend(_svg_grupo("celula", rotulo, [
                    f'<rect x="{_fmt(x + 3)}" y="{_fmt(y + 3)}" '
                    f'width="{largura_celula - 6}" '
                    f'height="{altura_celula - 6}" rx="3" '
                    f'fill="{preenchimento}" stroke="#ffffff" '
                    'stroke-width="2"/>',
                    _texto_svg(
                        x + largura_celula / 2, y + altura_celula / 2 - 4,
                        _fmt_casas(valor, 1) if valor is not None
                        else "sem dado",
                        tamanho=15 if valor is not None else 12,
                        cor=cor_texto, peso="bold"),
                    _texto_svg(
                        x + largura_celula / 2, y + altura_celula / 2 + 16,
                        f"n={n}", tamanho=10, cor=cor_texto),
                ]))

    desenhar_painel(
        40, "A", "A · aderência (0 a 100)",
        f"A({prompt}) · denominador {denominador}")
    desenhar_painel(
        40 + largura_painel + gap, "B", "B · referência (0 a 100)",
        "B = critérios aprovados / 10")

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def svg_perfil_A_B(cenario, descritiva, contexto):
    """Slope de A e de B ao longo de P1 → P2 → P3, em dois painéis."""
    largura = 980
    esquerda = 120
    plot_largura = 780
    altura_painel = 250
    topo = 96
    gap = 58

    celulas = {
        (linha["harness"], linha["modelo"], linha["prompt"]): linha
        for linha in descritiva if linha["cenario"] == cenario
    }
    posicoes = {
        prompt: esquerda + plot_largura * (indice + 0.5) / len(PROMPTS)
        for indice, prompt in enumerate(PROMPTS)
    }

    titulo = f"Perfil de A e B entre P1, P2 e P3: {cenario}"
    descricao = (
        "Dois painéis empilhados, A em cima e B embaixo. Nove séries por "
        "painel, uma por harness × modelo, ligadas entre prompts apenas "
        "quando os dois valores existem. A não é comparável entre prompts "
        "sem o denominador; os três denominadores aparecem no painel A e no "
        "rodapé.")
    escopo = _escopo_cenario(contexto, cenario)
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        aviso_a=(
            "A não é comparável entre prompts sem o denominador; "
            "P1, P2 e P3 usam denominadores diferentes."),
        extras=(
            "linha interrompida = valor null em um dos prompts; "
            "nenhum valor foi imputado.",))
    altura_conteudo = topo + 2 * (altura_painel + gap) + 70
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "uma série por harness × modelo · cores por harness · formas por "
        "modelo · eixo vertical 0–100",
        tamanho=11, cor="#555555"))

    def desenhar_painel(indice, metrica, titulo_painel):
        painel_topo = topo + indice * (altura_painel + gap)
        plot_topo = painel_topo + 34
        base_y = plot_topo + plot_altura
        partes.append(
            f'<rect x="16" y="{_fmt(painel_topo)}" width="948" '
            f'height="{altura_painel - 8}" fill="#fcfcfc" stroke="#dddddd" '
            'stroke-width="1"/>')
        partes.append(_texto_svg(
            30, painel_topo + 22, titulo_painel, tamanho=13, ancora="start",
            peso="bold"))
        for valor in (0, 25, 50, 75, 100):
            y = base_y - valor / 100.0 * plot_altura
            partes.append(
                f'<line x1="{esquerda}" y1="{_fmt(y)}" '
                f'x2="{esquerda + plot_largura}" y2="{_fmt(y)}" '
                'stroke="#e6e6e6" stroke-width="1"/>')
            partes.append(_texto_svg(
                esquerda - 12, y + 4, valor, tamanho=10, ancora="end"))
        for prompt in PROMPTS:
            x = posicoes[prompt]
            partes.append(
                f'<line x1="{_fmt(x)}" y1="{_fmt(plot_topo)}" '
                f'x2="{_fmt(x)}" y2="{_fmt(base_y)}" '
                'stroke="#eeeeee" stroke-width="1"/>')
            rotulo = prompt
            if metrica == "A":
                rotulo += (
                    f" ({contexto['denominadores'][cenario][prompt]})")
            partes.append(_texto_svg(
                x, base_y + 22, rotulo, tamanho=11, peso="bold"))
        if metrica == "A":
            partes.append(_texto_svg(
                esquerda + plot_largura / 2, base_y + 44,
                "A não é comparável entre prompts sem o denominador; "
                "cada ponto usa o denominador do próprio prompt",
                tamanho=9, cor="#7a4b00"))
        for indice_harness, harness in enumerate(HARNESSES):
            cor = CORES_HARNESS[harness]
            for modelo in ROTAS_ESPERADAS:
                valores = []
                for prompt in PROMPTS:
                    linha = celulas.get((harness, modelo, prompt))
                    valores.append(
                        None if linha is None
                        else linha[f"media_{metrica}"])
                for posicao in (0, 1):
                    valor_a = valores[posicao]
                    valor_b = valores[posicao + 1]
                    if valor_a is None or valor_b is None:
                        continue
                    x_a = posicoes[PROMPTS[posicao]]
                    x_b = posicoes[PROMPTS[posicao + 1]]
                    y_a = base_y - valor_a / 100.0 * plot_altura
                    y_b = base_y - valor_b / 100.0 * plot_altura
                    partes.append(
                        f'<line x1="{_fmt(x_a)}" y1="{_fmt(y_a)}" '
                        f'x2="{_fmt(x_b)}" y2="{_fmt(y_b)}" '
                        f'stroke="{cor}" stroke-width="1.6"/>')
                for prompt, valor in zip(PROMPTS, valores):
                    x = posicoes[prompt]
                    rotulo = (
                        f"cenário={cenario}; harness={harness}; "
                        f"modelo={modelo}; prompt={prompt}; {metrica}="
                        f"{_fmt_casas(valor, 2) if valor is not None else 'null'}")
                    if valor is None:
                        partes.extend(_svg_grupo("lacuna", rotulo, [
                            f'<circle cx="{_fmt(x)}" cy="{_fmt(base_y - 4)}" '
                            f'r="3" fill="#ffffff" stroke="{cor}" '
                            'stroke-width="1"/>',
                        ]))
                    else:
                        y = base_y - valor / 100.0 * plot_altura
                        partes.extend(_svg_grupo("marcador", rotulo, [
                            _marcador(
                                x, y, FORMAS_MODELO[modelo], 5, cor),
                        ]))

    plot_altura = 160
    desenhar_painel(0, "A", "A · aderência (0 a 100), por prompt")
    desenhar_painel(1, "B", "B · referência (0 a 100), por prompt")

    legenda_y = topo + 2 * (altura_painel + gap) + 16
    x_atual = esquerda
    partes.append(_texto_svg(
        x_atual - 24, legenda_y, "harness:", tamanho=11, ancora="end"))
    for harness in HARNESSES:
        partes.append(
            f'<rect x="{_fmt(x_atual)}" y="{_fmt(legenda_y - 10)}" '
            f'width="12" height="12" fill="{CORES_HARNESS[harness]}"/>')
        partes.append(_texto_svg(
            x_atual + 18, legenda_y, harness, tamanho=11, ancora="start"))
        x_atual += 34 + 8 * len(harness)
    x_atual = esquerda
    legenda_modelos = legenda_y + 24
    partes.append(_texto_svg(
        x_atual - 24, legenda_modelos, "modelo:", tamanho=11, ancora="end"))
    for modelo in ROTAS_ESPERADAS:
        partes.extend([
            _marcador(x_atual + 6, legenda_modelos - 4,
                      FORMAS_MODELO[modelo], 5, "#555555"),
            _texto_svg(x_atual + 18, legenda_modelos, modelo, tamanho=11,
                       ancora="start"),
        ])
        x_atual += 34 + 8 * len(modelo)

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def _pass_por_criterio(registros, cenario, prompt, criterios):
    grupos = {}
    for registro in registros:
        if registro["cenario"] != cenario or registro["prompt"] != prompt:
            continue
        grupos.setdefault(
            (registro["harness"], registro["modelo"]), []).append(registro)
    resultado = {}
    for chave, grupo in grupos.items():
        avaliados = [
            registro for registro in grupo
            if registro["aprovados_ids"] is not None
            and (registro["criterios_nao_observados"] or 0) == 0
        ]
        resultado[chave] = {
            "n": len(avaliados),
            "pass": {
                criterio: sum(
                    1 for registro in avaliados
                    if criterio in registro["aprovados_ids"])
                for criterio in criterios
            },
        }
    return resultado


def svg_criterio_celula(cenario, prompt, registros, protocolo, contexto):
    """10 critérios × 9 células, painel B e painel A com máscara."""
    criterios = list(protocolo["cenarios"][cenario]["criterios"])
    pedidos = set(protocolo["mapeamento"][cenario][prompt])
    denominador = len(pedidos)
    passos = _pass_por_criterio(registros, cenario, prompt, criterios)
    harnesses = list(HARNESSES)
    modelos = list(ROTAS_ESPERADAS)

    largura_celula = 64
    altura_celula = 38
    esquerda = 76
    largura_painel = esquerda + len(harnesses) * len(modelos) * largura_celula
    gap = 40
    largura = 30 + 2 * largura_painel + gap
    topo = 156
    altura_conteudo = topo + len(criterios) * altura_celula + 18

    titulo = (
        f"Critérios por célula: {cenario}, {prompt} · "
        f"B e A (A usa {denominador} critérios)")
    descricao = (
        "Dois painéis de 10 critérios por 9 células harness × modelo. "
        "Valor = proporção de PASS entre as repetições avaliadas, de 0 a "
        "100, com n visível. O painel esquerdo mostra B em todos os 10 "
        "critérios; o painel direito mostra A apenas nos critérios pedidos "
        f"em {prompt}, e mascara com cinza e hatch os critérios fora do "
        "mapeamento, sem zerar. A taxa por critério exclui rodadas com "
        "NAO_OBSERVADO; n pode ser menor que 3. Não observado não é contado "
        "como PASS nem como zero.")
    escopo = _escopo_prompt(contexto, cenario, prompt)
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        extras=(
            "proporção de PASS apenas entre repetições sem NAO_OBSERVADO; "
            "n = repetições elegíveis e pode ser menor que 3; não é taxa de "
            "FAIL.",
            "rodadas com NAO_OBSERVADO são excluídas do denominador porque "
            "o contrato não identifica quais critérios são não observados.",
            f"célula mascarada = critério não pedido em {prompt}; "
            "mascarar não é zerar.",
            f"A({prompt}) usa os {denominador} critérios pedidos no "
            "mapeamento; A fica null quando há NAO_OBSERVADO na rodada.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(
        '<defs><pattern id="hatch" width="6" height="6" '
        'patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<rect width="6" height="6" fill="#d9d9d9"/>'
        '<line x1="0" y1="0" x2="0" y2="6" stroke="#8f8f8f" '
        'stroke-width="2"/></pattern></defs>')
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=14,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "valor = % de PASS entre repetições avaliadas · n visível · "
        "máscara no painel A = critério fora do mapeamento do prompt",
        tamanho=10, cor="#555555"))

    def desenhar_painel(x0, metrica):
        partes.append(_texto_svg(
            x0 + largura_painel / 2, topo - 62,
            ("B · todos os 10 critérios" if metrica == "B"
             else f"A · {denominador} critérios pedidos em {prompt}"),
            tamanho=13, peso="bold"))
        for coluna, harness in enumerate(harnesses):
            for sub, modelo in enumerate(modelos):
                indice = coluna * len(modelos) + sub
                x = x0 + esquerda + indice * largura_celula
                partes.append(_texto_svg(
                    x + largura_celula / 2, topo - 34,
                    f"{ABREV_HARNESS[harness]}/{ABREV_MODELO[modelo]}",
                    tamanho=8, peso="bold"))
        for linha_indice, criterio in enumerate(criterios):
            y = topo + linha_indice * altura_celula
            partes.append(_texto_svg(
                x0 + esquerda - 10, y + altura_celula / 2 + 4, criterio,
                tamanho=10, ancora="end", peso="bold"))
            for coluna, harness in enumerate(harnesses):
                for sub, modelo in enumerate(modelos):
                    indice = coluna * len(modelos) + sub
                    x = x0 + esquerda + indice * largura_celula
                    dados = passos.get((harness, modelo), {"n": 0, "pass": {}})
                    n = dados["n"]
                    valor = (
                        100.0 * dados["pass"].get(criterio, 0) / n
                        if n else None)
                    if metrica == "A" and criterio not in pedidos:
                        rotulo_mascara = (
                            f"cenário={cenario}; harness={harness}; "
                            f"modelo={modelo}; prompt={prompt}; "
                            f"critério={criterio}; métrica=A; "
                            f"valor=não pedido em {prompt}; "
                            "motivo=critério fora do mapeamento; "
                            "n=não se aplica")
                        partes.extend(_svg_grupo("mascara", rotulo_mascara, [
                            f'<rect x="{_fmt(x + 2)}" '
                            f'y="{_fmt(y + 2)}" '
                            f'width="{largura_celula - 4}" '
                            f'height="{altura_celula - 4}" '
                            'fill="url(#hatch)" stroke="#ffffff" '
                            'stroke-width="1"/>',
                            _texto_svg(
                                x + largura_celula / 2, y + 16,
                                "não pedido", tamanho=8, cor="#333333"),
                            _texto_svg(
                                x + largura_celula / 2, y + 28,
                                f"em {prompt}", tamanho=8, cor="#333333"),
                        ]))
                        continue
                    rotulo = (
                        f"cenário={cenario}; harness={harness}; "
                        f"modelo={modelo}; prompt={prompt}; "
                        f"critério={criterio}; métrica={metrica}; "
                        f"valor="
                        f"{_fmt_casas(valor, 1) if valor is not None else 'null'}"
                        f"; n={n}")
                    preenchimento = _cor_b(valor)
                    cor_texto = _contraste(preenchimento)
                    conteudo = [
                        f'<rect x="{_fmt(x + 2)}" y="{_fmt(y + 2)}" '
                        f'width="{largura_celula - 4}" '
                        f'height="{altura_celula - 4}" '
                        f'fill="{preenchimento}" stroke="#ffffff" '
                        'stroke-width="1"/>',
                    ]
                    if valor is None:
                        conteudo.extend([
                            _texto_svg(
                                x + largura_celula / 2, y + 15,
                                "sem dado", tamanho=8, cor="#111111"),
                            _texto_svg(
                                x + largura_celula / 2, y + 28,
                                f"n={n}", tamanho=8, cor="#111111"),
                        ])
                    else:
                        conteudo.append(_texto_svg(
                            x + largura_celula / 2, y + 16,
                            _fmt_casas(valor, 0), tamanho=10,
                            cor=cor_texto, peso="bold"))
                        conteudo.append(_texto_svg(
                            x + largura_celula / 2, y + 28,
                            f"n={n}", tamanho=8, cor=cor_texto))
                    partes.extend(_svg_grupo("celula", rotulo, conteudo))

    desenhar_painel(16, "B")
    desenhar_painel(16 + largura_painel + gap, "A")

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def svg_repeticoes(cenario, registros, contexto):
    """2 colunas (A e B) × 3 linhas de prompt, com R1, R2 e R3."""
    largura = 1180
    topo = 112
    largura_painel = 540
    altura_painel = 196
    gap_x = 30
    gap_y = 26
    plot_esquerda = 52
    plot_largura = 452
    plot_altura = 118
    altura_conteudo = topo + 3 * (altura_painel + gap_y) + 86

    grupos = {}
    for registro in registros:
        if registro["cenario"] != cenario:
            continue
        chave = (registro["harness"], registro["modelo"],
                 registro["prompt"], registro["repeticao"])
        grupos[chave] = registro

    titulo = f"Repetições R1, R2 e R3 por célula, A e B: {cenario}"
    descricao = (
        "Seis painéis em duas colunas por três linhas de prompt. A coluna "
        "esquerda mostra A e a direita mostra B. Em cada painel, os três "
        "pontos R1, R2 e R3 são expostos para as nove séries harness × "
        "modelo; há deslocamento horizontal determinístico para que valores "
        "iguais não se sobreponham. Ausência é null explícito.")
    escopo = _escopo_cenario(contexto, cenario)
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario, inclui_repeticoes=True,
        extras=(
            "cada ponto é uma repetição; R1, R2 e R3 aparecem sempre, "
            "inclusive quando os três valores são iguais.",
            "deslocamento horizontal determinístico por série; nenhum "
            "sorteio é usado.",
        ))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "colunas A e B · linhas P1, P2 e P3 · eixo horizontal R1, R2 e R3 · "
        "eixo vertical 0–100",
        tamanho=11, cor="#555555"))

    for coluna, metrica in enumerate(("A", "B")):
        for linha_indice, prompt in enumerate(PROMPTS):
            x0 = 24 + coluna * (largura_painel + gap_x)
            y0 = topo + linha_indice * (altura_painel + gap_y)
            plot_topo = y0 + 38
            base_y = plot_topo + plot_altura
            partes.append(
                f'<rect x="{x0}" y="{y0}" width="{largura_painel}" '
                f'height="{altura_painel}" fill="#fcfcfc" stroke="#dddddd" '
                'stroke-width="1"/>')
            denominador = contexto["denominadores"][cenario][prompt]
            titulo_painel = f"{metrica} · {prompt}"
            if metrica == "A":
                titulo_painel += f" (denominador {denominador})"
            partes.append(_texto_svg(
                x0 + 12, y0 + 22, titulo_painel, tamanho=12,
                ancora="start", peso="bold"))
            for valor in (0, 50, 100):
                y = base_y - valor / 100.0 * plot_altura
                partes.append(
                    f'<line x1="{x0 + plot_esquerda}" y1="{_fmt(y)}" '
                    f'x2="{x0 + plot_esquerda + plot_largura}" '
                    f'y2="{_fmt(y)}" stroke="#e6e6e6" stroke-width="1"/>')
                partes.append(_texto_svg(
                    x0 + plot_esquerda - 8, y + 4, valor, tamanho=9,
                    ancora="end"))
            posicoes = {
                1: x0 + plot_esquerda + plot_largura / 6.0,
                2: x0 + plot_esquerda + plot_largura / 2.0,
                3: x0 + plot_esquerda + plot_largura * 5.0 / 6.0,
            }
            for repeticao, x in posicoes.items():
                partes.append(_texto_svg(
                    x, y0 + altura_painel - 8, f"R{repeticao}",
                    tamanho=9, peso="bold"))
            for indice_harness, harness in enumerate(HARNESSES):
                cor = CORES_HARNESS[harness]
                for indice_modelo, modelo in enumerate(ROTAS_ESPERADAS):
                    indice_serie = indice_harness * 3 + indice_modelo
                    deslocamento = (indice_serie - 4) * 3.2
                    valores = {}
                    for repeticao in (1, 2, 3):
                        registro = grupos.get(
                            (harness, modelo, prompt, repeticao))
                        valores[repeticao] = (
                            None if registro is None
                            else registro[metrica])
                    for repeticao in (1, 2):
                        valor_a = valores[repeticao]
                        valor_b = valores[repeticao + 1]
                        if valor_a is None or valor_b is None:
                            continue
                        x_a = posicoes[repeticao] + deslocamento
                        x_b = posicoes[repeticao + 1] + deslocamento
                        y_a = base_y - valor_a / 100.0 * plot_altura
                        y_b = base_y - valor_b / 100.0 * plot_altura
                        partes.append(
                            f'<line x1="{_fmt(x_a)}" y1="{_fmt(y_a)}" '
                            f'x2="{_fmt(x_b)}" y2="{_fmt(y_b)}" '
                            f'stroke="{cor}" stroke-width="1"/>')
                    for repeticao in (1, 2, 3):
                        x = posicoes[repeticao] + deslocamento
                        valor = valores[repeticao]
                        rotulo = (
                            f"cenário={cenario}; harness={harness}; "
                            f"modelo={modelo}; prompt={prompt}; "
                            f"métrica={metrica}; R{repeticao}="
                            f"{_fmt_casas(valor, 1) if valor is not None else 'null'}")
                        if valor is None:
                            partes.extend(_svg_grupo("lacuna", rotulo, [
                                f'<circle cx="{_fmt(x)}" '
                                f'cy="{_fmt(base_y + 6)}" r="2.6" '
                                f'fill="#ffffff" stroke="{cor}" '
                                'stroke-width="1"/>',
                            ]))
                        else:
                            y = base_y - valor / 100.0 * plot_altura
                            partes.extend(_svg_grupo("marcador", rotulo, [
                                _marcador(
                                    x, y, FORMAS_MODELO[modelo], 4, cor),
                            ]))

    legenda_y = topo + 3 * (altura_painel + gap_y) + 8
    x_atual = 60
    partes.append(_texto_svg(
        x_atual - 24, legenda_y, "harness:", tamanho=11, ancora="end"))
    for harness in HARNESSES:
        partes.append(
            f'<rect x="{_fmt(x_atual)}" y="{_fmt(legenda_y - 10)}" '
            f'width="12" height="12" fill="{CORES_HARNESS[harness]}"/>')
        partes.append(_texto_svg(
            x_atual + 18, legenda_y, harness, tamanho=11, ancora="start"))
        x_atual += 34 + 8 * len(harness)
    x_atual = 60
    legenda_modelos = legenda_y + 24
    partes.append(_texto_svg(
        x_atual - 24, legenda_modelos, "modelo:", tamanho=11, ancora="end"))
    for modelo in ROTAS_ESPERADAS:
        partes.extend([
            _marcador(x_atual + 6, legenda_modelos - 4,
                      FORMAS_MODELO[modelo], 5, "#555555"),
            _texto_svg(x_atual + 18, legenda_modelos, modelo, tamanho=11,
                       ancora="start"),
        ])
        x_atual += 34 + 8 * len(modelo)

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def _desenhar_pareto(partes, x0, y0, largura_painel, altura_painel,
                     pontos, metrica_x, metrica_y, titulo_painel):
    """Painel de dispersão com fronteira não dominada, sem ranking único."""
    plot_esquerda = 56
    plot_topo = 44
    plot_largura = largura_painel - 82
    plot_altura = altura_painel - 82
    nome_eixo = NOMES_EIXO[metrica_x]
    partes.append(_texto_svg(
        x0 + largura_painel / 2, y0 + 22, titulo_painel, tamanho=11,
        peso="bold"))
    if not pontos:
        partes.append(_texto_svg(
            x0 + largura_painel / 2, y0 + altura_painel / 2,
            "sem dado", tamanho=11, cor="#777777"))
        return
    xs = [ponto["x"] for ponto in pontos]
    x0d, x1d = _limites(xs)
    y0d, y1d = 0.0, 100.0

    def px(valor):
        return x0 + plot_esquerda + (valor - x0d) / (x1d - x0d) * plot_largura

    def py(valor):
        return (y0 + plot_topo + plot_altura
                - (valor - y0d) / (y1d - y0d) * plot_altura)

    for tick in _ticks(x0d, x1d, 4):
        x = px(tick)
        partes.append(
            f'<line x1="{_fmt(x)}" y1="{_fmt(y0 + plot_topo)}" '
            f'x2="{_fmt(x)}" y2="{_fmt(y0 + plot_topo + plot_altura)}" '
            'stroke="#eeeeee" stroke-width="1"/>')
        partes.append(_texto_svg(
            x, y0 + plot_topo + plot_altura + 14,
            _fmt_tick(tick, metrica_x), tamanho=8))
    for tick in (0, 25, 50, 75, 100):
        y = py(tick)
        partes.append(
            f'<line x1="{_fmt(x0 + plot_esquerda)}" y1="{_fmt(y)}" '
            f'x2="{_fmt(x0 + plot_esquerda + plot_largura)}" '
            f'y2="{_fmt(y)}" stroke="#eeeeee" stroke-width="1"/>')
        partes.append(_texto_svg(
            x0 + plot_esquerda - 8, y + 3, tick, tamanho=8,
            ancora="end"))
    partes.append(_texto_svg(
        x0 + plot_esquerda + plot_largura / 2,
        y0 + altura_painel - 4, f"{nome_eixo} (média por execução)",
        tamanho=9, peso="bold"))
    partes.append(_texto_svg(
        x0 + 12, y0 + plot_topo + plot_altura / 2, metrica_y,
        tamanho=10, peso="bold"))

    fronteira = _fronteira_pareto(pontos)
    nao_dominados = {ponto["indice"] for ponto in fronteira}
    for ponto in pontos:
        x = px(ponto["x"])
        y = py(ponto["y"])
        cor = CORES_HARNESS.get(ponto["harness"], "#777777")
        if ponto["indice"] in nao_dominados:
            partes.extend(_svg_grupo("nao-dominado", ponto["rotulo"], [
                f'<circle cx="{_fmt(x)}" cy="{_fmt(y)}" r="6.5" '
                f'fill="{cor}" stroke="#111111" stroke-width="1.5"/>',
            ]))
        else:
            partes.extend(_svg_grupo("dominado", ponto["rotulo"], [
                f'<circle cx="{_fmt(x)}" cy="{_fmt(y)}" r="3.2" '
                f'fill="#b0b0b0" stroke="#ffffff" stroke-width="1"/>',
            ]))
    for indice in range(len(fronteira) - 1):
        atual = fronteira[indice]
        seguinte = fronteira[indice + 1]
        x_a, y_a = px(atual["x"]), py(atual["y"])
        x_b, y_b = px(seguinte["x"]), py(seguinte["y"])
        partes.append(
            f'<line x1="{_fmt(x_a)}" y1="{_fmt(y_a)}" '
            f'x2="{_fmt(x_b)}" y2="{_fmt(y_a)}" stroke="#111111" '
            'stroke-width="1.2" stroke-dasharray="4 3"/>')
        partes.append(
            f'<line x1="{_fmt(x_b)}" y1="{_fmt(y_a)}" '
            f'x2="{_fmt(x_b)}" y2="{_fmt(y_b)}" stroke="#111111" '
            'stroke-width="1.2" stroke-dasharray="4 3"/>')


def _pontos_pareto(descritiva, cenario, prompt, metrica_x, metrica_y):
    pontos = []
    for linha in descritiva:
        if linha["cenario"] != cenario:
            continue
        if prompt is not None and linha["prompt"] != prompt:
            continue
        valor_x = linha[f"media_{metrica_x}"]
        valor_y = linha[f"media_{metrica_y}"]
        if valor_x is None or valor_y is None:
            continue
        pontos.append({
            "indice": len(pontos),
            "x": valor_x,
            "y": valor_y,
            "harness": linha["harness"],
            "rotulo": (
                f"cenário={cenario}; harness={linha['harness']}; "
                f"modelo={linha['modelo']}; prompt={linha['prompt']}; "
                f"{metrica_y}={_fmt_casas(valor_y, 1)}; "
                f"{NOMES_EIXO[metrica_x]}={_fmt_casas(valor_x, 4)}; "
                f"n_{metrica_y}={linha[f'n_{metrica_y}']}; "
                f"n_{NOMES_EIXO[metrica_x]}={linha[f'n_{metrica_x}']}"),
        })
    return pontos


def svg_pareto_B(cenario, descritiva, contexto):
    largura = 1040
    topo = 92
    largura_painel = 470
    altura_painel = 380
    altura_conteudo = topo + altura_painel + 54

    titulo = f"Fronteira não dominada de B: {cenario}"
    descricao = (
        "Dois painéis, B × custo e B × tempo. Cada ponto é uma célula. A "
        "fronteira não dominada maximiza B e minimiza o custo ou o tempo; não "
        "há índice composto nem ranking único. Pontos dominados aparecem em "
        "cinza e não dominados com anel escuro.")
    escopo = _escopo_cenario(contexto, cenario)
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        escala=("eixo horizontal em USD ou segundos; eixo vertical B em "
                "0–100."),
        extras=(
            "fronteira não dominada calculada por painel; maximiza B e "
            "minimiza custo/tempo; pontos não dominados marcados.",
            "sem ranking único e sem índice composto.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "B × custo e B × tempo · anel escuro e linha tracejada = fronteira "
        "não dominada · sem índice composto",
        tamanho=11, cor="#555555"))

    for indice, metrica_x in enumerate(("custo_usd", "tempo_s")):
        x0 = 40 + indice * (largura_painel + 40)
        pontos = _pontos_pareto(
            descritiva, cenario, None, metrica_x, "B")
        _desenhar_pareto(
            partes, x0, topo, largura_painel, altura_painel, pontos,
            metrica_x, "B", f"B × {NOMES_EIXO[metrica_x]}")

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def svg_pareto_A(cenario, descritiva, contexto):
    largura = 1000
    topo = 92
    largura_painel = 450
    altura_painel = 260
    gap_x = 40
    gap_y = 18
    altura_conteudo = topo + 3 * (altura_painel + gap_y) + 34

    titulo = f"Fronteira não dominada de A por prompt: {cenario}"
    descricao = (
        "Seis painéis: três prompts por duas métricas de custo/tempo. Cada "
        "painel tem a própria fronteira não dominada e o próprio denominador "
        "de A. Os prompts não são comparados entre si; não há índice "
        "composto nem ranking único.")
    escopo = _escopo_cenario(contexto, cenario)
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        aviso_a=(
            "A não é comparável entre prompts sem o denominador; cada "
            "painel usa o denominador do próprio prompt."),
        escala=("eixo horizontal em USD ou segundos; eixo vertical A em "
                "0–100."),
        extras=(
            "fronteira não dominada calculada dentro de cada prompt; "
            "maximiza A e minimiza custo/tempo.",
            "sem ranking único e sem índice composto.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "painéis por prompt e por métrica · denominador próprio de A · "
        "sem comparação de A entre prompts",
        tamanho=11, cor="#555555"))

    for linha_indice, prompt in enumerate(PROMPTS):
        denominador = contexto["denominadores"][cenario][prompt]
        for coluna, metrica_x in enumerate(("custo_usd", "tempo_s")):
            x0 = 32 + coluna * (largura_painel + gap_x)
            y0 = topo + linha_indice * (altura_painel + gap_y)
            pontos = _pontos_pareto(
                descritiva, cenario, prompt, metrica_x, "A")
            _desenhar_pareto(
                partes, x0, y0, largura_painel, altura_painel, pontos,
                metrica_x, "A",
                f"{prompt} · A({prompt}) · denominador {denominador} · "
                f"{NOMES_EIXO[metrica_x]}")

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def svg_prompt_sensibilidade(cenario, registros, contexto):
    """A e B por prompt com os três pontos de repetição em cada célula."""
    largura = 1000
    topo = 96
    altura_painel = 286
    gap = 44
    esquerda = 110
    plot_largura = 820
    plot_altura = 180
    altura_conteudo = topo + 2 * (altura_painel + gap) + 74

    grupos = {}
    for registro in registros:
        if registro["cenario"] != cenario:
            continue
        chave = (registro["harness"], registro["modelo"],
                 registro["prompt"], registro["repeticao"])
        grupos[chave] = registro

    posicoes_prompt = {
        prompt: esquerda + plot_largura * (indice + 0.5) / len(PROMPTS)
        for indice, prompt in enumerate(PROMPTS)
    }

    titulo = f"Sensibilidade ao prompt, A e B com R1/R2/R3: {cenario}"
    descricao = (
        "Dois painéis empilhados, A e B. Cada célula harness × modelo "
        "aparece nos três prompts, com os três pontos de repetição R1, R2 e "
        "R3 deslocados de forma determinística para não se sobrepor. A linha "
        "liga as médias entre prompts. O painel A declara o denominador de "
        "cada prompt; A não é comparável entre prompts sem ele.")
    escopo = _escopo_cenario(contexto, cenario)
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario, inclui_repeticoes=True,
        aviso_a=(
            "A não é comparável entre prompts sem o denominador; "
            "os três denominadores estão no painel A e acima."),
        extras=(
            "deslocamento horizontal determinístico por série e repetição; "
            "pontos iguais permanecem visíveis.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=15,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "eixo horizontal P1, P2 e P3 · três pontos por célula · eixo "
        "vertical 0–100",
        tamanho=11, cor="#555555"))

    for indice_painel, metrica in enumerate(("A", "B")):
        painel_topo = topo + indice_painel * (altura_painel + gap)
        plot_topo = painel_topo + 34
        base_y = plot_topo + plot_altura
        partes.append(
            f'<rect x="14" y="{_fmt(painel_topo)}" width="972" '
            f'height="{altura_painel}" fill="#fcfcfc" stroke="#dddddd" '
            'stroke-width="1"/>')
        partes.append(_texto_svg(
            28, painel_topo + 22,
            ("A · aderência (0 a 100)" if metrica == "A"
             else "B · referência (0 a 100)"),
            tamanho=13, ancora="start", peso="bold"))
        for valor in (0, 25, 50, 75, 100):
            y = base_y - valor / 100.0 * plot_altura
            partes.append(
                f'<line x1="{esquerda}" y1="{_fmt(y)}" '
                f'x2="{esquerda + plot_largura}" y2="{_fmt(y)}" '
                'stroke="#e6e6e6" stroke-width="1"/>')
            partes.append(_texto_svg(
                esquerda - 10, y + 4, valor, tamanho=9, ancora="end"))
        for prompt in PROMPTS:
            x = posicoes_prompt[prompt]
            denominador = contexto["denominadores"][cenario][prompt]
            rotulo = prompt if metrica == "B" else f"{prompt} ({denominador})"
            partes.append(_texto_svg(
                x, base_y + 22, rotulo, tamanho=11, peso="bold"))
        if metrica == "A":
            partes.append(_texto_svg(
                esquerda + plot_largura / 2, base_y + 44,
                "A não é comparável entre prompts sem o denominador",
                tamanho=9, cor="#7a4b00"))

        for indice_harness, harness in enumerate(HARNESSES):
            cor = CORES_HARNESS[harness]
            for indice_modelo, modelo in enumerate(ROTAS_ESPERADAS):
                indice_serie = indice_harness * 3 + indice_modelo
                deslocamento = (indice_serie - 4) * 2.8
                medias = {}
                for prompt in PROMPTS:
                    valores = []
                    for repeticao in (1, 2, 3):
                        registro = grupos.get(
                            (harness, modelo, prompt, repeticao))
                        valor = None if registro is None else registro[metrica]
                        valores.append(valor)
                        if valor is not None:
                            x = (posicoes_prompt[prompt] + deslocamento
                                 + (repeticao - 2) * 0.9)
                            y = base_y - valor / 100.0 * plot_altura
                            rotulo = (
                                f"cenário={cenario}; harness={harness}; "
                                f"modelo={modelo}; prompt={prompt}; "
                                f"métrica={metrica}; R{repeticao}="
                                f"{_fmt_casas(valor, 1)}")
                            partes.extend(_svg_grupo("marcador", rotulo, [
                                _marcador(
                                    x, y, FORMAS_MODELO[modelo], 3.6, cor),
                            ]))
                        else:
                            x = (posicoes_prompt[prompt] + deslocamento
                                 + (repeticao - 2) * 0.9)
                            rotulo = (
                                f"cenário={cenario}; harness={harness}; "
                                f"modelo={modelo}; prompt={prompt}; "
                                f"métrica={metrica}; R{repeticao}=null")
                            partes.extend(_svg_grupo("lacuna", rotulo, [
                                f'<circle cx="{_fmt(x)}" '
                                f'cy="{_fmt(base_y + 7)}" r="2.4" '
                                f'fill="#ffffff" stroke="{cor}" '
                                'stroke-width="1"/>',
                            ]))
                    nao_nulos = [valor for valor in valores
                                 if valor is not None]
                    medias[prompt] = (
                        sum(nao_nulos) / len(nao_nulos) if nao_nulos else None)
                for posicao in (0, 1):
                    valor_a = medias[PROMPTS[posicao]]
                    valor_b = medias[PROMPTS[posicao + 1]]
                    if valor_a is None or valor_b is None:
                        continue
                    x_a = posicoes_prompt[PROMPTS[posicao]] + deslocamento
                    x_b = posicoes_prompt[PROMPTS[posicao + 1]] + deslocamento
                    y_a = base_y - valor_a / 100.0 * plot_altura
                    y_b = base_y - valor_b / 100.0 * plot_altura
                    partes.append(
                        f'<line x1="{_fmt(x_a)}" y1="{_fmt(y_a)}" '
                        f'x2="{_fmt(x_b)}" y2="{_fmt(y_b)}" '
                        f'stroke="{cor}" stroke-width="1" opacity="0.65"/>')

    legenda_y = topo + 2 * (altura_painel + gap) + 10
    x_atual = esquerda
    partes.append(_texto_svg(
        x_atual - 24, legenda_y, "harness:", tamanho=11, ancora="end"))
    for harness in HARNESSES:
        partes.append(
            f'<rect x="{_fmt(x_atual)}" y="{_fmt(legenda_y - 10)}" '
            f'width="12" height="12" fill="{CORES_HARNESS[harness]}"/>')
        partes.append(_texto_svg(
            x_atual + 18, legenda_y, harness, tamanho=11, ancora="start"))
        x_atual += 34 + 8 * len(harness)
    x_atual = esquerda
    legenda_modelos = legenda_y + 24
    partes.append(_texto_svg(
        x_atual - 24, legenda_modelos, "modelo:", tamanho=11, ancora="end"))
    for modelo in ROTAS_ESPERADAS:
        partes.extend([
            _marcador(x_atual + 6, legenda_modelos - 4,
                      FORMAS_MODELO[modelo], 5, "#555555"),
            _texto_svg(x_atual + 18, legenda_modelos, modelo, tamanho=11,
                       ancora="start"),
        ])
        x_atual += 34 + 8 * len(modelo)

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def svg_co_falha(cenario, registros, protocolo, contexto):
    """Matriz exploratória 10 × 10 de coocorrência de FAIL."""
    criterios = list(protocolo["cenarios"][cenario]["criterios"])
    escopo = [registro for registro in registros
              if registro["cenario"] == cenario]
    elegiveis = [
        registro for registro in escopo
        if registro["aprovados_ids"] is not None
        and (registro["criterios_nao_observados"] or 0) == 0
    ]
    excluidas = len(escopo) - len(elegiveis)
    contagens = {(a, b): 0 for a in criterios for b in criterios}
    for registro in elegiveis:
        aprovados = set(registro["aprovados_ids"])
        falhas = [criterio for criterio in criterios
                  if criterio not in aprovados]
        for primeiro in falhas:
            for segundo in falhas:
                contagens[(primeiro, segundo)] += 1

    largura = 880
    topo = 170
    largura_celula = 74
    altura_celula = 50
    esquerda = 76
    altura_conteudo = topo + len(criterios) * altura_celula + 54

    titulo = (
        f"Coocorrência exploratória de FAIL entre critérios: {cenario}")
    descricao = (
        "Figura exploratória. Matriz 10 × 10 com o percentual de rodadas "
        "elegíveis em que dois critérios falham e a contagem k/n. FAIL é "
        "derivado como complemento de PASS somente quando "
        "criterios_aprovados não é null e criterios_nao_observados é zero. "
        "Rodadas com NAO_OBSERVADO ou sem avaliação são excluídas; não se "
        "infere quais critérios são NAO_OBSERVADO.")
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        escala="0-100-percentual",
        extras=(
            f"rodadas elegíveis: {len(elegiveis)}; excluídas: {excluidas} "
            "(criterios_nao_observados > 0 ou sem avaliação).",
            "FAIL = complemento de PASS apenas nas rodadas elegíveis; "
            "não se inventa qual critério é NAO_OBSERVADO.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=14,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "cada célula = % de rodadas elegíveis em que os dois critérios "
        "falham · texto inferior = k/n",
        tamanho=10, cor="#555555"))
    partes.append(_texto_svg(
        largura / 2, 76,
        f"n elegível = {len(elegiveis)} rodada(s) · excluídas = {excluidas} "
        "· contrato não identifica critérios NAO_OBSERVADO",
        tamanho=9, cor="#7a4b00"))

    for coluna, criterio in enumerate(criterios):
        x = esquerda + coluna * largura_celula + largura_celula / 2
        partes.append(_texto_svg(
            x, topo - 14, criterio, tamanho=9, peso="bold"))
    for linha_indice, criterio in enumerate(criterios):
        y = topo + linha_indice * altura_celula
        partes.append(_texto_svg(
            esquerda - 10, y + altura_celula / 2 + 4, criterio,
            tamanho=10, ancora="end", peso="bold"))
        for coluna, outro in enumerate(criterios):
            x = esquerda + coluna * largura_celula
            k = contagens[(criterio, outro)]
            taxa = 100.0 * k / len(elegiveis) if elegiveis else None
            preenchimento = _cor_b(taxa)
            cor_texto = _contraste(preenchimento)
            rotulo = (
                f"cenário={cenario}; critério_linha={criterio}; "
                f"critério_coluna={outro}; k={k}; n={len(elegiveis)}; "
                f"percentual="
                f"{_fmt_casas(taxa, 1) if taxa is not None else 'null'}")
            conteudo = [
                f'<rect x="{_fmt(x + 1)}" y="{_fmt(y + 1)}" '
                f'width="{largura_celula - 2}" '
                f'height="{altura_celula - 2}" '
                f'fill="{preenchimento}" stroke="#ffffff" stroke-width="1"/>',
            ]
            if taxa is not None:
                conteudo.extend([
                    _texto_svg(
                        x + largura_celula / 2, y + 19,
                        _fmt_casas(taxa, 1), tamanho=9, cor=cor_texto,
                        peso="bold"),
                    _texto_svg(
                        x + largura_celula / 2, y + 34,
                        f"{k}/{len(elegiveis)}", tamanho=7,
                        cor=cor_texto),
                ])
            partes.extend(_svg_grupo("celula", rotulo, conteudo))

    legenda_y = topo + len(criterios) * altura_celula + 24
    for indice, taxa in enumerate((0, 50, 100)):
        x = 80 + indice * 130
        partes.append(
            f'<rect x="{x}" y="{legenda_y - 12}" width="18" height="14" '
            f'fill="{_cor_b(taxa)}" stroke="#999999" stroke-width="1"/>')
        partes.append(_texto_svg(
            x + 24, legenda_y, f"{taxa}%", tamanho=9, ancora="start"))

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def svg_nao_observado(cenario, registros, contexto):
    """Taxa exploratória de NAO_OBSERVADO por harness e por célula."""
    escopo = _escopo_cenario(contexto, cenario)
    por_harness = {}
    for registro in escopo:
        if registro["criterios_nao_observados"] is None:
            continue
        dados = por_harness.setdefault(
            registro["harness"], {"no": 0, "rodadas": 0})
        dados["rodadas"] += 1
        dados["no"] += registro["criterios_nao_observados"]

    por_celula = {}
    for registro in escopo:
        if registro["criterios_nao_observados"] is None:
            continue
        chave = (registro["prompt"], registro["harness"],
                 registro["modelo"])
        dados = por_celula.setdefault(
            chave, {"no": 0, "rodadas": 0})
        dados["rodadas"] += 1
        dados["no"] += registro["criterios_nao_observados"]

    largura = 1080
    topo = 170
    altura_conteudo = topo + 316
    titulo = (
        f"Taxa exploratória de NAO_OBSERVADO por harness e célula: {cenario}")
    descricao = (
        "Figura exploratória. O contrato de 20 colunas informa apenas a "
        "contagem de critérios NAO_OBSERVADO por rodada e não identifica "
        "quais critérios são; portanto a taxa por critério não é calculada "
        "nem estimada. A taxa por harness e por célula usa numerador igual à "
        "soma de criterios_nao_observados e denominador igual a rodadas com "
        "contagem não nula × 10.")
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        escala="0-100-percentual",
        extras=(
            "o contrato de 20 colunas não identifica quais critérios são "
            "NAO_OBSERVADO; a taxa por critério não é calculada nem "
            "estimada.",
            "numerador = soma de criterios_nao_observados; denominador = "
            "rodadas com contagem não nula × 10.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=14,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "taxa por harness e por célula · limitada pelo contrato: não se "
        "sabe quais critérios são NAO_OBSERVADO",
        tamanho=10, cor="#555555"))

    painel_topo = topo + 24
    base_y = painel_topo + 180
    plot_altura = 180
    maximo = max(
        [100.0 * dados["no"] / (10.0 * dados["rodadas"])
         for dados in por_harness.values() if dados["rodadas"]]
        + [0.0])
    limite = max(1.0, math.ceil(maximo / 10.0) * 10.0)

    def py(valor):
        return base_y - valor / limite * plot_altura

    partes.append(_texto_svg(
        70, topo - 8, "por harness", tamanho=12, ancora="start",
        peso="bold"))
    for valor in (0, 25, 50, 75, 100):
        if valor > limite:
            continue
        y = py(valor)
        partes.append(
            f'<line x1="70" y1="{_fmt(y)}" x2="340" y2="{_fmt(y)}" '
            'stroke="#eeeeee" stroke-width="1"/>')
        partes.append(_texto_svg(
            62, y + 4, valor, tamanho=9, ancora="end"))
    largura_barra = 54
    passo = 270 / len(HARNESSES)
    for indice, harness in enumerate(HARNESSES):
        dados = por_harness.get(harness, {"no": 0, "rodadas": 0})
        denominador = 10.0 * dados["rodadas"]
        taxa = 100.0 * dados["no"] / denominador if denominador else None
        centro = 70 + passo * indice + passo / 2
        x = centro - largura_barra / 2
        if taxa is not None:
            altura_barra = taxa / limite * plot_altura
            partes.append(
                f'<rect x="{_fmt(x)}" y="{_fmt(base_y - altura_barra)}" '
                f'width="{largura_barra}" height="{_fmt(altura_barra)}" '
                f'fill="{CORES_HARNESS[harness]}" stroke="#ffffff" '
                'stroke-width="1"/>')
            partes.append(_texto_svg(
                centro, base_y - altura_barra - 6, _fmt_casas(taxa, 1),
                tamanho=9, peso="bold"))
        partes.append(_texto_svg(
            centro, base_y + 18, ABREV_HARNESS[harness], tamanho=10,
            peso="bold"))
        partes.append(_texto_svg(
            centro, base_y + 32, f"n={dados['rodadas']}", tamanho=8))
        partes.append(_texto_svg(
            centro, base_y + 46, f"{dados['no']}/{10 * dados['rodadas']}",
            tamanho=8))

    partes.append(_texto_svg(
        450, topo - 8, "por célula (prompt × harness × modelo)",
        tamanho=12, ancora="start", peso="bold"))
    celula_largura = 64
    celula_altura = 54
    x_base = 470
    y_base = painel_topo
    for coluna, harness in enumerate(HARNESSES):
        for sub, modelo in enumerate(ROTAS_ESPERADAS):
            indice = coluna * len(ROTAS_ESPERADAS) + sub
            x = x_base + indice * celula_largura
            partes.append(_texto_svg(
                x + celula_largura / 2, y_base - 12,
                f"{ABREV_HARNESS[harness]}/{ABREV_MODELO[modelo]}",
                tamanho=7, peso="bold"))
    for linha_indice, prompt in enumerate(PROMPTS):
        y = y_base + linha_indice * celula_altura
        partes.append(_texto_svg(
            x_base - 10, y + celula_altura / 2 + 4, prompt, tamanho=10,
            ancora="end", peso="bold"))
        for coluna, harness in enumerate(HARNESSES):
            for sub, modelo in enumerate(ROTAS_ESPERADAS):
                indice = coluna * len(ROTAS_ESPERADAS) + sub
                x = x_base + indice * celula_largura
                dados = por_celula.get(
                    (prompt, harness, modelo), {"no": 0, "rodadas": 0})
                denominador = 10 * dados["rodadas"]
                taxa = (100.0 * dados["no"] / denominador
                        if denominador else None)
                preenchimento = _cor_b(taxa)
                cor_texto = _contraste(preenchimento)
                rotulo = (
                    f"cenário={cenario}; prompt={prompt}; harness={harness}; "
                    f"modelo={modelo}; numerador={dados['no']}; "
                    f"denominador={denominador}; taxa="
                    f"{_fmt_casas(taxa, 1) if taxa is not None else 'null'}")
                conteudo = [
                    f'<rect x="{_fmt(x + 1)}" y="{_fmt(y + 1)}" '
                    f'width="{celula_largura - 2}" '
                    f'height="{celula_altura - 2}" '
                    f'fill="{preenchimento}" stroke="#ffffff" '
                    'stroke-width="1"/>',
                ]
                if taxa is None:
                    conteudo.append(_texto_svg(
                        x + celula_largura / 2, y + 30, "sem dado",
                        tamanho=7, cor="#111111"))
                else:
                    conteudo.extend([
                        _texto_svg(
                            x + celula_largura / 2, y + 20,
                            _fmt_casas(taxa, 1), tamanho=9, cor=cor_texto,
                            peso="bold"),
                        _texto_svg(
                            x + celula_largura / 2, y + 36,
                            f"{dados['no']}/{denominador}", tamanho=7,
                            cor=cor_texto),
                    ])
                partes.extend(_svg_grupo("celula", rotulo, conteudo))

    partes.append(_texto_svg(
        largura / 2, altura_conteudo - 18,
        "limitação: o contrato não identifica quais critérios são "
        "NAO_OBSERVADO; não há taxa por critério",
        tamanho=9, cor="#7a4b00"))

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def svg_custo_por_criterio(cenario, registros, contexto):
    """Custo exploratório por critério aprovado, por célula e prompt."""
    escopo = [registro for registro in registros
              if registro["cenario"] == cenario]
    dados = {}
    for registro in escopo:
        chave = (registro["prompt"], registro["harness"],
                 registro["modelo"])
        item = dados.setdefault(
            chave, {"custo": 0.0, "n_custo": 0, "aprovados": 0})
        if registro["custo_usd"] is not None:
            item["custo"] += registro["custo_usd"]
            item["n_custo"] += 1
            item["aprovados"] += registro["aprovados_contagem"] or 0
    valores = [
        item["custo"] / item["aprovados"]
        for item in dados.values()
        if item["n_custo"] and item["aprovados"]
    ]
    maximo = max(valores) if valores else 0.0

    largura = 660
    topo = 118
    largura_celula = 158
    altura_celula = 64
    altura_bloco = 3 * altura_celula + 46
    altura_conteudo = topo + 3 * altura_bloco + 30

    titulo = (
        f"Custo por critério aprovado (exploratória): {cenario} "
        "(não é índice composto)")
    descricao = (
        "Figura exploratória. Cada célula mostra a soma do custo não nulo "
        "dividida pela soma dos critérios aprovados nas mesmas rodadas, com "
        "n_custo e a quantidade de aprovados. Se não houver custo ou "
        "aprovados, a célula é null/sem dado. NÃO é índice composto nem "
        "medida de eficiência.")
    rodape = _linhas_rodape(
        contexto, escopo, cenario=cenario,
        escala="eixo em USD por critério aprovado.",
        extras=(
            "NÃO é índice composto; custo por critério aprovado é uma razão "
            "descritiva, não uma medida de eficiência.",
            "numerador = soma do custo não nulo; denominador = soma dos "
            "critérios aprovados nas mesmas rodadas.",))
    altura = altura_conteudo + _altura_rodape(rodape)

    partes = _svg_inicio(largura, altura, titulo, descricao, contexto)
    partes.append(_texto_svg(largura / 2, 34, titulo, tamanho=13,
                             peso="bold"))
    partes.append(_texto_svg(
        largura / 2, 58,
        "soma do custo não nulo ÷ soma dos critérios aprovados · "
        "n_custo e aprovados visíveis · não é índice composto",
        tamanho=10, cor="#555555"))

    for indice_prompt, prompt in enumerate(PROMPTS):
        bloco_topo = topo + indice_prompt * altura_bloco
        partes.append(_texto_svg(
            24, bloco_topo + 18, f"prompt {prompt}", tamanho=12,
            ancora="start", peso="bold"))
        for coluna, modelo in enumerate(ROTAS_ESPERADAS):
            x = 120 + coluna * largura_celula + largura_celula / 2
            partes.append(_texto_svg(
                x, bloco_topo + 38, modelo, tamanho=8, peso="bold"))
        for linha_indice, harness in enumerate(HARNESSES):
            y = bloco_topo + 46 + linha_indice * altura_celula
            partes.append(_texto_svg(
                106, y + altura_celula / 2 + 4, harness, tamanho=9,
                ancora="end"))
            for coluna, modelo in enumerate(ROTAS_ESPERADAS):
                x = 120 + coluna * largura_celula
                item = dados.get(
                    (prompt, harness, modelo),
                    {"custo": 0.0, "n_custo": 0, "aprovados": 0})
                valor = (item["custo"] / item["aprovados"]
                         if item["n_custo"] and item["aprovados"] else None)
                preenchimento = _cor_custo(valor, maximo)
                cor_texto = _contraste(preenchimento)
                rotulo = (
                    f"cenário={cenario}; prompt={prompt}; harness={harness}; "
                    f"modelo={modelo}; custo_por_criterio="
                    f"{_fmt_casas(valor, 6) if valor is not None else 'null'}"
                    f"; n_custo={item['n_custo']}; "
                    f"aprovados={item['aprovados']}")
                conteudo = [
                    f'<rect x="{_fmt(x + 2)}" y="{_fmt(y + 2)}" '
                    f'width="{largura_celula - 4}" '
                    f'height="{altura_celula - 4}" rx="3" '
                    f'fill="{preenchimento}" stroke="#ffffff" '
                    'stroke-width="1"/>',
                ]
                if valor is None:
                    conteudo.append(_texto_svg(
                        x + largura_celula / 2, y + 32, "sem dado",
                        tamanho=9, cor="#111111"))
                else:
                    conteudo.extend([
                        _texto_svg(
                            x + largura_celula / 2, y + 26,
                            f"US$ {_fmt_casas(valor, 5)}", tamanho=10,
                            cor=cor_texto, peso="bold"),
                        _texto_svg(
                            x + largura_celula / 2, y + 44,
                            f"n_custo={item['n_custo']} · "
                            f"aprov={item['aprovados']}",
                            tamanho=8, cor=cor_texto),
                    ])
                partes.extend(_svg_grupo("celula", rotulo, conteudo))

    partes.append(_texto_svg(
        largura / 2, altura_conteudo - 12,
        "NÃO é índice composto; a razão é descritiva e não ordena células",
        tamanho=9, cor="#7a4b00"))

    partes.extend(_svg_rodape(largura, altura_conteudo, rodape))
    partes.append("</svg>")
    return "\n".join(partes) + "\n"


def _normalizar_caminhos(csvs):
    if isinstance(csvs, (str, os.PathLike)):
        lista = [csvs]
    else:
        lista = list(csvs)
    if not lista:
        raise ErroAnalise("nenhum CSV informado")
    caminhos = []
    for item in lista:
        caminho = Path(item)
        if not caminho.exists():
            raise ErroAnalise(f"CSV não encontrado: {caminho}")
        if not caminho.is_file():
            raise ErroAnalise(f"caminho não é arquivo: {caminho}")
        caminhos.append(caminho)
    return caminhos


def _validar_meta(caminho, bruto, registros):
    """Valida `<csv>.meta.json`, se existir, e devolve meta e hash."""
    caminho = Path(caminho)
    nome = caminho.name
    caminho_meta = caminho.with_name(nome + ".meta.json")
    if not caminho_meta.is_file():
        aviso = (
            f"meta ausente: {nome}; sha256, linhas e rodadas não conferidos")
        return None, None, aviso

    try:
        bytes_meta = caminho_meta.read_bytes()
    except OSError as e:
        raise ErroAnalise(f"meta ilegível em {caminho_meta.name}: {e}") from e
    try:
        meta = json.loads(bytes_meta.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise ErroAnalise(
            f"meta não está em UTF-8: {caminho_meta.name}") from e
    except json.JSONDecodeError as e:
        raise ErroAnalise(
            f"meta inválido em {caminho_meta.name}: {e}") from e
    if not isinstance(meta, dict):
        raise ErroAnalise(f"meta inválido: {caminho_meta.name}")

    sha = meta.get("sha256_csv")
    if not isinstance(sha, str) or not sha:
        raise ErroAnalise(f"meta {caminho_meta.name}: sha256_csv ausente")
    esperado = hashlib.sha256(bruto).hexdigest()
    if sha != esperado:
        raise ErroAnalise(
            f"meta {caminho_meta.name}: sha256_csv divergente do CSV")

    linhas = meta.get("linhas")
    if isinstance(linhas, bool) or not isinstance(linhas, int):
        raise ErroAnalise(f"meta {caminho_meta.name}: linhas inválido")
    if linhas != len(registros):
        raise ErroAnalise(
            f"meta {caminho_meta.name}: linhas={linhas} diverge do CSV "
            f"({len(registros)})")

    rodadas = meta.get("rodadas")
    if not isinstance(rodadas, list) or not all(
            isinstance(item, str) for item in rodadas):
        raise ErroAnalise(f"meta {caminho_meta.name}: rodadas inválido")
    run_ids = [registro["run_id"] for registro in registros]
    if rodadas != run_ids:
        raise ErroAnalise(
            f"meta {caminho_meta.name}: rodadas divergentes da lista "
            "ordenada de run_id do CSV")

    cenario = meta.get("cenario")
    if cenario != registros[0]["cenario"]:
        raise ErroAnalise(
            f"meta {caminho_meta.name}: cenário {cenario!r} diverge do CSV "
            f"({registros[0]['cenario']!r})")

    for campo in ("evaluator_version", "rubric_version"):
        valor = meta.get(campo)
        if not isinstance(valor, str) or not valor.strip():
            raise ErroAnalise(
                f"meta {caminho_meta.name}: {campo} ausente ou vazio")

    gerado_utc = meta.get("gerado_utc")
    propagado = {
        "evaluator_version": meta["evaluator_version"],
        "rubric_version": meta["rubric_version"],
        "gerado_utc_presente": isinstance(gerado_utc, str),
    }
    return propagado, hashlib.sha256(bytes_meta).hexdigest(), None


def _preparar_destino(saida, permitir_sobrescrita):
    destino = Path(saida)
    if destino.exists():
        if not destino.is_dir():
            raise ErroAnalise(f"saída não é diretório: {destino}")
        if any(destino.iterdir()) and not permitir_sobrescrita:
            raise ErroAnalise(
                f"diretório de saída não vazio: {destino}; use "
                "--permitir-sobrescrita para gravar")
    return destino


def _caminho_dentro(base, nome):
    relativo = Path(nome)
    if relativo.is_absolute() or ".." in relativo.parts:
        raise ErroAnalise(f"nome de saída fora do diretório: {nome!r}")
    return base / relativo


def gerar(csvs, saida, raiz=None, permitir_sobrescrita=False):
    """Valida um ou mais CSV, monta tabelas e figuras e grava em `saida`.

    `csvs` aceita um caminho ou uma lista de caminhos. Devolve um dicionário
    com contagens, cenários, arquivos e destino. Nenhum arquivo é gravado
    antes de toda a validação terminar.
    """
    raiz = resolver_raiz(raiz)
    protocolo = carregar_protocolo(raiz)
    caminhos = _normalizar_caminhos(csvs)

    entradas = []
    registros = []
    avisos = []
    por_cenario = {}
    for caminho in caminhos:
        bruto, registros_csv = ler_csv(caminho, protocolo)
        cenario = registros_csv[0]["cenario"]
        if cenario in por_cenario:
            raise ErroAnalise(
                f"dois CSV do mesmo cenário {cenario!r}: "
                f"{por_cenario[cenario].name} e {caminho.name}")
        por_cenario[cenario] = caminho

        meta, meta_sha256, aviso = _validar_meta(
            caminho, bruto, registros_csv)
        if aviso:
            avisos.append(aviso)

        entradas.append({
            "arquivo": caminho.name,
            "sha256": hashlib.sha256(bruto).hexdigest(),
            "linhas": len(registros_csv),
            "cenario": cenario,
            "meta": meta,
            "meta_sha256": meta_sha256,
        })
        registros.extend(registros_csv)

    entradas.sort(key=lambda entrada: entrada["cenario"])

    run_ids = [registro["run_id"] for registro in registros]
    if len(set(run_ids)) != len(run_ids):
        raise ErroAnalise("run_id repetido entre os CSV informados")
    combinacoes = [
        (registro["cenario"], registro["harness"], registro["modelo"],
         registro["prompt"], registro["repeticao"])
        for registro in registros
    ]
    if len(set(combinacoes)) != len(combinacoes):
        raise ErroAnalise(
            "duas linhas para a mesma célula e repetição entre os CSV "
            "informados")
    registros.sort(key=lambda registro: registro["run_id"])

    descritiva = tabela_descritiva(registros)
    harness_longas, harness_amplitudes = comparacoes_harness(registros)
    prompt_longas, prompt_amplitudes = comparacoes_prompt(registros)
    repeticoes = tabela_repeticoes(registros)
    cobertura_linhas, faltantes = tabela_cobertura(registros, protocolo)
    cenario_linhas = comparacoes_cenario(registros)
    sensibilidade = tabela_sensibilidade(registros)
    por_provedor = tabela_por_provedor(registros, protocolo)
    distribuicao = tabela_distribuicao_falhas(registros)
    variacao = tabela_variacao_repeticao(registros)

    cobertura = {
        linha["cenario"]: {
            "linhas_observadas": linha["linhas_observadas"],
            "celulas_completas": linha["celulas_completas"],
            "completo_para_analise": linha["completo_para_analise"],
        }
        for linha in cobertura_linhas
    }
    completos = sum(1 for item in cobertura.values()
                    if item["completo_para_analise"])
    qp3_investigada = completos >= 2
    qp3_motivo = (
        "pelo menos dois cenários completos" if qp3_investigada
        else "menos de dois cenários completos")

    for linha in cobertura_linhas:
        if not linha["completo_para_analise"]:
            avisos.append(
                f"cobertura parcial: {linha['cenario']} com "
                f"{linha['linhas_observadas']}/{LINHAS_ESPERADAS} linhas e "
                f"{linha['celulas_completas']}/{CELULAS_ESPERADAS} células "
                "completas")

    arquivos = {}
    arquivos["descritiva.csv"] = _csv_bytes(
        CABECALHO_DESCRITIVA, descritiva)
    arquivos["descritiva.md"] = markdown_descritiva(
        descritiva).encode("utf-8")
    arquivos["repeticoes.csv"] = _csv_bytes(
        CABECALHO_REPETICOES, repeticoes)
    arquivos["repeticoes.md"] = markdown_repeticoes(
        repeticoes).encode("utf-8")
    arquivos["comparacoes-harness.csv"] = _csv_bytes(
        ["comparacao", "cenario", "modelo", "prompt", "metrica", "grupo",
         "n", "nulos", "media", "mediana", "base"],
        harness_longas)
    arquivos["comparacoes-harness-amplitude.csv"] = _csv_bytes(
        ["comparacao", "cenario", "modelo", "prompt", "metrica", "n_grupos",
         "menor_grupo", "menor_media", "maior_grupo", "maior_media",
         "amplitude_media", "base"],
        harness_amplitudes)
    arquivos["comparacoes-prompt.csv"] = _csv_bytes(
        ["comparacao", "cenario", "metrica", "grupo", "n", "nulos", "media",
         "mediana", "base"],
        prompt_longas)
    arquivos["comparacoes-prompt-amplitude.csv"] = _csv_bytes(
        ["comparacao", "cenario", "metrica", "n_grupos", "menor_grupo",
         "menor_media", "maior_grupo", "maior_media", "amplitude_media",
         "base"],
        prompt_amplitudes)
    arquivos["comparacoes-cenario.csv"] = _csv_bytes(
        CABECALHO_CENARIO, cenario_linhas)
    referencia = cenario_linhas[0]["referencia"] if cenario_linhas else None
    arquivos["comparacoes.md"] = markdown_comparacoes(
        harness_longas, harness_amplitudes, prompt_longas, prompt_amplitudes,
        cenario_linhas, referencia).encode("utf-8")
    arquivos["cobertura.csv"] = _csv_bytes(
        CABECALHO_COBERTURA, cobertura_linhas)
    arquivos["cobertura-faltantes.csv"] = _csv_bytes(
        CABECALHO_FALTANTES, faltantes)
    arquivos["sensibilidade.csv"] = _csv_bytes(
        CABECALHO_SENSIBILIDADE, sensibilidade)
    arquivos["sensibilidade.md"] = markdown_sensibilidade(
        sensibilidade, registros).encode("utf-8")
    arquivos["por-provedor.csv"] = _csv_bytes(
        CABECALHO_PROVEDOR, por_provedor)
    arquivos["distribuicao-falhas.csv"] = _csv_bytes(
        CABECALHO_DISTRIBUICAO, distribuicao)
    arquivos["distribuicao-falhas.md"] = markdown_distribuicao_falhas(
        distribuicao).encode("utf-8")
    arquivos["variacao-repeticao.csv"] = _csv_bytes(
        CABECALHO_VARIACAO, variacao)
    arquivos["variacao-repeticao.md"] = markdown_variacao_repeticao(
        variacao).encode("utf-8")
    if qp3_investigada:
        interacao = tabela_interacao_harness_modelo(registros)
        arquivos["interacao-harness-modelo.csv"] = _csv_bytes(
            CABECALHO_INTERACAO, interacao)
        arquivos["interacao-harness-modelo.md"] = (
            markdown_interacao_harness_modelo(interacao).encode("utf-8"))
    arquivos["limitacoes.md"] = markdown_limitacoes(
        registros, cobertura_linhas, entradas, sorted(avisos),
        qp3_investigada, qp3_motivo).encode("utf-8")

    contexto = {
        "entradas": entradas,
        "registros": registros,
        "denominadores": {
            cenario: {
                prompt: len(protocolo["mapeamento"][cenario][prompt])
                for prompt in PROMPTS
            }
            for cenario in CENARIOS
        },
    }
    cenarios_figura = sorted({registro["cenario"] for registro in registros})
    for cenario in cenarios_figura:
        for prompt in PROMPTS:
            arquivos[f"figuras/calor-B-{cenario}-{prompt}.svg"] = svg_calor(
                cenario, prompt, descritiva, contexto).encode("utf-8")
            arquivos[f"figuras/calor-A-{cenario}-{prompt}.svg"] = svg_calor(
                cenario, prompt, descritiva, contexto,
                metrica="A").encode("utf-8")
            arquivos[f"figuras/A-B-{cenario}-{prompt}.svg"] = svg_A_B(
                cenario, prompt, descritiva, contexto).encode("utf-8")
            arquivos[
                f"figuras/criterio-celula-{cenario}-{prompt}.svg"
            ] = svg_criterio_celula(
                cenario, prompt, registros, protocolo,
                contexto).encode("utf-8")
        arquivos[f"figuras/perfil-A-B-{cenario}.svg"] = svg_perfil_A_B(
            cenario, descritiva, contexto).encode("utf-8")
        arquivos[f"figuras/repeticoes-{cenario}.svg"] = svg_repeticoes(
            cenario, registros, contexto).encode("utf-8")
        arquivos[f"figuras/pareto-B-{cenario}.svg"] = svg_pareto_B(
            cenario, descritiva, contexto).encode("utf-8")
        arquivos[f"figuras/pareto-A-{cenario}.svg"] = svg_pareto_A(
            cenario, descritiva, contexto).encode("utf-8")
        arquivos[
            f"figuras/prompt-sensibilidade-{cenario}.svg"
        ] = svg_prompt_sensibilidade(
            cenario, registros, contexto).encode("utf-8")
        arquivos[f"figuras/falhas-{cenario}.svg"] = svg_falhas(
            cenario, distribuicao, contexto).encode("utf-8")
        arquivos[f"figuras/variacao-repeticao-{cenario}.svg"] = (
            svg_variacao_repeticao(cenario, variacao, contexto)
            .encode("utf-8"))
        arquivos[f"figuras/co-falha-{cenario}.svg"] = svg_co_falha(
            cenario, registros, protocolo, contexto).encode("utf-8")
        arquivos[f"figuras/nao-observado-{cenario}.svg"] = svg_nao_observado(
            cenario, registros, contexto).encode("utf-8")
        arquivos[
            f"figuras/custo-por-criterio-{cenario}.svg"
        ] = svg_custo_por_criterio(
            cenario, registros, contexto).encode("utf-8")
    arquivos["figuras/dispersao-B-custo.svg"] = svg_dispersao(
        descritiva, "custo_usd", "custo (USD por execução)",
        "Qualidade (B) × custo", contexto).encode("utf-8")
    arquivos["figuras/dispersao-B-tempo.svg"] = svg_dispersao(
        descritiva, "tempo_s", "tempo (segundos por execução)",
        "Qualidade (B) × tempo", contexto).encode("utf-8")
    arquivos["figuras/dispersao-A-custo.svg"] = svg_dispersao(
        descritiva, "custo_usd", "custo (USD por execução)",
        "Aderência (A) × custo", contexto, metrica_y="A").encode("utf-8")
    arquivos["figuras/dispersao-A-tempo.svg"] = svg_dispersao(
        descritiva, "tempo_s", "tempo (segundos por execução)",
        "Aderência (A) × tempo", contexto, metrica_y="A").encode("utf-8")

    manifesto = {
        "analise_versao": ANALISE_VERSAO,
        "entradas": entradas,
        "linhas": len(registros),
        "colunas": len(COLUNAS),
        "cenarios": sorted({registro["cenario"] for registro in registros}),
        "celulas": len(descritiva),
        "figuras": sum(
            1 for nome in arquivos
            if nome.startswith("figuras/") and nome.endswith(".svg")),
        "tabelas": sum(1 for nome in arquivos if nome.endswith(".csv")),
        "relatorios": sum(1 for nome in arquivos if nome.endswith(".md")),
        "qp3_investigada": qp3_investigada,
        "qp3_motivo": qp3_motivo,
        "cobertura": cobertura,
        "avisos": sorted(avisos),
        "arquivos": sorted(list(arquivos) + ["manifesto.json"]),
        "hashes": {
            nome: hashlib.sha256(arquivos[nome]).hexdigest()
            for nome in sorted(arquivos)
        },
        "nota": NOTA_MANIFESTO,
    }
    arquivos["manifesto.json"] = (
        json.dumps(manifesto, ensure_ascii=False, indent=2)
        + "\n").encode("utf-8")

    destino = _preparar_destino(saida, permitir_sobrescrita)
    destino.mkdir(parents=True, exist_ok=True)
    for nome in sorted(arquivos):
        caminho = _caminho_dentro(destino, nome)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_bytes(arquivos[nome])

    return {
        "linhas": len(registros),
        "celulas": len(descritiva),
        "figuras": manifesto["figuras"],
        "tabelas": manifesto["tabelas"],
        "relatorios": manifesto["relatorios"],
        "cenarios": manifesto["cenarios"],
        "destino": destino,
        "arquivos": sorted(arquivos),
    }


def construir_parser():
    parser = argparse.ArgumentParser(
        description="Gera tabelas descritivas e figuras SVG a partir de um "
                    "ou mais CSV consolidados de 20 colunas, no máximo um "
                    "por cenário.")
    parser.add_argument("--csv", nargs="+", required=True, metavar="ARQUIVO",
                        help="CSV consolidado (20 colunas do dicionário)")
    parser.add_argument("--saida", required=True, metavar="DIRETORIO",
                        help="diretório de saída das tabelas e figuras")
    parser.add_argument("--permitir-sobrescrita", action="store_true",
                        help="grava em diretório de saída não vazio")
    parser.add_argument("--versao", action="store_true",
                        help="imprime a versão da análise e encerra")
    return parser


def main(argv=None, raiz=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    argumentos = list(sys.argv[1:] if argv is None else argv)
    if "--versao" in argumentos:
        print(f"analise {ANALISE_VERSAO}")
        return 0

    try:
        args = construir_parser().parse_args(argumentos)
    except SystemExit as e:
        return int(e.code) if e.code is not None else 0
    if args.versao:
        print(f"analise {ANALISE_VERSAO}")
        return 0

    try:
        resultado = gerar(
            args.csv, args.saida, raiz=raiz,
            permitir_sobrescrita=args.permitir_sobrescrita)
    except ErroAnalise as e:
        print(f"[analise] recusado: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"[analise] recusado: falha de escrita: {e}", file=sys.stderr)
        return 2

    print(f"[analise] {resultado['linhas']} linha(s), "
          f"{resultado['celulas']} célula(s), {resultado['figuras']} figura(s)")
    print(f"[analise] tabelas e figuras: {resultado['destino']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
