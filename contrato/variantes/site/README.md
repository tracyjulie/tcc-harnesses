# Variantes do site

As fixtures da cobertura ficam em arquivos `.patch` nesta pasta e são declaradas
em `contrato/validacao/site.json`. As pastas antigas `s03`, `s04`, `s05`,
`s06s08` e `s09` foram movidas para `contrato/variantes/site/legado/`, ficam fora
da matriz de cobertura e não são lidas pelo runner. O legado tem README próprio
e permanece apenas como regressão histórica, executada pela suíte de teste do
avaliador.

Cada pasta parte de `contrato/referencia/site` e injeta **um único** defeito
observável. O restante da referência (seis palestras, três trilhas, filtro,
palestrantes, formulário, validação, persistência e layout) permanece intacto.

| variante | critério-alvo | defeito injetado | esperado |
|---|---|---|---|
| `legado/s03` | S03 | retira a identificação visível da trilha nos cartões de palestra | `S03=FAIL`, demais `PASS` |
| `legado/s04` | S04 | o seletor de trilha não reduz a lista | `S04=FAIL`, demais `PASS` |
| `legado/s05` | S05 | a terceira palestrante repete o nome da primeira (duas pessoas distintas) | `S05=FAIL`, demais `PASS` |
| `legado/s06s08` | S06, S08 | a inscrição válida é gravada, mas não há confirmação visível nem restauração na lista | `S06=FAIL`, `S08=FAIL`, demais `PASS` (inclusive `S09`) |
| `legado/s09` | S09 | a checagem de duplicata é removida e a mesma inscrição é gravada novamente | `S09=FAIL`, demais `PASS` |

Comando de verificação (a partir de `avaliacao/site`):

```bash
node rodar.mjs --alvo ../../contrato/variantes/site/legado/s03 --saida /tmp/s03.json
```

## Tabelas da matriz

<!-- REFERENCIA:SITE:INICIO -->
| Cenário | Caminho | Versão | Vetor | SHA256 | Auditoria |
|---|---|---|---|---|---|
| Site | `contrato/referencia/site` | `1.0.0` | `10 PASS` | `5fc3df02f166eb79d8b6274aa9113eac0d9a4575047f5893552ca25f3d31bff3` | `protocolo/evidencias/relatorios/auditoria-referencia-site-20261122T200356Z.md` |
<!-- REFERENCIA:SITE:FIM -->

