# Imagem fixa da coleta (PLANO §6.2: ambiente controlado, Node 22).
#
# A tag `node:22-bookworm-slim` nao fixa o patch do Node. Por isso a base e
# fixada pelo patch (22.23.5) e pelo digest do indice multi-arquitetura:
#
#   node:22.23.5-bookworm-slim
#   sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb
#
# O manifesto linux/amd64 desse indice e
# sha256:d20a7b8b4184bf74fe77499b5460a3d69e582bc733d50287e40c3fe791764851
# (NODE_VERSION=22.23.5). O digest acima foi conferido no Docker Hub em
# 2026-12-11. A fonte da verdade da imagem construida continua sendo o ID:
#
#   docker image inspect --format '{{.Id}}' tcc-harness:v1
#
# O ID vigente fica em protocolo/imagem.json. Reconstruir a imagem com outro
# digest de base muda o tratamento e exige versao/carimbo novos.
#
# Build validado no servidor (Docker 29.8.2): Node v22.23.5, npm 10.9.9,
# git 2.39.5, claude 2.1.197, codex-cli 0.160.0, opencode 1.18.34,
# usuario executor. O comando de build e de execucao esta em
# REPRODUTIBILIDADE.md.
FROM node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

# Versões dos três harnesses congeladas para a coleta.
RUN npm install -g \
        @anthropic-ai/claude-code@2.1.197 \
        @openai/codex@0.160.0 \
        opencode-ai@1.18.34 \
    && npm cache clean --force

# Usuário não-root; o workspace é montado pelo coletor em /workspace.
RUN useradd --create-home --uid 10001 --shell /bin/bash executor

USER executor
WORKDIR /workspace
