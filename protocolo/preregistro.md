# Pré-registro do experimento

**Data:** 22/11/2026
**Atualizado em:** 11/12/2026
**Estado:** cenário 1 (site) fechado e entregue. Cenários 2 (jogo) e 3
(aplicação) arquivados fora do repositório e declarados como trabalho futuro.
Nenhum resultado de V2, V3 ou V4 de jogo ou aplicação é declarado APTO nesta
entrega.

## 1. Escopo

Três harnesses, três modelos, três cenários e três prompts, com três repetições
por célula. A coleta fecha um cenário por vez, na ordem site, jogo e aplicação.
A coleta 1 anterior foi encerrada e arquivada localmente. A coleta do site foi
concluída com 81 de 81 rodadas. As coletas de jogo e aplicação não foram
iniciadas nesta entrega.

O cenário 1 é o único cenário fechado. QP3 não é investigada com um único
cenário; a leitura é de estudo de caso com três repetições. Os prompts e
critérios de jogo e aplicação permanecem no repositório apenas como recomendação
de cenários futuros.

## 2. Versões

| Componente | Versão |
|---|---|
| Claude Code | 2.1.197 |
| Codex CLI | 0.160.0 |
| OpenCode | 1.18.34 |
| Node.js | v22.23.5 |
| npm | 10.9.9 |
| Python no host | 3.14.4 |
| git | 2.49.0 |
| Docker no host | 29.8.2 |
| Playwright | 1.65.1 |
| Chromium | 1255 |
| ESLint | 10.15.0 |
| TypeScript dos starters | 7.0.2 |
| Vite dos starters | 8.3.4 |
| Avaliador do site | 1.0.5 |
| Régua do site | 1.1 |
| Matriz do site | 1.7.0 |
| Coletor | 3.2 |
| Consolidador | 1.0.0 |
| Análise | 1.2.0 |
| 9router | 0.5.95 |

O host de aceite é `<host-de-coleta>`, Linux, com Node v22.23.5, npm 10.9.9 e `sudo`
permitido para dependências do Chromium. Teste executado em Windows não é aceito
como evidência.

A versão do 9router usada na coleta é 0.5.95. A leitura no host `<host-de-coleta>` em
2026-12-12, com
`node -p "require('/usr/lib/node_modules/9router/package.json').version"`,
confirmou o mesmo valor. O registro fica em `protocolo/roteador.json`. A imagem
e a base fixada por digest estão em `protocolo/imagem.json` e
`docker/Dockerfile`.

## 3. Modelos e rotas

| Modelo | Rota | Provedor declarado | Provedor efetivo |
|---|---|---|---|
| GPT-6 Luna | `gpt-6-luna` | OpenAI | nao_confirmado |
| Claude Haiku 5.5 | `claude-haiku-5-5` | Anthropic | nao_confirmado |
| DeepSeek V4.1 Flash | `deepseek-v4.1-flash` | DeepInfra, em FP8 | nao_confirmado |

As chamadas passam pelo 9router, que encaminha ao OpenRouter. A versão efetiva de
cada modelo é registrada no `manifest` da primeira rodada e conferida nas
chamadas seguintes. `protocolo/modelos-e-versoes.csv` mantém a coluna `versao`
preenchida com a versão do harness e registra `provedor_efetivo` como
`nao_confirmado`.

A evidência de compatibilidade está em `protocolo/compatibilidade.md`. As
execuções `PILOTO-opencode-HAIKU-1` e `PILOTO-claude-code-HAIKU-1` foram
contaminadas por `openai/gpt-6-luna` e não sustentam o par Haiku; as execuções
`-2` a `-4` dos dois harnesses estão limpas.

## 4. Coleta

```text
python3 coleta/executar_fila.py \
  --cenario site --onda R1 \
  --autorizacao runs/_autorizacoes/<arquivo-da-onda>.json \
  --timeout 3600 --base-commit "<commit registrado>"
```

R2 e R3 repetem o comando trocando `--onda` e o arquivo de autorização. A coleta
paga usa somente `executar_fila.py`; `coleta/coletor.py` só roda em
`--dry-run --isolamento docker`. Antes de cada onda, 27/27 dry-runs e um
`executar_fila.py --dry-run` devem retornar APTO, código 0, sem processo, sem
rede e sem run dir.

Isolamento: o modo real aceita apenas `--isolamento docker` e recusa `local`.
Cada rodada usa dois containers, preparo e harness. O preparo usa `--network
host`, não recebe chave e instala as dependências com `npm ci`. O harness usa a
rede interna `rede-experimento`, sem saída externa, com apenas
`TCC_ROTEADOR_KEY`, e alcança o 9router em `172.18.0.1:20128`. A rede, o
gateway, o bind e o firewall estão em `protocolo/rede.json` e
`protocolo/roteador.json`.

