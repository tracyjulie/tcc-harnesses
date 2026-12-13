"""Livro de orcamento append-only da coleta.

Cada evento e uma linha JSON. O saldo remanescente e recalculado a partir dos
eventos anteriores, sob trava de arquivo, como teto cumulativo total menos o
gasto oficial conhecido. Os valores de ``tetos_cumulativos_usd`` para abrir cada
cenario sao pisos de saldo, nao cotas de gasto, reservas por onda nem rateio
por repeticao. Custo estimado do 9router nunca e somado ao saldo oficial.
Correcao nao edita linha: gera evento novo com justificativa.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

EVENTOS = ("autorizacao", "inicio", "fim", "conciliacao", "incidente",
           "parada")
EVENTOS_COM_CUSTO = ("fim", "conciliacao")
PISO_POR_CENARIO = {
    "site": "antes_de_abrir_cenario_1",
    "jogo": "antes_de_abrir_cenario_2",
    "app": "antes_de_abrir_cenario_3",
}
CHAVE_TETO_CUMULATIVO = "total"


class ErroOrcamento(Exception):
    """Livro ilegivel ou gasto fora do teto."""


def agora_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def caminho_ledger(raiz=None):
    return Path(raiz or RAIZ) / "runs" / "_orcamento" / "ledger.jsonl"


def caminho_trava(raiz=None):
    return Path(raiz or RAIZ) / "runs" / "_orcamento" / "ledger.lock"


@contextlib.contextmanager
def travar(caminho):
    """Trava exclusiva de arquivo. Linux usa ``fcntl``; o fallback e O_EXCL."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl  # type: ignore
    except ImportError:  # pragma: no cover - ambiente sem fcntl
        fcntl = None
    if fcntl is not None:
        with caminho.open("a+") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        return
    trava = caminho.with_suffix(caminho.suffix + ".d")
    limite = time.monotonic() + 10.0
    while True:
        try:
            os.mkdir(trava)
            break
        except FileExistsError:
            if time.monotonic() >= limite:
                raise ErroOrcamento("livro ocupado por outra execucao") from None
            time.sleep(0.005)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.rmdir(trava)


def ler_tetos(raiz=None):
    caminho = Path(raiz or RAIZ) / "protocolo" / "tetos.json"
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroOrcamento(f"arquivo ausente: {caminho}") from None
    except json.JSONDecodeError as e:
        raise ErroOrcamento(f"JSON invalido em {caminho}: {e.msg}") from None
    except OSError as e:
        raise ErroOrcamento(f"falha ao ler {caminho}: {type(e).__name__}") from None
    return dados


def teto_rodada(raiz, cenario):
    dados = ler_tetos(raiz)
    por_cenario = dados.get("teto_por_rodada_usd") or {}
    valor = por_cenario.get(cenario)
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor <= 0:
        raise ErroOrcamento(f"teto por rodada ausente para {cenario!r}")
    return float(valor)


def limite_cenario(raiz, cenario):
    """Piso de saldo disponivel para abrir o cenario.

    Nao e cota de gasto acumulado nem reserva: o valor e apenas a condicao
    minima de abertura. O limite de gasto e o teto cumulativo total de
    :func:`teto_cumulativo_total`.
    """
    if cenario not in PISO_POR_CENARIO:
        raise ErroOrcamento(f"cenario desconhecido: {cenario!r}")
    dados = ler_tetos(raiz)
    cumulativos = dados.get("tetos_cumulativos_usd") or {}
    chave = PISO_POR_CENARIO[cenario]
    valor = cumulativos.get(chave)
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor <= 0:
        raise ErroOrcamento(f"piso de abertura ausente: {chave}")
    return float(valor)


def teto_cumulativo_total(raiz=None):
    """Teto cumulativo total de gasto oficial da chave."""
    dados = ler_tetos(raiz)
    cumulativos = dados.get("tetos_cumulativos_usd") or {}
    valor = cumulativos.get(CHAVE_TETO_CUMULATIVO)
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor <= 0:
        raise ErroOrcamento(
            f"teto cumulativo total ausente: {CHAVE_TETO_CUMULATIVO}")
    return float(valor)


def eventos(raiz=None):
    caminho = caminho_ledger(raiz)
    if not caminho.is_file():
        return []
    registros = []
    try:
        for numero, linha in enumerate(
                caminho.read_text(encoding="utf-8").splitlines(), start=1):
            if not linha.strip():
                continue
            try:
                registro = json.loads(linha)
            except json.JSONDecodeError:
                raise ErroOrcamento(
                    f"linha invalida no livro: {numero}") from None
            if not isinstance(registro, dict):
                raise ErroOrcamento(f"linha {numero} nao e objeto")
            if registro.get("evento") not in EVENTOS:
                raise ErroOrcamento(
                    f"evento invalido na linha {numero}: {registro.get('evento')!r}")
            registros.append(registro)
    except OSError as e:
        raise ErroOrcamento(f"falha ao ler o livro: {type(e).__name__}") from None
    return registros


