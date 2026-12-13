"""Verificacoes de pre-voo antes de uma rodada de coleta.

O pre-voo nao executa o harness e, em ``--dry-run``, nao abre rede nem inicia
processo algum. Cada verificacao vira um item com estado ``OK``, ``FALHA`` ou
``NAO VERIFICADO``; so ``FALHA`` impede a rodada. Item que o ambiente nao
permite observar fica ``NAO VERIFICADO``, nunca ``FALHA`` inventada.
"""

from __future__ import annotations

import csv
import json
import os
import platform
import shutil
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path

try:  # importado como pacote (testes e `python -m`)
    from . import ambiente, execucao
    from .adapters import ADAPTERS, HARNESSES, especificacao, obter
except ImportError:  # pragma: no cover - execucao direta do arquivo
    from coleta import ambiente, execucao  # type: ignore
    from coleta.adapters import ADAPTERS, HARNESSES, especificacao, obter  # type: ignore

RAIZ = Path(__file__).resolve().parent.parent

OK = "OK"
FALHA = "FALHA"
NAO_VERIFICADO = "NAO VERIFICADO"

CENARIOS = ("site", "jogo", "app")
REPETICOES = (1, 2, 3)
MIN_DISCO_GB = 5.0
IMAGEM_PADRAO = "tcc-harness:v1"
IMAGEM_ID_PADRAO = "sha256:7c5f78550c7ea85cb71a5a00023e32834ede2bec3e5762456c335dc2a8252d82"
ROTEADOR_HOST_PADRAO = "127.0.0.1"
ROTEADOR_PORTA_PADRAO = 20128
CENARIO_ANTERIOR = {"site": None, "jogo": "site", "app": "jogo"}

ITENS_ISOLAMENTO = ("daemon docker", "imagem do harness", "plataforma Linux",
                    "rede do harness")

TOTAL_EXECUCOES = 243

DIRETORIOS_ESTADO_HARNESS = (
    ".claude",
    ".claude.json",
    ".codex",
    ".codex.json",
    ".config/opencode",
    ".local/share/opencode",
    ".local/state/opencode",
)

IGNORAR_HASH = {"node_modules", "dist", ".git", "__pycache__", "coverage",
                "prompt.txt"}

TERMOS_NAO_CARIMBADOS = {"", "null", "none", "nan", "-"}

STATUS_COMPATIVEL = ("compativel", "sem_suporte_oficial")
STATUS_BLOQUEADO = ("incompativel", "nao_testado")


class ErroColeta(Exception):
    """Entrada invalida ou protocolo ausente; impede a rodada sem gasto."""


@dataclass(frozen=True)
class Item:
    nome: str
    estado: str
    motivo: str

    @property
    def falhou(self) -> bool:
        return self.estado == FALHA


# --------------------------------------------------------------------------- #
# Leitura do protocolo
# --------------------------------------------------------------------------- #
def ler_json(caminho):
    caminho = Path(caminho)
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErroColeta(f"arquivo ausente: {caminho}") from None
    except json.JSONDecodeError as e:
        raise ErroColeta(f"JSON invalido em {caminho}: {e.msg}") from None
    except OSError as e:
        raise ErroColeta(f"falha ao ler {caminho}: {type(e).__name__}") from None


def sha256_arquivo(caminho):
    import hashlib
    digest = hashlib.sha256()
    with Path(caminho).open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            digest.update(bloco)
    return digest.hexdigest()


