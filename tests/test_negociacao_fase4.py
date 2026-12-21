"""Fase 4 do módulo Negociação: conferência do que foi negociado com o que aconteceu no ERP.

O ERP não guarda o número da nossa negociação, então o pedido e a verba são casados por
PROVÁVEL (mesmo fornecedor, mesmos produtos, data perto) e a pessoa confirma ou recusa. O que
este gate trava:
- o casamento (quem ganha entre dois pedidos, janela de datas, recusado não volta, confirmado vence);
- o que é divergência (qtd, preço pelo IPI, total da nota, produto que faltou) e o que NÃO é
  (produto a mais no pedido é normal);
- a verba prometida: lançada, a lançar, vencida;
- ERP fora = "indisponível", nunca "tudo sem pedido" (falso alarme);
- comprador vê e mexe só nas dele.
"""
from datetime import date, datetime, timedelta

import pytest

from negociacao import core
from tests.conftest import _criar_usuario, _remover_usuario, login_as

LIGADO = "comercial,compras,negociacao"
FORN, COMP, OUTRO = 990004, 77, 78
NOMES = {COMP: "COMPRADOR TESTE CONF", OUTRO: "OUTRO TESTE CONF"}
HOJE = date(2026, 12, 18)


def _neg(**kw):
    base = {"id": 1, "codfornec": 5, "fechado_em": "2026-12-10T10:00:00-03:00", "criado_em": "2026-12-08T09:00:00-03:00",
            "valor_nf": 1000.0, "verba_valor": None, "verba_vencimento": None,
            "itens": [{"codprod": 11, "qt_un": 100, "custo_un": 5.0, "descricao": "ARROZ"},
                      {"codprod": 12, "qt_un": 50, "custo_un": 10.0, "descricao": "FEIJAO"}]}
    base.update(kw)
    return base


def _ped(num, dia, forn=5, total=1000.0):
    return {"NUMPED": num, "DTEMISSAO": dia, "CODFORNEC": forn, "VLTOTAL": total, "CODCOMPRADOR": 1}


def _it(num, cod, qt, periipi=0.0, vlipi=0.0):
    return {"NUMPED": num, "CODPROD": cod, "qtped": qt, "qtentregue": 0, "periipi": periipi, "vlipi": vlipi}


# ═════════════════════════ casamento do pedido ═════════════════════════

def test_casa_o_pedido_com_mais_produtos_em_comum_dentro_da_janela():
    cab = [_ped(1, "2026-12-11"), _ped(2, "2026-12-12"), _ped(3, "2026-12-11", forn=6),
           _ped(4, "2026-11-20"), _ped(5, "2026-12-30")]
    itens = {1: [_it(1, 11, 100)], 2: [_it(2, 11, 100), _it(2, 12, 50)], 3: [_it(3, 11, 100), _it(3, 12, 50)],
             4: [_it(4, 11, 100), _it(4, 12, 50)], 5: [_it(5, 11, 100), _it(5, 12, 50)]}
    c = core.casar_pedido(_neg(), cab, itens)
    assert c["numped"] == 2 and c["estado"] == "provavel", "mais produtos em comum vence; outro fornecedor e fora da janela não"
    assert core.casar_pedido(_neg(), cab, itens, {"confirmado": None, "recusados": {2}})["numped"] == 1, "recusado não volta"
    assert core.casar_pedido(_neg(), cab, itens, {"confirmado": 4, "recusados": set()}) == \
        {"numped": 4, "estado": "confirmado", "cab": cab[3]}, "o que a pessoa confirmou vence a janela"
    assert core.casar_pedido(_neg(), [_ped(9, "2026-12-11")], {9: [_it(9, 99, 1)]}) is None, "sem produto em comum não casa"


def test_pedido_com_menos_da_metade_dos_produtos_nao_e_provavel():
    """Fornecedor de mercado recebe pedido toda semana: 1 de 3 produtos não é "o pedido desta
    negociação" — viraria um falso "pedido diferente do negociado" no painel do gestor."""
    n = _neg(itens=[{"codprod": c, "qt_un": 10, "custo_un": 1.0} for c in (11, 12, 13)])
    assert core.casar_pedido(n, [_ped(1, "2026-12-11")], {1: [_it(1, 11, 10)]}) is None
    assert core.casar_pedido(n, [_ped(1, "2026-12-11")], {1: [_it(1, 11, 10), _it(1, 12, 10)]})["numped"] == 1
    assert core.casar_pedido(n, [_ped(1, "2026-12-11")], {1: [_it(1, 11, 10)]},
                             {"confirmado": 1, "recusados": set()})["estado"] == "confirmado", "a pessoa pode confirmar o parcial"


