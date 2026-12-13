import json
import os
import sqlite3
import stat
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from coleta import custo, orcamento


@contextmanager
def banco_router(linhas=()):
    """Banco ``usageHistory`` temporario, isolado do 9router do host."""
    with tempfile.TemporaryDirectory() as tmp:
        caminho = Path(tmp) / "data.sqlite"
        con = sqlite3.connect(caminho)
        con.execute(
            "CREATE TABLE usageHistory (id TEXT, timestamp TEXT, provider TEXT,"
            " model TEXT, promptTokens INTEGER, completionTokens INTEGER,"
            " cost REAL, tokens TEXT, connectionId TEXT)")
        con.executemany(
            "INSERT INTO usageHistory VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            linhas)
        con.commit()
        con.close()
        anterior = os.environ.get(custo.VARIAVEL_BANCO_ROUTER)
        os.environ[custo.VARIAVEL_BANCO_ROUTER] = tmp
        try:
            yield caminho
        finally:
            if anterior is None:
                os.environ.pop(custo.VARIAVEL_BANCO_ROUTER, None)
            else:
                os.environ[custo.VARIAVEL_BANCO_ROUTER] = anterior


@contextmanager
def sem_banco_router():
    """Diretorio sem ``data.sqlite``: contingencia de analytics ou estimativa."""
    with tempfile.TemporaryDirectory() as tmp:
        anterior = os.environ.get(custo.VARIAVEL_BANCO_ROUTER)
        os.environ[custo.VARIAVEL_BANCO_ROUTER] = tmp
        try:
            yield tmp
        finally:
            if anterior is None:
                os.environ.pop(custo.VARIAVEL_BANCO_ROUTER, None)
            else:
                os.environ[custo.VARIAVEL_BANCO_ROUTER] = anterior


@contextmanager
def arquivo_genids(ids=("gen-1",), timestamp="2026-11-22T12:00:05Z",
                  endpoint="v1/chat/completions", extras=()):
    """Arquivo JSONL temporario no formato do hook do 9router."""
    with tempfile.TemporaryDirectory() as tmp:
        caminho = Path(tmp) / "genids.jsonl"
        linhas = []
        for gid in ids:
            linhas.append({"timestamp": timestamp, "endpoint": endpoint,
                           "gen_id": gid})
        linhas.extend(extras)
        with caminho.open("w", encoding="utf-8", newline="\n") as f:
            for linha in linhas:
                f.write(json.dumps(linha) + "\n")
        yield caminho


def linha_usagehistory(id="g1", timestamp="2026-11-22T12:00:05Z",
                       provider="openrouter", model="openai/gpt-6-luna",
                       prompt_tokens=100, completion_tokens=50, cost=0.01,
                       tokens='{"cached_tokens": 10, "reasoning_tokens": 5}',
                       conexao="conexao-1"):
    return (id, timestamp, provider, model, prompt_tokens, completion_tokens,
            cost, tokens, conexao)


def detalhe_oficial(id="g1", provider="OpenAI", total_cost=0.02,
                    prompt_tokens=100, completion_tokens=40,
                    model="openai/gpt-6-luna-20261101"):
    return {
        "id": id,
        "created_at": "2026-11-22T12:00:05Z",
        "model": model,
        "provider_name": provider,
        "total_cost": total_cost,
        "usage": total_cost,
        "tokens_prompt": prompt_tokens,
        "tokens_completion": completion_tokens,
        "campo_extra": "nao deve sair",
    }


def analytics_linha(gid="gen-1", provider="OpenAI", total_usage=0.01):
    return {"generation_id": gid, "provider": provider,
            "total_usage": total_usage, "tokens_total": 150}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _responder(self, codigo, corpo):
        bruto = json.dumps(corpo).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(bruto)))
        self.end_headers()
        self.wfile.write(bruto)

    def do_POST(self):
        if self.path != "/api/v1/analytics/query":
            self._responder(404, {})
            return
        tamanho = int(self.headers.get("Content-Length") or 0)
        self.server.corpo = json.loads(self.rfile.read(tamanho) or b"{}")
        sequencia = getattr(self.server, "analytics_sequencia", None)
        if sequencia:
            indice = self.server.post_count
            self.server.post_count = indice + 1
            linhas, truncado = sequencia[min(indice, len(sequencia) - 1)]
        else:
            linhas, truncado = [analytics_linha()], False
        self._responder(200, {"data": {"data": linhas,
                                       "metadata": {"truncated": truncado}}})

    def do_GET(self):
        partes = urlparse(self.path)
        if partes.path != "/api/v1/generation":
            self._responder(404, {})
            return
        self.server.autorizacao = self.headers.get("Authorization")
        geracao = parse_qs(partes.query).get("id", [""])[0]
        if getattr(self.server, "consultas", None) is not None:
            self.server.consultas.append(geracao)
        detalhes = getattr(self.server, "detalhes", None)
        if detalhes is not None:
            if geracao not in detalhes:
                self._responder(404, {})
                return
            valor = detalhes[geracao]
            if isinstance(valor, list):
                indice = getattr(self.server, "detalhe_indices", {})
                usado = indice.get(geracao, 0)
                indice[geracao] = usado + 1
                self.server.detalhe_indices = indice
                valor = valor[min(usado, len(valor) - 1)]
            if valor is None:
                self._responder(404, {})
                return
            self._responder(200, {"data": valor})
            return
        self._responder(200, {"data": {
            "id": geracao,
            "created_at": "2026-11-22T12:00:05Z",
            "model": "openai/gpt-6-luna-20261101",
            "provider_name": "OpenAI",
            "total_cost": 0.01,
            "usage": 0.01,
            "tokens_prompt": 100,
            "tokens_completion": 50,
            "campo_extra": "nao deve sair",
        }})


