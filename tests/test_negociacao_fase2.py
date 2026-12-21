"""Fase 2 do módulo Negociação: painel do gestor e orçamento "por comprador".

- **Orçamento em dois modelos** (`ORCAMENTO_MODELO`): automático (65% da venda de 30 dias, a
  Multpel — não pode mudar nada) ou por comprador (supermercado — a meta é a que o gestor definiu,
  e a aba Orçamento do Compras mostra o MESMO número);
- **o que precisa de decisão**, em ordem de dinheiro, e o **resultado do período**;
- quem vê o quê: o comprador só o dele; só o gestor mexe no orçamento.
"""
from datetime import date

import pytest

from estoque import core as EC
from negociacao import core
from tests.conftest import _criar_usuario, _remover_usuario, login_as

LIGADO = "comercial,compras,negociacao"
FORN, COMP, OUTRO = 990002, 77, 78
NOMES = {COMP: "COMPRADOR TESTE NEG", OUTRO: "OUTRO TESTE NEG"}


# ═════════════════════════ orçamento nos dois modelos (estoque/core) ═════════════════════════

def _cab(nome_cod, valor, dia="2026-12-05"):
    return {"NUMPED": 1, "DTEMISSAO": dia, "CODCOMPRADOR": nome_cod, "CODFORNEC": 5, "VLTOTAL": valor,
            "DTENTRADAESTOQUE": dia}


def test_modelo_automatico_segue_a_regua_dos_65():
    comp = {1: "ANA", 2: "BIA"}
    res = EC.orcamento_winthor([_cab(1, 1000)], {"ANA": 10000, "BIA": 20000}, comp, {}, "2026-12",
                               hoje=date(2026, 12, 18))
    pc = {x["comprador"]: x for x in res["por_comprador"]}
    assert pc["ANA"]["meta"] == 6500 and pc["BIA"]["meta"] == 13000
    assert res["resumo"]["meta"] == 19500
    assert res["resumo"]["modelo"] == "auto" and res["resumo"]["meta_auto"] is True


def test_modelo_por_comprador_usa_a_meta_do_gestor():
    comp = {1: "ANA", 2: "BIA"}
    res = EC.orcamento_winthor([_cab(1, 1000)], {"ANA": 10000, "BIA": 20000}, comp, {}, "2026-12",
                               hoje=date(2026, 12, 18), metas_comprador={"ANA": 50000, "CIA": 7000},
                               metas_comprador_ant={"ANA": 40000})
    pc = {x["comprador"]: x for x in res["por_comprador"]}
    assert pc["ANA"]["meta"] == 50000
    assert pc["CIA"]["meta"] == 7000, "comprador com orçamento e sem pedido aparece"
    assert "BIA" not in pc or pc["BIA"]["meta"] == 0, "sem meta lançada = sem orçamento, não 65% da venda"
    assert res["resumo"]["meta"] == 57000 and res["resumo"]["modelo"] == "comprador"
    assert pc["ANA"]["meta_ant"] == 40000
    so = EC.orcamento_winthor([_cab(1, 1000)], {}, comp, {}, "2026-12", comprador="ANA",
                              hoje=date(2026, 12, 18), metas_comprador={"ANA": 50000})
    assert so["resumo"]["meta"] == 50000 and so["resumo"]["comprado"] == 1000


# ═════════════════════════ regras do painel (negociacao/core) ═════════════════════════

HOJE = date(2026, 12, 18)


def _ab(id_, status, valor, **kw):
    return {"id": id_, "status": status, "valor_nf": valor, "comprador": "ANA", "codcomprador": 1,
            "fornecedor": f"F{id_}", "itens": kw.pop("itens", [id_ * 10]), "descricoes": kw.pop("desc", ["X"]), **kw}


