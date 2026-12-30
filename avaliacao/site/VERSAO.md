# Versao do avaliador do site

## 1.0.5

- S07 passa a testar tambem nome de dois caracteres (`Al`), alem do nome de um
  caractere (`A`). A reauditoria cega v2 mostrou que formularios com controle
  proprio de palestra aceitam `Al` em algumas rodadas; o caso de dois
  caracteres recomeca de uma pagina limpa para nao depender de mensagem
  residual.
- A exigencia de controle proprio de palestra/atividade/sessao, a rejeicao de
  e-mail invalido e de palestra vazia e a exigencia de mensagem visivel
  especifica do campo continuam inalteradas.
- Regua 1.1 e matriz 1.7.0 inalteradas; `rubric_version` continua `1.1`.
- V2 e corpus real da 1.0.5 executados; V4 executada em 2026-11-28T10:10:08Z, aprovada com concordância 0,9778 (264/270) com a auditoria cega e todos os critérios em ou acima de 0,90.

## 1.0.4

- S03 aceita seis ou mais palestras visiveis, em vez de exigir exatamente seis.
- S03 mantem o filtro como fonte das trilhas quando ele oferece duas ou mais
  trilhas.
- Quando o filtro oferece menos de duas trilhas, S03 deriva os rotulos dos
  proprios cartoes visiveis: texto com prefixo de trilha, selo, classe,
  atributo ou cor com legenda. A derivacao varre todas as abas de dia e nao
  reprova o cartao apenas porque o filtro esta incompleto.
- Cada cartao visivel continua precisando de ao menos uma trilha reconhecivel.
  Cartao sem sinal visivel de trilha continua reprovando, mesmo que tenha
  atributo de trilha.
- Uniao de cartoes entre abas e dias preservada. Regua 1.1: S03 passa a
  exigir ao menos seis palestras, e `rubric_version` passa a `1.1`.
- Matriz 1.7.0 e texto da regua atualizados; `SITE-VS03-04` passa a legado e
  entra `SITE-VS03-06`.

## 1.0.3

- S01 deixa de exigir `main section`: mede build, abertura, titulo, conteudo
  visivel minimo e ausencia de erro bloqueante. A semantica continua no S02.
- S02 deixa de exigir `<main>`. O site precisa funcionar e navegar; conta
  `main section` quando existe main e `section` quando nao existe, mantendo
  header, nav, tres secoes, tres titulos, tres links, teclado e destino visivel.
- S03 exige exatamente seis palestras, conta apenas cartoes visiveis de primeiro
  nivel e aceita a trilha por texto, selo, icone, sigla, classe ou cor com
  legenda visivel. Doze ou dezoito atividades reprovam.
- S04 conta apenas cartoes visiveis, calcula o subconjunto esperado a partir da
  trilha e ignora subitens aninhados, cabecalhos de grupo e controles que nao
  sao filtro de programacao.
- S06 distingue confirmacao positiva de mensagem de erro e preenche todos os
  campos obrigatorios descobertos no formulario, inclusive selects, radios,
  checkboxes, consentimento, perfil, area, dia, telefone e instituicao.
- S07 exige um controle de palestra ou atividade e so aceita mensagem que se
  refira a palestra, rejeitando mensagem de area, perfil ou dia.
- S08 verifica persistencia visivel e em localStorage, sessionStorage e
  IndexedDB, e falha quando a confirmacao anterior era apenas mensagem de erro.
- S10 mede apenas layout em 360, 768 e 1440 px: overflow, menu, formulario e
  sobreposicao real de conteudo, sem exigir numero de secoes ou de cartoes.
- Regua 1.0 inalterada. `rubric_version` continua `1.0`.
- Matriz 1.6.0: `SITE-VS01-05` (sem `main`) passa a legado, porque o defeito
  pertence ao S02; entra `SITE-VS01-06` (conteudo visivel abaixo do limite) com
  vetor todos FAIL. Sao 88 entradas declaradas e 87 aprovadas.
