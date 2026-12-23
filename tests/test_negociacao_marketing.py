"""Aba Marketing do módulo Negociação (21/12/2026): campanhas e o preço de oferta negociado item a item.

O que este gate trava:
- campanha criada só pelo trade marketing ou pelo gestor, com nome, canal e período válidos;
- o preço de oferta que o comprador põe na negociação vai SOZINHO para a aba, esperando aprovação;
- quem aprova é a direção comercial (marca própria; admin sempre) — nem o comprador nem o gestor de compras;
- preço ou campanha diferente volta a esperar aprovação; o mesmo preço mantém a decisão;
- tudo vai ao histórico da negociação; recusar exige motivo;
- o trade marketing vê produto, preço e período — nunca custo, margem, verba ou as negociações.
"""
from datetime import date, timedelta

import pytest

from negociacao import marketing
from tests.test_negociacao_fase2 import COMP, FORN, _limpar, entrar, erp  # noqa: F401


def _sql(q, args=()):
    import server
    conn = server.get_db(); cur = conn.cursor()
    cur.execute(q, args); conn.commit(); cur.close(); conn.close()


def _limpar_mk():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM neg_oferta_preco WHERE negociacao_id IN (SELECT id FROM neg_negociacao WHERE codfornec = %s)", (FORN,))
        cur.execute("DELETE FROM neg_campanha WHERE nome LIKE 'TESTE MK%%'")


@pytest.fixture
def mk(erp):  # noqa: F811
    _limpar_mk(); _limpar()
    yield erp
    _limpar_mk(); _limpar()


HOJE = date.today()


def _campanha(client, **kw):
    body = {"nome": "TESTE MK encarte", "canais": ["encarte", "instagram"], "inicio": (HOJE + timedelta(days=5)).isoformat(),
            "fim": (HOJE + timedelta(days=12)).isoformat(), "prazo_negociacao": (HOJE + timedelta(days=3)).isoformat(), **kw}
    r = client.post("/negociacao/api/campanhas", json=body)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def _neg(client, cid, oferta=8.99, nid=None):
    body = {"codfornec": FORN, "campanha_id": cid, "itens": [
        {"codprod": 2001, "qt_un": 100, "custo_un": 6.5, "custo_ref": 7.0, "preco_venda": 10.99, "preco_oferta": oferta}]}
    r = client.put(f"/negociacao/api/negociacoes/{nid}", json=body) if nid else client.post("/negociacao/api/negociacoes", json=body)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def _itens(client, cid):
    return client.get(f"/negociacao/api/campanhas/{cid}").get_json()["itens"]


# ───────────────── regras puras ─────────────────

@pytest.mark.parametrize("body,erro", [
    ({"canais": ["encarte"], "inicio": "2027-01-05", "fim": "2027-01-12"}, "nome"),
    ({"nome": "x", "canais": ["tv-inventada"], "inicio": "2027-01-05", "fim": "2027-01-12"}, "canal"),
    ({"nome": "x", "canais": ["encarte"], "inicio": "2027-01-12", "fim": "2027-01-05"}, "antes do início"),
    ({"nome": "x", "canais": ["encarte"], "inicio": "2027-01-05", "fim": "2027-01-12", "prazo_negociacao": "2027-01-20"}, "prazo"),
])
def test_campanha_invalida(body, erro):
    dados, msg = marketing.limpar_campanha(body)
    assert dados is None and erro in msg


def test_situacao_margem_e_desconto():
    assert marketing.situacao("aprovada", "fechada")[0] == "confirmada"
    assert marketing.situacao("aprovada", "conversa")[0] == "aprovada"
    assert marketing.situacao("aguardando", "perdida")[0] == "nao_fechou"
    assert marketing.margem(10, 7.5) == 25.0 and marketing.margem(10, 0) is None
    assert marketing.desconto(10, 8) == 20.0


def test_trade_nao_recebe_custo_nem_margem():
    x = {"codprod": 1, "preco_por": 8, "custo_un": 6, "margem_oferta": 20, "economia_un": 1, "verba_valor": 500, "qt_un": 10}
    assert marketing.para_marketing(x) == {"codprod": 1, "preco_por": 8}


# ───────────────── fluxo pela API ─────────────────