def hash_arvore(diretorio):
    """SHA-256 estavel de uma arvore: caminho relativo e bytes de cada arquivo."""
    import hashlib
    diretorio = Path(diretorio)
    digest = hashlib.sha256()
    arquivos = [
        p for p in diretorio.rglob("*")
        if p.is_file() and not (set(p.relative_to(diretorio).parts) & IGNORAR_HASH)
    ]
    for caminho in sorted(arquivos, key=lambda p: p.relative_to(diretorio).as_posix()):
        relativo = caminho.relative_to(diretorio).as_posix()
        digest.update(relativo.encode("utf-8"))
        digest.update(b"\0")
        digest.update(caminho.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def normalizar_prompt(valor):
    texto = str(valor or "").strip().upper()
    if texto.startswith("P"):
        texto = texto[1:]
    if texto not in ("1", "2", "3"):
        raise ErroColeta(f"prompt invalido: {valor!r} (use P1, P2 ou P3)")
    return "P" + texto


def _indice_prompt(prompt):
    return int(prompt[1:])


def carregar_sha256sums(raiz):
    caminho = Path(raiz) / "prompts" / "SHA256SUMS"
    try:
        linhas = caminho.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        raise ErroColeta(f"arquivo ausente: {caminho}") from None
    except OSError as e:
        raise ErroColeta(f"falha ao ler {caminho}: {type(e).__name__}") from None
    somas = {}
    for linha in linhas:
        if not linha.strip():
            continue
        partes = linha.strip().split(None, 1)
        if len(partes) != 2:
            raise ErroColeta(f"linha invalida em prompts/SHA256SUMS: {linha!r}")
        digest, nome = partes
        somas[nome.strip().lstrip("*").replace("\\", "/")] = digest.lower()
    return somas


def resolver_prompt(raiz, cenario, prompt):
    prompt = normalizar_prompt(prompt)
    caminho = Path(raiz) / "prompts" / f"{cenario}-p{_indice_prompt(prompt)}.txt"
    if not caminho.is_file():
        raise ErroColeta(f"prompt ausente: {caminho}")
    try:
        conteudo = caminho.read_bytes()
        texto = conteudo.decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise ErroColeta(f"prompt ilegivel {caminho}: {type(e).__name__}") from None
    somas = carregar_sha256sums(raiz)
    chave = f"prompts/{caminho.name}"
    esperado = somas.get(chave)
    if esperado is None:
        raise ErroColeta(f"sem hash congelado para {chave} em prompts/SHA256SUMS")
    obtido = sha256_arquivo(caminho)
    if obtido != esperado:
        raise ErroColeta(
            f"prompt adulterado: {chave} tem sha256 {obtido}, "
            f"congelado {esperado}")
    return {
        "prompt": prompt,
        "arquivo": chave,
        "caminho": caminho,
        "texto": texto,
        "bytes": conteudo,
        "sha256": obtido,
    }


def carregar_modelos(raiz):
    caminho = Path(raiz) / "protocolo" / "modelos-e-versoes.csv"
    try:
        with caminho.open("r", encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        raise ErroColeta(f"arquivo ausente: {caminho}") from None
    except OSError as e:
        raise ErroColeta(f"falha ao ler {caminho}: {type(e).__name__}") from None


def validar_par(raiz, harness, modelo):
    """Valida harness x modelo contra o CSV de modelos e compatibilidade."""
    if harness not in ADAPTERS:
        raise ErroColeta(
            f"harness desconhecido: {harness!r} (use {', '.join(HARNESSES)})")
    modulo = obter(harness)
    alvo = str(modelo or "").strip()
    linhas = carregar_modelos(raiz)
    for linha in linhas:
        if (linha.get("harness") or "").strip() != modulo.NOME:
            continue
        if alvo in ((linha.get("modelo") or "").strip(),
                    (linha.get("rota") or "").strip()):
            return {
                "harness": harness,
                "harness_nome": modulo.NOME,
                "modelo": (linha.get("modelo") or "").strip(),
                "rota": (linha.get("rota") or "").strip(),
                "provedor": (linha.get("provedor") or "").strip(),
                "versao": (linha.get("versao") or "").strip(),
                "status_compatibilidade": (linha.get("status_compatibilidade")
                                           or "").strip(),
                "modelo_efetivo": (linha.get("modelo_efetivo") or "").strip(),
                "provedor_efetivo": (linha.get("provedor_efetivo") or "").strip(),
                "roteador": (linha.get("roteador") or "").strip(),
                "endpoint": (linha.get("endpoint") or "").strip(),
                "evidencia": (linha.get("evidencia") or "").strip(),
                "data_confirmacao": (linha.get("data_confirmacao") or "").strip(),
                "especificacao": especificacao(harness),
            }
    rotas = sorted({(linha.get("rota") or "").strip() for linha in linhas
                    if (linha.get("harness") or "").strip() == modulo.NOME})
    raise ErroColeta(
        f"par harness x modelo invalido: {modulo.NOME} x {modelo!r}; "
        f"rotas aceitas: {', '.join(rotas) or 'nenhuma'}")


def validar_criterios(raiz, cenario, prompt):
    prompt = normalizar_prompt(prompt)
    caminho = Path(raiz) / "protocolo" / f"criterios-{cenario}.json"
    dados = ler_json(caminho)
    if dados.get("cenario") != cenario:
        raise ErroColeta(
            f"{caminho.name} declara cenario {dados.get('cenario')!r}, "
            f"esperado {cenario!r}")
    criterios = dados.get("criterios") or []
    ids = [str(c.get("id") or "").strip() for c in criterios if isinstance(c, dict)]
    if len(criterios) != 10 or len(set(ids)) != 10 or "" in ids:
        raise ErroColeta(
            f"{caminho.name}: esperados 10 criterios com ids unicos; "
            f"encontrados {len(criterios)}")
    mapeamento = ler_json(Path(raiz) / "protocolo" / "mapeamento-criterio-prompt.json")
    por_prompt = (mapeamento.get("mapeamento") or {}).get(cenario) or {}
    mapeados = por_prompt.get(str(_indice_prompt(prompt)))
    if not isinstance(mapeados, list) or not mapeados:
        raise ErroColeta(
            f"mapeamento sem criterios para {cenario} x {prompt}")
    desconhecidos = [c for c in mapeados if c not in ids]
    if desconhecidos:
        raise ErroColeta(
            f"mapeamento {cenario} x {prompt} cita criterio inexistente: "
            f"{', '.join(map(str, desconhecidos))}")
    return {
        "criterios": ids,
        "mapeados": list(mapeados),
        "rubric_version": str(dados.get("rubric_version") or "").strip(),
    }


def versao_regua(raiz):
    """Versao de regua por cenario. A igualdade entre cenarios nao e exigida."""
    arquivos = sorted((Path(raiz) / "protocolo").glob("criterios-*.json"))
    if not arquivos:
        raise ErroColeta("nenhum protocolo/criterios-*.json encontrado")
    versoes = {}
    for caminho in arquivos:
        dados = ler_json(caminho)
        versao = str(dados.get("rubric_version") or "").strip()
        if not versao:
            raise ErroColeta(f"{caminho.name} sem rubric_version")
        versoes[caminho.name] = versao
    return versoes


def resolver_teto(raiz, cenario, teto_cli=None):
    dados = ler_json(Path(raiz) / "protocolo" / "tetos.json")
    por_cenario = dados.get("teto_por_rodada_usd") or {}
    valor = por_cenario.get(cenario)
    if not isinstance(valor, (int, float)) or isinstance(valor, bool) or valor <= 0:
        raise ErroColeta(f"teto do cenario {cenario!r} ausente ou invalido em protocolo/tetos.json")
    efetivo = float(valor)
    if teto_cli is not None:
        if isinstance(teto_cli, bool) or not isinstance(teto_cli, (int, float)) or teto_cli <= 0:
            raise ErroColeta(f"--teto invalido: {teto_cli!r} (use valor > 0)")
        efetivo = min(efetivo, float(teto_cli))
    return float(valor), efetivo


def projetar_custo(raiz):
    """Custo de referencia por execucao, derivado do teto cumulativo total.

    O valor nao e decisao do estudo: e apenas o teto cumulativo total dividido
    pelo numero de execucoes previstas, usado como referencia de sanidade na
    comparacao com o teto por rodada e com o saldo do ledger.
    """
    dados = ler_json(Path(raiz) / "protocolo" / "tetos.json")
    cumulativos = dados.get("tetos_cumulativos_usd") or {}
    total = cumulativos.get("total")
    if not isinstance(total, (int, float)) or isinstance(total, bool) or total <= 0:
        raise ErroColeta(
            "protocolo/tetos.json sem teto cumulativo total valido")
    return (round(float(total) / TOTAL_EXECUCOES, 6),
            "teto cumulativo total "
            f"{float(total):.2f} / {TOTAL_EXECUCOES} execucoes")


def carregar_imagem(raiz):
    caminho = Path(raiz) / "protocolo" / "imagem.json"
    try:
        dados = ler_json(caminho)
    except ErroColeta:
        return {"imagem": "tcc-harness", "tag": "v1",
                "referencia": IMAGEM_PADRAO, "id": IMAGEM_ID_PADRAO}
    imagem = str(dados.get("imagem") or "tcc-harness").strip()
    tag = str(dados.get("tag") or "v1").strip()
    identificador = str(dados.get("id") or "").strip()
    if not identificador:
        raise ErroColeta("protocolo/imagem.json sem id da imagem")
    return {"imagem": imagem, "tag": tag,
            "referencia": f"{imagem}:{tag}", "id": identificador}


def ler_roteador(raiz):
    caminho = Path(raiz) / "protocolo" / "roteador.json"
    host = ROTEADOR_HOST_PADRAO
    porta = ROTEADOR_PORTA_PADRAO
    if caminho.is_file():
        dados = ler_json(caminho)
        host = str(dados.get("host") or host)
        try:
            porta = int(dados.get("porta") or porta)
        except (TypeError, ValueError):
            raise ErroColeta("porta do roteador invalida") from None
    else:
        host = os.environ.get("TCC_ROTEADOR_HOST") or host
        try:
            porta = int(os.environ.get("TCC_ROTEADOR_PORTA") or porta)
        except ValueError:
            raise ErroColeta("TCC_ROTEADOR_PORTA nao numerica") from None
    return host, porta


# --------------------------------------------------------------------------- #
# Itens de pre-voo
# --------------------------------------------------------------------------- #
def item_imagem(modo, raiz=None):
    if raiz is None:
        raiz = RAIZ
    config = carregar_imagem(raiz)
    docker = shutil.which("docker")
    if docker is None:
        return Item("imagem do harness", NAO_VERIFICADO,
                    "docker ausente no host; imagem nao inspecionada")
    if modo != "real":
        return Item("imagem do harness", NAO_VERIFICADO,
                    f"dry-run: ID esperado {config['id'][:19]} nao consultado")
    try:
        proc = subprocess.run(
            [docker, "image", "inspect", "--format", "{{.Id}}",
             config["referencia"]],
            capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return Item("imagem do harness", FALHA,
                    f"docker nao respondeu ({type(e).__name__})")
    if proc.returncode != 0:
        return Item("imagem do harness", FALHA,
                    f"imagem {config['referencia']} ausente")
    obtido = (proc.stdout or "").strip()
    if obtido != config["id"]:
        return Item(
            "imagem do harness", FALHA,
            f"ID {obtido[:19]} difere do congelado {config['id'][:19]}")
    return Item("imagem do harness", OK,
                f"ID {config['id'][:19]} confere")


def item_daemon(modo):
    docker = shutil.which("docker")
    if docker is None:
        return Item("daemon docker", NAO_VERIFICADO,
                    "docker ausente no host; daemon nao consultado")
    if modo != "real":
        return Item("daemon docker", NAO_VERIFICADO,
                    "dry-run: daemon docker nao consultado")
    try:
        proc = subprocess.run([docker, "info"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return Item("daemon docker", NAO_VERIFICADO,
                    f"docker nao respondeu ({type(e).__name__})")
    if proc.returncode != 0:
        return Item("daemon docker", NAO_VERIFICADO,
                    "daemon docker indisponivel")
    return Item("daemon docker", OK, "daemon docker responde")


def item_plataforma():
    sistema = platform.system()
    if sistema != "Linux":
        return Item("plataforma Linux", NAO_VERIFICADO,
                    f"host {sistema or 'desconhecido'}; plataforma Linux nao confirmada")
    return Item("plataforma Linux", OK,
                f"host Linux ({platform.release()})")


def bloqueios_isolamento(itens):
    por_nome = {item.nome: item for item in itens}
    return [por_nome[nome] for nome in ITENS_ISOLAMENTO
            if nome in por_nome and por_nome[nome].estado != OK]


def item_versao_harness(par):
    if par is None:
        return Item("versao do harness", NAO_VERIFICADO,
                    "par invalido; versao nao resolvida")
    versao = par.get("versao") or ""
    if versao.strip().lower() in TERMOS_NAO_CARIMBADOS:
        return Item("versao do harness", FALHA,
                    "versao nao carimbada em protocolo/modelos-e-versoes.csv")
    return Item("versao do harness", OK,
                f"{par['harness_nome']} {versao}")


def item_compatibilidade(par, modo):
    if par is None:
        return Item("compatibilidade do par", FALHA, "par invalido")
    status = par.get("status_compatibilidade") or ""
    if modo != "real":
        return Item("compatibilidade do par", NAO_VERIFICADO,
                    f"dry-run: status {status or 'ausente'} nao bloqueia")
    if status not in STATUS_COMPATIVEL:
        return Item("compatibilidade do par", FALHA,
                    f"status {status or 'ausente'} recusa o modo real")
    if not par.get("evidencia"):
        return Item("compatibilidade do par", FALHA,
                    "evidencia de compatibilidade ausente")
    if not par.get("modelo_efetivo"):
        return Item("compatibilidade do par", FALHA,
                    "modelo_efetivo ausente no CSV")
    return Item("compatibilidade do par", OK,
                f"{status}; evidencia {par['evidencia']}")


def item_home():
    bruto = os.environ.get("HOME") or os.environ.get("USERPROFILE") or ""
    if not bruto:
        return Item("HOME limpo", NAO_VERIFICADO, "HOME/USERPROFILE nao definido")
    home = Path(bruto)
    if not home.is_dir():
        return Item("HOME limpo", FALHA, f"HOME nao existe: {home}")
    residuais = [nome for nome in DIRETORIOS_ESTADO_HARNESS
                 if (home / nome).exists()]
    if residuais:
        return Item(
            "HOME limpo", NAO_VERIFICADO,
            "estado global encontrado no host: " + ", ".join(residuais) +
            "; o container usa HOME proprio")
    return Item("HOME limpo", OK, "sem diretorios de estado conhecidos do harness")


def verificar_workspace(raiz, cenario, workspace):
    starter = Path(raiz) / "fixtures" / f"{cenario}-base"
    if not starter.is_dir():
        return Item("workspace = starter", FALHA, f"starter ausente: {starter}")
    try:
        hash_starter = hash_arvore(starter)
    except OSError as e:
        return Item("workspace = starter", FALHA,
                    f"starter ilegivel ({type(e).__name__})")
    if workspace is None:
        return Item(
            "workspace = starter", NAO_VERIFICADO,
            f"workspace ainda nao criado; hash do starter {hash_starter[:16]}")
    destino = Path(workspace)
    if not destino.is_dir():
        return Item("workspace = starter", FALHA, f"workspace ausente: {destino}")
    try:
        hash_workspace = hash_arvore(destino)
    except OSError as e:
        return Item("workspace = starter", FALHA,
                    f"workspace ilegivel ({type(e).__name__})")
    if hash_workspace != hash_starter:
        return Item(
            "workspace = starter", FALHA,
            f"hash {hash_workspace[:16]} difere do starter {hash_starter[:16]}")
    return Item("workspace = starter", OK, f"hash {hash_workspace[:16]} identico ao starter")


def item_roteador(modo, timeout=2.0, raiz=None):
    try:
        host, porta = ler_roteador(raiz or RAIZ)
    except ErroColeta as e:
        return Item("roteador alcancavel", FALHA, str(e))
    if modo != "real":
        return Item("roteador alcancavel", NAO_VERIFICADO,
                    f"dry-run: rede nao acessada ({host}:{porta} so em modo real)")
    try:
        with socket.create_connection((host, porta), timeout=timeout):
            return Item("roteador alcancavel", OK, f"{host}:{porta} aceita conexao")
    except OSError as e:
        return Item("roteador alcancavel", FALHA,
                    f"{host}:{porta} inalcancavel ({type(e).__name__})")


def item_rede(modo, raiz=RAIZ, timeout=30):
    """Confere a rede do harness e o roteador de dentro dela.

    A rede precisa existir como interna, o roteador precisa responder na URL
    configurada e a internet externa precisa falhar. O preparo usa outra rede
    e nao entra nesta verificacao.
    """
    if modo != "real":
        return Item("rede do harness", NAO_VERIFICADO,
                    "dry-run: rede do container nao consultada")
    docker = shutil.which("docker")
    if docker is None:
        return Item("rede do harness", NAO_VERIFICADO,
                    "docker ausente no host; rede nao consultada")
    try:
        interno = subprocess.run(
            [docker, "network", "inspect", execucao.REDE_HARNESS,
             "--format", "{{.Internal}}"],
            capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return Item("rede do harness", NAO_VERIFICADO,
                    f"docker nao respondeu ({type(e).__name__})")
    if interno.returncode != 0:
        return Item("rede do harness", FALHA,
                    f"rede {execucao.REDE_HARNESS} ausente")
    if (interno.stdout or "").strip().lower() not in ("true", "1"):
        return Item("rede do harness", FALHA,
                    f"rede {execucao.REDE_HARNESS} nao e interna")
    try:
        base = ambiente.ler_roteador(raiz)["base_url"]
        imagem = carregar_imagem(raiz)["referencia"]
    except (ambiente.ErroAmbiente, ErroColeta) as e:
        return Item("rede do harness", FALHA, str(e))
    rota_url = base.rstrip("/") + "/models"
    script = (
        'rota=$(curl -sS -m 5 -o /dev/null -w "%{http_code}" "'
        + rota_url + '" 2>/dev/null || true); '
        'net=$(curl -sS -m 5 -o /dev/null -w "%{http_code}" '
        '"https://registry.npmjs.org/" 2>/dev/null || true); '
        'printf "rota=%s net=%s\\n" "$rota" "$net"'
    )
    try:
        teste = subprocess.run(
            [docker, "run", "--rm", "--network", execucao.REDE_HARNESS,
             "--security-opt", "no-new-privileges", imagem,
             "/bin/sh", "-lc", script],
            capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return Item("rede do harness", NAO_VERIFICADO,
                    f"container de teste nao executou ({type(e).__name__})")
    if teste.returncode != 0:
        return Item("rede do harness", FALHA,
                    "container de teste nao executou")
    valores = {}
    for parte in (teste.stdout or "").split():
        if "=" in parte:
            chave, valor = parte.split("=", 1)
            valores[chave] = valor
    rota = valores.get("rota", "")
    net = valores.get("net", "")
    if rota in ("", "000"):
        return Item("rede do harness", FALHA,
                    f"roteador nao respondeu em {rota_url} de dentro da rede")
    if net not in ("", "000"):
        return Item("rede do harness", FALHA,
                    f"internet alcancavel de dentro da rede (HTTP {net})")
    return Item("rede do harness", OK,
                f"rede interna; roteador HTTP {rota}; internet bloqueada")


def item_conteineres(modo):
    if modo != "real":
        return Item("conteineres residuais", NAO_VERIFICADO,
                    "dry-run: nenhum processo docker executado")
    docker = shutil.which("docker")
    if docker is None:
        return Item("conteineres residuais", NAO_VERIFICADO,
                    "docker ausente no host")
    try:
        proc = subprocess.run([docker, "ps", "-q", "--filter", "label=tcc-harnesses"],
                              capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return Item("conteineres residuais", NAO_VERIFICADO,
                    f"docker nao respondeu ({type(e).__name__})")
    if proc.returncode != 0:
        return Item("conteineres residuais", NAO_VERIFICADO,
                    "daemon docker indisponivel")
    ids = [linha for linha in proc.stdout.splitlines() if linha.strip()]
    if ids:
        return Item("conteineres residuais", FALHA,
                    f"{len(ids)} conteiner(es) com label tcc-harnesses em execucao")
    return Item("conteineres residuais", OK,
                "nenhum conteiner do experimento em execucao")


def item_disco(raiz):
    try:
        livre_gb = shutil.disk_usage(str(raiz)).free / (1024 ** 3)
    except OSError as e:
        return Item("disco", FALHA, f"disco ilegivel ({type(e).__name__})")
    if livre_gb < MIN_DISCO_GB:
        return Item("disco", FALHA,
                    f"{livre_gb:.1f} GB livres; minimo {MIN_DISCO_GB:.1f} GB")
    return Item("disco", OK, f"{livre_gb:.1f} GB livres")


def item_teto(raiz, cenario, teto_cli, custo, saldo=None):
    try:
        teto_cenario, efetivo = resolver_teto(raiz, cenario, teto_cli)
    except ErroColeta as e:
        return Item("teto do cenario", FALHA, str(e))
    if custo is None:
        return Item("teto do cenario", NAO_VERIFICADO,
                    f"teto US$ {teto_cenario:.2f}; projecao nao calculada")
    if custo > efetivo:
        origem = "teto do cenario" if efetivo == teto_cenario else "--teto"
        return Item(
            "teto do cenario", FALHA,
            f"projecao US$ {custo:.6f} > {origem} US$ {efetivo:.2f}")
    if saldo is not None and saldo < custo:
        return Item(
            "teto do cenario", FALHA,
            f"projecao US$ {custo:.6f} > saldo remanescente do teto "
            f"cumulativo US$ {saldo:.2f}")
    detalhe = f"projecao US$ {custo:.6f} <= US$ {efetivo:.2f}"
    if saldo is not None:
        detalhe += f"; saldo remanescente US$ {saldo:.2f}"
    return Item("teto do cenario", OK, detalhe)


def item_rubric(raiz, cenario):
    try:
        caminho = Path(raiz) / "protocolo" / f"criterios-{cenario}.json"
        dados = ler_json(caminho)
        versao = str(dados.get("rubric_version") or "").strip()
    except ErroColeta as e:
        return Item("rubric_version", FALHA, str(e))
    if not versao:
        return Item("rubric_version", FALHA,
                    f"{caminho.name} sem rubric_version")
    return Item("rubric_version", OK, f"{cenario}={versao}")


def item_criterios(raiz, cenario, prompt):
    try:
        dados = validar_criterios(raiz, cenario, prompt)
    except ErroColeta as e:
        return Item("criterios x prompt", FALHA, str(e))
    return Item(
        "criterios x prompt", OK,
        f"{len(dados['criterios'])} criterios; {len(dados['mapeados'])} em {prompt}")


def _ler_gate(raiz, cenario):
    caminho = Path(raiz) / "protocolo" / "evidencias" / "gates" / f"{cenario}.json"
    if not caminho.is_file():
        return None, f"arquivo ausente: {caminho.name}"
    try:
        dados = ler_json(caminho)
    except ErroColeta as e:
        return None, str(e)
    if not isinstance(dados, dict):
        return None, "arquivo de portao nao e objeto JSON"
    return dados, None


def item_gate(raiz, cenario, modo):
    dados, erro = _ler_gate(raiz, cenario)
    if erro:
        estado = NAO_VERIFICADO if modo != "real" else FALHA
        return Item("portao do avaliador", estado, erro)
    faltando = [campo for campo in ("gate_minimo", "rubric_version",
                                    "avaliador_versao", "hash_referencia",
                                    "hash_negativa")
                if not dados.get(campo)]
    if faltando:
        return Item("portao do avaliador", FALHA,
                    "portao sem campo: " + ", ".join(faltando))
    if str(dados.get("gate_minimo")).upper() != "APTO":
        return Item("portao do avaliador", FALHA,
                    f"gate_minimo {dados.get('gate_minimo')!r} nao e APTO")
    return Item("portao do avaliador", OK,
                f"gate_minimo APTO; rubrica {dados.get('rubric_version')}")


def item_fechamento_anterior(raiz, cenario, modo):
    anterior = CENARIO_ANTERIOR.get(cenario)
    if anterior is None:
        return Item("cenario anterior fechado", OK,
                    "cenario 1 nao exige fechamento anterior")
    caminho = (Path(raiz) / "protocolo" / "evidencias" / "gates"
               / f"fechamento-{anterior}.json")
    if not caminho.is_file():
        estado = NAO_VERIFICADO if modo != "real" else FALHA
        return Item("cenario anterior fechado", estado,
                    f"arquivo ausente: {caminho.name}")
    try:
        dados = ler_json(caminho)
    except ErroColeta as e:
        return Item("cenario anterior fechado", FALHA, str(e))
    exigidos = ("coleta", "avaliacao", "validacao", "csv", "relatorio")
    faltando = []
    for campo in exigidos:
        valor = dados.get(campo)
        if not isinstance(valor, dict) or valor.get("aprovado") is not True:
            faltando.append(campo)
    if dados.get("fechado") is not True:
        faltando.append("fechado")
    if faltando:
        return Item("cenario anterior fechado", FALHA,
                    "fechamento incompleto: " + ", ".join(faltando))
    return Item("cenario anterior fechado", OK,
                f"{anterior} fechado com coleta, avaliacao, validacao, CSV e relatorio")


def executar(cenario, harness, modelo, prompt, repeticao, raiz=RAIZ,
             modo="dry-run", workspace=None, teto=None, custo_projetado=None,
             isolamento="docker"):
    """Roda todas as verificacoes e devolve a lista de itens."""
    raiz = Path(raiz)
    itens = []

    try:
        par = validar_par(raiz, harness, modelo)
    except ErroColeta:
        par = None

    itens.append(item_imagem(modo, raiz))
    if isolamento == "docker":
        itens.append(item_daemon(modo))
        itens.append(item_plataforma())
    itens.append(item_compatibilidade(par, modo))
    itens.append(item_gate(raiz, cenario, modo))
    itens.append(item_fechamento_anterior(raiz, cenario, modo))
    itens.append(item_versao_harness(par))
    itens.append(item_home())
    itens.append(verificar_workspace(raiz, cenario, workspace))

    try:
        info = resolver_prompt(raiz, cenario, prompt)
        itens.append(Item("prompt igual ao SHA256SUMS", OK,
                          f"{info['arquivo']} sha256 {info['sha256'][:16]}"))
    except ErroColeta as e:
        itens.append(Item("prompt igual ao SHA256SUMS", FALHA, str(e)))

    itens.append(item_roteador(modo, raiz=raiz))
    itens.append(item_rede(modo, raiz=raiz))
    itens.append(item_conteineres(modo))
    itens.append(item_disco(raiz))
    saldo = None
    try:
        from . import orcamento
        saldo = orcamento.saldo_disponivel(raiz, cenario)
    except Exception:  # livro ausente nao bloqueia o pre-voo
        saldo = None
    itens.append(item_teto(raiz, cenario, teto, custo_projetado, saldo=saldo))
    itens.append(item_rubric(raiz, cenario))
    itens.append(item_criterios(raiz, cenario, prompt))

    if par is None:
        try:
            validar_par(raiz, harness, modelo)
        except ErroColeta as e:
            itens.append(Item("par harness x modelo", FALHA, str(e)))
    else:
        itens.append(Item(
            "par harness x modelo", OK,
            f"{par['harness_nome']} x {par['rota']} ({par['provedor']})"))

    return itens


def ha_falha(itens):
    return any(item.falhou for item in itens)


def imprimir(itens):
    for item in itens:
        print(f"  [{item.estado}] {item.nome}: {item.motivo}")