Workspace novo: `runs/<run_id>/snapshot` nasce de cópia do starter, sem
`node_modules`, `.git`, `dist`, `__pycache__` e `coverage`. O `prompt.txt` é
gravado no workspace e no run dir com os bytes congelados; o hash executado deve
ser igual ao de `prompts/SHA256SUMS`, senão nada é executado. O `prompt.txt` é
removido antes do hash final do snapshot.

Timeout: `npm ci` tem 900 s; o harness recebe `--timeout 3600` s. Estouro mata o
grupo de processos, remove o container pelo nome e grava
`status_execucao = timeout`, `autonomia = 0`, `exit_code = null`. Falha de
preparação é registrada e a rodada não é repetida nem apagada.

A fila tem 81 linhas, 3 ondas de 27, 9 pares harness x modelo, 3 prompts e 3
repetições. O `run_id` segue `SITE-<HARNESS>-<ROTA>-P<n>-R<n>`, em maiúsculas e
com pontos preservados, por exemplo `SITE-OPENCODE-GPT-6-LUNA-P1-R1`.

## 5. Avaliação

- Avaliador do site em `avaliacao/site`, versão 1.0.5.
- Contrato comum em `contrato/esquema.json` e `contrato/estados.md`.
- Dez critérios binários S01 a S10 em `protocolo/criterios-site.json`.
- Quatro estados: `PASS`, `FAIL`, `NAO_OBSERVADO` e `ERRO_AVALIADOR`.
- Playwright 1.65.1 com Chromium 1255.
- O avaliador roda depois da coleta, sobre o snapshot, e não altera `summary`.
- `NAO_OBSERVADO` não vira zero nem aprovação. `ERRO_AVALIADOR` não vira `FAIL`.

Comando por snapshot:

```sh
cd avaliacao/site
node rodar.mjs \
  --alvo runs/<run_id>/snapshot \
  --saida test-results/1.0.5/<run_id>/test-results.json \
  --run-id "<run_id>"
```

## 6. Fixtures e matriz

- Referência do site: `contrato/referencia/site`, com `auditoria.json`.
- Negativa do site: `contrato/negativa/site`.
- Variantes: `contrato/variantes/site/<ID>.patch`.
- Mutantes: `contrato/mutantes/site/<ID>.patch`.
- Matriz executável: `contrato/validacao/site.json`, versão 1.7.0.
- Starter: `fixtures/site-base`.

A matriz 1.7.0 declara 89 entradas e tem 87 aprovadas, com 2 entradas de legado.
A composição aprovada é 1 referência, 1 negativa, 50 variantes semânticas, 30
mutantes de código, 2 casos de não observação, 2 casos de erro do avaliador e 1
implementação parcial.

## 7. Portões

| Cenário | V-REF | V0 | V1 | V2 | V3 | V4 |
|---|---|---|---|---|---|---|
| Site | verde | verde | verde | verde | executado com limitação | aprovada (V4 20261128T101008Z, matriz 1.7.0, auditoria 27/27) |

O portão mínimo do site está APTO, com referência 10/10, negativa 0/10, uma
variante por critério e determinismo 1,0. O registro fica em
`protocolo/evidencias/gates/site.json`. O fechamento do cenário 1 está em
`protocolo/evidencias/gates/fechamento-site.json`.

A V4 do site 1.0.5 foi executada em 2026-11-28T10:10:08Z sobre as 27 rodadas
antigas, com 87/87 entradas na matriz, métricas 1,0 e cobertura 10/10. A
auditoria cega de 27 rodadas foi concluída: 256/270 células concordantes entre
as duas leituras, 14 decididas pela terceira leitura e reauditoria S07 com 7
mudanças; a concordância final com o avaliador é 0,9778 (264/270).

## 8. Resultado do cenário 1

- Coleta: 81/81 rodadas, entre 03:42 e 13:26 UTC de 27/11/2026.
- Status: 81 `completed`, 0 `timeout`, 0 `failed`.
- Avaliação 1.0.5: 723 `PASS`, 87 `FAIL`, 0 `NAO_OBSERVADO`, 0
  `ERRO_AVALIADOR`.
- Consolidação 1.0.5 e análise 1.2.0 executadas, com 26 figuras.
- CSV consolidado com SHA-256
  `c265da5818bc89e9f90b64065dbcb3d6c422139f1ef01144628c28f5903998d2`.
- Cenário 1 fechado em 29/11/2026, com relatório de uma página em
  `protocolo/evidencias/relatorios/RELATORIO-CENARIO-1-20261129.md`.

## 9. Custo

