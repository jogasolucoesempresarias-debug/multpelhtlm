"""Negociação como módulo PRÓPRIO (21/12/2026): área `negociacao` na tela inicial, como o Agendamento.

Por quê: o módulo é vendido e medido à parte (a comissão do representante é por módulo) e entra em
cliente que não contratou a Gestão de Estoque. O que este gate trava:
- a área manda: sem a área `negociacao` não entra, mesmo com o Compras;
- funciona com o Compras DESLIGADO (página própria, busca de produto e pedido próprios);
- fechar gera o pedido de compra aqui mesmo, uma vez só, com PDF, planilha do ERP e e-mail;
- o Compras só ganha a ponte do "Cotar", e só para quem tem a área Negociação.
"""
from pathlib import Path

import pytest

from tests.test_negociacao_fase2 import COMP, FORN, OUTRO, _limpar, entrar, erp  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


def _limpar_pedidos():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_negociacao SET pedido_id = NULL WHERE codfornec = %s", (FORN,))
        cur.execute("""DELETE FROM estoque_pedido_itens WHERE pedido_id IN
                         (SELECT id FROM estoque_pedidos WHERE codfornec = %s AND origem = 'NEGOCIACAO')""", (FORN,))
        cur.execute("DELETE FROM estoque_pedidos WHERE codfornec = %s AND origem = 'NEGOCIACAO'", (FORN,))
        cur.execute("DELETE FROM neg_fornecedor WHERE codfornec = %s", (FORN,))


@pytest.fixture
def limpo(erp):  # noqa: F811
    _limpar_pedidos()
    yield erp
    _limpar_pedidos()
    _limpar()


def _nova(client):
    r = client.post("/negociacao/api/negociacoes", json={"codfornec": FORN, "itens": [
        {"codprod": 2001, "qt_un": 120, "custo_un": 30, "qtunitcx": 12, "perc_ipi": 5}]})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


# ───────────────── a área manda ─────────────────

def test_sem_a_area_negociacao_nao_entra_mesmo_com_o_compras(client, erp, entrar):  # noqa: F811
    import server
    entrar("neg-pr0@teste.local", codcomprador=COMP)
    conn = server.get_db(); cur = conn.cursor()
    cur.execute("UPDATE multpel_users SET areas='[\"compras\"]'::jsonb WHERE email='neg-pr0@teste.local'")
    conn.commit(); cur.close(); conn.close()
    from tests.conftest import login_as
    login_as(client, "neg-pr0@teste.local", "senha123")
    assert client.get("/negociacao/api/contexto").status_code == 403
    r = client.get("/negociacao/")
    assert r.status_code in (302, 403) and b"negociacao.js" not in r.data
    # e o Compras dele não traz a ponte do "Cotar"
    assert b"ponte-compras.js" not in client.get("/estoque/").data


def test_com_a_area_abre_a_pagina_propria_e_o_compras_so_ganha_a_ponte(client, erp, entrar):  # noqa: F811
    entrar("neg-pr1@teste.local", codcomprador=COMP)
    html = client.get("/negociacao/").get_data(as_text=True)
    assert "/static/negociacao/base.js" in html and "/static/negociacao/negociacao.js" in html
    assert html.index("/static/negociacao/base.js") < html.index("/static/negociacao/negociacao.js"), "a base dá as funções de tela que o módulo usa"
    assert "estoque.js" not in html, "a página do módulo não carrega o Compras"
    est = client.get("/estoque/").get_data(as_text=True)
    assert "/static/negociacao/ponte-compras.js" in est and "/static/negociacao/negociacao.js" not in est
    assert est.index("ponte-compras.js") < est.index("/static/estoque/estoque.js")


def test_funciona_com_o_compras_desligado(client, erp, entrar, monkeypatch):  # noqa: F811
    import server
    monkeypatch.setenv("MODULOS", "negociacao")
    monkeypatch.setattr(server, "MODULOS", ["negociacao"])
    entrar("neg-pr2@teste.local", codcomprador=COMP)
    assert client.get("/negociacao/").status_code == 200
    assert client.get("/negociacao/api/contexto").status_code == 200
    r = client.get("/negociacao/api/produtos/busca?q=2001")
    assert r.status_code == 200 and r.get_json()["ok"]
    assert client.get("/").headers.get("Location", "").endswith("/negociacao/")


# ───────────────── fechar = pedido gerado aqui ─────────────────

