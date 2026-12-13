# Análise

O diretório contém a etapa de análise do estudo: `analisar.py` lê um ou mais CSV
consolidados, valida a integridade da entrada e produz tabelas, relatórios
Markdown, figuras SVG e um manifesto com hashes. A análise não coleta, não
avalia, não consolida e não altera o CSV. O dicionário de 20 colunas é o limite
do que pode ser observado.

A versão atual é `1.2.0`. O script usa apenas a biblioteca padrão do Python,
não acessa a rede e não depende de instalação.

## Comando

A partir da raiz do repositório:

```text
python3 analise/analisar.py --csv <arquivo.csv> [<arquivo.csv> ...] --saida <diretorio> [--permitir-sobrescrita] [--versao]
```

- `--csv` aceita um ou mais caminhos, no máximo um CSV por cenário.
- `--saida` é obrigatório e recebe todas as tabelas e figuras.
- `--permitir-sobrescrita` libera a gravação em diretório de saída não vazio.
- `--versao` imprime `analise 1.2.0` e encerra com código 0.
- O código de saída é 0 em sucesso e 2 em recusa controlada.
- Nenhum arquivo é gravado quando a validação falha.

## Entrada

Cada CSV deve ter exatamente as 20 colunas do dicionário, na ordem do
dicionário, em UTF-8 sem BOM, com quebra de linha `\n` e uma linha por execução.
A ausência é registrada com o literal `null`; nenhuma outra célula pode ser
vazia, exceto `criterios_aprovados` quando nenhum critério passou.

A validação cobre tipos, enums, intervalos, datas, coerência entre campos,
`run_id`, unicidade de célula e repetição e pertencimento de cada id ao
protocolo do cenário. Dois CSV do mesmo cenário na mesma execução são
recusados.

O arquivo irmão `<csv>.meta.json` é opcional. Quando existe, a análise confere
`sha256_csv`, `linhas`, `rodadas` e `cenario` contra o CSV e propaga
`evaluator_version` e `rubric_version` ao manifesto; a presença de `gerado_utc`
é registrada por indicador booleano, sem repetir a data nos artefatos. A
ausência do meta gera aviso e `meta: null` no manifesto.

A análise lê somente o CSV, o meta opcional e os arquivos de protocolo:

- `protocolo/mapeamento-criterio-prompt.json`
- `protocolo/criterios-<cenario>.json`
- `protocolo/modelos-e-versoes.csv`

## Métricas A e B

As duas métricas são reportadas separadamente, em colunas e figuras próprias.
Não há índice composto, média ponderada, ranking único nem índice `A−B`.

- `B = 100 × critérios aprovados / 10`. O denominador é sempre 10, o total de
  critérios do protocolo do cenário.
- `A = 100 × |aprovados ∩ pedidos no prompt| / |pedidos no prompt|`. O
  denominador é o número de critérios explicitamente pedidos no texto daquele
  prompt e vem exclusivamente de `protocolo/mapeamento-criterio-prompt.json`,
  nunca de um número digitado à mão.

Denominadores por cenário, lidos do mapeamento:

| cenário | P1 | P2 | P3 |
|---|---:|---:|---:|
| `site` | 4 | 8 | 10 |
| `jogo` | 9 | 10 | 10 |
| `app` | 7 | 8 | 10 |

Regras de A:

- Critério fora do mapeamento do prompt não entra em A. Nas figuras de A ele é
  mascarado com cinza e hatch e rotulado `não pedido em Pn`; mascarar não é
  zerar.
- A fica `null` quando não houve avaliação (`criterios_aprovados` nulo),
  quando o prompt não está no mapeamento ou quando a rodada tem
  `criterios_nao_observados > 0`. Este último caso é indeterminado porque o
  contrato de 20 colunas não identifica quais critérios são `NAO_OBSERVADO`;
  não se converte o não observado em zero nem em reprovação. Lista vazia de
  aprovados, sem `NAO_OBSERVADO`, produz 0 observado, nunca `null`.
- A não é comparável entre prompts sem o denominador. Toda figura de A declara
  o denominador do prompt no título, no subtítulo ou no rodapé.

## Saída

