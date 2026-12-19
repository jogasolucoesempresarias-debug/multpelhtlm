"""Apuração pela API (PLANO-COTACOES fase C): encerrar, apurar, escolher no empate e liberar.

- com a cotação ainda aberta, apurar exige a decisão explícita de encerrar antes da hora;
- encerrada pela hora, a apuração sai sozinha quando o comprador abre a cotação;
- liberar passa pela MESMA regra de aval da Negociação: acima da alçada do comprador vai ao gestor,
  que vê no "Precisa de você" e libera; depois de liberada, ninguém refaz nem troca a opção.
"""
from datetime import timedelta

from negociacao import core
from tests.test_negociacao_fase3 import COMP, FORN_A, FORN_B, PROD1, PROD2, entrar, erp  # noqa: F401


def _limpar():
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM neg_fornecedor WHERE codfornec IN (%s, %s)", (FORN_A, FORN_B))
        cur.execute("DELETE FROM neg_comprador WHERE codcomprador = %s", (COMP,))
        cur.execute("""DELETE FROM neg_cotacao_apuracao WHERE cotacao_id IN
                         (SELECT id FROM neg_cotacao WHERE titulo LIKE 'TESTE COT%%')""")


def _cotacao_respondida(client, alcada=None):
    """Cotação com A respondendo os dois itens e B só o 1º, mais caro."""
    from negociacao import store
    _limpar()
    if alcada is not None:
        store.salvar_alcada(COMP, alcada, False, None)
    enc = (core.agora_brt() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    r = client.post("/negociacao/api/cotacoes", json={
        "titulo": "TESTE COT apuracao", "encerra_em": enc,
        "itens": [{"codprod": PROD1, "qt_un": 12}, {"codprod": PROD2, "qt_un": 20}],
        "fornecedores": [{"codfornec": FORN_A, "pedido_minimo": 0}, {"codfornec": FORN_B, "pedido_minimo": 0}]}).get_json()
    tok = {l["codfornec"]: l["url"].rsplit("/", 1)[1] for l in r["links"]}
    its = client.get(f"/cotacao/{tok[FORN_A]}/dados").get_json()["itens"]
    client.post(f"/cotacao/{tok[FORN_A]}", json={"sem_frete": True, "itens": [
        {"item_id": its[0]["id"], "emb_qt": 6, "preco_emb": 120, "disponivel_emb": 2},
        {"item_id": its[1]["id"], "emb_qt": 10, "preco_emb": 60, "disponivel_emb": 2}]})
    client.post(f"/cotacao/{tok[FORN_B]}", json={"frete": 10, "itens": [
        {"item_id": its[0]["id"], "emb_qt": 1, "preco_emb": 25, "disponivel_emb": 12}]})
    return r["id"]


def test_apurar_exige_encerrar_e_apura_sozinha_depois_da_hora(client, erp, entrar):
    entrar("apu-a@teste.local", codcomprador=COMP)
    cid = _cotacao_respondida(client)
    url = f"/negociacao/api/cotacoes/{cid}"
    assert client.get(url).get_json()["apuracao"] is None, "aberta: nada de apuração"
    assert client.post(url + "/apurar", json={}).status_code == 409, "aberta: só com a decisão de encerrar"
    from negociacao import store
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao SET encerra_em = now() - interval '1 minute' WHERE id = %s", (cid,))
    j = client.get(url).get_json()
    a = j["apuracao"]
    alt = a["resultado"]["alternativas"][0]
    assert a["status"] == "apurada" and alt["atendidos"] == 2, "passou da hora: a apuração sai ao abrir"
    assert [f["fornecedor"] for f in alt["fornecedores"]] == ["FORN A COTACAO"]
    assert alt["total"] == 360.0, "2 caixas de 6 × R$ 120 + 2 de 10 × R$ 60; B (R$ 300 + R$ 10 de frete) perde"
    assert j["cotacao"]["status"] == "encerrada" and a["pode_liberar"] is True
    _limpar()


def test_liberar_vai_ao_gestor_acima_da_alcada(client, erp, entrar):
    entrar("apu-b@teste.local", codcomprador=COMP)
    cid = _cotacao_respondida(client, alcada=100)
    url = f"/negociacao/api/cotacoes/{cid}"
    client.post(url + "/apurar", json={"encerrar": True})
    a = client.get(url).get_json()["apuracao"]
    assert a["vai_ao_gestor"] is True and "alçada" in a["motivos"][0]["texto"]
    r = client.post(url + "/liberar").get_json()
    assert r["status"] == "aguardando_gestor"
    assert client.post(url + "/liberar").status_code == 403 or \
        client.get(url).get_json()["apuracao"]["status"] == "aguardando_gestor", "o comprador não se autolibera"
    entrar("apu-g@teste.local", gestor=True)
    painel = client.get("/negociacao/api/painel").get_json()
    item = next(x for x in painel["precisa"] if x["tipo"] == "cotacao_aval")
    assert item["cotacao_id"] == cid and item["valor"] == 360.0
    assert client.post(url + "/liberar").get_json()["status"] == "liberada"
    a = client.get(url).get_json()["apuracao"]
    assert a["status"] == "liberada" and a["liberado_nome"] and a["pode_mexer"] is False
    assert client.post(url + "/apurar", json={}).status_code == 409, "liberada: não refaz"
    assert client.post(url + "/escolher", json={"alternativa": 0}).status_code == 409
    _limpar()


def test_empate_e_escolha(client, erp, entrar):
    entrar("apu-c@teste.local", codcomprador=COMP)
    from negociacao import store
    _limpar()
    enc = (core.agora_brt() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    r = client.post("/negociacao/api/cotacoes", json={
        "titulo": "TESTE COT empate", "encerra_em": enc, "itens": [{"codprod": PROD1, "qt_un": 6}],
        "fornecedores": [{"codfornec": FORN_A, "pedido_minimo": 0}, {"codfornec": FORN_B, "pedido_minimo": 0}]}).get_json()
    tok = {l["codfornec"]: l["url"].rsplit("/", 1)[1] for l in r["links"]}
    for cf in (FORN_A, FORN_B):
        it = client.get(f"/cotacao/{tok[cf]}/dados").get_json()["itens"][0]["id"]
        client.post(f"/cotacao/{tok[cf]}", json={"sem_frete": True, "itens": [{"item_id": it, "emb_qt": 6, "preco_emb": 100}]})
    url = f"/negociacao/api/cotacoes/{r['id']}"
    a = client.post(url + "/apurar", json={"encerrar": True}).get_json()["apuracao"]
    assert a["resultado"]["empate"] is True and len(a["resultado"]["alternativas"]) == 2
    assert client.post(url + "/escolher", json={"alternativa": 5}).status_code == 400
    assert client.post(url + "/escolher", json={"alternativa": 1}).status_code == 200
    assert client.get(url).get_json()["apuracao"]["escolhida"] == 1
    _limpar()
    store.log(None, "teste", {})
