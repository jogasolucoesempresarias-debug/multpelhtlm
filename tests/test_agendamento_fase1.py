"""Fase 1 do Agendamento: agenda interna + portaria.

O que este gate trava:
- horários oferecidos: dentro do expediente, nunca no passado, doca livre a descarga INTEIRA, e a
  folga do dia guardada para encaixe;
- NUNCA agenda dupla (a segunda pessoa no último horário recebe 409);
- a portaria só anda para a frente (chegou → doca → descarregou → liberado), o toque repetido pela
  fila do tablet não grava duas vezes, a hora gravada é a do TOQUE (mesmo enviado depois, sem rede),
  "desfazer" volta só o último passo da própria pessoa;
- passou da tolerância sem chegar → "não compareceu" automático, e quem chega atrasado ainda entra;
- as medidas: espera, tempo de doca, pontualidade, por fornecedor.
"""
import json
from datetime import date, datetime, timedelta

import pytest

from agendamento import core
from tests.conftest import _criar_usuario, _remover_usuario, login_as

LIGADO = ["compras", "agendamento"]
FORN, FORN2 = 990101, 990102
QUA = date(2027, 1, 6)            # uma quarta-feira (abre 06:00–14:00 no horário padrão)


def _loc(docas=2):
    return {"codfilial": "91", "docas": docas, "horarios": core.HORARIOS_PADRAO}


def _t(dia, hhmm):
    return core.em_brt(dia, hhmm)


# ═════════════════════════ horários oferecidos ═════════════════════════

def test_janelas_doca_livre_a_descarga_inteira():
    occ = [(1, _t(QUA, "06:00"), _t(QUA, "07:00")), (2, _t(QUA, "06:00"), _t(QUA, "06:30"))]
    js = core.janelas(_loc(), core.REGRAS_PADRAO, QUA, 60, occ)
    assert js[0] == {"inicio": _t(QUA, "06:30").isoformat(), "hora": "06:30", "doca": 2}
    assert js[1]["hora"] == "07:00" and js[1]["doca"] == 1
    assert js[-1]["hora"] == "13:00", "a descarga inteira cabe antes de fechar (14:00)"
    assert core.janelas(_loc(), core.REGRAS_PADRAO, QUA + timedelta(days=4), 60, []) == [], "domingo não recebe"


def test_janelas_nunca_no_passado():
    agora = _t(QUA, "10:10")
    js = core.janelas(_loc(), core.REGRAS_PADRAO, QUA, 60, [], agora=agora)
    assert js[0]["hora"] == "10:30"


def test_folga_fica_para_o_encaixe():
    # 2 docas × 8 h = 960 min; folga de 10% → 864 min para agendamento normal
    cheio = [(1 + i % 2, _t(QUA, "06:00"), _t(QUA, "06:00") + timedelta(minutes=60)) for i in range(13)]   # 780 min
    assert core.janelas(_loc(), core.REGRAS_PADRAO, QUA, 60, [], ocupados_normais=cheio) != []                # 780+60 ≤ 864
    assert core.janelas(_loc(), core.REGRAS_PADRAO, QUA, 90, [], ocupados_normais=cheio) == []                # 780+90 > 864
    assert core.janelas(_loc(), core.REGRAS_PADRAO, QUA, 60, [], encaixe=True, ocupados_normais=cheio) != []


# ═════════════════════════ portaria ═════════════════════════

def test_transicoes():
    assert core.transicao("agendado", "chegou") == ("chegou", "chegou_em")
    assert core.transicao("nao_compareceu", "chegou")[0] == "chegou", "atrasado além da tolerância ainda entra"
    assert core.transicao("chegou", "doca") == ("na_doca", "doca_em")
    assert core.transicao("descarregado", "liberar") == ("liberado", "liberado_em")
    for status, acao in [("agendado", "liberar"), ("liberado", "chegou"), ("na_doca", "cancelar"), ("x", "chegou")]:
        with pytest.raises(ValueError):
            core.transicao(status, acao)
    with pytest.raises(ValueError, match="desconhecida"):
        core.transicao("agendado", "voar")


def test_nao_compareceu_e_medidas():
    ag = {"status": "agendado", "inicio": _t(QUA, "08:00").isoformat()}
    assert not core.atrasado_demais(ag, _t(QUA, "08:29"), 30)
    assert core.atrasado_demais(ag, _t(QUA, "08:31"), 30)
    a = {"inicio": _t(QUA, "08:00"), "chegou_em": _t(QUA, "08:20"), "doca_em": _t(QUA, "08:50"),
         "descarregou_em": _t(QUA, "09:35")}
    assert core.medidas(a, 30) == {"espera_min": 30.0, "doca_min": 45.0, "atraso_min": 20.0, "pontual": True}
    assert core.medidas({**a, "chegou_em": _t(QUA, "08:45")}, 30)["pontual"] is False