Para um cenário presente e sem QP3, o diretório indicado em `--saida` contém:

```text
descritiva.csv
descritiva.md
repeticoes.csv
repeticoes.md
comparacoes-harness.csv
comparacoes-harness-amplitude.csv
comparacoes-prompt.csv
comparacoes-prompt-amplitude.csv
comparacoes-cenario.csv
comparacoes.md
cobertura.csv
cobertura-faltantes.csv
sensibilidade.csv
sensibilidade.md
por-provedor.csv
distribuicao-falhas.csv
distribuicao-falhas.md
variacao-repeticao.csv
variacao-repeticao.md
limitacoes.md
manifesto.json
```

Com QP3 investigada, são acrescentados `interacao-harness-modelo.csv` e
`interacao-harness-modelo.md`. Com mais de um cenário, as figuras por cenário
se repetem para cada cenário presente, enquanto as tabelas são únicas e contêm
todos os cenários.

## Figuras

Todas as figuras são SVG desenhadas por código, sem JavaScript, sem fonte
externa, sem data ou hora de geração, sem `random`, sem UUID e sem caminho
absoluto. Duas execuções sobre o mesmo CSV produzem os mesmos bytes.

Figuras globais, presentes quando há ao menos um cenário:

```text
figuras/dispersao-B-custo.svg
figuras/dispersao-B-tempo.svg
figuras/dispersao-A-custo.svg
figuras/dispersao-A-tempo.svg
```

Figuras por cenário presente (`<cenario>` é `site`, `jogo` ou `app`):

```text
figuras/calor-B-<cenario>-P1.svg ... -P3.svg
figuras/calor-A-<cenario>-P1.svg ... -P3.svg
figuras/A-B-<cenario>-P1.svg ... -P3.svg
figuras/criterio-celula-<cenario>-P1.svg ... -P3.svg
figuras/perfil-A-B-<cenario>.svg
figuras/repeticoes-<cenario>.svg
figuras/pareto-B-<cenario>.svg
figuras/pareto-A-<cenario>.svg
figuras/prompt-sensibilidade-<cenario>.svg
figuras/falhas-<cenario>.svg
figuras/variacao-repeticao-<cenario>.svg
figuras/co-falha-<cenario>.svg
figuras/nao-observado-<cenario>.svg
figuras/custo-por-criterio-<cenario>.svg
```

Para um cenário, são 22 figuras por cenário e 4 globais, total de 26. Os nomes
`calor-B-*`, `dispersao-B-*`, `falhas-*` e `variacao-repeticao-*` da versão
anterior foram preservados.

Leitura de cada figura:

- `calor-B-*` e `calor-A-*`: grade fixa 3 harnesses × 3 modelos, média da
  métrica e `n` real por célula. A versão A declara o denominador do prompt.
- `A-B-*`: dois painéis 3 × 3 independentes, A à esquerda e B à direita. Não há
  diferença `A−B` nem índice.
- `perfil-A-B-*`: dois painéis de slope P1 → P2 → P3, nove séries harness ×
  modelo. O painel A traz os denominadores e a advertência de não
  comparabilidade sem eles.
- `criterio-celula-*`: 10 critérios × 9 células por prompt. Painel esquerdo com
  B em todos os critérios; painel direito com A apenas nos critérios pedidos e
  máscara nos demais. Valor = proporção de PASS apenas entre repetições sem
  `NAO_OBSERVADO`, com `n` visível; o `n` da célula pode ser menor que 3.
  `NAO_OBSERVADO` não é contado como PASS nem como zero. A máscara não expõe
  valor de B: o rótulo acessível diz `valor=não pedido em Pn`.
- `repeticoes-*`: duas colunas (A e B) por três linhas de prompt, com R1, R2 e
  R3 expostos para as nove séries. Deslocamento horizontal determinístico
  mantém visíveis os valores iguais; ausência é `null` explícito.
- `pareto-B-*`: painéis B × custo e B × tempo com fronteira não dominada. Não
  há ranking único.
- `pareto-A-*`: painéis por prompt × custo/tempo, cada um com sua fronteira e
  seu denominador. A não é comparado entre prompts. A marcação de ponto não
  dominado usa o índice estável do ponto na lista ordenada, não a identidade
  do objeto.