def test_precisa_de_voce_em_ordem_de_dinheiro():
    abertas = [
        _ab(1, "gestor", 5000),
        _ab(2, "conversa", 9000, prazo_resposta="2026-12-10"),                 # sem resposta
        _ab(3, "liberada", 3000, atualizado_em="2026-12-10T10:00:00-03:00"),   # liberada parada
        _ab(4, "liberada", 8000, atualizado_em="2026-12-17T10:00:00-03:00"),   # recente: não entra
        _ab(5, "conversa", 1000, itens=[77], desc=["ARROZ"]),
        _ab(6, "fornecedor", 2000, itens=[77], desc=["ARROZ"]),                # mesmo produto
    ]
    pr = core.precisa_de_voce(abertas, {1: [{"texto": "passa da alçada"}]},
                              {1: {"livre": -700, "comprador": "ANA"}}, HOJE)
    tipos = [(x["tipo"], x["valor"]) for x in pr]
    assert tipos == [("sem_resposta", 9000), ("aval", 5000), ("liberada_parada", 3000),
                     ("produto", 3000), ("orcamento", 700)]
    assert "passa da alçada" in pr[1]["texto"]
    assert "nº 5" in pr[3]["texto"] and "nº 6" in pr[3]["texto"]


def test_resultado_do_periodo():
    negs = [
        {"status": "fechada", "comprador": "ANA", "criado_em": "2026-12-02", "fechado_em": "2026-12-05",
         "valor_nf": 1000, "economia": 50, "verba_valor": 30},
        {"status": "fechada", "comprador": "ANA", "criado_em": "2026-11-28", "fechado_em": "2026-12-03",
         "valor_nf": 2000, "economia": -10, "verba_valor": None},
        {"status": "fechada", "comprador": "BIA", "criado_em": "2026-11-01", "fechado_em": "2026-11-05",
         "valor_nf": 9999, "economia": 999, "verba_valor": 999},                # fora do período
        {"status": "perdida", "comprador": "BIA", "criado_em": "2026-12-01", "atualizado_em": "2026-12-04",
         "valor_nf": 500, "motivo_perda": "preco"},
        {"status": "conversa", "comprador": "BIA", "criado_em": "2026-12-10", "valor_nf": 700},
    ]
    r = core.resultado(negs, date(2026, 12, 1), HOJE)
    assert r["registradas"] == {"n": 3, "valor": 2200.0}       # criadas em dezembro
    assert r["fechadas"] == {"n": 2, "valor": 3000.0, "economia": 40.0, "verba": 30.0}
    assert r["perdidas"]["n"] == 1 and r["perdidas"]["por_motivo"][0]["rotulo"] == "Preço"
    assert r["taxa_fechamento"] == pytest.approx(66.7, abs=0.1)
    ana = next(c for c in r["por_comprador"] if c["comprador"] == "ANA")
    assert ana["fechadas"] == 2 and ana["dias_ate_fechar"] in (3, 5)


def test_periodos():
    assert core.periodo("mes", HOJE)[:2] == (date(2026, 12, 1), HOJE)
    assert core.periodo("7d", HOJE)[:2] == (date(2026, 12, 12), HOJE)
    assert core.periodo("mes_ant", HOJE)[:2] == (date(2026, 11, 1), date(2026, 11, 30))


# ═════════════════════════ pela API ═════════════════════════

@pytest.fixture
def erp(monkeypatch):
    monkeypatch.setenv("MODULOS", LIGADO)
    from negociacao import routes as R, store
    monkeypatch.setattr(R.ER, "_cadastro_fornecedores",
                        lambda: {FORN: {"FORNECEDOR": "FORN TESTE PAINEL", "CODCOMPRADOR": COMP}})
    monkeypatch.setattr(R.ER, "_compradores_map", lambda: dict(NOMES))
    monkeypatch.setattr(R.ER, "_cadastro_produtos", lambda: {2001: {"CODEPTO": 2}})
    monkeypatch.setattr(R.ER, "compradores_reais",
                        lambda *a, **k: [{"codcomprador": c, "comprador": n} for c, n in NOMES.items()])
    monkeypatch.setattr(R, "_orcamento_por_comprador",
                        lambda: {NOMES[COMP]: {"meta": 100000.0, "comprado": 40000.0, "pendentes": 0.0},
                                 NOMES[OUTRO]: {"meta": 50000.0, "comprado": 10000.0, "pendentes": 0.0}})
    store.garantir()
    _limpar()
    yield R
    _limpar()


