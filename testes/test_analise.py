"""Testes da análise 1.2.0 (unittest, somente biblioteca padrão).

Os CSV usados aqui são sintéticos, gerados por código, e não podem ser
citados como resultado do estudo. O módulo cobre a validação, a separação
A/B, o rodapé das figuras, o determinismo e a escrita restrita a `--saida`.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from analise import analisar

RAIZ = Path(__file__).resolve().parent.parent
CSV_NOVO = Path(
    "/home/<usuario>/<arquivo-de-dados>/coleta1/consolidacao-1.0.5/"
    "resultados-site.csv")
SHA_NOVO = "c265da5818bc89e9f90b64065dbcb3d6c422139f1ef01144628c28f5903998d2"
HARNESSES = ("OpenCode", "Codex", "Claude Code")
MODELOS = (
    ("gpt-6-luna", "OpenAI"),
    ("claude-haiku-5-5", "Anthropic"),
    ("deepseek-v4.1-flash", "DeepInfra"),
)
PROMPTS = ("P1", "P2", "P3")
REPETICOES = (1, 2, 3)
BASE = datetime(2026, 11, 20, 6, 0, 0)
RE_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\b")

FIGURAS_POR_CENARIO = [
    "figuras/calor-B-{c}-P1.svg",
    "figuras/calor-B-{c}-P2.svg",
    "figuras/calor-B-{c}-P3.svg",
    "figuras/calor-A-{c}-P1.svg",
    "figuras/calor-A-{c}-P2.svg",
    "figuras/calor-A-{c}-P3.svg",
    "figuras/A-B-{c}-P1.svg",
    "figuras/A-B-{c}-P2.svg",
    "figuras/A-B-{c}-P3.svg",
    "figuras/criterio-celula-{c}-P1.svg",
    "figuras/criterio-celula-{c}-P2.svg",
    "figuras/criterio-celula-{c}-P3.svg",
    "figuras/perfil-A-B-{c}.svg",
    "figuras/repeticoes-{c}.svg",
    "figuras/pareto-B-{c}.svg",
    "figuras/pareto-A-{c}.svg",
    "figuras/prompt-sensibilidade-{c}.svg",
    "figuras/falhas-{c}.svg",
    "figuras/variacao-repeticao-{c}.svg",
    "figuras/co-falha-{c}.svg",
    "figuras/nao-observado-{c}.svg",
    "figuras/custo-por-criterio-{c}.svg",
]

FIGURAS_GLOBAIS = [
    "figuras/dispersao-B-custo.svg",
    "figuras/dispersao-B-tempo.svg",
    "figuras/dispersao-A-custo.svg",
    "figuras/dispersao-A-tempo.svg",
]

FIGURAS_EXPLORATORIAS = {
    "site": [
        "figuras/co-falha-site.svg",
        "figuras/nao-observado-site.svg",
        "figuras/custo-por-criterio-site.svg",
    ],
}


def _run_id(cenario, harness, modelo, prompt, repeticao):
    return (
        f"{cenario.upper()}-{harness.upper().replace(' ', '-')}-"
        f"{modelo.upper()}-{prompt}-R{repeticao}"
    )


def _aprovados(h_indice, m_indice, p_indice, repeticao):
    identificadores = [f"S{numero:02d}" for numero in range(1, 11)]
    inicio = (h_indice * 3 + m_indice * 5 + p_indice * 7 + repeticao) % 10
    quantidade = 4 + (h_indice + m_indice + p_indice + repeticao) % 4
    escolhidos = {
        identificadores[(inicio + passo) % 10]
        for passo in range(quantidade)
    }
    escolhidos.add("S01")
    return sorted(escolhidos)


def _linhas_81():
    linhas = []
    indice_global = 0
    for h_indice, harness in enumerate(HARNESSES):
        for m_indice, (modelo, provedor) in enumerate(MODELOS):
            for p_indice, prompt in enumerate(PROMPTS):
                for repeticao in REPETICOES:
                    aprovados = _aprovados(
                        h_indice, m_indice, p_indice, repeticao)
                    nao_observados = 0
                    sem_custo = (
                        h_indice == 0 and m_indice == 0 and p_indice == 2
                        and repeticao == 2)
                    duracao = 120 + 17 * indice_global
                    inicio = BASE + timedelta(minutes=31 * indice_global)
                    fim = inicio + timedelta(seconds=duracao)
                    custo = (
                        "null" if sem_custo
                        else f"{0.01 + 0.0007 * indice_global:.6f}")
                    linhas.append([
                        _run_id(
                            "site", harness, modelo, prompt, repeticao),
                        "site",
                        harness,
                        modelo,
                        provedor,
                        prompt,
                        str(repeticao),
                        inicio.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        fim.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "completed",
                        f"{duracao:.3f}",
                        "null" if sem_custo else str(15000 + indice_global),
                        "null" if sem_custo else str(4000 + indice_global),
                        custo,
                        "nao_coletado" if sem_custo
                        else "oficial_por_geracao",
                        "aprovado" if "S01" in aprovados else "reprovado",
                        ";".join(aprovados),
                        str(nao_observados),
                        "100",
                        "fixture sintetica; nao e resultado do estudo",
                    ])
                    indice_global += 1
    linhas.sort(key=lambda linha: linha[0])
    return linhas


def _linha(cenario, harness, modelo, provedor, prompt, repeticao,
           aprovados, build, custo="0.010000",
           nao_observados="0", status="completed", autonomia="100"):
    return [
        _run_id(cenario, harness, modelo, prompt, repeticao),
        cenario,
        harness,
        modelo,
        provedor,
        prompt,
        str(repeticao),
        "2026-11-20T06:00:00Z",
        "2026-11-20T06:03:00Z",
        status,
        "180.000",
        "null",
        "null",
        custo,
        "oficial_por_geracao" if custo != "null" else "nao_coletado",
        build,
        aprovados,
        nao_observados,
        autonomia,
        "fixture sintetica; nao e resultado do estudo",
    ]


def _escrever_csv(caminho, linhas):
    buffer = io.StringIO(newline="")
    escritor = csv.writer(buffer, lineterminator="\n")
    escritor.writerow(analisar.COLUNAS)
    for linha in linhas:
        escritor.writerow(linha)
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(buffer.getvalue().encode("utf-8"))
    return caminho


def _escrever_meta(caminho, linhas, cenario="site"):
    caminho = Path(caminho)
    bruto = caminho.read_bytes()
    run_ids = sorted(linha[0] for linha in linhas)
    meta = {
        "consolidator_version": "1.0.0",
        "cenario": cenario,
        "evaluator_version": "1.0.2",
        "rubric_version": "1.0",
        "gerado_utc": "2026-11-27T17:14:54Z",
        "rodadas": run_ids,
        "linhas": len(linhas),
        "colunas": len(analisar.COLUNAS),
        "sha256_csv": hashlib.sha256(bruto).hexdigest(),
    }
    caminho.with_name(caminho.name + ".meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return meta


def _ler_csv(caminho):
    with Path(caminho).open(encoding="utf-8", newline="") as arquivo:
        return list(csv.DictReader(arquivo))


def _hash_arquivos(raiz):
    raiz = Path(raiz)
    return {
        caminho.relative_to(raiz).as_posix():
            hashlib.sha256(caminho.read_bytes()).hexdigest()
        for caminho in raiz.rglob("*") if caminho.is_file()
    }


def _snapshot_repo():
    dados = {}
    ignorar = {".git", "node_modules", "__pycache__"}
    for base, diretorios, arquivos in os.walk(RAIZ):
        diretorios[:] = sorted(
            nome for nome in diretorios if nome not in ignorar)
        for nome in sorted(arquivos):
            caminho = Path(base) / nome
            try:
                estado = caminho.stat()
            except OSError:
                continue
            dados[str(caminho.relative_to(RAIZ))] = (
                estado.st_size, estado.st_mtime_ns)
    return dados


class TesteAnalise(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="analise-1.2.0-"))
        cls.linhas = _linhas_81()
        cls.csv = _escrever_csv(
            cls.tmp / "sintetico-site.csv", cls.linhas)
        _escrever_meta(cls.csv, cls.linhas)
        cls.sha_csv = hashlib.sha256(cls.csv.read_bytes()).hexdigest()
        cls.meta = cls.csv.with_name(cls.csv.name + ".meta.json")
        cls.sha_meta = hashlib.sha256(cls.meta.read_bytes()).hexdigest()
        cls.saida_a = cls.tmp / "saida-a"
        cls.saida_b = cls.tmp / "saida-b"
        cls.resultado = analisar.gerar([cls.csv], cls.saida_a, raiz=RAIZ)
        analisar.gerar([cls.csv], cls.saida_b, raiz=RAIZ)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _rodar(self, linhas, nome="caso", meta=True, cenario="site"):
        pasta = Path(tempfile.mkdtemp(prefix=nome + "-", dir=str(self.tmp)))
        csv_path = _escrever_csv(pasta / f"{nome}.csv", linhas)
        if meta:
            _escrever_meta(csv_path, linhas, cenario=cenario)
        saida = pasta / "saida"
        analisar.gerar([csv_path], saida, raiz=RAIZ)
        return csv_path, saida

    # a) CSV válido de 81 linhas e 27 células
    def test_a_csv_valido_81_linhas_27_celulas(self):
        self.assertEqual(analisar.ANALISE_VERSAO, "1.2.0")
        self.assertEqual(self.resultado["linhas"], 81)
        self.assertEqual(self.resultado["celulas"], 27)
        descritiva = _ler_csv(self.saida_a / "descritiva.csv")
        self.assertEqual(len(descritiva), 27)
        self.assertEqual(sum(int(linha["n_rodadas"]) for linha in descritiva),
                         81)
        manifesto = json.loads(
            (self.saida_a / "manifesto.json").read_text(encoding="utf-8"))
        self.assertEqual(manifesto["analise_versao"], "1.2.0")
        self.assertEqual(manifesto["linhas"], 81)
        self.assertEqual(manifesto["colunas"], 20)
        self.assertEqual(manifesto["celulas"], 27)
        self.assertTrue(manifesto["cobertura"]["site"][
            "completo_para_analise"])
        self.assertEqual(manifesto["tabelas"], 13)

    # b) null preservado em tabelas e figuras
    def test_b_null_preservado_sem_zero(self):
        linha = _linha(
            "site", "OpenCode", "gpt-6-luna", "OpenAI", "P1", 1,
            "null", "null", custo="null", nao_observados="null")
        _, saida = self._rodar([linha], nome="nulo")
        descritiva = _ler_csv(saida / "descritiva.csv")
        self.assertEqual(len(descritiva), 1)
        registro = descritiva[0]
        self.assertEqual(registro["media_B"], "null")
        self.assertEqual(registro["media_A"], "null")
        self.assertEqual(registro["media_custo_usd"], "null")
        self.assertEqual(registro["n_B"], "0")
        self.assertEqual(registro["build_proporcao"], "null")
        repeticoes = _ler_csv(saida / "repeticoes.csv")
        self.assertEqual(repeticoes[0]["B"], "null")
        self.assertEqual(repeticoes[0]["A"], "null")
        self.assertEqual(repeticoes[0]["custo_usd"], "null")
        figura = (saida / "figuras" / "calor-B-site-P1.svg").read_text(
            encoding="utf-8")
        self.assertIn("B=null; n=0", figura)
        self.assertIn("sem dado", figura)
        figura_a = (saida / "figuras" / "calor-A-site-P1.svg").read_text(
            encoding="utf-8")
        self.assertIn("A=null; n=0", figura_a)
        self.assertIn("sem dado", figura_a)

    # c) A e B separados, denominador por prompt e critério fora do mapa
    def test_c_A_B_denominadores_por_prompt(self):
        harness = "OpenCode"
        modelo = "gpt-6-luna"
        provedor = "OpenAI"
        linhas = [
            _linha(
                "site", harness, modelo, provedor, "P1", 1,
                "S03;S04;S06;S08;S10", "reprovado"),
            _linha(
                "site", harness, modelo, provedor, "P2", 1,
                "S01;S02;S03;S04", "aprovado"),
            _linha(
                "site", harness, modelo, provedor, "P3", 1,
                "S01;S02;S03", "aprovado"),
        ]
        _, saida = self._rodar(linhas, nome="aderencia")
        descritiva = {
            linha["prompt"]: linha
            for linha in _ler_csv(saida / "descritiva.csv")
        }
        self.assertEqual(descritiva["P1"]["media_B"], "50")
        self.assertEqual(descritiva["P1"]["media_A"], "100")
        self.assertEqual(descritiva["P2"]["media_B"], "40")
        self.assertEqual(descritiva["P2"]["media_A"], "37.5")
        self.assertEqual(descritiva["P3"]["media_B"], "30")
        self.assertEqual(descritiva["P3"]["media_A"], "30")

        protocolo = analisar.carregar_protocolo(RAIZ)
        self.assertEqual(
            len(protocolo["mapeamento"]["site"]["P1"]), 4)
        self.assertEqual(
            len(protocolo["mapeamento"]["site"]["P2"]), 8)
        self.assertEqual(
            len(protocolo["mapeamento"]["site"]["P3"]), 10)
        # S03 não está em P1: entra em B e não em A.
        self.assertNotIn("S03", protocolo["mapeamento"]["site"]["P1"])
        self.assertGreater(float(descritiva["P1"]["media_A"]),
                           float(descritiva["P1"]["media_B"]))
        # S01 não está em P2: entra em B e não em A.
        self.assertNotIn("S01", protocolo["mapeamento"]["site"]["P2"])
        self.assertLess(float(descritiva["P2"]["media_A"]),
                        float(descritiva["P2"]["media_B"]))
        # Em P3 todos os 10 critérios são pedidos: A e B coincidem.
        self.assertEqual(descritiva["P3"]["media_A"],
                         descritiva["P3"]["media_B"])

    # d) todas as figuras e o rodapé obrigatório
    def test_d_figuras_obrigatorias_e_rodape(self):
        esperadas = set(FIGURAS_GLOBAIS)
        for cenario in ("site",):
            for modelo in FIGURAS_POR_CENARIO:
                esperadas.add(modelo.format(c=cenario))
        self.assertEqual(len(esperadas), 26)
        for nome in sorted(esperadas):
            caminho = self.saida_a / nome
            self.assertTrue(caminho.is_file(), nome)
            texto = caminho.read_text(encoding="utf-8")
            self.assertIn("<desc", texto, nome)
            self.assertIn("1.2.0", texto, nome)
            self.assertIn(self.sha_csv, texto, nome)
            self.assertIn(
                "Sem índice composto; leitura descritiva.", texto, nome)
            self.assertIn("n por célula", texto, nome)
            self.assertIn("null por execução", texto, nome)
            self.assertIn("NAO_OBSERVADO:", texto, nome)
            self.assertIn("P1=4", texto, nome)
            self.assertIn("P2=8", texto, nome)
            self.assertIn("P3=10", texto, nome)
            self.assertIn("célula vazia = null/sem dado", texto, nome)
        manifesto = json.loads(
            (self.saida_a / "manifesto.json").read_text(encoding="utf-8"))
        self.assertEqual(manifesto["figuras"], 26)
        self.assertIn(
            "figuras/co-falha-site.svg", manifesto["arquivos"])
        self.assertIn(
            "figuras/custo-por-criterio-site.svg", manifesto["arquivos"])

    # e) determinismo byte a byte
    def test_e_duas_execucoes_byte_a_byte(self):
        hashes_a = _hash_arquivos(self.saida_a)
        hashes_b = _hash_arquivos(self.saida_b)
        self.assertEqual(set(hashes_a), set(hashes_b))
        self.assertEqual(hashes_a, hashes_b)
        self.assertEqual(len(hashes_a), len(
            json.loads((self.saida_a / "manifesto.json").read_text(
                encoding="utf-8"))["arquivos"]))

    # f) nenhum caminho absoluto
    def test_f_sem_caminho_absoluto(self):
        proibidos = [
            str(RAIZ), str(self.tmp), str(self.saida_a), "C:\\",
            "/home/", "/tmp/",
        ]
        for caminho in self.saida_a.rglob("*"):
            if not caminho.is_file():
                continue
            texto = caminho.read_text(encoding="utf-8")
            for proibido in proibidos:
                self.assertNotIn(
                    proibido, texto,
                    f"{caminho.name} contém caminho {proibido!r}")

    # g) nenhuma data/hora de geração, random ou UUID
    def test_g_sem_data_geracao_random_uuid(self):
        for caminho in (self.saida_a / "figuras").glob("*.svg"):
            texto = caminho.read_text(encoding="utf-8")
            self.assertIsNone(RE_ISO.search(texto), caminho.name)
        manifesto_texto = (self.saida_a / "manifesto.json").read_text(
            encoding="utf-8")
        self.assertIsNone(RE_ISO.search(manifesto_texto))
        fonte = (RAIZ / "analise" / "analisar.py").read_text(encoding="utf-8")
        for proibido in ("datetime.now", "time.time", "random", "uuid"):
            self.assertNotIn(proibido, fonte)

    # h) escrita restrita a --saida
    def test_h_escrita_restrita_a_saida(self):
        antes = _snapshot_repo()
        sha_csv = hashlib.sha256(self.csv.read_bytes()).hexdigest()
        sha_meta = hashlib.sha256(self.meta.read_bytes()).hexdigest()
        destino = Path(tempfile.mkdtemp(
            prefix="escrita-", dir=str(self.tmp))) / "saida"
        analisar.gerar([self.csv], destino, raiz=RAIZ)
        depois = _snapshot_repo()
        self.assertEqual(antes, depois)
        self.assertEqual(
            hashlib.sha256(self.csv.read_bytes()).hexdigest(), sha_csv)
        self.assertEqual(
            hashlib.sha256(self.meta.read_bytes()).hexdigest(), sha_meta)

    # i) CSV inválido recusado com código 2 e sem arquivo
    def test_i_csv_invalido_recusado(self):
        pasta = Path(tempfile.mkdtemp(
            prefix="invalido-", dir=str(self.tmp)))
        caminho = pasta / "invalido.csv"
        caminho.write_text(
            "run_id,cenario\nX,SITE\n", encoding="utf-8")
        saida = pasta / "saida"
        codigo = analisar.main(
            ["--csv", str(caminho), "--saida", str(saida)], raiz=RAIZ)
        self.assertEqual(codigo, 2)
        self.assertFalse(saida.exists())
        with self.assertRaises(analisar.ErroAnalise):
            analisar.gerar([caminho], saida, raiz=RAIZ)
        self.assertFalse(saida.exists())

    # j) meta ausente e meta presente
    def test_j_meta_ausente_e_presente(self):
        linha = _linha(
            "site", "Codex", "claude-haiku-5-5", "Anthropic", "P1", 1,
            "S04;S06;S08;S10", "reprovado")
        _, saida_sem = self._rodar([linha], nome="sem-meta", meta=False)
        manifesto = json.loads(
            (saida_sem / "manifesto.json").read_text(encoding="utf-8"))
        self.assertIsNone(manifesto["entradas"][0]["meta"])
        self.assertTrue(any(
            "meta ausente" in aviso for aviso in manifesto["avisos"]))

        csv_path, saida_com = self._rodar(
            [linha], nome="com-meta", meta=True)
        meta = json.loads(csv_path.with_name(
            csv_path.name + ".meta.json").read_text(encoding="utf-8"))
        manifesto = json.loads(
            (saida_com / "manifesto.json").read_text(encoding="utf-8"))
        self.assertEqual(manifesto["entradas"][0]["sha256"],
                         meta["sha256_csv"])
        self.assertEqual(manifesto["entradas"][0]["meta"]["evaluator_version"],
                         meta["evaluator_version"])
        self.assertTrue(
            manifesto["entradas"][0]["meta"]["gerado_utc_presente"])
        self.assertNotIn("gerado_utc\"",
                         json.dumps(manifesto["entradas"][0]["meta"]))

        meta_errado = dict(meta)
        meta_errado["sha256_csv"] = "0" * 64
        csv_path.with_name(csv_path.name + ".meta.json").write_text(
            json.dumps(meta_errado, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        with self.assertRaises(analisar.ErroAnalise):
            analisar.gerar([csv_path], saida_com / "errado", raiz=RAIZ)

    # k) figuras exploratórias declaradas
    def test_k_figuras_exploratorias(self):
        for cenario, nomes in FIGURAS_EXPLORATORIAS.items():
            for nome in nomes:
                texto = (self.saida_a / nome).read_text(encoding="utf-8")
                titulo = re.search(
                    r"<title[^>]*>(.*?)</title>", texto, re.S).group(1)
                descricao = re.search(
                    r"<desc[^>]*>(.*?)</desc>", texto, re.S).group(1)
                self.assertIn("exploratória", titulo.lower(), nome)
                self.assertIn("exploratória", descricao.lower(), nome)
                self.assertIn("1.2.0", texto, nome)
                self.assertIn(self.sha_csv, texto, nome)
                self.assertIn(
                    "Sem índice composto; leitura descritiva.", texto, nome)

    # regressão 1: rodapé no escopo do prompt
    def test_l_rodape_escopo_por_prompt(self):
        figuras_p1 = [
            "figuras/calor-A-site-P1.svg",
            "figuras/calor-B-site-P1.svg",
            "figuras/A-B-site-P1.svg",
            "figuras/criterio-celula-site-P1.svg",
        ]
        figuras_p3 = [
            "figuras/calor-A-site-P3.svg",
            "figuras/calor-B-site-P3.svg",
            "figuras/A-B-site-P3.svg",
            "figuras/criterio-celula-site-P3.svg",
        ]
        for nome in figuras_p1:
            texto = (self.saida_a / nome).read_text(encoding="utf-8")
            self.assertIn("9 célula(s)", texto, nome)
            self.assertIn("27 rodada(s)", texto, nome)
            self.assertIn("custo_usd=0", texto, nome)
        for nome in figuras_p3:
            texto = (self.saida_a / nome).read_text(encoding="utf-8")
            self.assertIn("9 célula(s)", texto, nome)
            self.assertIn("27 rodada(s)", texto, nome)
            self.assertIn("custo_usd=1", texto, nome)

    # regressão 2: máscara de A sem valor de B
    def test_m_mascara_A_sem_valor_de_B(self):
        texto = (self.saida_a / "figuras" /
                 "criterio-celula-site-P1.svg").read_text(encoding="utf-8")
        grupos = re.findall(
            r'<g class="mascara">\s*<title>(.*?)</title>', texto, re.S)
        self.assertTrue(grupos)
        s01 = [rotulo for rotulo in grupos if "critério=S01" in rotulo]
        self.assertTrue(s01)
        for rotulo in s01:
            self.assertIn("não pedido em P1", rotulo)
            self.assertIsNone(re.search(r"valor=\d", rotulo), rotulo)
            self.assertNotIn("100", rotulo)
        for rotulo in grupos:
            self.assertIsNone(re.search(r"valor=\d", rotulo), rotulo)

    # regressão 3: NAO_OBSERVADO não vira zero nem aprovação
    def test_n_nao_observado_indetermina_A(self):
        linhas = [
            _linha(
                "site", "OpenCode", "gpt-6-luna", "OpenAI", "P1", 1,
                "S01;S09", "aprovado", nao_observados="0"),
            _linha(
                "site", "OpenCode", "gpt-6-luna", "OpenAI", "P1", 2,
                "S01;S09", "aprovado", nao_observados="0"),
            _linha(
                "site", "OpenCode", "gpt-6-luna", "OpenAI", "P1", 3,
                "S01", "aprovado", nao_observados="1"),
        ]
        _, saida = self._rodar(linhas, nome="nao-observado")
        repeticoes = {
            linha["repeticao"]: linha
            for linha in _ler_csv(saida / "repeticoes.csv")
        }
        self.assertEqual(repeticoes["1"]["A"], "0")
        self.assertEqual(repeticoes["2"]["A"], "0")
        self.assertEqual(repeticoes["3"]["A"], "null")
        self.assertEqual(repeticoes["1"]["B"], "20")
        self.assertEqual(repeticoes["3"]["B"], "10")

        descritiva = _ler_csv(saida / "descritiva.csv")[0]
        self.assertEqual(descritiva["n_A"], "2")
        self.assertEqual(descritiva["nulos_A"], "1")
        self.assertEqual(descritiva["media_A"], "0")

        cobertura = _ler_csv(saida / "cobertura.csv")[0]
        self.assertEqual(cobertura["A_nulos"], "1")
        self.assertEqual(cobertura["completo_para_analise"], "false")

        figura = (saida / "figuras" /
                  "criterio-celula-site-P1.svg").read_text(encoding="utf-8")
        self.assertIn(
            "critério=S09; métrica=B; valor=100.0; n=2", figura)
        self.assertIn("exclui rodadas com NAO_OBSERVADO", figura)
        self.assertNotIn(
            "critério=S09; métrica=B; valor=66.7; n=3", figura)
        calor = (saida / "figuras" /
                 "calor-A-site-P1.svg").read_text(encoding="utf-8")
        self.assertIn("A=0.0; n=2", calor)
        repeticoes_svg = (saida / "figuras" /
                          "repeticoes-site.svg").read_text(encoding="utf-8")
        self.assertIn("R3=null", repeticoes_svg)

    # regressão 4: escala 0–100 aplicável nas figuras percentuais
    def test_o_escala_percentual(self):
        for nome in ("figuras/co-falha-site.svg",
                     "figuras/nao-observado-site.svg"):
            texto = (self.saida_a / nome).read_text(encoding="utf-8")
            self.assertIn("escala 0–100: sim (percentual", texto, nome)
            self.assertNotIn("escala 0–100: não se aplica", texto, nome)

    # regressão 5: determinismo no CSV novo 1.0.5/1.1
    @unittest.skipUnless(CSV_NOVO.is_file(), "CSV novo 1.0.5 ausente")
    def test_p_determinismo_csv_novo(self):
        with tempfile.TemporaryDirectory(prefix="analise-novo-") as tmp:
            saida_a = Path(tmp) / "a"
            saida_b = Path(tmp) / "b"
            analisar.gerar([CSV_NOVO], saida_a, raiz=RAIZ)
            analisar.gerar([CSV_NOVO], saida_b, raiz=RAIZ)
            hashes_a = _hash_arquivos(saida_a)
            hashes_b = _hash_arquivos(saida_b)
            self.assertEqual(set(hashes_a), set(hashes_b))
            self.assertEqual(hashes_a, hashes_b)
            self.assertEqual(len(hashes_a), 47)
            manifesto = json.loads(
                (saida_a / "manifesto.json").read_text(encoding="utf-8"))
            self.assertEqual(manifesto["analise_versao"], "1.2.0")
            self.assertEqual(manifesto["linhas"], 81)
            self.assertEqual(manifesto["celulas"], 27)
            self.assertEqual(manifesto["figuras"], 26)
            self.assertEqual(manifesto["entradas"][0]["sha256"], SHA_NOVO)
            self.assertTrue(manifesto["cobertura"]["site"][
                "completo_para_analise"])
            for nome in ("figuras/calor-A-site-P1.svg",
                         "figuras/criterio-celula-site-P1.svg"):
                texto = (saida_a / nome).read_text(encoding="utf-8")
                self.assertIn(SHA_NOVO, texto)
                self.assertIn("P1=4", texto)
                self.assertIn("P2=8", texto)
                self.assertIn("P3=10", texto)

    # k.2) limitacao de autocorrecao registrada
    def test_limitacao_autocorrecao(self):
        texto = (self.saida_a / "limitacoes.md").read_text(encoding="utf-8")
        self.assertIn("autocorreção", texto)
        self.assertIn("contrato de 20 colunas", texto)
        self.assertIn("NÃO é calculável", texto)


if __name__ == "__main__":
    unittest.main()
