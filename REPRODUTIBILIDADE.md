# Reprodutibilidade da coleta

Documento operacional da imagem, da rede, do roteador e do fluxo ponta a ponta.
As versões e os valores registrados aqui são os usados na coleta do cenário 1.
A conferência no servidor de coleta (`<host-de-coleta>`) em 2026-12-12 confirmou
os mesmos valores. O estado vigente do estudo está no `README.md` e no plano.

Este repositório é o snapshot público sanitizado do código e do protocolo:
caminhos locais, hostname e IP da LAN aparecem como placeholders. O registro
canônico continua no Zenodo (v1.0.0 e v1.1.0); as evidências brutas não fazem
parte deste snapshot.

## Versões do depósito

- **v1.0.0** (DOI `10.5281/zenodo.24738479`): dados e resultados analisados na
  monografia. Esta documentação não altera as 81 execuções, o CSV consolidado,
  a análise, os snapshots nem os hashes dessa versão.
- **v1.1.0**: documentação de reprodutibilidade (imagem, 9router, rede e
  `run.sh`), sem alterar dados. A imagem não é redistribuída publicamente por
  restrição de licença; o que muda é o registro do arquivo local e do
  procedimento.

## 1. Imagem da coleta

O `docker/Dockerfile` constrói a imagem `tcc-harness:v1`.

```sh
docker build -t tcc-harness:v1 docker/
docker image inspect --format '{{.Id}}' tcc-harness:v1
```

O ID usado na coleta é
`sha256:7c5f78550c7ea85cb71a5a00023e32834ede2bec3e5762456c335dc2a8252d82`.
Ele foi confirmado no host em 2026-12-12. Se a reconstrução produzir outro ID, a
imagem é outra versão: registrar o novo ID e tratar a rodada como tratamento
novo.

As versões usadas na coleta, confirmadas dentro do container, foram: Node
`v22.23.5`, npm `10.9.9`, OpenCode `1.18.34`, Codex CLI `0.160.0` e Claude Code
`2.1.197`.

### 1.1 Base fixada por digest

A tag `node:22-bookworm-slim` não fixa o patch do Node. A base usada é:

```text
node:22.23.5-bookworm-slim
sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb
```

O manifesto linux/amd64 desse índice é
`sha256:d20a7b8b4184bf74fe77499b5460a3d69e582bc733d50287e40c3fe791764851`,
com `NODE_VERSION=22.23.5`. O digest foi conferido no Docker Hub em 2026-12-11 e
está no `FROM` do Dockerfile.

### 1.2 Arquivo da imagem

A imagem não foi publicada em registry. Para reduzir o risco de perda da base
ou do registro, ela está arquivada com `docker save` comprimido e SHA-256, fora
do Git, no servidor e no arquivo de dados local:

| Item | Valor |
|---|---|
| Servidor | `/home/<usuario>/<arquivo-de-dados>/imagem/tcc-harness-v1.tar.gz` |
| Local | `<arquivo-de-dados>/imagem/tcc-harness-v1.tar.gz` |
| SHA-256 | `74185457584d84d4ddd43f00627f0aae6c42f14b8651cde996018c2102f893d0` |
| Bytes do tar.gz | `479289043` (479 MB) |
| Bytes da imagem | `1897878452` (1,9 GB) |
| Gerado em | `2026-12-12T21:27:20Z` |
| Restauração | `docker load -i tcc-harness-v1.tar.gz` |
| No Git | não |
| No Zenodo | não, por restrição de licença (seção 1.3) |

Comandos usados:

```sh
docker save tcc-harness:v1 | gzip -9 > tcc-harness-v1.tar.gz
sha256sum tcc-harness-v1.tar.gz
```

O hash da cópia local confere com o do servidor. O `docker load` reconhece o
gzip automaticamente. O `RepoDigest` local
`tcc-harness@sha256:7c5f78550c7ea85cb71a5a00023e32834ede2bec3e5762456c335dc2a8252d82`
não é digest de registry e não substitui uma publicação.

Se houver registry privado e credencial, o procedimento fica pronto, mas não é
executado nesta versão:

```sh
docker tag tcc-harness:v1 <registry>/<namespace>/tcc-harness:v1
docker push <registry>/<namespace>/tcc-harness:v1
docker image inspect --format '{{index .RepoDigests 0}}' <registry>/<namespace>/tcc-harness:v1
```

