import csv
import io
import tempfile
import unittest
from pathlib import Path

from coleta import fila
from testes import apoio_coleta


class TestGeracao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = apoio_coleta.raiz_temporaria(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_81_linhas_27_por_onda(self):
        linhas = fila.gerar("site", 20261122, self.raiz)
        self.assertEqual(len(linhas), 81)
        for onda in fila.ONDAS:
            self.assertEqual(len(fila.linhas_da_onda(linhas, onda)), 27)
        self.assertEqual(len({l["run_id"] for l in linhas}), 81)
        self.assertEqual(len({(l["harness"], l["rota"], l["prompt"])
                              for l in linhas}), 27)

    def test_mesma_semente_byte_a_byte(self):
        primeira = fila.para_csv(fila.gerar("site", 1234, self.raiz))
        segunda = fila.para_csv(fila.gerar("site", 1234, self.raiz))
        self.assertEqual(primeira, segunda)

    def test_semente_diferente_muda_ordem_e_mantem_composicao(self):
        a = fila.gerar("site", 1, self.raiz)
        b = fila.gerar("site", 2, self.raiz)
        self.assertEqual([l["run_id"] for l in a] != [l["run_id"] for l in b],
                         True)
        self.assertEqual({l["run_id"] for l in a}, {l["run_id"] for l in b})

    def test_semente_efetiva_registrada_em_cada_linha(self):
        linhas = fila.gerar("site", 20261122, self.raiz)
        for onda in fila.ONDAS:
            valores = {int(l["semente"]) for l in fila.linhas_da_onda(linhas, onda)}
            self.assertEqual(valores,
                             {fila.semente_da_onda(20261122, onda)})

    def test_recusa_cenario_desconhecido(self):
        with self.assertRaises(fila.ErroFila):
            fila.gerar("outro", 1, self.raiz)

    def test_recusa_linha_adulterada(self):
        linhas = fila.gerar("site", 20261122, self.raiz)
        linhas[0]["run_id"] = "SITE-OPENCODE-GPT-6-LUNA-P9-R1"
        with self.assertRaises(fila.ErroFila):
            fila.validar(linhas, "site", self.raiz)

    def test_recusa_run_id_duplicado(self):
        linhas = fila.gerar("site", 20261122, self.raiz)
        linhas[1]["run_id"] = linhas[0]["run_id"]
        with self.assertRaises(fila.ErroFila):
            fila.validar(linhas, "site", self.raiz)


class TestArquivo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = apoio_coleta.raiz_temporaria(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_escreve_csv_e_indice_com_hash(self):
        caminho, digest = fila.escrever("site", 20261122, self.raiz)
        self.assertTrue(caminho.is_file())
        self.assertEqual(fila.hash_fila("site", self.raiz), digest)
        indice = (self.raiz / "dados" / "fila.json").read_text(encoding="utf-8")
        self.assertIn("20261122", indice)
        self.assertIn(digest, indice)
        linhas = fila.carregar("site", self.raiz)
        self.assertEqual(len(linhas), 81)

    def test_colunas_do_csv(self):
        caminho, _ = fila.escrever("site", 20261122, self.raiz)
        with caminho.open("r", encoding="utf-8", newline="") as f:
            cabecalho = next(csv.reader(f))
        self.assertEqual(tuple(cabecalho), fila.COLUNAS)

    def test_verificar_aceita_e_recusa(self):
        fila.escrever("site", 20261122, self.raiz)
        self.assertEqual(fila.main(["--cenario", "site", "--verificar",
                                    "--raiz", str(self.raiz)]), 0)
        self.assertEqual(fila.main(["--cenario", "site", "--verificar",
                                    "--semente", "99",
                                    "--raiz", str(self.raiz)]), 2)

    def test_linha_por_run_id(self):
        linhas = fila.gerar("site", 20261122, self.raiz)
        alvo = linhas[10]["run_id"]
        self.assertEqual(fila.linha_por_run_id(linhas, alvo)["ordem"], 11)
        with self.assertRaises(fila.ErroFila):
            fila.linha_por_run_id(linhas, "NAO-EXISTE-R1")


if __name__ == "__main__":
    unittest.main()
