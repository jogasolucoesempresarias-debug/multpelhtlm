"""Agendamento, fases 2 a 4: o fornecedor marca a entrega, a nota é conferida e cada fornecedor ganha uma nota.

O que este gate trava:
- o link do fornecedor: assinado, só abre o dele, "gerar outro" mata o anterior, desligado não abre, nunca cria a
  sessão do app; com o módulo desligado nada existe;
- só aparecem horários que cabem e com a antecedência mínima; nunca agenda dupla nem o mesmo pedido duas vezes;
- mandar MENOS que o pedido segura o horário e espera o comprador; o porteiro não decide por ele;
- nota × confirmado: igual, quantidade, preço, falta, a mais e "não reconhecido"; XML malicioso ou de outra empresa
  é recusado; a nota do ERP acha a entrega certa;
- a nota do fornecedor (0 a 100) tem a conta aberta e não inventa número com poucos dados; a régua do mercado só
  conta quem chegou no horário.
"""
from datetime import date, datetime, timedelta, timezone

import pytest

from agendamento import core, nfe, servico
from tests.test_agendamento_fase1 import FORN, FORN2, QUA, _limpar, entrar, ligado  # noqa: F401

P1, P2, P3 = 880001, 880002, 880003
CNPJ, CNPJ2 = "11222333000181", "44555666000199"


# ═════════════════════════ regras puras ═════════════════════════

def _ab():
    return {770001: [{"codprod": P1, "descricao": "ARROZ 5KG", "qt_aberta": 100.0, "qtunitcx": 10.0},
                     {"codprod": P2, "descricao": "FEIJAO 1KG", "qt_aberta": 50.0, "qtunitcx": None}]}


def test_itens_da_entrega_e_corte():
    itens, corte = core.itens_da_entrega(_ab(), None)
    assert not corte and [i["qt_vai"] for i in itens] == [100.0, 50.0], "o padrão é o pedido inteiro"
    itens, corte = core.itens_da_entrega(_ab(), [{"numped": 770001, "codprod": P1, "qt": 60}])
    assert corte and [(c["codprod"], c["qt_vai"]) for c in core.cortes(itens)] == [(P1, 60.0)]
    for ruim in ([{"numped": 770001, "codprod": P1, "qt": 101}], [{"numped": 1, "codprod": P1, "qt": 1}], [{"codprod": "x"}],
                 [{"numped": 770001, "codprod": P1, "qt": 0}, {"numped": 770001, "codprod": P2, "qt": 0}],
                 [{"numped": 770001, "codprod": P1, "qt": -5}]):
        with pytest.raises(ValueError):
            core.itens_da_entrega(_ab(), ruim)


def test_conferir_nota():
    itens, _c = core.itens_da_entrega(_ab(), None)
    bom = [{"codprod": P1, "qt_un": 100, "vl_un": 20}, {"codprod": P2, "qt_un": 50, "vl_un": 7}]
    assert core.conferir_nota(itens, bom)["situacao"] == "igual"
    r = core.conferir_nota(itens, [{"codprod": P1, "qt_un": 120, "vl_un": 22}, {"codprod": P3, "descricao": "OLEO", "qt_un": 10, "vl_un": 5},
                                   {"codprod": None, "descricao": "COISA", "qt_un": 1, "vl_un": 9}], {P1: 20.0})
    tipos = {d["tipo"]: d for d in r["divergencias"]}
    assert r["situacao"] == "diferente" and set(tipos) == {"qtd", "preco", "falta", "a_mais", "nao_reconhecido"}
    assert tipos["qtd"]["valor"] == 440.0 and tipos["preco"]["valor"] == 240.0 and tipos["a_mais"]["valor"] == 50.0
    assert r["impacto"] == 730.0, "o que não deu para reconhecer não entra na conta: pode ser erro do nosso cadastro"
    menos, _c = core.itens_da_entrega(_ab(), [{"numped": 770001, "codprod": P1, "qt": 60}])
    assert core.conferir_nota(menos, [{"codprod": P1, "qt_un": 60, "vl_un": 20}, bom[1]])["situacao"] == "igual", \
        "confere contra o que foi CONFIRMADO, não contra o pedido cheio"


def _ag(dia_i, status="liberado", atraso=0, espera=10, doca=40, **k):
    ini = core.em_brt(QUA - timedelta(days=dia_i), "08:00")
    a = {"codfornec": 1, "status": status, "inicio": ini.isoformat(), "fim": (ini + timedelta(minutes=60)).isoformat(), "origem": "interno", **k}
    if status in ("liberado", "descarregado", "chegou"):
        che = ini + timedelta(minutes=atraso)
        a.update(chegou_em=che.isoformat(), doca_em=(che + timedelta(minutes=espera)).isoformat(),
                 descarregou_em=(che + timedelta(minutes=espera + doca)).isoformat())
    return a


