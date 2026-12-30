# Dicionário de dados

Contrato único entre coleta, avaliação, consolidação e análise. O `summary` de
cada rodada, o CSV consolidado e o esquema `contrato/esquema.json` usam
exatamente os 20 campos abaixo. Não existe campo 21.

Nesta entrega, apenas o cenário `site` tem coleta oficial, avaliação e CSV. Os
valores `jogo` e `app` permanecem nos enums para trabalho futuro; não há rodada
desses cenários no repositório.

## Regras gerais

- **20 campos, nem um a mais.** Campo novo só entra por mudança explícita deste
  contrato, com versão nova da régua e dos artefatos anteriores preservados.
- **`null` é ausência de observação, nunca zero.** Zero só aparece quando foi
  medido e vale zero. Campo não observado fica `null`.
- **Uma linha do CSV = uma execução** (uma rodada). A ordem das colunas é a
  ordem da tabela; a ordem das linhas é `run_id` crescente.
- **Nada é estimado ou deduzido por ausência.** Custos, tokens e contagens vêm
  da fonte declarada ou ficam `null`.
- **Versões não são colunas.** `collector_version` fica no `manifest`,
  `evaluator_version` e `rubric_version` ficam no `test-results`; a consolidação
  as carimba no nome do CSV e no arquivo de metadados ao lado dele.
- **Dados técnicos não viram coluna.** Conteúdo de eventos, comandos, hashes,
  caminhos e resultados por critério ficam no `manifest` e no `test-results`.

## Campos

| # | campo | tipo | obrigatório | aceita `null` | origem | regra de preenchimento |
|---:|---|---|---|---|---|---|
| 1 | `run_id` | string | sim | não | coleta (`manifest.json` e `summary.json`) | Identificador único da rodada no formato `CENARIO-HARNESS-ROTA-Pn-Rn`, em maiúsculas (ex.: `SITE-OPENCODE-GPT-6-LUNA-P2-R1`). Imutável depois de criado; é a chave que liga `manifest`, `summary`, snapshot e `test-results`. |
| 2 | `cenario` | enum: `site`, `jogo`, `app` | sim | não | coleta | Cenário do protocolo a que a rodada pertence. Define os dez critérios, a régua e o avaliador aplicáveis. |
| 3 | `harness` | enum: `OpenCode`, `Codex`, `Claude Code` | sim | não | coleta | Nome do harness do tratamento, como registrado em `protocolo/modelos-e-versoes.csv`; não é o nome do executável. |
| 4 | `modelo` | string | sim | não | coleta | Rótulo/rota do modelo definido em `protocolo/modelos-e-versoes.csv` (ex.: `gpt-6-luna`). O provedor efetivo fica no campo 5, não aqui. |
| 5 | `provedor` | enum: `OpenAI`, `Anthropic`, `DeepInfra`, `multiplo`, `nao_confirmado` | sim | não | coleta | Provedor efetivo que serviu a geração. `multiplo` quando a rodada teve mais de um provedor e a divisão não é atribuível; `nao_confirmado` quando a evidência disponível é apenas a do roteador. Registra a rota real; troca de provedor é mudança de tratamento datada. |
| 6 | `prompt` | enum: `P1`, `P2`, `P3` | sim | não | coleta | Nível do prompt congelado aplicado na rodada. O texto e o hash ficam no `manifest`; aqui vai só o nível. |
| 7 | `repeticao` | inteiro de 1 a 3 | sim | não | coleta | Repetição da mesma tarefa: `R1`, `R2` ou `R3`. Não identifica tarefa independente. |
| 8 | `inicio_utc` | string `YYYY-MM-DDTHH:MM:SSZ` | sim | não | coleta | Instante UTC do início do processo do harness, com segundos. Não usar hora local nem horário do avaliador. |
| 9 | `fim_utc` | string `YYYY-MM-DDTHH:MM:SSZ` | sim | não | coleta | Instante UTC do fim do processo do harness (término, timeout ou falha). Deve ser maior ou igual a `inicio_utc`. |
| 10 | `status_execucao` | enum: `completed`, `timeout`, `failed` | sim | não | coleta | Estado do processo: `completed` só com código de saída zero; `timeout` quando o teto de tempo foi atingido; `failed` para código de saída não zero ou falha ao iniciar. |
| 11 | `duracao_s` | número ≥ 0 | sim | não | coleta | Duração em segundos entre início e fim, por relógio monotônico, com até três casas decimais. Não é estimativa. |
| 12 | `tokens_entrada` | inteiro ≥ 0 | sim | sim | coleta (fonte oficial de geração) | Tokens de entrada medidos e atribuídos à rodada. `null` quando a fonte não os fornece; `0` só se medido zero. Nunca preencher por ausência. |
| 13 | `tokens_saida` | inteiro ≥ 0 | sim | sim | coleta (fonte oficial de geração) | Tokens de saída medidos e atribuídos à rodada. Mesma regra do campo 12. |
| 14 | `custo_usd` | número ≥ 0 | sim | sim | coleta (fonte oficial de geração) | Custo oficial em dólares, somado por execução. `null` quando não há valor oficial; nunca estimar pelo roteador, pelo tempo ou por tabela aproximada. |
| 15 | `metodo_custo` | enum: `oficial_por_geracao`, `nao_coletado` | sim | não | coleta | Método que produziu o campo 14. `oficial_por_geracao` quando o custo vem da fonte oficial por chamada; `nao_coletado` quando o custo ainda não foi obtido. O método sempre acompanha o valor. |
| 16 | `build` | enum: `aprovado`, `reprovado` | sim | sim | consolidação, a partir do `test-results` | Resultado do build do snapshot, derivado do critério `S01`, `J01` ou `A01`: `PASS` → `aprovado`; `FAIL` → `reprovado`; `NAO_OBSERVADO` ou `ERRO_AVALIADOR` → `null` (não observado), nunca `reprovado` por ausência. Se o `summary` já trouxer valor não nulo, ele tem de coincidir com a derivação. |
| 17 | `criterios_aprovados` | string de ids separados por `;` (pode ser vazia) | sim | sim | consolidação, a partir do `test-results` | Lista ordenada dos `id` com estado `PASS`, unidos por `;` (ex.: `S01;S02;S03;S07`). Vazia quando nenhum critério passou. `null` quando não houve avaliação (summary antes do `test-results`); na consolidação, rodada sem `test-results` é recusada. `FAIL`, `NAO_OBSERVADO` e `ERRO_AVALIADOR` não entram. A contagem é derivada por `split(';')` (zero se vazia), nunca um segundo campo. Só entram ids observados com `PASS`; nenhum id é inventado. A lista permite cruzar com `protocolo/mapeamento-criterio-prompt.json` para a métrica A. |
| 18 | `criterios_nao_observados` | inteiro de 0 a 10 | sim | sim | consolidação, a partir do `test-results` | Contagem de critérios com estado `NAO_OBSERVADO`. É contado à parte e nunca vira zero nem aprovado; `null` só se o `test-results` não existir, caso em que a rodada é recusada e não gera linha. |
| 19 | `autonomia` | número de 0 a 100 | sim | sim | coleta (eventos da rodada) | `100` para execução `completed`; `0` para `timeout` (timeout nunca conta como sucesso); `null` para `failed`, que não é elegível. Não recalcular a partir do resultado funcional. |
| 20 | `observacoes` | string | sim | sim | coleta | Nota factual e curta sobre a execução (ex.: `exit_code=1`, `timeout de 3600 s`). Sem segredo, sem chave, sem opinião sobre qualidade; `null` quando não há o que registrar. |

