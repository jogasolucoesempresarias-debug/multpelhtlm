"""Gate do pedido do João Victor de 08/12/2026: "Falta na Matriz".

"Os vendedores só conseguem vender pela filial 3. Porém a logística recebe pela 3 e pela 5 — tanto
que juntamos as filiais 3+5 como padrão. Porém aí não conseguimos ver o que está em cada filial."
O Atacado soma o estoque das duas: item zerado na 3 com saldo na 5 não aparece como zerado.

Regras fechadas com ele:
  · cobertura da filial de venda no giro da UNIDADE (a venda da 7 e da 8 sai fisicamente da 3);
  · entra abaixo de 15 dias (zerado incluso) com saldo no depósito;
  · transferir leva a 30 dias, em caixa fechada, limitado ao saldo do depósito;
  · pedido de compra em aberto NÃO abate (esvaziar o depósito primeiro: estoque mais antigo);
  · relatório diário para a logística (catálogo do e-mail).
"""
from pathlib import Path

import pytest

from estoque import core, queries as Q, relatorios, routes

JS = Path('static/estoque/estoque.js').read_text(encoding='utf-8')


def _p(cod, qtdisp, giro_mes, caixa=12, **kw):
    base = {"codprod": cod, "descricao": f"P{cod}", "fornecedor": "FORN", "codfornec": 113,
            "qtdisp": qtdisp, "giro_mes": giro_mes, "giro_dia": giro_mes / 30.0, "caixa": caixa,
            "qtd_ja_pedida": 0, "qt_transicao": 0, "status_exec": "estoque_ok"}
    base.update(kw)
    return base


def _dep(cod, ger, bloq=0, res=0, fil="5"):
    return {"CODPROD": float(cod), "CODFILIAL": fil, "qtestger": ger, "qtbloq": bloq, "qtreserv": res}


def _roda(prods, origem, gatilho=15, alvo=30):
    n = core.falta_na_filial_venda(prods, origem, gatilho, alvo)
    return n, {p["codprod"]: p for p in prods}


# ─────────────────────── a conta ───────────────────────
def test_zerado_na_venda_com_saldo_no_deposito_entra_e_vai_a_30_dias():
    # unidade: 1.200 un, todas no depósito → a filial de venda está zerada
    n, por = _roda([_p(1, 1200, 600)], [_dep(1, 1200)])
    p = por[1]
    assert n == 1 and p["falta_venda"]
    assert p["disp_venda"] == 0 and p["disp_origem"] == 1200 and p["cob_venda"] == 0
    assert (p["transferir_cx"], p["transferir_un"]) == (50, 600)      # 30 d × 20/dia, em caixas de 12
    assert p["cob_venda_apos"] == 30 and p["transferir_tudo"] is False


def test_o_gatilho_e_estrito_15_dias_nao_entra():
    # 300 un na venda = 15,0 dias → fica de fora; 299 → 14,95 → entra
    _, por = _roda([_p(1, 300 + 500, 600), _p(2, 299 + 500, 600)], [_dep(1, 500), _dep(2, 500)])
    assert not por[1]["falta_venda"] and por[1]["cob_venda"] == 15
    assert por[2]["falta_venda"]


def test_sem_saldo_no_deposito_nao_ha_o_que_transferir():
    _, por = _roda([_p(1, 0, 600)], [])
    assert not por[1]["falta_venda"] and por[1]["disp_origem"] == 0


def test_sem_giro_nao_entra():
    _, por = _roda([_p(1, 500, 0)], [_dep(1, 500)])
    assert not por[1]["falta_venda"] and por[1]["cob_venda"] is None


def test_deposito_curto_manda_tudo_em_caixa_fechada_e_avisa():
    # 100 un no depósito = 8 cx + 4 soltas; precisa de 600
    _, por = _roda([_p(1, 100, 600)], [_dep(1, 100)])
    p = por[1]
    assert (p["transferir_cx"], p["transferir_un"]) == (8, 96) and p["transferir_tudo"]


def test_menos_de_uma_caixa_no_deposito_sai_em_unidades():
    _, por = _roda([_p(1, 7, 600)], [_dep(1, 7)])
    assert por[1]["transferir_cx"] is None and por[1]["transferir_un"] == 7


