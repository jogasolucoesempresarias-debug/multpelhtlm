"""Cotação 2.0 (PLANO-COTACOES fase B): proposta completa, embalagem, encerramento com hora, mínimo.

O que este gate trava:
- embalagem: arredonda PARA CIMA até a embalagem fechada (nunca para baixo), com teto de sobra;
  quantidade disponível menor, prazo acima do máximo e proposta vencida tiram a oferta do item;
- a proposta completa (embalagem, disponível, "não atende", frete, pagamento, prazo, validade) e o
  formato antigo da fase 3 continuam aceitos; cada envio vira uma versão guardada;
- encerra em data E hora (pela hora do servidor);
- não publica sem o pedido mínimo de cada convidado; o mínimo é copiado para a cotação.
"""
from datetime import date, datetime, timedelta

import pytest

from negociacao import core
from tests.test_negociacao_fase3 import COMP, FORN_A, FORN_B, PROD1, PROD2, entrar, erp  # noqa: F401


# ═════════════════════════ embalagem e quantidade integral ═════════════════════════

def of(preco_un, emb=1, disp=None, nao=False):
    return {"preco_un": preco_un, "emb_qt": emb, "disponivel_emb": disp, "nao_atende": nao}


def test_embalagem_arredonda_para_cima():
    o = core.oferta_item(120, of(4.5, 12))
    assert (o["elegivel"], o["embalagens"], o["qt_efetiva"], o["custo"], o["sobra_pct"]) == (True, 10, 120, 540.0, 0.0)
    o = core.oferta_item(100, of(4.5, 12))
    assert (o["elegivel"], o["embalagens"], o["qt_efetiva"], o["custo"]) == (True, 9, 108, 486.0), "9 caixas, nunca 8"
    o = core.oferta_item(100, of(4.5, 48))
    assert not o["elegivel"] and "obriga a comprar 144" in o["motivo"], "sobra de 44% passa do teto de 10%"
    assert core.oferta_item(100, of(4.5, 48), teto_pct=50)["elegivel"], "teto configurável"


def test_quantidade_disponivel_prazo_validade_e_nao_atende():
    assert core.oferta_item(100, of(2.0, 1, disp=80)) ["motivo"] == "só tem 80 de 100"
    assert core.oferta_item(100, of(2.0, 10, disp=10))["elegivel"]
    assert "máximo 5" in core.oferta_item(10, of(2.0), prazo_dias=7, prazo_max=5)["motivo"]
    assert "vencida" in core.oferta_item(10, of(2.0), validade="2026-12-01", data_ref=date(2026, 12, 18))["motivo"]
    assert core.oferta_item(10, of(2.0, nao=True))["motivo"] == "não atende"
    assert core.oferta_item(10, None)["motivo"] == "não cotou"


# ═════════════════════════ proposta ═════════════════════════

HOJE = date(2026, 12, 18)


def test_proposta_completa():
    itens, cab = core.validar_proposta({
        "itens": [{"item_id": 1, "emb_qt": "12", "preco_emb": "54,00", "disponivel_emb": "20"},
                  {"item_id": 2, "nao_atende": True}, {"item_id": 3, "preco_emb": ""}],
        "sem_frete": False, "frete": "40,00", "condicao_pgto": "28 dias", "prazo_dias": "3", "validade": "2026-12-28"},
        [1, 2, 3], HOJE)
    assert itens[1] == {"nao_atende": False, "emb_qt": 12, "preco_emb": 54.0, "disponivel_emb": 20.0, "preco_un": 4.5}
    assert itens[2] == {"nao_atende": True} and itens[3] is None
    assert cab == {"obs": None, "prazo_dias": 3, "sem_frete": False, "frete": 40.0, "condicao_pgto": "28 dias",
                   "validade": date(2026, 12, 28)}
    assert core.validar_proposta({"itens": [], "sem_frete": True}, [1], HOJE)[1]["frete"] == 0.0


def test_formato_antigo_e_erros():
    itens, cab = core.validar_proposta({"precos": [{"item_id": 1, "preco_un": "5,5"}], "prazo_dias": 2}, [1], HOJE)
    assert itens[1]["preco_un"] == 5.5 and itens[1]["emb_qt"] == 1 and itens[1]["disponivel_emb"] is None
    assert "frete" not in cab, "a proposta antiga não apaga frete nem condição"
    for corpo, msg in [({"itens": [{"item_id": 9, "preco_emb": 1}]}, "Item"),
                       ({"itens": [{"item_id": 1, "preco_emb": 1, "emb_qt": 2.5}]}, "Embalagem"),
                       ({"itens": [{"item_id": 1, "preco_emb": "abc"}]}, "Confira"),
                       ({"itens": [], "validade": "2026-12-01"}, "Validade"),
                       ({"itens": [], "frete": "-3"}, "Frete"),
                       ({"itens": [{"item_id": 1, "preco_emb": 1}] * 50}, "Envio")]:
        with pytest.raises(ValueError, match=msg):
            core.validar_proposta(corpo, [1], HOJE)


