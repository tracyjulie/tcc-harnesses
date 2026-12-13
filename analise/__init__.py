"""Análise descritiva do CSV consolidado, versão 1.2.0.

Lê um ou mais CSV de 20 colunas, no máximo um por cenário, valida a entrada
contra o dicionário, o protocolo e o mapeamento critério por prompt e gera
tabelas, relatórios Markdown, figuras SVG determinísticas e um manifesto com
hashes. O módulo executável é `analise.analisar`; a CLI fica nele para que
`python analise/analisar.py` funcione sem instalação. Nenhum resultado é
estimado: campo não observado permanece `null`, e a análise não produz índice
composto nem intervalo de confiança por célula.
"""

__version__ = "1.2.0"