def test_comprador_nao_cria_campanha_e_o_gestor_cria(client, mk, entrar):  # noqa: F811
    entrar("mk-c1@teste.local", codcomprador=COMP)
    r = client.post("/negociacao/api/campanhas", json={"nome": "TESTE MK x", "canais": ["encarte"], "inicio": "2027-01-05", "fim": "2027-01-12"})
    assert r.status_code == 403
    entrar("mk-g1@teste.local", gestor=True)
    cid = _campanha(client)
    ctx = client.get("/negociacao/api/contexto").get_json()
    assert cid in [k["id"] for k in ctx["campanhas"]] and ctx["pode_campanha"] is True


def test_preco_de_oferta_vai_para_a_aba_e_so_a_direcao_aprova(client, mk, entrar):  # noqa: F811
    entrar("mk-g2@teste.local", gestor=True)
    cid = _campanha(client)
    entrar("mk-c2@teste.local", codcomprador=COMP)
    nid = _neg(client, cid)
    [it] = _itens(client, cid)
    assert it["situacao"] == "aguardando" and it["preco_por"] == 8.99 and it["preco_de"] == 10.99
    assert it["margem_oferta"] == pytest.approx(27.7, abs=0.05) and it["economia_un"] == pytest.approx(0.5)
    # comprador e gestor de compras não aprovam
    chave = [{"negociacao_id": nid, "codprod": 2001}]
    assert client.post(f"/negociacao/api/campanhas/{cid}/decidir", json={"aprovar": True, "itens": chave}).status_code == 403
    entrar("mk-g3@teste.local", gestor=True)
    assert client.post(f"/negociacao/api/campanhas/{cid}/decidir", json={"aprovar": True, "itens": chave}).status_code == 403
    # a direção comercial aprova
    entrar("mk-d1@teste.local")
    _sql("UPDATE multpel_users SET aprova_ofertas = true WHERE email = 'mk-d1@teste.local'")
    assert client.get("/negociacao/api/contexto").get_json()["ofertas_aguardando"] >= 1
    r = client.post(f"/negociacao/api/campanhas/{cid}/decidir", json={"aprovar": True, "itens": chave})
    assert r.status_code == 200 and r.get_json()["decididos"] == 1
    assert _itens(client, cid)[0]["situacao"] == "aprovada"
    # vai ao histórico da negociação
    from negociacao import store
    assert any("APROVADO" in (e["texto"] or "") for e in store.obter(nid)["eventos"])


def test_mesmo_preco_mantem_a_aprovacao_preco_novo_volta_a_esperar(client, mk, entrar):  # noqa: F811
    entrar("mk-g4@teste.local", gestor=True)
    cid = _campanha(client)
    _sql("UPDATE multpel_users SET aprova_ofertas = true WHERE email = 'mk-g4@teste.local'")
    nid = _neg(client, cid)
    client.post(f"/negociacao/api/campanhas/{cid}/decidir", json={"aprovar": True, "itens": [{"negociacao_id": nid, "codprod": 2001}]})
    _neg(client, cid, oferta=8.99, nid=nid)                        # edita sem mudar o preço
    assert _itens(client, cid)[0]["situacao"] == "aprovada"
    _neg(client, cid, oferta=8.49, nid=nid)                        # preço novo
    it = _itens(client, cid)[0]
    assert it["situacao"] == "aguardando" and it["preco_por"] == 8.49
    # saiu da campanha: sai da aba
    client.put(f"/negociacao/api/negociacoes/{nid}", json={"codfornec": FORN, "campanha_id": None, "itens": [
        {"codprod": 2001, "qt_un": 100, "custo_un": 6.5, "preco_oferta": 8.49}]})
    assert _itens(client, cid) == []


def test_recusar_exige_motivo(client, mk, entrar):  # noqa: F811
    entrar("mk-g5@teste.local", gestor=True)
    cid = _campanha(client)
    nid = _neg(client, cid)
    _sql("UPDATE multpel_users SET aprova_ofertas = true WHERE email = 'mk-g5@teste.local'")
    chave = [{"negociacao_id": nid, "codprod": 2001}]
    assert client.post(f"/negociacao/api/campanhas/{cid}/decidir", json={"aprovar": False, "itens": chave}).status_code == 400
    r = client.post(f"/negociacao/api/campanhas/{cid}/decidir", json={"aprovar": False, "motivo": "margem baixa", "itens": chave})
    assert r.status_code == 200
    it = _itens(client, cid)[0]
    assert it["situacao"] == "recusada" and it["motivo"] == "margem baixa"