def custo_do_evento(registro):
    if registro.get("evento") not in EVENTOS_COM_CUSTO:
        return 0.0
    valor = registro.get("custo_usd")
    if valor is None:
        return 0.0
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor < 0:
        raise ErroOrcamento(f"custo invalido no livro: {valor!r}")
    return float(valor)


def gasto_oficial(raiz=None):
    return round(sum(custo_do_evento(registro)
                     for registro in eventos(raiz)), 9)


def gasto_por_cenario(raiz=None):
    totais = {}
    for registro in eventos(raiz):
        cenario = registro.get("cenario")
        if cenario:
            totais[cenario] = round(totais.get(cenario, 0.0)
                                    + custo_do_evento(registro), 9)
    return totais


def _ler_json(caminho):
    caminho = Path(caminho)
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroOrcamento(f"arquivo ausente: {caminho}") from None
    except (OSError, json.JSONDecodeError) as e:
        raise ErroOrcamento(
            f"arquivo ilegivel {caminho}: {type(e).__name__}") from None


def _num(valor, nome):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ErroOrcamento(f"{nome} nao numerico: {valor!r}")
    if valor < 0:
        raise ErroOrcamento(f"{nome} negativo: {valor!r}")
    return float(valor)


def carregar_observado(raiz=RAIZ):
    """Le o custo oficial observado e recusa estimativa como oficial."""
    caminho = Path(raiz) / "protocolo" / "custo-observado.json"
    dados = _ler_json(caminho)
    if dados.get("schema") != "tcc-harnesses/custo-observado/v1":
        raise ErroOrcamento(f"{caminho.name} com schema inesperado")
    total = _num((dados.get("totais") or {}).get("soma_usd"),
                 "total oficial observado")
    acumulado = _num((dados.get("acumulado") or {}).get("usd"),
                     "acumulado oficial")
    if abs(total - acumulado) > 1e-12:
        raise ErroOrcamento(
            f"{caminho.name}: total {total:.9f} difere do acumulado "
            f"{acumulado:.9f}")
    if not dados.get("fonte_sha256"):
        raise ErroOrcamento(f"{caminho.name} sem hash da fonte oficial")
    estimativa = dados.get("estimativa_9router") or {}
    if estimativa.get("eh_oficial"):
        raise ErroOrcamento(
            f"{caminho.name}: estimativa 9router nao pode ser marcada como "
            "oficial")
    return dados


def acumulado_runs(raiz=RAIZ, tetos=None):
    """Custo oficial conhecido das rodadas em ``runs/``.

    Custo nulo permanece nulo e nao entra no total oficial. A rodada aparece em
    ``pendentes`` com o teto apenas como referencia de provisionamento, exposto
    em ``usd_com_pendentes``. O portao usa ``usd``, o custo oficial conhecido.
    """
    tetos = tetos or ler_tetos(raiz)
    total = 0.0
    total_com_pendentes = 0.0
    rodadas = 0
    pendentes = []
    pasta = Path(raiz) / "runs"
    for caminho in sorted(pasta.glob("*/summary.json")):
        rodadas += 1
        try:
            dados = _ler_json(caminho)
        except ErroOrcamento as e:
            teto = max(float(v) for v in tetos["teto_por_rodada_usd"].values())
            total_com_pendentes += teto
            pendentes.append({"run_id": caminho.parent.name,
                              "motivo": str(e),
                              "custo_conservador_usd": teto})
            continue
        cenario = dados.get("cenario")
        custo = dados.get("custo_usd")
        if custo is None:
            teto = tetos["teto_por_rodada_usd"].get(cenario)
            if teto is None:
                teto = max(float(v) for v in tetos["teto_por_rodada_usd"].values())
            teto = float(teto)
            total_com_pendentes += teto
            pendentes.append({
                "run_id": dados.get("run_id") or caminho.parent.name,
                "motivo": dados.get("metodo_custo") or "custo oficial pendente",
                "custo_conservador_usd": teto,
            })
        else:
            valor = _num(custo, f"custo da rodada {caminho.parent.name}")
            total += valor
            total_com_pendentes += valor
    return {
        "usd": round(total, 12),
        "usd_com_pendentes": round(total_com_pendentes, 12),
        "rodadas": rodadas,
        "pendentes": pendentes,
        "fonte": ("summary.json das rodadas em runs/; custo oficial conhecido, "
                  "pendente listado e nao somado; teto apenas como limite"),
    }


def acumulado_atual(raiz=RAIZ, observado=None, tetos=None):
    """Acumulado oficial: corpus da etapa 1 mais as rodadas deste repositorio."""
    observado = observado or carregar_observado(raiz)
    tetos = tetos or ler_tetos(raiz)
    corpus = _num((observado.get("acumulado") or {}).get("usd"),
                  "acumulado do corpus")
    rodadas = acumulado_runs(raiz, tetos=tetos)
    return {
        "usd": round(corpus + rodadas["usd"], 12),
        "usd_com_pendentes": round(
            corpus + rodadas["usd_com_pendentes"], 12),
        "corpus_usd": round(corpus, 12),
        "corpus_fonte": (observado.get("acumulado") or {}).get("descricao"),
        "runs_usd": rodadas["usd"],
        "runs_usd_com_pendentes": rodadas["usd_com_pendentes"],
        "runs_rodadas": rodadas["rodadas"],
        "runs_pendentes": rodadas["pendentes"],
        "fonte": ("corpus oficial da etapa 1 + " + rodadas["fonte"]),
    }


