# Dados sintéticos da análise: declaração final

Esta pasta contém exclusivamente dados sintéticos, produzidos por código para
exercitar a validação, as tabelas e as figuras de `analise/analisar.py`.

Declaração formal: nenhum arquivo desta pasta foi coletado, nenhum deles
reproduz execução real de harness e nenhum valor pode ser citado como resultado
deste trabalho nem de qualquer estudo empírico. Os dados existem apenas como prova
técnica da análise. Qualquer tabela, figura, média, mediana, proporção ou
contagem derivada destes arquivos é sintética e não descreve comportamento de
modelo, harness ou provedor.

## Conjunto `jogo`

O arquivo `sintetico.csv` tem o cenário `jogo`, 36 linhas e 12 células.

- desenho: 2 harnesses, 2 modelos, 3 prompts e 3 repetições
- harnesses: `Codex` e `OpenCode`
- modelos: `gpt-6-luna` e `deepseek-v4.1-flash`
- prompts: `P1`, `P2` e `P3`
- colunas: exatamente as 20 do dicionário, na ordem do dicionário
- `criterios_aprovados`: ids `J01` a `J10` separados por `;`, em ordem
  lexicográfica; uma linha tem lista vazia, que significa zero aprovados
  observados e não ausência de avaliação
- aderência: `P1` solicita 9 critérios, todos menos `J01`; como existem linhas
  de `P1` com `J01` aprovado e `build` aprovado, a métrica A difere da métrica B
  sem nenhum id inventado. `P2` e `P3` solicitam os 10 critérios, portanto A e
  B coincidem nessas células
- ausência de avaliação: a linha `JOGO-OPENCODE-GPT-6-LUNA-P2-R3` tem
  `criterios_aprovados`, `build` e `criterios_nao_observados` nulos, além de
  `autonomia`, `custo_usd` e tokens nulos; o status é `failed`
- timeout: a linha `JOGO-OPENCODE-DEEPSEEK-V4.1-FLASH-P2-R3` tem
  `status_execucao` igual a `timeout` e `autonomia` igual a 0
- provedor divergente: a linha `JOGO-CODEX-GPT-6-LUNA-P1-R3` registra
  `DeepInfra` para a rota `gpt-6-luna`, cujo provedor esperado é `OpenAI`; a
  divergência é aceita e registrada por linha
- `criterios_nao_observados` varia de 0 a 2 e é sempre contado à parte
- `build` deriva de `J01`: `aprovado` quando `J01` está na lista, `reprovado`
  quando não está e `null` quando não houve avaliação
- meta: o arquivo irmão `<csv>.meta.json` não acompanha esta fixture; a
  ausência é declarada como aviso no manifesto

## Conjunto multicenário

O arquivo `gerar_multicenario.py` produz, por código e sem `random`, dois CSV
sintéticos completos para os cenários `site` e `jogo`. Cada arquivo tem 81
linhas, 27 células e três repetições por célula, com B e A não nulos. O gerador
aceita `--destino` e grava `multicenario-jogo.csv` e `multicenario-site.csv`.
O uso previsto é o portão de QP3 e a comparação entre cenários na suíte de
análise.

As 81 linhas por cenário correspondem a 3 harnesses, 3 modelos, 3 prompts e 3
repetições. O gerador é determinístico e não usa data do sistema.

## Restrição de citação

Os dois conjuntos são sintéticos, não foram coletados e não podem ser citados
como resultado do trabalho nem de qualquer estudo empírico. A citação de
qualquer valor desta pasta como resultado do TCC é incorreta.
