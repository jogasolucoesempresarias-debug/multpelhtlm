"""Apuração da cotação (PLANO-COTACOES fase C) — os testes de aceite da especificação, ao pé da letra.

- Quantidade insuficiente: oferta de 80 de 100 é descartada para o item, mesmo a mais barata.
- Frete muda o vencedor: R$ 530 sem frete vence R$ 510 com R$ 30 de frete.
- Empate: duas combinações com a mesma cobertura e o mesmo custo aparecem para escolha.
- Redistribuição: A não atinge o mínimo sozinho; o item vai para B, que fica com R$ 560 + R$ 40.
- Mínimo só com mercadorias: R$ 480 de mercadoria + R$ 40 de frete NÃO atinge R$ 500.
- Primeiro a cobertura, depois o custo. Sem solver, o passo a passo de reserva, marcado "aproximado".
"""
import builtins

import pytest

from negociacao import apuracao


def _cot(itens, propostas):
    """itens = {id: qt}; propostas = {forn_id: dict(nome, minimo, frete, sem_frete, precos={item: total})}.
    O preço por unidade sai do total (embalagem 1, disponível = tudo, salvo 'disp')."""
    its = [{"id": i, "codprod": 1000 + i, "descricao": f"ITEM {i}", "qt_un": q} for i, q in itens.items()]
    fs, ps = [], []
    for fid, p in propostas.items():
        fs.append({"id": fid, "codfornec": 500 + fid, "fornecedor": p["nome"], "pedido_minimo": p.get("minimo", 0),
                   "frete": p.get("frete"), "sem_frete": p.get("sem_frete", p.get("frete") in (None, 0))})
        for i, total in p["precos"].items():
            ps.append({"cot_forn_id": fid, "item_id": i, "preco_un": total / itens[i], "emb_qt": 1,
                       "disponivel_emb": p.get("disp", {}).get(i)})
    return its, fs, ps


def _quem(res, alt=0):
    return {int(i): f for i, f in res["alternativas"][alt]["alocacao"].items()}


def test_quantidade_insuficiente_nao_concorre():
    its, fs, ps = _cot({1: 100}, {1: {"nome": "BARATO", "precos": {1: 90}, "disp": {1: 80}},
                                  2: {"nome": "OK", "precos": {1: 120}}})
    r = apuracao.apurar(its, fs, ps)
    assert _quem(r) == {1: 2} and r["metodo"] == "otimo"


def test_frete_muda_o_vencedor():
    its, fs, ps = _cot({1: 10}, {1: {"nome": "SEM FRETE", "precos": {1: 530}, "sem_frete": True},
                                 2: {"nome": "COM FRETE", "precos": {1: 510}, "frete": 30}})
    r = apuracao.apurar(its, fs, ps)
    a = r["alternativas"][0]
    assert _quem(r) == {1: 1} and a["total"] == 530.0 and a["frete"] == 0.0


def test_empate_vai_para_o_comprador():
    its, fs, ps = _cot({1: 10}, {1: {"nome": "A", "precos": {1: 100}}, 2: {"nome": "B", "precos": {1: 100}}})
    r = apuracao.apurar(its, fs, ps)
    assert r["empate"] is True and len(r["alternativas"]) == 2
    assert {_quem(r, 0)[1], _quem(r, 1)[1]} == {1, 2}, "nenhuma sai sozinha como vencedora"


def test_exemplo_da_redistribuicao():
    # mínimo de R$ 500 nos dois. A seria o mais barato no item 9 (R$ 100), mas não tem outros itens;
    # B já tem R$ 450 em mercadorias e oferta o item 9 por R$ 110 com a quantidade inteira.
    its, fs, ps = _cot({1: 10, 2: 10, 9: 10}, {
        1: {"nome": "A", "minimo": 500, "frete": 30, "precos": {9: 100}},
        2: {"nome": "B", "minimo": 500, "frete": 40, "precos": {1: 200, 2: 250, 9: 110}}})
    r = apuracao.apurar(its, fs, ps)
    a = r["alternativas"][0]
    assert _quem(r) == {1: 2, 2: 2, 9: 2}
    b = a["fornecedores"][0]
    assert (b["mercadorias"], b["frete"], b["total"]) == (560.0, 40.0, 600.0)
    assert a["redistribuidos"] and a["redistribuidos"][0]["de"] == "A" and "mínimo" in a["redistribuidos"][0]["texto"]
    assert a["pendencias"] == []


def test_minimo_so_com_mercadorias():
    # B tem R$ 480 em mercadorias e R$ 40 de frete: total R$ 520, mas NÃO atinge o mínimo de R$ 500
    its, fs, ps = _cot({1: 10, 2: 10}, {2: {"nome": "B", "minimo": 500, "frete": 40, "precos": {1: 230, 2: 250}}})
    r = apuracao.apurar(its, fs, ps)
    a = r["alternativas"][0]
    assert a["atendidos"] == 0 and len(a["pendencias"]) == 2
    assert "pedido mínimo" in a["pendencias"][0]["motivo"], "pendência em vez de pedido abaixo do mínimo"


def test_primeiro_cobertura_depois_custo():
    # Só A atende os dois itens; B é mais barato no item 1 mas, sozinho, não atinge o mínimo dele.
    its, fs, ps = _cot({1: 10, 2: 10}, {1: {"nome": "A", "precos": {1: 300, 2: 300}},
                                        2: {"nome": "B", "minimo": 400, "precos": {1: 200}}})
    r = apuracao.apurar(its, fs, ps)
    assert _quem(r) == {1: 1, 2: 1} and r["alternativas"][0]["total"] == 600.0


def test_frete_por_pedido_conta_uma_vez():
    its, fs, ps = _cot({1: 10, 2: 10, 3: 10}, {1: {"nome": "A", "frete": 50, "precos": {1: 100, 2: 100, 3: 100}}})
    a = apuracao.apurar(its, fs, ps)["alternativas"][0]
    assert a["frete"] == 50.0 and a["total"] == 350.0


def test_motivo_das_pendencias():
    its, fs, ps = _cot({1: 100, 2: 10}, {1: {"nome": "A", "precos": {1: 90}, "disp": {1: 80}}})
    a = apuracao.apurar(its, fs, ps)["alternativas"][0]
    mot = {p["item_id"]: p["motivo"] for p in a["pendencias"]}
    assert mot == {1: "A: só tem 80 de 100", 2: "ninguém cotou"}


def test_sem_solver_usa_o_passo_a_passo(monkeypatch):
    real = builtins.__import__

    def sem_pulp(name, *a, **k):
        if name == "pulp":
            raise ImportError("sem pulp")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", sem_pulp)
    its, fs, ps = _cot({1: 10, 2: 10, 9: 10}, {
        1: {"nome": "A", "minimo": 500, "frete": 30, "precos": {9: 100}},
        2: {"nome": "B", "minimo": 500, "frete": 40, "precos": {1: 200, 2: 250, 9: 110}}})
    r = apuracao.apurar(its, fs, ps)
    assert r["metodo"] == "aproximado" and _quem(r) == {1: 2, 2: 2, 9: 2}
