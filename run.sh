#!/usr/bin/env bash
# Recoleta ponta a ponta: coleta -> avaliacao -> consolidacao -> analise.
#
# Uso:
#   ./run.sh --cenario site --onda R1 --dry-run
#   ./run.sh --cenario site --onda R1 --autorizacao <arquivo> --base-commit <sha>
#   ./run.sh --cenario site --onda R1 --pular-coleta
#
# O modo real exige autorizacao vigente e nao consumida. O script nao cria
# autorizacao, nao altera teto e nao repete rodada paga.

set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$RAIZ"

CENARIO="site"
ONDA=""
AUTORIZACAO=""
BASE_COMMIT="${TCC_BASE_COMMIT:-desconhecido}"
TIMEOUT="${TCC_TIMEOUT:-3600}"
# O plano usa DATA=<arquivo-de-dados>/coleta1; este e o caminho relativo
# equivalente. TCC_DATA sobrescreve o padrao.
DATA="${TCC_DATA:-$RAIZ/../dados-tcc-harnesses/coleta1}"
EVID="${TCC_EVID:-$RAIZ/../coleta1-evidencias}"
RUNS="${TCC_RUNS:-$RAIZ/runs}"
PULAR_COLETA=0
DRY_RUN=0

uso() {
  cat <<'TXT'
uso: ./run.sh --cenario site --onda <R1|R2|R3> [opcoes]

opcoes:
  --cenario <site>             cenario desta entrega (padrao: site)
  --onda <R1|R2|R3>            onda da fila
  --autorizacao <arquivo>      autorizacao da onda, obrigatoria sem --dry-run
  --base-commit <sha>          commit de partida registrado no manifesto
  --timeout <segundos>         timeout do harness (padrao: 3600)
  --pular-coleta               nao coleta; avalia, consolida e analisa o que existe
  --dry-run                    lista pendentes e sai; nao executa nada
  -h, --help                   esta ajuda

ambiente:
  TCC_DATA       diretorio de resultados (padrao: ../dados-tcc-harnesses/coleta1)
  TCC_EVID       diretorio de evidencias (padrao: ../coleta1-evidencias)
  TCC_RUNS       diretorio das execucoes (padrao: runs/ no repositorio)
  TCC_TIMEOUT    timeout do harness (padrao: 3600)
TXT
}

erro() {
  echo "erro: $*" >&2
  exit 2
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --cenario) CENARIO="${2:-}"; shift 2 ;;
    --onda) ONDA="${2:-}"; shift 2 ;;
    --autorizacao) AUTORIZACAO="${2:-}"; shift 2 ;;
    --base-commit) BASE_COMMIT="${2:-}"; shift 2 ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 ;;
    --pular-coleta) PULAR_COLETA=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) uso; exit 0 ;;
    *) erro "argumento desconhecido: $1" ;;
  esac
done

[ -n "$ONDA" ] || erro "--onda e obrigatoria"
case "$ONDA" in
  R1|R2|R3) ;;
  *) erro "--onda deve ser R1, R2 ou R3" ;;
esac
[ "$CENARIO" = "site" ] || erro "esta entrega cobre apenas o cenario site"
[ "$TIMEOUT" -gt 0 ] 2>/dev/null || erro "--timeout deve ser um inteiro positivo"
if [ "$DRY_RUN" -eq 1 ] && [ "$PULAR_COLETA" -eq 1 ]; then
  erro "--dry-run e --pular-coleta sao exclusivos"
fi

command -v python3 >/dev/null 2>&1 || erro "python3 ausente"
command -v node >/dev/null 2>&1 || erro "node ausente"

PREFIXO="$(printf '%s' "$CENARIO" | tr '[:lower:]' '[:upper:]')"
AVALIADOR="${TCC_AVALIADOR:-$(python3 -c 'import json; print(json.load(open("avaliacao/site/package.json"))["version"])')}"
mkdir -p "$DATA" "$EVID"

echo "[run] raiz: $RAIZ"
echo "[run] cenario: $CENARIO  onda: $ONDA  avaliador: $AVALIADOR"
echo "[run] runs: $RUNS"