def test_empate_em_produtos_fica_com_o_mais_perto_do_fechamento():
    cab = [_ped(1, "2026-12-20"), _ped(2, "2026-12-11")]
    itens = {1: [_it(1, 11, 100)], 2: [_it(2, 11, 100)]}             # 1 de 2 = metade: vale
    assert core.casar_pedido(_neg(), cab, itens)["numped"] == 2


# ═════════════════════════ o que é divergência ═════════════════════════

def test_pedido_igual_ao_negociado_confere_pelo_total():
    r = core.conferir_pedido(_neg(), [_it(1, 11, 100), _it(1, 12, 50)], 1000.0)
    assert r == {"divergencias": [], "preco_conferido": True, "outros_produtos": 0, "impacto": 0}


def test_quantidade_e_preco_acima_entram_com_o_impacto():
    # preço do item 11 deduzido pelo IPI: 0,275 ÷ 5% = 5,50 (negociado 5,00)
    r = core.conferir_pedido(_neg(), [_it(1, 11, 120, periipi=5, vlipi=0.275), _it(1, 12, 50)], 1300.0)
    tipos = {d["tipo"]: d for d in r["divergencias"]}
    assert set(tipos) == {"qtd", "preco"}
    assert tipos["qtd"]["valor"] == 100.0                       # 20 un × R$ 5,00
    assert tipos["preco"]["valor"] == 50.0                      # R$ 0,50 × 100 negociadas
    assert "R$ 5,50" in tipos["preco"]["texto"], "texto em número brasileiro"
    assert r["preco_conferido"] and r["impacto"] == 150.0


def test_produto_a_mais_no_pedido_nao_e_divergencia_mas_impede_comparar_o_total():
    r = core.conferir_pedido(_neg(), [_it(1, 11, 100), _it(1, 12, 50), _it(1, 13, 999)], 9999.0)
    assert r["divergencias"] == [] and r["outros_produtos"] == 1
    assert r["preco_conferido"] is False, "total de um pedido com outros produtos não se compara"


def test_produto_negociado_que_faltou_no_pedido():
    r = core.conferir_pedido(_neg(), [_it(1, 11, 100)], 500.0)
    assert [d["tipo"] for d in r["divergencias"]] == ["falta"]


def test_total_da_nota_acima_do_negociado():
    r = core.conferir_pedido(_neg(), [_it(1, 11, 100), _it(1, 12, 50)], 1100.0)
    assert [(d["tipo"], d["valor"]) for d in r["divergencias"]] == [("total", 100.0)]
    assert core.conferir_pedido(_neg(), [_it(1, 11, 100), _it(1, 12, 50)], 1005.0)["divergencias"] == [], "tolerância de 1%"


def test_situacao_do_pedido():
    n = _neg()
    assert core.situacao_pedido(n, None, None, HOJE) == "aguardando"                     # 8 dias
    assert core.situacao_pedido(n, None, None, HOJE + timedelta(days=10)) == "sem_pedido"  # 18 dias
    casado = {"numped": 1, "estado": "provavel"}
    assert core.situacao_pedido(n, casado, {"divergencias": []}, HOJE) == "provavel"
    assert core.situacao_pedido(n, casado, {"divergencias": [{"tipo": "qtd"}]}, HOJE) == "divergente"


# ═════════════════════════ verba prometida ═════════════════════════

def _verba(num, dia, valor, forn=5, cancel=None):
    return {"NUMVERBA": num, "DTEMISSAO": dia, "VALOR": valor, "CODFORNEC": forn, "DTCANCEL": cancel}