O digest devolvido pelo registry deve ser copiado para os campos `digest` e
`publicacao.digest_repositorio` de `protocolo/imagem.json`. Nenhum digest de
registry é inventado.

### 1.3 Licenças e redistribuição

As licenças dos três harnesses foram lidas dentro da imagem em 2026-12-12, em
`npm root -g` (`/usr/local/lib/node_modules`):

| Pacote | Versão | Licença | Redistribuição pública |
|---|---|---|---|
| `@anthropic-ai/claude-code` | `2.1.197` | proprietária; `LICENSE.md`: "© Anthropic PBC. All rights reserved. Use is subject to the Legal Agreements." | **não permitida** |
| `@openai/codex` | `0.160.0` | Apache-2.0 | permitida com licença |
| `opencode-ai` | `1.18.34` | MIT | permitida com licença |

**Decisão:** a imagem completa **não pode ser redistribuída publicamente**,
porque inclui o Claude Code, cuja licença é proprietária e reserva todos os
direitos. Codex e OpenCode, isolados, permitiriam redistribuição com a licença
correspondente, mas isso não resolve o componente proprietário. Por isso a
imagem **não é enviada ao Zenodo** e permanece apenas como arquivo local com
SHA-256, fora do Git. Referências: `LICENSE.md` do pacote instalado,
<https://code.claude.com/docs/en/legal-and-compliance> e
<https://www.anthropic.com/legal/commercial-terms>.

**O que o leitor pode fazer.** A imagem não é disponibilizada publicamente, mas
a receita está neste repositório: reconstruir com
`docker build -t tcc-harness:v1 docker/`, usando a base fixada por tag e digest
da seção 1.1. A reconstrução não garante bytes idênticos nem o mesmo ID (seção
1.4); se o ID diferir, a imagem é outra versão e exige nova validação antes de
uso em coleta. O arquivo `docker save` não é público; o SHA-256 registrado serve
para conferir a integridade desse arquivo caso ele seja obtido com a autora, não
para obtê-lo nem para substituir o build. Quem reconstruir a imagem deve ter
licença válida para o `@anthropic-ai/claude-code`.

### 1.4 Risco residual da reconstrução

Fixar a base por digest elimina o risco da tag flutuante, mas não garante que
uma reconstrução produza bytes idênticos. O `apt-get update` pode trazer versões
novas de pacotes Debian, e o `npm install -g` fixa as versões dos três harnesses,
mas dependências transitivas e cache do npm podem variar. O ID da imagem pode
mudar mesmo com o mesmo Dockerfile e a mesma base.

Por isso a fonte da verdade é o ID da imagem já construída e, se houver
publicação em registry, o digest do registry. Para a coleta do cenário 1, não é necessário
reconstruir. Se a imagem for reconstruída, o ID novo deve ser comparado ao
registrado; se diferir, é uma versão nova e exige nova validação se for usada em
coleta. O arquivo `docker save | gzip -9` com SHA-256, guardado fora do Git,
reduz o risco de a base ou o registro desaparecerem; ele não é redistribuído
publicamente por causa da licença do Claude Code.

## 2. Rede interna

A rede do harness é `rede-experimento`. O preparo usa a rede `host`.

```sh
docker network create --driver bridge --internal \
  --subnet 172.18.0.0/16 --gateway 172.18.0.1 rede-experimento
```

O comando curto `docker network create --driver bridge --internal
rede-experimento` deixa a subnet a cargo do Docker e não garante o gateway
`172.18.0.1`. Para reproduzir o gateway registrado no plano, usar subnet e
gateway explícitos.

Conferência:

```sh
docker network inspect rede-experimento \
  --format '{{.Name}} internal={{.Internal}} subnet={{range .IPAM.Config}}{{.Subnet}} gateway={{range .IPAM.Config}}{{.Gateway}}{{end}}'
```

Resultado da rede usada na coleta, confirmado no host em 2026-12-12:

```text
name=rede-experimento internal=true driver=bridge subnet=172.18.0.0/16 gateway=172.18.0.1
```

O `network_id` da rede usada na coleta é `0f6c202d837e`. Os valores estão
registrados em `protocolo/rede.json` e foram confirmados no host. A rede não é
recriada se já existir com `Internal=true` e a mesma subnet e gateway.

