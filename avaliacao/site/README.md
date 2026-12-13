# Avaliador do site

Avalia S01-S10 pela interface de um snapshot congelado. Sobe o alvo em um
servidor local efêmero, abre Chromium headless e grava `test-results` no
esquema de `contrato/esquema.json`.

```bash
npm ci
node rodar.mjs --alvo ../../contrato/referencia/site --saida /tmp/ref.json
```

Opções: `--alvo` (diretório do site), `--saida` (arquivo JSON),
`--sem-instalar` (pula o preparo), `--run-id` (opcional; derivado do caminho) e
`--timeout` (ms por critério, padrão 30000).

## Preparo do alvo

Quando o alvo tem `package.json` com script `build`, o avaliador **copia o alvo
para um diretório temporário** (nunca escreve no snapshot), roda
`npm ci --no-audit --no-fund` e `npm run build` na cópia e serve `dist/` se ele
existir, senão a raiz da cópia. Sem script de build, o alvo é servido como
estático.

- Falha de `npm ci` ou do build vira `S01=FAIL`, com o código de saída e as
  últimas linhas do stderr na evidência. O avaliador continua servindo a cópia
  para que os demais critérios possam ser observados.
- `--sem-instalar` não copia, não instala e não builda; serve `dist/` quando já
  existe, senão a raiz. Use apenas em alvos estáticos ou já compilados.
- O registro `preparo` (`instalou`, `buildou`, `comando`, `versao_npm`) sai no
  JSON do stdout e em `<saida>.preparo.json`. Ele não entra no `test-results`
  porque o esquema do contrato não admite campo adicional.

## Rede e observação

O navegador só acessa `127.0.0.1`; qualquer outra requisição é abortada. A única
rede permitida no processo é o `npm ci` do próprio alvo (registro npm), para
instalar as dependências declaradas no snapshot. Não há chamada a API de modelo
nem a qualquer serviço externo durante a avaliação.

A observação é DOM, resposta HTTP inicial e `localStorage` somente nos critérios
que exigem persistência (S08 e S09). `PASS`/`FAIL` exigem evidência observável;
`NAO_OBSERVADO` não vira zero; exceção, timeout ou falha do navegador produz
`ERRO_AVALIADOR` com saída diferente de zero.

## Versão e validação

- `evaluator_version` 1.0.5 e `rubric_version` 1.1, em `avaliacao/site/VERSAO.md`.
- Matriz `contrato/validacao/site.json` na versão 1.7.0, com 89 entradas declaradas e 87 aprovadas.
- V-REF, V0, V1, V2 e V4 verdes; a V4 do avaliador 1.0.5 foi aprovada em 2026-11-28T10:10:08Z com concordância 0,9778 (264/270) com a auditoria cega.
- Portão mínimo APTO, registrado em `protocolo/evidencias/gates/site.json`, com referência 10/10, negativa 0/10, uma variante por critério e determinismo 1,0.
- V3 executado com limitação sobre as 27 rodadas do piloto da etapa 1; a auditoria cega de 27 rodadas foi concluída em 28/11/2026 (duas leituras com 256/270 concordantes, 14 células de desempate e reauditoria S07 com 7 mudanças).

## Lint

ESLint 10.15.0, fixado em `package.json` e `package-lock.json`, com
`eslint.config.mjs` flat, `sourceType: module` e regras recomendadas. O comando
verifica `rodar.mjs` e `lib/`, fora das fixtures e de `node_modules`:

```bash
npm ci
npm run lint
```

Lint é gate de desenvolvimento do avaliador e não entra nas métricas A e B.
