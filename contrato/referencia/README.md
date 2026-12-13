# Fixture de referência: contrato

Esta pasta descreve o que a fixture de referência deve conter e qual resultado o
avaliador tem de produzir. A referência executável desta entrega fica em
`contrato/referencia/site`, com `README.md` e `auditoria.json`. O registro de
auditoria traz versão, hash da árvore, vetor de dez estados e caminho da
evidência. O exemplo ao final é sintético e serve apenas para conferir o
formato.

Os cenários 2 (jogo) e 3 (aplicação) foram arquivados fora do repositório e
ficam como trabalho futuro. Não há referência executável desses cenários nesta
entrega.

## O que a fixture deve conter

Uma fixture de referência é um snapshot completo do starter **com a solução
correta**, congelado, sem depender de rede externa e sem acesso a estado interno:

- o mesmo starter congelado do cenário, com a solução que satisfaz os dez
  critérios do protocolo;
- os arquivos necessários para build e execução locais, com versões fixas;
- nenhum ajuste específico para o avaliador (sem `data-testid` plantado, sem
  rota interna, sem bypass de interface);
- o resultado esperado declarado ao lado, sem nota digitada à mão.

## Resultado esperado

| item | esperado |
|---|---|
| critérios `PASS` | 10 de 10 |
| `criterios_aprovados` | `S01;S02;S03;S04;S05;S06;S07;S08;S09;S10` |
| `NAO_OBSERVADO` | 0 |
| `ERRO_AVALIADOR` | 0 |
| `build` derivado | `aprovado` |
| código de saída do avaliador | 0 |
| determinismo | duas execuções do mesmo snapshot com os mesmos estados |

Critério de aceite do gate mínimo (plano §7.4): **10/10 com zero não
observados**. Se a interface não permitir observar algum critério na referência,
o resultado não é `10/10`: a fixture está incompleta ou o avaliador está frágil.
Nenhum critério pode ser aprovado por inferência, por leitura de código-fonte ou
por estado interno.

## Checklist de aceitação

- [ ] É o starter congelado, com a solução, e builda a partir de cópia limpa.
- [ ] Os dez critérios do cenário estão presentes, sem repetição.
- [ ] Todos os dez recebem `PASS`, com `evidencia` e `observado_em` preenchidos.
- [ ] `NAO_OBSERVADO` e `ERRO_AVALIADOR` não aparecem.
- [ ] O processo termina com código 0.
- [ ] Duas execuções produzem os mesmos estados.
- [ ] O snapshot e o `test-results` são preservados; nenhum resultado anterior
      é sobrescrito.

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
      "estado": "PASS",
      "evidencia": "exemplo sintético: build com código 0 e página sem erro bloqueante",
      "observado_em": "2026-11-21T12:00:00Z"
    },
    {
      "id": "S02",
      "estado": "PASS",
      "evidencia": "exemplo sintético: menu e teclado navegam entre as seções",
      "observado_em": "2026-11-21T12:00:01Z"
    },
    {
      "id": "S03",
      "estado": "PASS",
      "evidencia": "exemplo sintético: seis palestras visíveis com trilha reconhecível",
      "observado_em": "2026-11-21T12:00:02Z"
    }
  ]
}
```

O exemplo é um recorte com três critérios e **não** satisfaz o contrato (que
exige dez); não copie para `runs/` nem para uma fixture. A fixture sintética
validada pela suíte é `testes/fixtures/sintetica/`.