def test_verba_lancada_a_lancar_e_vencida():
    n = _neg(verba_valor=400.0, verba_vencimento="2026-12-31")
    assert core.casar_verba(_neg(), [], HOJE) == {"estado": None}, "sem verba prometida, nada a conferir"
    assert core.casar_verba(n, [], HOJE)["estado"] == "a_lancar"
    assert core.casar_verba(n, [], date(2027, 1, 2))["estado"] == "vencida"
    vs = [_verba(1, "2026-12-12", 1000), _verba(2, "2026-12-13", 390), _verba(3, "2026-12-12", 400, cancel="2026-12-14"),
          _verba(4, "2026-12-12", 400, forn=6), _verba(5, "2026-10-01", 400)]
    v = core.casar_verba(n, vs, HOJE)
    assert (v["estado"], v["numverba"], v["provavel"]) == ("lancada", 2, True), "cancelada, outro fornecedor e fora da janela não"
    assert core.casar_verba(n, vs, HOJE, {"confirmado": None, "recusados": {2}})["numverba"] == 1
    assert core.casar_verba(n, vs, HOJE, {"confirmado": 5, "recusados": set()})["provavel"] is False


def test_pedidos_sem_negociacao():
    cab = [_ped(1, "2026-12-10", total=500), _ped(2, "2026-12-11", total=900), _ped(3, "2026-10-01", total=999)]
    cab[1]["CODCOMPRADOR"] = 2
    out = core.pedidos_sem_negociacao(cab, {1}, None, date(2026, 11, 18), {2: "BIA"})
    assert [(p["numped"], p["comprador"]) for p in out] == [(2, "BIA")]
    assert core.pedidos_sem_negociacao(cab, set(), {1}, date(2026, 11, 18), {}) == \
        [{"numped": 1, "data": "2026-12-10", "codfornec": 5, "comprador": None, "valor": 500.0}]


# ═════════════════════════ pela API ═════════════════════════