- `prompt-sensibilidade-*`: A e B por prompt, com os três pontos de repetição
  em cada célula e deslocamento determinístico.
- `falhas-*`: barras empilhadas por harness com as sete classes da partição
  operacional, contagem e proporção.
- `variacao-repeticao-*`: leitura de B entre R1, R2 e R3, preservada da versão
  anterior.
- `dispersao-A-*` e `dispersao-B-*`: um ponto por célula, prompt no rótulo
  acessível, rodapé com os denominadores de A.

### Figuras exploratórias

Estas figuras trazem `exploratória` no título e no `<desc>` e não sustentam
inferência:

- `co-falha-<cenario>.svg`: matriz 10 × 10 de coocorrência de FAIL, com
  percentual e `k/n`. FAIL é derivado como complemento de PASS apenas quando
  `criterios_aprovados` não é nulo e `criterios_nao_observados` é zero. Rodadas
  com `NAO_OBSERVADO` ou sem avaliação são excluídas e o total excluído aparece
  no rodapé. Quais critérios são `NAO_OBSERVADO` não é inventado.
- `nao-observado-<cenario>.svg`: taxa por harness e por célula, com numerador
  igual à soma de `criterios_nao_observados` e denominador igual a rodadas com
  contagem não nula × 10. O contrato não identifica quais critérios são
  `NAO_OBSERVADO`; a taxa por critério não é calculada nem estimada.
- `custo-por-criterio-<cenario>.svg`: soma do custo não nulo dividida pela soma
  dos critérios aprovados nas mesmas rodadas, com `n_custo` e a quantidade de
  aprovados. Se não houver custo ou aprovados, `null`/sem dado. NÃO é índice
  composto nem medida de eficiência.

### Rodapé obrigatório

Toda figura, inclusive as preservadas da versão anterior, traz um rodapé
legível com:

- `n` real por célula e lista das células incompletas;
- contagem de `null` de B, A, autonomia, tempo e custo no escopo da figura;
- total de `NAO_OBSERVADO` (soma de `criterios_nao_observados`);
- denominador de A por prompt, lido do mapeamento;
- escala 0–100, ou declaração explícita de que ela não se aplica e qual é a
  unidade do eixo;
- pontos R1, R2 e R3 quando a figura mostra repetições;
- versão da análise;
- fonte: nome do CSV consolidado e SHA-256 completo, sem caminho absoluto;
- a frase exata `Sem índice composto; leitura descritiva.`;
- `célula vazia = null/sem dado`.

O `<desc>` também carrega versão, SHA-256 e a frase.

O escopo do rodapé é o escopo real da figura. As 12 figuras por prompt
(`calor-A/B-<cenario>-Pn`, `A-B-<cenario>-Pn` e
`criterio-celula-<cenario>-Pn`) usam apenas as 27 rodadas e 9 células daquele
prompt; por isso o `n`, os `null` e o total de `NAO_OBSERVADO` não misturam
P1, P2 e P3. Figuras que atravessam prompts, como perfil, Pareto, repetições,
sensibilidade, falhas e co-falha, declaram o escopo efetivamente desenhado.

## Manifesto

O manifesto registra `analise_versao`, as entradas com SHA-256, linhas e meta,
as contagens de linhas, colunas, células, figuras, tabelas e relatórios, os
cenários, a cobertura, o estado de QP3, os avisos, a lista ordenada de arquivos
e os hashes de todos os arquivos, exceto o próprio manifesto. Nenhum caminho
absoluto e nenhuma data de geração da análise entram nos artefatos.

## Garantias

- `null` permanece `null`. Nenhum valor é imputado, estimado ou convertido em
  zero. Célula vazia é `null`/sem dado.
- Os quatro estados do contrato de avaliação permanecem separados: `PASS` entra
  em `criterios_aprovados`, `FAIL` não entra, `NAO_OBSERVADO` é contado em
  `criterios_nao_observados` e `ERRO_AVALIADOR` não é convertido em `FAIL` nem
  em zero. A análise lê o CSV e não recalcula estados.