def test_nota_do_fornecedor_com_a_conta_aberta():
    R = core.REGRAS_PADRAO
    assert core.nota_fornecedor([_ag(1), _ag(2)], R)["nota"] is None, "duas entregas não dizem nada"
    assert core.nota_fornecedor([_ag(i) for i in range(5)], R)["nota"] == 100
    ags = [_ag(1), _ag(2), _ag(3, atraso=90), _ag(4, "nao_compareceu"),
           _ag(5, "cancelado", motivo="fornecedor", cancelado_em=core.em_brt(QUA - timedelta(days=5), "07:00").isoformat()),
           _ag(6, "cancelado", motivo="mercado", cancelado_em=core.em_brt(QUA - timedelta(days=6), "07:00").isoformat())]
    n = core.nota_fornecedor(ags, R)
    assert n["entregas"] == 5, "o cancelamento do MERCADO não é problema do fornecedor"
    conta = {c["codigo"]: c for c in n["conta"]}
    assert conta["pontualidade"]["pct"] == 67 and conta["comparecimento"]["pct"] == 60 and "nota_certa" not in conta
    assert sum(c["peso"] for c in n["conta"]) == 100 and abs(n["nota"] - sum(c["pontos"] for c in n["conta"])) <= 1
    com_nf = core.nota_fornecedor([_ag(i, nota_situacao="diferente" if i < 2 else "igual") for i in range(4)], R)
    assert {c["codigo"]: c["pct"] for c in com_nf["conta"]}["nota_certa"] == 50
    assert [core.faixa_nota(x) for x in (None, 80, 60, 59)] == [None, "boa", "media", "ruim"]


def test_regua_do_mercado_e_tempo_medido():
    m = core.regua_do_mercado([_ag(1, espera=20), _ag(2, espera=150), _ag(3, atraso=120, espera=300)], 30)
    assert m["caminhoes"] == 2 and m["espera_media"] == 85.0 and m["ate_30_pct"] == 50 and m["mais_de_2h"] == 1, \
        "quem chegou atrasado não entra: a espera dele não é culpa da casa"
    ags = [_ag(i, doca=65, carga={"tipo": "seco", "paletes": 10}) for i in range(10)]
    assert core.calibrar(ags, core.REGRAS_PADRAO)["seco"] == {"configurado": 3.0, "medido": 5.0, "amostras": 10}
    assert core.calibrar(ags[:9], core.REGRAS_PADRAO) == {}


# ═════════════════════════ o XML ═════════════════════════

def _xml(itens, cnpj=CNPJ, chave="1", ped=None, livre="", ns=' xmlns="http://www.portalfiscal.inf.br/nfe"'):
    det = "".join(f"<det nItem='{n}'><prod><cProd>{c}</cProd><cEAN>{e}</cEAN><xProd>{d}</xProd><uCom>{uc}</uCom><qCom>{qc}</qCom><vProd>{v}</vProd>"
                  f"<uTrib>{ut}</uTrib><qTrib>{qt}</qTrib>{f'<xPed>{ped}</xPed>' if ped else ''}</prod></det>"
                  for n, (c, e, d, uc, qc, ut, qt, v) in enumerate(itens, 1))
    return (f"<?xml version='1.0' encoding='UTF-8'?><nfeProc{ns}><NFe><infNFe Id='NFe{chave.zfill(44)}'><ide><nNF>55{chave}</nNF><serie>1</serie>"
            f"<dhEmi>{core.agora_brt().isoformat(timespec='seconds')}</dhEmi></ide><emit><CNPJ>{cnpj}</CNPJ><xNome>FORN AGENDA UM</xNome></emit>"
            f"<dest><CNPJ>99888777000166</CNPJ></dest>{det}<total><ICMSTot><vNF>2350.00</vNF></ICMSTot></total>"
            f"<infAdic><infCpl>{livre}</infCpl></infAdic></infNFe></NFe></nfeProc>").encode()


ARROZ = ("F-1", "SEM GTIN", "ARROZ TIPO 1 5 KG", "CX", "10", "UN", "100", "2000.00")
FEIJAO = ("F-2", "7891234567895", "FEIJAO", "UN", "50", "UN", "50", "350.00")