def test_encerramento_com_hora():
    brt = core.BRT
    cot = {"status": "aberta", "encerra_em": datetime(2026, 12, 18, 15, 0, tzinfo=brt).isoformat(), "prazo": "2026-12-18"}
    assert core.cotacao_aceita_resposta(cot, {"id": 1}, datetime(2026, 12, 18, 14, 59, tzinfo=brt))
    assert not core.cotacao_aceita_resposta(cot, {"id": 1}, datetime(2026, 12, 18, 15, 0, tzinfo=brt))
    assert not core.cotacao_aceita_resposta({**cot, "status": "encerrada"}, {"id": 1}, datetime(2026, 12, 18, 9, 0, tzinfo=brt))
    antiga = {"status": "aberta", "prazo": "2026-12-18"}
    assert core.cotacao_aceita_resposta(antiga, {"id": 1}, date(2026, 12, 18)), "cotação antiga: o dia inteiro vale"
    assert core.encerramento("2026-12-20T15:30") == datetime(2026, 12, 20, 15, 30, tzinfo=brt)


def test_comparativo_so_conta_quem_concorre():
    itens = [{"id": 1, "codprod": 10, "qt_un": 100}, {"id": 2, "codprod": 20, "qt_un": 10}]
    forns = [{"id": 7, "codfornec": 1, "fornecedor": "BARATO SEM ESTOQUE"}, {"id": 8, "codfornec": 2, "fornecedor": "OK", "pedido_minimo": 500}]
    precos = [{"cot_forn_id": 7, "item_id": 1, "preco_un": 1.0, "emb_qt": 1, "disponivel_emb": 80},
              {"cot_forn_id": 8, "item_id": 1, "preco_un": 1.2, "emb_qt": 12, "disponivel_emb": 9},
              {"cot_forn_id": 8, "item_id": 2, "preco_un": 3.0, "emb_qt": 1, "nao_atende": False}]
    m = core.comparativo(itens, forns, precos)
    l1 = m["itens"][0]
    assert l1["melhor_forn"] == 8, "a mais barata não tem a quantidade inteira: não concorre"
    assert l1["detalhe"][7]["motivo"] == "só tem 80 de 100" and l1["detalhe"][8]["qt_efetiva"] == 108
    assert m["melhor_total"] == round(108 * 1.2 + 10 * 3.0, 2)
    f8 = next(f for f in m["fornecedores"] if f["id"] == 8)
    assert f8["completo"] and f8["pedido_minimo"] == 500 and f8["total"] == round(108 * 1.2 + 30, 2)


# ═════════════════════════ pela API ═════════════════════════

def _limpar_ficha():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM neg_fornecedor WHERE codfornec IN (%s, %s)", (FORN_A, FORN_B))


