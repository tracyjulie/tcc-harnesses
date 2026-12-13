import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from coleta import ambiente

RAIZ = Path(__file__).resolve().parent.parent
SEGREDO = "segredo-" + "falso-de-teste-nao-usar"
PADROES = (
    "s" + "k-" + r"[A-Za-z0-9_-]{8,}",
    "(?i)bear" + r"er\s+[A-Za-z0-9._~+/-]{8,}",
)
ESCOPO = ("coleta", "testes", "dados", "protocolo")
EXTENSOES = (".py", ".md", ".json", ".csv", ".txt", ".sh", ".toml")


def arquivos():
    for sub in ESCOPO:
        base = RAIZ / sub
        if not base.is_dir():
            continue
        for caminho in base.rglob("*"):
            if not caminho.is_file():
                continue
            if caminho.suffix.lower() not in EXTENSOES:
                continue
            yield caminho
    for nome in ("README.md", "REGRAS.md"):
        caminho = RAIZ / nome
        if caminho.is_file():
            yield caminho


class TestSegredosNoRepositorio(unittest.TestCase):
    def test_nenhum_padrao_de_segredo(self):
        import re
        falhas = []
        for caminho in arquivos():
            try:
                texto = caminho.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if SEGREDO in texto:
                falhas.append(f"{caminho}: valor falso de teste")
            for padrao in PADROES:
                if re.search(padrao, texto):
                    falhas.append(f"{caminho}: padrao de segredo")
        self.assertEqual(falhas, [])


class TestRedacao(unittest.TestCase):
    def test_redige_valor_conhecido(self):
        texto = f"chave={SEGREDO} fim"
        redigido, n = ambiente.redigir(texto, [SEGREDO])
        self.assertNotIn(SEGREDO, redigido)
        self.assertEqual(n, 1)
        self.assertIn(ambiente.MARCADOR, redigido)

    def test_redige_padrao_sem_valor_conhecido(self):
        texto = "Authorization: " + "Bear" + "er abcdefghijklmnop"
        redigido, n = ambiente.redigir(texto)
        self.assertNotIn("abcdefghijklmnop", redigido)
        self.assertGreaterEqual(n, 1)

    def test_texto_nulo(self):
        self.assertEqual(ambiente.redigir(None, [SEGREDO]), (None, 0))


class TestCarregarSegredos(unittest.TestCase):
    def _criar(self, diretorio, modo=0o600):
        for indice, nome in enumerate(("9router.key", "openrouter.key")):
            caminho = Path(diretorio) / nome
            caminho.write_text(f"valor-{indice}", encoding="utf-8")
            caminho.chmod(modo)

    def test_aceita_600(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._criar(tmp)
            dados = ambiente.carregar_segredos(tmp)
            self.assertEqual(set(dados), {"roteador", "openrouter"})

    def test_recusa_permissao_aberta(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._criar(tmp, 0o644)
            with self.assertRaises(ambiente.ErroAmbiente):
                ambiente.carregar_segredos(tmp)

    def test_recusa_ausente(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ambiente.ErroAmbiente):
                ambiente.carregar_segredos(tmp)

    def test_arquivo_vazio_recusa(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._criar(tmp)
            (Path(tmp) / "9router.key").write_text("", encoding="utf-8")
            with self.assertRaises(ambiente.ErroAmbiente):
                ambiente.carregar_segredos(tmp)


class TestAmbienteDoContainer(unittest.TestCase):
    def setUp(self):
        self.roteador = {"host": "127.0.0.1", "porta": 20128,
                         "base_url": "http://127.0.0.1:20128/v1",
                         "fonte_custo": "openrouter"}
        self.segredos = {"roteador": SEGREDO,
                         "openrouter": SEGREDO + "-or",
                         "management": SEGREDO + "-mgmt"}

    def test_apenas_nomes_permitidos_e_sem_management(self):
        env = ambiente.montar_ambiente(self.roteador, self.segredos)
        self.assertTrue(set(env).issubset(set(ambiente.NOMES_PERMITIDOS)))
        self.assertNotIn("OPENROUTER_MANAGEMENT_KEY", env)
        self.assertEqual(env["TCC_ROTEADOR_KEY"], SEGREDO)

    def test_manifesto_nao_expoe_valor(self):
        env = ambiente.montar_ambiente(self.roteador, self.segredos)
        manifesto = ambiente.manifesto_ambiente(env)
        texto = json.dumps(manifesto)
        self.assertNotIn(SEGREDO, texto)
        self.assertEqual(manifesto["TCC_ROTEADOR_KEY"], {"presente": True})

    def test_home_nao_contem_chave(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = ambiente.preparar_home(tmp, self.roteador,
                                          "openai/gpt-6-luna")
            config = (home / ".config" / "opencode" / "opencode.json").read_text(
                encoding="utf-8")
            codex = (home / ".codex" / "config.toml").read_text(
                encoding="utf-8")
            self.assertNotIn(SEGREDO, config)
            self.assertNotIn(SEGREDO, codex)
            self.assertIn("{env:TCC_ROTEADOR_KEY}", config)
            self.assertIn('env_key = "TCC_ROTEADOR_KEY"', codex)

    def test_config_do_roteador_sem_segredo(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = ambiente.preparar_config_roteador(tmp, self.roteador)
            texto = (pasta / "roteador.json").read_text(encoding="utf-8")
            self.assertNotIn(SEGREDO, texto)

    def test_ler_roteador_recusa_campo_de_segredo(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "protocolo" / "roteador.json"
            caminho.parent.mkdir(parents=True)
            caminho.write_text(json.dumps({"host": "127.0.0.1",
                                           "porta": 20128,
                                           "api_key": "x"}),
                               encoding="utf-8")
            with self.assertRaises(ambiente.ErroAmbiente):
                ambiente.ler_roteador(tmp)


if __name__ == "__main__":
    unittest.main()