def test_ler_nfe():
    n = nfe.ler(_xml([ARROZ, FEIJAO], ped="770001", livre="Ref. Pedido: 770009"))
    assert n["numero"] == "551" and n["emit_cnpj"] == CNPJ and n["valor"] == 2350.0 and n["pedidos"] == [770001, 770009]
    assert len(n["chave"]) == 44 and n["itens"][0]["qt_trib"] == 100 and n["emissao"] == core.agora_brt().date().isoformat()
    assert nfe.ler(_xml([ARROZ], ns=""))["itens"], "sem namespace também lê"
    for ruim in (b"", b"%PDF-1.4", b"<a/>", b"x" * (nfe.MAX_BYTES + 1), _xml([]),
                 b"<?xml version='1.0'?><!DOCTYPE a [<!ENTITY b 'cc'>]><a>&b;</a>",
                 "<?xml version='1.0' encoding='utf-16'?><!DOCTYPE a [<!ENTITY b 'cc'>]><a>&b;</a>".encode("utf-16")):
        with pytest.raises(ValueError):
            nfe.ler(ruim)


def test_ligar_produtos():
    cad = [{"codprod": P1, "descricao": "ARROZ TIPO 1 5KG", "codfab": "999", "ean": None, "qtunitcx": 10},
           {"codprod": P2, "descricao": "FEIJAO PRETO 1KG", "codfab": "", "ean": "7891234567895", "qtunitcx": 10},
           {"codprod": P3, "descricao": "ARROZ TIPO 1 1KG", "codfab": "ZZ", "ean": None, "qtunitcx": 30}]
    it = nfe.ler(_xml([ARROZ, FEIJAO, ("ZZ", "", "QUALQUER", "CX", "2", "CX", "2", "60"), ("X", "", "SABAO EM PO 1KG", "UN", "1", "UN", "1", "5")]))["itens"]
    r = nfe.ligar_produtos(it, cad)
    assert [x["codprod"] for x in r] == [P1, P2, P3, None], "descrição (com o tamanho certo), EAN, código do fabricante, nada"
    assert r[0]["qt_un"] == 100 and r[0]["vl_un"] == 20.0 and r[2]["qt_un"] == 60, "caixa vira unidade pelo cadastro"
    assert nfe.ligar_produtos([{**it[3], "codprod": P3}], cad)[0]["codprod"] == P3, "o que o ERP já ligou não se discute"


def test_casar_notas():
    hoje = QUA
    ag = lambda i, n, d: {"id": i, "codfornec": FORN, "numpeds": n, "dia": d.isoformat(), "inicio": d.isoformat()}        # noqa: E731
    nt = lambda ch, peds, cnpj=CNPJ: {"chave": ch, "emit_cnpj": cnpj, "pedidos": peds, "emissao": hoje.isoformat()}       # noqa: E731
    ags = [ag(2, [20], hoje + timedelta(days=2)), ag(1, [10], hoje)]
    r = servico.casar_notas(ags, [nt("a", [20]), nt("b", []), nt("c", [10], CNPJ2), nt("d", [99])], lambda a, n: 0.5,
                            {FORN: CNPJ[:8] + "000262"}, set(), hoje)
    assert [(a["id"], n["chave"]) for a, n in r] == [(1, "b"), (2, "a")], "pelo pedido escrito; sem pedido, pelos produtos; a de outro CNPJ não"
    assert servico.casar_notas(ags, [nt("a", [20])], lambda a, n: 1, {FORN: CNPJ}, {"a"}, hoje) == []


# ═════════════════════════ pela API ═════════════════════════

