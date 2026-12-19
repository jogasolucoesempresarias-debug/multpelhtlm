"""Oportunidades pela API (PLANO-COTACOES fase E, §7): o fornecedor oferece no portal, o comprador
recebe a análise e decide.

- a oferta NÃO é negociação até o aceite (não consome o orçamento do comprador);
- o vendedor só oferece pelos fornecedores dele e só vê as próprias ofertas, sem motivo de recusa
  nem análise;
- aceitar refaz a conta com os dados do momento: alerta novo → 409; oferta vencida → não aceita;
  dois cliques → uma negociação só; acima da alçada → vai ao gestor;
- oferta descrita em texto fica sem análise até o comprador ligar ao produto;
- fechar a negociação com a oferta já vencida exige confirmar com o fornecedor.
"""
from datetime import timedelta

import pytest

from negociacao import core
from tests.test_negociacao_fase3 import COMP, FORN_A, FORN_B, OUTRO, PROD1, entrar, erp  # noqa: F401
from tests.test_portal_fornecedor import EM_A, _entrar_vendedor, portal  # noqa: F401

API = "/negociacao/api/oportunidades"


def _limpar():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("SELECT id FROM neg_negociacao WHERE codfornec IN (%s,%s)", (FORN_A, FORN_B))
        ids = [r[0] for r in cur.fetchall()]
        for t in ("neg_evento", "neg_item"):
            cur.execute(f"DELETE FROM {t} WHERE negociacao_id = ANY(%s)", (ids,))
        cur.execute("DELETE FROM neg_negociacao WHERE id = ANY(%s)", (ids,))
        cur.execute("DELETE FROM neg_oportunidade WHERE codfornec IN (%s,%s)", (FORN_A, FORN_B))
        cur.execute("DELETE FROM neg_comprador WHERE codcomprador = %s", (COMP,))


@pytest.fixture
def ficha(portal, erp, monkeypatch):
    """O item do exemplo da especificação: 40 un, giro 5/dia, venda R$ 10; limite de 20 dias."""
    p = {"codprod": PROD1, "qtdisp": 40, "giro_dia": 5, "preco_venda": 10.0, "custo_ult_ent": 7.5, "caixa": 10}
    unidades = []

    def _build(*a, **k):
        from flask import request
        unidades.append(request.args.get("unidade"))
        return [p], {"cobertura_total": 20}, []
    monkeypatch.setattr(erp.ER, "_build_produtos", _build)
    monkeypatch.setattr(erp, "_orcamento_por_comprador", lambda: {})
    _limpar()
    p["_unidades"] = unidades
    yield p
    _limpar()


def _oferta(filial, **k):
    return {"codfornec": FORN_A, "codfilial": filial, "codprod": PROD1, "emb_qt": 10, "qt_emb": 10, "preco_emb": 64, "frete": 60,
            "prazo_dias": 3, "validade": (core.agora_brt().date() + timedelta(days=10)).isoformat(), **k}


def _vendedor(app, client, portal):
    client.post("/negociacao/api/portal/contatos", json={"email": EM_A, "nome": "Vendedor A", "fornecedores": [{"codfornec": FORN_A}]})
    return _entrar_vendedor(app, portal)


def _minhas(v):
    return v.get("/fornecedor/api/inicio").get_json()["secoes"]["negociacao"]["ofertas"]