class ServidorLocal:
    def __init__(self, detalhes=None, analytics=None):
        self.detalhes = detalhes
        self.analytics = analytics

    def __enter__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.detalhes = self.detalhes
        self.httpd.analytics_sequencia = self.analytics
        self.httpd.post_count = 0
        self.httpd.consultas = []
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()
        porta = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{porta}/api/v1"
        return self.httpd, self.base

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class TestCustoPorGenId(unittest.TestCase):
    INICIO = "2026-11-22T12:00:00Z"
    FIM = "2026-11-22T12:00:10Z"

    def test_custo_oficial_por_gen_id_e_tokens(self):
        with sem_banco_router(), arquivo_genids(["gen-1"]) as caminho, \
                ServidorLocal() as (servidor, base):
            dados = custo.atribuir(
                "RUN", self.INICIO, self.FIM, "openrouter", "OpenAI",
                "gpt-6-luna", management_key="chave-falsa",
                api_key="chave-falsa", base_url=base, margem=0,
                gen_ids_caminho=caminho, dormir=lambda _: None)
        self.assertEqual(dados["fonte"], "openrouter")
        self.assertEqual(dados["metodo"], "oficial_por_geracao")
        self.assertAlmostEqual(dados["soma_custo_usd"], 0.01)
        self.assertEqual(dados["tokens_entrada"], 100)
        self.assertEqual(dados["tokens_saida"], 50)
        self.assertFalse(dados["ambiguo"])
        self.assertEqual(servidor.consultas, ["gen-1"])
        self.assertEqual(servidor.autorizacao, "Bear" + "er chave-falsa")
        self.assertEqual(servidor.post_count, 0)
        self.assertEqual(dados["geracoes"][0]["model"],
                         "openai/gpt-6-luna-20261101")

    def test_sem_gen_id_nao_consulta_e_custo_nulo(self):
        with sem_banco_router(), arquivo_genids([]) as caminho, \
                ServidorLocal() as (servidor, base):
            dados = custo.atribuir(
                "RUN", self.INICIO, self.FIM, "openrouter", "OpenAI",
                "gpt-6-luna", management_key="chave", base_url=base,
                margem=0, gen_ids_caminho=caminho)
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertEqual(dados["metodo"], "nao_coletado")
        self.assertIn("gen_id nao capturado", dados["motivo"])
        self.assertEqual(servidor.consultas, [])
        self.assertEqual(servidor.post_count, 0)

    def test_generation_com_retentativa_curta(self):
        esperas = []
        primeiro = detalhe_oficial("gen-1", total_cost=None)
        segundo = detalhe_oficial("gen-1", total_cost=0.02)
        with sem_banco_router(), arquivo_genids(["gen-1"]) as caminho, \
                ServidorLocal({"gen-1": [primeiro, segundo]}) \
                as (servidor, base):
            dados = custo.atribuir(
                "RUN", self.INICIO, self.FIM, "openrouter", "OpenAI",
                "gpt-6-luna", management_key="chave", base_url=base,
                margem=0, gen_ids_caminho=caminho,
                tentativas=2, intervalo=7.0, dormir=esperas.append)
        self.assertEqual(servidor.consultas, ["gen-1", "gen-1"])
        self.assertEqual(esperas, [7.0])
        self.assertAlmostEqual(dados["soma_custo_usd"], 0.02)

    def test_gen_id_sem_custo_apos_tentativas_e_nulo(self):
        esperas = []
        with sem_banco_router(), arquivo_genids(["gen-1", "gen-2"]) \
                as caminho, ServidorLocal(
                    {"gen-1": detalhe_oficial("gen-1")}) as (servidor, base):
            dados = custo.atribuir(
                "RUN", self.INICIO, self.FIM, "openrouter", "OpenAI",
                "gpt-6-luna", management_key="chave", base_url=base,
                margem=0, gen_ids_caminho=caminho,
                tentativas=2, intervalo=1.0, dormir=esperas.append)
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertTrue(dados["ambiguo"])
        self.assertIn("gen-2", dados["motivo"])
        self.assertIn("404", dados["motivo"])
        self.assertEqual(servidor.consultas.count("gen-2"), 2)

    def test_falha_de_generation_nao_vira_zero(self):
        def get_quebrado(*args, **kwargs):
            raise custo.ErroCusto("HTTP 502")

        with sem_banco_router(), arquivo_genids(["gen-1"]) as caminho:
            dados = custo.atribuir(
                "RUN", self.INICIO, self.FIM, "openrouter", "OpenAI",
                "gpt-6-luna", management_key="chave", margem=0,
                gen_ids_caminho=caminho, get=get_quebrado,
                tentativas=1, dormir=lambda _: None)
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertEqual(dados["metodo"], "nao_coletado")
        self.assertIn("HTTP 502", dados["motivo"])

    def test_9router_sem_chave_e_apenas_estimativa(self):
        with sem_banco_router():
            dados = custo.atribuir(
                "RUN", self.INICIO, self.FIM, "9router", "OpenAI",
                "gpt-6-luna", estimativa_9router=0.05, margem=0)
        self.assertEqual(dados["fonte"], "openrouter")
        self.assertEqual(dados["metodo"], "nao_coletado")
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertEqual(dados["custo_estimado_usd"], 0.05)
        self.assertIn("chave de management", dados["motivo"])

    def test_9router_com_management_key_usa_caminho_oficial(self):
        with sem_banco_router(), arquivo_genids(["gen-1"]) as caminho, \
                ServidorLocal() as (servidor, base):
            dados = custo.atribuir(
                "RUN", self.INICIO, self.FIM, "9router", "OpenAI",
                "gpt-6-luna", management_key="chave", api_key="chave",
                base_url=base, margem=0, gen_ids_caminho=caminho)
        self.assertEqual(dados["fonte"], "openrouter")
        self.assertEqual(dados["metodo"], "oficial_por_geracao")
        self.assertAlmostEqual(dados["soma_custo_usd"], 0.01)


