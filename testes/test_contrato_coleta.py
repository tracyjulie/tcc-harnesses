import copy
import json
import unittest
from pathlib import Path

from coleta import contrato
from consolidar import consolidar

RAIZ = Path(__file__).resolve().parent.parent
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sintetica"


def test_results_valido():
    caminho = (FIXTURE / "SITE-OPENCODE-GPT-6-LUNA-P2-R1" /
               "test-results.json")
    return json.loads(caminho.read_text(encoding="utf-8"))


def summary_valido():
    return {
        "run_id": "SITE-OPENCODE-GPT-6-LUNA-P2-R1",
        "cenario": "site",
        "harness": "OpenCode",
        "modelo": "gpt-6-luna",
        "provedor": "OpenAI",
        "prompt": "P2",
        "repeticao": 1,
        "inicio_utc": "2026-11-22T12:00:00Z",
        "fim_utc": "2026-11-22T12:10:00Z",
        "status_execucao": "completed",
        "duracao_s": 600.0,
        "tokens_entrada": 1200,
        "tokens_saida": 500,
        "custo_usd": 0.0123,
        "metodo_custo": "oficial_por_geracao",
        "build": None,
        "criterios_aprovados": None,
        "criterios_nao_observados": None,
        "autonomia": 100,
        "observacoes": "exit_code=0",
    }


def manifesto_minimo():
    sha = "a" * 64
    return {
        "manifest_version": "1.1",
        "collector_version": "3.2",
        "base_commit": "3c3c4bf",
        "run_id": "SITE-OPENCODE-GPT-6-LUNA-P2-R1",
        "cenario": "site",
        "onda": "R1",
        "ordem": 1,
        "repeticao": 1,
        "harness": "opencode",
        "harness_nome": "OpenCode",
        "harness_versao": "1.18.34",
        "modelo": "GPT-6 Luna",
        "modelo_id": "gpt-6-luna",
        "modelo_efetivo": "openrouter/openai/gpt-6-luna",
        "provedor_declarado": "OpenAI",
        "provedor_efetivo": "OpenAI",
        "provedor_verificado": True,
        "roteador": "openrouter",
        "endpoint": "/v1/chat/completions",
        "ferramentas": ["bash"],
        "parametros_inferencia": {"rotulo_esforco": None},
        "prompt": "P2",
        "prompt_arquivo": "prompts/site-p2.txt",
        "prompt_sha256": sha,
        "prompt_exec_sha256": sha,
        "inicio_utc": "2026-11-22T12:00:00Z",
        "fim_utc": "2026-11-22T12:10:00Z",
        "duracao_s": 600.0,
        "status_execucao": "completed",
        "exit_code": 0,
        "timeout_s": 3600,
        "isolamento": "docker",
        "imagem": "tcc-harness:v1",
        "imagem_id": "sha256:" + "b" * 64,
        "politica_rede": "rede-experimento",
        "politica_rede_preparacao": "host",
        "limites_conteiner": {"cpus": "2"},
        "ambiente": {"TCC_ROTEADOR_KEY": {"presente": True}},
        "starter": "fixtures/site-base",
        "starter_sha256": sha,
        "lockfile_sha256": sha,
        "node_version": "v22.23.5",
        "npm_version": "10.9.9",
        "npm_ci": {"ok": True, "exit_code": 0, "duracao_s": 1.0},
        "workspace_sha256": sha,
        "snapshot_sha256": sha,
        "snapshot_arquivos": 10,
        "artefatos": {"summary.json": {"sha256": sha, "bytes": 10}},
        "summary_sha256": sha,
        "events_summary_sha256": sha,
        "hash_fila": sha,
        "hash_protocolo": sha,
        "autorizacao_sha256": sha,
        "preflight": [{"nome": "x", "estado": "OK", "motivo": "y"}],
        "custo_teto_usd": 0.7,
        "custo_projetado_usd": 0.01,
        "custo_oficial_usd": 0.0123,
        "metodo_custo": "oficial_por_geracao",
        "avisos": [],
        "redacao": {"aplicada": True, "ocorrencias": 0},
    }