def test_fechar_gera_o_pedido_uma_vez_so(client, limpo, entrar):  # noqa: F811
    entrar("neg-pr3@teste.local", codcomprador=COMP)
    nid = _nova(client)
    r = client.post(f"/negociacao/api/negociacoes/{nid}/pedido", json={})
    assert r.status_code == 200, r.get_json()
    pid = r.get_json()["pedido_id"]
    neg = client.get(f"/negociacao/api/negociacoes/{nid}").get_json()["negociacao"]
    assert neg["status"] == "fechada" and neg["pedido_id"] == pid
    from estoque import store as ES
    pe, itens = ES.pedido_get(pid), ES.pedido_itens(pid)
    assert pe["origem"] == "NEGOCIACAO" and pe["n_pedido"] == f"N{nid}" and pe["status"] == "ABERTO"
    assert float(pe["valor"]) == 3600 and float(pe["valor_nf"]) == pytest.approx(3780)
    assert [(int(i["codprod"]), float(i["qtd"]), float(i["custo_unit"])) for i in itens] == [(2001, 120, 30)]
    # 2º clique: mesmo pedido, nada novo
    r2 = client.post(f"/negociacao/api/negociacoes/{nid}/pedido", json={})
    assert r2.status_code == 200 and r2.get_json()["pedido_id"] == pid
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM estoque_pedidos WHERE codfornec = %s AND origem = 'NEGOCIACAO'", (FORN,))
        assert cur.fetchone()[0] == 1


def test_pdf_planilha_e_email_do_pedido(client, limpo, entrar, monkeypatch):  # noqa: F811
    entrar("neg-pr4@teste.local", codcomprador=COMP)
    nid = _nova(client)
    pid = client.post(f"/negociacao/api/negociacoes/{nid}/pedido", json={}).get_json()["pedido_id"]
    r = client.get(f"/negociacao/api/pedidos/{pid}.pdf")
    assert r.status_code == 200 and r.mimetype == "application/pdf" and r.data[:4] == b"%PDF"
    r = client.get(f"/negociacao/api/pedidos/{pid}.xlsx")
    assert r.status_code == 200 and "spreadsheetml" in r.mimetype
    enviados = []
    from negociacao import pedidos as P
    monkeypatch.setattr(P, "enviar_email", lambda para, assunto, html, anexos: (enviados.append(para), (True, "ok"))[1])
    r = client.post(f"/negociacao/api/pedidos/{pid}/enviar", json={"email": "pedidos@forn.teste"})
    assert r.status_code == 200, r.get_json()
    assert enviados == ["pedidos@forn.teste"]
    # o e-mail fica na ficha: a próxima negociação já vem com ele
    nid2 = _nova(client)
    assert client.post(f"/negociacao/api/negociacoes/{nid2}/pedido", json={}).get_json()["email_pedidos"] == "pedidos@forn.teste"


def test_outro_comprador_nao_ve_o_pedido(client, limpo, entrar):  # noqa: F811
    entrar("neg-pr5@teste.local", codcomprador=COMP)
    nid = _nova(client)
    pid = client.post(f"/negociacao/api/negociacoes/{nid}/pedido", json={}).get_json()["pedido_id"]
    entrar("neg-pr6@teste.local", codcomprador=OUTRO)
    assert client.get(f"/negociacao/api/pedidos/{pid}.pdf").status_code == 404
    assert client.get(f"/negociacao/api/pedidos/{pid}.xlsx").status_code == 404
    assert client.post(f"/negociacao/api/negociacoes/{nid}/pedido", json={}).status_code == 404


def test_pedido_que_nao_e_do_modulo_nao_sai_por_aqui(client, limpo, entrar):  # noqa: F811
    """Pedido lançado no Compras (origem NOSSO_SISTEMA) não sai pelas rotas da Negociação."""
    from estoque import store as ES
    entrar("neg-pr7@teste.local", codcomprador=COMP)
    pid = ES.pedido_add({"data_pedido": "2026-12-01", "mes": "2026-12", "comprador": "X", "codfornec": FORN,
                         "fornecedor": "F", "n_pedido": "TESTE-PR7", "valor": 10, "valor_nf": 10, "itens": []})
    try:
        assert client.get(f"/negociacao/api/pedidos/{pid}.xlsx").status_code == 404
    finally:
        conn = ES.get_db()
        with conn, conn.cursor() as cur:
            cur.execute("DELETE FROM estoque_pedidos WHERE id = %s", (pid,))
        conn.close()


# ───────────────── gates de código ─────────────────

def test_o_modulo_nao_chama_rotas_do_compras():
    js = (ROOT / "static" / "negociacao" / "negociacao.js").read_text(encoding="utf-8")
    assert "/estoque/" not in js, "a página do módulo existe sem o Compras"
    for fora in ("modalPedido", "_prodItem", "produtosAll", "NAV_EXTRA"):
        assert fora not in js
