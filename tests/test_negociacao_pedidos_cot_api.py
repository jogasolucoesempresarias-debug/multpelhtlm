"""Pedidos da cotação pela API (PLANO-COTACOES fase D).

- liberar gera UM pedido por fornecedor contemplado, como pedido da plataforma (origem COTACAO);
  liberar de novo (ou gerar de novo) nunca duplica;
- e-mail: teste NUNCA envia de verdade — sem RESEND_API_KEY fica "falhou: não configurado"; com o
  envio simulado, reenviar usa o MESMO pedido (mesmo número);
- o PDF sai; ligar ao pedido do ERP tira o pedido dos pendentes do Orçamento (não conta duas vezes).
"""
from datetime import date, timedelta

from negociacao import core
from tests.test_negociacao_apuracao_api import _cotacao_respondida, _limpar
from tests.test_negociacao_fase3 import COMP, entrar, erp  # noqa: F401


def _limpar_pedidos():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("""DELETE FROM estoque_pedido_itens WHERE pedido_id IN (SELECT id FROM estoque_pedidos WHERE cotacao_id IN
                         (SELECT id FROM neg_cotacao WHERE titulo LIKE 'TESTE COT%%'))""")
        cur.execute("DELETE FROM estoque_pedidos WHERE cotacao_id IN (SELECT id FROM neg_cotacao WHERE titulo LIKE 'TESTE COT%%')")


def test_liberar_gera_pedidos_uma_vez_e_o_email_nao_sai_sem_chave(client, erp, entrar, monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    entrar("ped-c@teste.local", codcomprador=COMP)
    cid = _cotacao_respondida(client)
    _limpar_pedidos()
    url = f"/negociacao/api/cotacoes/{cid}"
    client.post(url + "/apurar", json={"encerrar": True})
    entrar("ped-g@teste.local", gestor=True)                     # gestor libera direto (sem aval)
    r = client.post(url + "/liberar").get_json()
    assert r["status"] == "liberada" and r["emails"][0]["enviado"] is False
    assert "não configurado" in r["emails"][0]["info"], "sem chave: nada é enviado de verdade"
    j = client.get(url).get_json()
    assert [p["n_pedido"] for p in j["pedidos"]] == [f"C{cid}-1"]
    pe = j["pedidos"][0]
    assert pe["valor_nf"] == 360.0 and pe["email_status"] == "falhou"
    assert client.post(url + "/liberar").status_code == 409
    from negociacao import pedidos as P, store
    cot = store.cotacao_obter(cid)
    alt = store.apuracao_obter(cid)["resultado"]["alternativas"][0]
    assert store.gerar_pedidos(cid, P.montar(cot, alt)) == [pe["id"]], "gerar de novo devolve o que já existe"
    # pedido da plataforma: origem COTACAO, itens em unidades, pendente no Orçamento do mês
    from estoque import store as ES
    pend = [x for x in ES.pedidos_pendentes(date.today().isoformat()[:7]) if x["id"] == pe["id"]]
    assert pend and pend[0]["origem"] == "COTACAO" and pend[0]["cotacao_id"] == cid
    itens = ES.pedido_itens(pe["id"])
    assert sorted(float(i["qtd"]) for i in itens) == [12.0, 20.0]
    # a embalagem do fornecedor (para o PDF) vem da alternativa escolhida, item a item
    emb_alt = {str(i["codprod"]): i.get("emb_qt") for f in alt["fornecedores"] for i in f["itens"]}
    emb_ped = {str(i["codprod"]): i["emb_qt"] for i in store.pedidos_da_cotacao(cid)[0]["itens"]}
    assert emb_ped == emb_alt
    # o PDF sai
    pdf = client.get(f"{url}/pedidos/{pe['id']}.pdf")
    assert pdf.status_code == 200 and pdf.data[:4] == b"%PDF"
    # reenviar com o envio simulado: o MESMO pedido
    enviados = []
    monkeypatch.setattr(P, "enviar_email", lambda para, assunto, html, anexos: (enviados.append((para, assunto)) or True, "msg-1"))
    assert client.post(f"{url}/pedidos/{pe['id']}/reenviar").status_code == 200
    assert enviados and f"C{cid}-1" in enviados[0][1]
    j = client.get(url).get_json()
    assert len(j["pedidos"]) == 1 and j["pedidos"][0]["email_status"] == "enviado" and j["pedidos"][0]["email_tentativas"] == 2
    # voltou do ERP: ligado, sai dos pendentes do Orçamento
    assert client.post(f"{url}/pedidos/{pe['id']}/erp", json={"numped": 0}).status_code == 400
    assert client.post(f"{url}/pedidos/{pe['id']}/erp", json={"numped": 556677}).status_code == 200
    assert not [x for x in ES.pedidos_pendentes(date.today().isoformat()[:7]) if x["id"] == pe["id"]]
    assert client.get(url).get_json()["pedidos"][0]["no_erp"] == {"numped": 556677, "estado": "confirmado"}
    _limpar_pedidos()
    _limpar()
