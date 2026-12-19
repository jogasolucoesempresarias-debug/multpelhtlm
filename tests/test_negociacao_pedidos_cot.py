"""Pedidos da cotação (PLANO-COTACOES fase D) — a parte pura.

- um pedido por fornecedor contemplado, número legível com a cotação (C12-1, C12-2…);
- quantidade em UNIDADES (a efetiva, já na embalagem do fornecedor) e preço por unidade: a planilha
  do ERP faz preço × quantidade literal; o fator de caixa é o do cadastro do mercado;
- `valor` = mercadorias (vira preço na planilha) e `valor_nf` = com frete (o que sai do orçamento);
- o PDF sai com os campos da especificação; sem chave do Resend, nenhum e-mail é enviado.
"""
from datetime import date

from negociacao import pedidos

COT = {"id": 12, "titulo": "Mercearia", "comprador": "ANA COMPRADORA",
       "itens": [{"id": 1, "qtunitcx": 6}, {"id": 2, "qtunitcx": None}]}
ALT = {"fornecedores": [
    {"forn_id": 7, "codfornec": 501, "fornecedor": "ATACADO A", "mercadorias": 560.0, "frete": 40.0, "total": 600.0,
     "prazo_dias": 3, "condicao_pgto": "28 dias", "email_pedidos": "vendas@a.com",
     "itens": [{"item_id": 1, "codprod": 1001, "descricao": "ARROZ", "qt_efetiva": 108, "preco_un": 4.5, "custo": 486.0,
                "emb_qt": 12, "embalagens": 9},
               {"item_id": 2, "codprod": 1002, "descricao": "FEIJAO", "qt_efetiva": 10, "preco_un": 7.4, "custo": 74.0,
                "emb_qt": 1, "embalagens": 10}]},
    {"forn_id": 8, "codfornec": 502, "fornecedor": "DISTRIB B", "mercadorias": 100.0, "frete": 0.0, "total": 100.0,
     "itens": [{"item_id": 1, "codprod": 1003, "descricao": "OLEO", "qt_efetiva": 20, "preco_un": 5, "custo": 100.0}]}]}


def test_um_pedido_por_fornecedor():
    ps = pedidos.montar(COT, ALT, hoje=date(2026, 12, 19))
    assert [p["n_pedido"] for p in ps] == ["C12-1", "C12-2"]
    a = ps[0]
    assert (a["valor"], a["valor_nf"], a["frete"], a["forma_pgto"], a["mes"]) == (560.0, 600.0, 40.0, "28 dias", "2026-12")
    assert a["itens"][0] == {"codprod": 1001, "descricao": "ARROZ", "qtunitcx": 6.0, "qtd": 108.0, "custo_unit": 4.5,
                             "valor": 486.0, "emb_qt": 12, "embalagens": 9}
    assert "Cotação nº 12" in a["obs"] and "frete R$ 40,00" in a["obs"] and "sem frete" in ps[1]["obs"]


def test_pdf_do_pedido():
    p = pedidos.montar(COT, ALT)[0]
    b = pedidos.pdf(p, p["itens"], COT, {"razao": "SUPERMERCADO EXEMPLO", "cnpj": "00.000.000/0001-00"},
                    {"nome": "Loja Centro", "endereco": "Rua A, 1"})
    assert b[:4] == b"%PDF" and len(b) > 1500


def test_sem_chave_nao_envia(monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    ok, msg = pedidos.enviar_email("vendas@a.com", "Pedido", "<p>x</p>", [("p.pdf", b"%PDF")])
    assert ok is False and "não configurado" in msg
    monkeypatch.setenv("RESEND_API_KEY", "x")
    assert pedidos.enviar_email("", "Pedido", "x", [])[1] == "fornecedor sem e-mail de pedidos"


def test_em_teste_nunca_envia_mesmo_com_chave(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "chave-que-parece-real")
    ok, msg = pedidos.enviar_email("vendas@a.com", "Pedido", "<p>x</p>", [])
    assert ok is False and msg.startswith("teste"), "trava: a bateria nunca dispara e-mail de verdade"
