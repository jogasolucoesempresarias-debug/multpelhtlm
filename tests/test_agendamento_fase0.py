"""Fase 0 do módulo Agendamento: módulo próprio da tela inicial + configuração do recebimento.

O que este gate trava:
- desligado (a Multpel): rotas 404, a área não vale para ninguém, o Admin não lê nem grava a
  coluna nova (que nem existe lá);
- ligado: o porteiro (só a área Agendamento) entra e cai no módulo, não abre o Gestão de Estoque;
- só o gestor de recebimento (ou admin) muda a configuração; o resto opera;
- as contas da agenda: horário, tempo de descarga (paletizada, batida, arredondada ao intervalo)
  e a estimativa de caminhões por dia.
"""
import json

import pytest

from agendamento import core
from tests.conftest import _criar_usuario, _remover_usuario, login_as

LIGADO = ["compras", "negociacao", "agendamento"]


# ═════════════════════════ contas (core) ═════════════════════════

def test_local_valido_e_mensagens_de_erro():
    ok = core.validar_local({"docas": "3", "horarios": {"0": ["06:00", "14:00"], "6": None}})
    assert ok["docas"] == 3 and ok["horarios"]["0"] == ["06:00", "14:00"] and ok["horarios"]["5"] is None
    for ruim, msg in [({"docas": 0, "horarios": {"0": ["06:00", "14:00"]}}, "Docas"),
                      ({"docas": 2, "horarios": {"0": ["14:00", "06:00"]}}, "fecha antes de abrir"),
                      ({"docas": 2, "horarios": {"0": ["6h", "14:00"]}}, "formato"),
                      ({"docas": 2, "horarios": {}}, "Algum dia")]:
        with pytest.raises(ValueError, match=msg):
            core.validar_local(ruim)


def test_regras_validas_e_intervalo_da_agenda():
    r = core.validar_regras(core.REGRAS_PADRAO)
    assert r["descarga"]["min_palete"]["resfriado"] == 4
    with pytest.raises(ValueError, match="Intervalo"):
        core.validar_regras({**core.REGRAS_PADRAO, "slot_min": 25})
    with pytest.raises(ValueError, match="Folga"):
        core.validar_regras({**core.REGRAS_PADRAO, "folga_pct": 80})
    assert core.validar_regras({**core.REGRAS_PADRAO, "descarga": {**core.REGRAS_PADRAO["descarga"], "fator_batida": "2,5"}})["descarga"]["fator_batida"] == 2.5


def test_tempo_de_descarga():
    r = core.REGRAS_PADRAO                     # 15 min fixo; seco 3/palete; batida 60 vol/palete × 2,5
    assert core.duracao_descarga(r, paletes=12) == 60          # 15 + 36 = 51 → 60 (intervalo de 30)
    assert core.duracao_descarga(r, paletes=12, tipo="congelado") == 90   # 15 + 60 = 75 → 90
    assert core.duracao_descarga(r, volumes=600, batida=True) == 90       # 10 pal. eq. × 3 × 2,5 = 75 + 15 = 90
    assert core.duracao_descarga(r, paletes=0) == 30, "nunca menos que um intervalo"


def test_estimativa_de_caminhoes_por_dia():
    loc = {"docas": 2, "horarios": core.HORARIOS_PADRAO}
    e = core.estimativa(loc, core.REGRAS_PADRAO)
    # 8 h abertas = 480 min ÷ 60 min por carga média = 8 por doca × 2 docas × 90% (folga) = 14
    assert e["duracao_carga_media"] == 60 and e["por_dia"][0]["caminhoes"] == 14
    assert e["por_dia"][5]["caminhoes"] == 9          # sábado 5 h: 5 × 2 × 0,9 = 9
    assert e["por_dia"][6] == {"dia": "dom", "aberto": False, "caminhoes": 0, "janela": None}
    assert e["semana"] == 14 * 5 + 9 and e["dia_util"] == 14


def test_papel():
    assert core.papel("admin", False) == "gestor"
    assert core.papel("viewer", True) == "gestor"
    assert core.papel("viewer", False) == "recebimento"


# ═════════════════════════ módulo desligado (a Multpel) ═════════════════════════

