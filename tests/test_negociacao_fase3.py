"""Fase 3 do módulo Negociação: cotação com link para o fornecedor.

A página do fornecedor é a ÚNICA porta do sistema aberta sem login. O que este gate trava:
- desligado, não existe; o banco guarda só o HASH do código do link;
- o fornecedor vê só o que é e quanto (nada de custo, estoque, preço de venda, código interno ou
  outro fornecedor) e só responde a própria cotação, com preço válido, até o fim do prazo;
- link novo mata o antigo; cancelar e encerrar fecham a porta; cabeçalhos e limite por IP.
"""
from datetime import date, timedelta

import pytest

from negociacao import core
from tests.conftest import _criar_usuario, _remover_usuario, login_as

LIGADO = "comercial,compras,negociacao"
FORN_A, FORN_B, COMP, OUTRO = 990011, 990012, 77, 78
PROD1, PROD2 = 2101, 2102


@pytest.fixture
def erp(monkeypatch):
    monkeypatch.setenv("MODULOS", LIGADO)
    from negociacao import routes as R, store, publico
    monkeypatch.setattr(R.ER, "_cadastro_fornecedores", lambda: {
        FORN_A: {"FORNECEDOR": "FORN A COTACAO", "CODCOMPRADOR": COMP},
        FORN_B: {"FORNECEDOR": "FORN B COTACAO", "CODCOMPRADOR": COMP}})
    monkeypatch.setattr(R.ER, "_compradores_map", lambda: {COMP: "COMPRADOR COT", OUTRO: "OUTRO COT"})
    monkeypatch.setattr(R.ER, "_cadastro_produtos", lambda: {
        PROD1: {"DESCRICAO": "ARROZ TESTE 5KG", "QTUNITCX": 6, "CODEPTO": 2},
        PROD2: {"DESCRICAO": "FEIJAO TESTE 1KG", "QTUNITCX": 10, "CODEPTO": 2}})
    monkeypatch.setattr(R.ER, "_build_produtos", lambda *a, **k: (
        [{"codprod": PROD1, "custo_unit": 22.0, "custo_ult_ent": 22.6, "preco_venda": 27.9, "caixa": 6},
         {"codprod": PROD2, "custo_unit": 6.9, "preco_venda": 8.99, "caixa": 10}], {}, []))
    publico._VISTOS.clear()
    store.garantir()
    yield R
    with store._conn() as c, c.cursor() as cur:
        cur.execute("""DELETE FROM neg_cotacao_envio WHERE cot_forn_id IN (SELECT f.id FROM neg_cotacao_forn f
                         JOIN neg_cotacao c ON c.id = f.cotacao_id WHERE c.titulo LIKE 'TESTE COT%%')""")
        cur.execute("DELETE FROM neg_fornecedor WHERE codfornec IN (%s, %s)", (FORN_A, FORN_B))
        cur.execute("""DELETE FROM neg_cotacao_preco WHERE cot_forn_id IN (SELECT f.id FROM neg_cotacao_forn f
                         JOIN neg_cotacao c ON c.id = f.cotacao_id WHERE c.titulo LIKE 'TESTE COT%%')""")
        cur.execute("DELETE FROM neg_cotacao_forn WHERE cotacao_id IN (SELECT id FROM neg_cotacao WHERE titulo LIKE 'TESTE COT%%')")
        cur.execute("DELETE FROM neg_cotacao_item WHERE cotacao_id IN (SELECT id FROM neg_cotacao WHERE titulo LIKE 'TESTE COT%%')")
        cur.execute("DELETE FROM neg_cotacao WHERE titulo LIKE 'TESTE COT%%'")


@pytest.fixture
def entrar(client):
    criados = []

    def _e(email, codcomprador=None, gestor=False):
        _criar_usuario(email, "senha123", role="viewer", must_change=False)
        import server
        conn = server.get_db(); cur = conn.cursor()
        cur.execute("UPDATE multpel_users SET areas='[\"compras\",\"negociacao\"]'::jsonb, ativo=true, codcomprador=%s, "
                    "gestor_compras=%s WHERE email=%s", (codcomprador, gestor, email))
        conn.commit(); cur.close(); conn.close()
        criados.append(email)
        login_as(client, email, "senha123")
    yield _e
    for e in criados:
        _remover_usuario(e)


