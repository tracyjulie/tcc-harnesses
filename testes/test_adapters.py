import unittest

from coleta.adapters import (ADAPTERS, HARNESSES, claude_code, codex,
                              especificacao, obter, opencode)


class TestAdapters(unittest.TestCase):
    def test_registro_dos_tres_harnesses(self):
        self.assertEqual(HARNESSES, ["opencode", "codex", "claude-code"])
        self.assertEqual(set(ADAPTERS), set(HARNESSES))

    def test_obter_devolve_modulo_do_harness(self):
        self.assertIs(obter("opencode"), opencode)
        self.assertIs(obter("codex"), codex)
        self.assertIs(obter("claude-code"), claude_code)

    def test_obter_harness_desconhecido(self):
        with self.assertRaises(KeyError):
            obter("cursor")

    def test_comando_opencode(self):
        comando = opencode.build_command("gpt-6-luna")
        self.assertTrue(comando.startswith("opencode run "))
        self.assertIn('--model "gpt-6-luna"', comando)
        self.assertIn("--format json", comando)
        self.assertIn("--auto", comando)
        self.assertIn("$(cat prompt.txt)", comando)

    def test_comando_codex(self):
        comando = codex.build_command("claude-haiku-5-5")
        self.assertTrue(comando.startswith("codex exec "))
        self.assertIn("--json", comando)
        self.assertIn('--model "claude-haiku-5-5"', comando)
        self.assertIn("--skip-git-repo-check", comando)
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", comando)
        self.assertIn("< prompt.txt", comando)

    def test_comando_claude_code(self):
        comando = claude_code.build_command("deepseek-v4.1-flash")
        self.assertTrue(comando.startswith("claude -p "))
        self.assertIn('--model "deepseek-v4.1-flash"', comando)
        self.assertIn("--output-format stream-json", comando)
        self.assertIn("--dangerously-skip-permissions", comando)
        for ferramenta in claude_code.FERRAMENTAS:
            self.assertIn(ferramenta, comando)

    def test_nomes_estaveis(self):
        self.assertEqual(opencode.NOME, "OpenCode")
        self.assertEqual(codex.NOME, "Codex")
        self.assertEqual(claude_code.NOME, "Claude Code")

    def test_especificacao_dos_tres_adaptadores(self):
        esperado = {
            "opencode": "/v1/chat/completions",
            "codex": "/v1/responses",
            "claude-code": "/v1/messages",
        }
        for harness, endpoint in esperado.items():
            with self.subTest(harness=harness):
                spec = especificacao(harness)
                self.assertEqual(spec["endpoint"], endpoint)
                self.assertTrue(spec["comando_versao"].endswith("--version"))
                self.assertTrue(spec["formato_eventos"])
                self.assertTrue(spec["variaveis"])

    def test_endpoint_do_modulo_casa_com_especificacao(self):
        self.assertEqual(opencode.ENDPOINT,
                         especificacao("opencode")["endpoint"])
        self.assertEqual(codex.ENDPOINT, especificacao("codex")["endpoint"])
        self.assertEqual(claude_code.ENDPOINT,
                         especificacao("claude-code")["endpoint"])

    def test_modelo_do_cli_por_harness(self):
        from coleta import coletor
        self.assertEqual(coletor.modelo_cli("opencode", "openai/gpt-6-luna"),
                         "tcc/openai/gpt-6-luna")
        self.assertEqual(coletor.modelo_cli("codex", "openai/gpt-6-luna"),
                         "openai/gpt-6-luna")
        self.assertEqual(
            coletor.modelo_cli("claude-code", "openai/gpt-6-luna"),
            "openai/gpt-6-luna")


if __name__ == "__main__":
    unittest.main()