def test_desligado_nao_existe(client, monkeypatch):
    import server
    monkeypatch.setenv("MODULOS", "comercial,compras")
    monkeypatch.setattr(server, "MODULOS", ["comercial", "compras"])
    assert client.get("/agendamento/").status_code == 404
    assert client.get("/agendamento/api/contexto").status_code == 404
    with server.app.test_request_context():
        from flask import session
        session["areas"] = ["agendamento", "compras"]
        assert server.areas_efetivas() == ["compras"], "área de módulo não contratado não vale"
    assert server._flags_gestor_ligados() == []


def test_admin_nao_le_nem_grava_a_coluna_nova_sem_o_modulo(client, monkeypatch):
    import server
    monkeypatch.setattr(server, "MODULOS", ["comercial", "compras"])
    _criar_usuario("ag-adm0@teste.local", "senha123", role="admin")
    try:
        login_as(client, "ag-adm0@teste.local", "senha123")
        users = client.get("/api/admin/users").get_json()["users"]
        assert all("gestor_recebimento" not in u and "gestor_compras" not in u for u in users)
    finally:
        _remover_usuario("ag-adm0@teste.local")


# ═════════════════════════ módulo ligado ═════════════════════════

@pytest.fixture
def ligado(monkeypatch):
    import server
    monkeypatch.setenv("MODULOS", ",".join(LIGADO))
    monkeypatch.setattr(server, "MODULOS", list(LIGADO))
    monkeypatch.setattr("estoque.routes.UNIDADES", {"a": {"nome": "A", "estoque": ["91"], "venda": ["91"]},
                                                     "b": {"nome": "B", "estoque": ["92"], "venda": ["92"]}})
    from agendamento import store
    store.garantir()
    _limpar()
    yield
    _limpar()


def _limpar():
    from agendamento import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM ag_local WHERE codfilial IN ('91', '92')")
        cur.execute("DELETE FROM ag_config WHERE chave = 'regras'")


@pytest.fixture
def entrar(client):
    criados = []

    def _e(email, areas, gestor_receb=False, role="viewer"):
        _criar_usuario(email, "senha123", role=role, must_change=False)
        import server
        conn = server.get_db(); cur = conn.cursor()
        cur.execute("UPDATE multpel_users SET areas=%s::jsonb, ativo=true, gestor_recebimento=%s WHERE email=%s",
                    (json.dumps(areas), gestor_receb, email))
        conn.commit(); cur.close(); conn.close()
        criados.append(email)
        return login_as(client, email, "senha123")
    yield _e
    for e in criados:
        _remover_usuario(e)


def test_porteiro_cai_no_agendamento_e_nao_abre_o_estoque(client, ligado, entrar):
    r = entrar("ag-port@teste.local", ["agendamento"])
    assert r.get_json().get("redirect", "/agendamento/") in ("/agendamento/",) or r.status_code == 200
    assert client.get("/").headers.get("Location", "").endswith("/agendamento/")
    assert client.get("/agendamento/").status_code == 200
    assert client.get("/estoque/api/contexto").status_code in (403, 404)
    ctx = client.get("/agendamento/api/contexto").get_json()
    assert ctx["papel"] == "recebimento" and [l["codfilial"] for l in ctx["locais"]] == ["91", "92"]
    assert all(not l["configurado"] for l in ctx["locais"]), "local sem linha usa o padrão e diz que não foi configurado"
    assert client.put("/agendamento/api/locais/91", json={"docas": 2, "horarios": core.HORARIOS_PADRAO}).status_code == 403


def test_quem_nao_tem_a_area_nao_entra(client, ligado, entrar):
    entrar("ag-comp@teste.local", ["compras"])
    assert client.get("/agendamento/api/contexto").status_code == 403
    assert client.get("/agendamento/").status_code in (302, 403)