def test_por_fornecedor_do_pior_para_o_melhor():
    base = {"inicio": _t(QUA, "08:00"), "fim": _t(QUA, "09:00")}
    ags = [{**base, "codfornec": 1, "fornecedor": "BOM", "status": "liberado", "chegou_em": _t(QUA, "08:05"),
            "doca_em": _t(QUA, "08:10"), "descarregou_em": _t(QUA, "09:00")},
           {**base, "codfornec": 2, "fornecedor": "FALTA", "status": "nao_compareceu"},
           {**base, "codfornec": 2, "fornecedor": "FALTA", "status": "liberado", "chegou_em": _t(QUA, "09:30"),
            "doca_em": _t(QUA, "09:40"), "descarregou_em": _t(QUA, "11:00")},
           {**base, "codfornec": 3, "fornecedor": "CANCELOU", "status": "cancelado"}]
    r = core.por_fornecedor(ags, 30)
    assert [x["fornecedor"] for x in r] == ["FALTA", "BOM"], "cancelado não conta; quem falta vem primeiro"
    assert r[0]["faltas"] == 1 and r[0]["pontual_pct"] == 0 and r[0]["doca_vs_previsto"] == 20.0
    assert r[1]["pontual_pct"] == 100 and r[1]["espera_media"] == 5.0


def test_carga():
    assert core.validar_carga({"tipo": "resfriado", "paletes": "12"})["paletes"] == 12
    with pytest.raises(ValueError, match="paletes"):
        core.validar_carga({"tipo": "seco"})
    with pytest.raises(ValueError, match="volumes"):
        core.validar_carga({"batida": True})
    assert core.placa_limpa("abc-1d23") == "ABC1D23"


# ═════════════════════════ pela API ═════════════════════════

@pytest.fixture
def ligado(monkeypatch):
    import server
    monkeypatch.setenv("MODULOS", ",".join(LIGADO))
    monkeypatch.delenv("DEMO_AGENDA", raising=False)
    monkeypatch.setattr(server, "MODULOS", list(LIGADO))
    from estoque import routes as ER
    monkeypatch.setattr(ER, "UNIDADES", {"a": {"nome": "A", "estoque": ["91"], "venda": ["91"]}})
    monkeypatch.setattr(ER, "_cadastro_fornecedores", lambda: {FORN: {"FORNECEDOR": "FORN AGENDA UM"},
                                                               FORN2: {"FORNECEDOR": "FORN AGENDA DOIS"}})
    monkeypatch.setattr(ER, "_hoje", lambda: date.today())
    hoje = core.agora_brt().date()
    cab = [{"NUMPED": 770001, "CODFILIAL": "91", "CODFORNEC": FORN, "DTEMISSAO": (hoje - timedelta(days=3)).isoformat(),
            "DTPREVENT": (hoje + timedelta(days=2)).isoformat(), "VLTOTAL": 5000.0, "VLENTREGUE": 0, "_itens_em_aberto": True},
           {"NUMPED": 770002, "CODFILIAL": "91", "CODFORNEC": FORN, "DTEMISSAO": hoje.isoformat(),
            "DTPREVENT": None, "VLTOTAL": 900.0, "VLENTREGUE": 900.0, "_itens_em_aberto": False}]
    monkeypatch.setattr(ER, "_pedidos_data", lambda _f, _h: {"cab": cab, "itens": []})
    from agendamento import store
    store.garantir()
    _limpar()
    store.salvar_local("91", core.validar_local({"docas": 2, "horarios": {str(i): ["06:00", "14:00"] for i in range(7)}}), None)
    yield
    _limpar()


def _limpar():
    from agendamento import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM ag_evento WHERE agendamento_id IN (SELECT id FROM ag_agendamento WHERE codfilial = '91')")
        cur.execute("DELETE FROM ag_agendamento WHERE codfilial = '91'")
        cur.execute("DELETE FROM ag_local WHERE codfilial = '91'")
        cur.execute("DELETE FROM ag_config WHERE chave = 'regras'")


@pytest.fixture
def entrar(client):
    criados = []

    def _e(email):
        _criar_usuario(email, "senha123", role="viewer", must_change=False)
        import server
        conn = server.get_db(); cur = conn.cursor()
        cur.execute("UPDATE multpel_users SET areas=%s::jsonb, ativo=true WHERE email=%s", (json.dumps(["agendamento"]), email))
        conn.commit(); cur.close(); conn.close()
        criados.append(email)
        login_as(client, email, "senha123")
    yield _e
    for e in criados:
        _remover_usuario(e)