def test_oferta_analise_e_aceite_viram_uma_negociacao(app, client, entrar, portal, ficha, erp):
    from negociacao import store
    entrar("op-c@teste.local", codcomprador=COMP)
    v = _vendedor(app, client, portal)
    filial = erp._todas_filiais()[0]
    oid = v.post("/fornecedor/api/ofertas", json=_oferta(filial)).get_json()["id"]
    assert not [n for n in store.abertas() if n["codfornec"] == FORN_A], "oferta não consome orçamento"
    pend = [x for x in client.get("/negociacao/api/painel").get_json()["precisa"] if x["tipo"] == "oferta"]
    assert [x["oferta_id"] for x in pend] == [oid] and pend[0]["valor"] == 700.0
    j = client.get(f"{API}/{oid}").get_json()
    a = j["analise"]
    assert (a["cobertura_atual"], a["cobertura_com"], a["custo_un"], a["margem_pct"]) == (8, 28, 7.0, 30.0)
    assert "excesso" in [s["codigo"] for s in a["sinais"]] and j["pode_aceitar"]
    assert filial in [str(f) for f in erp.ER.UNIDADES[ficha["_unidades"][-1]]["estoque"]], "a conta é da filial da oferta"
    vistos = [s["codigo"] for s in a["sinais"]]
    # entre abrir e aceitar, o custo da última entrada caiu: agora a oferta é MAIS cara
    ficha["custo_ult_ent"] = 6.0
    r = client.post(f"{API}/{oid}/aceitar", json={"vistos": vistos})
    assert r.status_code == 409 and r.get_json()["mudou"] and "acima da última entrada" in r.get_json()["error"]
    ficha["custo_ult_ent"] = 7.5
    r = client.post(f"{API}/{oid}/aceitar", json={"vistos": vistos}).get_json()
    neg = store.obter(r["negociacao_id"])
    assert neg["tipo"] == "oportunidade" and neg["status"] == "conversa" and neg["codcomprador"] == COMP
    assert neg["itens"][0]["qt_un"] == 100 and neg["itens"][0]["custo_un"] == 6.4, "o custo do ERP é o da mercadoria"
    assert "frete de R$ 60,00" in neg["obs"] and neg["filial_entrega"] == filial
    assert client.post(f"{API}/{oid}/aceitar", json={"vistos": vistos}).status_code == 409, "segundo clique"
    assert len([n for n in store.abertas() if n["codfornec"] == FORN_A]) == 1
    assert client.get(f"{API}/{oid}").get_json()["analise"]["cobertura_com"] == 28, "guarda a análise da decisão"
    of = _minhas(v)[0]
    assert of["situacao"] == "aceita" and of["negocio"] == "em negociação"
    for proibido in ("cobertura", "margem", "giro", "preco_venda", "motivo", "decidido"):
        assert proibido not in str(_minhas(v))
    # a oferta venceu com a negociação aberta: fechar só confirmando com o fornecedor
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_oportunidade SET validade = current_date - 3 WHERE id = %s", (oid,))
    url = f"/negociacao/api/negociacoes/{neg['id']}"
    assert client.get(url).get_json()["oferta"]["vencida"] is True
    assert client.post(url + "/acao", json={"acao": "fechar"}).status_code == 409
    assert client.post(url + "/acao", json={"acao": "fechar", "confirmo_vencida": True}).get_json()["status"] == "fechada"
    assert "confirmou que mantém" in store.obter(neg["id"])["eventos"][-1]["texto"]
    assert _minhas(v)[0]["negocio"] == "fechada"


