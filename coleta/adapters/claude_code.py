"""Adaptador do Claude Code.

Execucao nao interativa: `claude -p --output-format stream-json`.
`--tools` define o conjunto de ferramentas exposto (sem ferramentas de busca
web); `--dangerously-skip-permissions` libera o regime autonomo. Nao ha
suporte oficial da Anthropic a modelos nao Claude por essa via, o que sera
tratado no piloto de compatibilidade.
"""

NOME = "Claude Code"
ENDPOINT = "/v1/messages"
VERSAO_CMD = "claude --version"
FORMATO_EVENTOS = "stream-json"
VARIAVEIS = ["ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN",
             "ANTHROPIC_API_KEY", "TCC_ROTEADOR_KEY"]

FERRAMENTAS = ["Read", "Write", "Edit", "Bash", "Glob", "Grep", "TodoWrite"]


def build_command(model):
    """Comando executado dentro do container, com cwd no workspace."""
    return (
        f'claude -p "$(cat prompt.txt)" --model "{model}" '
        f'--tools "{",".join(FERRAMENTAS)}" '
        f'--verbose --dangerously-skip-permissions --output-format stream-json'
    )
