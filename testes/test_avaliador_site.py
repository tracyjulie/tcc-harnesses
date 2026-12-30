import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from consolidar import consolidar as contrato

RAIZ = Path(__file__).resolve().parent.parent
AVALIADOR = RAIZ / "avaliacao" / "site" / "rodar.mjs"
PLAYWRIGHT = RAIZ / "avaliacao" / "site" / "node_modules" / "playwright"

ALVOS = {
    "referencia": RAIZ / "contrato" / "referencia" / "site",
    "negativa": RAIZ / "contrato" / "negativa" / "site",
    "s03": RAIZ / "contrato" / "variantes" / "site" / "legado" / "s03",
    "s04": RAIZ / "contrato" / "variantes" / "site" / "legado" / "s04",
    "s05": RAIZ / "contrato" / "variantes" / "site" / "legado" / "s05",
    "s06s08": RAIZ / "contrato" / "variantes" / "site" / "legado" / "s06s08",
    "s09": RAIZ / "contrato" / "variantes" / "site" / "legado" / "s09",
}

# Cada variante injeta apenas o defeito nomeado; os demais critérios continuam
# aprovados. S06/S08 compartilham o mesmo defeito de formulário/persistência.
ALVO_POR_VARIANTE = {
    "s03": {"S03"},
    "s04": {"S04"},
    "s05": {"S05"},
    "s06s08": {"S06", "S08"},
    "s09": {"S09"},
}