@pytest.fixture
def forn(ligado, client, entrar, monkeypatch):  # noqa: F811
    """Ambiente da fase 1 + itens do pedido, cadastro de produtos e CNPJ. Os e-mails e as rotinas de fundo são capturados."""
    from estoque import routes as ER
    from portal import routes as PR
    hoje = core.agora_brt().date()
    cab = [{"NUMPED": n, "CODFILIAL": "91", "CODFORNEC": f, "CODCOMPRADOR": 77, "DTEMISSAO": (hoje - timedelta(days=3)).isoformat(),
            "DTPREVENT": (hoje + timedelta(days=5)).isoformat(), "VLTOTAL": 2350.0, "VLENTREGUE": 0, "_itens_em_aberto": True}
           for n, f in ((770001, FORN), (770003, FORN), (770004, FORN2))]
    itens = [{"NUMPED": 770001, "CODPROD": P1, "qtped": 120, "qtentregue": 20}, {"NUMPED": 770001, "CODPROD": P2, "qtped": 50, "qtentregue": 0},
             {"NUMPED": 770003, "CODPROD": P3, "qtped": 30, "qtentregue": 0}, {"NUMPED": 770004, "CODPROD": P3, "qtped": 5, "qtentregue": 0}]
    monkeypatch.setattr(ER, "_pedidos_data", lambda _f, _h: {"cab": cab, "itens": itens})
    monkeypatch.setattr(ER, "_cadastro_fornecedores", lambda: {
        FORN: {"FORNECEDOR": "FORN AGENDA UM", "CGC": "11.222.333/0001-81", "CODCOMPRADOR": 77},
        FORN2: {"FORNECEDOR": "FORN AGENDA DOIS", "CGC": CNPJ2, "CODCOMPRADOR": 78}})
    monkeypatch.setattr(ER, "_cadastro_produtos", lambda: {
        P1: {"DESCRICAO": "ARROZ TIPO 1 5KG", "CODFORNEC": FORN, "QTUNITCX": 10, "CODFAB": "F-1"},
        P2: {"DESCRICAO": "FEIJAO PRETO 1KG", "CODFORNEC": FORN, "QTUNITCX": 1, "CODFAB": "F-2"},
        P3: {"DESCRICAO": "OLEO DE SOJA 900ML", "CODFORNEC": FORN, "QTUNITCX": 20, "CODFAB": "F-3"}})
    emails = []
    monkeypatch.setattr(servico, "em_segundo_plano", lambda fn, *a: emails.append(a) if fn.__name__ == "enviar" else None)
    PR._VISTOS.clear()
    _limpar_forn()
    entrar("ag2-r@teste.local")
    yield {"emails": emails, "cab": cab, "itens": itens}
    _limpar_forn()
    PR._VISTOS.clear()


def _limpar_forn():
    from agendamento import store
    from portal import store as PS
    PS.garantir()
    with store._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM ag_link WHERE codfornec IN (%s, %s)", (FORN, FORN2))
        cur.execute("DELETE FROM portal_contato WHERE email LIKE '%%@teste.local'")


def _link(client, cod=FORN, **k):
    return "/" + client.post(f"/agendamento/api/fornecedores/{cod}/link", json=k).get_json()["url"].split("/", 3)[3]


def _primeiro(v, base, **q):
    q = {"local": "91", "tipo": "seco", "paletes": 12, **q}
    j = v.get(f"{base}/api/dias?" + "&".join(f"{k}={x}" for k, x in q.items())).get_json()
    return j, next(d for d in j["dias"] if d["data"] == j["sugerido"])["janelas"][0]["inicio"]


def _marcar(v, base, inicio, **k):
    return v.post(f"{base}/api/agendar", json={"local": "91", "pedidos": [770001], "carga": {"tipo": "seco", "paletes": 12}, "inicio": inicio, **k})


def _gestor(client, entrar, email="ag2-g@teste.local", **cols):
    import server
    entrar(email)
    sets = {"gestor_recebimento": True, **cols}
    conn = server.get_db(); cur = conn.cursor()
    cur.execute("UPDATE multpel_users SET " + ", ".join(f"{k} = %s" for k in sets) + " WHERE email = %s", [*sets.values(), email])
    conn.commit(); cur.close(); conn.close()


def test_link_do_fornecedor(app, client, forn, monkeypatch):
    v = app.test_client()
    url = _link(client)
    assert _link(client) == url, "copiar de novo dá o MESMO link: ele já está no WhatsApp do fornecedor"
    r = v.get(url)
    assert r.status_code == 200 and not r.headers.getlist("Set-Cookie") and r.headers["X-Robots-Tag"].startswith("noindex")
    assert f'BASE = "{url}/api"'.encode() in r.data
    j = v.get(url + "/api/inicio").get_json()
    assert [p["numped"] for p in j["pedidos"]] == [770001, 770003] and j["fornecedores"] == [{"codfornec": FORN, "fornecedor": "FORN AGENDA UM"}]
    assert [(i["codprod"], i["qt_aberta"]) for i in j["pedidos"][0]["itens"]] == [(P1, 100.0), (P2, 50.0)], "só o que falta entregar"
    for proibido in ("AGENDA DOIS", "770004", "VLTOTAL", "2350", "precos", "codcomprador"):
        assert proibido not in str(j)
    assert v.get(url[:-2] + "xx").status_code == 404 and v.get(url[:-2] + "xx/api/inicio").status_code == 404, "assinatura"
    novo = _link(client, novo=True)
    assert novo != url and v.get(url + "/api/inicio").status_code == 404 and v.get(novo + "/api/inicio").status_code == 200
    assert v.post(novo + "/api/agendar", json={}, headers={"Origin": "https://outro.example"}).status_code == 403
    assert client.delete(f"/agendamento/api/fornecedores/{FORN}/link").status_code == 200
    assert v.get(novo).status_code == 404
    assert _link(client) != novo, "religar não ressuscita o link desligado"
    vivo = _link(client)
    monkeypatch.setenv("MODULOS", "comercial,compras")
    assert v.get(vivo).status_code == 404 and v.get("/fornecedor/entregas").status_code == 404
    assert v.get("/agendamento/api/contexto").status_code in (302, 401, 404)


