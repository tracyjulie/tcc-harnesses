# Compatibilidade dos nove pares

Registro da classificação de cada par harness e modelo. A evidência reutiliza o
piloto de nove pares do repositório antigo, conferido em 18/11/2026 e reexaminado
em 24/11/2026. Nenhuma chamada nova foi feita para esta tabela.

| Harness | Modelo | Status | Rota canônica | Modelo efetivo | Provedor efetivo | Roteador | Endpoint | Evidência |
|---|---|---|---|---|---|---|---|---|
| OpenCode | GPT-6 Luna | compatível | gpt-6-luna | openrouter/openai/gpt-6-luna | nao_confirmado | 9router com origem OpenRouter | /v1/chat/completions | PILOTO-opencode-LUNA-1 |
| OpenCode | Claude Haiku 5.5 | compatível | claude-haiku-5-5 | openrouter/anthropic/claude-haiku-5.5 | nao_confirmado | 9router com origem OpenRouter | /v1/chat/completions | PILOTO-opencode-HAIKU-2 |
| OpenCode | DeepSeek V4.1 Flash | compatível | deepseek-v4.1-flash | openrouter/deepseek/deepseek-v4.1-flash | nao_confirmado | 9router com origem OpenRouter | /v1/chat/completions | PILOTO-opencode-DEEPSEEK-1 |
| Codex | GPT-6 Luna | compatível | gpt-6-luna | openrouter/openai/gpt-6-luna | nao_confirmado | 9router com origem OpenRouter | /v1/responses | PILOTO-codex-LUNA-1 |
| Codex | Claude Haiku 5.5 | sem_suporte_oficial | claude-haiku-5-5 | openrouter/anthropic/claude-haiku-5.5 | nao_confirmado | 9router com origem OpenRouter | /v1/responses | PILOTO-codex-HAIKU-1 |
| Codex | DeepSeek V4.1 Flash | sem_suporte_oficial | deepseek-v4.1-flash | openrouter/deepseek/deepseek-v4.1-flash | nao_confirmado | 9router com origem OpenRouter | /v1/responses | PILOTO-codex-DEEPSEEK-1 |
| Claude Code | GPT-6 Luna | sem_suporte_oficial | gpt-6-luna | openrouter/openai/gpt-6-luna | nao_confirmado | 9router com origem OpenRouter | /v1/messages | PILOTO-claude-code-LUNA-1 |
| Claude Code | Claude Haiku 5.5 | compatível | claude-haiku-5-5 | openrouter/anthropic/claude-haiku-5.5 | nao_confirmado | 9router com origem OpenRouter | /v1/messages | PILOTO-claude-code-HAIKU-2 |
| Claude Code | DeepSeek V4.1 Flash | sem_suporte_oficial | deepseek-v4.1-flash | openrouter/deepseek/deepseek-v4.1-flash | nao_confirmado | 9router com origem OpenRouter | /v1/messages | PILOTO-claude-code-DEEPSEEK-1 |

## Contaminação declarada

As execuções `PILOTO-opencode-HAIKU-1` e `PILOTO-claude-code-HAIKU-1` registraram
requisições a `openai/gpt-6-luna` ao lado de `anthropic/claude-haiku-5.5`. O
campo `contaminacao` de cada resumo lista `openai/gpt-6-luna`. Essas duas
execuções não sustentam o par Haiku e ficam declaradas como contaminadas. As
execuções `PILOTO-opencode-HAIKU-2`, `PILOTO-opencode-HAIKU-3`,
`PILOTO-opencode-HAIKU-4`, `PILOTO-claude-code-HAIKU-2`,
`PILOTO-claude-code-HAIKU-3` e `PILOTO-claude-code-HAIKU-4` registram apenas
`anthropic/claude-haiku-5.5`, sem contaminação. As evidências limpas de Codex
Haiku são `PILOTO-codex-HAIKU-1` a `PILOTO-codex-HAIKU-4`.

O provedor efetivo não foi confirmado em nenhuma execução: o campo
`provedor_efetivo` dos resumos está nulo e o registro disponível é o do roteador.
O roteador é o 9router, que encaminha a chamada ao OpenRouter. O valor oficial de
cada geração vem de `/generation?id=<gen-...>`, usando o `gen_id` capturado pelo
hook no corpo da resposta. Só ele entra em `custo_usd` e nos tetos. A consulta de
analytics do OpenRouter não participa do custo da coleta. A tabela
`usageHistory` do 9router serve apenas como estimativa (`custo_estimado_usd`) e
reserva de tokens; o `id` dela é sequencial e nunca é usado como `generation_id`.

A versão do 9router é lida no host e gravada em `protocolo/roteador.json`. A
porta, o bind, o serviço systemd e o hook estão no mesmo arquivo e em
`REPRODUTIBILIDADE.md`.

## Fontes

- `../<arquivo-de-dados>/protocolo/evidencias/piloto/`, resumos de 18/11/2026.
- `protocolo/preregistro.md`, versões dos harnesses e limitações.
- `protocolo/roteador.json`, instalação, porta, serviço e hook.
- `protocolo/evidencias/piloto/` não existe neste repositório novo: a evidência
  fica no arquivo de dados, fora do Git.

## Disponibilidade para o pré-voo

As nove evidências ficam no arquivo de dados, fora do Git. Os caminhos da coluna
`evidencia` de `protocolo/modelos-e-versoes.csv` são relativos a esse arquivo, que
precisa estar montado no host para o pré-voo. Sem a montagem, a verificação de
compatibilidade não encontra a evidência e o modo real não abre.

## Regra

`compatível` e `sem_suporte_oficial` abrem o modo real. `nao_testado` e
`incompatível` recusam. A classificação não reduz a fila: o gerador sempre inclui
os nove pares e a recusa ocorre no pré-voo.
