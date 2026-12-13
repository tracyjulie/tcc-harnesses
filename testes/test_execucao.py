import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coleta import ambiente, execucao


class TestArgv(unittest.TestCase):
    def test_preparacao_tem_limites_e_montagens(self):
        argv = execucao.argv_preparacao(
            "RUN", "tcc-harness:v1", Path("/tmp/ws"), Path("/tmp/home"),
            Path("/tmp/config"), uid_gid="1000:1000")
        self.assertEqual(argv[:3], ["docker", "run", "--rm"])
        self.assertIn("--label", argv)
        self.assertIn("tcc-harnesses", argv)
        self.assertIn("--name", argv)
        self.assertIn("RUN-prep", argv)
        self.assertIn("--init", argv)
        self.assertIn("no-new-privileges", argv)
        self.assertIn("--cpus", argv)
        self.assertIn("--memory", argv)
        self.assertIn("--pids-limit", argv)
        indice = argv.index("--network")
        self.assertEqual(argv[indice + 1], execucao.REDE_PREPARACAO)
        self.assertEqual(argv[indice + 1], "host")
        self.assertIn("HOME=/tmp/tcc-home", argv)
        self.assertIn("/workspace", argv)
        self.assertTrue(any(item.endswith(":/tmp/tcc-home") for item in argv))
        self.assertTrue(any(":/run/tcc:ro" in item for item in argv))
        self.assertIn("npm ci", argv[-1])

    def test_harness_passa_segredo_apenas_por_nome(self):
        segredo = "valor-" + "secreto-do-teste"
        argv = execucao.argv_harness(
            "RUN", "imagem", Path("/tmp/ws"), Path("/tmp/home"),
            Path("/tmp/config"), "comando", ["TCC_ROTEADOR_KEY"],
            uid_gid="1000:1000")
        texto = " ".join(argv)
        self.assertIn("-e TCC_ROTEADOR_KEY", texto)
        self.assertNotIn(segredo, texto)
        self.assertIn("RUN-run", argv)
        indice = argv.index("--network")
        self.assertEqual(argv[indice + 1], execucao.REDE_HARNESS)
        self.assertEqual(argv[indice + 1], "rede-experimento")

    def test_rede_do_preparo_e_do_harness_sao_distintas(self):
        preparo = execucao.argv_preparacao(
            "RUN", "imagem", Path("/tmp/ws"), Path("/tmp/home"),
            Path("/tmp/config"), uid_gid="1000:1000")
        harness = execucao.argv_harness(
            "RUN", "imagem", Path("/tmp/ws"), Path("/tmp/home"),
            Path("/tmp/config"), "comando", [], uid_gid="1000:1000")
        rede_preparo = preparo[preparo.index("--network") + 1]
        rede_harness = harness[harness.index("--network") + 1]
        self.assertEqual(rede_preparo, "host")
        self.assertEqual(rede_harness, "rede-experimento")
        self.assertNotEqual(rede_preparo, rede_harness)

    def test_sem_uid_nao_inventa_usuario(self):
        argv = execucao.argv_harness(
            "RUN", "imagem", Path("/tmp/ws"), Path("/tmp/home"),
            Path("/tmp/config"), "comando", [], uid_gid=False)
        self.assertNotIn("--user", argv)

    def test_especificacao_dos_adaptadores(self):
        from coleta.adapters import especificacao
        for harness in ("opencode", "codex", "claude-code"):
            with self.subTest(harness=harness):
                spec = especificacao(harness)
                self.assertTrue(spec.get("endpoint"))
                self.assertTrue(spec.get("comando_versao"))
                self.assertTrue(spec.get("formato_eventos"))


class TestExecutar(unittest.TestCase):
    def test_captura_stdout_stderr_e_codigo(self):
        with tempfile.TemporaryDirectory() as tmp:
            saida = Path(tmp) / "out.log"
            erro = Path(tmp) / "err.log"
            resultado = execucao.executar(
                ["sh", "-c", "printf 'ok\\n'; printf 'falha\\n' >&2"],
                saida, erro, timeout=10)
            self.assertEqual(resultado.exit_code, 0)
            self.assertFalse(resultado.timeout)
            self.assertEqual(saida.read_text(encoding="utf-8"), "ok\n")
            self.assertEqual(erro.read_text(encoding="utf-8"), "falha\n")

    def test_redige_segredo_antes_de_gravar(self):
        segredo = "valor-" + "sensivel-do-teste"
        with tempfile.TemporaryDirectory() as tmp:
            saida = Path(tmp) / "out.log"
            erro = Path(tmp) / "err.log"
            execucao.executar(
                ["sh", "-c", f"printf '{segredo}\\n'"],
                saida, erro, timeout=10,
                redigir_fn=lambda texto: ambiente.redigir(texto, [segredo]))
            self.assertNotIn(segredo, saida.read_text(encoding="utf-8"))
            self.assertIn("[REDIGIDO]", saida.read_text(encoding="utf-8"))

    def test_timeout_mata_processo(self):
        with tempfile.TemporaryDirectory() as tmp:
            resultado = execucao.executar(
                ["sh", "-c", "sleep 5"], Path(tmp) / "out.log",
                Path(tmp) / "err.log", timeout=0.2)
            self.assertTrue(resultado.timeout)
            self.assertLess(resultado.duracao_s, 4.0)

    def test_comando_inexistente_vira_falha(self):
        with tempfile.TemporaryDirectory() as tmp:
            resultado = execucao.executar(
                ["comando-que-nao-existe-xyz"], Path(tmp) / "out.log",
                Path(tmp) / "err.log", timeout=5)
            self.assertIsNone(resultado.exit_code)
            self.assertIn("falha ao iniciar",
                          (Path(tmp) / "err.log").read_text(encoding="utf-8"))