class TestSummary(unittest.TestCase):
    def test_vinte_campos_na_ordem(self):
        validado = contrato.validar_summary(summary_valido())
        self.assertEqual(list(validado), list(contrato.CAMPOS_SUMMARY))
        self.assertEqual(len(validado), 20)

    def test_contrato_compativel_com_consolidacao(self):
        esquema = consolidar.carregar_esquema()
        validado = contrato.validar_summary(summary_valido(), esquema)
        consolidar.validar_summary(validado, esquema)
        self.assertEqual(validado["custo_usd"], 0.0123)

    def test_recusa_campo_21(self):
        dados = summary_valido()
        dados["extra"] = 1
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_summary(dados)

    def test_recusa_campo_ausente(self):
        dados = summary_valido()
        del dados["observacoes"]
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_summary(dados)

    def test_recusa_run_id_fora_do_padrao(self):
        dados = summary_valido()
        dados["run_id"] = "../SITE-R1"
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_summary(dados)

    def test_recusa_repeticao_status_e_autonomia(self):
        for campo, valor in (("repeticao", 4), ("status_execucao", "parado"),
                             ("autonomia", 101)):
            with self.subTest(campo=campo):
                dados = summary_valido()
                dados[campo] = valor
                with self.assertRaises(contrato.ErroContrato):
                    contrato.validar_summary(dados)

    def test_recusa_custo_e_metodo_incoerentes(self):
        dados = summary_valido()
        dados["metodo_custo"] = "nao_coletado"
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_summary(dados)
        dados = summary_valido()
        dados["custo_usd"] = None
        dados["metodo_custo"] = "oficial_por_geracao"
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_summary(dados)

    def test_campos_16_a_18_sempre_null_na_coleta(self):
        for campo in ("build", "criterios_aprovados", "criterios_nao_observados"):
            dados = summary_valido()
            dados[campo] = "x"
            with self.assertRaises(contrato.ErroContrato):
                contrato.validar_summary(dados)

    def test_fim_anterior_ao_inicio(self):
        dados = summary_valido()
        dados["fim_utc"] = "2026-11-22T11:59:59Z"
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_summary(dados)


class TestManifesto(unittest.TestCase):
    def test_manifesto_valido(self):
        contrato.validar_manifesto(manifesto_minimo())

    def test_manifesto_sem_campo(self):
        dados = manifesto_minimo()
        del dados["snapshot_sha256"]
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_manifesto(dados)

    def test_manifesto_com_campo_extra(self):
        dados = manifesto_minimo()
        dados["campo_21"] = True
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_manifesto(dados)

    def test_manifesto_sem_run_id_valido(self):
        dados = manifesto_minimo()
        dados["run_id"] = "site-r1"
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_manifesto(dados)


class TestHash(unittest.TestCase):
    def test_hash_json_canonico_independe_da_ordem(self):
        a = {"b": 1, "a": [2, 3]}
        b = {"a": [2, 3], "b": 1}
        self.assertEqual(contrato.hash_json_canonico(a),
                         contrato.hash_json_canonico(b))

    def test_hash_de_texto_e_bytes(self):
        self.assertEqual(contrato.sha256_texto("abc"),
                         contrato.sha256_bytes(b"abc"))


class TestEsquemaVigente(unittest.TestCase):
    def setUp(self):
        self.esquema = consolidar.carregar_esquema(RAIZ)

    def test_summary_valido_aceito_e_campo_faltante_recusado(self):
        validado = contrato.validar_summary(summary_valido())
        consolidar.validar_summary(validado, self.esquema)

        dados = summary_valido()
        del dados["observacoes"]
        with self.assertRaises(contrato.ErroContrato):
            contrato.validar_summary(dados)
        with self.assertRaises(consolidar.ErroConsolidacao):
            consolidar.validar_summary(dados, self.esquema)

    def test_test_results_valido_aceito_e_estado_fora_do_enum_recusado(self):
        dados = test_results_valido()
        consolidar.validar_test_results(dados, self.esquema)

        invalido = copy.deepcopy(dados)
        invalido["criterios"][0]["estado"] = "ZERO"
        with self.assertRaises(consolidar.ErroConsolidacao) as erro:
            consolidar.validar_test_results(invalido, self.esquema)
        self.assertIn("enum", str(erro.exception))


if __name__ == "__main__":
    unittest.main()