def _abrir(client, minimo_a=500, minimo_b=None, encerra=None, **kw):
    enc = encerra or (core.agora_brt() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    fb = {"codfornec": FORN_B}
    if minimo_b is not None:
        fb["pedido_minimo"] = minimo_b
    return client.post("/negociacao/api/cotacoes", json={
        "titulo": "TESTE COT 2.0", "encerra_em": enc,
        "itens": [{"codprod": PROD1, "qt_un": 100}, {"codprod": PROD2, "qt_un": 30}],
        "fornecedores": [{"codfornec": FORN_A, "pedido_minimo": minimo_a, "email_pedidos": "Vendas@Forn-a.com.br"}, fb], **kw})


def test_nao_publica_sem_minimo_e_grava_a_ficha(client, erp, entrar):
    _limpar_ficha()
    entrar("cot2-a@teste.local", codcomprador=COMP)
    r = _abrir(client)
    assert r.status_code == 400 and "FORN B COTACAO" in r.get_json()["error"], "sem mínimo do B: não publica"
    fichas = client.get(f"/negociacao/api/fornecedores/fichas?cods={FORN_A},{FORN_B}").get_json()["fichas"]
    assert fichas[str(FORN_A)]["pedido_minimo"] == 500 and fichas[str(FORN_A)]["email_pedidos"] == "vendas@forn-a.com.br"
    r = _abrir(client, minimo_b=0)
    assert r.status_code == 200
    cot = client.get(f"/negociacao/api/cotacoes/{r.get_json()['id']}").get_json()
    mins = {f["codfornec"]: f["pedido_minimo"] for f in cot["fornecedores"]}
    assert mins == {FORN_A: 500.0, FORN_B: 0.0}, "o mínimo é copiado para a cotação na publicação"
    client.put(f"/negociacao/api/fornecedores/{FORN_A}/ficha", json={"pedido_minimo": 900})
    cot = client.get(f"/negociacao/api/cotacoes/{r.get_json()['id']}").get_json()
    assert {f["codfornec"]: f["pedido_minimo"] for f in cot["fornecedores"]}[FORN_A] == 500.0, "ficha nova não mexe na cotação"
    assert _abrir(client, minimo_b=0, encerra="2020-01-01T10:00").status_code == 400
    assert _abrir(client, minimo_b=0, codfilial="nao-existe").status_code == 400
    _limpar_ficha()


def test_proposta_pelo_link_com_versoes(client, erp, entrar):
    _limpar_ficha()
    entrar("cot2-b@teste.local", codcomprador=COMP)
    r = _abrir(client, minimo_b=0, prazo_max_dias=5).get_json()
    cid = r["id"]
    tok = {l["codfornec"]: l["url"].rsplit("/", 1)[1] for l in r["links"]}[FORN_A]
    d = client.get(f"/cotacao/{tok}/dados").get_json()
    assert d["encerra_em"] and d["prazo_max_dias"] == 5 and d["versao"] == 0
    assert set(d["itens"][0]) == {"id", "descricao", "qt_un", "qtunitcx", "oferta"}, "nada de custo, estoque ou venda"
    i1, i2 = d["itens"][0]["id"], d["itens"][1]["id"]
    prop = {"itens": [{"item_id": i1, "emb_qt": 6, "preco_emb": "130,00", "disponivel_emb": 17},
                      {"item_id": i2, "nao_atende": True}],
            "frete": "35,00", "condicao_pgto": "28 dias", "prazo_dias": 3,
            "validade": (date.today() + timedelta(days=10)).isoformat()}
    assert client.post(f"/cotacao/{tok}", json=prop).get_json()["versao"] == 1
    prop["itens"][0]["preco_emb"] = "126,00"
    assert client.post(f"/cotacao/{tok}", json=prop).get_json()["versao"] == 2
    d = client.get(f"/cotacao/{tok}/dados").get_json()
    assert d["itens"][0]["oferta"]["preco_emb"] == 126.0 and d["itens"][1]["oferta"]["nao_atende"] is True
    assert d["frete"] == 35.0 and d["condicao_pgto"] == "28 dias"
    m = client.get(f"/negociacao/api/cotacoes/{cid}").get_json()["comparativo"]
    det = m["itens"][0]["detalhe"]
    fa = next(f for f in m["fornecedores"] if f["codfornec"] == FORN_A)["id"]
    assert (det[str(fa)]["embalagens"], det[str(fa)]["qt_efetiva"]) == (17, 102), "100 un em caixa de 6 = 17 caixas"
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM neg_cotacao_envio WHERE cot_forn_id = %s", (fa,))
        assert cur.fetchone()[0] == 2, "cada envio fica guardado"
        cur.execute("UPDATE neg_cotacao SET encerra_em = now() - interval '1 second' WHERE id = %s", (cid,))
    assert client.post(f"/cotacao/{tok}", json=prop).status_code == 410, "passou da hora: não entra"
    assert client.get(f"/cotacao/{tok}/dados").get_json()["aceita"] is False
    _limpar_ficha()


def test_ficha_so_quem_pode(client, erp, entrar):
    entrar("cot2-c@teste.local")      # sem comprador e sem gestor = leitura
    assert client.put(f"/negociacao/api/fornecedores/{FORN_A}/ficha", json={"pedido_minimo": 1}).status_code == 403
    entrar("cot2-d@teste.local", codcomprador=COMP)
    assert client.put(f"/negociacao/api/fornecedores/{FORN_A}/ficha", json={"email_pedidos": "sem arroba"}).status_code == 400
    assert client.put("/negociacao/api/fornecedores/1/ficha", json={"pedido_minimo": 1}).status_code == 404
    _limpar_ficha()