def _amanha():
    return core.agora_brt().date() + timedelta(days=1)


def _agendar(client, dia, inicio, forn=FORN, paletes=12, **kw):
    return client.post("/agendamento/api/agendamentos", json={
        "local": "91", "data": dia.isoformat(), "inicio": inicio, "codfornec": forn,
        "carga": {"tipo": "seco", "paletes": paletes}, **kw})


def test_agendar_sem_agenda_dupla(client, ligado, entrar):
    entrar("ag1-a@teste.local")
    d = _amanha()
    js = client.post("/agendamento/api/janelas", json={"local": "91", "data": d.isoformat(),
                                                        "carga": {"tipo": "seco", "paletes": 12}}).get_json()
    assert js["duracao"] == 60 and js["janelas"][0]["hora"] == "06:00"
    ini = js["janelas"][0]["inicio"]
    a = _agendar(client, d, ini, numpeds=[770001])
    b = _agendar(client, d, ini, forn=FORN2)
    assert a.status_code == 200 and b.status_code == 200 and {a.get_json()["doca"], b.get_json()["doca"]} == {1, 2}
    c = _agendar(client, d, ini)
    assert c.status_code == 409 and "ocupado" in c.get_json()["error"], "as duas docas tomadas: o terceiro recebe 409"
    assert _agendar(client, d, "2027-01-01T03:00:00-03:00").status_code == 409, "horário fora do oferecido"
    assert client.post("/agendamento/api/agendamentos", json={"local": "91", "data": d.isoformat(), "inicio": ini,
                                                               "codfornec": 1, "carga": {"paletes": 3}}).status_code == 400
    dia = client.get(f"/agendamento/api/dia?local=91&data={d.isoformat()}").get_json()
    assert dia["resumo"]["total"] == 2 and dia["agendamentos"][0]["proximo"] == "chegou"
    # o pedido agendado sai da lista de "sem agendamento"; o entregue nunca entrou
    assert client.get("/agendamento/api/pendentes?local=91").get_json()["fornecedores"] == []
    peds = client.get(f"/agendamento/api/pedidos?local=91&codfornec={FORN}").get_json()["pedidos"]
    assert [(p["numped"], p["agendado"]) for p in peds] == [(770001, True)]


def test_portaria_do_chegou_ao_liberado(client, ligado, entrar):
    entrar("ag1-p@teste.local")
    d = _amanha()
    ini = client.post("/agendamento/api/janelas", json={"local": "91", "data": d.isoformat(),
                                                         "carga": {"paletes": 6}}).get_json()["janelas"][2]["inicio"]
    aid = _agendar(client, d, ini, paletes=6).get_json()["id"]
    url = f"/agendamento/api/agendamentos/{aid}/acao"
    toque = (core.agora_brt() - timedelta(minutes=40)).isoformat()          # tocou sem rede, enviou depois
    r = client.post(url, json={"acao": "chegou", "chave": "k-1", "quando": toque, "placa": "abc-1d23"}).get_json()
    assert r["agendamento"]["status"] == "chegou" and r["agendamento"]["placa"] == "ABC1D23"
    assert r["agendamento"]["chegou_em"].startswith(toque[:16]), "grava a hora do TOQUE"
    assert client.post(url, json={"acao": "chegou", "chave": "k-1"}).get_json()["repetido"] is True, "reenvio não duplica"
    assert client.post(url, json={"acao": "liberar", "chave": "k-x"}).status_code == 409, "não pula etapa"
    assert client.post(url, json={"acao": "doca", "doca": 5, "chave": "k-d0"}).status_code == 400
    assert client.post(url, json={"acao": "doca", "doca": 2, "chave": "k-2"}).get_json()["agendamento"]["doca"] == 2
    client.post(url, json={"acao": "descarregou", "chave": "k-3"})
    fim = client.post(url, json={"acao": "liberar", "chave": "k-4"}).get_json()["agendamento"]
    assert fim["status"] == "liberado" and fim["espera_min"] >= 39 and fim["proximo"] is None
    assert client.post(f"/agendamento/api/agendamentos/{aid}/desfazer").get_json()["agendamento"]["status"] == "descarregado"
    ev = client.get(f"/agendamento/api/agendamentos/{aid}").get_json()["agendamento"]["eventos"]
    tipos = [e["tipo"] for e in ev]          # em ordem de hora (o "chegou" foi tocado antes de enviado)
    assert sorted(tipos) == sorted(["agendado", "chegou", "doca", "descarregou", "liberar", "desfeito"]) and tipos[-1] == "desfeito", \
        "histórico só recebe inclusão: o passo desfeito continua lá"
    entrar("ag1-p2@teste.local")
    assert client.post(f"/agendamento/api/agendamentos/{aid}/desfazer").status_code == 409, "só a própria pessoa desfaz"


