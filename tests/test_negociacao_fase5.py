"""Fase 5 do módulo Negociação: entregas × capacidade do recebimento e prazo real do fornecedor.

O que este gate trava:
- prazo: histórico confiável vence o cadastro; "atrasa N" só quando leva mais do que promete;
- o que ocupa o dia: pedido do ERP em aberto (na previsão do Compras), fechada sem pedido no ERP e
  negociação em aberto (à parte); pedido entregue não ocupa; vencido vai para "atrasados";
- um fornecedor no dia = UMA entrega (mesmo caminhão);
- dia cheio, dia sem recebimento, próximo dia com vaga; a própria negociação não conta contra ela;
- só o gestor muda a capacidade; o comprador vê as entregas, mas o valor só das dele.
"""
from datetime import date, datetime, timedelta

import pytest

from negociacao import core
from tests.conftest import _criar_usuario, _remover_usuario, login_as

LIGADO = "comercial,compras,negociacao"
FORN, FORN2, COMP, OUTRO = 990005, 990006, 77, 78
NOMES = {COMP: "COMPRADOR TESTE ENT", OUTRO: "OUTRO TESTE ENT"}
HOJE = date(2026, 12, 16)                         # quarta-feira


# ═════════════════════════ prazo do fornecedor ═════════════════════════

def test_prazo_pelo_historico_com_atraso_contra_o_prometido():
    p = core.prazo_fornecedor({"lead_real": 9.2, "confiavel": True, "n": 12, "prazo_manual": None}, 5)
    assert (p["dias"], p["fonte"], p["atraso"]) == (9, "historico", 4)
    assert "atrasa 4" in p["texto"] and "12 pedidos" in p["texto"]
    assert core.prazo_fornecedor({"lead_real": 4, "confiavel": True, "n": 8}, 5)["atraso"] == 0, "entrega antes não é atraso"


def test_prazo_sem_historico_confiavel_vale_o_cadastro_e_depois_o_padrao():
    p = core.prazo_fornecedor({"lead_real": 20, "confiavel": False, "n": 2}, 6)
    assert (p["dias"], p["fonte"]) == (6, "cadastro") and "poucos pedidos" in p["texto"]
    assert core.prazo_fornecedor(None, None) == {"dias": 7, "fonte": "padrao", "atraso": 0,
                                                 "texto": "sem prazo conhecido: 7 dias"}


# ═════════════════════════ o que ocupa o dia ═════════════════════════

def _cab(num, forn, prev, filial="3", aberto=True, emissao="2026-12-01"):
    return {"NUMPED": num, "CODFORNEC": forn, "CODFILIAL": filial, "DTEMISSAO": emissao, "DTPREVENT": prev,
            "VLTOTAL": 1000.0, "VLENTREGUE": 0.0, "CODCOMPRADOR": 1, "_itens_em_aberto": aberto}


def _prev(r, _f):
    return (date.fromisoformat(r["DTPREVENT"]), False)


def test_entregas_previstas_separa_dia_atrasado_e_esquecido():
    cab = [_cab(1, 10, "2026-12-18"), _cab(2, 11, "2026-12-18", aberto=False),          # entregue: fora
           _cab(3, 12, "2026-12-10"), _cab(4, 13, "2026-10-01")]                         # atrasado / esquecido
    fech = [{"id": 7, "codfornec": 20, "fornecedor": "F20", "entrega_prevista": "2026-12-18", "filial_entrega": "3", "valor_nf": 500}]
    ab = [{"id": 8, "codfornec": 21, "fornecedor": "F21", "entrega_prevista": "2026-12-18", "filial_entrega": "3", "valor_nf": 300},
          {"id": 9, "codfornec": 22, "fornecedor": "F22", "entrega_prevista": "2026-12-18", "filial_entrega": None}]  # sem lugar: fora
    ev, at = core.entregas_previstas(cab, {}, fech, ab, HOJE, _prev)
    assert sorted((e["origem"], e["ref"]) for e in ev) == [("fechada", 7), ("negociacao", 8), ("pedido", 1)]
    assert [(a["ref"], a["esquecido"]) for a in at] == [(4, True), (3, False)]


def test_mesmo_fornecedor_no_dia_e_uma_entrega_so():
    ev = [{"filial": "3", "data": "2026-12-18", "codfornec": 10, "origem": "pedido", "ref": 1},
          {"filial": "3", "data": "2026-12-18", "codfornec": 10, "origem": "pedido", "ref": 2},
          {"filial": "3", "data": "2026-12-18", "codfornec": 11, "origem": "negociacao", "ref": 5}]
    ag = core.agenda(ev, ["3", "5"], {"3": 2}, [6], HOJE, dias=7)
    d = next(x for x in ag["3"] if x["data"] == "2026-12-18")
    assert (d["entregas"], d["certas"], d["em_negociacao"], d["cheio"], d["lotado"]) == (2, 1, 1, True, False)
    assert next(x for x in ag["3"] if x["data"] == "2026-12-20")["sem_recebimento"] is True       # domingo
    assert all(x["capacidade"] is None and not x["lotado"] for x in ag["5"]), "sem capacidade = sem limite"