class TestLeituraDosGenIds(unittest.TestCase):
    def test_filtro_temporal_endpoint_e_deduplicacao(self):
        extras = [
            {"timestamp": "2026-11-22T12:00:04Z",
             "endpoint": "/v1/messages", "gen_id": "gen-1"},
            {"timestamp": "2026-11-22T12:00:05Z",
             "endpoint": "v1/responses", "gen_id": "gen-2"},
            {"timestamp": "2026-11-22T12:00:06Z",
             "endpoint": "v1/embeddings", "gen_id": "gen-3"},
            {"timestamp": "2026-11-22T12:00:07Z",
             "endpoint": "v1/chat/completions", "gen_id": "gen_invalido"},
            {"timestamp": "2026-11-22T12:00:08Z",
             "endpoint": "v1/chat/completions", "gen_id": "gen-4"},
        ]
        with arquivo_genids(
                ["gen-1", "gen-2"],
                extras=extras + [
                    {"timestamp": "2026-11-22T13:00:00Z",
                     "endpoint": "v1/chat/completions", "gen_id": "gen-5"},
                ]) as caminho:
            lidos = custo.ler_gen_ids(
                "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
                margem=0, caminho=caminho)
        self.assertEqual(lidos, ["gen-1", "gen-2", "gen-4"])

    def test_arquivo_ausente_devolve_lista_vazia(self):
        self.assertEqual(custo.ler_gen_ids(
            "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
            caminho=Path(tempfile.gettempdir()) / "nao-existe-genids.jsonl"),
            [])

    def test_excluir_ignora_ids_conhecidos(self):
        with arquivo_genids(["gen-1", "gen-2"]) as caminho:
            lidos = custo.ler_gen_ids(
                "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
                margem=0, caminho=caminho, excluir=("gen-1",))
        self.assertEqual(lidos, ["gen-2"])