def test_fornecedor_marca_troca_e_cancela(app, client, forn):
    from agendamento import store
    v, url = app.test_client(), _link(client)
    j, ini = _primeiro(v, url, a_partir=(core.agora_brt().date() + timedelta(days=3)).isoformat())
    assert j["duracao"] == 60 and j["sugerido"] >= (core.agora_brt().date() + timedelta(days=3)).isoformat()
    agora = core.agora_brt()
    assert all(core._dt(w["inicio"]) - agora >= timedelta(hours=24) for d in j["dias"] for w in d["janelas"]), "antecedência mínima"
    cedo = core.em_brt(agora.date(), "13:00").isoformat()
    assert _marcar(v, url, cedo).status_code == 409
    r = _marcar(v, url, ini)
    assert r.status_code == 200 and r.get_json()["status"] == "agendado", r.get_json()
    aid = r.get_json()["id"]
    ag = store.obter(aid)
    assert ag["origem"] == "fornecedor" and ag["codcomprador"] == 77 and len(ag["codigo"]) == 7 and len(ag["itens"]) == 2
    assert _marcar(v, url, ini).status_code == 409, "o mesmo pedido não ganha dois horários"
    assert _marcar(v, url, ini, pedidos=[770004]).status_code == 409, "pedido de outro fornecedor"
    assert _marcar(v, url, ini, pedidos=[], pedidos_txt="").status_code == 400
    for torto in ({"pedidos": 5}, {"carga": [1]}, {"carga": None}, {"mudancas": [3]}, {"mudancas": "x"}, {"inicio": {"a": 1}}, {"inicio": None}):
        assert _marcar(v, url, **{"inicio": ini, **torto}).status_code in (400, 409), torto
    assert 770001 not in [p["numped"] for p in v.get(url + "/api/inicio").get_json()["pedidos"]]
    # o outro fornecedor não vê nem mexe
    outro = _link(client, FORN2)
    assert v.post(f"{outro}/api/{aid}/cancelar", json={}).status_code == 404
    # as duas docas no mesmo horário; a terceira não entra
    assert _marcar(v, url, ini, pedidos=[770003]).status_code == 200
    assert _marcar(v, outro, ini, pedidos=[770004]).status_code == 409
    # trocar: para um horário livre; para o passado não
    t = v.get(f"{url}/api/dias?troca={aid}").get_json()
    novo = t["dias"][-1]["janelas"][0]["inicio"]
    assert v.post(f"{url}/api/{aid}/trocar", json={"inicio": novo}).status_code == 200
    assert store.obter(aid)["inicio"] == novo and store.obter(aid)["eventos"][-1]["tipo"] == "remarcado"
    assert v.post(f"{url}/api/{aid}/trocar", json={"inicio": cedo}).status_code == 409
    # em cima da hora não mexe mais pelo link
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE ag_agendamento SET inicio = now() + interval '5 hours', fim = now() + interval '6 hours' WHERE id = %s", (aid,))
    assert v.post(f"{url}/api/{aid}/cancelar", json={}).status_code == 409
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE ag_agendamento SET inicio = now() + interval '50 hours', fim = now() + interval '51 hours' WHERE id = %s", (aid,))
    assert v.post(f"{url}/api/{aid}/cancelar", json={}).status_code == 200
    assert store.obter(aid)["motivo"] == "fornecedor" and v.post(f"{url}/api/{aid}/cancelar", json={}).status_code == 409


