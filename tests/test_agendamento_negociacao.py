"""Agendamento e Negociação ligados juntos (PLANO-AGENDAMENTO §7): o comprador decide a entrega menor e a nota
diferente de onde ele já está, sem ter acesso ao Agendamento; a faixa de entregas usa os horários marcados e a
capacidade das docas; a nota de entrega aparece na mesa de negociação. Um módulo desligado não deixa rastro no outro."""
from datetime import date, timedelta

import pytest

from agendamento import core as AC
from negociacao import core
from tests.test_agendamento_fase1 import FORN, _limpar, entrar, ligado  # noqa: F401
from tests.test_agendamento_fornecedor import P1, _link, _marcar, _primeiro, _xml, ARROZ, forn  # noqa: F401

SEG = date(2027, 1, 4)


def test_capacidade_por_dia_e_horario_marcado_puro():
    cap, fechado = {"91": [5, 5, 5, 5, 5, 1, 0]}, {"91": [6]}
    ev = [{"origem": "pedido", "ref": 1, "filial": "91", "codfornec": 7, "data": SEG.isoformat(), "fornecedor": "X", "valor": 10},
          {"origem": "pedido", "ref": 2, "filial": "91", "codfornec": 8, "data": SEG.isoformat(), "fornecedor": "Y", "valor": 20}]
    marcado = [{"id": 50, "filial": "91", "data": (SEG + timedelta(days=5)).isoformat(), "hora": "08:00", "codfornec": 7, "fornecedor": "X", "numpeds": [1]}]
    e2, at = core.com_horario_marcado(ev, [{"ref": 1}, {"ref": 9}], marcado, {1: 10.0})
    assert [(x["origem"], x["ref"], x["valor"]) for x in e2] == [("pedido", 2, 20), ("agendado", 50, 10.0)] and at == [{"ref": 9}], \
        "o pedido com horário não conta duas vezes"
    ag = core.agenda(e2, ["91"], cap, fechado, SEG, 7)["91"]
    assert [(d["capacidade"], d["sem_recebimento"]) for d in ag][4:] == [(5, False), (1, False), (None, True)]
    assert ag[5]["cheio"] and ag[5]["certas"] == 1
    r = core.checar_dia(e2, "91", SEG + timedelta(days=5), 99, cap, fechado, SEG)
    assert r["motivo"] == "lotado" and r["capacidade"] == 1 and r["proximo_livre"] == (SEG + timedelta(days=7)).isoformat(), "pula o domingo"
    # o formato antigo (um número por loja, uma lista de dias) segue igual
    assert core.agenda(e2, ["91"], {"91": 3}, [0], SEG, 1)["91"][0]["sem_recebimento"] is True
    assert core.checar_dia(ev, "91", SEG, 99, {"91": 2}, [6], SEG)["motivo"] == "lotado"


def test_sabado_curto_nao_vira_dia_sem_limite():
    loc = {"docas": 1, "horarios": {**AC.HORARIOS_PADRAO, "5": ["06:00", "06:30"]}}
    assert AC.capacidade_semana(loc, AC.REGRAS_PADRAO)[5:] == [1, 0]


@pytest.fixture
def juntos(forn, monkeypatch):  # noqa: F811
    import server
    mods = ["compras", "negociacao", "agendamento"]
    monkeypatch.setenv("MODULOS", ",".join(mods))
    monkeypatch.setattr(server, "MODULOS", mods)
    from negociacao import routes as R, store
    store.garantir()
    monkeypatch.setattr(R, "_orcamento_por_comprador", lambda: {})
    monkeypatch.setattr(R.ER, "_compradores_map", lambda: {77: "COMPRADOR UM", 78: "COMPRADOR DOIS"})
    monkeypatch.setattr(R.ER, "compradores_reais", lambda: [{"codcomprador": 77, "comprador": "COMPRADOR UM"}])
    monkeypatch.setattr(R.ER, "UNIDADE_PADRAO", "a")
    monkeypatch.setattr(R.ER, "_verbas_raw", lambda _h: {"verbas": []})
    return forn


def _virar_comprador(email, cod):
    import json
    import server
    conn = server.get_db(); cur = conn.cursor()
    cur.execute("UPDATE multpel_users SET codcomprador = %s, areas = %s::jsonb WHERE email = %s", (cod, json.dumps(["compras", "negociacao"]), email))
    conn.commit(); cur.close(); conn.close()