class TestOficialPorGeracao(unittest.TestCase):
    INICIO = "2026-11-22T12:00:00Z"
    FIM = "2026-11-22T12:00:10Z"
    SEM_CHAVE = object()

    def _atribuir(self, linhas, detalhes=None, chaves=True,
                  fonte="openrouter", gen_ids=None,
                  management_key=SEM_CHAVE, api_key=SEM_CHAVE,
                  tentativas=1, get=None):
        if management_key is self.SEM_CHAVE:
            management_key = "chave" if chaves else None
        if api_key is self.SEM_CHAVE:
            api_key = "chave" if chaves else None
        if gen_ids is None:
            gen_ids = list(detalhes) if detalhes is not None else ["gen-1"]
        esperas = []
        with banco_router(linhas), arquivo_genids(gen_ids) as caminho, \
                ServidorLocal(detalhes) as (servidor, base):
            dados = custo.atribuir(
                "RUN", self.INICIO, self.FIM, fonte, "OpenAI", "gpt-6-luna",
                management_key=management_key, api_key=api_key,
                base_url=base, margem=0, dormir=esperas.append,
                gen_ids_caminho=caminho,
                tentativas=tentativas, intervalo=1.0, get=get)
            consultas = list(servidor.consultas)
            posts = servidor.post_count
        self.assertEqual(posts, 0)
        return dados, consultas

    def test_gen_id_do_hook_nao_e_id_da_tabela(self):
        linhas = [
            linha_usagehistory(id="1801", timestamp="2026-11-22T12:00:01Z",
                               cost=0.05),
            linha_usagehistory(id="1802", timestamp="2026-11-22T12:00:05Z",
                               cost=0.03),
        ]
        detalhes = {
            "gen-1": detalhe_oficial("gen-1", total_cost=0.02),
            "gen-2": detalhe_oficial("gen-2", total_cost=0.04,
                                     prompt_tokens=200, completion_tokens=60),
        }
        dados, consultas = self._atribuir(linhas, detalhes)
        self.assertEqual(consultas, ["gen-1", "gen-2"])
        self.assertNotIn("1801", consultas)
        self.assertNotIn("1802", consultas)
        self.assertEqual(dados["fonte"], "openrouter")
        self.assertEqual(dados["metodo"], "oficial_por_geracao")
        self.assertAlmostEqual(dados["soma_custo_usd"], 0.06)
        self.assertAlmostEqual(dados["custo_estimado_usd"], 0.08)
        self.assertEqual(dados["tokens_entrada"], 300)
        self.assertEqual(dados["tokens_saida"], 100)
        self.assertEqual(dados["provedor_observado"], "OpenAI")
        self.assertFalse(dados["provedor_divergente"])
        self.assertNotIn("campo_extra", dados["geracoes"][0])

    def test_geracao_sem_detalhe_oficial_e_null_com_estimativa(self):
        linhas = [
            linha_usagehistory(id="1801", cost=0.05),
            linha_usagehistory(id="1802", cost=0.03),
        ]
        detalhes = {"gen-1": detalhe_oficial("gen-1", total_cost=0.02)}
        dados, consultas = self._atribuir(
            linhas, detalhes, gen_ids=["gen-1", "gen-2"], tentativas=2)
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertNotEqual(dados["soma_custo_usd"], 0.0)
        self.assertAlmostEqual(dados["custo_estimado_usd"], 0.08)
        self.assertEqual(dados["metodo"], "nao_coletado")
        self.assertIn("gen-2", dados["motivo"])
        self.assertIn("404", dados["motivo"])
        self.assertEqual(consultas.count("gen-2"), 2)

    def test_geracao_sem_total_cost_e_null_nunca_zero(self):
        detalhes = {"gen-1": detalhe_oficial("gen-1", total_cost=None)}
        dados, consultas = self._atribuir([], detalhes, tentativas=2)
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertIn("total_cost ausente", dados["motivo"])
        self.assertIsNone(dados["custo_estimado_usd"])
        self.assertEqual(consultas, ["gen-1", "gen-1"])

    def test_chave_ausente_deixa_custo_nulo_com_estimativa(self):
        linhas = [
            linha_usagehistory(id="1801", cost=0.05),
            linha_usagehistory(id="1802", cost=0.03),
        ]
        dados, consultas = self._atribuir(linhas, {}, chaves=False)
        self.assertEqual(consultas, [])
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertAlmostEqual(dados["custo_estimado_usd"], 0.08)
        self.assertIn("chave de management do OpenRouter ausente",
                      dados["motivo"])

    def test_somente_management_key_consulta_custo_oficial(self):
        detalhes = {"gen-1": detalhe_oficial("gen-1", total_cost=0.02)}
        dados, consultas = self._atribuir(
            [], detalhes, management_key="chave", api_key=None)
        self.assertEqual(consultas, ["gen-1"])
        self.assertEqual(dados["metodo"], "oficial_por_geracao")
        self.assertAlmostEqual(dados["soma_custo_usd"], 0.02)
        self.assertFalse(dados["ambiguo"])

    def test_sem_management_key_nao_consulta_mesmo_com_api_key(self):
        dados, consultas = self._atribuir(
            [], {}, management_key=None, api_key="chave")
        self.assertEqual(consultas, [])
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertEqual(dados["metodo"], "nao_coletado")
        self.assertIn("chave de management do OpenRouter ausente",
                      dados["motivo"])

    def test_tres_gen_ids_com_provedores_divergentes_sao_ambiguos(self):
        linhas = [linha_usagehistory(id="1801", cost=0.08)]
        detalhes = {
            "gen-1": detalhe_oficial(
                "gen-1", provider="Anthropic", total_cost=0.000004,
                model="anthropic/claude-haiku-5.5"),
            "gen-2": detalhe_oficial(
                "gen-2", provider="DeepInfra", total_cost=0.000005,
                model="deepseek/deepseek-v4.1-flash"),
            "gen-3": detalhe_oficial(
                "gen-3", provider="OpenAI", total_cost=0.000009,
                model="openai/gpt-6-luna"),
        }
        dados, consultas = self._atribuir(linhas, detalhes)
        self.assertEqual(consultas, ["gen-1", "gen-2", "gen-3"])
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertNotEqual(dados["soma_custo_usd"], 0.0)
        self.assertTrue(dados["ambiguo"])
        self.assertTrue(dados["provedor_divergente"])
        self.assertEqual(dados["metodo"], "nao_coletado")
        self.assertEqual(dados["provedor_observado"], "multiplo")
        self.assertAlmostEqual(dados["custo_estimado_usd"], 0.08)
        self.assertIn("Anthropic", dados["motivo"])
        self.assertIn("DeepInfra", dados["motivo"])
        self.assertIn("OpenAI", dados["motivo"])
        self.assertIn("claude-haiku-5.5", dados["motivo"])
        self.assertIn("deepseek-v4.1-flash", dados["motivo"])
        self.assertEqual(len(dados["geracoes"]), 3)

    def test_modelo_divergente_com_provedor_unico_e_ambiguo(self):
        detalhes = {
            "gen-1": detalhe_oficial(
                "gen-1", provider="OpenAI", total_cost=0.01),
            "gen-2": detalhe_oficial(
                "gen-2", provider="OpenAI", total_cost=0.02,
                model="anthropic/claude-haiku-5.5"),
        }
        dados, _ = self._atribuir([], detalhes)
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertTrue(dados["ambiguo"])
        self.assertEqual(dados["metodo"], "nao_coletado")
        self.assertTrue(dados["provedor_divergente"])
        self.assertIn("modelo divergente", dados["motivo"])

    def test_falha_de_generation_mantem_estimativa_separada(self):
        def get_quebrado(*args, **kwargs):
            raise custo.ErroCusto("HTTP 502")

        linhas = [linha_usagehistory(id="1801", cost=0.07)]
        dados, consultas = self._atribuir(
            linhas, {}, gen_ids=["gen-1"], get=get_quebrado)
        self.assertEqual(consultas, [])
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertAlmostEqual(dados["custo_estimado_usd"], 0.07)
        self.assertIn("HTTP 502", dados["motivo"])

    def test_sem_gen_id_e_null_nunca_zero(self):
        with banco_router([]), sem_banco_router():
            dados = custo.atribuir(
                "RUN", self.INICIO, self.FIM, "openrouter", "OpenAI",
                "gpt-6-luna", management_key="chave", margem=0,
                gen_ids=[])
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertIsNone(dados["custo_estimado_usd"])
        self.assertNotEqual(dados["soma_custo_usd"], 0.0)
        self.assertIn("gen_id nao capturado", dados["motivo"])
        with sem_banco_router():
            contingencia = custo.atribuir(
                "RUN", self.INICIO, self.FIM, "9router", "OpenAI",
                "gpt-6-luna", estimativa_9router=None, margem=0)
        self.assertIsNone(contingencia["soma_custo_usd"])
        self.assertNotEqual(contingencia["soma_custo_usd"], 0.0)

    def test_provedor_oficial_unico_multiplo_e_ausente(self):
        dados, _ = self._atribuir(
            [], {"gen-1": detalhe_oficial("gen-1", provider="OpenAI")})
        self.assertAlmostEqual(dados["soma_custo_usd"], 0.02)
        self.assertFalse(dados["ambiguo"])
        self.assertEqual(dados["provedor_observado"], "OpenAI")

        dados, _ = self._atribuir(
            [], {"gen-1": detalhe_oficial("gen-1", provider="OpenAI"),
                 "gen-2": detalhe_oficial("gen-2", provider="Anthropic")})
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertTrue(dados["ambiguo"])
        self.assertTrue(dados["provedor_divergente"])
        self.assertEqual(dados["provedor_observado"], "multiplo")
        self.assertIn("mais de um provedor", dados["motivo"])

        dados, _ = self._atribuir(
            [], {"gen-1": detalhe_oficial("gen-1", provider=None)})
        self.assertAlmostEqual(dados["soma_custo_usd"], 0.02)
        self.assertIsNone(dados["provedor_observado"])


