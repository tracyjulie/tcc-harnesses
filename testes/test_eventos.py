import json
import tempfile
import unittest
from pathlib import Path

from coleta import eventos


OPENCODE = [
    {"type": "step_start"},
    {"type": "tool", "part": {"tool": "bash", "state": {
        "status": "error", "input": {"command": "npm test"},
        "exit_code": 1}}},
    {"type": "tool", "part": {"tool": "edit", "state": {
        "status": "completed", "input": {"filePath": "src/a.ts"}}}},
    {"type": "tool", "part": {"tool": "bash", "state": {
        "status": "completed", "input": {"command": "npm test"},
        "exit_code": 0}}},
    {"type": "step_finish", "part": {"tokens": {"input": 10, "output": 5},
                                     "cost": 0.01}},
    {"type": "text", "part": {"text": "Posso prosseguir?"}},
]

CODEX = [
    {"type": "thread.started"},
    {"type": "item.completed", "item": {
        "type": "command_execution", "command": "npm test",
        "exit_code": 1, "status": "failed"}},
    {"type": "item.completed", "item": {
        "type": "file_change", "changes": [{"path": "src/a.ts"}]}},
    {"type": "item.completed", "item": {
        "type": "command_execution", "command": "npm test",
        "exit_code": 0, "status": "completed"}},
    {"type": "turn.completed", "usage": {"input_tokens": 10,
                                         "output_tokens": 5}},
    {"type": "item.completed", "item": {
        "type": "agent_message", "text": "Preciso de orientacao?"}},
]

CLAUDE = [
    {"type": "system", "subtype": "init"},
    {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Vou executar o teste."},
        {"type": "tool_use", "id": "t1", "name": "Bash",
         "input": {"command": "npm test"}},
    ]}},
    {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "is_error": True,
         "content": "falhou"},
    ]}},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t2", "name": "Edit",
         "input": {"file_path": "src/a.ts"}},
    ]}},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t3", "name": "Bash",
         "input": {"command": "npm test"}},
    ]}},
    {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t3", "is_error": False,
         "content": "ok"},
    ]}},
    {"type": "result", "subtype": "success", "is_error": False,
     "usage": {"input_tokens": 10, "output_tokens": 5},
     "total_cost_usd": 0.01},
]


def texto(linhas):
    return "\n".join(json.dumps(linha, ensure_ascii=False)
                     for linha in linhas) + "\n"


class TestNormalizacao(unittest.TestCase):
    def _caso(self, harness, linhas):
        eventos_lidos, invalidas = eventos.normalizar(harness, texto(linhas))
        agregado = eventos.agregar("RUN", harness, eventos_lidos, invalidas)
        return eventos_lidos, invalidas, agregado

    def test_opencode(self):
        lidos, invalidas, agregado = self._caso("opencode", OPENCODE)
        self.assertEqual(invalidas, 0)
        self.assertEqual(agregado["tool_calls"], 3)
        self.assertEqual(agregado["test_executions_by_agent"], 2)
        self.assertEqual(agregado["verified_self_corrections"], 1)
        self.assertEqual(agregado["pedidos_orientacao"], 1)
        self.assertEqual(agregado["tokens_entrada"], 10)
        self.assertEqual(agregado["tokens_saida"], 5)
        self.assertEqual(agregado["arquivos_alterados"], ["src/a.ts"])
        self.assertEqual(agregado["ferramentas"]["bash"], 2)

    def test_codex(self):
        lidos, invalidas, agregado = self._caso("codex", CODEX)
        self.assertEqual(invalidas, 0)
        self.assertEqual(agregado["tool_calls"], 3)
        self.assertEqual(agregado["test_executions_by_agent"], 2)
        self.assertEqual(agregado["verified_self_corrections"], 1)
        self.assertEqual(agregado["pedidos_orientacao"], 1)
        self.assertEqual(agregado["ferramentas"]["shell"], 2)

    def test_claude_code(self):
        lidos, invalidas, agregado = self._caso("claude-code", CLAUDE)
        self.assertEqual(invalidas, 0)
        self.assertEqual(agregado["tool_calls"], 3)
        self.assertEqual(agregado["test_executions_by_agent"], 2)
        self.assertEqual(agregado["verified_self_corrections"], 1)
        self.assertEqual(agregado["pedidos_orientacao"], 0)
        self.assertEqual(agregado["tokens_entrada"], 10)
        self.assertEqual(agregado["custo_evento_usd"], 0.01)

    def test_sem_desfecho_de_teste_vira_null(self):
        lidos, invalidas = eventos.normalizar(
            "opencode", json.dumps({"type": "text",
                                    "part": {"text": "ok"}}) + "\n")
        agregado = eventos.agregar("RUN", "opencode", lidos, invalidas)
        self.assertIsNone(agregado["verified_self_corrections"])
        self.assertEqual(agregado["pedidos_orientacao"], 0)

    def test_sem_texto_vira_null_em_orientacao(self):
        lidos, invalidas = eventos.normalizar(
            "codex", json.dumps({"type": "thread.started"}) + "\n")
        agregado = eventos.agregar("RUN", "codex", lidos, invalidas)
        self.assertIsNone(agregado["pedidos_orientacao"])

    def test_linha_invalida_nao_interrompe(self):
        linhas = json.dumps({"type": "thread.started"}) + "\n{quebrado}\n"
        lidos, invalidas = eventos.normalizar("codex", linhas)
        self.assertEqual(len(lidos), 1)
        self.assertEqual(invalidas, 1)

    def test_harness_desconhecido(self):
        with self.assertRaises(eventos.ErroEventos):
            eventos.normalizar("cursor", "")

    def test_gravar_artefatos(self):
        with tempfile.TemporaryDirectory() as tmp:
            agregado = eventos.gravar(tmp, "claude-code", "RUN",
                                      texto(CLAUDE))
            self.assertTrue((Path(tmp) / "events.jsonl").is_file())
            self.assertTrue((Path(tmp) / "events-summary.json").is_file())
            self.assertEqual(agregado["run_id"], "RUN")
            linhas = (Path(tmp) / "events.jsonl").read_text(
                encoding="utf-8").splitlines()
            self.assertEqual(len(linhas), len(
                eventos.normalizar("claude-code", texto(CLAUDE))[0]))


if __name__ == "__main__":
    unittest.main()
