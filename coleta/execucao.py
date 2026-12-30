"""Execucao isolada em container: preparacao com npm ci e harness.

Sao dois containers por rodada. O preparo usa a rede com saida, nao recebe
chave e instala as dependencias no workspace. O harness usa a rede interna
``rede-experimento``, sem saida externa, e recebe apenas as variaveis
permitidas por nome. Os dois montam o mesmo workspace e um HOME proprio em
``/tmp/tcc-home``. Nenhum valor de chave entra no argv. Timeout sempre remove
o container pelo nome.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

TIMEOUT_PREPARACAO_S = 900
LIMITES = {
    "cpus": "2",
    "memory": "4g",
    "pids": "512",
}
REDE_PREPARACAO = "host"
REDE_HARNESS = "rede-experimento"
LABEL = "tcc-harnesses"


@dataclass
class Resultado:
    exit_code: int | None
    sinal: int | None
    duracao_s: float
    timeout: bool
    linhas_stdout: int = 0
    linhas_stderr: int = 0


def _uid_gid():
    if hasattr(os, "getuid"):
        return f"{os.getuid()}:{os.getgid()}"
    return None


def _base_args(run_id, imagem, workspace, home, config, sufixo, rede,
               uid_gid=None):
    workspace = str(Path(workspace).resolve())
    home = str(Path(home).resolve())
    config = str(Path(config).resolve())
    argv = [
        "docker", "run", "--rm",
        "--label", LABEL,
        "--name", f"{run_id}-{sufixo}",
        "--init",
        "--security-opt", "no-new-privileges",
        "--network", rede,
        "--cpus", LIMITES["cpus"],
        "--memory", LIMITES["memory"],
        "--pids-limit", LIMITES["pids"],
        "-v", f"{workspace}:/workspace",
        "-v", f"{home}:/tmp/tcc-home",
        "-v", f"{config}:/run/tcc:ro",
        "-w", "/workspace",
        "-e", "HOME=/tmp/tcc-home",
    ]
    usuario = uid_gid if uid_gid is not None else _uid_gid()
    if usuario:
        argv.extend(["--user", usuario])
    return argv


def argv_preparacao(run_id, imagem, workspace, home, config,
                    comando=None, uid_gid=None):
    argv = _base_args(run_id, imagem, workspace, home, config, "prep",
                      REDE_PREPARACAO, uid_gid=uid_gid)
    argv.extend([
        imagem,
        "/bin/sh", "-lc",
        comando or "node --version; npm --version; npm ci --no-audit --no-fund",
    ])
    return argv


def argv_harness(run_id, imagem, workspace, home, config, comando,
                 env_nomes, uid_gid=None):
    argv = _base_args(run_id, imagem, workspace, home, config, "run",
                      REDE_HARNESS, uid_gid=uid_gid)
    for nome in env_nomes:
        # Sem "=" o docker le o valor do ambiente do cliente. O argv nao
        # carrega o segredo.
        argv.extend(["-e", nome])
    argv.extend([imagem, "/bin/sh", "-lc", comando])
    return argv


def _bombear(fluxo, destino, redigir_fn, contador):
    total = 0
    with Path(destino).open("w", encoding="utf-8", newline="\n") as f:
        for bruto in iter(fluxo.readline, b""):
            total += 1
            texto = bruto.decode("utf-8", errors="replace")
            if redigir_fn is not None:
                texto, _ = redigir_fn(texto)
            f.write(texto)
            if texto and not texto.endswith("\n"):
                f.write("\n")
    contador.append(total)


def executar(argv, stdout_path, stderr_path, timeout, env=None, cwd=None,
             redigir_fn=None):
    """Executa ``argv`` e grava stdout/stderr separados, com redacao."""
    Path(stdout_path).parent.mkdir(parents=True, exist_ok=True)
    inicio = time.monotonic()
    try:
        processo = subprocess.Popen(
            argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, cwd=cwd, start_new_session=True)
    except OSError:
        Path(stdout_path).write_text("", encoding="utf-8")
        Path(stderr_path).write_text(
            "falha ao iniciar o processo\n", encoding="utf-8")
        return Resultado(None, None, round(time.monotonic() - inicio, 3),
                         False, 0, 1)
    contadores = {stdout_path: [], stderr_path: []}
    fios = [
        threading.Thread(target=_bombear,
                         args=(processo.stdout, stdout_path, redigir_fn,
                               contadores[stdout_path]), daemon=True),
        threading.Thread(target=_bombear,
                         args=(processo.stderr, stderr_path, redigir_fn,
                               contadores[stderr_path]), daemon=True),
    ]
    for fio in fios:
        fio.start()
    timeout_atingido = False
    try:
        exit_code = processo.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timeout_atingido = True
        try:
            os.killpg(os.getpgid(processo.pid), 9)
        except (OSError, AttributeError):
            processo.kill()
        try:
            exit_code = processo.wait(timeout=30)
        except subprocess.TimeoutExpired:
            exit_code = None
    for fio in fios:
        fio.join(timeout=30)
    for fluxo in (processo.stdout, processo.stderr):
        try:
            fluxo.close()
        except (AttributeError, OSError):
            pass
    duracao = round(time.monotonic() - inicio, 3)
    sinal = None
    if exit_code is not None and exit_code < 0:
        sinal = -exit_code
        exit_code = None
    return Resultado(
        exit_code=exit_code,
        sinal=sinal,
        duracao_s=duracao,
        timeout=timeout_atingido,
        linhas_stdout=(contadores[stdout_path][0]
                       if contadores[stdout_path] else 0),
        linhas_stderr=(contadores[stderr_path][0]
                       if contadores[stderr_path] else 0),
    )


def remover_conteiner(nome, timeout=60):
    try:
        subprocess.run(["docker", "rm", "-f", nome],
                       capture_output=True, timeout=timeout,
                       check=False)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def inspecionar_imagem(imagem, timeout=20):
    """Devolve o ID real (``sha256:...``) ou None."""
    try:
        processo = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", imagem],
            capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if processo.returncode != 0:
        return None
    valor = (processo.stdout or "").strip()
    return valor or None


def versoes_imagem(imagem, timeout=120):
    """Le versoes dos harnesses na imagem, sem rede e sem custo."""
    comando = ("node --version; npm --version; "
               "opencode --version; codex --version; claude --version")
    argv = [
        "docker", "run", "--rm", "--label", LABEL,
        "--network", "none", "--init",
        "--security-opt", "no-new-privileges",
        imagem, "/bin/sh", "-lc", comando,
    ]
    try:
        processo = subprocess.run(argv, capture_output=True, text=True,
                                  timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return {}
    if processo.returncode != 0:
        return {}
    versoes = {}
    for linha in (processo.stdout or "").splitlines():
        linha = linha.strip()
        if re.match(r"^v?[0-9]+\.[0-9]+\.[0-9]+", linha):
            versoes.setdefault("valores", []).append(linha)
    return versoes


def preparar_workspace(run_id, imagem, workspace, home, config, run_dir,
                       timeout=TIMEOUT_PREPARACAO_S, redigir_fn=None):
    """Roda npm ci no container de preparacao e registra o log."""
    workspace = Path(workspace)
    lockfile = workspace / "package-lock.json"
    lockfile_sha256 = None
    if lockfile.is_file():
        import hashlib
        digest = hashlib.sha256()
        with lockfile.open("rb") as f:
            for bloco in iter(lambda: f.read(1 << 20), b""):
                digest.update(bloco)
        lockfile_sha256 = digest.hexdigest()
    log = Path(run_dir) / "npm-ci.log"
    argv = argv_preparacao(run_id, imagem, workspace, home, config)
    resultado = executar(argv, log, log.with_name("npm-ci.stderr.log"),
                         timeout, redigir_fn=redigir_fn)
    texto = ""
    try:
        texto = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    node = _primeira_versao(texto, r"^v([0-9]+\.[0-9]+\.[0-9]+)$")
    npm = _primeira_versao(texto, r"^([0-9]+\.[0-9]+\.[0-9]+)$")
    ok = (resultado.exit_code == 0 and not resultado.timeout)
    remover_conteiner(f"{run_id}-prep")
    return {
        "ok": ok,
        "exit_code": resultado.exit_code,
        "duracao_s": resultado.duracao_s,
        "node_version": node,
        "npm_version": npm,
        "lockfile_sha256": lockfile_sha256,
        "timeout": resultado.timeout,
        "log": log,
    }


def _primeira_versao(texto, padrao):
    for linha in texto.splitlines():
        achado = re.match(padrao, linha.strip())
        if achado:
            return achado.group(1)
    return None


def executar_harness(run_id, imagem, workspace, home, config, comando, env,
                     timeout, run_dir, redigir_fn=None):
    """Executa o harness e devolve o resultado com os logs no run dir."""
    stdout = Path(run_dir) / "stdout.log"
    stderr = Path(run_dir) / "stderr.log"
    argv = argv_harness(run_id, imagem, workspace, home, config, comando,
                        env.keys())
    env_cli = dict(os.environ)
    env_cli.update(env)
    resultado = executar(argv, stdout, stderr, timeout, env=env_cli,
                         redigir_fn=redigir_fn)
    remover_conteiner(f"{run_id}-run")
    return {
        "exit_code": resultado.exit_code,
        "sinal": resultado.sinal,
        "duracao_s": resultado.duracao_s,
        "timeout": resultado.timeout,
        "linhas_stdout": resultado.linhas_stdout,
        "linhas_stderr": resultado.linhas_stderr,
        "stdout": stdout,
        "stderr": stderr,
    }


def contar_arquivos(diretorio):
    total = 0
    for raiz, pastas, arquivos in os.walk(diretorio):
        pastas[:] = [p for p in pastas if p not in ("node_modules", ".git",
                                                    "dist", "__pycache__",
                                                    "coverage")]
        total += len(arquivos)
    return total