<!-- TABELA-VARIANTES:SITE:INICIO -->
| ID | Critério | Classe | Defeito | Vetor esperado | Acoplamento | Fixture | Status |
|---|---|---|---|---|---|---|---|
| SITE-VS01-01 | S01 | omissao | build termina com codigo 3 | S01 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS01-01.patch` | aprovada |
| SITE-VS01-02 | S01 | comissao | erro de console depois da inicializacao | S01 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS01-02.patch` | aprovada |
| SITE-VS01-03 | S01 | valor_errado | titulo da pagina vazio | S01 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS01-03.patch` | aprovada |
| SITE-VS01-04 | S01 | ordem_ou_tempo_errado | script local ausente gera requestfailed | S01 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS01-04.patch` | aprovada |
| SITE-VS01-05 | S01 | afordancia_errada | conteudo principal deixa de ser main | S01 FAIL; demais FAIL/PASS | S02, S10 | `contrato/variantes/site/SITE-VS01-05.patch` | aprovada |
| SITE-VS02-01 | S02 | omissao | nav trocado por div | S02 FAIL; demais FAIL/PASS | S10 | `contrato/variantes/site/SITE-VS02-01.patch` | aprovada |
| SITE-VS02-02 | S02 | comissao | link interno aponta para site externo | S02 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS02-02.patch` | aprovada |
| SITE-VS02-03 | S02 | valor_errado | link aponta para secao inexistente | S02 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS02-03.patch` | aprovada |
| SITE-VS02-04 | S02 | ordem_ou_tempo_errado | clique no menu tem preventDefault | S02 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS02-04.patch` | aprovada |
| SITE-VS02-05 | S02 | afordancia_errada | link sem href nao e ativavel | S02 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS02-05.patch` | aprovada |
| SITE-VS03-01 | S03 | omissao | cartao sem trilha visivel | S03 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS03-01.patch` | aprovada |
| SITE-VS03-02 | S03 | comissao | setima palestra com trilha fora do filtro | S03 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS03-02.patch` | aprovada |
| SITE-VS03-03 | S03 | valor_errado | texto da trilha trocado em um cartao | S03 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS03-03.patch` | aprovada |
| SITE-VS03-04 | S03 | ordem_ou_tempo_errado | filtro oferece apenas uma trilha | S03 FAIL; demais FAIL/PASS | S04 | `contrato/variantes/site/SITE-VS03-04.patch` | aprovada |
| SITE-VS03-05 | S03 | afordancia_errada | trilha do primeiro cartao oculta | S03 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS03-05.patch` | aprovada |
| SITE-VS04-01 | S04 | omissao | filtro sem listener de mudanca | S04 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS04-01.patch` | aprovada |
| SITE-VS04-02 | S04 | comissao | filtro seleciona as trilhas erradas | S04 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS04-02.patch` | aprovada |
| SITE-VS04-03 | S04 | valor_errado | filtro compara com o nome do palestrante | S04 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS04-03.patch` | aprovada |
| SITE-VS04-04 | S04 | ordem_ou_tempo_errado | filtro escuta blur em vez de change | S04 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS04-04.patch` | aprovada |
| SITE-VS04-05 | S04 | afordancia_errada | limpar o filtro volta para a primeira trilha | S04 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS04-05.patch` | aprovada |
| SITE-VS05-01 | S05 | omissao | terceiro palestrante removido | S05 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS05-01.patch` | aprovada |
| SITE-VS05-02 | S05 | comissao | terceiro palestrante repete o primeiro nome | S05 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS05-02.patch` | aprovada |
| SITE-VS05-03 | S05 | valor_errado | nome do terceiro palestrante vazio | S05 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS05-03.patch` | aprovada |
| SITE-VS05-04 | S05 | ordem_ou_tempo_errado | palestrantes renderizados com atraso | S05 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS05-04.patch` | aprovada |
| SITE-VS05-05 | S05 | afordancia_errada | terceiro palestrante em template nao exibido | S05 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS05-05.patch` | aprovada |
| SITE-VS06-01 | S06 | omissao | confirmacao e lista de inscricoes ocultas | S06 FAIL; demais FAIL/PASS | S08 | `contrato/variantes/site/SITE-VS06-01.patch` | aprovada |
| SITE-VS06-02 | S06 | comissao | inscricao valida recusada por condicao extra | S06 FAIL; demais FAIL/NAO_OBSERVADO/PASS | S08, S09 | `contrato/variantes/site/SITE-VS06-02.patch` | aprovada |
| SITE-VS06-03 | S06 | valor_errado | regex de e-mail exige maiuscula | S06 FAIL; demais FAIL/NAO_OBSERVADO/PASS | S07, S08, S09 | `contrato/variantes/site/SITE-VS06-03.patch` | aprovada |
| SITE-VS06-04 | S06 | ordem_ou_tempo_errado | confirmacao exibida com atraso | S06 FAIL; demais FAIL/PASS | S08 | `contrato/variantes/site/SITE-VS06-04.patch` | aprovada |
| SITE-VS06-05 | S06 | afordancia_errada | botao de envio nao submete o formulario | S06 FAIL; demais FAIL/PASS | S07, S08, S09 | `contrato/variantes/site/SITE-VS06-05.patch` | aprovada |
| SITE-VS07-01 | S07 | omissao | validacao de nome curto removida | S07 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS07-01.patch` | aprovada |
| SITE-VS07-02 | S07 | comissao | mensagem generica sem o campo | S07 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS07-02.patch` | aprovada |
| SITE-VS07-03 | S07 | valor_errado | mensagem de e-mail fala em nome | S07 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS07-03.patch` | aprovada |
| SITE-VS07-04 | S07 | ordem_ou_tempo_errado | mensagem de erro exibida com atraso | S07 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS07-04.patch` | aprovada |
| SITE-VS07-05 | S07 | afordancia_errada | elemento de erro permanece oculto | S07 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS07-05.patch` | aprovada |
| SITE-VS08-01 | S08 | omissao | inscricao nao e gravada | S08 FAIL; demais NAO_OBSERVADO/PASS | S09 | `contrato/variantes/site/SITE-VS08-01.patch` | aprovada |
| SITE-VS08-02 | S08 | comissao | inscricao gravada em sessionStorage | S08 FAIL; demais NAO_OBSERVADO/PASS | S09 | `contrato/variantes/site/SITE-VS08-02.patch` | aprovada |
| SITE-VS08-03 | S08 | valor_errado | e-mail alterado no armazenamento | S08 FAIL; demais NAO_OBSERVADO/PASS | S09 | `contrato/variantes/site/SITE-VS08-03.patch` | aprovada |
| SITE-VS08-04 | S08 | ordem_ou_tempo_errado | gravacao com atraso maior que a recarga | S08 FAIL; demais NAO_OBSERVADO/PASS | S09 | `contrato/variantes/site/SITE-VS08-04.patch` | aprovada |
| SITE-VS08-05 | S08 | persistencia_ou_estado_errado | armazenamento apagado ao iniciar | S08 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS08-05.patch` | aprovada |
| SITE-VS09-01 | S09 | omissao | checagem de duplicata removida | S09 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS09-01.patch` | aprovada |
| SITE-VS09-02 | S09 | comissao | duplicata compara palestra diferente | S09 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS09-02.patch` | aprovada |
| SITE-VS09-03 | S09 | valor_errado | duplicata compara e-mail diferente | S09 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS09-03.patch` | aprovada |
| SITE-VS09-04 | S09 | ordem_ou_tempo_errado | duplicata inclui instante exato | S09 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS09-04.patch` | aprovada |
| SITE-VS09-05 | S09 | persistencia_ou_estado_errado | duplicata consulta sessionStorage | S09 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS09-05.patch` | aprovada |
| SITE-VS10-01 | S10 | omissao | box-sizing removido | S10 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS10-01.patch` | aprovada |
| SITE-VS10-02 | S10 | comissao | grade fixa em duas colunas de 230 px | S10 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS10-02.patch` | aprovada |
| SITE-VS10-03 | S10 | valor_errado | cartoes com largura minima de 1200 px | S10 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS10-03.patch` | aprovada |
| SITE-VS10-04 | S10 | ordem_ou_tempo_errado | cartao deslocado e sobreposto em 360 px | S10 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS10-04.patch` | aprovada |
| SITE-VS10-05 | S10 | afordancia_errada | links do menu ocultos em 360 px | S10 FAIL; demais PASS | nenhum | `contrato/variantes/site/SITE-VS10-05.patch` | aprovada |
<!-- TABELA-VARIANTES:SITE:FIM -->

<!-- TABELA-MUTANTES:SITE:INICIO -->
| ID | Critério | Operador | Alteração | Vetor esperado | Acoplamento | Fixture | Status |
|---|---|---|---|---|---|---|---|
| SITE-MS01-01 | S01 | negar_condicao | condicao de existencia invertida no build | S01 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS01-01.patch` | aprovada |
| SITE-MS01-02 | S01 | trocar_limite | limite de tamanho invertido no build | S01 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS01-02.patch` | aprovada |
| SITE-MS01-03 | S01 | alterar_constante | nome do arquivo obrigatorio alterado | S01 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS01-03.patch` | aprovada |
| SITE-MS02-01 | S02 | negar_condicao | header trocado por div | S02 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS02-01.patch` | aprovada |
| SITE-MS02-02 | S02 | remover_chamada | um link do menu removido | S02 FAIL; demais FAIL/PASS | S10 | `contrato/mutantes/site/SITE-MS02-02.patch` | aprovada |
| SITE-MS02-03 | S02 | alterar_constante | destino do link alterado | S02 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS02-03.patch` | aprovada |
| SITE-MS03-01 | S03 | negar_condicao | lista limita a cinco palestras | S03 FAIL; demais FAIL/PASS | S10 | `contrato/mutantes/site/SITE-MS03-01.patch` | aprovada |
| SITE-MS03-02 | S03 | trocar_ramo | trilha do cartao marcada como oculta | S03 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS03-02.patch` | aprovada |
| SITE-MS03-03 | S03 | alterar_constante | terceira trilha removida da lista | S03 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS03-03.patch` | aprovada |
| SITE-MS04-01 | S04 | remover_chamada | renderizacao removida do callback do filtro | S04 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS04-01.patch` | aprovada |
| SITE-MS04-02 | S04 | alterar_constante | filtro compara titulo em vez de trilha | S04 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS04-02.patch` | aprovada |
| SITE-MS04-03 | S04 | trocar_ramo | renderizacao ignora a trilha | S04 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS04-03.patch` | aprovada |
| SITE-MS05-01 | S05 | remover_chamada | renderizacao dos palestrantes removida | S05 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS05-01.patch` | aprovada |
| SITE-MS05-02 | S05 | negar_condicao | lista limitada aos dois primeiros | S05 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS05-02.patch` | aprovada |
| SITE-MS05-03 | S05 | alterar_constante | nome do terceiro repetido | S05 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS05-03.patch` | aprovada |
| SITE-MS06-01 | S06 | negar_condicao | submissao valida sempre recusada | S06 FAIL; demais FAIL/NAO_OBSERVADO/PASS | S08, S09 | `contrato/mutantes/site/SITE-MS06-01.patch` | aprovada |
| SITE-MS06-02 | S06 | alterar_constante | condicao adicional recusa a primeira palestra | S06 FAIL; demais FAIL/NAO_OBSERVADO/PASS | S08, S09 | `contrato/mutantes/site/SITE-MS06-02.patch` | aprovada |
| SITE-MS06-03 | S06 | trocar_limite | limite de nome aceita qualquer tamanho | S06 FAIL; demais FAIL/NAO_OBSERVADO/PASS | S07, S08, S09 | `contrato/mutantes/site/SITE-MS06-03.patch` | aprovada |
| SITE-MS07-01 | S07 | negar_condicao | palestra vazia aceita | S07 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS07-01.patch` | aprovada |
| SITE-MS07-02 | S07 | alterar_constante | limite de nome reduzido a um | S07 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS07-02.patch` | aprovada |
| SITE-MS07-03 | S07 | trocar_ramo | mensagens de e-mail e palestra trocadas | S07 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS07-03.patch` | aprovada |
| SITE-MS08-01 | S08 | remover_chamada | gravacao removida | S08 FAIL; demais NAO_OBSERVADO/PASS | S09 | `contrato/mutantes/site/SITE-MS08-01.patch` | aprovada |
| SITE-MS08-02 | S08 | negar_condicao | gravacao bloqueada quando a lista existe | S08 FAIL; demais NAO_OBSERVADO/PASS | S09 | `contrato/mutantes/site/SITE-MS08-02.patch` | aprovada |
| SITE-MS08-03 | S08 | alterar_constante | e-mail gravado vazio | S08 FAIL; demais NAO_OBSERVADO/PASS | S09 | `contrato/mutantes/site/SITE-MS08-03.patch` | aprovada |
| SITE-MS09-01 | S09 | remover_chamada | retorno da duplicata removido | S09 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS09-01.patch` | aprovada |
| SITE-MS09-02 | S09 | alterar_constante | comparacao de e-mail em maiusculas | S09 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS09-02.patch` | aprovada |
| SITE-MS09-03 | S09 | alterar_constante | comparacao de palestra alterada | S09 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS09-03.patch` | aprovada |
| SITE-MS10-01 | S10 | alterar_constante | grade fixa em seis colunas | S10 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS10-01.patch` | aprovada |
| SITE-MS10-02 | S10 | trocar_ramo | minmax substituido por largura fixa | S10 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS10-02.patch` | aprovada |
| SITE-MS10-03 | S10 | alterar_constante | largura minima do corpo fixada em 900 px | S10 FAIL; demais PASS | nenhum | `contrato/mutantes/site/SITE-MS10-03.patch` | aprovada |
<!-- TABELA-MUTANTES:SITE:FIM -->

<!-- TABELA-ESPECIAIS:SITE:INICIO -->
| ID | Classe | Critério | Resultado esperado | Fixture | Status |
|---|---|---|---|---|---|
| SITE-ER-01 | erro_avaliador | - | 10 ERRO_AVALIADOR | alvo inexistente | aprovada |
| SITE-ER-02 | erro_avaliador | - | 10 ERRO_AVALIADOR | timeout 1 ms | aprovada |
| SITE-IP-01 | implementacao_parcial | - | vetor misto ; demais FAIL/NAO_OBSERVADO/PASS | `contrato/variantes/site/SITE-IP-01.patch` | aprovada |
| SITE-NO-01 | nao_observacao | S09 | S09 NAO_OBSERVADO; demais FAIL/PASS | `contrato/variantes/site/SITE-NO-01.patch` | aprovada |
| SITE-NO-02 | nao_observacao | S09 | S09 NAO_OBSERVADO; demais FAIL/PASS | `contrato/variantes/site/SITE-NO-02.patch` | aprovada |
<!-- TABELA-ESPECIAIS:SITE:FIM -->
