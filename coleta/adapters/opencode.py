"""Adaptador do OpenCode.

Execucao nao interativa: `opencode run --format json`.
O prompt e lido de `prompt.txt` no diretorio de trabalho.
"""

NOME = "OpenCode"
ENDPOINT = "/v1/chat/completions"
VERSAO_CMD = "opencode --version"
FORMATO_EVENTOS = "json"
VARIAVEIS = ["OPENAI_BASE_URL", "OPENAI_API_KEY", "TCC_ROTEADOR_KEY"]

FERRAMENTAS = ["bash", "read", "write", "edit", "patch", "grep", "glob",
               "todowrite", "task"]


def build_command(model):
    """Comando executado dentro do container, com cwd no workspace."""
    return f'opencode run --model "{model}" --format json --auto "$(cat prompt.txt)"'
