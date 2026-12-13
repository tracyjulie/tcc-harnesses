# Estados e regras de observação

Contrato compartilhado pelos três avaliadores. Todo critério recebe **um** dos
quatro estados abaixo. Não existe nota parcial, peso nem estado intermediário.

| estado | significado | conta como | `observado_em` | código de saída |
|---|---|---|---|---|
| `PASS` | o comportamento foi observado pela interface e está satisfeito | aprovado | instante UTC da observação | 0 |
| `FAIL` | o comportamento foi observado pela interface e foi violado | reprovado | instante UTC da observação | 0 |
| `NAO_OBSERVADO` | a interface não permite observar o comportamento | fora do numerador e contado à parte | `null` | 0 |
| `ERRO_AVALIADOR` | exceção, timeout ou falha do instrumento durante a avaliação | indeterminado; a rodada não vira nota | `null` | **diferente de zero** |

## Regras

1. **Observação pela interface.** `PASS` e `FAIL` exigem evidência observável:
   DOM, canvas, armazenamento ou requisição HTTP, conforme o cenário. Estado
   interno do artefato não é observável e não pode fundamentar nota.
2. **Evidência obrigatória.** Todo critério traz `evidencia` com a prova ou com
   o motivo da não observação. Evidência vazia é defeito do avaliador, não
   justificativa para `FAIL`.
3. **`NAO_OBSERVADO` ≠ 0.** Não observado não é reprovado, não é zero e não é
   aprovado. É contado em `criterios_nao_observados` e declarado na taxa de não
   observados da fixture de referência. Um comportamento que o avaliador não
   consegue ver não pode ser debitado ao artefato.
4. **`ERRO_AVALIADOR` ≠ `FAIL`.** Exceção, timeout, crash do navegador ou falha
   de infraestrutura do avaliador produzem `ERRO_AVALIADOR`, nunca `FAIL` nem
   `0`. O processo do avaliador termina com código de saída diferente de zero e
   a rodada fica marcada como indeterminada; ela não entra como nota do
   artefato e não é convertida em zero por agregação.
5. **Nenhum estado é convertido em outro na consolidação.** A consolidação lê o
   estado gravado e grava:
   - `PASS` → o `id` entra em `criterios_aprovados`;
   - `FAIL` → não entra, permanece reprovado;
   - `NAO_OBSERVADO` → soma em `criterios_nao_observados`, fora do numerador;
   - `ERRO_AVALIADOR` → não entra como aprovado e nunca é gravado como `FAIL`
     ou `0`.
   `criterios_aprovados` é a lista ordenada dos ids `PASS` separados por `;`
   - vazia se nenhum, `null` só sem avaliação -, derivada exclusivamente dos
   estados; `NAO_OBSERVADO` e `ERRO_AVALIADOR` não entram como aprovados e a
   contagem é obtida por `split`, não por um segundo campo.
   A consolidação não recalcula estado, não reinterpreta evidência e não
   preenche zero quando falta `test-results`: rodada sem `test-results` é
   recusada e não gera linha.
6. **Dez critérios por rodada.** `test-results` traz exatamente os dez critérios
   do cenário, com `id` do protocolo (`S01`-`S10`, `J01`-`J10`, `A01`-`A10`),
   sem repetição e sem ausência. Critério faltante é defeito de contrato.
7. **Uma execução, um resultado.** O avaliador roda sobre o snapshot congelado,
   depois da coleta, sem alterar `summary`, snapshot ou eventos. Corrigir o
   avaliador exige `evaluator_version` nova, reavaliação e delta declarado; o
   resultado anterior é preservado.
8. **Determinismo.** Duas execuções do mesmo snapshot, com a mesma versão de
   avaliador e de régua, produzem o mesmo conjunto de estados. Divergência é
   falha do instrumento e exige investigação, não média entre execuções.
9. **Runtime do avaliador.** Erro de sintaxe, exceção não tratada ou ausência de
   `RESULTS_DIR` encerram com código diferente de zero. Não existe caminho em
   que falha do instrumento termine com saída 0.

## Cópia local por cenário

O contrato é a especificação comum aos três avaliadores. Cada cenário mantém
cópia local de `avaliacao/<cenario>/lib/estados.mjs` e de
`avaliacao/<cenario>/lib/navegador.mjs`. Nenhum avaliador importa
`avaliacao/shared`, código executável de `contrato/` ou código de outro
cenário. A equivalência das cópias é provada por
`node --test lib/estados.test.mjs`, executado com o diretório de trabalho em
`avaliacao/<cenario>`, e esse teste está ligado à suíte oficial em `testes/`.

## Fixtures de validação

| fixture | esperado | exigências |
|---|---|---|
| referência | **10/10 aprovados** | dez `PASS`, zero `NAO_OBSERVADO`, zero `ERRO_AVALIADOR`, código de saída 0 |
| negativa | **0/10 aprovados** | zero `PASS`, alvo de dez `FAIL`; nenhum `ERRO_AVALIADOR`; `NAO_OBSERVADO` só se a interface realmente impedir a observação, declarado e justificado |

As fixtures executáveis de cada cenário ficam em `contrato/referencia/<cenario>`,
`contrato/negativa/<cenario>`, `contrato/variantes/<cenario>` e
`contrato/mutantes/<cenario>`, com a matriz em
`contrato/validacao/<cenario>.json`. A matriz e as fixtures já foram validadas
na versão registrada em `contrato/validacao/<cenario>.json` e não fazem parte da
coleta 1. Aqui ficam o contrato e os exemplos sintéticos pequenos declarados em
`contrato/referencia/README.md` e `contrato/negativa/README.md`.

## Forma do arquivo

`contrato/esquema.json` valida `test-results`:

```json
{
  "run_id": "SITE-OPENCODE-GPT-6-LUNA-P2-R1",
  "evaluator_version": "1.0.4",
  "rubric_version": "1.1",
  "criterios": [
    {
      "id": "S01",
      "estado": "PASS",
      "evidencia": "build concluiu com código 0 e a página abriu sem erro no console",
      "observado_em": "2026-11-21T12:00:00Z"
    }
  ]
}
```

O `summary` de 20 campos é validado por `$defs.summary` no mesmo arquivo. Os
dois lados usam o mesmo `run_id`; divergência recusa a consolidação.

A versão vigente de cada avaliador está em `avaliacao/<cenario>/VERSAO.md`:
1.0.5 no site, 1.2.6 no jogo e 1.3.0 na aplicação. As matrizes vigentes são
1.7.0 no site, 1.5.8 no jogo e 1.2.0 na aplicação; a régua do site e a do jogo é
1.1 e a da aplicação é 1.0.

## Validação deste contrato

A validação é feita em `consolidar/consolidar.py` e exercitada por
`testes/test_contrato_coleta.py`, cobrindo o subconjunto de JSON Schema usado:
`type`, `enum`, `required`, `properties`, `additionalProperties`, `items`,
`minItems`, `maxItems`, `pattern`, `minimum`, `maximum` e `$ref` para `$defs`.
Estado fora do enum é recusado antes de qualquer escrita de CSV.
