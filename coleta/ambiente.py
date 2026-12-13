"""Ambiente do container: chaves, configuracao sem segredo e redacao.

As chaves ficam fora do repositorio, em ``~/.tcc-segredos/``. O coletor le os
arquivos, monta apenas as variaveis permitidas e nunca imprime, grava ou
registra o valor. O diretorio de configuracao do harness vai para o run dir e
e montado em ``/tmp/tcc-home``; o HOME do host nao entra no container.
"""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

NOMES_PERMITIDOS = (
    "TCC_ROTEADOR_HOST",
    "TCC_ROTEADOR_PORTA",
    "TCC_ROTEADOR_BASE_URL",
    "TCC_ROTEADOR_FONTE_CUSTO",
    "TCC_ROTEADOR_KEY",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "OPENCODE_DISABLE_AUTOUPDATE",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    "NO_COLOR",
    "TERM",
    "CI",
)

ARQUIVOS_SEGREDOS = {
    "roteador": "9router.key",
    "openrouter": "openrouter.key",
    "management": "openrouter-management.key",
}

PADROES_SEGREDO = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/-]{8,}"),
    re.compile(r"""(?i)(api[_-]?key|token|secret)\s*[:=]\s*["'][^"']{8,}["']"""),
)

MARCADOR = "[REDIGIDO]"


class ErroAmbiente(Exception):
    """Configuracao de ambiente ausente ou insegura."""


def diretorio_padrao():
    return Path(os.environ.get("TCC_SEGREDOS_DIR")
                or (Path.home() / ".tcc-segredos"))


def _modo_privado(caminho):
    try:
        modo = stat.S_IMODE(Path(caminho).stat().st_mode)
    except OSError as e:
        raise ErroAmbiente(
            f"falha ao inspecionar {Path(caminho).name}: "
            f"{type(e).__name__}") from None
    return modo & 0o077 == 0


def carregar_segredos(diretorio=None, exigir_roteador=True,
                      exigir_openrouter=True):
    """Le os arquivos de segredo e devolve um dict nome -> valor."""
    diretorio = Path(diretorio or diretorio_padrao())
    if not diretorio.is_dir():
        raise ErroAmbiente(f"diretorio de segredos ausente: {diretorio}")
    segredos = {}
    for chave, nome in ARQUIVOS_SEGREDOS.items():
        caminho = diretorio / nome
        if not caminho.is_file():
            if (chave == "roteador" and exigir_roteador) or (
                    chave == "openrouter" and exigir_openrouter):
                raise ErroAmbiente(f"segredo ausente: {nome}")
            continue
        if not _modo_privado(caminho):
            raise ErroAmbiente(
                f"permissao insegura em {nome}: use 600")
        try:
            valor = caminho.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise ErroAmbiente(
                f"falha ao ler {nome}: {type(e).__name__}") from None
        if not valor:
            raise ErroAmbiente(f"segredo vazio: {nome}")
        segredos[chave] = valor
    return segredos


def ler_roteador(raiz=None):
    raiz = Path(raiz or RAIZ)
    caminho = raiz / "protocolo" / "roteador.json"
    dados = {}
    if caminho.is_file():
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ErroAmbiente(
                f"JSON invalido em protocolo/roteador.json: {e.msg}") from None
        except OSError as e:
            raise ErroAmbiente(
                f"falha ao ler protocolo/roteador.json: "
                f"{type(e).__name__}") from None
        if not isinstance(dados, dict):
            raise ErroAmbiente("protocolo/roteador.json nao e um objeto")
        proibidos = [campo for campo in dados
                     if campo.lower() in ("chave", "token", "api_key", "key")]
        if proibidos:
            raise ErroAmbiente(
                "protocolo/roteador.json nao pode conter segredo: "
                + ", ".join(proibidos))
    host = str(dados.get("host")
               or os.environ.get("TCC_ROTEADOR_HOST")
               or "127.0.0.1").strip()
    porta = dados.get("porta") or os.environ.get("TCC_ROTEADOR_PORTA") or 20128
    try:
        porta = int(porta)
    except (TypeError, ValueError):
        raise ErroAmbiente("porta do roteador invalida") from None
    if not 0 < porta < 65536:
        raise ErroAmbiente("porta do roteador fora da faixa")
    base_url = str(dados.get("base_url")
                   or f"http://{host}:{porta}/v1").strip()
    if not base_url.startswith(("http://", "https://")):
        raise ErroAmbiente("base_url do roteador invalida")
    fonte = str(dados.get("fonte_custo")
                or os.environ.get("TCC_ROTEADOR_FONTE_CUSTO")
                or "openrouter").strip()
    if fonte not in ("openrouter", "9router"):
        raise ErroAmbiente("fonte_custo deve ser openrouter ou 9router")
    return {
        "host": host,
        "porta": porta,
        "base_url": base_url.rstrip("/"),
        "fonte_custo": fonte,
    }