| Item | Valor |
|---|---|
| Teto por rodada no cenário 1 | US$ 0,70 |
| Teto cumulativo total | US$ 34,00 |
| Piso de abertura do cenário 1 | US$ 5,50 |
| Coleta anterior arquivada, conciliada | US$ 1,474124692 |
| Coleta do site (81/81) | US$ 1,753270832 |
| Gasto oficial sob o teto | US$ 3,227395524 |
| Saldo do teto após o site | US$ 30,772604476 |
| Corpus da etapa 1 | US$ 0,603755795, fora do teto cumulativo |
| Lote exploratório de 24/11/2026 | US$ 1,134071149, fora do teto cumulativo |

A regra de custo é oficial e usa o `gen_id` exato de cada requisição. O hook do
9router captura o `gen_id` no formato `gen-...` no corpo da resposta, inclusive
em streaming, e grava apenas `timestamp`, `endpoint` e `gen_id`, sem cabeçalho,
prompt ou credencial. O valor oficial de cada geração vem de
`GET /generation?id=<gen-...>`, com retentativa curta de até 60 s. Somente esse
valor entra em `custo_usd`, no teto por rodada e no teto cumulativo.

A consulta de analytics do OpenRouter não participa do custo da coleta. A tabela
`usageHistory` do 9router serve apenas como estimativa em `custo_estimado_usd` e
como reserva de tokens; seu `id` sequencial nunca é usado como `generation_id`.
Se o `gen_id` não for capturado, `custo_usd` fica `null`, `metodo_custo` fica
`nao_coletado` e não há preenchimento por analytics. Custo não confirmado fica
`null`, nunca zero.

Quando um custo `null` é resolvido depois por `/generation`, o ledger grava um
evento `conciliacao` com o valor oficial; `summary` e CSV permanecem `null`, por
não sobrescrita, e o teto usa o valor conciliado.

## 10. Decisões

- Três repetições por célula, em três ondas: R1, R2 e R3; 81 execuções por
  cenário.
- Um cenário por vez; os cenários 2 e 3 são condicionais ao calendário e ficam
  como trabalho futuro.
- QP3 é condicional: com um cenário fechado, não é investigada.
- Régua congelada antes da coleta; o código do avaliador é versionado e pode ser
  corrigido com reavaliação declarada.
- O hash da árvore de referência exclui `README.md` e `auditoria.json`, porque o
  registro não pode depender do valor que registra.
- Nenhuma chamada paga sem autorização expressa e sem teto vigente.
- Tag, carimbo de congelamento e hash de repositório não são criados sem
  autorização expressa.
- O cenário 1 foi fechado em 29/11/2026 com coleta, avaliação, validação V4,
  CSV consolidado e relatório de uma página.
- A imagem usa base fixada por patch e digest; o ID local é a fonte da verdade.
  A publicação em registry fica pendente de credencial e o digest do registry
  não é inventado.
- A versão do 9router usada na coleta é 0.5.95; a leitura no host em 2026-12-12
  confirmou o mesmo valor, gravado em `protocolo/roteador.json`.

## 11. Limitações

- Um único cenário fechado. QP3 não é investigada e os cenários 2 e 3 ficam como
  trabalho futuro.
- A versão efetiva dos modelos e o provedor efetivo permanecem
  `nao_confirmado`; o registro disponível é o do roteador.
- Divergências residuais da V4 do site: S02 26/27, S06 25/27, S08 25/27 e S10
  26/27; todas acima de 0,90 e declaradas como observações, sem ajuste de vetor
  ou fixture.
- A auditoria cega v1 do site tinha 7 células PASS indevidas em S07 por não
  exigir campo de palestra; a reauditoria v2 corrigiu e o v1 foi preservado.
- A imagem `tcc-harness:v1` não foi publicada em registry nesta entrega. O
  `RepoDigest` local não substitui o digest de registry.
- A proporção de autocorreções não é calculada, porque o contrato de 20 colunas
  não traz eventos.

## 12. Reprodutibilidade

- Imagem, base e build: `protocolo/imagem.json` e `docker/Dockerfile`.
- Rede interna: `protocolo/rede.json`.
- 9router, porta, bind, serviço e hook: `protocolo/roteador.json`.
- Hash do hook: `protocolo/hashes-congelados-publico.json` (versão
  `1.4-publico`); o manifesto canônico 1.4 está no Zenodo.
- Fluxo ponta a ponta: `run.sh`.
- Procedimento completo: `REPRODUTIBILIDADE.md`.

O registro histórico de jogo e aplicação permanece no histórico do Git e nos
documentos marcados como históricos. Nenhum resultado de V2, V3 ou V4 de jogo ou
aplicação é declarado APTO nesta entrega.
