# Fixture sintética: declaração

Esta pasta **não é dado do estudo** e não foi coletada. É uma fixture sintética,
criada à mão para testar o contrato e a consolidação.

- cenário: `site`
- rodadas: 2
  - `SITE-OPENCODE-GPT-6-LUNA-P2-R1`: 8 `PASS`, 1 `FAIL`, 1 `NAO_OBSERVADO`
    (`criterios_aprovados`: `S01;S02;S03;S04;S06;S07;S08;S10`)
  - `SITE-CODEX-CLAUDE-HAIKU-5-5-P2-R2`: 9 `PASS`, 1 `FAIL`, 0 `NAO_OBSERVADO`
    (`criterios_aprovados`: `S01;S02;S03;S04;S05;S06;S07;S09;S10`)
- `evaluator_version`: `1.0.0-sintetica`
- `rubric_version`: `1.0`

Cada rodada tem `summary.json` (20 campos, com `null` nos derivados) e
`test-results.json` (dez critérios `S01`-`S10`). O resultado esperado após a
consolidação: CSV com 20 colunas e 2 linhas, `criterios_aprovados` 8 e 9,
`criterios_nao_observados` 1 e 0, `build` `aprovado` nas duas.

Nenhum valor desta fixture pode ser citado como resultado do TCC.