def test_corte_espera_o_comprador(app, client, forn, entrar):
    from agendamento import store
    v, url = app.test_client(), _link(client)
    _j, ini = _primeiro(v, url)
    menos = [{"numped": 770001, "codprod": P1, "qt": 60}]
    assert _marcar(v, url, ini, mudancas=[{"numped": 770001, "codprod": P1, "qt": 999}]).status_code == 400
    r = _marcar(v, url, ini, mudancas=menos).get_json()
    aid = r["id"]
    assert r["status"] == "pendente"
    assert len(store.ocupados_do_dia("91", core._dt(ini).date())) == 1, "o horário fica guardado enquanto ele decide"
    p = client.get("/agendamento/api/pendencias?local=91").get_json()["pendencias"]
    assert [(x["id"], x["tipo"], x["cortes"][0]["falta"], x["pode_decidir"]) for x in p] == [(aid, "corte", 40.0, False)]
    assert client.post(f"/agendamento/api/agendamentos/{aid}/corte", json={"aceitar": True}).status_code == 403, "o porteiro não decide"
    entrar("ag2-c@teste.local")
    import server
    conn = server.get_db(); cur = conn.cursor()
    cur.execute("UPDATE multpel_users SET codcomprador = 78 WHERE email = 'ag2-c@teste.local'"); conn.commit()
    assert client.post(f"/agendamento/api/agendamentos/{aid}/corte", json={"aceitar": True}).status_code == 403, "nem o comprador de outro"
    cur.execute("UPDATE multpel_users SET codcomprador = 77 WHERE email = 'ag2-c@teste.local'"); conn.commit(); cur.close(); conn.close()
    assert client.post(f"/agendamento/api/agendamentos/{aid}/corte", json={}).status_code == 400
    assert client.post(f"/agendamento/api/agendamentos/{aid}/corte", json={"aceitar": True}).get_json()["status"] == "agendado"
    assert client.post(f"/agendamento/api/agendamentos/{aid}/corte", json={"aceitar": False}).status_code == 409, "uma vez só"
    # esperar completar: libera a doca e o pedido volta para a lista do fornecedor
    v.post(f"{url}/api/{aid}/cancelar", json={})
    aid2 = _marcar(v, url, ini, mudancas=menos).get_json()["id"]
    assert client.post(f"/agendamento/api/agendamentos/{aid2}/corte", json={"aceitar": False}).get_json()["status"] == "cancelado"
    assert store.ocupados_do_dia("91", core._dt(ini).date()) == []
    j = v.get(url + "/api/inicio").get_json()
    assert 770001 in [x["numped"] for x in j["pedidos"]]
    assert next(a for a in j["agendamentos"] if a["id"] == aid2)["motivo"] == "O comprador prefere receber o pedido completo"
    # o caminhão chegou antes da resposta: entra, e aí não dá mais para pedir que espere
    aid3 = _marcar(v, url, ini, mudancas=menos).get_json()["id"]
    assert client.post(f"/agendamento/api/agendamentos/{aid3}/acao", json={"acao": "chegou"}).status_code == 200
    assert client.post(f"/agendamento/api/agendamentos/{aid3}/corte", json={"aceitar": False}).status_code == 409
    assert client.post(f"/agendamento/api/agendamentos/{aid3}/corte", json={"aceitar": True}).get_json()["status"] == "chegou"


def test_nota_anexada_confere_e_avisa(app, client, forn, entrar):
    from agendamento import store
    v, url = app.test_client(), _link(client)
    _j, ini = _primeiro(v, url)
    aid = _marcar(v, url, ini).get_json()["id"]
    nota = lambda x: v.post(f"{url}/api/{aid}/nota", data=x, content_type="application/xml")                # noqa: E731
    assert nota(b"%PDF").status_code == 400
    r = nota(_xml([ARROZ], cnpj=CNPJ2))
    assert r.status_code == 400 and "não de FORN AGENDA UM" in r.get_json()["error"]
    assert nota(_xml([ARROZ], chave="7")).get_json()["situacao"] == "diferente", "falta o feijão"
    assert nota(_xml([ARROZ], chave="7")).status_code == 409, "a mesma nota duas vezes"
    p = client.get("/agendamento/api/pendencias?local=91").get_json()["pendencias"]
    assert [(x["tipo"], x["divergencias"][0]["codprod"]) for x in p] == [("nota", P2)]
    assert nota(_xml([FEIJAO], chave="8")).get_json()["situacao"] == "igual", "o caminhão traz duas notas: vale a soma"
    assert client.get("/agendamento/api/pendencias?local=91").get_json()["pendencias"] == []
    # a nota não serve para outra entrega
    b = _marcar(v, url, ini, pedidos=[770003]).get_json()["id"]
    assert v.post(f"{url}/api/{b}/nota", data=_xml([ARROZ], chave="7")).status_code == 409
    # o gestor dá ciência da diferença e ela sai da lista
    v.post(f"{url}/api/{b}/nota", data=_xml([("F-3", "", "OLEO", "UN", "25", "UN", "25", "100")], chave="9"))
    assert client.post(f"/agendamento/api/agendamentos/{b}/ciente", json={}).status_code == 403
    _gestor(client, entrar)
    j = client.get(f"/agendamento/api/agendamentos/{b}").get_json()
    assert j["pode_decidir"] and j["agendamento"]["conferencia"]["divergencias"][0]["texto"] == "nota com 25 un, confirmado 30"
    assert client.post(f"/agendamento/api/agendamentos/{b}/ciente", json={}).status_code == 200
    assert client.post(f"/agendamento/api/agendamentos/{b}/ciente", json={}).status_code == 409
    assert store.obter(b)["nota_ciente_por"]