def montar_ambiente(roteador, segredos, harness=None):
    """Monta o dicionario permitido. Nao grava nem imprime valor."""
    if "roteador" not in segredos:
        raise ErroAmbiente("chave do roteador ausente")
    chave = segredos["roteador"]
    env = {
        "TCC_ROTEADOR_HOST": roteador["host"],
        "TCC_ROTEADOR_PORTA": str(roteador["porta"]),
        "TCC_ROTEADOR_BASE_URL": roteador["base_url"],
        "TCC_ROTEADOR_FONTE_CUSTO": roteador["fonte_custo"],
        "TCC_ROTEADOR_KEY": chave,
        "OPENAI_API_KEY": chave,
        "OPENAI_BASE_URL": roteador["base_url"],
        "ANTHROPIC_API_KEY": chave,
        "ANTHROPIC_AUTH_TOKEN": chave,
        "ANTHROPIC_BASE_URL": roteador["base_url"],
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "NO_COLOR": "1",
        "TERM": "dumb",
        "CI": "1",
    }
    # A chave do OpenRouter nao entra no container. O harness fala com o
    # 9router, e a consulta de custo usa a management key no host.
    if harness == "claude-code":
        env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    return {nome: env[nome] for nome in NOMES_PERMITIDOS if nome in env}


def manifesto_ambiente(env):
    """Apenas nomes e presenca. Nunca o valor."""
    return {nome: {"presente": bool(env.get(nome))}
            for nome in sorted(env)}


def valores_sensiveis(segredos):
    return [valor for valor in segredos.values() if valor]


def redigir(texto, valores=()):
    """Substitui segredos conhecidos e padroes. Devolve ``(texto, n)``."""
    if texto is None:
        return None, 0
    total = 0
    resultado = texto
    for valor in sorted(set(valores), key=len, reverse=True):
        if not valor:
            continue
        ocorrencias = resultado.count(valor)
        if ocorrencias:
            resultado = resultado.replace(valor, MARCADOR)
            total += ocorrencias
    for padrao in PADROES_SEGREDO:
        resultado, n = padrao.subn(MARCADOR, resultado)
        total += n
    return resultado, total


def _escrever_json(caminho, dados):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def preparar_home(run_dir, roteador, modelo_id):
    """Cria o HOME do container. Contem configuracao, nunca chave."""
    home = Path(run_dir) / "home"
    base = roteador["base_url"]

    opencode = {
        "$schema": "https://opencode.ai/config.json",
        "autoupdate": False,
        "provider": {
            "tcc": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "TCC Router",
                "options": {
                    "baseURL": base,
                    "apiKey": "{env:TCC_ROTEADOR_KEY}",
                },
                "models": {
                    modelo_id: {"name": modelo_id},
                },
            },
        },
    }
    _escrever_json(home / ".config" / "opencode" / "opencode.json", opencode)

    texto_codex = (
        f'model = "{modelo_id}"\n'
        'model_provider = "tcc"\n\n'
        "[model_providers.tcc]\n"
        'name = "TCC Router"\n'
        f'base_url = "{base}"\n'
        'env_key = "TCC_ROTEADOR_KEY"\n'
        'wire_api = "responses"\n'
    )
    caminho_codex = home / ".codex" / "config.toml"
    caminho_codex.parent.mkdir(parents=True, exist_ok=True)
    caminho_codex.write_text(texto_codex, encoding="utf-8", newline="\n")

    _escrever_json(home / ".claude" / "settings.json", {
        "hasCompletedOnboarding": True,
        "env": {
            "ANTHROPIC_BASE_URL": base,
        },
    })
    return home


def preparar_config_roteador(run_dir, roteador):
    """Copia a configuracao sem segredo para /run/tcc."""
    pasta = Path(run_dir) / "tcc"
    _escrever_json(pasta / "roteador.json", {
        "host": roteador["host"],
        "porta": roteador["porta"],
        "base_url": roteador["base_url"],
        "fonte_custo": roteador["fonte_custo"],
    })
    return pasta