# 1. Coleta.
if [ "$PULAR_COLETA" -eq 0 ]; then
  # A coleta grava sempre em runs/ na raiz do repositorio. Se TCC_RUNS apontar
  # para outro lugar, use --pular-coleta ou crie runs/ como symlink.
  if [ "$DRY_RUN" -eq 0 ] \
     && [ "$(readlink -f "$RUNS")" != "$(readlink -f "$RAIZ/runs")" ]; then
    erro "a coleta grava em $RAIZ/runs; use TCC_RUNS=$RAIZ/runs ou crie um symlink runs/ apontando para $RUNS"
  fi
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[run] coleta em dry-run"
    python3 coleta/executar_fila.py --cenario "$CENARIO" --onda "$ONDA" --dry-run
    echo "[run] dry-run encerrado; nenhuma rodada foi gravada"
    exit 0
  fi
  [ -n "$AUTORIZACAO" ] || erro "modo real exige --autorizacao"
  [ -f "$AUTORIZACAO" ] || erro "autorizacao ausente: $AUTORIZACAO"
  echo "[run] coleta real com autorizacao: $AUTORIZACAO"
  python3 coleta/executar_fila.py \
    --cenario "$CENARIO" --onda "$ONDA" \
    --autorizacao "$AUTORIZACAO" \
    --timeout "$TIMEOUT" \
    --base-commit "$BASE_COMMIT"
fi

# 2. Avaliacao.
echo "[run] avaliacao dos snapshots da onda $ONDA"
if [ ! -d "$RAIZ/avaliacao/site/node_modules" ]; then
  echo "[run] instalando dependencias do avaliador"
  (cd "$RAIZ/avaliacao/site" && npm ci)
fi

[ -d "$RUNS" ] || erro "diretorio de runs ausente: $RUNS (defina TCC_RUNS ou crie runs/ como symlink)"
encontrados=0
avaliados=0
while IFS= read -r -d '' run_dir; do
  run_id="$(basename "$run_dir")"
  encontrados=$((encontrados + 1))
  if [ ! -d "$run_dir/snapshot" ]; then
    echo "[run] aviso: $run_id sem snapshot; avaliacao ignorada" >&2
    continue
  fi
  saida="$RAIZ/test-results/$AVALIADOR/$run_id/test-results.json"
  if [ -f "$saida" ]; then
    echo "[run] $run_id ja avaliado em $saida"
    continue
  fi
  mkdir -p "$(dirname "$saida")"
  echo "[run] avaliando $run_id"
  if ! (cd "$RAIZ/avaliacao/site" && \
        node rodar.mjs --alvo "$run_dir/snapshot" --saida "$saida" --run-id "$run_id"); then
    echo "[run] erro: avaliador falhou em $run_id; nada foi consolidado" >&2
    exit 1
  fi
  avaliados=$((avaliados + 1))
done < <(find "$RUNS" -maxdepth 1 -type d -name "${PREFIXO}-*${ONDA}" -print0)

if [ "$encontrados" -eq 0 ]; then
  erro "nenhuma rodada ${PREFIXO}-*${ONDA} encontrada em $RUNS"
fi
echo "[run] rodadas encontradas: $encontrados; avaliadas agora: $avaliados"

# 3. Consolidacao.
echo "[run] consolidacao"
consolidar_log="$(python3 consolidar/consolidar.py \
  --cenario "$CENARIO" \
  --runs "$RUNS" \
  --avaliacoes "$RAIZ/test-results/$AVALIADOR" \
  --saida "$DATA/resultados-$CENARIO.csv")"
printf '%s\n' "$consolidar_log"
CSV="$(printf '%s\n' "$consolidar_log" | sed -n 's/^\[consolidar\] csv: //p' | tail -n 1)"
[ -n "$CSV" ] && [ -f "$CSV" ] || erro "consolidacao nao informou um CSV existente"
echo "[run] csv: $CSV"

# 4. Analise.
TS="$(date -u +%Y%m%dT%H%M%SZ)"
SAIDA_ANALISE="$DATA/analise-$CENARIO-$AVALIADOR-$TS"
echo "[run] analise em $SAIDA_ANALISE"
python3 analise/analisar.py --csv "$CSV" --saida "$SAIDA_ANALISE"
echo "[run] concluido"
echo "[run] csv: $CSV"
echo "[run] analise: $SAIDA_ANALISE"
echo "[run] evidencias: $EVID"
