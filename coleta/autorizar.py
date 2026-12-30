"""Autorizacao de gasto vinculada a cenario, onda, fila, protocolo e tetos.

A autorizacao real e criada por ato externo ao ciclo de implementacao. Este
modulo apenas valida e consome o arquivo, de forma atomica e unica. O consumo
move o arquivo para ``runs/_autorizacoes/consumidas/`` com o hash no nome.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from . import fila as fila_mod
from . import orcamento

RAIZ = Path(__file__).resolve().parent.parent

VERSAO = "1.0"
ONDAS = ("R1", "R2", "R3")
CENARIOS = ("site", "jogo", "app")
CAMPOS = (
    "autorizacao_version", "cenario", "onda", "teto_por_rodada_usd",
    "teto_onda_usd", "teto_cumulativo_usd", "hash_fila", "hash_protocolo",
    "autorizado_em_utc", "valido_ate_utc", "texto", "consumida_em_utc",
)

ARQUIVOS_PROTOCOLO = (
    "protocolo/criterios-site.json",
    "protocolo/mapeamento-criterio-prompt.json",
    "protocolo/tetos.json",
    "protocolo/imagem.json",
    "protocolo/roteador.json",
    "protocolo/modelos-e-versoes.csv",
    "prompts/SHA256SUMS",
    "contrato/esquema.json",
    "coleta/manifest.schema.json",
)


class ErroAutorizacao(Exception):
    """Autorizacao ausente, vencida, consumida ou fora de escopo."""


def _hash_arquivo(caminho):
    digest = hashlib.sha256()
    with Path(caminho).open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            digest.update(bloco)
    return digest.hexdigest()


def hash_protocolo(raiz=None):
    """Hash dos arquivos congelados que definem a rodada."""
    raiz = Path(raiz or RAIZ)
    linhas = []
    for relativo in ARQUIVOS_PROTOCOLO:
        caminho = raiz / relativo
        if not caminho.is_file():
            raise ErroAutorizacao(f"arquivo de protocolo ausente: {relativo}")
        linhas.append(f"{relativo}:{_hash_arquivo(caminho)}")
    return hashlib.sha256("\n".join(linhas).encode("utf-8")).hexdigest()


def hash_fila(cenario, raiz=None):
    return fila_mod.hash_fila(cenario, raiz)


def _parse_utc(valor, nome):
    try:
        return datetime.strptime(str(valor), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except (TypeError, ValueError):
        raise ErroAutorizacao(f"{nome} invalido: {valor!r}") from None


def agora_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _numero(valor, nome, positivo=True):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ErroAutorizacao(f"{nome} invalido: {valor!r}")
    if positivo and valor <= 0:
        raise ErroAutorizacao(f"{nome} deve ser maior que zero")
    return float(valor)


def carregar(caminho):
    caminho = Path(caminho)
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroAutorizacao(f"autorizacao ausente: {caminho}") from None
    except json.JSONDecodeError as e:
        raise ErroAutorizacao(
            f"JSON invalido em {caminho.name}: {e.msg}") from None
    except OSError as e:
        raise ErroAutorizacao(
            f"falha ao ler {caminho.name}: {type(e).__name__}") from None
    if not isinstance(dados, dict):
        raise ErroAutorizacao("autorizacao nao e um objeto JSON")
    return dados


def validar(dados, raiz=None, linha=None, agora=None):
    """Valida a autorizacao contra fila, protocolo, tetos e livro.

    O teto cumulativo declarado e comparado ao teto cumulativo total, nao ao
    piso do cenario. O piso e condicao de abertura: exige-se saldo remanescente
    maior ou igual a ele, ao teto da onda e ao teto por rodada.
    """
    raiz = Path(raiz or RAIZ)
    if not isinstance(dados, dict):
        raise ErroAutorizacao("autorizacao nao e um objeto JSON")
    extras = sorted(set(dados) - set(CAMPOS) - {"hash_autorizacao", "_sha256"})
    faltando = [campo for campo in CAMPOS if campo not in dados]
    if faltando:
        raise ErroAutorizacao(
            "autorizacao sem campo obrigatorio: " + ", ".join(faltando))
    if extras:
        raise ErroAutorizacao(
            "autorizacao com campo nao previsto: " + ", ".join(extras))
    if dados["autorizacao_version"] != VERSAO:
        raise ErroAutorizacao(
            f"autorizacao_version {dados['autorizacao_version']!r} nao suportada")
    cenario = dados["cenario"]
    onda = dados["onda"]
    if cenario not in CENARIOS:
        raise ErroAutorizacao(f"cenario invalido: {cenario!r}")
    if onda not in ONDAS:
        raise ErroAutorizacao(f"onda invalida: {onda!r}")
    if not isinstance(dados["texto"], str) or not dados["texto"].strip():
        raise ErroAutorizacao("texto da autorizacao vazio")
    if dados["consumida_em_utc"] is not None:
        raise ErroAutorizacao("autorizacao ja consumida")

    teto_rodada = _numero(dados["teto_por_rodada_usd"], "teto_por_rodada_usd")
    teto_onda = _numero(dados["teto_onda_usd"], "teto_onda_usd")
    teto_cumulativo = _numero(dados["teto_cumulativo_usd"],
                              "teto_cumulativo_usd")
    try:
        teto_cenario = orcamento.teto_rodada(raiz, cenario)
        teto_total = orcamento.teto_cumulativo_total(raiz)
        piso = orcamento.limite_cenario(raiz, cenario)
        saldo = orcamento.saldo_disponivel(raiz, cenario)
    except orcamento.ErroOrcamento as e:
        raise ErroAutorizacao(str(e)) from None
    if teto_rodada > teto_cenario:
        raise ErroAutorizacao(
            f"teto por rodada US$ {teto_rodada:.2f} excede o teto por rodada "
            f"do cenario US$ {teto_cenario:.2f}")
    if teto_cumulativo > teto_total:
        raise ErroAutorizacao(
            f"teto cumulativo US$ {teto_cumulativo:.2f} excede o teto "
            f"cumulativo total US$ {teto_total:.2f}")
    if teto_onda > teto_cumulativo:
        raise ErroAutorizacao(
            "teto da onda excede o teto cumulativo")
    if saldo < piso:
        raise ErroAutorizacao(
            f"saldo remanescente US$ {saldo:.9f} menor que o piso de abertura "
            f"do cenario US$ {piso:.2f}")
    if teto_onda > saldo:
        raise ErroAutorizacao(
            f"teto da onda US$ {teto_onda:.2f} excede o saldo remanescente "
            f"US$ {saldo:.2f}")
    if teto_rodada > saldo:
        raise ErroAutorizacao(
            f"teto por rodada US$ {teto_rodada:.2f} excede o saldo "
            f"remanescente US$ {saldo:.2f}")

    try:
        hash_esperado = hash_fila(cenario, raiz)
    except fila_mod.ErroFila as e:
        raise ErroAutorizacao(str(e)) from None
    if dados["hash_fila"] != hash_esperado:
        raise ErroAutorizacao(
            "hash da fila diverge do arquivo versionado")
    if dados["hash_protocolo"] != hash_protocolo(raiz):
        raise ErroAutorizacao(
            "hash do protocolo diverge dos arquivos congelados")

    instante = (_parse_utc(agora, "agora") if agora
                else datetime.now(timezone.utc))
    autorizado = _parse_utc(dados["autorizado_em_utc"], "autorizado_em_utc")
    valido_ate = _parse_utc(dados["valido_ate_utc"], "valido_ate_utc")
    if autorizado > instante:
        raise ErroAutorizacao("autorizacao ainda nao vigente")
    if valido_ate < instante:
        raise ErroAutorizacao("autorizacao vencida")

    if linha is not None:
        if linha.get("cenario") != cenario or linha.get("onda") != onda:
            raise ErroAutorizacao(
                "autorizacao nao corresponde ao cenario e a onda da linha")
    return dados


def criar(caminho, cenario, onda, raiz=None, teto_por_rodada_usd=None,
          teto_onda_usd=None, teto_cumulativo_usd=None, texto=None,
          autorizado_em_utc=None, valido_ate_utc=None):
    """Cria autorizacao de teste. Em producao, o ato e externo ao agente."""
    raiz = Path(raiz or RAIZ)
    teto_rodada = (float(teto_por_rodada_usd) if teto_por_rodada_usd is not None
                   else orcamento.teto_rodada(raiz, cenario))
    saldo = orcamento.saldo_disponivel(raiz, cenario)
    cumulativo = (float(teto_cumulativo_usd)
                  if teto_cumulativo_usd is not None
                  else orcamento.teto_cumulativo_total(raiz))
    onda_teto = (float(teto_onda_usd) if teto_onda_usd is not None
                 else min(saldo, cumulativo))
    dados = {
        "autorizacao_version": VERSAO,
        "cenario": cenario,
        "onda": onda,
        "teto_por_rodada_usd": teto_rodada,
        "teto_onda_usd": onda_teto,
        "teto_cumulativo_usd": cumulativo,
        "hash_fila": hash_fila(cenario, raiz),
        "hash_protocolo": hash_protocolo(raiz),
        "autorizado_em_utc": autorizado_em_utc or agora_utc(),
        "valido_ate_utc": valido_ate_utc or "2099-12-31T23:59:59Z",
        "texto": texto or (f"Autorizo a coleta da onda {onda} do cenario "
                           f"{cenario} dentro dos tetos declarados."),
        "consumida_em_utc": None,
    }
    validar(dados, raiz)
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    return dados


def _hash_canonico(dados):
    limpo = {chave: valor for chave, valor in dados.items()
             if not chave.startswith("_")}
    texto = json.dumps(limpo, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"))
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def consumir(caminho, raiz=None, linha=None, agora=None):
    """Consome a autorizacao uma unica vez. Devolve ``(dados, sha256)``."""
    raiz = Path(raiz or RAIZ)
    caminho = Path(caminho)
    pasta_consumidas = raiz / "runs" / "_autorizacoes" / "consumidas"
    pasta_consumidas.mkdir(parents=True, exist_ok=True)
    trava = caminho.with_name(caminho.name + ".lock")
    with orcamento.travar(trava):
        dados = carregar(caminho)
        validar(dados, raiz, linha=linha, agora=agora)
        digest = _hash_canonico(dados)
        instante = agora or agora_utc()
        copia = dict(dados)
        copia["consumida_em_utc"] = instante
        copia["hash_autorizacao"] = digest
        destino = pasta_consumidas / (
            f"{caminho.stem}-{digest[:12]}.json")
        with destino.open("w", encoding="utf-8", newline="\n") as f:
            json.dump(copia, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        try:
            caminho.unlink()
        except OSError as e:
            raise ErroAutorizacao(
                f"falha ao consumir a autorizacao: {type(e).__name__}") from None
    return dados, digest


def consumida(caminho, raiz=None, digest=None):
    raiz = Path(raiz or RAIZ)
    pasta = raiz / "runs" / "_autorizacoes" / "consumidas"
    if digest:
        return (pasta / f"{Path(caminho).stem}-{digest[:12]}.json").is_file()
    return any(pasta.glob(f"{Path(caminho).stem}-*.json"))