def executar(alvo, saida, run_id, timeout=600, extras=()):
    processo = subprocess.run(
        [
            shutil.which("node") or "node",
            str(AVALIADOR),
            "--alvo",
            str(alvo),
            "--saida",
            str(saida),
            "--run-id",
            run_id,
            *extras,
        ],
        cwd=str(AVALIADOR.parent),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return processo


def ler_preparo(saida):
    caminho = Path(saida).with_suffix(".preparo.json")
    return json.loads(caminho.read_text(encoding="utf-8"))["preparo"]


def pular_sem_playwright():
    if not PLAYWRIGHT.exists():
        raise unittest.SkipTest("npm ci necessario em avaliacao/site")
    try:
        subprocess.run(
            [
                shutil.which("node") or "node",
                "--input-type=module",
                "-e",
                "import('playwright')",
            ],
            cwd=str(AVALIADOR.parent),
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise unittest.SkipTest("npm ci necessario em avaliacao/site")


class TestAvaliadorSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if shutil.which("node") is None:
            raise RuntimeError("node nao encontrado no PATH")
        pular_sem_playwright()

        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.esquema = contrato.carregar_esquema(RAIZ)
        cls.execucoes = {}
        cls.preparos = {}

        for nome, alvo in ALVOS.items():
            saida = cls.tmp / f"{nome}.json"
            processo = executar(alvo, saida, f"SITE-TESTE-{nome.upper()}-P1-R1")
            if not saida.exists():
                raise AssertionError(
                    f"{nome}: avaliador nao gravou {saida}\n"
                    f"stdout: {processo.stdout}\nstderr: {processo.stderr}")
            dados = json.loads(saida.read_text(encoding="utf-8"))
            contrato.validar_test_results(dados, cls.esquema)
            cls.execucoes[nome] = (processo, dados)
            cls.preparos[nome] = ler_preparo(saida)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def estados(self, nome):
        _, dados = self.execucoes[nome]
        return {criterio["id"]: criterio["estado"] for criterio in dados["criterios"]}

    def contar(self, nome, estado):
        return list(self.estados(nome).values()).count(estado)

    def test_referencia_10_de_10_sem_nao_observados(self):
        processo, dados = self.execucoes["referencia"]
        estados = self.estados("referencia")

        self.assertEqual(processo.returncode, 0, processo.stderr)
        self.assertEqual(len(dados["criterios"]), 10)
        self.assertEqual(dados["evaluator_version"], "1.0.5")
        self.assertEqual(dados["rubric_version"], "1.1")
        self.assertEqual(set(estados), {f"S{i:02d}" for i in range(1, 11)})
        self.assertEqual(estados, {f"S{i:02d}": "PASS" for i in range(1, 11)})
        self.assertEqual(self.contar("referencia", "NAO_OBSERVADO"), 0)
        self.assertEqual(self.contar("referencia", "ERRO_AVALIADOR"), 0)

    def test_negativa_0_de_10(self):
        processo, _ = self.execucoes["negativa"]
        estados = self.estados("negativa")

        self.assertEqual(processo.returncode, 0, processo.stderr)
        self.assertEqual(self.contar("negativa", "PASS"), 0)
        self.assertEqual(self.contar("negativa", "FAIL"), 10)
        self.assertEqual(self.contar("negativa", "ERRO_AVALIADOR"), 0)
        self.assertEqual(self.contar("negativa", "NAO_OBSERVADO"), 0)

    def test_variantes_reprovam_so_o_criterio_alvo(self):
        for variante, alvos in ALVO_POR_VARIANTE.items():
            with self.subTest(variante=variante):
                processo, _ = self.execucoes[variante]
                estados = self.estados(variante)

                self.assertEqual(processo.returncode, 0, processo.stderr)
                self.assertEqual(self.contar(variante, "ERRO_AVALIADOR"), 0)
                self.assertEqual(self.contar(variante, "NAO_OBSERVADO"), 0)

                for criterio, estado in estados.items():
                    esperado = "FAIL" if criterio in alvos else "PASS"
                    self.assertEqual(
                        estado,
                        esperado,
                        f"{variante}: {criterio} deveria ser {esperado}, veio {estado}",
                    )

    def test_preparo_registrado_na_saida(self):
        preparo = self.preparos["referencia"]
        self.assertEqual(
            set(preparo),
            {"instalou", "buildou", "comando", "versao_npm"},
        )
        self.assertTrue(preparo["buildou"])
        self.assertIn("npm run build", preparo["comando"])
        self.assertEqual(self.contar("referencia", "PASS"), 10)

        processo, _ = self.execucoes["referencia"]
        self.assertIn('"preparo"', processo.stdout)

    def test_sem_instalar_pula_preparo_e_mantem_referencia(self):
        saida = self.tmp / "referencia-sem-instalar.json"
        processo = executar(
            ALVOS["referencia"],
            saida,
            "SITE-TESTE-REFERENCIA-SEM-INSTALAR-P1-R1",
            extras=("--sem-instalar",),
        )

        self.assertEqual(processo.returncode, 0, processo.stderr)
        preparo = ler_preparo(saida)
        self.assertFalse(preparo["instalou"])
        self.assertFalse(preparo["buildou"])
        self.assertIsNone(preparo["comando"])

        dados = json.loads(saida.read_text(encoding="utf-8"))
        contrato.validar_test_results(dados, self.esquema)
        self.assertEqual(
            {c["id"]: c["estado"] for c in dados["criterios"]},
            {f"S{i:02d}": "PASS" for i in range(1, 11)},
        )

    def test_build_falho_vira_s01_fail_com_erro_real(self):
        alvo = self.tmp / "alvo-build-ruim"
        alvo.mkdir()
        (alvo / "index.html").write_text(
            "<!doctype html><html lang='pt-BR'><head><title>Ruim</title></head>"
            "<body><main><section><h1>Ruim</h1></section></main></body></html>",
            encoding="utf-8",
        )
        (alvo / "package.json").write_text(
            json.dumps({"scripts": {"build": "node build.mjs"}}),
            encoding="utf-8",
        )
        (alvo / "build.mjs").write_text(
            "console.error('erro sintetico de build'); process.exit(3);\n",
            encoding="utf-8",
        )

        saida = self.tmp / "build-ruim.json"
        processo = executar(alvo, saida, "SITE-TESTE-BUILD-RUIM-P1-R1")

        # A falha e do artefato, nao do instrumento: saida 0 e S01=FAIL.
        self.assertEqual(processo.returncode, 0, processo.stderr)
        dados = json.loads(saida.read_text(encoding="utf-8"))
        contrato.validar_test_results(dados, self.esquema)
        s01 = next(c for c in dados["criterios"] if c["id"] == "S01")
        self.assertEqual(s01["estado"], "FAIL")
        self.assertIn("npm run build falhou", s01["evidencia"])
        self.assertIn("codigo 3", s01["evidencia"])
        self.assertIn("erro sintetico de build", s01["evidencia"])

        preparo = ler_preparo(saida)
        self.assertFalse(preparo["buildou"])
        self.assertEqual(
            set(preparo),
            {"instalou", "buildou", "comando", "versao_npm"},
        )

    def test_alvo_invalido_termina_com_erro_avaliador_e_saida_nao_zero(self):
        saida = self.tmp / "invalido.json"
        processo = executar(
            self.tmp / "nao-existe", saida, "SITE-TESTE-INVALIDO-P1-R1")

        self.assertNotEqual(processo.returncode, 0)
        self.assertTrue(saida.exists())
        dados = json.loads(saida.read_text(encoding="utf-8"))
        contrato.validar_test_results(dados, self.esquema)
        estados = [criterio["estado"] for criterio in dados["criterios"]]
        self.assertEqual(estados.count("ERRO_AVALIADOR"), 10)
        self.assertEqual(estados.count("FAIL"), 0)


if __name__ == "__main__":
    unittest.main()
