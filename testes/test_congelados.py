import hashlib
import json
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MANIFESTO = RAIZ / "protocolo" / "hashes-congelados-publico.json"
PASTAS_CONGELADAS = ("prompts", "fixtures")


def arquivos_congelados():
    dados = json.loads(MANIFESTO.read_text(encoding="utf-8"))
    return dados["arquivos"]


class TestArquivosCongelados(unittest.TestCase):
    def test_manifesto_existe_e_tem_arquivos(self):
        arquivos = arquivos_congelados()
        self.assertGreaterEqual(len(arquivos), 30)

    def test_manifesto_inclui_artefatos_de_reprodutibilidade(self):
        arquivos = arquivos_congelados()
        for relativo in ("docker/Dockerfile", "protocolo/rede.json",
                         "protocolo/roteador.json",
                         "coleta/hooks/tcc-genid-capture.cjs"):
            self.assertIn(relativo, arquivos)

    def test_hashes_conferem(self):
        falhas = []
        for relativo, esperado in arquivos_congelados().items():
            caminho = RAIZ / relativo
            if not caminho.is_file():
                falhas.append(f"{relativo}: ausente")
                continue
            obtido = hashlib.sha256(caminho.read_bytes()).hexdigest()
            if obtido != esperado:
                falhas.append(f"{relativo}: hash divergente")
        self.assertEqual(falhas, [])

    def test_nenhum_arquivo_extra_nas_pastas_congeladas(self):
        esperados = set(arquivos_congelados())
        encontrados = set()
        for pasta in PASTAS_CONGELADAS:
            base = RAIZ / pasta
            for caminho in base.rglob("*"):
                if not caminho.is_file():
                    continue
                partes = set(caminho.relative_to(base).parts)
                if partes & {"node_modules", "dist", ".git", "__pycache__",
                             "coverage"}:
                    continue
                encontrados.add(caminho.relative_to(RAIZ).as_posix())
        self.assertEqual(sorted(encontrados - esperados), [])

    def test_prompts_conferem_com_sha256sums(self):
        somas = RAIZ / "prompts" / "SHA256SUMS"
        for linha in somas.read_text(encoding="utf-8").splitlines():
            if not linha.strip():
                continue
            digest, nome = linha.split(None, 1)
            caminho = RAIZ / nome.strip().lstrip("*")
            self.assertTrue(caminho.is_file(), nome)
            self.assertEqual(hashlib.sha256(caminho.read_bytes()).hexdigest(),
                             digest.lower(), nome)


class TestProibicoes(unittest.TestCase):
    def test_codigo_nao_cria_tag_push_ou_commit(self):
        padroes = (
            re.compile(r"git\s+tag", re.IGNORECASE),
            re.compile(r"git\s+push", re.IGNORECASE),
            re.compile(r"git\s+commit", re.IGNORECASE),
            re.compile(r"""["']git["']\s*,\s*["'](tag|push|commit)["']"""),
        )
        arquivos = list((RAIZ / "coleta").rglob("*.py"))
        arquivos += list((RAIZ / "coleta").rglob("*.json"))
        arquivos.append(RAIZ / "testes" / "rodar_coleta.sh")
        falhas = []
        for caminho in arquivos:
            try:
                texto = caminho.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for padrao in padroes:
                if padrao.search(texto):
                    falhas.append(str(caminho))
        self.assertEqual(sorted(set(falhas)), [])


if __name__ == "__main__":
    unittest.main()
