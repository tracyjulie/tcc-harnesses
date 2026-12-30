import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from coleta import auditar_coleta as ac
from testes import apoio_coleta

SEGREDO = "segredo-" + "falso-de-teste-nao-usar"


def primeiro_run(raiz):
    with (Path(raiz) / "dados" / "fila-site.csv").open(
            "r", encoding="utf-8", newline="") as f:
        return next(csv.DictReader(f))["run_id"]


def adulterar_summary(raiz):
    run_id = primeiro_run(raiz)
    caminho = Path(raiz) / "runs" / run_id / "summary.json"
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["campo_21"] = True
    apoio_coleta.gravar_json(caminho, dados)


def adulterar_prompt(raiz):
    run_id = primeiro_run(raiz)
    caminho = Path(raiz) / "runs" / run_id / "prompt.txt"
    caminho.write_text(caminho.read_text(encoding="utf-8") + "x",
                       encoding="utf-8")


def adulterar_snapshot(raiz):
    run_id = primeiro_run(raiz)
    caminho = Path(raiz) / "runs" / run_id / "snapshot" / "intruso.txt"
    caminho.write_text("intruso\n", encoding="utf-8")


def adulterar_custo(raiz):
    run_id = primeiro_run(raiz)
    caminho = Path(raiz) / "runs" / run_id / "summary.json"
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["custo_usd"] = 9.99
    apoio_coleta.gravar_json(caminho, dados, ordenado=True)


def atualizar_hashes(raiz):
    run_id = primeiro_run(raiz)
    run_dir = Path(raiz) / "runs" / run_id
    caminho = run_dir / "manifest.json"
    manifesto = json.loads(caminho.read_text(encoding="utf-8"))
    for nome in ac.ARTEFATOS:
        arquivo = run_dir / nome
        manifesto["artefatos"][nome] = {
            "sha256": ac.sha256_arquivo(arquivo),
            "bytes": arquivo.stat().st_size,
        }
    manifesto["summary_sha256"] = ac.sha256_arquivo(
        run_dir / "summary.json")
    apoio_coleta.gravar_json(caminho, manifesto)


def usar_metodo_hibrido(raiz):
    run_id = primeiro_run(raiz)
    run_dir = Path(raiz) / "runs" / run_id
    caminho = run_dir / "custo.json"
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["metodo"] = "oficial_por_geracao"
    dados["custo_estimado_usd"] = 0.99
    apoio_coleta.gravar_json(caminho, dados)
    atualizar_hashes(raiz)


def custo_nulo_com_estimado(raiz):
    run_id = primeiro_run(raiz)
    run_dir = Path(raiz) / "runs" / run_id
    custo = json.loads((run_dir / "custo.json").read_text(encoding="utf-8"))
    custo["metodo"] = "nao_coletado"
    custo["soma_custo_usd"] = None
    custo["custo_estimado_usd"] = 9.99
    custo["motivo"] = "estimativa 9router sem custo oficial"
    apoio_coleta.gravar_json(run_dir / "custo.json", custo)
    summary = json.loads((run_dir / "summary.json").read_text(
        encoding="utf-8"))
    summary["custo_usd"] = None
    summary["metodo_custo"] = "nao_coletado"
    apoio_coleta.gravar_json(run_dir / "summary.json", summary, ordenado=True)
    caminho = run_dir / "manifest.json"
    manifesto = json.loads(caminho.read_text(encoding="utf-8"))
    manifesto["custo_oficial_usd"] = None
    manifesto["metodo_custo"] = "nao_coletado"
    apoio_coleta.gravar_json(caminho, manifesto)
    ledger = Path(raiz) / "runs" / "_orcamento" / "ledger.jsonl"
    linhas = []
    for linha in ledger.read_text(encoding="utf-8").splitlines():
        if not linha.strip():
            continue
        registro = json.loads(linha)
        if registro.get("run_id") == run_id and registro.get(
                "evento") in ("fim", "conciliacao"):
            registro["custo_usd"] = None
            registro["metodo"] = "nao_coletado"
        linhas.append(json.dumps(registro, ensure_ascii=False,
                                 sort_keys=True))
    ledger.write_text("\n".join(linhas) + "\n", encoding="utf-8",
                      newline="\n")
    atualizar_hashes(raiz)


