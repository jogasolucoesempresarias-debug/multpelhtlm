"""Gate do módulo Negociação, fase 0: o interruptor, o acesso e a costura com o Compras.
(Módulo próprio, com área `negociacao`, desde 21/12/2026 — ver test_negociacao_modulo_proprio.)

O que está em jogo é a promessa feita ao cliente que NÃO contratou (a Multpel): com o módulo
desligado, nada muda — as rotas não existem, a página do Compras sai byte a byte igual e nenhum
pedaço do módulo é baixado. Ligado, o acesso é login + área `negociacao`, e o
papel (gestor/comprador/leitura) sai do cadastro.
"""
import re
from pathlib import Path

import pytest

from negociacao import core
from tests.conftest import _criar_usuario, _remover_usuario, login_as

ROOT = Path(__file__).resolve().parent.parent
DESLIGADO = "comercial,compras"
LIGADO = "comercial,compras,negociacao"


def _usuario(email, areas, role="viewer", codcomprador=None):
    _criar_usuario(email, "senha123", role=role, must_change=False)
    import server
    conn = server.get_db()
    cur = conn.cursor()
    cur.execute("UPDATE multpel_users SET areas = %s::jsonb, ativo = true, codcomprador = %s "
                "WHERE email = %s", (areas, codcomprador, email))
    conn.commit(); cur.close(); conn.close()


@pytest.fixture
def logado(client):
    criados = []

    def _entrar(email, areas='["compras", "negociacao"]', role="viewer", codcomprador=None):
        _usuario(email, areas, role, codcomprador)
        criados.append(email)
        login_as(client, email, "senha123")
    yield _entrar
    for e in criados:
        _remover_usuario(e)


# ───────────────── desligado: nada existe ─────────────────

def test_desligado_a_api_nao_existe_nem_para_quem_esta_logado(client, logado, monkeypatch):
    monkeypatch.setenv("MODULOS", DESLIGADO)
    logado("neg-off@teste.local")
    r = client.get("/negociacao/api/contexto")
    assert r.status_code == 404


def test_desligado_responde_404_antes_do_login(client, monkeypatch):
    """"Não existe" e não "existe mas você não pode" — nem o anônimo descobre o produto."""
    monkeypatch.setenv("MODULOS", DESLIGADO)
    assert client.get("/negociacao/api/contexto").status_code == 404


def test_desligado_a_pagina_do_compras_sai_igual_ao_arquivo(client, logado, monkeypatch):
    monkeypatch.setenv("MODULOS", DESLIGADO)
    logado("neg-off2@teste.local")
    r = client.get("/estoque/")
    assert r.status_code == 200
    assert r.data == (ROOT / "estoque" / "index.html").read_bytes()
    assert b"negociacao" not in r.data


def test_o_arquivo_da_pagina_nao_cita_o_modulo():
    """Quem põe o script é o servidor. Se o index.html citasse o módulo, a Multpel o baixaria."""
    assert "negociacao" not in (ROOT / "estoque" / "index.html").read_text(encoding="utf-8")


# ───────────────── ligado: costura e acesso ─────────────────

def test_ligado_o_compras_so_traz_a_ponte_do_cotar_ANTES_do_estoque_js(client, logado, monkeypatch):
    """Módulo próprio desde 21/12/2026: a tela é /negociacao/. No Compras entra só a ponte do
    "Cotar", que o estoque.js procura no boot."""
    monkeypatch.setenv("MODULOS", LIGADO)
    logado("neg-on@teste.local")
    html = client.get("/estoque/").get_data(as_text=True)
    neg = html.find("/static/negociacao/ponte-compras.js")
    est = html.find("/static/estoque/estoque.js")
    assert 0 < neg < est
    assert "/static/negociacao/negociacao.js" not in html


def test_ligado_sem_login_pede_login(client, monkeypatch):
    monkeypatch.setenv("MODULOS", LIGADO)
    assert client.get("/negociacao/api/contexto").status_code == 401


def test_ligado_sem_a_area_negociacao_nao_entra(client, logado, monkeypatch):
    monkeypatch.setenv("MODULOS", LIGADO)
    logado("neg-sem@teste.local", areas='["comercial"]')
    assert client.get("/negociacao/api/contexto").status_code == 403


@pytest.mark.parametrize("role,codcomprador,esperado", [
    ("viewer", None, "leitura"),
    ("viewer", 47, "comprador"),
    ("admin", None, "gestor"),
])
def test_ligado_o_papel_sai_do_cadastro(client, logado, monkeypatch, role, codcomprador, esperado):
    monkeypatch.setenv("MODULOS", LIGADO)
    logado(f"neg-{esperado}@teste.local", role=role, codcomprador=codcomprador)
    r = client.get("/negociacao/api/contexto")
    assert r.status_code == 200
    assert r.get_json()["papel"] == esperado


def test_instancia_so_compras_nao_cai_na_guarda_do_comercial(client, logado, monkeypatch):
    """A demo de mercado roda sem o Comercial. A guarda do Comercial não pode tratar /negociacao
    como rota dela (devolveria "Módulo Comercial não contratado")."""
    monkeypatch.setenv("MODULOS", LIGADO)
    import server
    monkeypatch.setattr(server, "MODULOS", ["compras", "negociacao"])
    logado("neg-merc@teste.local", codcomprador=47)
    assert client.get("/negociacao/api/contexto").status_code == 200


# ───────────────── regras puras ─────────────────

def test_gestor_de_compras_e_gestor_mesmo_sem_ser_admin():
    assert core.papel("viewer", True, None) == "gestor"
    assert core.papel("viewer", True, 47) == "gestor"


def test_sem_comprador_vinculado_so_le():
    assert core.papel("viewer", False, None) == "leitura"


# ───────────────── gates de código ─────────────────

def test_o_estoque_js_so_consulta_o_modulo_se_ele_existir():
    js = (ROOT / "static" / "estoque" / "estoque.js").read_text(encoding="utf-8")
    assert "if(window.NAV_EXTRA) Object.assign(NAV,window.NAV_EXTRA);" in js
    assert re.search(r"if\(window\.VIEWS_EXTRA && window\.VIEWS_EXTRA\[S\.view\]\)", js)


def test_tabelas_do_modulo_so_nascem_onde_ele_esta_ligado():
    src = (ROOT / "init_db.py").read_text(encoding="utf-8")
    trecho = src[src.index("NEGOCIACAO_DDL") - 400: src.index("cur.execute(NEGOCIACAO_DDL)")]
    assert "'negociacao' in" in trecho


def test_import_do_modulo_e_tolerante_a_falha():
    src = (ROOT / "server.py").read_text(encoding="utf-8")
    i = src.index("from negociacao import bp")
    assert "try:" in src[i - 40:i] and "except Exception" in src[i: i + 200]