def test_nota_que_o_erp_ja_baixou(app, client, forn, monkeypatch):
    from agendamento import notas_erp, store
    v, url = app.test_client(), _link(client)
    _j, ini = _primeiro(v, url)
    aid = _marcar(v, url, ini).get_json()["id"]
    lida = {**nfe.ler(_xml([ARROZ, FEIJAO], chave="5", ped="770001"))}
    monkeypatch.setattr(notas_erp, "ler", lambda desde: [lida])
    assert servico.ler_notas_do_erp("91", forcar=True) == 1
    ag = store.obter(aid)
    assert ag["nota_situacao"] == "igual" and store.notas(aid)[0]["origem"] == "erp"
    assert servico.ler_notas_do_erp("91", forcar=True) == 0, "não liga duas vezes"

    def fora(_d):
        raise RuntimeError("ERP fora")
    monkeypatch.setattr(notas_erp, "ler", fora)
    _marcar(v, url, ini, pedidos=[770003])
    assert servico.ler_notas_do_erp("91", forcar=True) == 0, "ERP fora não derruba a tela"


def test_portal_e_avisos(app, client, forn, entrar, monkeypatch):
    from agendamento import store
    from portal import routes as PR
    links = []
    monkeypatch.setattr(PR, "em_segundo_plano", lambda fn, para, nome, url: links.append(url))
    em = "entrega@teste.local"
    assert client.post(f"/agendamento/api/fornecedores/{FORN}/contatos", json={"email": em}).status_code == 403, \
        "o porteiro não dá acesso ao portal (lá tem preço e cotação)"
    _gestor(client, entrar)
    assert client.post(f"/agendamento/api/fornecedores/{FORN}/contatos", json={"email": "x"}).status_code == 400
    assert client.post(f"/agendamento/api/fornecedores/{FORN}/contatos", json={"email": em, "nome": "Ana"}).status_code == 200
    client.post(f"/agendamento/api/fornecedores/{FORN2}/contatos", json={"email": em.upper()})
    from portal import store as PS
    c = next(x for x in PS.contatos_listar() if x["email"] == em)
    assert {f["codfornec"] for f in c["fornecedores"]} == {FORN, FORN2} and c["nome"] == "Ana", "ganha mais um, sem perder o que tinha"
    v = app.test_client()
    assert v.get("/fornecedor/entregas").status_code == 302 and v.get("/fornecedor/api/entregas/inicio").status_code == 401
    v.post("/fornecedor/api/entrar", json={"email": em})
    v.post("/fornecedor/api/entrar/" + links[-1].rsplit("/", 1)[1])
    s = v.get("/fornecedor/api/inicio").get_json()["secoes"]["agendamento"]
    assert s["a_marcar"] == 3 and s["entregas"] == []
    assert {(p["numped"], p["fornecedor"], p["n_itens"]) for p in s["pedidos"]} == {
        (770001, "FORN AGENDA UM", 2), (770003, "FORN AGENDA UM", 1), (770004, "FORN AGENDA DOIS", 1)}
    assert b'VOLTAR = "/fornecedor/#pedidos"' in v.get("/fornecedor/entregas").data
    base = "/fornecedor/api/entregas"
    dias = v.get(f"{base}/dias?local=91&tipo=seco&paletes=12").get_json()
    ini = dias["dias"][0]["janelas"][0]["inicio"]
    corpo = {"local": "91", "carga": {"tipo": "seco", "paletes": 12}, "inicio": ini}
    assert v.post(f"{base}/agendar", json={**corpo, "pedidos": [770001]}).status_code == 400, "com dois fornecedores, diz qual"
    aid = v.post(f"{base}/agendar", json={**corpo, "codfornec": FORN, "pedidos": [770001]}).get_json()["id"]
    ag = store.obter(aid)
    assert ag["contato_email"] == em and ag["contato"] == "Ana"
    s = v.get("/fornecedor/api/inicio").get_json()["secoes"]["agendamento"]
    assert [(e["id"], e["pedidos"], e["status"]) for e in s["entregas"]] == [(aid, [770001], "agendado")], "o portal junta o pedido com a entrega"
    assert 770001 not in [p["numped"] for p in s["pedidos"]]
    # o recebimento arrasta o bloco: só a doca não avisa; o horário avisa
    d = core._dt(ini)
    assert client.post(f"/agendamento/api/agendamentos/{aid}/mover", json={"inicio": ini, "doca": 2}).get_json()["avisados"] == 0
    r = client.post(f"/agendamento/api/agendamentos/{aid}/mover", json={"inicio": (d + timedelta(minutes=90)).isoformat(), "doca": 1}).get_json()
    assert r["ok"] and r["avisados"] == 1 and forn["emails"][-1][0] == em and "Novo horário" in forn["emails"][-1][1]
    assert client.post(f"/agendamento/api/agendamentos/{aid}/mover", json={"inicio": d.replace(hour=23).isoformat()}).status_code == 409
    assert client.post(f"/agendamento/api/agendamentos/{aid}/mover", json={"inicio": ini, "doca": 9}).status_code == 400
    client.post(f"/agendamento/api/agendamentos/{aid}/acao", json={"acao": "cancelar"})
    assert "cancelada" in forn["emails"][-1][1] and store.obter(aid)["motivo"] == "mercado"


