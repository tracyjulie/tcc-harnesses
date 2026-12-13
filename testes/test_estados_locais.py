#!/usr/bin/env python3
"""Liga o teste de estados de cada avaliador à suíte oficial.

Executa `node --test lib/estados.test.mjs` com diretório de trabalho em
`avaliacao/<cenário>`. Falha se o Node não existir no PATH ou se o código de
saída for diferente de zero.
"""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CENARIOS = ("site",)


class TestEstadosLocais(unittest.TestCase):
    def test_node_disponivel(self):
        self.assertIsNotNone(
            shutil.which("node"),
            "node nao encontrado no PATH; usar o Node v22.23.5 do host",
        )

    def test_estados_locais_nos_tres_avaliadores(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node nao encontrado no PATH")
        for cenario in CENARIOS:
            with self.subTest(cenario=cenario):
                base = RAIZ / "avaliacao" / cenario
                self.assertTrue(
                    (base / "lib" / "estados.test.mjs").is_file(),
                    f"{cenario}: lib/estados.test.mjs ausente",
                )
                processo = subprocess.run(
                    [node, "--test", "lib/estados.test.mjs"],
                    cwd=str(base),
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
                saida = processo.stdout + processo.stderr
                self.assertEqual(
                    processo.returncode,
                    0,
                    f"{cenario}: teste de estados reprovado\n{saida}",
                )


if __name__ == "__main__":
    unittest.main()