class TestAnalyticsLegado(unittest.TestCase):
    def test_consulta_direta_permanece_coberta(self):
        with ServidorLocal() as (servidor, base):
            linhas, truncado = custo.consultar_analytics(
                "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
                "chave", base_url=base)
        self.assertFalse(truncado)
        self.assertEqual([l["generation_id"] for l in linhas], ["gen-1"])
        self.assertEqual(servidor.corpo["limit"], 1000)


class TestTetoComEstimativa(unittest.TestCase):
    def test_estimado_nao_entra_no_teto_nem_no_incidente(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "protocolo").mkdir()
            (raiz / "protocolo" / "tetos.json").write_text(json.dumps({
                "teto_por_rodada_usd": {"site": 0.70, "jogo": 1.40,
                                        "app": 3.50},
                "tetos_cumulativos_usd": {
                    "antes_de_abrir_cenario_1": 5.50,
                    "antes_de_abrir_cenario_2": 9.50,
                    "antes_de_abrir_cenario_3": 19.00,
                    "total": 34.00,
                },
            }), encoding="utf-8")
            run_id = "SITE-OPENCODE-GPT-6-LUNA-P1-R1"
            run_dir = raiz / "runs" / run_id
            run_dir.mkdir(parents=True)
            (run_dir / "summary.json").write_text(json.dumps({
                "run_id": run_id,
                "cenario": "site",
                "custo_usd": None,
                "metodo_custo": "nao_coletado",
            }), encoding="utf-8")
            orcamento.registrar(
                raiz, "fim", "site", "R1", run_id=run_id, custo_usd=None,
                custo_estimado_usd=0.99, metodo="nao_coletado")
            self.assertEqual(orcamento.gasto_oficial(raiz), 0.0)
            resumo = orcamento.acumulado_runs(raiz)
            self.assertEqual(resumo["usd"], 0.0)
            self.assertAlmostEqual(resumo["usd_com_pendentes"], 0.70)
            self.assertAlmostEqual(
                resumo["pendentes"][0]["custo_conservador_usd"], 0.70)
            self.assertEqual([e["evento"] for e in orcamento.eventos(raiz)],
                             ["fim"])
            dados = custo.montar_custo(
                "RUN", "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
                "openrouter", "nao_coletado", [], None, 0.99, None, None,
                False, "sem custo oficial")
            novo = custo.aplicar_ao_summary(
                {"custo_usd": 0.70, "metodo_custo": "oficial_por_geracao",
                 "tokens_entrada": None, "tokens_saida": None}, dados)
            self.assertIsNone(novo["custo_usd"])
            self.assertEqual(novo["metodo_custo"], "nao_coletado")


