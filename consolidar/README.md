# Consolidação

O script `consolidar/consolidar.py` junta `summary.json` e `test-results.json`
em um CSV por cenário. Ele não coleta, não avalia, não calcula qualidade e não
corrige nota. A responsabilidade é produzir uma linha por execução avaliada,
com exatamente os 20 campos de `dados/dicionario.md`, preservando `null`, os
quatro estados de critério e a rastreabilidade de versões.

Versão do consolidador: `1.0.0`. Dependências: apenas a biblioteca padrão do
Python 3.14. O script não usa rede, subprocesso nem código de `avaliacao/`.

## Linha de comando

```text
python3 consolidar/consolidar.py \
  --cenario <site|jogo|app> \
  --runs <diretório de rodadas> \
  [--avaliacoes <diretório versionado de test-results>] \
  --saida <arquivo.csv ou diretório> \
  [--dry-run]
```

Regras de resolução:

- `--cenario` aceita exatamente `site`, `jogo` ou `app` e define o protocolo,
  o prefixo dos critérios e o critério de build (`S01`, `J01` ou `A01`).
- `--runs` aponta para uma pasta com uma subpasta por rodada, ou para uma única
  pasta de rodada. A descoberta considera apenas subpastas imediatas, ignora
  nomes que começam com ponto e recusa symlinks.
- `--avaliacoes` é opcional. Quando ausente, cada pasta de rodada deve conter o
  seu `test-results.json`. Quando presente, o `test-results.json` é procurado
  apenas nessa árvore, por busca recursiva, e a junção é feita por `run_id`.
  Qualquer `test-results.json` dentro das pastas de rodada é ignorado.
- `--saida` obrigatório. Se o caminho existente for diretório, o arquivo é
  `resultados-<cenário>.csv` dentro dele. Se for arquivo, esse arquivo é usado.
  Se não existir e terminar em `.csv`, é tratado como arquivo. Se não existir e
  não terminar em `.csv`, é tratado como diretório, criado apenas na gravação.
- `--dry-run` valida tudo, monta o CSV em memória, calcula o hash e imprime o
  resumo, sem criar arquivo, diretório ou temporário.
- `--help` funciona e descreve as opções.

A raiz do repositório pode ser indicada pela variável `TCC_HARNESSES_RAIZ`. A
linha de comando não expõe `--raiz`.

## Entrada

### Rodadas

Cada pasta de rodada tem `summary.json` e, no modo co-localizado, também
`test-results.json`. O `summary.json` tem exatamente os 20 campos do
dicionário, sem campo adicional. O nome da pasta é igual ao `run_id`.

Além do esquema, o summary passa por validação semântica:

- o `run_id` começa com o prefixo do cenário em maiúsculas;
- o `run_id` termina com `-<prompt>-R<repetição>`;
- o `run_id` é igual ao valor reconstruído a partir de cenário, harness,
  modelo, prompt e repetição, em maiúsculas e com espaços trocados por hífen;
- `inicio_utc` não é posterior a `fim_utc`;
- `completed` exige autonomia 100, `timeout` exige autonomia 0 e `failed`
  exige autonomia `null`;
- custo `null` exige `metodo_custo` igual a `nao_coletado`, e custo preenchido
  exige método oficial;
- campo de texto vazio é recusado, exceto `criterios_aprovados`;
- se `build`, `criterios_aprovados` ou `criterios_nao_observados` vierem não
  nulos, o valor tem de coincidir com a derivação do `test-results`.

### Avaliações

A árvore versionada esperada é:

```text
<avaliacoes>/
  <evaluator_version>/
    <run_id>/
      test-results.json
```

A profundidade e os nomes intermediários não importam. Cada `run_id` tem
exatamente um `test-results.json`, todos com a mesma `evaluator_version`, e a
`rubric_version` é igual à do protocolo do cenário. Arquivos `*.preparo.json` e
qualquer outro nome são ignorados. Symlinks são recusados e a busca não segue
links.

Além do esquema, o `test-results` passa por validação semântica:

- o conjunto de identificadores é exatamente o do protocolo do cenário;
- não há identificador repetido nem identificador de outro cenário;
- `evidencia` é texto não vazio em qualquer estado;
- `observado_em` é preenchido em `PASS` e `FAIL` e `null` em `NAO_OBSERVADO` e
  `ERRO_AVALIADOR`;
- a `rubric_version` é igual à régua congelada do protocolo;
- a `evaluator_version` é a mesma em todas as rodadas do lote.