def test_passe_do_motorista(app, client, forn):
    v, url = app.test_client(), _link(client)
    _j, ini = _primeiro(v, url)
    aid = _marcar(v, url, ini).get_json()["id"]
    a = v.get(url + "/api/inicio").get_json()["agendamentos"][0]
    passe = "/" + a["passe"].split("/", 3)[3]
    novo = app.test_client()
    assert novo.get(passe).status_code == 200 and novo.get(passe + "x").status_code == 404
    j = novo.get(passe + "/dados").get_json()
    assert j["codigo"] == a["codigo"] and "itens" not in j
    assert b"<svg" in novo.get(passe + "/qr.svg").data
    ics = novo.get(passe + "/agenda.ics").data.decode()
    assert "DTSTART:" + core._dt(ini).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") in ics
    assert novo.get(passe.replace("/passe/", "/") + "/api/inicio").status_code == 404, "o passe não abre o link do fornecedor"
    assert client.get("/agendamento/api/codigo/ag:" + a["codigo"].lower()).get_json()["id"] == aid
    assert client.get("/agendamento/api/codigo/NAOTEM1").status_code == 404


def test_indicadores_nota_e_placa_esquecida(client, forn):
    from agendamento import store
    hoje = core.agora_brt().date()
    with store._conn() as c, c.cursor() as cur:
        for i in range(1, 5):
            ini = core.em_brt(hoje - timedelta(days=i), "08:00")
            falta = i == 4
            cur.execute("""INSERT INTO ag_agendamento (codfilial, dia, inicio, fim, doca, codfornec, fornecedor, status, carga, placa,
                             chegou_em, doca_em, descarregou_em) VALUES ('91',%s,%s,%s,1,%s,'FORN AGENDA UM',%s,'{"tipo":"seco","paletes":10}','ABC1D23',%s,%s,%s)""",
                        (ini.date(), ini, ini + timedelta(hours=1), FORN, "nao_compareceu" if falta else "liberado",
                         *([None] * 3 if falta else [ini, ini + timedelta(minutes=10), ini + timedelta(minutes=50)])))
    j = client.get("/agendamento/api/indicadores?dias=90&local=91").get_json()
    x = next(f for f in j["fornecedores"] if f["codfornec"] == FORN)
    assert x["faltas"] == 1 and x["nota"] == 91 and x["faixa"] == "boa" and j["mercado"]["ate_30_pct"] == 100
    d = client.get(f"/agendamento/api/fornecedores/{FORN}").get_json()
    assert d["nota"]["nota"] == 91 and d["nota"]["conta"][0]["detalhe"].startswith("3 de 3") and d["link"] is None
    assert client.get("/agendamento/api/dia?local=91&notas=1").get_json()["notas"] == {}
    assert store.esquecer_placas(hoje - timedelta(days=2)) >= 2
    with store._conn() as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM ag_agendamento WHERE codfilial = '91' AND placa IS NOT NULL")
        assert cur.fetchone()[0] == 2, "só as antigas perdem a placa"


def test_hora_sai_no_fuso_de_brasilia():
    """O banco do servidor roda em UTC: 22h de um dia vinha como 01h do dia seguinte, e a tela mostrava a data errada."""
    from agendamento import store as A
    from negociacao import store as N
    from portal import store as P
    t = datetime(2026, 12, 19, 1, 30, tzinfo=timezone.utc)
    for m in (A, N, P):
        assert m._iso({"x": t, "d": date(2026, 12, 18)}) == {"x": "2026-12-18T22:30:00-03:00", "d": "2026-12-18"}