- A e B são métricas distintas, com denominadores distintos, e nunca são
  somadas. Não há índice composto.
- Não há intervalo de confiança por célula. O `n` por célula é 3, e toda média
  descritiva é acompanhada do `n` real; célula com `n < 3` recebe aviso.
- A execução é determinística. Duas execuções sobre os mesmos CSV produzem os
  mesmos arquivos, byte a byte, sem data, hora, identificador aleatório ou
  ordem instável.
- A análise não escreve fora de `--saida` e não altera o CSV nem o meta de
  entrada.
- Diretório de saída não vazio é recusado sem `--permitir-sobrescrita`. Com a
  opção, a execução grava o conjunto de saída e preserva arquivos que não
  pertencem a esse conjunto.

## Portão de QP3

QP3 é investigada quando pelo menos dois cenários têm
`completo_para_analise = true` em `cobertura.csv`. Esse indicador exige 81
linhas, 27 células completas, `B_nulos = 0` e `A_nulos = 0` por cenário. Com
menos de dois cenários completos, os arquivos de interação não são gerados e
`limitacoes.md` registra o motivo. A interação harness por modelo é
exploratória e não inclui teste de hipótese.

Cenário parcial não é recusado, mas não sustenta QP3 nem fechamento.

## Limitações

`limitacoes.md` é gerado a cada execução e declara:

1. Cobertura por cenário, com linhas e células observadas e faltantes.
2. Campos nulos por métrica e cenário.
3. Critérios não observados, totais por cenário.
4. Estado de QP3 e motivo.
5. Lacunas do contrato de 20 colunas: não há ids dos critérios não observados,
   não há contagem de `ERRO_AVALIADOR`, não há roteador efetivo e não há
   contagem de chamadas de ferramenta.
6. Consequência para B e A: os dois valores não distinguem `FAIL` de
   `ERRO_AVALIADOR`. Fica registrada a pré-condição de que a consolidação não
   produza linhas com `ERRO_AVALIADOR` para a análise. Quando há
   `criterios_nao_observados > 0`, A fica `null` porque o contrato não
   identifica quais critérios são `NAO_OBSERVADO`; B permanece
   `100 × aprovados / 10`.
7. Proporção de ciclos de autocorreção NÃO é calculável com o contrato de 20
   colunas. A inclusão exige contrato novo; não há figura nem estimativa.
8. Roteador específico não representado. A sensibilidade usa o provedor como
   tipo de integração disponível e não equivale à análise por roteador.
9. Nenhum intervalo de confiança por célula.
10. Nenhum índice composto.
11. Meta de entrada presente ou ausente.
12. Avisos coletados na validação.
13. Limites das figuras exploratórias: co-falha exclui rodadas com
    `NAO_OBSERVADO`; a taxa de não observados não identifica critérios; custo
    por critério aprovado não é índice composto.
14. Versão da análise e comando de reprodução, sem caminhos absolutos.

## Testes

A análise tem módulo de teste próprio em `testes/test_analise.py`, com
`unittest` e apenas a biblioteca padrão. Ele cobre CSV sintético válido de 81
linhas/27 células, preservação de `null`, separação A/B com denominador por
prompt, existência e rodapé de todas as figuras, determinismo byte a byte,
ausência de caminho absoluto, ausência de data/hora de geração, escrita
restrita a `--saida`, recusa de CSV inválido, meta ausente/presente e as
figuras exploratórias.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest testes.test_analise -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s testes -v
```

`PYTHONDONTWRITEBYTECODE=1` evita a criação de `__pycache__` e mantém a escrita
restrita ao diretório de saída. O teste gera o CSV sintético em diretório
temporário; as fixtures de apoio em `testes/fixtures/analise/` também são
declaradamente sintéticas e nenhum valor delas pode ser citado como resultado
do estudo.

## Versão

A versão `1.2.0` é carimbada em `ANALISE_VERSAO`, no manifesto, nos rodapés dos
relatórios Markdown, no `<title>`, no `<desc>` e no rodapé de todas as figuras
e neste documento. Os CSV permanecem puros, sem linha de comentário; a versão é
rastreável pelo manifesto.