class TestPreparacao(unittest.TestCase):
    def test_npm_ci_registra_versoes_e_lockfile(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            workspace.mkdir()
            (workspace / "package-lock.json").write_text(
                '{"lockfileVersion": 3}\n', encoding="utf-8")

            def falso(argv, stdout_path, stderr_path, timeout, **kwargs):
                Path(stdout_path).write_text(
                    "v22.23.5\n10.9.9\nadded 10 packages\n",
                    encoding="utf-8")
                Path(stderr_path).write_text("", encoding="utf-8")
                return execucao.Resultado(0, None, 1.0, False, 3, 0)

            with mock.patch("coleta.execucao.executar", side_effect=falso), \
                    mock.patch("coleta.execucao.remover_conteiner",
                               return_value=True) as remover:
                dados = execucao.preparar_workspace(
                    "RUN", "imagem", workspace, Path(tmp) / "home",
                    Path(tmp) / "config", Path(tmp))
            self.assertTrue(dados["ok"])
            self.assertEqual(dados["node_version"], "22.23.5")
            self.assertEqual(dados["npm_version"], "10.9.9")
            self.assertIsNotNone(dados["lockfile_sha256"])
            self.assertTrue((Path(tmp) / "npm-ci.log").is_file())
            remover.assert_called_with("RUN-prep")

    def test_falha_de_npm_ci_nao_e_sucesso(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            workspace.mkdir()
            (workspace / "package-lock.json").write_text("{}\n",
                                                         encoding="utf-8")

            def falso(argv, stdout_path, stderr_path, timeout, **kwargs):
                Path(stdout_path).write_text("", encoding="utf-8")
                Path(stderr_path).write_text("erro\n", encoding="utf-8")
                return execucao.Resultado(1, None, 1.0, False, 0, 1)

            with mock.patch("coleta.execucao.executar", side_effect=falso), \
                    mock.patch("coleta.execucao.remover_conteiner"):
                dados = execucao.preparar_workspace(
                    "RUN", "imagem", workspace, Path(tmp) / "home",
                    Path(tmp) / "config", Path(tmp))
            self.assertFalse(dados["ok"])
            self.assertEqual(dados["exit_code"], 1)


class TestHarness(unittest.TestCase):
    def test_timeout_remove_conteiner(self):
        with tempfile.TemporaryDirectory() as tmp:
            def falso(argv, stdout_path, stderr_path, timeout, **kwargs):
                Path(stdout_path).write_text("", encoding="utf-8")
                Path(stderr_path).write_text("", encoding="utf-8")
                return execucao.Resultado(None, 9, 0.1, True, 0, 0)

            with mock.patch("coleta.execucao.executar", side_effect=falso), \
                    mock.patch("coleta.execucao.remover_conteiner",
                               return_value=True) as remover:
                dados = execucao.executar_harness(
                    "RUN", "imagem", Path(tmp), Path(tmp), Path(tmp),
                    "comando", {"X": "1"}, 1, Path(tmp))
            self.assertTrue(dados["timeout"])
            remover.assert_called_once_with("RUN-run")

    def test_inspecao_de_imagem(self):
        with mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess(
                [], 0, stdout="sha256:" + "a" * 64 + "\n", stderr="")
            self.assertEqual(execucao.inspecionar_imagem("imagem"),
                             "sha256:" + "a" * 64)
        with mock.patch("subprocess.run",
                        return_value=subprocess.CompletedProcess(
                            [], 1, stdout="", stderr="erro")):
            self.assertIsNone(execucao.inspecionar_imagem("imagem"))

    def test_versoes_da_imagem(self):
        saida = "v22.23.5\n10.9.9\n1.18.34\ncodex-cli 0.160.0\n"
        with mock.patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess(
                [], 0, stdout=saida, stderr="")
            versoes = execucao.versoes_imagem("imagem")
        self.assertIn("v22.23.5", versoes.get("valores", []))

    def test_contar_arquivos_ignora_node_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "a.txt").write_text("a", encoding="utf-8")
            (raiz / "src").mkdir()
            (raiz / "src" / "b.ts").write_text("b", encoding="utf-8")
            (raiz / "node_modules").mkdir()
            (raiz / "node_modules" / "c.js").write_text("c",
                                                        encoding="utf-8")
            self.assertEqual(execucao.contar_arquivos(raiz), 2)


if __name__ == "__main__":
    unittest.main()
