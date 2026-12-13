import concurrent.futures
import json
import tempfile
import unittest

from coleta import orcamento
from testes import apoio_coleta


class TestLivro(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = apoio_coleta.raiz_temporaria(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_saldo_inicial_do_cenario(self):
        self.assertEqual(orcamento.teto_cumulativo_total(self.raiz), 34.00)
        self.assertEqual(orcamento.limite_cenario(self.raiz, "site"), 5.50)
        for cenario in ("site",):
            self.assertEqual(
                orcamento.saldo_disponivel(self.raiz, cenario), 34.00)

    def test_inicio_e_fim_recalculam_saldo_do_teto_cumulativo(self):
        orcamento.registrar(self.raiz, "inicio", "site", "R1",
                            run_id="SITE-OPENCODE-GPT-6-LUNA-P1-R1")
        self.assertEqual(orcamento.saldo_disponivel(self.raiz, "site"), 34.00)
        registro = orcamento.registrar(
            self.raiz, "fim", "site", "R1",
            run_id="SITE-OPENCODE-GPT-6-LUNA-P1-R1", custo_usd=0.5,
            metodo="oficial_por_geracao")
        self.assertAlmostEqual(registro["saldo_apos_usd"], 33.5)
        self.assertAlmostEqual(orcamento.gasto_oficial(self.raiz), 0.5)
        self.assertAlmostEqual(
            orcamento.saldo_disponivel(self.raiz, "site"), 33.5)

    def test_saldo_remembrante_aceita_piso_de_5_50(self):
        orcamento.registrar(
            self.raiz, "fim", "jogo", "R1", run_id="LOTE-18",
            custo_usd=1.134071149, metodo="oficial_por_geracao")
        orcamento.conciliar(
            self.raiz, "site", "R1", "CORPUS-ETAPA-1", 0.603755795)
        self.assertAlmostEqual(orcamento.gasto_oficial(self.raiz), 1.737826944)
        self.assertAlmostEqual(
            orcamento.saldo_disponivel(self.raiz, "site"), 32.262173056,
            places=9)
        ok, motivo = orcamento.cabe_no_teto(self.raiz, "site", 0.70)
        self.assertTrue(ok, motivo)

    def test_piso_nao_e_cota_de_gasto(self):
        orcamento.registrar(self.raiz, "fim", "site", "R1", run_id="A",
                            custo_usd=28.0, metodo="oficial_por_geracao")
        self.assertAlmostEqual(
            orcamento.saldo_disponivel(self.raiz, "site"), 6.0)
        ok, motivo = orcamento.cabe_no_teto(self.raiz, "site", 0.70)
        self.assertTrue(ok, motivo)

    def test_recusa_quando_saldo_fica_abaixo_do_piso(self):
        orcamento.registrar(self.raiz, "fim", "site", "R1", run_id="A",
                            custo_usd=29.0, metodo="oficial_por_geracao")
        self.assertAlmostEqual(
            orcamento.saldo_disponivel(self.raiz, "site"), 5.0)
        ok, motivo = orcamento.cabe_no_teto(self.raiz, "site", 0.10)
        self.assertFalse(ok)
        self.assertIn("saldo remanescente", motivo)
        self.assertIn("piso", motivo)

    def test_sem_reserva_por_onda_ou_repeticao(self):
        orcamento.registrar(self.raiz, "autorizacao", "site", "R1")
        self.assertEqual(orcamento.saldo_disponivel(self.raiz, "site"), 34.00)
        orcamento.registrar(self.raiz, "inicio", "site", "R2")
        orcamento.registrar(self.raiz, "inicio", "site", "R3")
        self.assertEqual(orcamento.saldo_disponivel(self.raiz, "site"), 34.00)
        esperado = 34.0
        for onda in ("R1", "R2", "R3"):
            orcamento.registrar(self.raiz, "fim", "site", onda,
                                run_id=f"RUN-{onda}", custo_usd=0.5,
                                metodo="oficial_por_geracao")
            esperado -= 0.5
            self.assertAlmostEqual(
                orcamento.saldo_disponivel(self.raiz, "site"), esperado)
        self.assertAlmostEqual(orcamento.gasto_oficial(self.raiz), 1.5)
        for cenario in ("site",):
            self.assertAlmostEqual(
                orcamento.saldo_disponivel(self.raiz, cenario), 32.5)

    def test_estimativa_9router_nao_soma_no_saldo(self):
        orcamento.registrar(self.raiz, "fim", "site", "R1",
                            run_id="A", custo_usd=None,
                            custo_estimado_usd=0.25,
                            metodo="estimativa_9router")
        self.assertEqual(orcamento.gasto_oficial(self.raiz), 0.0)
        linhas = orcamento.eventos(self.raiz)
        self.assertEqual(linhas[0]["custo_estimado_usd"], 0.25)

    def test_conciliacao_soma_custo_posterior(self):
        orcamento.registrar(self.raiz, "fim", "site", "R1", run_id="A")
        orcamento.conciliar(self.raiz, "site", "R1", "A", 0.2)
        self.assertAlmostEqual(orcamento.gasto_oficial(self.raiz), 0.2)

    def test_teto_por_rodada_e_saldo(self):
        ok, motivo = orcamento.cabe_no_teto(self.raiz, "site", 0.7)
        self.assertTrue(ok, motivo)
        ok, motivo = orcamento.cabe_no_teto(self.raiz, "site", 0.71)
        self.assertFalse(ok)
        self.assertIn("teto por rodada", motivo)
        orcamento.registrar(self.raiz, "fim", "site", "R1", run_id="A",
                            custo_usd=29.0, metodo="oficial_por_geracao")
        ok, motivo = orcamento.cabe_no_teto(self.raiz, "site", 0.7)
        self.assertFalse(ok)
        self.assertIn("piso", motivo)

    def test_eventos_invalidos_recusam(self):
        with self.assertRaises(orcamento.ErroOrcamento):
            orcamento.registrar(self.raiz, "evento-x", "site", "R1")
        with self.assertRaises(orcamento.ErroOrcamento):
            orcamento.registrar(self.raiz, "fim", "site", "R9")
        with self.assertRaises(orcamento.ErroOrcamento):
            orcamento.registrar(self.raiz, "fim", "site", "R1",
                                custo_usd=1.0, metodo="nao_coletado")

    def test_livro_append_only_e_concorrente(self):
        def escrever(indice):
            return orcamento.registrar(
                self.raiz, "inicio", "site", "R1", run_id=f"RUN-{indice}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(escrever, range(20)))
        linhas = orcamento.eventos(self.raiz)
        self.assertEqual(len(linhas), 20)
        self.assertEqual(len({l["run_id"] for l in linhas}), 20)
        for linha in linhas:
            self.assertEqual(linha["evento"], "inicio")

    def test_parada_e_incidente_registrados(self):
        orcamento.parar(self.raiz, "site", "R1", "saldo insuficiente")
        orcamento.incidente(self.raiz, "site", "R1", "falha de rede")
        eventos = orcamento.eventos(self.raiz)
        self.assertEqual([e["evento"] for e in eventos],
                         ["parada", "incidente"])

    def test_leitura_de_linha_invalida(self):
        caminho = orcamento.caminho_ledger(self.raiz)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text("{quebrado}\n", encoding="utf-8")
        with self.assertRaises(orcamento.ErroOrcamento):
            orcamento.eventos(self.raiz)


class TestAcumuladoDeRodadas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = apoio_coleta.raiz_temporaria(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _rodada(self, nome, dados):
        pasta = self.raiz / "runs" / nome
        pasta.mkdir(parents=True)
        (pasta / "summary.json").write_text(
            json.dumps(dados), encoding="utf-8")

    def test_custo_nulo_fica_fora_do_total_oficial(self):
        self._rodada("JOGO-ANTERIOR-P2-R1", {
            "run_id": "JOGO-ANTERIOR-P2-R1",
            "cenario": "jogo",
            "custo_usd": 0.50,
        })
        self._rodada("APP-PENDENTE-P2-R1", {
            "run_id": "APP-PENDENTE-P2-R1",
            "cenario": "app",
            "custo_usd": None,
            "metodo_custo": "nao_coletado",
        })
        rodadas = orcamento.acumulado_runs(self.raiz)
        self.assertEqual(rodadas["usd"], 0.50)
        self.assertEqual(rodadas["usd_com_pendentes"], 4.00)
        self.assertEqual(len(rodadas["pendentes"]), 1)

        acumulado = orcamento.acumulado_atual(self.raiz)
        self.assertEqual(acumulado["corpus_usd"], 0.603755795)
        self.assertEqual(acumulado["runs_usd"], 0.50)
        self.assertEqual(acumulado["usd"], 1.103755795)
        self.assertEqual(acumulado["runs_usd_com_pendentes"], 4.00)
        self.assertEqual(acumulado["usd_com_pendentes"], 4.603755795)
        self.assertEqual(len(acumulado["runs_pendentes"]), 1)


if __name__ == "__main__":
    unittest.main()