def saldo_disponivel(raiz, cenario=None):
    """Saldo remanescente do teto cumulativo: total menos gasto conhecido.

    O cenario e aceito por compatibilidade da API e apenas validado; ele nao
    define cota, reserva por onda ou por repeticao. O mesmo saldo vale para
    qualquer etapa ainda nao aberta.
    """
    if cenario is not None and cenario not in PISO_POR_CENARIO:
        raise ErroOrcamento(f"cenario desconhecido: {cenario!r}")
    return round(teto_cumulativo_total(raiz) - gasto_oficial(raiz), 9)


def cabe_no_teto(raiz, cenario, custo):
    """Confere, nesta ordem, teto por rodada, piso do cenario e saldo.

    O saldo comparado e o remanescente do teto cumulativo total, nao o piso
    menos o gasto. Custo nulo ou pendente nao e somado ao total oficial.
    """
    teto = teto_rodada(raiz, cenario)
    if custo > teto:
        return False, f"custo US$ {custo:.6f} excede o teto por rodada US$ {teto:.2f}"
    piso = limite_cenario(raiz, cenario)
    saldo = saldo_disponivel(raiz, cenario)
    if saldo < piso:
        return False, (f"saldo remanescente US$ {saldo:.6f} menor que o piso "
                       f"de abertura US$ {piso:.2f}")
    if saldo < custo:
        return False, (f"saldo remanescente US$ {saldo:.6f} menor que o custo "
                       f"US$ {custo:.6f}")
    return True, ("dentro do teto por rodada, do piso de abertura e do saldo "
                  "remanescente do teto cumulativo")


def _validar_campos(evento, cenario, onda, custo_usd, custo_estimado_usd,
                    metodo):
    if evento not in EVENTOS:
        raise ErroOrcamento(f"evento invalido: {evento!r}")
    if cenario not in PISO_POR_CENARIO:
        raise ErroOrcamento(f"cenario invalido: {cenario!r}")
    if onda not in ("R1", "R2", "R3"):
        raise ErroOrcamento(f"onda invalida: {onda!r}")
    for nome, valor in (("custo_usd", custo_usd),
                        ("custo_estimado_usd", custo_estimado_usd)):
        if valor is None:
            continue
        if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor < 0:
            raise ErroOrcamento(f"{nome} invalido: {valor!r}")
    if metodo not in ("oficial_por_geracao", "estimativa_9router",
                      "nao_coletado"):
        raise ErroOrcamento(f"metodo invalido: {metodo!r}")
    if custo_usd is not None and metodo != "oficial_por_geracao":
        raise ErroOrcamento("custo oficial exige metodo oficial_por_geracao")


def registrar(raiz, evento, cenario, onda, run_id=None, custo_usd=None,
              custo_estimado_usd=None, metodo="nao_coletado", motivo=None,
              ts_utc=None):
    """Grava um evento e devolve a linha com o saldo recalculado."""
    raiz = Path(raiz)
    _validar_campos(evento, cenario, onda, custo_usd, custo_estimado_usd,
                    metodo)
    caminho = caminho_ledger(raiz)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with travar(caminho_trava(raiz)):
        anteriores = eventos(raiz)
        gasto = sum(custo_do_evento(registro) for registro in anteriores)
        if evento in EVENTOS_COM_CUSTO and custo_usd is not None:
            gasto += float(custo_usd)
        teto_cumulativo = teto_cumulativo_total(raiz)
        registro = {
            "ts_utc": ts_utc or agora_utc(),
            "evento": evento,
            "cenario": cenario,
            "onda": onda,
            "run_id": run_id,
            "custo_usd": custo_usd,
            "custo_estimado_usd": custo_estimado_usd,
            "metodo": metodo,
            "motivo": motivo,
            "saldo_apos_usd": round(teto_cumulativo - gasto, 9),
        }
        with caminho.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(registro, ensure_ascii=False,
                               sort_keys=True) + "\n")
    return registro


def conciliar(raiz, cenario, onda, run_id, custo_usd, motivo=None,
              ts_utc=None):
    """Registra custo oficial que chegou depois do fim da rodada."""
    return registrar(raiz, "conciliacao", cenario, onda, run_id=run_id,
                     custo_usd=custo_usd, metodo="oficial_por_geracao",
                     motivo=motivo, ts_utc=ts_utc)


def parar(raiz, cenario, onda, motivo, run_id=None, ts_utc=None):
    return registrar(raiz, "parada", cenario, onda, run_id=run_id,
                     motivo=motivo, ts_utc=ts_utc)


def incidente(raiz, cenario, onda, motivo, run_id=None, ts_utc=None):
    return registrar(raiz, "incidente", cenario, onda, run_id=run_id,
                     motivo=motivo, ts_utc=ts_utc)