## Nota de correção documental

Em 24/11/2026, os campos 5 e 15 foram alinhados ao contrato de coleta: `provedor`
passou a aceitar `multiplo` e `nao_confirmado`, e `metodo_custo` passou a aceitar
`oficial_por_geracao` ou `nao_coletado`. Os 20 campos e a ordem permanecem
inalterados. A mudança é correção documental aprovada, não alteração de contrato.

## Derivações da consolidação

A consolidação copia os campos 1-15, 19 e 20 do `summary` e deriva 16-18 do
`test-results` da mesma rodada:

```
build                  = PASS do critério 01 → "aprovado"
                         FAIL do critério 01 → "reprovado"
                         NAO_OBSERVADO ou ERRO_AVALIADOR → null
criterios_aprovados    = ids com PASS, ordenados e unidos por ";" ("" se nenhum)
criterios_nao_observados = contagem de NAO_OBSERVADO
```

Se o `summary` trouxer 16-18 não nulos, o valor tem de ser igual à derivação;
divergência recusa a rodada. Rodada sem `test-results` é recusada: não gera
linha, não gera zero, não gera CSV parcial.

## Representação no CSV

- Codificação UTF-8 sem BOM; quebra de linha `\n`; cabeçalho com os 20 nomes
  exatamente como nesta tabela.
- `null` é escrito literalmente como `null`, para não se confundir com texto
  vazio nem com zero. O campo 17 pode ser vazio quando nenhum critério passou;
  nenhuma outra célula vazia é produzida pela consolidação.