def _criar(client, prazo=None):
    r = client.post("/negociacao/api/cotacoes", json={
        "titulo": "TESTE COT semana", "prazo": (prazo or date.today() + timedelta(days=2)).isoformat(),
        "itens": [{"codprod": PROD1, "qt_un": 60}, {"codprod": PROD2, "qt_un": 100}],
        # cotação 2.0: o pedido mínimo de cada convidado é obrigatório (0 = sem mínimo)
        "fornecedores": [{"codfornec": FORN_A, "pedido_minimo": 0}, {"codfornec": FORN_B, "pedido_minimo": 0}]})
    assert r.status_code == 200, r.get_json()
    j = r.get_json()
    tokens = {l["codfornec"]: l["url"].rsplit("/", 1)[1] for l in j["links"]}
    return j["id"], tokens


# ───────────────── desligado / acesso ─────────────────

def test_desligado_a_pagina_publica_nao_existe(client, monkeypatch):
    monkeypatch.setenv("MODULOS", "comercial,compras")
    assert client.get("/cotacao/qualquer").status_code == 404
    assert client.get("/cotacao/qualquer/dados").status_code == 404
    assert client.post("/cotacao/qualquer", json={}).status_code == 404


def test_codigo_inexistente_nao_revela_nada(client, erp):
    assert client.get("/cotacao/naoexiste/dados").status_code == 404
    r = client.get("/cotacao/naoexiste")
    assert r.status_code == 404 and b"Link inv" in r.data


def test_banco_guarda_so_o_hash(client, erp, entrar):
    entrar("cot-c1@teste.local", codcomprador=COMP)
    cid, tokens = _criar(client)
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("SELECT token_hash FROM neg_cotacao_forn WHERE cotacao_id = %s", (cid,))
        hashes = {r[0] for r in cur.fetchall()}
    assert all(t not in hashes for t in tokens.values())
    assert {store.hash_token(t) for t in tokens.values()} == hashes
    assert all(len(t) >= 30 for t in tokens.values())


# ───────────────── o que o fornecedor vê e responde ─────────────────

def test_fornecedor_ve_so_o_que_e_e_quanto(client, erp, entrar):
    entrar("cot-c2@teste.local", codcomprador=COMP)
    cid, tokens = _criar(client)
    client.get("/logout")                                    # o fornecedor não tem login
    j = client.get(f"/cotacao/{tokens[FORN_A]}/dados").get_json()
    assert j["ok"] and j["aceita"] and j["fornecedor"] == "FORN A COTACAO"
    texto = str(j)
    for proibido in ("custo", "preco_venda", "codprod", "22.6", "27.9", "FORN B", "estoque"):
        assert proibido not in texto, proibido
    assert {i["descricao"] for i in j["itens"]} == {"ARROZ TESTE 5KG", "FEIJAO TESTE 1KG"}


def test_resposta_valida_cai_no_comparativo(client, erp, entrar):
    entrar("cot-c3@teste.local", codcomprador=COMP)
    cid, tokens = _criar(client)
    itens = client.get(f"/cotacao/{tokens[FORN_A]}/dados").get_json()["itens"]
    ids = {i["descricao"]: i["id"] for i in itens}
    r = client.post(f"/cotacao/{tokens[FORN_A]}", json={"precos": [
        {"item_id": ids["ARROZ TESTE 5KG"], "preco_un": "21,80"}, {"item_id": ids["FEIJAO TESTE 1KG"], "preco_un": "6,75"}],
        "prazo_dias": "7", "obs": "28 dias"})
    assert r.status_code == 200
    client.post(f"/cotacao/{tokens[FORN_B]}", json={"precos": [{"item_id": ids["ARROZ TESTE 5KG"], "preco_un": 21.5}]})
    d = client.get(f"/negociacao/api/cotacoes/{cid}").get_json()
    m = d["comparativo"]
    arroz = next(l for l in m["itens"] if l["codprod"] == PROD1)
    assert arroz["melhor"] == 21.5
    assert m["tudo_com"]["fornecedor"] == "FORN A COTACAO"       # só o A cotou tudo
    assert m["n_respondidos"] == 2
    assert m["melhor_total"] == round(60 * 21.5 + 100 * 6.75, 2)