Teste de dentro do container:

```sh
docker run --rm --network rede-experimento tcc-harness:v1 /bin/sh -lc \
  'curl -sS -m 5 -o /dev/null -w "rota=%{http_code}\n" http://172.18.0.1:20128/v1/models; \
   curl -sS -m 5 -o /dev/null -w "net=%{http_code}\n" https://registry.npmjs.org/ || true'
```

Resultado do teste: `rota=401` e `net=000`. O pré-voo `coleta/preflight.py`,
item `rede do harness`, repete essa verificação e recusa a rodada se a rede não
for interna, se o roteador não responder ou se a internet externa funcionar.

## 3. 9router

O 9router é o roteador local que encaminha as chamadas ao OpenRouter.

### 3.1 Versão

A versão do 9router usada na coleta é `0.5.95`. A leitura no host em 2026-12-12
confirmou o mesmo valor.

```sh
node -p "require('/usr/lib/node_modules/9router/package.json').version"
npm ls -g 9router --depth=0
```

Resultado do `npm ls`: `/usr/lib` com `9router@0.5.95`. O valor está em
`protocolo/roteador.json`. O valor não deve ser estimado nem copiado de uma
versão diferente da instalada.

### 3.2 Instalação e serviço

| Item | Valor usado na coleta |
|---|---|
| Path do pacote | `/usr/lib/node_modules/9router` |
| Tipo | pacote npm global, de root |
| Configuração | `~/.9router` |
| Unidade | `~/.config/systemd/user/9router.service` |
| Estado | ativo em 2026-12-12 |
| ExecStart | `/usr/bin/tmux new-session -d -s 9router '/usr/bin/9router -H 0.0.0.0 -p 20128 -n --skip-update -l'` |
| Porta | `20128` |
| Bind | `0.0.0.0:20128` |
| Gateway visto pelo container | `172.18.0.1` |

A descrição da unidade ainda diz `127.0.0.1:20128`, mas o `ExecStart` usa
`-H 0.0.0.0 -p 20128`. O bind que importa para o container é `0.0.0.0:20128`,
confirmado por `ss`.

Comandos:

```sh
systemctl --user status 9router.service
systemctl --user daemon-reload
systemctl --user restart 9router.service
ss -ltnp | grep ':20128'
```

O código em `/usr/lib/node_modules/9router` não é alterado. O hook é carregado
no processo do servidor por `NODE_OPTIONS=--require`.

### 3.3 Hook de `gen_id`

Arquivo versionado: `coleta/hooks/tcc-genid-capture.cjs`.
SHA-256:
`558795797fb98ef149b1600811f4eadd8adf078af65d06340fffb68a4ca12b81`.

O hash do arquivo instalado em `~/.9router/hooks/tcc-genid-capture.cjs` é
idêntico ao do repositório, confirmado em 2026-12-12.

Instalação:

```sh
install -m 600 coleta/hooks/tcc-genid-capture.cjs \
  ~/.9router/hooks/tcc-genid-capture.cjs
```

Bloco `[Service]` da unidade:

```ini
Environment="NODE_OPTIONS=--require /home/<usuario>/.9router/hooks/tcc-genid-capture.cjs"
Environment="TCC_GENID_DIR=/home/<usuario>/.9router/observabilidade"
```

Depois:

```sh
systemctl --user daemon-reload
systemctl --user restart 9router.service
```

O hook grava uma linha por `gen_id` em
`~/.9router/observabilidade/genids.jsonl`, com apenas `timestamp`, `endpoint` e
`gen_id`. O valor oficial de cada geração vem de
`GET /generation?id=<gen-...>` e somente ele entra em `custo_usd` e nos tetos.

## 4. Como o container alcança o 9router

Caminho:

```text
container -> bridge rede-experimento -> gateway 172.18.0.1 -> host:20128 -> 9router
```

Requisitos:

1. A rede `rede-experimento` existe com `Internal=true`.
2. O 9router escuta em `0.0.0.0:20128` ou em `172.18.0.1:20128`. Se escutar
   apenas em `127.0.0.1:20128`, o container não alcança o gateway.