def test_acima_da_alcada_vai_ao_gestor_e_falha_no_meio_devolve_a_oferta(app, client, entrar, portal, ficha, erp, monkeypatch):
    from negociacao import store
    entrar("op-c@teste.local", codcomprador=COMP)
    v = _vendedor(app, client, portal)
    store.salvar_alcada(COMP, 100, False, None)
    oid = v.post("/fornecedor/api/ofertas", json=_oferta(erp._todas_filiais()[0])).get_json()["id"]
    criar = store.criar
    monkeypatch.setattr(store, "criar", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        client.post(f"{API}/{oid}/aceitar", json={"vistos": ["excesso"]})
    assert store.oferta_obter(oid)["status"] == "nova", "não virou negociação: volta para a fila"
    monkeypatch.setattr(store, "criar", criar)
    assert client.post(f"{API}/{oid}/aceitar", json={"vistos": ["excesso"]}).get_json()["status"] == "gestor"


def test_quem_pode_ver_e_decidir(app, client, entrar, portal, ficha, erp):
    entrar("op-c@teste.local", codcomprador=COMP)
    v = _vendedor(app, client, portal)
    filial = erp._todas_filiais()[0]
    assert app.test_client().post("/fornecedor/api/ofertas", json=_oferta(filial)).status_code == 401
    assert v.post("/fornecedor/api/ofertas", json=_oferta(filial, codfornec=FORN_B)).status_code == 400, "fornecedor que não é dele"
    assert v.post("/fornecedor/api/ofertas", json=_oferta("filial-x")).status_code == 400
    assert v.post("/fornecedor/api/ofertas", json=_oferta(filial, codprod=1)).status_code == 400, "código inexistente"
    assert v.post("/fornecedor/api/ofertas", json=["x"]).status_code == 400
    oid = v.post("/fornecedor/api/ofertas", json=_oferta(filial)).get_json()["id"]
    entrar("op-o@teste.local", codcomprador=OUTRO)
    assert client.get(f"{API}/{oid}").status_code == 404 and not [o for o in client.get(API).get_json()["ofertas"] if o["id"] == oid]
    assert client.post(f"{API}/{oid}/recusar", json={"motivo": "não quero"}).status_code == 404
    entrar("op-l@teste.local")                                    # leitura: vê, não decide
    assert client.get(f"{API}/{oid}").get_json()["pode_decidir"] is False
    assert client.post(f"{API}/{oid}/aceitar", json={}).status_code == 403
    entrar("op-c@teste.local", codcomprador=COMP)
    assert client.post(f"{API}/{oid}/recusar", json={}).status_code == 400, "sem motivo"
    assert client.post(f"{API}/{oid}/recusar", json={"motivo": "estoque SEGREDO alto"}).status_code == 200
    assert _minhas(v)[0]["situacao"] == "recusada" and "SEGREDO" not in str(v.get("/fornecedor/api/inicio").get_json())
    assert v.post(f"/fornecedor/api/ofertas/{oid}/retirar").status_code == 409, "já respondida"
    # retirar a própria; a de outro fornecedor não existe para ele
    oid2 = v.post("/fornecedor/api/ofertas", json=_oferta(filial)).get_json()["id"]
    assert v.post(f"/fornecedor/api/ofertas/{oid2}/retirar").status_code == 200
    assert client.post(f"{API}/{oid2}/aceitar", json={"vistos": ["excesso"]}).status_code == 409
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_oportunidade SET codfornec = %s, status = 'nova' WHERE id = %s", (FORN_B, oid2))
    assert v.post(f"/fornecedor/api/ofertas/{oid2}/retirar").status_code == 404
    assert oid2 not in [o["id"] for o in _minhas(v)]


def test_texto_livre_liga_ao_produto_e_vencida_nao_aceita(app, client, entrar, portal, ficha, erp):
    from negociacao import store
    entrar("op-c@teste.local", codcomprador=COMP)
    v = _vendedor(app, client, portal)
    filial = erp._todas_filiais()[0]
    assert v.get(f"/fornecedor/api/produtos?cod={PROD1}").get_json()["descricao"] == "ARROZ TESTE 5KG"
    assert set(v.get(f"/fornecedor/api/produtos?cod={PROD1}").get_json()) == {"ok", "codprod", "descricao"}
    assert v.get("/fornecedor/api/produtos?cod=ARROZ").status_code == 404, "não há busca por nome"
    oid = v.post("/fornecedor/api/ofertas", json=_oferta(filial, codprod=None, descricao="Arroz novo 5kg")).get_json()["id"]
    j = client.get(f"{API}/{oid}").get_json()
    assert j["analise"]["sem_analise"] and not j["pode_aceitar"]
    assert client.post(f"{API}/{oid}/aceitar", json={}).status_code == 400
    assert client.put(f"{API}/{oid}/produto", json={"codprod": 1}).status_code == 400
    assert client.put(f"{API}/{oid}/produto", json={"codprod": PROD1}).status_code == 200
    assert client.get(f"{API}/{oid}").get_json()["analise"]["cobertura_com"] == 28
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_oportunidade SET validade = current_date - 3 WHERE id = %s", (oid,))
    j = client.get(f"{API}/{oid}").get_json()
    assert j["oferta"]["situacao"] == "vencida" and not j["pode_aceitar"]
    assert client.post(f"{API}/{oid}/aceitar", json={"vistos": ["excesso", "vencida"]}).status_code == 409
    assert not [x for x in client.get("/negociacao/api/painel").get_json()["precisa"] if x.get("oferta_id") == oid]


def test_limite_de_ofertas_abertas(app, client, entrar, portal, ficha, erp, monkeypatch):
    from negociacao import portal_fornecedor as PF
    monkeypatch.setattr(PF, "MAX_OFERTAS_ABERTAS", 2)
    entrar("op-c@teste.local", codcomprador=COMP)
    v = _vendedor(app, client, portal)
    st = [v.post("/fornecedor/api/ofertas", json=_oferta(erp._todas_filiais()[0])).status_code for _ in range(3)]
    assert st == [200, 200, 400]


def test_endereco_por_loja_vai_no_pedido_e_so_o_gestor_altera(client, entrar, ficha, erp):
    from negociacao import store
    antes = store.config("enderecos")
    filial = erp._todas_filiais()[0]
    try:
        entrar("op-c@teste.local", codcomprador=COMP)
        assert client.put("/negociacao/api/config", json={"enderecos": {filial: "x"}}).status_code == 403
        entrar("op-g@teste.local", gestor=True)
        assert client.put("/negociacao/api/config", json={"enderecos": {"nao-existe": "x"}}).status_code == 400
        assert client.put("/negociacao/api/config", json={"enderecos": {filial: "  Rua  Teste, 10 "}}).status_code == 200
        assert client.get("/negociacao/api/contexto").get_json()["enderecos"][filial] == "Rua Teste, 10"
        assert erp._entrega({"codfilial": filial})["endereco"] == "Rua Teste, 10"
        client.put("/negociacao/api/config", json={"enderecos": {filial: ""}})
        assert erp._entrega({"codfilial": filial})["endereco"] != "", "em branco: o da empresa"
    finally:
        store.config_set("enderecos", antes, None)


def test_modulo_desligado_nada_existe(client, monkeypatch):
    """A instância que não contratou (só Comercial + Compras) não ganha rota nem aba."""
    monkeypatch.setenv("MODULOS", "comercial,compras")
    for url in (API, API + "/1", "/fornecedor/", "/fornecedor/api/inicio", "/fornecedor/api/produtos", "/fornecedor/cotacao/1",
                "/negociacao/api/portal/contatos"):
        assert client.get(url).status_code == 404, url
    for url in ("/fornecedor/api/ofertas", "/fornecedor/api/entrar", API + "/1/aceitar"):
        assert client.post(url, json={}).status_code == 404, url


def test_so_agendamento_abre_o_portal_sem_nada_da_negociacao(app, client, entrar, portal, ficha, erp, monkeypatch):
    entrar("op-c@teste.local", codcomprador=COMP)
    v = _vendedor(app, client, portal)
    monkeypatch.setenv("MODULOS", "compras,agendamento")
    assert set(v.get("/fornecedor/api/inicio").get_json()["secoes"]) == {"agendamento"}
    for url in ("/fornecedor/api/produtos", "/fornecedor/api/cotacao/1/dados", "/fornecedor/api/pedidos/1.pdf"):
        assert v.get(url).status_code == 404, url
    assert v.post("/fornecedor/api/ofertas", json=_oferta(erp._todas_filiais()[0])).status_code == 404
