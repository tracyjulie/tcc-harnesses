# Hook de captura de `gen_id` do 9router

O custo oficial da coleta vem de `GET /generation?id=<gen-...>`. O `gen_id` de
cada chamada é lido do corpo da resposta do 9router e registrado em um sidecar
JSONL fora do repositório. O hook não substitui nenhuma regra de custo: apenas
entrega o identificador mais cedo. Sem `gen_id` na janela da rodada,
`custo_usd` fica nulo e a rodada para.

O 9router não faz parte da imagem: ele roda no host. A versão usada na coleta é
`0.5.95`, a instalada no host `<host-de-coleta>`, e está registrada em
`protocolo/roteador.json`, junto com porta, bind, serviço e hook. O SHA-256
deste arquivo e o hash do hook ficam em
`protocolo/hashes-congelados-publico.json` (versão `1.4-publico`). O manifesto
canônico 1.4 está no Zenodo. Para ler a versão no host:

```sh
node -p "require('/usr/lib/node_modules/9router/package.json').version"
```

## O que é gravado

Uma linha por `gen_id`, com apenas três campos:

```json
{"timestamp":"2026-11-26T22:41:36.204Z","endpoint":"v1/chat/completions","gen_id":"gen-..."}
```

Nunca são gravados cabeçalhos, `Authorization`, `x-api-key`, cookies, prompt,
corpo da resposta ou qualquer outro conteúdo. O arquivo fica em
`~/.9router/observabilidade/genids.jsonl`, com permissão `600`.

## Como é instalado

O hook é carregado por `NODE_OPTIONS=--require` no processo do servidor do
9router. O app em `/usr/lib/node_modules/9router` é de root e não é alterado.
Antes de mexer na unidade, copie a unidade para um backup com data e hora:

```sh
cp -p ~/.config/systemd/user/9router.service \
  ~/.9router/backups/9router.service.$(date -u +%Y%m%dT%H%M%SZ)
```

Instale o arquivo em `~/.9router/hooks/tcc-genid-capture.cjs` e acrescente ao
bloco `[Service]` da unidade:

```ini
Environment="NODE_OPTIONS=--require /home/<usuario>/.9router/hooks/tcc-genid-capture.cjs"
Environment="TCC_GENID_DIR=/home/<usuario>/.9router/observabilidade"
```

Depois:

```sh
systemctl --user daemon-reload
systemctl --user restart 9router.service
```

O hook intercepta `http.createServer` e instrumenta `write`/`end` da resposta.
O Next entrega os chunks de streaming como `Uint8Array`, então a conversão cobre
string, `Buffer`, `Uint8Array` e `ArrayBuffer`. Só examina as rotas
`/v1/chat/completions`, `/v1/messages` e `/v1/responses`, e só os primeiros
512 KiB de cada resposta.

## Como reverter

```sh
cp -p ~/.9router/backups/9router.service.<data> ~/.config/systemd/user/9router.service
systemctl --user daemon-reload
systemctl --user restart 9router.service
rm -f ~/.9router/hooks/tcc-genid-capture.cjs
```

## Limites

- A janela da rodada é identificada por horário. Tráfego concorrente no mesmo
  intervalo pode acrescentar `gen_id` de outra chamada; nesse caso o modelo ou o
  provedor de `/generation` diverge e o custo fica ambíguo e nulo. A coleta
  pressupõe uma rodada por vez.
- O hook não interpreta o conteúdo: só procura o padrão `gen-[A-Za-z0-9-]+`.
  Um texto de resposta que contenha esse padrão pode gerar um identificador
  falso; `/generation` devolve erro e a rodada fica sem custo, nunca com valor
  inventado.