def test_recusar_pede_motivo_e_cancelar(client, ligado, entrar):
    entrar("ag1-r@teste.local")
    d = _amanha()
    js = client.post("/agendamento/api/janelas", json={"local": "91", "data": d.isoformat(), "carga": {"paletes": 6}}).get_json()["janelas"]
    a1 = _agendar(client, d, js[4]["inicio"], paletes=6).get_json()["id"]
    a2 = _agendar(client, d, js[6]["inicio"], paletes=6).get_json()["id"]
    assert client.post(f"/agendamento/api/agendamentos/{a1}/acao", json={"acao": "recusar"}).status_code == 400
    r = client.post(f"/agendamento/api/agendamentos/{a1}/acao", json={"acao": "recusar", "motivo": "avaria"}).get_json()
    assert r["agendamento"]["motivo_rotulo"] == "Avaria"
    client.post(f"/agendamento/api/agendamentos/{a2}/acao", json={"acao": "cancelar"})
    dia = client.get(f"/agendamento/api/dia?local=91&data={d.isoformat()}").get_json()
    assert [a["id"] for a in dia["agendamentos"]] == [a1], "cancelado sai da agenda; o horário volta a ser oferecido"
    js2 = client.post("/agendamento/api/janelas", json={"local": "91", "data": d.isoformat(), "carga": {"paletes": 6}}).get_json()["janelas"]
    assert js[6]["inicio"] in {j["inicio"] for j in js2}


def test_nao_compareceu_automatico_e_encaixe(client, ligado, entrar):
    entrar("ag1-n@teste.local")
    from agendamento import store
    agora = core.agora_brt()
    ini = agora - timedelta(hours=2)
    r = store.criar({"codfilial": "91", "dia": agora.date(), "inicio": ini, "fim": ini + timedelta(minutes=60),
                     "codfornec": FORN, "fornecedor": "FORN AGENDA UM", "numpeds": [], "carga": {"paletes": 6},
                     "placa": None, "obs": None, "origem": "interno"}, {"id": None, "nome": "teste"},
                    lambda occ, _p: 1)
    dia = client.get(f"/agendamento/api/dia?local=91&data={agora.date().isoformat()}").get_json()
    a = next(x for x in dia["agendamentos"] if x["id"] == r["id"])
    assert a["status"] == "nao_compareceu" and a["proximo"] == "chegou", "chegou atrasado: ainda dá para receber"
    ev = client.get(f"/agendamento/api/agendamentos/{r['id']}").get_json()["agendamento"]["eventos"]
    assert ev[-1]["texto"].startswith("Automático")
    e = client.post("/agendamento/api/encaixe", json={"local": "91", "codfornec": FORN2, "carga": {"paletes": 4}}).get_json()
    enc = client.get(f"/agendamento/api/agendamentos/{e['id']}").get_json()["agendamento"]
    assert (enc["status"], enc["origem"]) == ("chegou", "encaixe") and enc["chegou_em"]


def test_indicadores_e_semana(client, ligado, entrar):
    entrar("ag1-i@teste.local")
    j = client.get("/agendamento/api/indicadores?local=91&dias=30").get_json()
    assert j["resumo"]["total"] == 0 and j["fornecedores"] == []
    s = client.get(f"/agendamento/api/semana?local=91&de={_amanha().isoformat()}").get_json()["dias"]
    assert len(s) == 7 and s[0]["caminhoes"] == 0 and s[0]["limite_pct"] == 90


def test_demo_so_liga_com_a_chave_e_banco_de_demo(monkeypatch):
    from agendamento import demo
    monkeypatch.setenv("DEMO_AGENDA", "1")
    monkeypatch.setenv("DB_NAME", "multpel_db")
    assert demo.ligado() is False, "nunca refaz agenda num banco que não é de demonstração"
    monkeypatch.setenv("DB_NAME", "joga_demo_mercado")
    assert demo.ligado() is True


def test_campo_com_display_proprio_respeita_hidden():
    """`.ag-campo{display:flex}` anulava o atributo hidden: o campo "Volumes" aparecia na carga
    paletizada (achado no print da fase 1)."""
    from pathlib import Path
    css = (Path(__file__).resolve().parent.parent / "static/agendamento/agendamento.css").read_text(encoding="utf-8")
    assert ".ag-campo[hidden], .ag-res-lista[hidden] { display: none; }" in css