def _evs(n, dia="2026-12-18", filial="3"):
    return [{"filial": filial, "data": dia, "codfornec": 100 + i, "origem": "pedido", "ref": i} for i in range(n)]


def test_checar_dia_cheio_aponta_o_proximo_com_vaga():
    ev = _evs(3) + _evs(3, dia="2026-12-19")
    r = core.checar_dia(ev, "3", "2026-12-18", 999, {"3": 3}, [6], HOJE)
    assert (r["ok"], r["motivo"], r["entregas"]) == (False, "lotado", 3)
    assert (r["proximo_livre"], r["proximo_dia_semana"]) == ("2026-12-21", "seg"), "sábado cheio, domingo não recebe"
    assert core.checar_dia(ev, "3", "2026-12-18", 100, {"3": 3}, [6], HOJE)["ok"] is True, \
        "fornecedor que já entrega no dia vem no mesmo caminhão"
    assert core.checar_dia(ev, "5", "2026-12-18", 999, {"3": 3}, [6], HOJE)["ok"] is True, "outro lugar"


def test_checar_dia_sem_recebimento_e_a_propria_negociacao():
    r = core.checar_dia([], "3", "2026-12-20", 1, {}, [6], HOJE)
    assert (r["motivo"], r["proximo_livre"]) == ("sem_recebimento", "2026-12-21")
    ev = _evs(2) + [{"filial": "3", "data": "2026-12-18", "codfornec": 50, "origem": "negociacao", "ref": 77}]
    assert core.checar_dia(ev, "3", "2026-12-18", 60, {"3": 3}, [6], HOJE)["motivo"] == "lotado"
    assert core.checar_dia(ev, "3", "2026-12-18", 60, {"3": 3}, [6], HOJE, excluir=77)["ok"] is True, \
        "ao editar, a negociação não ocupa a vaga dela mesma"


def test_dias_lotados_viram_pendencia_do_painel():
    ag = core.agenda(_evs(4), ["3"], {"3": 3}, [6], HOJE, dias=7)
    pend = core.dias_lotados(ag, {"3": "Loja Centro"}, HOJE)
    assert len(pend) == 1 and pend[0]["tipo"] == "dia_lotado" and "Loja Centro: 4 entregas em sex 18/12" == pend[0]["titulo"]


# ═════════════════════════ pela API ═════════════════════════

@pytest.fixture
def erp(monkeypatch):
    monkeypatch.setenv("MODULOS", LIGADO)
    from negociacao import routes as R, store
    hoje = date.today()
    dia = hoje + timedelta(days=2)
    if dia.weekday() == 6:
        dia += timedelta(days=1)
    cab = [_cab(880101, FORN, dia.isoformat(), filial="1", emissao=(hoje - timedelta(days=3)).isoformat()) | {"CODCOMPRADOR": COMP},
           _cab(880102, FORN2, dia.isoformat(), filial="1", emissao=(hoje - timedelta(days=3)).isoformat()) | {"CODCOMPRADOR": OUTRO}]
    monkeypatch.setattr(R.ER, "_pedidos_data", lambda _f, _h: {"cab": cab, "itens": []})
    monkeypatch.setattr(R.ER, "_verbas_raw", lambda _h: {"verbas": [], "aplics": []})
    monkeypatch.setattr(R.ER, "_filiais_estoque", lambda: ["1"])
    monkeypatch.setattr(R.ER, "_hoje", lambda: hoje)
    monkeypatch.setattr(R.ER, "_compradores_map", lambda: dict(NOMES))
    monkeypatch.setattr(R.ER, "_cadastro_fornecedores", lambda: {
        FORN: {"FORNECEDOR": "FORN ENT UM", "CODCOMPRADOR": COMP, "PRAZOENTREGA": 5},
        FORN2: {"FORNECEDOR": "FORN ENT DOIS", "CODCOMPRADOR": OUTRO}})
    monkeypatch.setattr(R.ER, "UNIDADES", {"u": {"nome": "U", "estoque": ["1"], "venda": ["1"]}})
    monkeypatch.setattr(R.ER, "_cadastro_produtos", lambda: {1: {"CODEPTO": 2}})
    monkeypatch.setattr(R.ER, "compradores_reais",
                        lambda *a, **k: [{"codcomprador": c, "comprador": n} for c, n in NOMES.items()])
    monkeypatch.setattr(R, "_orcamento_por_comprador", lambda: {})
    store.garantir()
    antes = {k: store.config(k) for k in ("capacidade", "sem_recebimento")}
    _limpar()
    yield {"R": R, "dia": dia}
    _limpar()
    with store._conn() as c, c.cursor() as cur:
        for k, v in antes.items():
            if v is None:
                cur.execute("DELETE FROM neg_config WHERE chave = %s", (k,))
            else:
                store.config_set(k, v, None)


