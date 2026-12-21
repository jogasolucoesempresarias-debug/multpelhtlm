"""Fase 1 do módulo Negociação: registrar, acompanhar, aval do gestor e fechar.

Duas camadas:
- **regras puras** (`negociacao/core.py`): valores, alçada, motivos para o gestor e a máquina de
  situações — o que a tela NÃO pode contornar;
- **fluxo pela API** com o ERP simulado (fornecedor, compradores, orçamento): o comprador só vê as
  dele, a negociação acima da alçada vai sozinha para o gestor, o comprador não fecha sem a
  liberação, editar para mais depois de liberado volta para o gestor.
"""
import pytest

from negociacao import core
from tests.conftest import _criar_usuario, _remover_usuario, login_as

LIGADO = "comercial,compras,negociacao"
FORN = 990001
COMP, OUTRO = 77, 78


# ═════════════════════════ regras puras ═════════════════════════

def test_quantidade_e_sempre_em_unidades_e_aliquota_presa():
    itens = core.limpar_itens([
        {"codprod": 1, "qt_un": 120, "custo_un": 2.5, "perc_ipi": 250, "perc_st": -3},
        {"codprod": 2, "qt_un": 0, "custo_un": 9},          # sem quantidade: fora
        {"codprod": None, "qt_un": 5, "custo_un": 1},       # sem produto: fora
    ])
    assert len(itens) == 1
    assert itens[0]["qt_un"] == 120
    assert itens[0]["perc_ipi"] == 100 and itens[0]["perc_st"] == 0


def test_valores_economia_e_margem_no_mesmo_universo():
    v = core.valores([
        {"qt_un": 10, "custo_un": 2.0, "custo_ref": 2.5, "preco_venda": 3.0, "perc_ipi": 10},
        {"qt_un": 10, "custo_un": 5.0},                     # sem referência e sem preço de venda
    ])
    assert v["merc"] == 70.0
    assert v["nf"] == 72.0                                  # IPI só no item que tem
    assert v["economia"] == 5.0 and v["economia_pct"] == 20.0   # só o item com referência
    assert v["margem"] == pytest.approx(33.33, abs=0.01)    # só o item com preço de venda


def test_alcada_do_comprador_vence_a_padrao_e_sem_limite_vence_tudo():
    assert core.alcada_efetiva({"alcada": 50000}, 10000) == (50000.0, False)
    assert core.alcada_efetiva(None, 10000) == (10000.0, False)
    assert core.alcada_efetiva({"sem_limite": True, "alcada": 1}, 10000) == (None, True)
    assert core.alcada_efetiva(None, None) == (None, False)


def test_motivos_para_o_gestor():
    assert core.motivos_aval(9000, 10000, False, 5000) == []
    m = core.motivos_aval(12000, 10000, False, -500)
    assert [x["codigo"] for x in m] == ["alcada", "orcamento"]
    assert m[0]["valor"] == 2000 and m[1]["valor"] == 500
    assert core.motivos_aval(999999, None, True, None) == []      # sem limite e sem orçamento


def test_editar_para_menos_depois_de_liberado_nao_volta_ao_gestor():
    motivos = [{"codigo": "alcada"}]
    assert core.status_ao_salvar("liberada", motivos, 15000, 20000) == "liberada"
    assert core.status_ao_salvar("liberada", motivos, 25000, 20000) == "gestor"
    assert core.status_ao_salvar("conversa", [], 1, None) == "conversa"
    assert core.status_ao_salvar("gestor", [], 1, None) == "gestor"   # pediu aval: continua esperando
    with pytest.raises(ValueError):
        core.status_ao_salvar("fechada", [], 1, None)


def test_comprador_nao_fecha_o_que_precisa_de_aval():
    m = [{"codigo": "alcada"}]
    with pytest.raises(ValueError, match="aval"):
        core.transicao("conversa", "fechar", "comprador", True, m, 15000, None)
    assert core.transicao("liberada", "fechar", "comprador", True, m, 15000, 20000) == "fechada"
    assert core.transicao("conversa", "fechar", "gestor", False, m, 15000, None) == "fechada"
    assert core.transicao("conversa", "fechar", "comprador", True, [], 15000, None) == "fechada"


def test_quem_pode_o_que():
    with pytest.raises(ValueError):
        core.transicao("gestor", "liberar", "comprador", True)        # comprador não se libera
    with pytest.raises(ValueError):
        core.transicao("conversa", "comentar", "comprador", False, texto="oi")   # não é dele
    with pytest.raises(ValueError):
        core.transicao("conversa", "comentar", "leitura", False, texto="oi")
    assert core.transicao("gestor", "liberar", "gestor", False) == "liberada"


