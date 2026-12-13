# Cobertura dos módulos mantidos

A suíte de coleta cobre apenas captura real da coleta e da avaliação. A porta
única é `testes/rodar_coleta.sh`, executada no host Linux.

| Módulo | O que verifica |
|---|---|
| `test_adapters` | adaptadores dos três harnesses |
| `test_coleta` | dry-run, recusas, pré-voo e rodada completa |
| `test_contrato_coleta` | contrato e esquema dos artefatos da rodada |
| `test_fila` | fila e ordem das ondas |
| `test_autorizacao` | autorização expressa e teto |
| `test_orcamento` | livro de orçamento e saldo |
| `test_execucao` | argv e imagem do harness |
| `test_eventos` | eventos da rodada |
| `test_custo` | custo oficial por `gen_id` capturado pelo hook do 9router |
| `test_segredos` | segredo fora dos artefatos |
| `test_auditar_coleta` | auditoria da coleta e corpus sintético |
| `test_avaliador_site` | avaliador do site sobre snapshot |
| `test_congelados` | manifesto de hashes congelados, incluindo Dockerfile, rede, roteador e hook |
| `test_estados_locais` | cópias locais de estado |

## Evidência no host

- Log: `runs/_testes/<UTC>/suite.log`.
- Log do `unittest`: `runs/_testes/<UTC>/unittest.log`.
- Auditoria sintética: `runs/_testes/<UTC>/auditoria-sintetica.json`.