def test_sem_fator_de_caixa_sai_em_unidades():
    _, por = _roda([_p(1, 1000, 100, caixa=1)], [_dep(1, 1000)])      # precisa de 100 un
    assert por[1]["transferir_cx"] is None and por[1]["transferir_un"] == 100


def test_pedido_em_aberto_NAO_abate_a_transferencia():
    """O João: "continua aparecendo — prioridade zerar a filial 5 primeiro, estará mais antigo"."""
    _, sem = _roda([_p(1, 1200, 600)], [_dep(1, 1200)])
    _, com = _roda([_p(1, 1200, 600, qtd_ja_pedida=5000)], [_dep(1, 1200)])
    assert com[1]["falta_venda"] and com[1]["transferir_un"] == sem[1]["transferir_un"]


def test_avaria_e_reserva_do_deposito_nao_se_transferem():
    # depósito: 100 − 10 avaria − 10 reserva = 80 disponíveis; unidade = 80 → venda zerada
    _, por = _roda([_p(1, 80, 600, caixa=1)], [_dep(1, 100, bloq=10, res=10)])
    assert por[1]["disp_origem"] == 80 and por[1]["disp_venda"] == 0 and por[1]["transferir_un"] == 80


def test_saldo_negativo_no_deposito_entra_na_subtracao_mas_nao_se_transfere():
    # unidade = 90 (venda 100, depósito −10): a venda tem 100, não 90
    _, por = _roda([_p(1, 90, 600)], [_dep(1, -10)])
    assert por[1]["disp_venda"] == 100 and por[1]["disp_origem"] == 0 and not por[1]["falta_venda"]


def test_todos_os_itens_recebem_os_campos_mesmo_fora_da_lista():
    _, por = _roda([_p(1, 5000, 600), _p(2, 0, 0)], [])
    assert por[1]["disp_venda"] == 5000 and por[1]["falta_venda"] is False
    assert por[2]["cob_venda"] is None


def test_varias_origens_somam():
    _, por = _roda([_p(1, 60, 600, caixa=1)], [_dep(1, 40, fil="5"), _dep(1, 20, fil="10")])
    assert por[1]["disp_origem"] == 60 and por[1]["transferir_un"] == 60


# ─────────────────────── a consulta ───────────────────────
def test_query_so_traz_as_origens_com_saldo():
    q = Q.q_estoque_origem(["5"])
    assert 'PCEST[CODFILIAL] IN {"5"}' in q and '"3"' not in q
    assert "[qtestger] <> 0" in q
    assert Q.q_estoque_origem([]) is None


# ─────────────────────── a unidade ───────────────────────
@pytest.fixture
def app_ctx():
    import server  # noqa: F401 — registra o blueprint
    from server import app
    return app


def test_so_o_atacado_tem_filial_de_venda(app_ctx):
    with app_ctx.test_request_context("/estoque/api/snapshot?unidade=atacado"):
        assert routes._filial_venda() == ("3", ["5"])
    for u in ("am", "ac", "jid", "todas"):
        with app_ctx.test_request_context(f"/estoque/api/snapshot?unidade={u}"):
            assert routes._filial_venda() == (None, [])


def test_unidades_json_sem_a_chave_desliga_sem_erro(app_ctx, monkeypatch):
    """A demo sobrescreve as unidades por env: sem `filial_venda`, a lista some da tela."""
    monkeypatch.setattr(routes, "UNIDADES", {"atacado": {"nome": "A", "estoque": ["3", "5"], "venda": ["3"]}})
    with app_ctx.test_request_context("/estoque/api/snapshot?unidade=atacado"):
        assert routes._filial_venda() == (None, [])
        assert routes._aplicar_falta_venda([_p(1, 0, 600)], {}) == {"ativo": False}


def test_consulta_que_falha_avisa_em_vez_de_mostrar_lista_vazia(app_ctx, monkeypatch):
    def _quebra(f):
        raise RuntimeError("BI fora")
    monkeypatch.setattr(routes, "_estoque_origem", _quebra)
    with app_ctx.test_request_context("/estoque/api/snapshot?unidade=atacado"):
        info = routes._aplicar_falta_venda([_p(1, 0, 600)], {})
    assert info["ativo"] is False and info["indisponivel"] is True


def test_base_enderecada_desliga(app_ctx):
    with app_ctx.test_request_context("/estoque/api/snapshot?unidade=atacado"):
        info = routes._aplicar_falta_venda([], {"base_estoque": "endereco"})
    assert info["ativo"] is False and "endere" in info["motivo"]


