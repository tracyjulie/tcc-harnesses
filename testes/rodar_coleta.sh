#!/bin/sh
# Porta unica da suite de coleta. So roda em Linux.
set -u

if [ "$(uname -s)" != "Linux" ]; then
  echo "erro: a suite de coleta so roda em Linux" >&2
  exit 1
fi

cd "$(dirname "$0")/.." || exit 1

UTC="$(date -u +%Y%m%dT%H%M%SZ)"
DIR="runs/_testes/$UTC"
LOG="$DIR/suite.log"
mkdir -p "$DIR"
: > "$LOG"

log() {
  echo "$1" | tee -a "$LOG"
}

log "suite de coleta: $UTC"
log "raiz: $(pwd)"

MODULOS="
testes.test_adapters
testes.test_coleta
testes.test_custo
testes.test_orcamento
testes.test_autorizacao
testes.test_contrato_coleta
testes.test_fila
testes.test_execucao
testes.test_eventos
testes.test_segredos
testes.test_auditar_coleta
testes.test_avaliador_site
testes.test_congelados
testes.test_estados_locais
"

codigo=0
python3 -m unittest $MODULOS -v > "$DIR/unittest.log" 2>&1 || codigo=1
cat "$DIR/unittest.log" >> "$LOG"

python3 coleta/auditar_coleta.py --autoteste \
  --saida "$DIR/auditoria-sintetica.json" >> "$LOG" 2>&1 || codigo=1

if command -v docker >/dev/null 2>&1; then
  residuais="$(docker ps -q --filter label=tcc-harnesses 2>/dev/null || true)"
  if [ -n "$residuais" ]; then
    echo "erro: conteiner residual com label tcc-harnesses" >&2
    codigo=1
  fi
fi

if [ "$codigo" -eq 0 ]; then
  log "RESULTADO: suite de coleta APTA"
else
  log "RESULTADO: suite de coleta COM FALHA"
fi
log "log: $LOG"
exit "$codigo"