3. O firewall do host aceita `20128/tcp` na interface da bridge Docker.
4. O container não tem saída externa, mas o gateway do host continua alcançável.

O teste funcional confirma o caminho usado na coleta e passou em 2026-12-12: de
dentro de `rede-experimento`, `http://172.18.0.1:20128/v1/models` devolveu `401`
e `registry.npmjs.org` não resolveu, com `curl` devolvendo `000`.

Diagnóstico:

```sh
ss -ltnp | grep ':20128'
sudo iptables -S
sudo ufw status verbose
docker network inspect rede-experimento
```

A leitura de `iptables` e `ufw` exige `sudo`. A tentativa não interativa em
2026-12-12 falhou com `interactive authentication is required`. A prova
disponível é o teste funcional de dentro do container, que passou. O
`protocolo/rede.json` e o `protocolo/roteador.json` registram esses valores sem
segredo.

## 5. Execução de uma rodada

O coletor monta os dois `docker run` em `coleta/execucao.py`, nas funções
`argv_preparacao` e `argv_harness`. A forma manual é:

Preparo, com saída e sem chave:

```sh
docker run --rm --init --label tcc-harnesses --name <run_id>-prep \
  --security-opt no-new-privileges --network host \
  --cpus 2 --memory 4g --pids-limit 512 --user <uid>:<gid> \
  -v <snapshot>:/workspace \
  -v <run_dir>/home:/tmp/tcc-home \
  -v <run_dir>/tcc:/run/tcc:ro \
  -w /workspace -e HOME=/tmp/tcc-home \
  tcc-harness:v1 \
  /bin/sh -lc 'node --version; npm --version; npm ci --no-audit --no-fund'
```

Harness, sem saída externa. O coletor passa os nomes de `montar_ambiente`, todos
com o mesmo valor de `TCC_ROTEADOR_KEY`:

```sh
docker run --rm --init --label tcc-harnesses --name <run_id>-run \
  --security-opt no-new-privileges --network rede-experimento \
  --cpus 2 --memory 4g --pids-limit 512 --user <uid>:<gid> \
  -v <snapshot>:/workspace \
  -v <run_dir>/home:/tmp/tcc-home \
  -v <run_dir>/tcc:/run/tcc:ro \
  -w /workspace -e HOME=/tmp/tcc-home \
  -e TCC_ROTEADOR_HOST -e TCC_ROTEADOR_PORTA -e TCC_ROTEADOR_BASE_URL \
  -e TCC_ROTEADOR_FONTE_CUSTO -e TCC_ROTEADOR_KEY \
  -e OPENAI_API_KEY -e OPENAI_BASE_URL \
  -e ANTHROPIC_API_KEY -e ANTHROPIC_AUTH_TOKEN -e ANTHROPIC_BASE_URL \
  -e OPENCODE_DISABLE_AUTOUPDATE -e CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC \
  -e NO_COLOR -e TERM -e CI \
  tcc-harness:v1 \
  /bin/sh -lc '<comando do harness>'
```

As variáveis entram por nome, sem `=`, para o Docker ler o valor do ambiente do
cliente. O argv não carrega o segredo. Em uma execução manual, os nomes precisam
estar exportados no host; o coletor monta esse conjunto automaticamente a partir
de `~/.tcc-segredos/`. O preparo não recebe chave. A `OPENROUTER_API_KEY` não
entra no container; a consulta de custo usa a management key no host, depois da
rodada.

## 6. Recoleta ponta a ponta

O script `run.sh` encadeia coleta, avaliação, consolidação e análise.

Ensaio sem gasto:

```sh
./run.sh --cenario site --onda R1 --dry-run
```

Recoleta real, com autorização vigente e teto:

```sh
./run.sh --cenario site --onda R1 \
  --autorizacao runs/_autorizacoes/<arquivo-da-onda>.json \
  --base-commit <commit-registrado>
```

Reavaliar, consolidar e analisar rodadas já coletadas:

```sh
./run.sh --cenario site --onda R1 --pular-coleta
```

Variáveis de ambiente:

| Variável | Padrão |
|---|---|
| `TCC_DATA` | `../dados-tcc-harnesses/coleta1`, relativo à raiz do repositório |
| `TCC_EVID` | `../coleta1-evidencias` |
| `TCC_RUNS` | `runs/` na raiz do repositório |
| `TCC_AVALIADOR` | lido de `avaliacao/site/package.json` |
| `TCC_TIMEOUT` | `3600` |