class TestAtribuicao(unittest.TestCase):
    def test_geracao_sem_created_at_e_ambigua(self):
        dados = custo.atribuir_por_geracoes(
            "RUN", "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
            [{"id": "g1", "created_at": None, "model": "openai/gpt-6-luna",
              "provider_name": "OpenAI", "total_cost": 0.01,
              "tokens_prompt": 1, "tokens_completion": 2}],
            "OpenAI", "gpt-6-luna")
        self.assertTrue(dados["ambiguo"])
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertIn("created_at", dados["motivo"])

    def test_provedor_divergente_e_ambigua(self):
        dados = custo.atribuir_por_geracoes(
            "RUN", "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
            [{"id": "g1", "created_at": "2026-11-22T12:00:05Z",
              "model": "openai/gpt-6-luna", "provider_name": "Outro",
              "total_cost": 0.01, "tokens_prompt": 1,
              "tokens_completion": 2}],
            "OpenAI", "gpt-6-luna")
        self.assertTrue(dados["ambiguo"])
        self.assertTrue(dados["provedor_divergente"])
        self.assertIsNone(dados["soma_custo_usd"])

    def test_modelo_divergente_e_ambigua(self):
        dados = custo.atribuir_por_geracoes(
            "RUN", "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
            [{"id": "g1", "created_at": "2026-11-22T12:00:05Z",
              "model": "outro/modelo", "provider_name": "OpenAI",
              "total_cost": 0.01, "tokens_prompt": 1,
              "tokens_completion": 2}],
            "OpenAI", "gpt-6-luna")
        self.assertTrue(dados["ambiguo"])
        self.assertIn("modelo", dados["motivo"])

    def test_sem_geracao_tem_motivo(self):
        dados = custo.atribuir_por_geracoes(
            "RUN", "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
            [], "OpenAI", "gpt-6-luna")
        self.assertIsNone(dados["soma_custo_usd"])
        self.assertIn("sem gen_id", dados["motivo"])


