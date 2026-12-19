"""Análise da oportunidade (PLANO-COTACOES §7.2): conta pura, com o exemplo da especificação."""
from datetime import date, timedelta

import pytest

from negociacao import oportunidade as O

HOJE = date(2026, 12, 18)


def _of(**k):
    """Lote de 100 un a R$ 6,40 + R$ 60 de frete (o exemplo da especificação)."""
    return {"codprod": 1, "emb_qt": 10, "qt_emb": 10, "preco_emb": 64.0, "sem_frete": False, "frete": 60.0,
            "validade": HOJE + timedelta(days=10), "status": "nova", **k}


def _prod(**k):
    return {"qtdisp": 40, "giro_dia": 5, "preco_venda": 10.0, "custo_ult_ent": 7.5, "qtd_ja_pedida": 0, **k}


def _codigos(a):
    return [s["codigo"] for s in a["sinais"]]


def test_exemplo_da_especificacao():
    a = O.analisar(_of(), _prod(), 20, HOJE)
    assert (a["cobertura_atual"], a["cobertura_com"]) == (8, 28)
    assert a["custo_un"] == 7.0 and a["margem_pct"] == 30.0
    assert "excesso" in _codigos(a), "28 dias contra o limite de 20"
    assert "excesso" not in _codigos(O.analisar(_of(), _prod(), 45, HOJE))


def test_sem_giro_e_dados_faltando_nao_inventam_numero():
    a = O.analisar(_of(), _prod(giro_dia=0, preco_venda=None, custo_ult_ent=None), 20, HOJE)
    assert a["cobertura_atual"] is None and a["cobertura_com"] is None and a["margem_pct"] is None
    assert {"sem_giro", "sem_custo", "sem_venda"} <= set(_codigos(a))
    a = O.analisar(_of(codprod=None), None, 20, HOJE)
    assert a["sem_analise"] and a["total"] == 700.0 and "cobertura_com" not in a


def test_cobertura_arredonda_para_cima_e_pedido_aberto_e_cenario_separado():
    a = O.analisar(_of(), _prod(qtdisp=41, qtd_ja_pedida=50), 30, HOJE)
    assert (a["cobertura_atual"], a["cobertura_com"], a["cobertura_com_aberto"]) == (9, 29, 39)
    assert "excesso" not in _codigos(a) and "excesso_aberto" in _codigos(a)
    assert O.analisar(_of(), _prod(qtdisp=-3), 30, HOJE)["cobertura_atual"] == 0


def test_custo_com_frete_contra_a_referencia():
    a = O.analisar(_of(), _prod(custo_ult_ent=6.5), 45, HOJE)
    assert "custo_acima" in _codigos(a), "R$ 6,40 parece menor, mas com o frete são R$ 7,00"
    assert "custo_abaixo" in _codigos(O.analisar(_of(sem_frete=True), _prod(custo_ult_ent=6.5), 45, HOJE))
    # sem última entrada, compara com o custo do cadastro — a mesma referência da negociação criada no aceite
    a = O.analisar(_of(), _prod(custo_ult_ent=None, custo_unit=8.0), 45, HOJE)
    assert (a["custo_ref"], a["custo_ref_fonte"]) == (8.0, "cadastro")
    assert "do custo do cadastro" in next(s["texto"] for s in a["sinais"] if s["codigo"] == "custo_abaixo")


def test_validade():
    assert "vence_logo" in _codigos(O.analisar(_of(validade=HOJE), _prod(), 45, HOJE)), "no último dia ainda vale"
    assert O.situacao(_of(validade=HOJE), HOJE) == "nova"
    ontem = _of(validade=HOJE - timedelta(days=1))
    assert O.situacao(ontem, HOJE) == "vencida" and "vencida" in _codigos(O.analisar(ontem, _prod(), 45, HOJE))
    assert O.situacao({**ontem, "status": "aceita"}, HOJE) == "aceita"


def test_mudou_so_avisa_do_que_nao_foi_visto():
    s = O.analisar(_of(), _prod(), 20, HOJE)["sinais"]
    assert [x["codigo"] for x in O.mudou([], s)] == ["excesso"], "o sinal bom não trava"
    assert O.mudou(["excesso"], s) == []


def test_validar_oferta():
    bom = {"emb_qt": "12", "qt_emb": 10, "preco_emb": "54,00", "frete": "60", "prazo_dias": 3,
           "validade": (HOJE + timedelta(days=5)).isoformat()}
    of = O.validar_oferta(bom, HOJE)
    assert O.totais(of) == {"qt_un": 120, "mercadorias": 540.0, "frete": 60.0, "total": 600.0, "preco_un": 4.5, "custo_un": 5.0}
    assert O.validar_oferta({**bom, "frete": "", "sem_frete": True}, HOJE)["frete"] == 0
    for ruim in ({"emb_qt": 0}, {"emb_qt": 1.5}, {"qt_emb": "abc"}, {"preco_emb": 0}, {"preco_emb": "inf"}, {"preco_emb": True},
                 {"frete": ""}, {"frete": -1}, {"prazo_dias": None}, {"validade": ""},
                 {"validade": (HOJE - timedelta(days=1)).isoformat()}, {"validade": (HOJE + timedelta(days=400)).isoformat()}):
        with pytest.raises(ValueError):
            O.validar_oferta({**bom, **ruim}, HOJE)