## Saída

O CSV tem cabeçalho com exatamente 20 colunas, na ordem do dicionário:

```text
run_id,cenario,harness,modelo,provedor,prompt,repeticao,inicio_utc,fim_utc,status_execucao,duracao_s,tokens_entrada,tokens_saida,custo_usd,metodo_custo,build,criterios_aprovados,criterios_nao_observados,autonomia,observacoes
```

Propriedades:

- UTF-8 sem BOM, quebra de linha `\n`, linhas ordenadas por `run_id`;
- `null` literal para campo não observado, nunca zero por ausência;
- `criterios_aprovados` é a única célula que pode ser vazia, quando nenhum
  critério passou;
- números em decimal estável, sem separador de milhar, notação científica,
  `NaN` ou `Infinity`; zero medido é gravado como `0`;
- `build` deriva do critério de build: `PASS` vira `aprovado`, `FAIL` vira
  `reprovado` e `NAO_OBSERVADO` ou `ERRO_AVALIADOR` viram `null`;
- `criterios_aprovados` lista os `id` com `PASS`, ordenados e unidos por `;`;
- `criterios_nao_observados` conta apenas `NAO_OBSERVADO`; `ERRO_AVALIADOR`
  não entra nessa contagem nem vira `FAIL`.

Ao lado do CSV é gravado `<nome-do-csv>.meta.json`, com
`consolidator_version`, `cenario`, `evaluator_version`, `rubric_version`,
`gerado_utc`, `rodadas`, `linhas`, `colunas`, `sha256_csv`,
`criterios_erro_avaliador`, `fonte_avaliacoes` e `csv`. O hash é calculado
sobre os bytes exatos do CSV e confere com `sha256sum`.

### Colisão de nome

Arquivo existente nunca é sobrescrito. O novo nome é:

```text
<stem>-<evaluator_version>-r<rubric_version>-<UTC>.<extensão>
```

Se esse nome também existir, é acrescentado `-2`, `-3` e assim por diante. O
UTC usa `YYYYMMDDTHHMMSSZ`. Caracteres fora de letras, números e ponto viram
hífen. O metadado acompanha o nome final.

## Recusas

Qualquer inconsistência recusa o lote inteiro. Não existe CSV parcial nem
linha preenchida por suposição. A mensagem vai para `stderr`, com o prefixo
`[consolidar] recusado:`, e cita a rodada, o campo e a regra. Códigos de saída:

| Código | Situação |
|---:|---|
| 0 | consolidação concluída ou `--dry-run` válido |
| 2 | entrada inválida, inconsistência ou falha de escrita tratada |
| 1 | falha interna não tratada, apenas se houver defeito de programação |

Casos recusados:

- `summary` ou `test-results` ausente, malformado, com chave duplicada, `NaN`,
  `Infinity` ou campo fora do contrato;
- rodada sem avaliação, avaliação sem rodada, `run_id` duplicado;
- `run_id` incoerente com pasta, cenário, harness, modelo, prompt ou repetição;
- `rubric_version` diferente da régua do protocolo;
- versões de avaliador misturadas no mesmo lote;
- estado fora do enum ou critério fora do protocolo;
- destino dentro de `--runs` ou de `--avaliacoes`, ou igual a arquivo de
  entrada;
- falha de escrita, inclusive na publicação do metadado.

Quando `--avaliacoes` é informado, órfãos e rodadas sem avaliação também
recusam o lote. A consolidação não escreve em `--runs` nem em `--avaliacoes`:
as entradas permanecem byte a byte iguais.

## Exemplo

```sh
python3 consolidar/consolidar.py \
  --cenario site \
  --runs ~/<arquivo-de-dados>/runs \
  --avaliacoes ~/<arquivo-de-dados>/test-results \
  --saida ~/<arquivo-de-dados>/consolidado
```

O comando grava `resultados-site.csv` e `resultados-site.csv.meta.json` no
diretório indicado, ou um par com nome versionado se o destino já existir.
Para conferir sem gravar:

```sh
python3 consolidar/consolidar.py \
  --cenario site \
  --runs ~/<arquivo-de-dados>/runs \
  --saida ~/<arquivo-de-dados>/consolidado \
  --dry-run
```

A fixture `testes/fixtures/sintetica` é sintética e serve apenas de regressão
da suíte. Ela não é resultado do estudo e não pode ser citada como tal.