def test_preco_invalido_e_item_de_fora_sao_recusados(client, erp, entrar):
    entrar("cot-c4@teste.local", codcomprador=COMP)
    cid, tokens = _criar(client)
    item = client.get(f"/cotacao/{tokens[FORN_A]}/dados").get_json()["itens"][0]["id"]
    t = tokens[FORN_A]
    assert client.post(f"/cotacao/{t}", json={"precos": [{"item_id": 999999, "preco_un": 1}]}).status_code == 400
    assert client.post(f"/cotacao/{t}", json={"precos": [{"item_id": item, "preco_un": -3}]}).status_code == 400
    assert client.post(f"/cotacao/{t}", json={"precos": [{"item_id": item, "preco_un": "abc"}]}).status_code == 400
    assert client.post(f"/cotacao/{t}", json={"precos": [{"item_id": item, "preco_un": ""}]}).status_code == 400
    assert client.post(f"/cotacao/{t}", data="x", content_type="text/plain").status_code == 400


# ───────────────── ciclo do link ─────────────────

def test_link_novo_mata_o_antigo_e_cancelar_fecha(client, erp, entrar):
    entrar("cot-c5@teste.local", codcomprador=COMP)
    cid, tokens = _criar(client)
    fids = {f["codfornec"]: f["id"] for f in client.get(f"/negociacao/api/cotacoes/{cid}").get_json()["fornecedores"]}
    novo = client.post(f"/negociacao/api/cotacoes/{cid}/fornecedores/{fids[FORN_A]}/link").get_json()["url"].rsplit("/", 1)[1]
    assert client.get(f"/cotacao/{tokens[FORN_A]}/dados").status_code == 404
    assert client.get(f"/cotacao/{novo}/dados").status_code == 200
    client.post(f"/negociacao/api/cotacoes/{cid}/fornecedores/{fids[FORN_B]}/revogar")
    assert client.get(f"/cotacao/{tokens[FORN_B]}/dados").status_code == 404


def test_encerrada_ou_vencida_nao_aceita_preco(client, erp, entrar):
    entrar("cot-c6@teste.local", codcomprador=COMP)
    cid, tokens = _criar(client)
    item = client.get(f"/cotacao/{tokens[FORN_A]}/dados").get_json()["itens"][0]["id"]
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        # cotação 2.0 encerra em data E hora: passou do encerramento (1 minuto atrás)
        cur.execute("UPDATE neg_cotacao SET prazo = %s, encerra_em = now() - interval '1 minute' WHERE id = %s",
                    (date.today() - timedelta(days=1), cid))
    assert client.get(f"/cotacao/{tokens[FORN_A]}/dados").get_json()["aceita"] is False
    assert client.post(f"/cotacao/{tokens[FORN_A]}", json={"precos": [{"item_id": item, "preco_un": 5}]}).status_code == 410
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao SET prazo = %s, encerra_em = now() + interval '3 days' WHERE id = %s",
                    (date.today() + timedelta(days=3), cid))
    client.post(f"/negociacao/api/cotacoes/{cid}/encerrar")
    assert client.post(f"/cotacao/{tokens[FORN_A]}", json={"precos": [{"item_id": item, "preco_un": 5}]}).status_code == 410


def test_cabecalhos_e_limite_por_ip(client, erp, entrar, monkeypatch):
    entrar("cot-c7@teste.local", codcomprador=COMP)
    cid, tokens = _criar(client)
    r = client.get(f"/cotacao/{tokens[FORN_A]}")
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store"
    assert "noindex" in r.headers["X-Robots-Tag"]
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["X-Frame-Options"] == "DENY"
    client.get("/logout")
    for url in (f"/cotacao/{tokens[FORN_A]}", f"/cotacao/{tokens[FORN_A]}/dados"):
        assert "Set-Cookie" not in client.get(url).headers, "página pública não cria sessão"
    from negociacao import publico
    monkeypatch.setitem(publico._LIMITES, "POST", (2, 600))
    publico._VISTOS.clear()
    codes = [client.post(f"/cotacao/{tokens[FORN_A]}", json={}).status_code for _ in range(3)]
    assert codes[-1] == 429


def test_comprador_so_ve_as_dele_e_leitura_nao_cria(client, erp, entrar):
    entrar("cot-c8@teste.local", codcomprador=COMP)
    cid, _t = _criar(client)
    entrar("cot-o8@teste.local", codcomprador=OUTRO)
    assert client.get(f"/negociacao/api/cotacoes/{cid}").status_code == 404
    assert all(c["id"] != cid for c in client.get("/negociacao/api/cotacoes").get_json()["cotacoes"])
    assert client.post(f"/negociacao/api/cotacoes/{cid}/encerrar").status_code == 404
    entrar("cot-l8@teste.local")
    assert client.post("/negociacao/api/cotacoes", json={}).status_code == 403


