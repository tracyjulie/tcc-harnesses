# Legado das variantes do site

Estas pastas são sondas da etapa anterior, movidas de
`contrato/variantes/site/` no commit `b4b3985`, sem alteração de conteúdo. Elas
não entram em `contrato/validacao/site.json`, não contam para sensibilidade,
especificidade, concordância exata, determinismo ou cobertura. A matriz e as
fixtures já foram validadas na versão registrada em `contrato/validacao/site.json`
e não fazem parte da coleta 1. O README principal de `contrato/variantes/site`
descreve o defeito de cada pasta.

| Pasta | Critério alvo | Esperado | SHA256 da árvore |
|---|---|---|---|
| `s03` | S03 | `S03=FAIL`, demais `PASS` | `640a1b0bd77269ae6695985fa65b58cf1a5145a8c317140daf0874ee827a2999` |
| `s04` | S04 | `S04=FAIL`, demais `PASS` | `8ef05ec4fc2b8001ce4fdd8ab3d6137ba6a3c5624e996c7e24b6c8cd6ca46b6b` |
| `s05` | S05 | `S05=FAIL`, demais `PASS` | `8955b43714296f9db85bfe293e74f3a6558654ffe29daac7bd95ff9f87035bd5` |
| `s06s08` | S06, S08 | `S06=FAIL`, `S08=FAIL`, demais `PASS` | `fb673cd9c7956857acd83caddd0bfd0fa8d07f09b2a906c3de23cdfa7bdcadc9` |
| `s09` | S09 | `S09=FAIL`, demais `PASS` | `27da23f1796370008b66f6b63cc35eb798dcc6d3aaad5a596215866467b59e9d` |

O hash segue a mesma regra usada na validação, com caminhos ordenados
e SHA256 por arquivo, excluindo `node_modules`, `dist`, `.git`, `coverage`,
`playwright-report`, `README.md` e `auditoria.json`.
