# Validação dos avaliadores

Esta pasta guarda a matriz executável do avaliador do site:

| Arquivo | Conteúdo |
|---|---|
| `site.json` | matriz executável, com cabeçalho, entradas declaradas e campos de execução de cada fixture |

A matriz `site.json` está na versão 1.7.0, com avaliador 1.0.5 e régua 1.1.
Declara 89 entradas e tem 87 aprovadas, com 2 entradas de legado. A composição
aprovada é 1 referência, 1 negativa, 50 variantes semânticas, 30 mutantes de
código, 2 casos de não observação, 2 casos de erro do avaliador e 1
implementação parcial.

Os cenários 2 (jogo) e 3 (aplicação) foram arquivados fora do repositório e
ficam como trabalho futuro. Não há matriz de jogo ou aplicação nesta entrega.

O gate `vref` compara a referência auditada com o vetor de dez estados e aceita o
hash da fixture e o hash da árvore como dado técnico. O gate `v1` cobre a
referência, a negativa, uma variante por critério e o determinismo em duas
execuções. O gate `v2` cobre a matriz completa, com cinco variantes e três
mutantes por critério.

A sequência de portões vai de V-REF a V4: V-REF valida a referência antes do
contrato, V0 valida o contrato, V1 é o mínimo antes da coleta, V2 é a matriz
completa, V3 é o corpus real e V4 é a regressão depois de qualquer correção. O
cenário não abre sem V-REF e V1 e não fecha sem V2, V3 e V4.

Os READMEs de `contrato/referencia/`, `contrato/negativa/`,
`contrato/variantes/` e `contrato/mutantes/` descrevem as fixtures.
