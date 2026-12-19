"""Portal do Fornecedor (PLANO-COTACOES fase A, §3 e §11).

- desligado (nenhum módulo que o usa): /fornecedor não existe;
- "enviar link" responde IGUAL para e-mail cadastrado ou não; o link vale 15 min, serve UMA vez,
  só o hash vai ao banco; abrir o link (GET) não o gasta — quem gasta é o "Entrar" (POST);
- a sessão é do portal (cookie próprio, caminho /fornecedor) — a sessão do app NUNCA é criada;
- o vendedor só vê e responde os convites dos fornecedores dele; o resto responde 404;
- desativar o contato derruba a sessão na hora; POST de outro site é recusado; o mesmo e-mail
  pedindo link demais deixa de gerar link (e a resposta continua igual);
- "Avisar pelo portal" manda e-mail aos contatos (sem código de acesso) e diz quem não tem contato.
Teste NUNCA envia e-mail de verdade: o envio é trocado por uma captura.
"""
from datetime import timedelta

import pytest

from negociacao import core
from tests.test_negociacao_fase3 import COMP, FORN_A, FORN_B, PROD1, PROD2, entrar, erp  # noqa: F401

EM_A, EM_X = "vend-a@teste.local", "ninguem@teste.local"


def _limpar_portal():
    from portal import store as PS
    PS.garantir()
    with PS._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM portal_contato WHERE email LIKE '%%@teste.local'")


@pytest.fixture
def portal(erp, monkeypatch):
    from portal import routes as PR
    PR._VISTOS.clear()
    _limpar_portal()
    links = []
    monkeypatch.setattr(PR, "em_segundo_plano", lambda fn, para, nome, url: links.append((para, url)))
    yield links
    _limpar_portal()
    PR._VISTOS.clear()