def test_trade_marketing_ve_so_a_aba_e_sem_custo(client, mk, entrar):  # noqa: F811
    entrar("mk-g6@teste.local", gestor=True)
    cid = _campanha(client)
    nid = _neg(client, cid)
    entrar("mk-t1@teste.local")
    _sql("UPDATE multpel_users SET trade_marketing = true WHERE email = 'mk-t1@teste.local'")
    ctx = client.get("/negociacao/api/contexto").get_json()
    assert ctx["papel"] == "marketing" and ctx["pode_campanha"] is True
    [it] = _itens(client, cid)
    for k in ("custo_un", "custo_ref", "margem_oferta", "margem_normal", "economia_un", "verba_valor"):
        assert k not in it
    assert it["preco_por"] == 8.99 and it["preco_de"] == 10.99
    # nada fora da aba Marketing
    assert client.get("/negociacao/api/negociacoes").status_code == 403
    assert client.get(f"/negociacao/api/negociacoes/{nid}").status_code == 403
    assert client.get("/negociacao/api/painel").status_code == 403
    # a planilha dele não tem custo
    x = client.get(f"/negociacao/api/campanhas/{cid}.xlsx")
    assert x.status_code == 200
    from io import BytesIO
    from openpyxl import load_workbook
    cab = [c.value for c in load_workbook(BytesIO(x.data)).active[4]]
    assert "Preço oferta (por)" in cab and "Custo un." not in cab
    assert client.get(f"/negociacao/api/campanhas/{cid}.pdf").data[:4] == b"%PDF"
    # e o trade cria campanha
    assert client.post("/negociacao/api/campanhas", json={"nome": "TESTE MK trade", "canais": ["jornal"],
                                                            "inicio": "2027-02-01", "fim": "2027-02-07"}).status_code == 200


def test_negociacao_sem_campanha_nao_vai_para_a_aba(client, mk, entrar):  # noqa: F811
    entrar("mk-c3@teste.local", codcomprador=COMP)
    r = client.post("/negociacao/api/negociacoes", json={"codfornec": FORN, "campanha_id": 999999, "itens": [
        {"codprod": 2001, "qt_un": 10, "custo_un": 6.5, "preco_oferta": 8.0}]})
    assert r.status_code == 200
    from negociacao import store
    assert store.obter(r.get_json()["id"])["campanha_id"] is None, "campanha que não existe é ignorada"


def test_negociacao_que_nao_fechou_sai_da_conta_e_nao_se_aprova(client, mk, entrar):  # noqa: F811
    """A negociação perdida fica com status "perdida": o item dela não espera aprovação nem conta no aviso."""
    entrar("mk-g7@teste.local", gestor=True)
    cid = _campanha(client)
    nid = _neg(client, cid)
    _sql("UPDATE multpel_users SET aprova_ofertas = true WHERE email = 'mk-g7@teste.local'")
    antes = client.get("/negociacao/api/contexto").get_json()["ofertas_aguardando"]
    r = client.post(f"/negociacao/api/negociacoes/{nid}/acao", json={"acao": "nao_fechou", "motivo_perda": "preco"})
    assert r.status_code == 200, r.get_json()
    assert _itens(client, cid)[0]["situacao"] == "nao_fechou"
    assert client.get("/negociacao/api/contexto").get_json()["ofertas_aguardando"] == antes - 1
    k = next(x for x in client.get("/negociacao/api/campanhas").get_json()["campanhas"] if x["id"] == cid)
    assert k["n_aguardando"] == 0 and k["n_itens"] == 0
    r = client.post(f"/negociacao/api/campanhas/{cid}/decidir", json={"aprovar": True, "itens": [{"negociacao_id": nid, "codprod": 2001}]})
    assert r.get_json()["decididos"] == 0


def test_contador_do_menu_acompanha_a_lista():
    """O número no menu era calculado só ao abrir a página: depois de aprovar, o aviso dizia 14 e o menu 15."""
    from pathlib import Path
    js = Path("static/negociacao/negociacao.js").read_text(encoding="utf-8")
    base = Path("static/negociacao/base.js").read_text(encoding="utf-8")
    assert "function negContador(n)" in base and "negContador(ctx.ofertas_aguardando)" in base
    assert "if (j.aprova_ofertas) negContador(esperando);" in js