def test_renegociar_exige_orientacao_e_nao_fechou_exige_motivo():
    with pytest.raises(ValueError, match="orientação"):
        core.transicao("gestor", "renegociar", "gestor", False, texto="  ")
    assert core.transicao("gestor", "renegociar", "gestor", False, texto="baixe 3%") == "conversa"
    with pytest.raises(ValueError, match="motivo"):
        core.transicao("conversa", "nao_fechou", "comprador", True)
    assert core.transicao("conversa", "nao_fechou", "comprador", True, motivo_perda="preco") == "perdida"


def test_encerrada_nao_muda_de_situacao():
    for st in ("fechada", "perdida"):
        with pytest.raises(ValueError):
            core.transicao(st, "fechar", "gestor", False)


def test_conflito_mesmo_produto_e_mesma_categoria():
    abertas = [
        {"id": 1, "comprador": "A", "fornecedor": "F1", "itens": [10, 11], "valor_nf": 100},
        {"id": 2, "comprador": "B", "fornecedor": "F2", "itens": [20], "valor_nf": 200},
        {"id": 3, "comprador": "C", "fornecedor": "F3", "itens": [30], "valor_nf": 300},
    ]
    deptos = {10: "2", 11: "2", 12: "2", 20: "2", 30: "9"}
    c = core.conflitos(99, [{"codprod": 10}, {"codprod": 12}], deptos, abertas)
    assert [x["id"] for x in c["produto"]] == [1]
    assert [x["id"] for x in c["categoria"]] == [2]
    assert core.conflitos(1, [{"codprod": 10}], deptos, abertas)["produto"] == []   # não conflita consigo


# ═════════════════════════ fluxo pela API ═════════════════════════

@pytest.fixture
def erp(monkeypatch):
    """ERP simulado: um fornecedor do comprador 77, orçamento de R$ 100 mil com 50 mil comprados."""
    monkeypatch.setenv("MODULOS", LIGADO)
    from negociacao import routes as R, store
    monkeypatch.setattr(R.ER, "_cadastro_fornecedores",
                        lambda: {FORN: {"FORNECEDOR": "FORN TESTE NEG", "CODCOMPRADOR": COMP, "PRAZOENTREGA": 5}})
    monkeypatch.setattr(R.ER, "_compradores_map", lambda: {COMP: "COMPRADOR TESTE", OUTRO: "OUTRO TESTE"})
    monkeypatch.setattr(R.ER, "_cadastro_produtos", lambda: {1001: {"CODEPTO": 2}, 1002: {"CODEPTO": 2}})
    monkeypatch.setattr(R, "_orcamento_por_comprador",
                        lambda: {"COMPRADOR TESTE": {"meta": 100000.0, "comprado": 50000.0, "pendentes": 0.0}})
    store.garantir()
    _limpar()
    store.salvar_alcada(COMP, 10000, False, None)
    yield R
    _limpar()


def _limpar():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM neg_evento WHERE negociacao_id IN (SELECT id FROM neg_negociacao WHERE codfornec = %s)", (FORN,))
        cur.execute("DELETE FROM neg_item WHERE negociacao_id IN (SELECT id FROM neg_negociacao WHERE codfornec = %s)", (FORN,))
        cur.execute("DELETE FROM neg_negociacao WHERE codfornec = %s", (FORN,))
        cur.execute("DELETE FROM neg_comprador WHERE codcomprador IN (%s, %s)", (COMP, OUTRO))


@pytest.fixture
def entrar(client):
    criados = []

    def _e(email, role="viewer", codcomprador=None, gestor=False):
        _criar_usuario(email, "senha123", role=role, must_change=False)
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


def _nova(client, valor_un, qt=1000, **extra):
    return client.post("/negociacao/api/negociacoes", json={
        "codfornec": FORN, "tipo": "oportunidade",
        "itens": [{"codprod": 1001, "descricao": "ITEM TESTE", "qt_un": qt, "custo_un": valor_un, "custo_ref": valor_un * 1.1}],
        **extra})