O diretório `runs/` está no `.gitignore` e não acompanha o clone. Em um clone
novo, aponte `TCC_RUNS` para o diretório restaurado do arquivo de dados ou crie
um symlink antes de avaliar, consolidar e analisar:

```sh
# opção 1: variável de ambiente
TCC_RUNS=/caminho/para/runs ./run.sh --cenario site --onda R1 --pular-coleta

# opção 2: symlink no repositório (o caminho fica fora do Git)
ln -s /caminho/para/runs runs
./run.sh --cenario site --onda R1 --pular-coleta
```

A coleta real grava sempre em `runs/` na raiz do repositório. Se `TCC_RUNS`
apontar para outro caminho, use `--pular-coleta` ou o symlink; o script recusa
coletar quando os dois caminhos divergem. No servidor `<host-de-coleta>`, `runs/` existe
como diretório real com as 81 execuções e o padrão funciona sem ajuste. O
`run.sh` usa `TCC_RUNS` na avaliação, na consolidação (`--runs`) e na busca das
rodadas; `TCC_DATA` continua sendo o destino do CSV e da análise.

O script não cria autorização, não altera teto e não repete rodada paga. A
coleta real usa apenas `coleta/executar_fila.py`; `coleta/coletor.py` fica para
`--dry-run`.

## 7. Arquivos congelados v1.4

O manifesto canônico 1.4 não faz parte deste repositório público: ele permanece
no depósito Zenodo (DOI `10.5281/zenodo.25137484`). Ele inclui o mesmo conjunto
da 1.3, com
`protocolo/imagem.json` recarimbado para registrar o arquivo `docker save` e a
decisão de licença da v1.1.0 e com `coleta/hooks/README.md` atualizado de 1.3
para 1.4 na referência ao manifesto:

- `docker/Dockerfile`;
- `protocolo/imagem.json`;
- `protocolo/rede.json`;
- `protocolo/roteador.json`;
- `coleta/hooks/tcc-genid-capture.cjs`;
- os prompts, fixtures, critérios e demais arquivos do contrato.

Como alguns desses arquivos foram sanitizados neste snapshot (caminhos locais,
hostname e IP da LAN viraram placeholders), os seus hashes deixam de coincidir
com os do manifesto canônico. Para não tocar no 1.4, o repositório público traz
`protocolo/hashes-congelados-publico.json`, versão `1.4-publico`, com o mesmo
conjunto de 33 arquivos e os SHAs dos arquivos sanitizados. É esse manifesto que
a suíte de congelados confere aqui. O 1.4 não é alterado; ele permanece apenas
no Zenodo.

A versão 1.4 não altera dados, resultados, CSV, snapshots nem os hashes dos
demais arquivos congelados. A versão 1.3 havia removido as entradas de
`fixtures/app-base` e `fixtures/jogo-base`, que não existem mais no repositório.
A verificação e a suíte de congelados conferem os hashes e recusam arquivo
extra nas pastas congeladas.

## 8. Checklist antes de uma rodada paga

1. Imagem `tcc-harness:v1` presente e ID igual ao de `protocolo/imagem.json`.
2. Arquivo `tcc-harness-v1.tar.gz` presente no servidor e na cópia local, com
   SHA-256 `74185457584d84d4ddd43f00627f0aae6c42f14b8651cde996018c2102f893d0`.
3. Licenças conferidas: a imagem completa não é redistribuída publicamente nem
   enviada ao Zenodo por causa do Claude Code proprietário.
4. Rede `rede-experimento` interna, com gateway `172.18.0.1`.
5. 9router ativo, escutando em `0.0.0.0:20128`, versão `0.5.95` gravada em
   `protocolo/roteador.json`.
6. Hook instalado, com SHA-256 igual ao do manifesto e `genids.jsonl` gravável.
7. Três segredos em `~/.tcc-segredos/` com modo `600`.
8. Autorização da onda vigente, não consumida, com hashes corretos e teto
   coberto pelo saldo do teto.
9. `27/27` dry-runs APTO e `python3 coleta/executar_fila.py --dry-run` APTO.
10. Suíte de coleta APTA no Linux.