def _limpar():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM neg_evento WHERE negociacao_id IN (SELECT id FROM neg_negociacao WHERE codfornec = %s)", (FORN,))
        cur.execute("DELETE FROM neg_item WHERE negociacao_id IN (SELECT id FROM neg_negociacao WHERE codfornec = %s)", (FORN,))
        cur.execute("DELETE FROM neg_negociacao WHERE codfornec = %s", (FORN,))
        cur.execute("DELETE FROM estoque_orcamento WHERE comprador IN %s", (tuple(NOMES.values()),))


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


def test_comprador_ve_so_o_proprio_painel_e_o_gestor_ve_a_equipe(client, erp, entrar):
    entrar("neg-p1@teste.local", codcomprador=COMP)
    client.post("/negociacao/api/negociacoes", json={"codfornec": FORN, "itens": [{"codprod": 2001, "qt_un": 100, "custo_un": 30}]})
    p = client.get("/negociacao/api/painel").get_json()
    assert [c["codcomprador"] for c in p["compradores"]] == [COMP]
    assert p["compradores"][0]["orcamento"]["em_negociacao"] == 3000
    assert p["total"]["livre"] == 100000 - 40000 - 3000
    entrar("neg-p1g@teste.local", gestor=True)
    p = client.get("/negociacao/api/painel").get_json()
    assert {c["codcomprador"] for c in p["compradores"]} == {COMP, OUTRO}
    assert p["total"]["meta"] == 150000 and p["total"]["livre"] == 150000 - 50000 - 3000
    assert p["resultado"]["registradas"]["n"] >= 1


def test_so_o_gestor_define_o_orcamento_e_so_no_modelo_por_comprador(client, erp, entrar, monkeypatch):
    entrar("neg-p2@teste.local", codcomprador=COMP)
    monkeypatch.setenv("ORCAMENTO_MODELO", "comprador")
    assert client.put(f"/negociacao/api/compradores/{COMP}/meta", json={"meta": 999999}).status_code == 403
    entrar("neg-p2g@teste.local", gestor=True)
    monkeypatch.setenv("ORCAMENTO_MODELO", "")
    assert client.put(f"/negociacao/api/compradores/{COMP}/meta", json={"meta": 1}).status_code == 400
    monkeypatch.setenv("ORCAMENTO_MODELO", "comprador")
    assert client.put(f"/negociacao/api/compradores/{COMP}/meta", json={"meta": 80000}).status_code == 200
    from estoque import routes as ER, store as ES
    mes = date.today().strftime("%Y-%m")
    assert ES.metas_do_mes(mes)[NOMES[COMP]] == 80000
    # a aba Orçamento lê a MESMA meta
    metas, _ant = ER.metas_do_modelo(mes)
    assert metas[NOMES[COMP]] == 80000


def test_copiar_orcamento_do_mes_passado_nao_sobrescreve(client, erp, entrar, monkeypatch):
    monkeypatch.setenv("ORCAMENTO_MODELO", "comprador")
    from estoque import routes as ER, store as ES
    mes = date.today().strftime("%Y-%m")
    ant = EC.mes_anterior(mes)
    ES.orcamento_set(ant, NOMES[COMP], 70000)
    ES.orcamento_set(ant, NOMES[OUTRO], 30000)
    ES.orcamento_set(mes, NOMES[OUTRO], 45000)                  # já lançado: fica
    entrar("neg-p3g@teste.local", gestor=True)
    r = client.post("/negociacao/api/metas/copiar")
    assert r.status_code == 200 and r.get_json()["copiadas"] == 1
    m = ES.metas_do_mes(mes)
    assert m[NOMES[COMP]] == 70000 and m[NOMES[OUTRO]] == 45000
    with __import__("negociacao").store._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM estoque_orcamento WHERE mes = %s AND comprador IN %s", (ant, tuple(NOMES.values())))


def test_rota_antiga_de_meta_do_compras_fecha_no_modelo_por_comprador(client, entrar, monkeypatch):
    """Ela aceita qualquer usuário do Compras: aberta no modelo por comprador, o comprador
    aumentaria o próprio orçamento."""
    entrar("neg-p4@teste.local", codcomprador=COMP)
    monkeypatch.setenv("ORCAMENTO_MODELO", "comprador")
    assert client.post("/estoque/api/orcamento/meta", json={"comprador": NOMES[COMP], "meta_valor": 1}).status_code == 403