def test_dentro_da_alcada_fica_em_conversa_e_o_comprador_fecha(client, erp, entrar):
    entrar("neg-c1@teste.local", codcomprador=COMP)
    r = _nova(client, 5.0)                                   # R$ 5 mil < alçada de 10 mil
    assert r.status_code == 200 and r.get_json()["status"] == "conversa"
    nid = r.get_json()["id"]
    d = client.get(f"/negociacao/api/negociacoes/{nid}").get_json()
    assert d["negociacao"]["codcomprador"] == COMP
    assert d["negociacao"]["valor_nf"] == 5000
    assert "fechar" in d["acoes"]
    r = client.post(f"/negociacao/api/negociacoes/{nid}/acao", json={"acao": "fechar"})
    assert r.status_code == 200 and r.get_json()["status"] == "fechada"


def test_acima_da_alcada_vai_sozinho_para_o_gestor_e_o_comprador_nao_fecha(client, erp, entrar):
    entrar("neg-c2@teste.local", codcomprador=COMP)
    r = _nova(client, 15.0)                                  # R$ 15 mil > alçada de 10 mil
    assert r.get_json()["status"] == "gestor"
    assert [m["codigo"] for m in r.get_json()["motivos"]] == ["alcada"]
    nid = r.get_json()["id"]
    r = client.post(f"/negociacao/api/negociacoes/{nid}/acao", json={"acao": "fechar"})
    assert r.status_code in (400, 403)
    d = client.get(f"/negociacao/api/negociacoes/{nid}").get_json()
    assert "fechar" not in d["acoes"] and d["precisa_aval"] is True


def test_estouro_de_orcamento_tambem_vai_para_o_gestor(client, erp, entrar):
    from negociacao import store
    store.salvar_alcada(COMP, None, True, None)              # sem limite de alçada
    entrar("neg-c3@teste.local", codcomprador=COMP)
    r = _nova(client, 60.0)                                  # R$ 60 mil > livre de 50 mil
    assert r.get_json()["status"] == "gestor"
    assert [m["codigo"] for m in r.get_json()["motivos"]] == ["orcamento"]


def test_gestor_libera_o_comprador_fecha_e_aumentar_volta_ao_gestor(client, erp, entrar):
    entrar("neg-c4@teste.local", codcomprador=COMP)
    nid = _nova(client, 15.0).get_json()["id"]
    entrar("neg-g4@teste.local", gestor=True)                # o gestor entra
    r = client.post(f"/negociacao/api/negociacoes/{nid}/acao", json={"acao": "liberar"})
    assert r.get_json()["status"] == "liberada"
    entrar("neg-c4b@teste.local", codcomprador=COMP)         # outro login do MESMO comprador
    corpo = {"codfornec": FORN, "itens": [{"codprod": 1001, "qt_un": 1000, "custo_un": 18.0}]}
    r = client.put(f"/negociacao/api/negociacoes/{nid}", json=corpo)
    assert r.get_json()["status"] == "gestor", "aumentou além do liberado: volta para o gestor"
    entrar("neg-g4b@teste.local", gestor=True)
    client.post(f"/negociacao/api/negociacoes/{nid}/acao", json={"acao": "liberar"})
    entrar("neg-c4c@teste.local", codcomprador=COMP)
    corpo["itens"][0]["custo_un"] = 16.0                      # baixou: a liberação cobre
    assert client.put(f"/negociacao/api/negociacoes/{nid}", json=corpo).get_json()["status"] == "liberada"
    r = client.post(f"/negociacao/api/negociacoes/{nid}/acao", json={"acao": "fechar", "pedido_id": 123})
    assert r.get_json()["status"] == "fechada"
    d = client.get(f"/negociacao/api/negociacoes/{nid}").get_json()["negociacao"]
    assert d["pedido_id"] == 123
    tipos = [e["tipo"] for e in d["eventos"]]
    assert tipos[0] == "registro" and tipos.count("liberar") == 2 and tipos[-1] == "fechar"


def test_comprador_so_ve_as_dele(client, erp, entrar):
    entrar("neg-c5@teste.local", codcomprador=COMP)
    nid = _nova(client, 5.0).get_json()["id"]
    entrar("neg-o5@teste.local", codcomprador=OUTRO)
    assert all(n["id"] != nid for n in client.get("/negociacao/api/negociacoes").get_json()["negociacoes"])
    assert client.get(f"/negociacao/api/negociacoes/{nid}").status_code == 404
    assert client.post(f"/negociacao/api/negociacoes/{nid}/acao", json={"acao": "fechar"}).status_code == 404
    entrar("neg-g5@teste.local", gestor=True)
    assert any(n["id"] == nid for n in client.get("/negociacao/api/negociacoes").get_json()["negociacoes"])


