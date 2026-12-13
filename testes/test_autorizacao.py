import concurrent.futures
import json
import tempfile
import unittest
from pathlib import Path

from coleta import autorizar, orcamento
from testes import apoio_coleta


class BaseAutorizacao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = apoio_coleta.raiz_temporaria(self.tmp.name)
        self.caminho = (self.raiz / "runs" / "_autorizacoes" / "site-R1.json")

    def tearDown(self):
        self.tmp.cleanup()

    def criar(self, **kwargs):
        return autorizar.criar(self.caminho, "site", "R1", raiz=self.raiz,
                               **kwargs)

    def ler(self):
        return json.loads(self.caminho.read_text(encoding="utf-8"))

    def gravar(self, dados):
        self.caminho.write_text(json.dumps(dados), encoding="utf-8")


class TestCriacaoEValidacao(BaseAutorizacao):
    def test_criar_e_validar(self):
        dados = self.criar()
        self.assertTrue(self.caminho.is_file())
        self.assertEqual(dados["cenario"], "site")
        self.assertEqual(dados["onda"], "R1")
        self.assertIsNone(dados["consumida_em_utc"])
        autorizar.validar(dados, self.raiz)

    def test_recusa_teto_por_rodada_acima_do_cenario(self):
        with self.assertRaises(autorizar.ErroAutorizacao):
            self.criar(teto_por_rodada_usd=1.0)

    def test_recusa_hash_de_fila_divergente(self):
        self.criar()
        dados = self.ler()
        dados["hash_fila"] = "0" * 64
        self.gravar(dados)
        with self.assertRaises(autorizar.ErroAutorizacao):
            autorizar.validar(dados, self.raiz)

    def test_recusa_hash_de_protocolo_divergente(self):
        self.criar()
        dados = self.ler()
        dados["hash_protocolo"] = "0" * 64
        self.gravar(dados)
        with self.assertRaises(autorizar.ErroAutorizacao):
            autorizar.validar(dados, self.raiz)

    def test_recusa_vencida(self):
        self.criar()
        dados = self.ler()
        dados["autorizado_em_utc"] = "2026-01-01T00:00:00Z"
        dados["valido_ate_utc"] = "2026-01-02T00:00:00Z"
        self.gravar(dados)
        with self.assertRaises(autorizar.ErroAutorizacao):
            autorizar.validar(dados, self.raiz, agora="2026-01-03T00:00:00Z")

    def test_recusa_texto_vazio(self):
        dados = self.criar()
        dados["texto"] = "   "
        with self.assertRaises(autorizar.ErroAutorizacao):
            autorizar.validar(dados, self.raiz)

    def test_recusa_campo_extra(self):
        dados = self.criar()
        dados["extra"] = 1
        with self.assertRaises(autorizar.ErroAutorizacao):
            autorizar.validar(dados, self.raiz)

    def test_recusa_linha_de_outra_onda(self):
        dados = self.criar()
        linha = {"cenario": "site", "onda": "R2"}
        with self.assertRaises(autorizar.ErroAutorizacao):
            autorizar.validar(dados, self.raiz, linha=linha)

    def test_recusa_teto_da_onda_acima_do_saldo(self):
        dados = self.criar()
        dados["teto_onda_usd"] = 99.0
        with self.assertRaises(autorizar.ErroAutorizacao):
            autorizar.validar(dados, self.raiz)