def test_prazo_no_passado_e_recusado(client, erp, entrar):
    entrar("cot-c9@teste.local", codcomprador=COMP)
    r = client.post("/negociacao/api/cotacoes", json={"titulo": "TESTE COT x", "prazo": (date.today() - timedelta(days=1)).isoformat(),
                                                     "itens": [{"codprod": PROD1, "qt_un": 6}], "fornecedores": [FORN_A]})
    assert r.status_code == 400


# ───────────────── regras puras ─────────────────

def test_comparativo_puro():
    itens = [{"id": 1, "codprod": 10, "qt_un": 10, "custo_ref": 2.0}, {"id": 2, "codprod": 20, "qt_un": 5}]
    forns = [{"id": 7, "codfornec": 1, "fornecedor": "A", "respondido_em": "x"},
             {"id": 8, "codfornec": 2, "fornecedor": "B"}]
    precos = [{"cot_forn_id": 7, "item_id": 1, "preco_un": 1.8}, {"cot_forn_id": 7, "item_id": 2, "preco_un": 3},
              {"cot_forn_id": 8, "item_id": 1, "preco_un": 1.5}]
    m = core.comparativo(itens, forns, precos)
    assert m["itens"][0]["melhor_forn"] == 8 and m["melhor_total"] == 10 * 1.5 + 5 * 3
    assert m["tudo_com"]["fornecedor"] == "A" and m["economia"] == round(10 * 2.0 - 10 * 1.5, 2)
    assert m["n_respondidos"] == 1


def test_limite_usa_o_ip_do_proxy_e_nao_o_que_o_cliente_inventa(client, erp, entrar, monkeypatch):
    entrar("cot-c10@teste.local", codcomprador=COMP)
    _cid, tokens = _criar(client)
    from negociacao import publico
    monkeypatch.setitem(publico._LIMITES, "POST", (2, 600))
    publico._VISTOS.clear()
    codes = [client.post(f"/cotacao/{tokens[FORN_A]}", json={},
                         headers={"X-Forwarded-For": f"10.0.0.{i}, 200.1.1.1"}).status_code for i in range(3)]
    assert codes[-1] == 429, "trocar o 1º IP do cabeçalho não pode zerar o limite"


def test_envio_gigante_e_prazo_longo_sao_recusados(client, erp, entrar):
    entrar("cot-c11@teste.local", codcomprador=COMP)
    _cid, tokens = _criar(client)
    item = client.get(f"/cotacao/{tokens[FORN_A]}/dados").get_json()["itens"][0]["id"]
    r = client.post(f"/cotacao/{tokens[FORN_A]}", json={"precos": [{"item_id": item, "preco_un": 1}] * 500})
    assert r.status_code == 400
    r = client.post("/negociacao/api/cotacoes", json={"titulo": "TESTE COT longe", "prazo": (date.today() + timedelta(days=90)).isoformat(),
                                                     "itens": [{"codprod": PROD1, "qt_un": 6}], "fornecedores": [FORN_A]})
    assert r.status_code == 400


def test_fornecedor_nao_ganha_cookie_em_nenhum_passo(client, erp, entrar):
    """Navegador NOVO (sem cookie de ninguém): abrir o link, ler os dados, mandar os preços e o
    pedido automático do favicon — nenhum desses pode criar sessão (achado no QA da fase 6: o
    navegador do fornecedor saía com um cookie `session`)."""
    entrar("cot-c9@teste.local", codcomprador=COMP)
    _cid, tokens = _criar(client)
    import server
    forn = server.app.test_client()
    d = forn.get(f"/cotacao/{tokens[FORN_A]}/dados").get_json()
    passos = {
        "pagina": forn.get(f"/cotacao/{tokens[FORN_A]}"),
        "dados": forn.get(f"/cotacao/{tokens[FORN_A]}/dados"),
        "enviar": forn.post(f"/cotacao/{tokens[FORN_A]}",
                            json={"precos": [{"item_id": i["id"], "preco_un": 5} for i in d["itens"]]}),
    }
    com_cookie = {k: r.headers.get("Set-Cookie") for k, r in passos.items() if "Set-Cookie" in r.headers}
    assert com_cookie == {}, com_cookie
    # o /favicon.ico é do app inteiro e devolve um cookie de sessão VAZIO a qualquer visita anônima:
    # as páginas do fornecedor declaram o próprio ícone para o navegador nem pedir
    assert '<link rel="icon" href="data:,">' in passos["pagina"].get_data(as_text=True)
    assert '<link rel="icon" href="data:,">' in forn.get("/cotacao/codigo-que-nao-existe").get_data(as_text=True)