def test_comprador_nao_registra_no_nome_de_outro(client, erp, entrar):
    entrar("neg-c6@teste.local", codcomprador=OUTRO)
    r = _nova(client, 5.0, codcomprador=COMP)
    assert r.status_code == 200
    d = client.get(f"/negociacao/api/negociacoes/{r.get_json()['id']}").get_json()["negociacao"]
    assert d["codcomprador"] == OUTRO, "o comprador logado é o dono, não o que veio no corpo"


def test_leitura_nao_registra_e_so_gestor_mexe_na_alcada(client, erp, entrar):
    entrar("neg-l7@teste.local")
    assert _nova(client, 5.0).status_code == 403
    assert client.put(f"/negociacao/api/compradores/{COMP}", json={"alcada": 1}).status_code == 403
    entrar("neg-c7@teste.local", codcomprador=COMP)
    assert client.put(f"/negociacao/api/compradores/{COMP}", json={"alcada": 999999}).status_code == 403
    assert client.get("/negociacao/api/compradores").status_code == 403


def test_nao_fechou_exige_motivo_e_encerra(client, erp, entrar):
    entrar("neg-c8@teste.local", codcomprador=COMP)
    nid = _nova(client, 5.0).get_json()["id"]
    assert client.post(f"/negociacao/api/negociacoes/{nid}/acao", json={"acao": "nao_fechou"}).status_code == 400
    r = client.post(f"/negociacao/api/negociacoes/{nid}/acao", json={"acao": "nao_fechou", "motivo_perda": "preco"})
    assert r.get_json()["status"] == "perdida"
    assert client.put(f"/negociacao/api/negociacoes/{nid}", json={"itens": [{"codprod": 1001, "qt_un": 1, "custo_un": 1}]}).status_code == 400


def test_mesmo_produto_em_duas_negociacoes_aparece_no_detalhe(client, erp, entrar):
    entrar("neg-c9@teste.local", codcomprador=COMP)
    a = _nova(client, 5.0).get_json()["id"]
    b = _nova(client, 4.0).get_json()["id"]
    d = client.get(f"/negociacao/api/negociacoes/{b}").get_json()
    assert [x["id"] for x in d["conflitos"]["produto"]] == [a]


def test_outras_negociacoes_abertas_consomem_o_orcamento(client, erp, entrar):
    from negociacao import store
    store.salvar_alcada(COMP, None, True, None)
    entrar("neg-c10@teste.local", codcomprador=COMP)
    _nova(client, 30.0)                                      # 30 mil de 50 mil livres
    r = _nova(client, 25.0)                                  # +25 mil: estoura por 5 mil
    assert [m["codigo"] for m in r.get_json()["motivos"]] == ["orcamento"]
    assert r.get_json()["motivos"][0]["valor"] == 5000


# ═════════════════════════ gates de tela (defeitos achados no navegador) ═════════════════════════
from pathlib import Path  # noqa: E402

_JS = (Path(__file__).resolve().parent.parent / "static" / "negociacao" / "negociacao.js").read_text(encoding="utf-8")
_CSS = (Path(__file__).resolve().parent.parent / "static" / "negociacao" / "negociacao.css").read_text(encoding="utf-8")


def test_observador_do_drawer_nao_entra_em_laco():
    """`classList.remove` regrava o atributo mesmo sem mudar nada e redispara o observador: sem a
    checagem, fechar o detalhe congelava a aba (achado no navegador, 18/12/2026)."""
    assert "dr.classList.contains('neg-larga')) dr.classList.remove('neg-larga')" in _JS


def test_elemento_com_display_proprio_respeita_hidden():
    """`display:flex` numa classe anula o atributo `hidden` (o mesmo defeito do botão do chat do
    Compras): a caixa de motivo aparecia sem ninguém clicar."""
    assert ".neg-perda[hidden] { display: none; }" in _CSS.replace(".neg-rodape .btn[hidden], ", "")
    # o botão "Salvar e pedir aval" some quando a negociação já vai ao gestor (achado no print, fase 5)
    assert ".neg-rodape .btn[hidden], .neg-perda[hidden] { display: none; }" in _CSS


def test_quantidade_vai_ao_servidor_em_unidades():
    """A tela digita em caixas, mas o que viaja é `qt_un` = caixas × fator (armadilha do pedido)."""
    assert "F.q[cod].qt = fx > 1 ? n * fx : n;" in _JS
    assert "qt_un: F.q[p.codprod].qt" in _JS
