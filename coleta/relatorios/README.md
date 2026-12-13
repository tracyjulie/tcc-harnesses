# Relatórios de coleta

Saída de `coleta/relatorio.py`. Um arquivo por cenário fechado:
`RELATORIO-COLETA-<CENARIO>.md`, gerado a partir do JSON de auditoria. O relatório
de um cenário fechado cobre 81 de 81 rodadas.

O relatório sintético de ensaio geral deve ser gravado fora desta pasta, em
`runs/_testes/<UTC>/`, com o título `Relatório de coleta sintética: <cenário>`
e a linha `Dados sintéticos, não usados na análise`.

Nenhum número do relatório é digitado à mão. A evidência completa é o JSON de
auditoria em `coleta/relatorios/auditoria-<cenario>.json`.
