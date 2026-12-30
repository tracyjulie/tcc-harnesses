# TCC Harnesses

> **Resumo:** estudo reprodutível sobre o impacto de 3 harnesses de agentes de programação (Claude Code, Codex e OpenCode) na qualidade, eficiência e autonomia do software gerado. **81 execuções** no cenário 1 (site, TecnoIF 2026), pipeline em **Python, Docker e Playwright**, **217 testes** automatizados e dados públicos no Zenodo.
>
> [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24738479.svg)](https://doi.org/10.5281/zenodo.24738479)
> [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
>
> **Links rápidos:** [Dados e resultados (v1.0.0)](https://doi.org/10.5281/zenodo.24738479) · [Documentação de reprodutibilidade (v1.1.0)](https://doi.org/10.5281/zenodo.25137484) · [Como reproduzir](REPRODUTIBILIDADE.md)

Repositório público do código e do protocolo do estudo sobre harnesses de
codificação.

Este repositório é um **snapshot público sanitizado**: caminhos locais,
hostname e IP da LAN foram substituídos por placeholders, e as evidências
brutas, os dados, os resultados e o plano operacional interno não fazem parte
dele. O registro canônico do estudo é o depósito Zenodo - v1.0.0 (dados e
resultados) e v1.1.0 (documentação de reprodutibilidade). Em caso de
divergência, vale o depósito Zenodo.

- `protocolo/`: régua, prompts, tetos e pré-registro.
- `fixtures/`: starter congelado do cenário 1.
- `contrato/`: esquema, estados, referências auditadas, negativas, variantes,
  mutantes, validação e legado.
- `coleta/`, `avaliacao/`, `consolidar/` e `analise/`: coletores, avaliadores,
  CSV por cenário e figuras.
- `dados/`: dicionário de dados e o que fica fora do Git.
- `runs/` e dados brutos não entram no Git: ficam no arquivo de dados
  `../<arquivo-de-dados>`, com `MANIFESTO.md` e `SHA256SUMS`.

## Versões do depósito

- **v1.0.0** (DOI `10.5281/zenodo.24738479`): dados e resultados analisados na
  monografia. As 81 execuções, o CSV consolidado, a análise, os snapshots e os
  hashes dessa versão não são alterados por esta documentação.
- **v1.1.0**: documentação de reprodutibilidade (imagem, 9router, rede e
  `run.sh`), sem alterar dados. A imagem não é redistribuída publicamente por
  restrição de licença; o registro do arquivo local e do procedimento é o que
  muda.

## Estado vigente

Estado após a limpeza de 10/12/2026:

- **Cenário 1 (site, TecnoIF 2026): fechado.** Avaliador 1.0.5, régua 1.1,
  matriz 1.7.0 (89 declaradas, 87 aprovadas). V4 aprovada em 2026-11-28T10:10:08Z
  com concordância 0,9778 (264/270) com a auditoria cega 27/27. Coleta 81/81,
  avaliação, consolidação e análise concluídas. O gate e o fechamento do
  cenário 1 estão nas evidências depositadas no Zenodo.
- **Cenários 2 (jogo) e 3 (aplicação): não investigados nesta entrega.**
  Ficam declarados como trabalho futuro. Instrumentos, matrizes, fixtures,
  testes, relatórios e evidências de jogo e aplicação foram arquivados fora do
  repositório. Nenhum resultado de V2, V3 ou V4 de jogo ou aplicação é
  declarado APTO.
- **Piloto do jogo:** 27 snapshots R1 (P1/P2/P3) e os 27 run dirs
  correspondentes foram preservados em `<diretorio-do-piloto>`, separados
  da coleta oficial. Não são coleta oficial e não entram na análise.
- **Coleta oficial:** apenas o cenário 1, com 81 rodadas em `runs/SITE-*`.
- O coletor vigente é 3.2, branch `main`, e a suíte de coleta cobre o cenário
  site.

O restante deste README descreve o protocolo e a análise do cenário 1. Menções
históricas a jogo e aplicação são registro do que foi arquivado, não resultado
vigente.

### Cenários futuros recomendados

O desenho original previa três cenários. Nesta entrega apenas o cenário 1 (site)
foi coletado, avaliado e fechado. Os outros dois ficam como recomendação para
trabalho futuro, e por isso seus prompts e critérios permanecem no repositório:

- **Cenário 2, Labirinto Explorer (jogo 2D).** Prompts `prompts/jogo-p1.txt` a
  `prompts/jogo-p3.txt`; critérios `protocolo/criterios-jogo.json` (J01 a J10).
  Não houve coleta oficial, avaliação ou validação aprovada nesta entrega. Os 27
  snapshots piloto R1 e os 27 run dirs correspondentes estão em
  `<diretorio-do-piloto>`, fora da coleta oficial e fora deste repositório.
- **Cenário 3, ReservaFácil (aplicação full-stack).** Prompts
  `prompts/app-p1.txt` a `prompts/app-p3.txt`; critérios
  `protocolo/criterios-app.json` (A01 a A10). Não houve coleta oficial, avaliação
  ou validação aprovada nesta entrega.

Starters, avaliadores, matrizes, fixtures, evidências e relatórios desses dois
cenários não fazem parte desta entrega; foram arquivados fora do repositório.
Nenhum resultado de V2, V3 ou V4 de jogo ou aplicação é declarado APTO. A
recomendação é tratar os dois como trabalho futuro, com o mesmo desenho
metodológico do cenário 1.

## Reprodutibilidade

A imagem, a base fixada por digest, a rede interna, o 9router, o hook de
`gen_id` e o fluxo ponta a ponta estão em
[`REPRODUTIBILIDADE.md`](REPRODUTIBILIDADE.md). A imagem da coleta está
arquivada com `docker save | gzip -9` em
`<arquivo-de-dados>/imagem/tcc-harness-v1.tar.gz` (fora do Git), com SHA-256
`74185457584d84d4ddd43f00627f0aae6c42f14b8651cde996018c2102f893d0`. Ela **não
é redistribuída publicamente nem enviada ao Zenodo** porque o
`@anthropic-ai/claude-code` tem licença proprietária que não permite
redistribuição pública; Codex é Apache-2.0 e OpenCode é MIT. O leitor pode
reconstruí-la a partir de `docker/Dockerfile`, com a base fixada por digest; a
reconstrução pode gerar um ID diferente do registrado (ver
[`REPRODUTIBILIDADE.md`](REPRODUTIBILIDADE.md), §1.4), caso em que a imagem deve
ser tratada como versão nova. O uso exige licença válida do Claude Code. Por
padrão, `TCC_DATA` aponta para `../dados-tcc-harnesses/coleta1`; ajuste conforme
o local do arquivo de dados.
Comandos principais:

```sh
docker build -t tcc-harness:v1 docker/
docker image inspect --format '{{.Id}}' tcc-harness:v1
docker load -i <arquivo-de-dados>/imagem/tcc-harness-v1.tar.gz
./run.sh --cenario site --onda R1 --dry-run
./run.sh --cenario site --onda R1 \
  --autorizacao runs/_autorizacoes/<arquivo-da-onda>.json \
  --base-commit <commit-registrado>
```

O `run.sh` encadeia coleta, avaliação, consolidação e análise. O manifesto
canônico 1.4 não faz parte deste repositório público: ele permanece no depósito
Zenodo (DOI `10.5281/zenodo.25137484`). Este repositório traz o manifesto
`protocolo/hashes-congelados-publico.json` (versão `1.4-publico`), com o mesmo
conjunto de 33 arquivos e os hashes dos arquivos sanitizados; é esse manifesto
que a suíte de congelados confere aqui. Como `runs/` está no `.gitignore`, um
clone novo deve apontar `TCC_RUNS` para o diretório restaurado ou criar `runs/`
como symlink; a coleta real grava em `runs/` na raiz do repositório.

## Documentação

- Plano do estudo: documentação da monografia (fora deste repositório)
- Reprodutibilidade: [`REPRODUTIBILIDADE.md`](REPRODUTIBILIDADE.md)
- Registro canônico e evidências: depósito Zenodo (v1.0.0 e v1.1.0)

Os relatórios de fechamento e o relatório geral histórico mencionados neste
README estão nas evidências do depósito Zenodo; eles não fazem parte deste
snapshot público. Caminhos
`protocolo/evidencias/...` citados em documentos históricos também se referem a
esse arquivo de pesquisa, não a este repositório público.

## Ambiente

Host Linux com Node v22.23.5, npm 10.9.9, Python 3, Docker 29.8.2, Playwright
1.65.1 com Chromium 1255 e ESLint 10.15.0. No host de teste:

```sh
export PATH="$HOME/.local/node-v22.23.5-linux-x64/bin:$PATH"
node -v
npm -v
npx playwright --version
docker --version
```

O 9router é externo ao repositório. A versão 0.5.95 é a usada na coleta e está
registrada em `protocolo/roteador.json`, junto com serviço, porta, bind e hook.
A leitura no host em 2026-12-12 confirmou o mesmo valor.

## Análise

A análise lê o CSV consolidado, valida a entrada e gera tabelas, relatórios
Markdown, figuras SVG e manifesto com hashes. Usa apenas a biblioteca padrão do
Python e escreve somente no diretório indicado em `--saida`.

```text
python3 analise/analisar.py --csv <arquivo.csv> [<arquivo.csv> ...] --saida <diretorio> [--permitir-sobrescrita] [--versao]
```

O uso, a entrada aceita, o inventário de saída, as garantias e as limitações
estão em [analise/README.md](analise/README.md). O relatório de análise do
cenário 1 é histórico e está nas evidências do depósito Zenodo.

## Suíte

Suíte Python, a partir da raiz do repositório:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s testes -v
```

Em 12/12/2026, a suíte completa foi executada no Linux, no servidor de coleta
(`<host-de-coleta>`), sobre este snapshot: 217 testes OK, com Python 3.14.4 e
Node v22.23.5, dependências instaladas e o arquivo de dados montado. A versão
atual inclui a verificação dos artefatos de reprodutibilidade no manifesto
`1.4-publico`. Resultado de Windows não é evidência.

Porta única da suíte de coleta, somente em Linux. Roda os módulos mantidos de
captura real da coleta e da avaliação:

```sh
sh testes/rodar_coleta.sh
```

Módulos: `test_adapters`, `test_coleta`, `test_custo`, `test_orcamento`,
`test_autorizacao`, `test_contrato_coleta`, `test_fila`, `test_execucao`,
`test_eventos`, `test_segredos`, `test_auditar_coleta`, `test_avaliador_site`
e `test_estados_locais`. A suíte completa inclui ainda `test_congelados` e
`test_analise`.

Suíte de Node e lint do avaliador do site:

```sh
cd avaliacao/site
npm ci
npm run lint
```

O lint é gate de desenvolvimento do avaliador e não entra nas métricas A e B.

```sh
# Coleta em modo de ensaio, sem gasto
python3 coleta/coletor.py --cenario site --harness opencode \
  --modelo gpt-6-luna --prompt P2 --repeticao 1 --dry-run

# Recoleta ponta a ponta, sem gasto
./run.sh --cenario site --onda R1 --dry-run
```

## Fixtures

- Referências: `contrato/referencia/site`, com `README.md` e `auditoria.json`.
- Negativas: `contrato/negativa/site`.
- Variantes: `contrato/variantes/site/<ID>.patch`.
- Mutantes: `contrato/mutantes/site/<ID>.patch`.
- Starter: `fixtures/site-base`.

Os prompts e critérios de jogo e aplicação permanecem apenas como recomendação
de cenários futuros; não há fixtures, avaliadores ou matrizes desses cenários
nesta entrega.

Cada patch é aplicado em cópia temporária da referência, com `git apply -p1`.
O snapshot original nunca é alterado.