@pytest.fixture
def erp(monkeypatch):
    """ERP de mentira: um pedido igual ao negociado e outro do mesmo fornecedor sem negociação."""
    monkeypatch.setenv("MODULOS", LIGADO)
    from negociacao import routes as R, store
    hoje = date.today()
    fech = hoje - timedelta(days=3)
    estado = {"fora": False}

    def pedidos(_fil, _hoje):
        if estado["fora"]:
            raise RuntimeError("ERP fora")
        return {"cab": [_ped(880001, (fech + timedelta(days=1)).isoformat(), forn=FORN, total=1000.0) | {"CODCOMPRADOR": COMP},
                        _ped(880002, (fech - timedelta(days=9)).isoformat(), forn=FORN, total=777.0) | {"CODCOMPRADOR": COMP}],
                "itens": [_it(880001, 3001, 100), _it(880001, 3002, 50), _it(880002, 3009, 10)]}

    monkeypatch.setattr(R.ER, "_pedidos_data", pedidos)
    monkeypatch.setattr(R.ER, "_verbas_raw", lambda _h: {"verbas": [], "aplics": []})
    monkeypatch.setattr(R.ER, "_filiais_estoque", lambda: ["1"])
    monkeypatch.setattr(R.ER, "_hoje", lambda: hoje)
    monkeypatch.setattr(R.ER, "_compradores_map", lambda: dict(NOMES))
    monkeypatch.setattr(R.ER, "_cadastro_fornecedores",
                        lambda: {FORN: {"FORNECEDOR": "FORN TESTE CONF", "CODCOMPRADOR": COMP}})
    store.garantir()
    _limpar()
    with store._conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO neg_negociacao (unidade, codfornec, fornecedor, codcomprador, comprador, tipo, status,
                         verba_valor, verba_vencimento, valor_merc, valor_nf, criado_em, atualizado_em, fechado_em)
                       VALUES ('todas', %s, 'FORN TESTE CONF', %s, %s, 'regular', 'fechada', 300, %s, 1000, 1000, %s, %s, %s)
                       RETURNING id""",
                    (FORN, COMP, NOMES[COMP], hoje + timedelta(days=10), datetime.combine(fech, datetime.min.time()) - timedelta(days=2),
                     datetime.combine(fech, datetime.min.time()), datetime.combine(fech, datetime.min.time())))
        nid = cur.fetchone()[0]
        cur.execute("""INSERT INTO neg_item (negociacao_id, codprod, descricao, qt_un, custo_un, custo_ref, preco_venda, qtunitcx, perc_ipi, perc_st)
                       VALUES (%s, 3001, 'ARROZ', 100, 5, 5, 8, 1, 0, 0), (%s, 3002, 'FEIJAO', 50, 10, 10, 14, 1, 0, 0)""", (nid, nid))
    yield {"R": R, "id": nid, "estado": estado}
    _limpar()


def _limpar():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        sub = "(SELECT id FROM neg_negociacao WHERE codfornec = %s)"
        for t in ("neg_vinculo", "neg_evento", "neg_item"):
            cur.execute(f"DELETE FROM {t} WHERE negociacao_id IN {sub}", (FORN,))
        cur.execute("DELETE FROM neg_negociacao WHERE codfornec = %s", (FORN,))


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


def _minha(j, nid):
    return next((l for l in j["negociacoes"] if l["id"] == nid), None)


def test_conferencia_casa_o_pedido_e_lista_o_que_passou_por_fora(client, erp, entrar):
    entrar("neg-c1@teste.local", codcomprador=COMP)
    j = client.get("/negociacao/api/conferencia").get_json()
    l = _minha(j, erp["id"])
    assert l["pedido"]["situacao"] == "provavel" and l["pedido"]["numped"] == 880001
    assert l["pedido"]["preco_conferido"] is True and l["pedido"]["divergencias"] == []
    assert l["verba"]["estado"] == "a_lancar"
    assert [p["numped"] for p in j["sem_negociacao"]["maiores"]] == [880002]
    assert j["sem_negociacao"]["maiores"][0]["fornecedor"] == "FORN TESTE CONF"
    u = client.get(f"/negociacao/api/negociacoes/{erp['id']}/conferencia").get_json()
    assert u["pedido"]["numped"] == 880001 and u["pode_mexer"] is True


def test_recusar_e_confirmar_o_pedido(client, erp, entrar):
    entrar("neg-c2@teste.local", codcomprador=COMP)
    url = f"/negociacao/api/negociacoes/{erp['id']}/vinculo"
    assert client.post(url, json={"tipo": "pedido", "ref": 880001, "estado": "talvez"}).status_code == 400
    assert client.post(url, json={"tipo": "pedido", "ref": 880001, "estado": "recusado"}).status_code == 200
    u = client.get(f"/negociacao/api/negociacoes/{erp['id']}/conferencia").get_json()
    assert u["pedido"]["situacao"] == "aguardando", "recusado não volta a casar"
    assert client.post(url, json={"tipo": "pedido", "ref": 880002, "estado": "confirmado"}).status_code == 200
    u = client.get(f"/negociacao/api/negociacoes/{erp['id']}/conferencia").get_json()
    assert u["pedido"]["numped"] == 880002 and u["pedido"]["estado"] == "confirmado"
    assert u["pedido"]["situacao"] == "divergente", "o pedido confirmado não tem os produtos negociados"
    hist = client.get(f"/negociacao/api/negociacoes/{erp['id']}").get_json()
    assert any("880002" in (e.get("texto") or "") for e in hist["negociacao"]["eventos"]), "fica no histórico"


def test_outro_comprador_nao_ve_nem_mexe(client, erp, entrar):
    entrar("neg-c3@teste.local", codcomprador=OUTRO)
    assert _minha(client.get("/negociacao/api/conferencia").get_json(), erp["id"]) is None
    assert client.get(f"/negociacao/api/negociacoes/{erp['id']}/conferencia").status_code == 404
    assert client.post(f"/negociacao/api/negociacoes/{erp['id']}/vinculo",
                       json={"tipo": "pedido", "ref": 880001, "estado": "recusado"}).status_code == 404
    entrar("neg-c3g@teste.local", gestor=True)
    assert _minha(client.get("/negociacao/api/conferencia").get_json(), erp["id"]) is not None


def test_erp_fora_e_indisponivel_e_nao_sem_pedido(client, erp, entrar):
    erp["estado"]["fora"] = True
    entrar("neg-c4@teste.local", gestor=True)
    j = client.get("/negociacao/api/conferencia").get_json()
    assert j["disponivel"] is False and j["negociacoes"] == []
    assert client.get(f"/negociacao/api/negociacoes/{erp['id']}/conferencia").get_json()["disponivel"] is False
    p = client.get("/negociacao/api/painel").get_json()
    assert not any(x["tipo"] in ("sem_pedido", "pedido_divergente", "verba_vencida") for x in p["precisa"])
