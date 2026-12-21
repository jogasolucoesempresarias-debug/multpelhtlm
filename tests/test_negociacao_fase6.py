"""Fase 6 do módulo Negociação: acabamento (número brasileiro, teclado, telas estreitas).

O que este gate trava:
- os campos de dinheiro e quantidade leem "7,70", "1.234,56" e "60.000" (milhar) — o campo
  type=number do navegador recusa a vírgula ou lê "60.000" como 60 conforme a máquina;
- nenhum campo de digitar do formulário volta a ser type=number (e o estilo não depende dele:
  foi o que alargou a tabela no tablet);
- Ctrl+Enter salva, Enter anda para o próximo produto;
- em 1024 px as colunas de digitar e a situação não saem da tela.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
_JS = (RAIZ / "static/negociacao/negociacao.js").read_text(encoding="utf-8")
_CSS = (RAIZ / "static/negociacao/negociacao.css").read_text(encoding="utf-8")
NODE = shutil.which("node")


def _num(valores):
    m = re.search(r"  const num = v => \{.*?\n  \};", _JS, re.S)
    assert m, "função num() não encontrada no negociacao.js"
    script = m.group(0) + f"\nconsole.log(JSON.stringify({json.dumps(valores)}.map(num)));"
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, encoding="utf-8")
    return json.loads(out.stdout)


@pytest.mark.skipif(NODE is None, reason="node não instalado")
def test_numero_brasileiro():
    assert _num(["7,70", "1.234,56", "60.000", "60000", "5.5", "R$ 1.500,00", "", "abc", "0,0001"]) == \
        [7.7, 1234.56, 60000, 60000, 5.5, 1500, 0, 0, 0.0001]


def test_campos_de_digitar_nao_sao_type_number():
    for cls in ("nf-cx", "nf-custo"):
        tag = re.search(rf'<input[^>]*class="{cls}"[^>]*>', _JS).group(0)
        assert 'type="text"' in tag and 'inputmode="decimal"' in tag, cls
    for ident in ("nf-verba", "neg-padrao"):
        tag = re.search(rf'<input[^>]*id="{ident}"[^>]*>', _JS).group(0)
        assert 'type="text"' in tag, ident
    assert "input[type=number]" not in _CSS, "estilo do formulário não pode depender do tipo do campo"
    assert "+inp.value" not in _JS and "num(inp.value)" in _JS, "valor digitado passa pelo num()"


def test_atalhos_de_teclado():
    assert "(e.ctrlKey || e.metaKey) && F && F.dados" in _JS, "Ctrl+Enter salva"
    assert "Enter: próximo produto · Ctrl+Enter: salvar · Esc: fechar" in _JS
    assert _JS.count("onkeydown = proximaLinha(tb, inp)") == 3, "Enter anda nas caixas, no custo e no preço de oferta"


def test_tela_estreita():
    bloco = re.search(r"@media \(max-width: 1180px\) \{(.*?)\n\}", _CSS, re.S).group(1)
    for sel in (".neg-itens th:nth-child(4)", ".neg-lista-t th:nth-child(4)", ".neg-conf-t th:nth-child(2)"):
        assert sel in bloco, sel
    # a situação vem logo depois do fornecedor (não some atrás da rolagem)
    assert "<th>Fornecedor</th><th>Situação</th>" in _JS
    # a regra base vem ANTES do @media, senão ela vence e o texto nunca aparece
    assert _CSS.index(".neg-so-estreito { display: none; }") < _CSS.index("@media (max-width: 1180px)")