def test_gestor_configura_copia_e_ajusta_as_regras(client, ligado, entrar):
    entrar("ag-gest@teste.local", ["agendamento"], gestor_receb=True)
    assert client.get("/agendamento/api/contexto").get_json()["papel"] == "gestor"
    assert client.put("/agendamento/api/locais/99", json={"docas": 2, "horarios": core.HORARIOS_PADRAO}).status_code == 404
    assert client.put("/agendamento/api/locais/91", json={"docas": 0, "horarios": core.HORARIOS_PADRAO}).status_code == 400
    r = client.put("/agendamento/api/locais/91", json={"docas": 3, "horarios": core.HORARIOS_PADRAO})
    assert r.status_code == 200 and r.get_json()["estimativa"]["dia_util"] == 21     # 8 × 3 × 0,9
    assert client.post("/agendamento/api/locais/91/copiar", json={"para": ["92"]}).get_json()["copiados"] == 1
    locais = {l["codfilial"]: l for l in client.get("/agendamento/api/contexto").get_json()["locais"]}
    assert locais["92"]["configurado"] and locais["92"]["docas"] == 3
    regras = {**core.REGRAS_PADRAO, "folga_pct": 0}
    j = client.put("/agendamento/api/regras", json=regras).get_json()
    assert j["regras"]["folga_pct"] == 0 and {l["codfilial"]: l["estimativa"]["dia_util"] for l in j["locais"]}["91"] == 24
    sim = client.post("/agendamento/api/simular", json={"local": {"docas": 1, "horarios": core.HORARIOS_PADRAO}}).get_json()
    assert sim["estimativa"]["dia_util"] == 8 and sim["duracoes"]["seco"] == 60
    assert client.post("/agendamento/api/simular", json={"regras": {**regras, "slot_min": 7}}).status_code == 400


def test_admin_marca_o_gestor_de_recebimento(client, ligado, entrar):
    entrar("ag-adm@teste.local", ["compras", "agendamento"], role="admin")
    alvo = _criar_usuario("ag-alvo@teste.local", "senha123")
    try:
        assert client.put(f"/api/admin/users/{alvo}", json={"gestor_recebimento": True}).status_code == 200
        u = next(x for x in client.get("/api/admin/users").get_json()["users"] if x["id"] == alvo)
        assert u["gestor_recebimento"] is True and "gestor_compras" in u
    finally:
        _remover_usuario("ag-alvo@teste.local")


def test_area_padrao_agendamento(client, ligado, entrar):
    entrar("ag-duas@teste.local", ["compras", "agendamento"])
    assert client.get("/").headers.get("Location", "").endswith("/portal"), "duas áreas sem padrão → portal"
    assert client.put("/api/me/area-padrao", json={"area_padrao": "agendamento"}).status_code == 200
    import server
    with server.app.test_request_context():
        from flask import session
        session.update({"areas": ["compras", "agendamento"], "area_padrao": "agendamento"})
        assert server.destino_pos_login() == "/agendamento/"


# ═════════════════════════ telas compartilhadas (cabeçalho, portal, Admin) ═════════════════════════

def test_telas_compartilhadas_conhecem_o_modulo_sem_mudar_o_resto():
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent
    header = (raiz / "static/joga-header.js").read_text(encoding="utf-8")
    portal = (raiz / "portal.html").read_text(encoding="utf-8")
    admin = (raiz / "admin.html").read_text(encoding="utf-8")
    pagina = (raiz / "agendamento/agendamento.html").read_text(encoding="utf-8")
    # cabeçalho: área nova e o gancho de menu próprio, que só vale fora do Estoque
    assert "agendamento: { rotulo: 'Agendamento', href: '/agendamento/'" in header
    assert "const proprio = !estoque && window.JOGA_MENU;" in header
    # portal: o cartão só aparece para quem tem a área (o /api/me já filtra pelos módulos)
    assert "agendamento: { rotulo: 'Agendamento', href: '/agendamento/'" in portal
    # Admin: áreas de TRABALHO (negociação e IA não são área); gestores só com o módulo
    assert "const AREAS_MOD = ['comercial', 'compras', 'negociacao', 'agendamento'];" in admin
    assert "if (_modulos.includes('agendamento')) body.gestor_recebimento" in admin
    # a página do módulo não carrega a linha "BI:" das telas de BI
    assert "fetch-resiliente.js\"></script>" not in pagina and "window.JOGA_MENU" in pagina


def test_raiz_sem_comercial_segue_o_destino_do_usuario():
    """Instância sem Comercial (a demo de mercado): a raiz mandava TODO mundo ao /estoque/, e o
    porteiro (só Agendamento) caía em "sem acesso"."""
    import inspect
    import server
    corpo = inspect.getsource(server._guard_comercial)
    assert "destino = destino_pos_login()" in corpo
