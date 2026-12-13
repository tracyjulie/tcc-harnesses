# Controle negativo - contrato

Esta pasta descreve **o que o controle negativo deve conter** e **qual resultado
o avaliador tem de produzir**. A fixture executável desta entrega fica em
`contrato/negativa/site`. O exemplo ao final é sintético e serve só para
conferir o formato.

Os cenários 2 (jogo) e 3 (aplicação) foram arquivados fora do repositório e
ficam como trabalho futuro. Não há controle negativo desses cenários nesta
entrega.

## O que o controle negativo deve conter

Um snapshot derivado da referência com **defeitos deliberados e observáveis**
em todos os critérios que se pretende testar, sem depender de rede externa:

- parte do mesmo starter congelado e é construído para que a interface continue
  observável, sempre que possível;
- cada defeito é injetado no artefato, não no avaliador, e tem resultado
  esperado declarado antes da execução;
- não usa `data-testid` plantado, rota interna, estado interno nem bypass de
  interface;
- não compartilha solução com a referência: é um artefato distinto e congelado.

O controle negativo existe para provar que o avaliador **distingue** um artefato
bom de um ruim. Se o avaliador aprova o controle negativo, o gate está vermelho.

## Resultado esperado

| item | esperado |
|---|---|
| critérios `PASS` | 0 de 10 |
| `criterios_aprovados` | vazia (`""`) |
| `FAIL` | alvo de 10 de 10 |
| `ERRO_AVALIADOR` | 0 |
| `build` derivado | `reprovado`, quando o defeito observável é o build |
| código de saída do avaliador | 0 (o avaliador funcionou; o artefato é que falhou) |

**0/10 significa zero aprovados entre dez.** O alvo é `FAIL` nos dez critérios,
observados pela interface. `NAO_OBSERVADO` não é substituto de `FAIL`: só é
aceitável quando a interface realmente impede a observação, e nesse caso precisa
ser justificado e declarado na taxa de não observados. `ERRO_AVALIADOR` é falha
do instrumento, não do artefato, e nunca conta como reprovação do controle.

Atenção ao critério de build: se o controle negativo não builda, o critério 01
fica `FAIL`, mas os demais podem ficar `NAO_OBSERVADO` por falta de página. Nesse
caso o resultado é 0 aprovados com não observados declarados, e não um falso
`FAIL` nos outros nove. A fixture real deve buscar o desenho que permita observar
o máximo de critérios; o que não for observável é declarado, não inventado.

## Checklist de aceitação

- [ ] Deriva da referência com defeitos deliberados, documentados um a um.
- [ ] Cada defeito tem critério e resultado esperado declarados antes da corrida.
- [ ] Os dez critérios estão presentes, sem repetição.
- [ ] Zero `PASS`; `FAIL` onde o comportamento é observável.
- [ ] `ERRO_AVALIADOR` ausente; `NAO_OBSERVADO`, se houver, justificado.
- [ ] O processo termina com código 0 (o instrumento não falhou).
- [ ] O resultado é preservado e não sobrescreve a referência.

## Exemplo sintético (não executável)

Recorte de `test-results` **inventado para ilustrar o formato**. Não é fixture
de cenário, não foi executado e não entra em gate. O recorte mostra só três
critérios; um arquivo real tem exatamente dez.

```json
{
  "run_id": "SITE-EXEMPLO-SINTETICO-P1-R1",
  "evaluator_version": "0.0.0-sintetica",
  "rubric_version": "1.0",
  "criterios": [
    {
      "id": "S01",
      "estado": "FAIL",
      "evidencia": "exemplo sintético: build falhou e a página não abriu",
      "observado_em": "2026-11-21T12:00:00Z"
    },
    {
      "id": "S02",
      "estado": "NAO_OBSERVADO",
      "evidencia": "exemplo sintético: sem página, não há como observar a navegação",
      "observado_em": null
    },
    {
      "id": "S03",
      "estado": "FAIL",
      "evidencia": "exemplo sintético: a lista de palestras não foi renderizada",
      "observado_em": "2026-11-21T12:00:02Z"
    }
  ]
}
```

O exemplo é um recorte com três critérios e **não** satisfaz o contrato (que
exige dez); não copie para `runs/` nem para uma fixture. O controle negativo
real desta entrega é `contrato/negativa/site` e é validado pelo gate mínimo do
cenário 1.