def _cotacao(client):
    enc = (core.agora_brt() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    r = client.post("/negociacao/api/cotacoes", json={
        "titulo": "TESTE COT portal", "encerra_em": enc,
        "itens": [{"codprod": PROD1, "qt_un": 12}, {"codprod": PROD2, "qt_un": 20}],
        "fornecedores": [{"codfornec": FORN_A, "pedido_minimo": 0}, {"codfornec": FORN_B, "pedido_minimo": 0}]}).get_json()
    return r["id"]


def _entrar_vendedor(app, portal, email=EM_A):
    v = app.test_client()
    assert v.post("/fornecedor/api/entrar", json={"email": email}).status_code == 200
    cod = portal[-1][1].rsplit("/", 1)[1]
    assert v.post(f"/fornecedor/api/entrar/{cod}").status_code == 200
    return v


def test_desligado_nao_existe(client, monkeypatch):
    monkeypatch.setenv("MODULOS", "comercial,compras")
    assert client.get("/fornecedor/").status_code == 404
    assert client.post("/fornecedor/api/entrar", json={"email": EM_A}).status_code == 404


def test_entrar_pelo_email_link_unico_e_sessao_propria(app, client, entrar, portal):
    entrar("pf-c@teste.local", codcomprador=COMP)
    r = client.post("/negociacao/api/portal/contatos", json={"email": EM_A.upper(), "nome": "Vendedor A",
                                                             "fornecedores": [{"codfornec": FORN_A}]})
    assert r.status_code == 200, r.get_json()
    assert client.post("/negociacao/api/portal/contatos", json={"email": EM_A, "fornecedores": [FORN_B]}).status_code == 400, \
        "e-mail repetido (sem diferença de maiúscula)"
    v = app.test_client()
    sem = v.post("/fornecedor/api/entrar", json={"email": EM_X}).get_json()
    com = v.post("/fornecedor/api/entrar", json={"email": " " + EM_A + " "}).get_json()
    assert sem == com, "mesma resposta para e-mail cadastrado ou não"
    assert [p for p, _u in portal] == [EM_A], "só o cadastrado recebe link"
    url = portal[0][1]
    assert "/fornecedor/entrar/" in url
    cod = url.rsplit("/", 1)[1]
    assert len(cod) >= 32
    from portal import store as PS
    with PS._conn() as c, c.cursor() as cur:
        cur.execute("SELECT hash FROM portal_token t JOIN portal_contato ct ON ct.id = t.contato_id WHERE ct.email = %s", (EM_A,))
        hashes = [x[0] for x in cur.fetchall()]
    assert hashes and cod not in hashes, "só o hash no banco"
    # abrir o link não gasta
    assert v.get(f"/fornecedor/entrar/{cod}").status_code == 200
    assert v.get(f"/fornecedor/api/link/{cod}").get_json()["valido"] is True
    assert v.get(f"/fornecedor/api/link/{cod}").get_json()["valido"] is True
    assert v.get("/fornecedor/api/inicio").status_code == 401
    r = v.post(f"/fornecedor/api/entrar/{cod}")
    assert r.status_code == 200
    cookies = r.headers.getlist("Set-Cookie")
    assert any(c.startswith("joga_fornecedor=") and "HttpOnly" in c and "Path=/fornecedor" in c for c in cookies)
    assert not any(c.startswith("session=") for c in cookies), "a sessão do app nunca é criada"
    j = v.get("/fornecedor/api/inicio").get_json()
    assert j["nome"] == "Vendedor A" and [f["codfornec"] for f in j["fornecedores"]] == [FORN_A]
    assert v.post(f"/fornecedor/api/entrar/{cod}").status_code == 410, "uso único"
    # vencido
    v.post("/fornecedor/api/entrar", json={"email": EM_A})
    cod2 = portal[-1][1].rsplit("/", 1)[1]
    with PS._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE portal_token SET expira_em = now() - interval '1 second' WHERE hash = %s", (PS._hash(cod2),))
    assert app.test_client().post(f"/fornecedor/api/entrar/{cod2}").status_code == 410
    # o portal não abre nada do app
    assert v.get("/negociacao/api/cotacoes").status_code in (302, 401, 403)
    # sair
    assert v.post("/fornecedor/api/sair").status_code == 200
    assert v.get("/fornecedor/api/inicio").status_code == 401


def test_vendedor_so_ve_e_responde_os_seus(app, client, entrar, portal):
    entrar("pf-c@teste.local", codcomprador=COMP)
    cid = _cotacao(client)
    client.post("/negociacao/api/portal/contatos", json={"email": EM_A, "fornecedores": [{"codfornec": FORN_A}]})
    v = _entrar_vendedor(app, portal)
    j = v.get("/fornecedor/api/inicio").get_json()
    cots = j["secoes"]["negociacao"]["cotacoes"]
    minhas = [c for c in cots if c["titulo"] == "TESTE COT portal"]
    assert len(minhas) == 1 and minhas[0]["fornecedor"] == "FORN A COTACAO" and minhas[0]["aberta"] and minhas[0]["n_itens"] == 2
    texto = str(j)
    for proibido in ("FORN B", "custo", "preco_venda", "22.6", "27.9"):
        assert proibido not in texto
    cfid = minhas[0]["cfid"]
    from negociacao import store
    cot = store.cotacao_obter(cid)
    cf_b = next(f["id"] for f in cot["fornecedores"] if f["codfornec"] == FORN_B)
    assert v.get(f"/fornecedor/api/cotacao/{cf_b}/dados").status_code == 404, "convite de outro fornecedor"
    assert v.post(f"/fornecedor/api/cotacao/{cf_b}", json={}).status_code == 404
    pag = v.get(f"/fornecedor/cotacao/{cfid}")
    assert pag.status_code == 200 and b"window.COT_BASE = '/fornecedor/api/cotacao/" in pag.data
    d = v.get(f"/fornecedor/api/cotacao/{cfid}/dados").get_json()
    assert d["aceita"] and d["fornecedor"] == "FORN A COTACAO"
    its = d["itens"]
    r = v.post(f"/fornecedor/api/cotacao/{cfid}", json={"sem_frete": True, "itens": [
        {"item_id": its[0]["id"], "emb_qt": 6, "preco_emb": 120, "disponivel_emb": 2}]})
    assert r.status_code == 200 and r.get_json()["versao"] == 1
    f = next(x for x in store.cotacao_obter(cid)["fornecedores"] if x["codfornec"] == FORN_A)
    assert f["respondido_em"] and f["origem"] == "portal"
    # o comprador vê quantos contatos cada fornecedor tem no portal
    assert client.get(f"/negociacao/api/cotacoes/{cid}").get_json()["portal"] == {str(FORN_A): 1}
    # sem sessão, a página da cotação volta para a entrada
    assert app.test_client().get(f"/fornecedor/cotacao/{cfid}").status_code == 302
    # pedidos: o PDF do dele abre; o de outro fornecedor responde como se não existisse
    from datetime import date
    hoje = date.today()
    pids = {}
    with store._conn() as c, c.cursor() as cur:
        for cod, nome in ((FORN_A, "FORN A COTACAO"), (FORN_B, "FORN B COTACAO")):
            cur.execute("""INSERT INTO estoque_pedidos (data_pedido, mes, codfornec, fornecedor, n_pedido, valor, valor_nf,
                             status, origem, cotacao_id) VALUES (%s,%s,%s,%s,%s,10,10,'ABERTO','COTACAO',%s) RETURNING id""",
                        (hoje, hoje.isoformat()[:7], cod, nome, f"C{cid}-T{cod}", cid))
            pids[cod] = cur.fetchone()[0]
    try:
        peds = v.get("/fornecedor/api/inicio").get_json()["secoes"]["negociacao"]["pedidos"]
        assert [p["id"] for p in peds if p["cotacao"] == "TESTE COT portal"] == [pids[FORN_A]]
        assert next(p for p in peds if p["id"] == pids[FORN_A])["numped"] is None, "ainda não registrado no ERP"
        store.pedido_vincular_erp(pids[FORN_A], 445566)
        peds = v.get("/fornecedor/api/inicio").get_json()["secoes"]["negociacao"]["pedidos"]
        assert next(p for p in peds if p["id"] == pids[FORN_A])["numped"] == 445566
        r = v.get(f"/fornecedor/api/pedidos/{pids[FORN_A]}.pdf")
        assert r.status_code == 200 and r.data[:4] == b"%PDF"
        assert v.get(f"/fornecedor/api/pedidos/{pids[FORN_B]}.pdf").status_code == 404
    finally:
        with store._conn() as c, c.cursor() as cur:
            cur.execute("DELETE FROM estoque_pedidos WHERE id = ANY(%s)", (list(pids.values()),))


def test_desativar_derruba_outro_site_e_limite_por_email(app, client, entrar, portal):
    entrar("pf-c@teste.local", codcomprador=COMP)
    ctid = client.post("/negociacao/api/portal/contatos", json={"email": EM_A, "fornecedores": [{"codfornec": FORN_A}]}).get_json()["id"]
    v = _entrar_vendedor(app, portal)
    assert v.get("/fornecedor/api/inicio").status_code == 200
    assert v.post("/fornecedor/api/sair", headers={"Origin": "https://site-malicioso.example"}).status_code == 403
    assert client.put(f"/negociacao/api/portal/contatos/{ctid}", json={"email": EM_A, "ativo": False,
                                                                     "fornecedores": [{"codfornec": FORN_A}]}).status_code == 200
    assert v.get("/fornecedor/api/inicio").status_code == 401, "desativado sai na hora"
    n = len(portal)
    v.post("/fornecedor/api/entrar", json={"email": EM_A})
    assert len(portal) == n, "desativado não recebe link"
    # reativa: o mesmo e-mail pedindo demais para de gerar link, e a resposta é a mesma
    client.put(f"/negociacao/api/portal/contatos/{ctid}", json={"email": EM_A, "ativo": True, "fornecedores": [{"codfornec": FORN_A}]})
    from portal import routes as PR
    PR._VISTOS.clear()
    respostas = [v.post("/fornecedor/api/entrar", json={"email": EM_A}).get_json() for _ in range(5)]
    assert len({str(r) for r in respostas}) == 1
    assert len(portal) == n + 3, "3 links por e-mail a cada 15 minutos"


def test_leitura_nao_cadastra_e_avisar_pelo_portal(app, client, entrar, portal, monkeypatch):
    entrar("pf-g@teste.local", gestor=True)
    cid = _cotacao(client)
    client.post("/negociacao/api/portal/contatos", json={"email": EM_A, "nome": "Vendedor A", "fornecedores": [{"codfornec": FORN_A}]})
    import envio_email
    enviados = []
    monkeypatch.setattr(envio_email, "enviar", lambda para, assunto, html, anexos=(), **k: (enviados.append((para, assunto, html)) or True, "m1"))
    r = client.post(f"/negociacao/api/cotacoes/{cid}/avisar-portal").get_json()
    assert r["enviados"] == 1 and r["sem_contato"] == ["FORN B COTACAO"]
    para, assunto, html = enviados[0]
    assert para == EM_A and "TESTE COT portal" in assunto
    assert "/fornecedor/?email=" in html and "/fornecedor/entrar/" not in html, "o aviso não leva acesso"
    entrar("pf-l@teste.local")                                   # sem comprador e sem gestor: leitura
    assert client.post("/negociacao/api/portal/contatos", json={"email": "outro@teste.local",
                                                                "fornecedores": [{"codfornec": FORN_A}]}).status_code == 403