class TestSummaryECustoJson(unittest.TestCase):
    def test_aplicar_ao_summary(self):
        summary = {"run_id": "RUN", "custo_usd": None,
                   "metodo_custo": "nao_coletado", "tokens_entrada": None,
                   "tokens_saida": None}
        dados = custo.montar_custo(
            "RUN", "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
            "openrouter", "oficial_por_geracao", [], 0.2, None, 10, 5,
            False, None)
        novo = custo.aplicar_ao_summary(summary, dados)
        self.assertEqual(novo["custo_usd"], 0.2)
        self.assertEqual(novo["metodo_custo"], "oficial_por_geracao")
        self.assertEqual(novo["tokens_entrada"], 10)
        self.assertEqual(novo["tokens_saida"], 5)

    def test_aplicar_custo_nulo(self):
        summary = {"custo_usd": 1.0, "metodo_custo": "oficial_por_geracao"}
        dados = custo.montar_custo(
            "RUN", "2026-11-22T12:00:00Z", "2026-11-22T12:00:10Z",
            "openrouter", "nao_coletado", [], None, None, None, None,
            False, "sem fonte")
        novo = custo.aplicar_ao_summary(summary, dados)
        self.assertIsNone(novo["custo_usd"])
        self.assertEqual(novo["metodo_custo"], "nao_coletado")

    def test_arquivo_e_somente_leitura(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = custo.escrever(tmp, {"run_id": "RUN"})
            self.assertTrue(caminho.is_file())
            self.assertEqual(stat.S_IMODE(caminho.stat().st_mode) & 0o222, 0)

    def test_num_normaliza_separadores(self):
        self.assertEqual(custo._num("1,25"), 1.25)
        self.assertEqual(custo._num("1.234,56"), 1234.56)
        self.assertIsNone(custo._num(""))
        self.assertIsNone(custo._num(True))


if __name__ == "__main__":
    unittest.main()