def test_bloco_do_payload(app_ctx, monkeypatch):
    monkeypatch.setattr(routes, "_estoque_origem", lambda f: [_dep(1, 1200)])
    prods = [_p(1, 1200, 600)]
    with app_ctx.test_request_context("/estoque/api/snapshot?unidade=atacado"):
        info = routes._aplicar_falta_venda(prods, {})
    assert info["ativo"] and info["n"] == 1 and info["filial_venda"] == "3" and info["origem"] == ["5"]
    assert info["nome_venda"] == "Matriz" and (info["gatilho"], info["alvo"]) == (15, 30)


# ─────────────────────── export / e-mail ───────────────────────
def _export(app_ctx, monkeypatch, produtos, qs=""):
    monkeypatch.setattr(routes, "_build_produtos", lambda *a, **k: (produtos, {}, ["3", "5"]))
    with app_ctx.test_request_context(f"/estoque/api/export/falta_venda.xlsx?{qs}"):
        return routes._export_data("falta_venda")


def test_export_so_a_lista_do_mais_perto_de_zerar(app_ctx, monkeypatch):
    prods = [_p(1, 200 + 1000, 600), _p(2, 1000, 300), _p(3, 1000, 900), _p(4, 9000, 600)]
    core.falta_na_filial_venda(prods, [_dep(c, 1000) for c in (1, 2, 3, 4)], 15, 30)
    cols, linhas = _export(app_ctx, monkeypatch, prods)
    # 2 e 3 zerados (o de maior giro primeiro), depois o 1 com 10 dias; o 4 tem 400 dias
    assert [l["codprod"] for l in linhas] == [3, 2, 1]
    assert "transferir_cx" in cols and "transferir_un_sem_fator" in cols and "cob_venda" in cols


def test_cada_linha_preenche_caixa_OU_unidade(app_ctx, monkeypatch):
    prods = [_p(1, 1200, 600), _p(2, 1000, 100, caixa=1)]
    core.falta_na_filial_venda(prods, [_dep(1, 1200), _dep(2, 1000)], 15, 30)
    _, linhas = _export(app_ctx, monkeypatch, prods)
    por = {l["codprod"]: l for l in linhas}
    assert por[1]["transferir_cx"] == 50 and por[1]["transferir_un_sem_fator"] is None
    assert por[2]["transferir_cx"] is None and por[2]["transferir_un_sem_fator"] == 100


def test_export_honra_o_filtro_do_topo(app_ctx, monkeypatch):
    prods = [_p(1, 1200, 600, codfornec=113), _p(2, 1200, 600, codfornec=999)]
    core.falta_na_filial_venda(prods, [_dep(1, 1200), _dep(2, 1200)], 15, 30)
    _, linhas = _export(app_ctx, monkeypatch, prods, "fornec=113")
    assert [l["codprod"] for l in linhas] == [1]


def test_pdf_sai(app_ctx, monkeypatch):
    prods = [_p(1, 1200, 600), _p(2, 7, 600)]
    core.falta_na_filial_venda(prods, [_dep(1, 1200), _dep(2, 7)], 15, 30)
    with app_ctx.test_request_context("/estoque/api/export/falta_venda.pdf"):
        _, linhas = _export(app_ctx, monkeypatch, prods)
        assert routes._gerar_pdf("falta_venda", linhas)[:4] == b"%PDF"


def test_entra_no_catalogo_do_email():
    assert "falta_venda" in relatorios.VIEWS
    assert "falta_venda" in routes._PDF_COLS and "falta_venda" in routes._PDF_TITULO


# ─────────────────────── a tela ───────────────────────
def test_a_aba_estoque_zerado_tem_a_segunda_lista():
    corpo = JS[JS.index('function renderEstoqueZero('):JS.index('const QUAL_CHK=')]
    assert "${exportBtns('falta_venda')}" in corpo
    assert "S.cli.ezLista" in corpo and "'ez_falta'" in corpo
    # os cards ficam: os dois caminhos passam pelo MESMO innerHTML
    assert corpo.count("$('#v-estoque_zero').innerHTML") == 1


def test_filtro_de_status_nao_recorta_o_export_da_falta():
    corpo = JS[JS.index('function exportQS('):JS.index('function exportBtns(')]
    assert "f.ezLista!=='falta'" in corpo