- Verificacao de integracao em 10 snapshots antigos contra as duas leituras
  cegas: 100 de 100 estados iguais (1,00), com os dez criterios em 1,00. A
  auditoria de 27 de 27 rodadas e a V4 da 1.0.3 ainda nao foram executadas.
- Referencia 10 PASS e negativa 10 FAIL. A V4 da 1.0.3 ainda nao foi executada.

## 1.0.2

- Correcao de interacao com o formulario oculto apos uma inscricao. Alguns
  alvos escondem o formulario e exibem um controle como "Fazer outra
  inscricao"; o avaliador localizava o formulario oculto pelo fallback de
  e-mail, tentava preencher e esgotava o timeout de 30000 ms, produzindo
  `ERRO_AVALIADOR`. Os helpers `localizarControleNovaInscricao` e
  `garantirFormularioVisivel` procuram um controle visivel (`#newRegBtn` ou
  botao/link com texto equivalente, com e sem acento), acionam o caminho real
  de usuario, sem `force` e sem alterar estado por JavaScript, e esperam o
  formulario ficar visivel. Se nao houver controle ou o formulario nao abrir, o
  criterio falha como `FAIL`, nunca como `ERRO_AVALIADOR`.
- Regua 1.0 e vetor inalterados. `rubric_version` continua `1.0`.
- No snapshot `runs/SITE-CODEX-DEEPSEEK-V4.1-FLASH-P1-R2`, o S09 passa de
  `ERRO_AVALIADOR` para `FAIL`, com evidencia
  `repetir a mesma inscricao alterou a contagem persistida (1 -> 2)`.
- Referencia 10 `PASS`, negativa 10 `FAIL` e duas execucoes do snapshot com os
  mesmos 10 estados e zero `ERRO_AVALIADOR`.

## 1.0.1

- Correcao de interacao no checkbox obrigatorio de consentimento. O helper
  `acionarMarcador` clica na marca visivel `span.custom-check`, no rotulo do
  campo ou, como fallback, no proprio input quando visivel e acionavel, sempre
  no caminho real de usuario, sem `force` e sem alterar estado por JavaScript.
  A versao 1.0.0 chamava `check()` no `input` com `opacity: 0`, que era coberto
  pela marca e esgotava o timeout de 30000 ms por interceptacao de ponteiro.
- Regua 1.0 inalterada. `rubric_version` continua `1.0`.
- Reproducao da rodada afetada em
  `protocolo/evidencias/avaliacao/site/20261123T192051Z/`: 9 `PASS`, 1 `FAIL`,
  zero `ERRO_AVALIADOR`, saida 0.
- V4 em `protocolo/evidencias/avaliacao/site/20261123T193820Z/`: 87 entradas em
  duas execucoes e 27 rodadas de corpus, com zero `ERRO_AVALIADOR`.
- Delta por fixture e por criterio em
  `protocolo/evidencias/relatorios/delta-site-1.0.0-1.0.1-20261123T193820Z.md`.
- Matriz 1.5.1 declarada em `contrato/validacao/site.json` no commit
  `a41cfeaaea3927a0561e65a1b1d12b99552152e0`, sem mudanca de vetor em relacao
  a 1.5.0.
- V4 limpa da matriz 1.5.1 em
  `protocolo/evidencias/avaliacao/site/20261123T211827Z/`: 87 entradas em duas
  execucoes e 27 rodadas de corpus, com zero `ERRO_AVALIADOR`.
- Delta da V4 1.5.1 em
  `protocolo/evidencias/relatorios/delta-site-1.0.0-1.0.1-20261123T214427Z.md`.

## 1.0.0

- Versao inicial do avaliador S01 a S10.
- O simbolo de menu e tratado por escape Unicode no codigo, sem caractere
  decorativo literal.
- Regua 1.0.

## Gate de lint

- ESLint 10.15.0 fixado em `package.json` e `package-lock.json`.
- Limpeza de codigo morto em 23/11/2026 para o lint, sem mudanca de
  comportamento observado e sem mudanca de versao.