- Números usam representação decimal estável; datas mantêm o formato UTC.
- O CSV nunca é sobrescrito: se o destino já existir, o novo arquivo recebe
  `evaluator_version`, `rubric_version` e UTC no nome.
- Ao lado do CSV, um `*.meta.json` carimba:
  - `consolidator_version`: versão textual do consolidador (`1.0.0`);
  - `cenario`: cenário consolidado;
  - `evaluator_version`: versão única do avaliador do lote;
  - `rubric_version`: versão da régua do protocolo;
  - `gerado_utc`: instante UTC da gravação;
  - `rodadas`: lista ordenada de `run_id`;
  - `linhas` e `colunas`: contagens do CSV;
  - `sha256_csv`: SHA-256 dos bytes exatos do CSV;
  - `criterios_erro_avaliador`: total de critérios com estado
    `ERRO_AVALIADOR`, contado à parte e nunca somado a `FAIL` nem a
    `NAO_OBSERVADO`;
  - `fonte_avaliacoes`: `co-localizado` ou `diretorio-versionado`;
  - `csv`: nome do arquivo CSV.
  Esses metadados não são colunas e não alteram os 20 campos.

## Validação

`contrato/esquema.json` define `test-results` no topo e, em `$defs`, o
`criterio` e o `summary` com estes 20 campos. A suíte
`testes/test_contrato_coleta.py` confere que esta tabela, o esquema e as
fixtures sintéticas concordam. O
ambiente não tem `jsonschema` instalado; a validação é feita à mão, com a
biblioteca padrão, sobre o subconjunto de JSON Schema usado no arquivo
(`type`, `enum`, `required`, `properties`, `additionalProperties`, `items`,
`minItems`, `maxItems`, `pattern`, `minimum`, `maximum` e `$ref` para `$defs`).

## Manifesto da rodada

O `manifest.json` e o registro tecnico da rodada. Ele nao entra no CSV e nao
substitui o `summary`. E validado por `coleta/manifest.schema.json`.

| Grupo | Campos |
|---|---|
| Identidade | `manifest_version`, `collector_version`, `base_commit`, `run_id`, `cenario`, `onda`, `ordem`, `repeticao` |
| Tratamento | `harness`, `harness_nome`, `harness_versao`, `modelo`, `modelo_id`, `modelo_efetivo`, `provedor_declarado`, `provedor_efetivo`, `provedor_verificado`, `roteador`, `endpoint`, `ferramentas`, `parametros_inferencia` |
| Prompt | `prompt`, `prompt_arquivo`, `prompt_sha256`, `prompt_exec_sha256` |
| Tempo | `inicio_utc`, `fim_utc`, `duracao_s`, `status_execucao`, `exit_code`, `timeout_s` |
| Isolamento | `isolamento`, `imagem`, `imagem_id`, `politica_rede`, `limites_conteiner`, `ambiente` |
| Workspace | `starter`, `starter_sha256`, `lockfile_sha256`, `node_version`, `npm_version`, `npm_ci`, `workspace_sha256`, `snapshot_sha256`, `snapshot_arquivos` |
| Artefatos | `artefatos` com nome, `sha256` e `bytes` de cada arquivo |
| Integridade | `summary_sha256`, `events_summary_sha256`, `hash_fila`, `hash_protocolo`, `autorizacao_sha256` |
| Decisao | `preflight`, `custo_teto_usd`, `custo_projetado_usd`, `custo_oficial_usd`, `metodo_custo`, `avisos`, `redacao` |

O campo `ambiente` registra apenas nomes de variaveis e `presente: true`.
Nenhum valor de chave, token, cookie ou credencial entra no manifesto.

## Eventos normalizados

`events.jsonl` tem um evento por linha, com os campos `seq`, `ts_utc`, `tipo`,
`ferramenta`, `alvo`, `comando`, `resultado`, `detalhe`, `raw_linha` e
`raw_sha256`. Tipos permitidos: `inicio`, `tool_call`, `file_change`,
`command_execution`, `usage`, `mensagem`, `pedido_orientacao` e `fim`.

`events-summary.json` agrega a rodada com `eventos_lidos`, `linhas_invalidas`,
`tool_calls`, `test_executions_by_agent`, `verified_self_corrections`,
`pedidos_orientacao`, `tokens_entrada`, `tokens_saida`, `custo_evento_usd`,
`ferramentas`, `arquivos_alterados` e `fim`. Ausencia de observacao vira
`null`: `verified_self_corrections` e `null` quando nenhum desfecho de teste
foi observado, e `pedidos_orientacao` e `null` quando o formato nativo nao
permite distinguir a fala do agente.