def _limpar():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        sub = "(SELECT id FROM neg_negociacao WHERE codfornec IN (%s, %s))"
        for t in ("neg_vinculo", "neg_evento", "neg_item"):
            cur.execute(f"DELETE FROM {t} WHERE negociacao_id IN {sub}", (FORN, FORN2))
        cur.execute("DELETE FROM neg_negociacao WHERE codfornec IN (%s, %s)", (FORN, FORN2))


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


def test_so_o_gestor_define_a_capacidade(client, erp, entrar):
    entrar("neg-e1@teste.local", codcomprador=COMP)
    assert client.put("/negociacao/api/config", json={"capacidade": {"1": 2}}).status_code == 403
    entrar("neg-e1g@teste.local", gestor=True)
    assert client.put("/negociacao/api/config", json={"capacidade": {"99": 2}}).status_code == 400, "filial que não existe"
    assert client.put("/negociacao/api/config", json={"sem_recebimento": list(range(7))}).status_code == 400
    assert client.put("/negociacao/api/config", json={"capacidade": {"1": 2}, "sem_recebimento": [6]}).status_code == 200
    ctx = client.get("/negociacao/api/contexto").get_json()
    assert ctx["capacidade"]["1"] == 2 and ctx["sem_recebimento"] == [6]


def test_agenda_e_checagem_pela_api(client, erp, entrar):
    entrar("neg-e2g@teste.local", gestor=True)
    client.put("/negociacao/api/config", json={"capacidade": {"1": 2}, "sem_recebimento": [6]})
    dia = erp["dia"].isoformat()
    j = client.get("/negociacao/api/entregas").get_json()
    d = next(x for x in j["filiais"][0]["dias"] if x["data"] == dia)
    assert (d["entregas"], d["cheio"]) == (2, True)
    r = client.get(f"/negociacao/api/entregas/checar?filial=1&data={dia}&codfornec=12345").get_json()["resultado"]
    assert r["motivo"] == "lotado" and r["proximo_livre"] > dia
    r = client.get(f"/negociacao/api/entregas/checar?filial=1&data={dia}&codfornec={FORN}").get_json()["resultado"]
    assert r["ok"] and r["ja_vem"], "o fornecedor já vem nesse dia"
    # a negociação registrada ocupa o dia — e a filial de entrega fica gravada
    outro = (erp["dia"] + timedelta(days=1 if erp["dia"].weekday() != 5 else 2)).isoformat()
    criado = client.post("/negociacao/api/negociacoes", json={
        "codfornec": FORN2, "entrega_prevista": outro, "filial_entrega": "1",
        "itens": [{"codprod": 1, "qt_un": 10, "custo_un": 5}]}).get_json()
    neg = client.get(f"/negociacao/api/negociacoes/{criado['id']}").get_json()["negociacao"]
    assert neg["filial_entrega"] == "1"
    d2 = next(x for x in client.get("/negociacao/api/entregas").get_json()["filiais"][0]["dias"] if x["data"] == outro)
    assert (d2["entregas"], d2["em_negociacao"]) == (1, 1)


def test_comprador_ve_as_entregas_mas_o_valor_so_das_dele(client, erp, entrar):
    entrar("neg-e3@teste.local", codcomprador=COMP)
    j = client.get("/negociacao/api/entregas").get_json()
    d = next(x for x in j["filiais"][0]["dias"] if x["data"] == erp["dia"].isoformat())
    por = {e["ref"]: e for e in d["lista"]}
    assert por[880101]["valor"] == 1000.0 and "valor" not in por[880102]
    assert por[880102]["fornecedor"] == "FORN ENT DOIS"


def test_fornecedor_traz_o_prazo_e_a_filial_sugerida(client, erp, entrar, monkeypatch):
    entrar("neg-e4@teste.local", codcomprador=COMP)
    R = erp["R"]
    monkeypatch.setattr(R.ER, "_leadtime_res",
                        lambda *_a, **_k: {"fornecedores": [{"codfornec": FORN, "lead_real": 9, "confiavel": True, "n": 10}]})
    monkeypatch.setattr(R.ER, "_build_produtos", lambda: ([], {}, []))
    j = client.get(f"/negociacao/api/fornecedor/{FORN}").get_json()
    assert j["prazo"]["atraso"] == 4 and j["filial_sugerida"] == "1"


def test_erp_fora_agenda_indisponivel(client, erp, entrar, monkeypatch):
    monkeypatch.setattr(erp["R"], "_erp", lambda: None)
    entrar("neg-e5g@teste.local", gestor=True)
    assert client.get("/negociacao/api/entregas").get_json()["disponivel"] is False
    assert client.get(f"/negociacao/api/entregas/checar?filial=1&data={erp['dia']}").get_json()["disponivel"] is False
