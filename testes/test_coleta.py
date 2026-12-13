import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coleta import (coletor, contrato, custo, executar_fila, fila,
                    orcamento, preflight)
from testes import apoio_coleta


def rodar(argv, raiz, **kwargs):
    saida, erro = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
        codigo = coletor.main(argv, raiz=Path(raiz), **kwargs)
    return codigo, saida.getvalue(), erro.getvalue()


class BaseColeta(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = apoio_coleta.raiz_temporaria(
            self.tmp.name, cenarios=("site",))
        apoio_coleta.gate(self.raiz, "site")
        apoio_coleta.fechamento(self.raiz, "site")
        self.segredos = apoio_coleta.segredos(
            self.raiz / "_segredos", valor="chave-" + "de-teste")

    def tearDown(self):
        self.tmp.cleanup()


class TestDryRun(BaseColeta):
    def test_243_dry_runs_cobrem_os_nove_pares(self):
        pares = {(l["harness"], l["rota"]) for l in fila.carregar("site",
                                                                 self.raiz)}
        vistos = set()
        for cenario in ("site",):
            linhas = fila.carregar(cenario, self.raiz)
            self.assertEqual(len(linhas), 81)
            for linha in linhas:
                codigo, saida, erro = rodar([
                    "--cenario", cenario, "--harness", linha["harness"],
                    "--modelo", linha["rota"], "--prompt", linha["prompt"],
                    "--repeticao", linha["repeticao"], "--dry-run"],
                    self.raiz)
                self.assertEqual(codigo, 0, erro)
                self.assertIn(linha["run_id"], saida)
                self.assertIn("resultado: APTO", saida)
                vistos.add((linha["harness"], linha["rota"]))
        self.assertEqual(len(vistos), 9)
        self.assertFalse((self.raiz / "runs").exists())

    def test_dry_run_mostra_o_que_nao_foi_verificado(self):
        codigo, saida, erro = rodar([
            "--cenario", "site", "--harness", "opencode",
            "--modelo", "gpt-6-luna", "--prompt", "P2",
            "--repeticao", "1", "--dry-run"], self.raiz)
        self.assertEqual(codigo, 0, erro)
        self.assertIn("[NAO VERIFICADO] imagem do harness", saida)
        self.assertIn("custo projetado", saida)


class TestRecusas(BaseColeta):
    def test_par_invalido(self):
        codigo, _, erro = rodar([
            "--cenario", "site", "--harness", "opencode",
            "--modelo", "modelo-inexistente", "--prompt", "P2",
            "--repeticao", "1", "--dry-run"], self.raiz)
        self.assertEqual(codigo, 2)
        self.assertIn("par harness x modelo invalido", erro)

    def test_prompt_adulterado(self):
        (self.raiz / "prompts" / "site-p2.txt").write_text(
            "adulterado\n", encoding="utf-8")
        codigo, _, erro = rodar([
            "--cenario", "site", "--harness", "opencode",
            "--modelo", "gpt-6-luna", "--prompt", "P2",
            "--repeticao", "1", "--dry-run"], self.raiz)
        self.assertEqual(codigo, 2)
        self.assertIn("adulterado", erro)

    def test_modo_real_exige_autorizacao(self):
        codigo, _, erro = rodar([
            "--cenario", "site", "--harness", "opencode",
            "--modelo", "gpt-6-luna", "--prompt", "P2",
            "--repeticao", "1", "--autorizo-gasto"], self.raiz)
        self.assertEqual(codigo, 2)
        self.assertIn("--autorizacao", erro)
        self.assertIn("--autorizo-gasto", erro)
        self.assertFalse((self.raiz / "runs").exists())

    def test_modo_real_recusa_isolamento_local(self):
        caminho, _ = apoio_coleta.autorizacao(self.raiz)
        codigo, _, erro = rodar([
            "--cenario", "site", "--harness", "opencode",
            "--modelo", "gpt-6-luna", "--prompt", "P2",
            "--repeticao", "1", "--isolamento", "local",
            "--autorizacao", str(caminho)], self.raiz)
        self.assertEqual(codigo, 2)
        self.assertIn("apenas --isolamento docker", erro)

    def test_recusa_por_teto_da_autorizacao(self):
        caminho, _ = apoio_coleta.autorizacao(
            self.raiz, teto_por_rodada_usd=0.001)
        codigo, _, erro = rodar([
            "--cenario", "site", "--harness", "opencode",
            "--modelo", "gpt-6-luna", "--prompt", "P2",
            "--repeticao", "1", "--autorizacao", str(caminho)],
            self.raiz,
            segredos=self.segredos,
            executores=apoio_coleta.executores_falsos(),
            preflight_itens=apoio_coleta.itens_ok())
        self.assertEqual(codigo, 2)
        self.assertIn("orcamento", erro.lower())

    def test_recusa_quando_saldo_fica_abaixo_do_piso(self):
        caminho, _ = apoio_coleta.autorizacao(self.raiz)
        orcamento.registrar(self.raiz, "fim", "site", "R1",
                            run_id="GASTO", custo_usd=29.0,
                            metodo="oficial_por_geracao")
        codigo, _, erro = rodar([
            "--cenario", "site", "--harness", "opencode",
            "--modelo", "gpt-6-luna", "--prompt", "P2",
            "--repeticao", "1", "--autorizacao", str(caminho)],
            self.raiz,
            segredos=self.segredos,
            executores=apoio_coleta.executores_falsos(),
            preflight_itens=apoio_coleta.itens_ok())
        self.assertEqual(codigo, 2)
        self.assertIn("piso", erro)
        self.assertIn("saldo", erro)
        self.assertFalse(
            (self.raiz / "runs" / "SITE-OPENCODE-GPT-6-LUNA-P2-R1").exists())

    def test_recusa_run_existente_sem_sobrescrever(self):
        caminho, dados = apoio_coleta.autorizacao(self.raiz)
        argv = ["--cenario", "site", "--harness", "opencode",
                "--modelo", "gpt-6-luna", "--prompt", "P2",
                "--repeticao", "1"]
        codigo, _, erro = rodar(
            argv + ["--autorizacao", str(caminho)], self.raiz,
            segredos=self.segredos,
            executores=apoio_coleta.executores_falsos(),
            preflight_itens=apoio_coleta.itens_ok())
        self.assertEqual(codigo, 0, erro)
        run_dir = self.raiz / "runs" / "SITE-OPENCODE-GPT-6-LUNA-P2-R1"
        antes = (run_dir / "summary.json").read_bytes()
        caminho2, _ = apoio_coleta.autorizacao(
            self.raiz, caminho=self.raiz / "runs" / "_autorizacoes"
            / "segunda.json")
        codigo, _, erro = rodar(
            argv + ["--autorizacao", str(caminho2)], self.raiz,
            segredos=self.segredos,
            executores=apoio_coleta.executores_falsos(),
            preflight_itens=apoio_coleta.itens_ok())
        self.assertEqual(codigo, 2)
        self.assertIn("ja existe", erro)
        self.assertEqual((run_dir / "summary.json").read_bytes(), antes)


class TestRodadaCompleta(BaseColeta):
    def _executar(self, harness="opencode", modelo="gpt-6-luna",
                  prompt="P2", status="completed", **kwargs):
        caminho, dados = apoio_coleta.autorizacao(self.raiz)
        executores = apoio_coleta.executores_falsos(status=status, **kwargs)
        codigo, saida, erro = rodar([
            "--cenario", "site", "--harness", harness,
            "--modelo", modelo, "--prompt", prompt, "--repeticao", "1",
            "--autorizacao", str(caminho)], self.raiz,
            segredos=self.segredos, executores=executores,
            preflight_itens=apoio_coleta.itens_ok())
        return codigo, saida, erro, executores, dados

    def test_saldo_remanescente_do_teto_cumulativo_abre_r1(self):
        orcamento.registrar(self.raiz, "fim", "site", "R1",
                            run_id="LOTE-18", custo_usd=1.134071149,
                            metodo="oficial_por_geracao")
        orcamento.conciliar(self.raiz, "site", "R1", "CORPUS-ETAPA-1",
                            0.603755795)
        codigo, _, erro, executores, _ = self._executar()
        self.assertEqual(codigo, 0, erro)
        self.assertEqual(executores["estado"]["harness"], 1)

    def test_uma_execucao_por_harness_produz_run_dir_completo(self):
        for harness in ("opencode", "codex", "claude-code"):
            with self.subTest(harness=harness):
                with tempfile.TemporaryDirectory() as tmp:
                    raiz = apoio_coleta.raiz_temporaria(tmp,
                                                        cenarios=("site",))
                    apoio_coleta.gate(raiz)
                    segredos = apoio_coleta.segredos(
                        raiz / "_segredos", valor="chave-" + harness)
                    caminho, dados = apoio_coleta.autorizacao(raiz)
                    executores = apoio_coleta.executores_falsos()
                    saida, erro = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(saida), \
                            contextlib.redirect_stderr(erro):
                        codigo = coletor.main([
                            "--cenario", "site", "--harness", harness,
                            "--modelo", "gpt-6-luna", "--prompt", "P2",
                            "--repeticao", "1",
                            "--autorizacao", str(caminho)], raiz=raiz,
                            segredos=segredos, executores=executores,
                            preflight_itens=apoio_coleta.itens_ok())
                    self.assertEqual(codigo, 0, erro.getvalue())
                    run_dir = raiz / "runs" / (
                        f"SITE-{harness.upper()}-GPT-6-LUNA-P2-R1")
                    for nome in ("prompt.txt", "stdout.log", "stderr.log",
                                 "events.jsonl", "events-summary.json",
                                 "summary.json", "manifest.json", "custo.json"):
                        self.assertTrue((run_dir / nome).is_file(), nome)
                    self.assertFalse((run_dir / "snapshot" / "prompt.txt")
                                     .exists())
                    summary = json.loads((run_dir / "summary.json").read_text(
                        encoding="utf-8"))
                    self.assertEqual(list(summary), list(contrato.CAMPOS_SUMMARY))
                    self.assertEqual(summary["status_execucao"], "completed")
                    self.assertEqual(summary["autonomia"], 100)
                    self.assertEqual(summary["custo_usd"], 0.01)
                    manifesto = json.loads((run_dir / "manifest.json").read_text(
                        encoding="utf-8"))
                    contrato.validar_manifesto(manifesto)
                    self.assertEqual(manifesto["run_id"], summary["run_id"])
                    self.assertTrue(manifesto["autorizacao_sha256"])

    def test_workspace_novo_por_rodada(self):
        for prompt in ("P1", "P2"):
            base = apoio_coleta.executores_falsos()

            def harness(**kwargs):
                resultado = base["harness"](**kwargs)
                (Path(kwargs["workspace"]) / "marca.txt").write_text(
                    kwargs["run_id"], encoding="utf-8")
                return resultado

            executores = dict(base)
            executores["harness"] = harness
            caminho, _ = apoio_coleta.autorizacao(self.raiz)
            codigo = coletor.main([
                "--cenario", "site", "--harness", "opencode",
                "--modelo", "gpt-6-luna", "--prompt", prompt,
                "--repeticao", "1", "--autorizacao", str(caminho)],
                raiz=self.raiz, segredos=self.segredos,
                executores=executores,
                preflight_itens=apoio_coleta.itens_ok())
            self.assertEqual(codigo, 0)
        primeira = (self.raiz / "runs" / "SITE-OPENCODE-GPT-6-LUNA-P1-R1"
                    / "snapshot" / "marca.txt").read_text(encoding="utf-8")
        segunda = (self.raiz / "runs" / "SITE-OPENCODE-GPT-6-LUNA-P2-R1"
                   / "snapshot" / "marca.txt").read_text(encoding="utf-8")
        self.assertIn("P1-R1", primeira)
        self.assertIn("P2-R1", segunda)

    def test_falha_de_npm_ci_nao_chama_harness(self):
        codigo, _, _, executores, _ = self._executar(erro_preparacao=True)
        self.assertEqual(codigo, 1)
        self.assertEqual(executores["estado"]["harness"], 0)
        run_dir = self.raiz / "runs" / "SITE-OPENCODE-GPT-6-LUNA-P2-R1"
        summary = json.loads((run_dir / "summary.json").read_text(
            encoding="utf-8"))
        self.assertEqual(summary["status_execucao"], "failed")
        self.assertIsNone(summary["autonomia"])
        self.assertIsNone(summary["custo_usd"])
        self.assertEqual(summary["metodo_custo"], "nao_coletado")
        self.assertIn("npm ci", summary["observacoes"])

    def test_falha_de_provedor_rotulada(self):
        codigo, _, _, _, _ = self._executar(
            status="failed", stderr="HTTP 429 Too Many Requests\n")
        self.assertEqual(codigo, 1)
        run_dir = self.raiz / "runs" / "SITE-OPENCODE-GPT-6-LUNA-P2-R1"
        summary = json.loads((run_dir / "summary.json").read_text(
            encoding="utf-8"))
        self.assertIn("provedor", summary["observacoes"])

    def test_sem_gen_id_para_rodada(self):
        caminho, _ = apoio_coleta.autorizacao(self.raiz)
        base = apoio_coleta.executores_falsos()

        def custo_sem_gen(**kwargs):
            return custo.montar_custo(
                kwargs["run_id"], kwargs["inicio_utc"], kwargs["fim_utc"],
                "openrouter", "nao_coletado", [], None, None, None, None,
                False, "gen_id nao capturado pelo hook do 9router na "
                "rodada; custo oficial indisponivel")

        executores = dict(base)
        executores["custo"] = custo_sem_gen
        codigo, _, erro = rodar([
            "--cenario", "site", "--harness", "opencode",
            "--modelo", "gpt-6-luna", "--prompt", "P2",
            "--repeticao", "1", "--autorizacao", str(caminho)],
            self.raiz, segredos=self.segredos, executores=executores,
            preflight_itens=apoio_coleta.itens_ok())
        self.assertEqual(codigo, 1)
        self.assertIn("gen_id nao capturado", erro)
        run_dir = self.raiz / "runs" / "SITE-OPENCODE-GPT-6-LUNA-P2-R1"
        summary = json.loads((run_dir / "summary.json").read_text(
            encoding="utf-8"))
        self.assertEqual(summary["status_execucao"], "completed")
        self.assertIsNone(summary["custo_usd"])
        self.assertEqual(summary["metodo_custo"], "nao_coletado")
        manifesto = json.loads((run_dir / "manifest.json").read_text(
            encoding="utf-8"))
        self.assertIn("gen_id nao capturado; custo oficial indisponivel",
                      manifesto["avisos"])

    def test_timeout_tem_autonomia_zero(self):
        codigo, _, _, _, _ = self._executar(status="timeout")
        self.assertEqual(codigo, 1)
        run_dir = self.raiz / "runs" / "SITE-OPENCODE-GPT-6-LUNA-P2-R1"
        summary = json.loads((run_dir / "summary.json").read_text(
            encoding="utf-8"))
        self.assertEqual(summary["status_execucao"], "timeout")
        self.assertEqual(summary["autonomia"], 0)
        manifesto = json.loads((run_dir / "manifest.json").read_text(
            encoding="utf-8"))
        self.assertEqual(manifesto["status_execucao"], "timeout")

    def test_nenhuma_escrita_fora_do_run_dir(self):
        canario = self.raiz / "canario.txt"
        canario.write_text("intacto\n", encoding="utf-8")
        antes = canario.read_bytes()
        self._executar()
        self.assertEqual(canario.read_bytes(), antes)
        runs = self.raiz / "runs"
        self.assertEqual(sorted(p.name for p in runs.iterdir()),
                         ["SITE-OPENCODE-GPT-6-LUNA-P2-R1", "_autorizacoes",
                          "_orcamento"])

    def test_segredo_nao_aparece_nos_artefatos(self):
        valor = self.segredos["roteador"]
        stdout = json.dumps({"type": "text",
                             "part": {"text": f"chave {valor}"}}) + "\n"
        codigo, _, _, _, _ = self._executar(stdout=stdout)
        self.assertEqual(codigo, 0)
        run_dir = self.raiz / "runs" / "SITE-OPENCODE-GPT-6-LUNA-P2-R1"
        for caminho in run_dir.rglob("*"):
            if caminho.is_file() and caminho.suffix in (".log", ".json",
                                                        ".jsonl", ".txt"):
                self.assertNotIn(valor, caminho.read_text(
                    encoding="utf-8", errors="ignore"), str(caminho))
        manifesto = json.loads((run_dir / "manifest.json").read_text(
            encoding="utf-8"))
        self.assertTrue(manifesto["redacao"]["aplicada"])


class TestParadaDaOnda(BaseColeta):
    def test_custo_ausente_para_a_onda(self):
        caminho, dados = apoio_coleta.autorizacao(self.raiz)
        primeira = fila.linhas_da_onda(
            fila.carregar("site", self.raiz), "R1")[0]
        base = apoio_coleta.executores_falsos()

        def custo_sem_gen(**kwargs):
            return custo.montar_custo(
                kwargs["run_id"], kwargs["inicio_utc"], kwargs["fim_utc"],
                "openrouter", "nao_coletado", [], None, None, None, None,
                False, "gen_id nao capturado pelo hook do 9router na "
                "rodada; custo oficial indisponivel")

        executores = dict(base)
        executores["custo"] = custo_sem_gen
        codigo = executar_fila.main(
            ["--cenario", "site", "--onda", "R1",
             "--autorizacao", str(caminho)],
            raiz=self.raiz, segredos=self.segredos, executores=executores,
            autorizacao=dados, preflight_itens=apoio_coleta.itens_ok())
        self.assertEqual(codigo, 2)

        paradas = [evento for evento in orcamento.eventos(self.raiz)
                   if evento.get("evento") == "parada"]
        self.assertTrue(paradas)
        self.assertEqual(paradas[-1]["motivo"],
                         "gen_id nao capturado; custo oficial ausente")
        self.assertEqual(paradas[-1]["run_id"], primeira["run_id"])

        status = executar_fila.ler_status(self.raiz)
        self.assertEqual(status[-1]["status"], "completed")
        self.assertEqual(status[-1]["exit_code"], 1)
        self.assertEqual(status[-1]["run_id"], primeira["run_id"])

        run_dir = self.raiz / "runs" / primeira["run_id"]
        summary = json.loads((run_dir / "summary.json").read_text(
            encoding="utf-8"))
        self.assertEqual(summary["status_execucao"], "completed")
        self.assertIsNone(summary["custo_usd"])
        self.assertEqual(summary["metodo_custo"], "nao_coletado")

        iniciadas = [pasta for pasta in (self.raiz / "runs").iterdir()
                     if pasta.is_dir() and pasta.name.startswith("SITE-")]
        self.assertEqual(len(iniciadas), 1)


class TestLimpezaDoSnapshot(unittest.TestCase):
    def test_limpeza_remove_ignorados_e_preserva_src(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp)
            (snapshot / "node_modules" / "pacote").mkdir(parents=True)
            (snapshot / "node_modules" / "pacote" / "index.js").write_text(
                "x\n", encoding="utf-8")
            (snapshot / "src").mkdir()
            (snapshot / "src" / "app.ts").write_text("y\n", encoding="utf-8")
            removidos = coletor.limpar_snapshot(snapshot)
            self.assertFalse((snapshot / "node_modules").exists())
            self.assertTrue((snapshot / "src" / "app.ts").is_file())
            self.assertEqual(removidos, ["node_modules"])


class TestPreflight(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = apoio_coleta.raiz_temporaria(self.tmp.name)
        # A raiz temporaria copia o protocolo inteiro, inclusive os fechamentos
        # reais; estes testes controlam a presenca do arquivo por conta propria.
        for herdado in (self.raiz / "protocolo" / "evidencias" / "gates").glob(
                "fechamento-*.json"):
            herdado.unlink()

    def tearDown(self):
        self.tmp.cleanup()

    def test_imagem_por_id_confere_e_recusa_divergente(self):
        with mock.patch("coleta.preflight.shutil.which", return_value="docker"):
            with mock.patch("subprocess.run") as run:
                run.return_value = mock.Mock(
                    returncode=0,
                    stdout="sha256:7c5f78550c7ea85cb71a5a00023e32834ede2bec3e5762456c335dc2a8252d82\n",
                    stderr="")
                item = preflight.item_imagem("real", self.raiz)
                self.assertEqual(item.estado, preflight.OK)
            with mock.patch("subprocess.run") as run:
                run.return_value = mock.Mock(
                    returncode=0, stdout="sha256:" + "0" * 64 + "\n",
                    stderr="")
                item = preflight.item_imagem("real", self.raiz)
                self.assertEqual(item.estado, preflight.FALHA)
                self.assertIn("difere", item.motivo)

    def test_portao_vermelho_recusa(self):
        apoio_coleta.gate(self.raiz, "site", aprovado=False)
        item = preflight.item_gate(self.raiz, "site", "real")
        self.assertEqual(item.estado, preflight.FALHA)
        self.assertIn("NAO APTO", item.motivo)

    def test_portao_ausente_no_dry_run_nao_quebra(self):
        # A raiz temporaria copia o protocolo real; o caso testado e a
        # ausencia do gate, entao ele e removido antes da chamada.
        (self.raiz / "protocolo" / "evidencias" / "gates" / "site.json").unlink(
            missing_ok=True)
        item = preflight.item_gate(self.raiz, "site", "dry-run")
        self.assertEqual(item.estado, preflight.NAO_VERIFICADO)

    def test_compatibilidade_nao_testado_recusa_real(self):
        caminho = self.raiz / "protocolo" / "modelos-e-versoes.csv"
        texto = caminho.read_text(encoding="utf-8")
        caminho.write_text(
            texto.replace("OpenCode,GPT-6 Luna,gpt-6-luna,OpenAI,1.18.34,compativel",
                          "OpenCode,GPT-6 Luna,gpt-6-luna,OpenAI,1.18.34,nao_testado"),
            encoding="utf-8")
        par = preflight.validar_par(self.raiz, "opencode", "gpt-6-luna")
        self.assertEqual(preflight.item_compatibilidade(par, "real").estado,
                         preflight.FALHA)
        self.assertEqual(preflight.item_compatibilidade(par, "dry-run").estado,
                         preflight.NAO_VERIFICADO)

    def test_rubrica_avaliada_por_cenario(self):
        caminho = self.raiz / "protocolo" / "criterios-site.json"
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        dados["rubric_version"] = "9.9"
        caminho.write_text(json.dumps(dados), encoding="utf-8")
        item = preflight.item_rubric(self.raiz, "site")
        self.assertEqual(item.estado, preflight.OK)
        self.assertIn("9.9", item.motivo)

    def test_conteiner_residual_recusa(self):
        with mock.patch("coleta.preflight.shutil.which", return_value="docker"):
            with mock.patch("subprocess.run") as run:
                run.return_value = mock.Mock(returncode=0,
                                             stdout="abc123\n", stderr="")
                item = preflight.item_conteineres("real")
        self.assertEqual(item.estado, preflight.FALHA)
        self.assertIn("tcc-harnesses", item.motivo)

    def test_rede_do_harness_confere_roteador_e_bloqueio(self):
        with mock.patch("coleta.preflight.shutil.which", return_value="docker"):
            with mock.patch("subprocess.run") as run:
                run.side_effect = [
                    mock.Mock(returncode=0, stdout="true\n", stderr=""),
                    mock.Mock(returncode=0,
                              stdout="rota=307 net=000\n", stderr=""),
                ]
                item = preflight.item_rede("real", self.raiz)
        self.assertEqual(item.estado, preflight.OK, item.motivo)
        self.assertIn("307", item.motivo)
        self.assertIn("bloqueada", item.motivo)

    def test_rede_do_harness_recusa_internet(self):
        with mock.patch("coleta.preflight.shutil.which", return_value="docker"):
            with mock.patch("subprocess.run") as run:
                run.side_effect = [
                    mock.Mock(returncode=0, stdout="true\n", stderr=""),
                    mock.Mock(returncode=0,
                              stdout="rota=307 net=200\n", stderr=""),
                ]
                item = preflight.item_rede("real", self.raiz)
        self.assertEqual(item.estado, preflight.FALHA)
        self.assertIn("internet", item.motivo)

    def test_rede_do_harness_recusa_rede_nao_interna(self):
        with mock.patch("coleta.preflight.shutil.which", return_value="docker"):
            with mock.patch("subprocess.run") as run:
                run.return_value = mock.Mock(returncode=0,
                                             stdout="false\n", stderr="")
                item = preflight.item_rede("real", self.raiz)
        self.assertEqual(item.estado, preflight.FALHA)
        self.assertIn("nao e interna", item.motivo)

    def test_rede_do_harness_no_dry_run(self):
        item = preflight.item_rede("dry-run", self.raiz)
        self.assertEqual(item.estado, preflight.NAO_VERIFICADO)

    def test_run_id_com_travessia_e_recusado_pelo_padrao(self):
        self.assertIsNone(contrato.PADRAO_RUN_ID.match("../RUN-R1"))
        self.assertIsNone(contrato.PADRAO_RUN_ID.match("RUN/R1"))
        self.assertIsNotNone(
            contrato.PADRAO_RUN_ID.match("SITE-OPENCODE-GPT-6-LUNA-P2-R1"))


if __name__ == "__main__":
    unittest.main()