def test_comprador_decide_sem_acesso_ao_agendamento(app, client, juntos, entrar):  # noqa: F811
    from agendamento import store as AS
    from tests.conftest import login_as
    v, url = app.test_client(), _link(client)
    _j, ini = _primeiro(v, url)
    a = _marcar(v, url, ini, mudancas=[{"numped": 770001, "codprod": P1, "qt": 60}]).get_json()["id"]
    b = _marcar(v, url, ini, pedidos=[770003]).get_json()["id"]
    v.post(f"{url}/api/{b}/nota", data=_xml([("F-3", "", "OLEO", "UN", "25", "UN", "25", "100")], chave="31"))
    entrar("agn-c@teste.local")
    _virar_comprador("agn-c@teste.local", 77)
    login_as(client, "agn-c@teste.local", "senha123")
    assert client.get("/agendamento/api/contexto").status_code == 403, "não tem a área do Agendamento"
    p = [x for x in client.get("/negociacao/api/painel").get_json()["precisa"] if x["tipo"] == "entrega"]
    assert {x["entrega_id"] for x in p} == {a, b} and "quer entregar menos" in " ".join(x["titulo"] for x in p)
    e = client.get(f"/negociacao/api/entregas/{a}").get_json()["entrega"]
    assert e["corte_status"] == "pendente" and e["cortes"][0]["falta"] == 40
    assert client.post(f"/negociacao/api/entregas/{a}/aceitar", json={}).get_json()["status"] == "agendado"
    assert client.post(f"/negociacao/api/entregas/{a}/completar", json={}).status_code == 409
    assert client.post(f"/negociacao/api/entregas/{b}/ciente", json={}).status_code == 200
    assert client.post(f"/negociacao/api/entregas/{b}/outra", json={}).status_code == 404
    assert not [x for x in client.get("/negociacao/api/painel").get_json()["precisa"] if x["tipo"] == "entrega"]
    assert AS.obter(a)["corte_por"]
    # a faixa de entregas: horário marcado no lugar da previsão, capacidade das docas
    f = client.get("/negociacao/api/entregas").get_json()["filiais"][0]
    assert f["do_agendamento"] and f["capacidade"] == max(AC.capacidade_semana({"docas": 2, "horarios": {str(i): ["06:00", "14:00"] for i in range(7)}}, AC.REGRAS_PADRAO))
    dia = next(d for d in f["dias"] if d["data"] == AC._dt(ini).date().isoformat())
    assert {x["origem"] for x in dia["lista"]} == {"agendado"} and dia["entregas"] == 1, "dois horários do mesmo fornecedor = uma entrega"
    # a nota de entrega na mesa de negociação
    from negociacao import routes as R
    assert R._nota_de_entrega(FORN) == {"nota": None, "entregas": 0, "conta": [], "faixa": None, "dias": 90}
    # o comprador de outros fornecedores não vê nem decide
    _virar_comprador("agn-c@teste.local", 78)
    assert client.get(f"/negociacao/api/entregas/{a}").status_code == 404
    assert client.post(f"/negociacao/api/entregas/{a}/aceitar", json={}).status_code == 404


def test_sem_o_agendamento_a_negociacao_fica_como_era(client, juntos, entrar, monkeypatch):  # noqa: F811
    import server
    monkeypatch.setenv("MODULOS", "compras,negociacao")
    monkeypatch.setattr(server, "MODULOS", ["compras", "negociacao"])
    entrar("agn-g@teste.local")
    _virar_comprador("agn-g@teste.local", 77)
    from tests.conftest import login_as
    login_as(client, "agn-g@teste.local", "senha123")
    from negociacao import routes as R
    assert R._nota_de_entrega(FORN) is None and R._cortes_do_pedido(770001) == []
    assert client.get("/negociacao/api/entregas").get_json()["filiais"][0]["do_agendamento"] is False
    assert client.get("/negociacao/api/entregas/1").status_code == 404
    for u in ("/agendamento/sw.js", "/agendamento/api/medicao", "/entrega/x", "/entrega/passe/x", "/fornecedor/api/entregas/inicio"):
        assert client.get(u).status_code == 404, u