def adulterar_provedor(raiz):
    run_id = primeiro_run(raiz)
    caminho = Path(raiz) / "runs" / run_id / "manifest.json"
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["provedor_efetivo"] = "OutroProvedor"
    apoio_coleta.gravar_json(caminho, dados)


def remover_run(raiz):
    shutil.rmtree(Path(raiz) / "runs" / primeiro_run(raiz))


def adicionar_run(raiz):
    (Path(raiz) / "runs" / "EXTRA-R1").mkdir()


def inserir_segredo(raiz):
    run_id = primeiro_run(raiz)
    (Path(raiz) / "runs" / run_id / "vazamento.txt").write_text(
        SEGREDO, encoding="utf-8")


class TestCorpusSintetico(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.template = Path(cls.tmp.name) / "template"
        ac.gerar_corpus_sintetico(cls.template, "site")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def copia(self):
        destino = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, destino, True)
        raiz = destino / "corpus"
        shutil.copytree(self.template, raiz)
        return raiz

    def test_corpus_integro_e_apto(self):
        resultado = ac.auditar(self.copia(), "site")
        self.assertEqual(resultado["parecer"], "APTO", resultado["achados"])
        self.assertEqual(resultado["runs"]["encontradas"], 81)
        self.assertEqual(resultado["fila"]["por_onda"],
                         {"R1": 27, "R2": 27, "R3": 27})
        self.assertEqual(resultado["execucao"]["completed"], 81)

    def test_auditoria_e_somente_leitura(self):
        raiz = self.copia()
        antes = apoio_coleta.contagem_arvore(raiz)
        ac.auditar(raiz, "site")
        depois = apoio_coleta.contagem_arvore(raiz)
        self.assertEqual(antes, depois)

    def test_node_modules_nao_entra_no_hash_nem_na_contagem(self):
        raiz = self.copia()
        run_id = primeiro_run(raiz)
        pasta = raiz / "runs" / run_id / "snapshot" / "node_modules"
        pasta.mkdir()
        (pasta / "pacote.js").write_text("x\n", encoding="utf-8")
        resultado = ac.auditar(raiz, "site")
        self.assertEqual(resultado["parecer"], "APTO", resultado["achados"])

    def test_summary_com_campo_21_recusa(self):
        resultado = ac.auditar(self._com(adulterar_summary), "site")
        self.assertEqual(resultado["parecer"], "NAO APTO")
        self.assertIn("SUM", {a["codigo"][:3] for a in resultado["achados"]})

    def test_prompt_adulterado_recusa(self):
        resultado = ac.auditar(self._com(adulterar_prompt), "site")
        self.assertEqual(resultado["parecer"], "NAO APTO")
        self.assertIn("PRO", {a["codigo"][:3] for a in resultado["achados"]})

    def test_snapshot_adulterado_recusa(self):
        resultado = ac.auditar(self._com(adulterar_snapshot), "site")
        self.assertEqual(resultado["parecer"], "NAO APTO")
        self.assertIn("SNP", {a["codigo"][:3] for a in resultado["achados"]})

    def test_custo_divergente_recusa(self):
        resultado = ac.auditar(self._com(adulterar_custo), "site")
        self.assertEqual(resultado["parecer"], "NAO APTO")
        self.assertIn("CUS", {a["codigo"][:3] for a in resultado["achados"]})

    def test_custo_hibrido_aceita_metodo_detalhado(self):
        resultado = ac.auditar(self._com(usar_metodo_hibrido), "site")
        self.assertEqual(resultado["parecer"], "APTO", resultado["achados"])
        self.assertEqual(resultado["custo"]["n_com_custo"], 81)

    def test_custo_nulo_com_estimado_nao_conta_como_oficial(self):
        resultado = ac.auditar(self._com(custo_nulo_com_estimado), "site")
        self.assertEqual(resultado["parecer"], "APTO", resultado["achados"])
        self.assertAlmostEqual(resultado["custo"]["oficial_usd"], 0.80)
        self.assertEqual(resultado["custo"]["n_sem_custo"], 1)

    def test_provedor_adulterado_recusa(self):
        resultado = ac.auditar(self._com(adulterar_provedor), "site")
        self.assertEqual(resultado["parecer"], "NAO APTO")
        self.assertIn("MAN010", {a["codigo"] for a in resultado["achados"]})

    def test_run_ausente_recusa(self):
        resultado = ac.auditar(self._com(remover_run), "site")
        self.assertEqual(resultado["parecer"], "NAO APTO")
        self.assertIn("RUN001", {a["codigo"] for a in resultado["achados"]})

    def test_run_extra_recusa(self):
        resultado = ac.auditar(self._com(adicionar_run), "site")
        self.assertEqual(resultado["parecer"], "NAO APTO")
        self.assertIn("RUN002", {a["codigo"] for a in resultado["achados"]})

    def test_segredo_recusa(self):
        resultado = ac.auditar(self._com(inserir_segredo), "site")
        self.assertEqual(resultado["parecer"], "NAO APTO")
        self.assertIn("SEG", {a["codigo"][:3] for a in resultado["achados"]})

    def _com(self, funcao):
        raiz = self.copia()
        funcao(raiz)
        return raiz

    def test_nao_importa_codigo_do_coletor(self):
        fonte = Path(ac.__file__).read_text(encoding="utf-8")
        for linha in fonte.splitlines():
            texto = linha.strip()
            if texto.startswith("from coleta") or texto.startswith("import coleta"):
                self.fail(f"auditor importa coletor: {texto}")

    def test_gasto_do_corpus_acima_do_piso_do_site_e_apto(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp) / "corpus"
            ac.gerar_corpus_sintetico(raiz, "site", custo_por_run=0.07)
            resultado = ac.auditar(raiz, "site")
            self.assertEqual(resultado["parecer"], "APTO", resultado["achados"])
            self.assertGreater(resultado["custo"]["oficial_usd"], 5.50)
            self.assertLess(resultado["custo"]["oficial_usd"], 34.00)

    def test_gasto_do_corpus_acima_do_teto_cumulativo_recusa(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp) / "corpus"
            ac.gerar_corpus_sintetico(raiz, "site", custo_por_run=0.50)
            resultado = ac.auditar(raiz, "site")
            self.assertEqual(resultado["parecer"], "NAO APTO")
            self.assertIn("ORC005",
                          {a["codigo"] for a in resultado["achados"]})


class TestCli(unittest.TestCase):
    def test_autoteste_retorna_0_e_grava_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            saida = Path(tmp) / "auditoria.json"
            codigo = ac.main(["--autoteste", "--saida", str(saida)])
            self.assertEqual(codigo, 0)
            self.assertTrue(saida.is_file())
            dados = json.loads(saida.read_text(encoding="utf-8"))
            self.assertEqual(dados["parecer"], "APTO")

    def test_corpus_adulterado_sai_com_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp) / "corpus"
            ac.gerar_corpus_sintetico(raiz, "site")
            adulterar_prompt(raiz)
            saida = Path(tmp) / "auditoria.json"
            codigo = ac.main(["--cenario", "site", "--raiz", str(raiz),
                              "--saida", str(saida)])
            self.assertEqual(codigo, 2)
            self.assertEqual(json.loads(saida.read_text(
                encoding="utf-8"))["parecer"], "NAO APTO")


if __name__ == "__main__":
    unittest.main()
