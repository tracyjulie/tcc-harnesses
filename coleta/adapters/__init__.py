"""Adaptadores por harness. As flags de coleta estao em `protocolo/preregistro.md`, secao 4.

Cada adaptador sabe apenas montar o comando nao interativo do harness.
A captura de stdout/stderr, o codigo de saida e o estado da rodada ficam
a cargo do runner; a conversao dos eventos nativos fica a cargo do
normalizer. O identificador de modelo (`model`) e resolvido pelo runner.

Os comandos abaixo seguem `protocolo/preregistro.md` (secao 4, coleta).
As flags foram confirmadas com `--help` das versoes congeladas e registradas no
pre-registro; reconfirme-as se a imagem for reconstruida.
"""

import json
from pathlib import Path

from . import claude_code, codex, opencode

ADAPTERS = {
    "opencode": opencode,
    "codex": codex,
    "claude-code": claude_code,
}

# Ordem estavel usada no piloto e nos relatorios.
HARNESSES = ["opencode", "codex", "claude-code"]


def _carregar_especificacao():
    caminho = Path(__file__).resolve().parent / "especificacao.json"
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return dados if isinstance(dados, dict) else {}


ESPECIFICACOES = _carregar_especificacao()


def obter(harness):
    """Devolve o modulo adaptador do harness, ou levanta KeyError."""
    if harness not in ADAPTERS:
        raise KeyError(f"harness desconhecido: {harness!r}")
    return ADAPTERS[harness]


def especificacao(harness):
    """Devolve a especificacao declarada do adaptador."""
    if harness not in ADAPTERS:
        raise KeyError(f"harness desconhecido: {harness!r}")
    return dict(ESPECIFICACOES.get(harness) or {})


def endpoint(harness):
    return especificacao(harness).get("endpoint")


def variaveis(harness):
    return list(especificacao(harness).get("variaveis") or [])