class TestPisoDeSaldo(BaseAutorizacao):
    def _gasto_conhecido(self):
        orcamento.registrar(
            self.raiz, "fim", "site", "R1", run_id="LOTE-18",
            custo_usd=1.134071149, metodo="oficial_por_geracao")
        orcamento.conciliar(
            self.raiz, "site", "R1", "CORPUS-ETAPA-1", 0.603755795)

    def test_site_aceito_com_saldo_remanescente_acima_do_piso(self):
        self._gasto_conhecido()
        self.assertAlmostEqual(
            orcamento.saldo_disponivel(self.raiz, "site"), 32.262173056,
            places=9)
        dados = self.criar(teto_onda_usd=5.50, teto_cumulativo_usd=5.50)
        autorizar.validar(dados, self.raiz)

    def test_recusa_quando_saldo_fica_abaixo_do_piso(self):
        dados = self.criar(teto_onda_usd=5.50, teto_cumulativo_usd=5.50)
        orcamento.registrar(
            self.raiz, "fim", "site", "R1", run_id="GASTO",
            custo_usd=29.0, metodo="oficial_por_geracao")
        self.assertAlmostEqual(
            orcamento.saldo_disponivel(self.raiz, "site"), 5.0)
        with self.assertRaises(autorizar.ErroAutorizacao) as contexto:
            autorizar.validar(dados, self.raiz)
        mensagem = str(contexto.exception)
        self.assertIn("piso", mensagem)
        self.assertIn("saldo", mensagem)

    def test_teto_cumulativo_compara_com_teto_cumulativo_total(self):
        dados = self.criar(teto_onda_usd=6.0, teto_cumulativo_usd=6.0)
        autorizar.validar(dados, self.raiz)
        dados["teto_cumulativo_usd"] = 34.01
        with self.assertRaises(autorizar.ErroAutorizacao) as contexto:
            autorizar.validar(dados, self.raiz)
        self.assertIn("teto cumulativo total", str(contexto.exception))

    def test_autorizacao_nao_reserva_saldo(self):
        saldo = orcamento.saldo_disponivel(self.raiz, "site")
        self.criar(teto_onda_usd=5.50, teto_cumulativo_usd=5.50)
        self.assertEqual(
            orcamento.saldo_disponivel(self.raiz, "site"), saldo)
        orcamento.registrar(self.raiz, "autorizacao", "site", "R1")
        self.assertEqual(
            orcamento.saldo_disponivel(self.raiz, "site"), saldo)
        self.assertEqual(saldo, 34.00)


class TestConsumo(BaseAutorizacao):
    def test_consumo_unico_move_para_consumidas(self):
        dados = self.criar()
        lidos, digest = autorizar.consumir(self.caminho, self.raiz)
        self.assertEqual(lidos["texto"], dados["texto"])
        self.assertEqual(len(digest), 64)
        self.assertFalse(self.caminho.exists())
        destino = (self.raiz / "runs" / "_autorizacoes" / "consumidas"
                   / f"site-R1-{digest[:12]}.json")
        self.assertTrue(destino.is_file())
        copia = json.loads(destino.read_text(encoding="utf-8"))
        self.assertEqual(copia["consumida_em_utc"] is not None, True)
        self.assertEqual(copia["hash_autorizacao"], digest)
        self.assertTrue(autorizar.consumida(self.caminho, self.raiz, digest))

    def test_segundo_consumo_recusa(self):
        self.criar()
        autorizar.consumir(self.caminho, self.raiz)
        with self.assertRaises(autorizar.ErroAutorizacao):
            autorizar.consumir(self.caminho, self.raiz)

    def test_consumo_concorrente_um_vence(self):
        self.criar()

        def consumir():
            try:
                autorizar.consumir(self.caminho, self.raiz)
                return "ok"
            except autorizar.ErroAutorizacao:
                return "recusa"

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            resultados = list(pool.map(lambda _: consumir(), range(2)))
        self.assertEqual(resultados.count("ok"), 1)
        self.assertEqual(resultados.count("recusa"), 1)

    def test_hash_do_protocolo_muda_com_arquivo_congelado(self):
        antes = autorizar.hash_protocolo(self.raiz)
        caminho = self.raiz / "protocolo" / "tetos.json"
        texto = caminho.read_text(encoding="utf-8")
        caminho.write_text(texto.replace("0.70", "0.71"), encoding="utf-8")
        depois = autorizar.hash_protocolo(self.raiz)
        self.assertNotEqual(antes, depois)


if __name__ == "__main__":
    unittest.main()
