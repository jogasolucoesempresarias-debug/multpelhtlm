"""Demo de SUPERMERCADO: cotações, pedidos da cotação, ofertas e contato do portal de exemplo.

Roda depois das negociações de exemplo (chamado pelo `seed_mercado_demo.py`, no 1º deploy). Uma
história de cada tipo, para cada tela abrir com o que mostrar:
  · cotação ABERTA (encerra em 2 dias): dois responderam, um abriu o link e o fornecedor do contato
    do portal ainda não respondeu — dá para responder ao vivo;
  · cotação ENCERRADA e apurada, esperando o comprador liberar, com item que mudou de fornecedor
    porque o mais barato não atingia o pedido mínimo;
  · cotação esperando o AVAL do gestor (passa da alçada);
  · cotação LIBERADA na semana passada, com os pedidos gerados;
  · quatro ofertas: boa, com estoque demais, descrita em texto (sem produto ligado) e uma recusada.
Tudo passa pelas MESMAS funções do módulo (validação da proposta, apuração, pedido).

`DEMO_FORNECEDOR_EMAIL`: e-mail de quem apresenta. É com ele que se entra no portal como fornecedor, e é
o único que recebe os e-mails dos fornecedores de exemplo. Sem a env, o contato fica com um endereço
inválido de propósito: a demo NUNCA escreve para um fornecedor de mentira.

⚠️ Mesmas travas do seed_mercado_demo (DEMO_SEED=1 e banco com "demo" no nome): quem chama confere.
"""
import json
import os
from datetime import datetime, timedelta

CHAVE = "demo_cotacoes"              # ids do que foi criado aqui: só isto anda com a data
EMAIL_INVALIDO = "fornecedor@exemplo.invalid"


def _email():
    return os.getenv("DEMO_FORNECEDOR_EMAIL", "").strip().lower()


def apagar(cur):
    """Tudo das cotações e ofertas, na ordem das chaves estrangeiras (para o `--refazer`)."""
    cur.execute("""
        DELETE FROM estoque_pedido_itens WHERE pedido_id IN (SELECT id FROM estoque_pedidos WHERE origem = 'COTACAO');
        DELETE FROM estoque_pedidos WHERE origem = 'COTACAO';
        DELETE FROM neg_oportunidade; DELETE FROM neg_cotacao_apuracao; DELETE FROM neg_cotacao_envio;
        DELETE FROM neg_cotacao_preco; DELETE FROM neg_cotacao_forn; DELETE FROM neg_cotacao_item; DELETE FROM neg_cotacao;""")
    cur.execute("DELETE FROM neg_config WHERE chave = %s", (CHAVE,))


def _hora(dia, h, m=0):
    from negociacao import core
    return datetime(dia.year, dia.month, dia.day, h, m, tzinfo=core.BRT)


def _criar(store, titulo, comprador, uid, itens, forns, criado, encerra, obs=None, prazo_max=None):
    """Cotação com os convites. `itens`: [(produto, caixas)]; `forns`: [(cod, nome, mínimo)]."""
    cid, _tok = store.cotacao_criar(
        {"titulo": titulo, "codcomprador": comprador[0], "comprador": comprador[1], "unidade": "todas", "prazo": encerra.date(),
         "encerra_em": encerra, "codfilial": "3", "prazo_max_dias": prazo_max, "obs": obs},
        [{"codprod": p["codprod"], "descricao": p["descricao"], "qt_un": cx * p["qtunitcx"], "qtunitcx": p["qtunitcx"],
          "custo_ref": round(p["custo"], 4), "preco_venda": round(p["preco"], 4)} for p, cx in itens],
        [(c, n, m, _email() or None) for c, n, m in forns], uid)
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao SET criado_em = %s WHERE id = %s", (criado, cid))
        cur.execute("UPDATE neg_cotacao_forn SET link_gerado_em = %s WHERE cotacao_id = %s", (criado, cid))
    return cid


def _responder(store, cid, codfornec, fatores, quando, caixas=None, **cab):
    """Proposta do fornecedor: preço = custo × fator, por caixa fechada. Fator None = não atende."""
    from negociacao import core
    cot = store.cotacao_obter(cid)
    forn = next(f for f in cot["fornecedores"] if f["codfornec"] == codfornec)
    linhas = []
    for it, f in zip(cot["itens"], fatores):
        if f is None:
            linhas.append({"item_id": it["id"], "nao_atende": True})
            continue
        cx = int(float(it["qtunitcx"] or 1))
        pedidas = -(-int(float(it["qt_un"])) // cx)
        linhas.append({"item_id": it["id"], "emb_qt": cx, "preco_emb": round(float(it["custo_ref"]) * f * cx, 2),
                       "disponivel_emb": caixas if caixas is not None else pedidas + 20})
    dia = quando.date()
    itens, c2 = core.validar_proposta({"itens": linhas, "validade": (dia + timedelta(days=20)).isoformat(), **cab},
                                      [it["id"] for it in cot["itens"]], dia)
    store.cotacao_salvar_proposta(forn["id"], itens, c2, origem="portal")
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao_forn SET aberto_em = %s, respondido_em = %s WHERE id = %s",
                    (quando - timedelta(minutes=14), quando, forn["id"]))


def _apurar(store, cid, encerrou, uid):
    from negociacao import apuracao, core
    cot = store.cotacao_obter(cid)
    res = apuracao.apurar(cot["itens"], cot["fornecedores"], cot["precos"], core.TETO_SOBRA_PCT, cot.get("prazo_max_dias"),
                          encerrou.date())
    store.apuracao_salvar(cid, res, uid)
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao_apuracao SET apurado_em = %s WHERE cotacao_id = %s", (encerrou, cid))
        cur.execute("UPDATE neg_cotacao SET encerrada_em = %s WHERE id = %s", (encerrou, cid))
    return res["alternativas"][0]


def _giro(cur, codprods):
    """{codprod: (estoque, giro por dia)} na Loja Centro (filial 3)."""
    cur.execute("""SELECT codprod, qtestger, (qtvendmes1 + qtvendmes2 + qtvendmes3) / 90.0 FROM pcest
                    WHERE trim(codfilial) = '3' AND codprod = ANY(%s)""", (codprods,))
    return {r[0]: (float(r[1] or 0), float(r[2] or 0)) for r in cur.fetchall()}


def semear(hoje, comps, produtos, login, gestor, alcadas):
    """`comps`: [(cod, nome)] dos 4 setores; `produtos`: {codcomprador: {codfornec: {fornecedor, itens}}}.
    Só semeia base sem cotação. → (cotações, pedidos, ofertas)."""
    from negociacao import core, pedidos as P, store
    from portal import store as PS
    PS.garantir()
    store.garantir()
    merc, perec = comps[0], comps[3]

    def grandes(cod, n):
        L = sorted(produtos[cod].items(), key=lambda kv: (-len(kv[1]["itens"]), kv[0]))[:n]
        return [(k, v["fornecedor"], v["itens"]) for k, v in L]

    A, B, C, D = grandes(merc[0], 4)                           # A = o fornecedor do contato do portal
    if "agendamento" in [m.strip() for m in os.getenv("MODULOS", "").split(",")]:
        # ANTES de sair pela base já semeada: a agenda de exemplo é refeita a cada implantação, e estas entregas são dela
        with store._conn() as c, c.cursor() as cur:
            print(f"  entregas a marcar: {entregas(cur, hoje, [A, B], [C, D], merc[0])} pedido(s) em aberto")
    with store._conn() as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM neg_cotacao")
        if cur.fetchone()[0]:
            contato(None)
            return 0, 0, 0
    X, Y, Z = grandes(perec[0], 3)
    uid_m, uid_p = login.get(merc[0], (None,))[0], login.get(perec[0], (None,))[0]
    dia = lambda n: hoje + timedelta(days=n)                    # noqa: E731
    f3 = lambda f, m: (f[0], f[1], m)                           # noqa: E731
    cots = []

    def caixas_para(p, valor):                                  # quantidade que dá mais ou menos este valor
        return max(1, round(valor / (p["custo"] * p["qtunitcx"])))

    # 1. liberada na semana passada, com os pedidos
    its = [(p, caixas_para(p, v)) for p, v in zip(A[2][:3] + B[2][:2], (2600, 1900, 1400, 2200, 1700))]
    c1 = _criar(store, "Reposição da mercearia", merc, uid_m, its, [f3(A, 1500), f3(B, 1000), f3(C, 2000)],
                _hora(dia(-9), 9, 20), _hora(dia(-7), 17))
    _responder(store, c1, A[0], (.93, .94, .95, 1.03, 1.02), _hora(dia(-8), 10, 12), sem_frete=True, condicao_pgto="28 dias", prazo_dias=3)
    _responder(store, c1, B[0], (1.01, 1.0, 1.02, .92, .94), _hora(dia(-8), 15, 40), frete=90, condicao_pgto="30/60 dias", prazo_dias=4)
    _responder(store, c1, C[0], (.99, 1.02, None, 1.0, 1.01), _hora(dia(-7), 11, 5), frete=150, condicao_pgto="À vista", prazo_dias=2)
    alt = _apurar(store, c1, _hora(dia(-7), 17), uid_m)
    store.apuracao_status(c1, "liberada", None, gestor["id"], gestor["nome"])
    peds = store.gerar_pedidos(c1, P.montar(store.cotacao_obter(c1), alt, dia(-7)))
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao_apuracao SET liberado_em = %s WHERE cotacao_id = %s", (_hora(dia(-7), 17, 25), c1))
        cur.execute("""UPDATE estoque_pedidos SET email_status = 'enviado', email_info = 'exemplo da demonstração',
                         email_enviado_em = %s, email_tentativas = 1 WHERE cotacao_id = %s""", (_hora(dia(-7), 17, 26), c1))
    cots.append(c1)

    # 2. encerrada ontem: B é o mais barato no 1º item, mas sozinho não atinge o mínimo dele
    its = [(p, caixas_para(p, v)) for p, v in zip(C[2][:3] + D[2][:2], (620, 2400, 1800, 2100, 1300))]
    c2 = _criar(store, "Mercearia: itens fora da indústria", merc, uid_m, its, [f3(B, 1500), f3(C, 1000), f3(D, 1000)],
                _hora(dia(-4), 8, 50), _hora(dia(-1), 17), prazo_max=7)
    _responder(store, c2, B[0], (.88, None, 1.08, 1.06, 1.07), _hora(dia(-3), 9, 30), sem_frete=True, condicao_pgto="28 dias", prazo_dias=3)
    _responder(store, c2, C[0], (.95, .93, .94, 1.04, 1.05), _hora(dia(-2), 14, 10), sem_frete=True, condicao_pgto="30/60 dias", prazo_dias=5)
    _responder(store, c2, D[0], (1.02, .99, 1.01, .91, .93), _hora(dia(-1), 10, 45), frete=80, condicao_pgto="28 dias", prazo_dias=4)
    _apurar(store, c2, _hora(dia(-1), 17), uid_m)
    cots.append(c2)

    # 3. perecíveis acima da alçada: espera o gestor
    alc = alcadas[perec[0]]
    its = [(p, caixas_para(p, v)) for p, v in zip(X[2][:2] + Y[2][:2], (alc * .45, alc * .35, alc * .3, alc * .25))]
    c3 = _criar(store, "Perecíveis para o fim do mês", perec, uid_p, its, [f3(X, 3000), f3(Y, 2500), f3(Z, 2000)],
                _hora(dia(-3), 10, 5), _hora(dia(-1), 16), obs="Entrega refrigerada")
    _responder(store, c3, X[0], (.94, .95, 1.02, 1.03), _hora(dia(-2), 9, 15), sem_frete=True, condicao_pgto="21 dias", prazo_dias=2)
    _responder(store, c3, Y[0], (1.01, 1.02, .93, .95), _hora(dia(-2), 16, 20), frete=200, condicao_pgto="28 dias", prazo_dias=2)
    alt = _apurar(store, c3, _hora(dia(-1), 16), uid_p)
    store.apuracao_status(c3, "aguardando_gestor", core.motivos_aval(alt["total"], alc, False, None), uid_p, login.get(perec[0], (None, perec[1]))[1])
    cots.append(c3)

    # 4. aberta: encerra em dois dias; o fornecedor do contato (A) ainda não respondeu
    its = [(p, caixas_para(p, v)) for p, v in zip(A[2][3:6] + B[2][2:4] + C[2][3:4], (1500, 900, 1200, 1100, 800, 950))]
    c4 = _criar(store, "Reposição da semana", merc, uid_m, its, [f3(A, 1000), f3(B, 1000), f3(C, 800), f3(D, 1000)],
                _hora(dia(-1), 14, 30), _hora(dia(2), 17), obs="Preço com entrega na Loja Centro", prazo_max=7)
    n = len(its)
    _responder(store, c4, B[0], (1.0, .97, 1.02, .93, .94, 1.01)[:n], _hora(dia(-1), 16, 50), frete=90, condicao_pgto="30/60 dias", prazo_dias=4)
    _responder(store, c4, C[0], (.98, 1.01, .99, 1.02, None, .92)[:n], _hora(hoje, 8, 5), sem_frete=True, condicao_pgto="28 dias", prazo_dias=3)
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao_forn SET aberto_em = %s WHERE cotacao_id = %s AND codfornec = %s", (_hora(hoje, 8, 40), c4, D[0]))
    cots.append(c4)

    for f, m in ((A, 1500), (B, 1000), (C, 1000), (D, 1000), (X, 3000), (Y, 2500), (Z, 2000)):
        store.fornecedor_ficha_salvar(f[0], {"pedido_minimo": m, "email_pedidos": _email() or None}, None)
    ct = contato([A, B])

    # ── ofertas ──
    with store._conn() as c, c.cursor() as cur:
        g = _giro(cur, [p["codprod"] for f in (A, B, C, D) for p in f[2]])
    # produtos com giro de VALOR (R$ por dia), para o lote da oferta ter tamanho de negócio de verdade
    com = []
    for f in (A, B, C, D):
        for p in f[2]:
            est, dia_un = g.get(p["codprod"], (0, 0))
            if dia_un > 0.3 and p["custo"] >= 3 and p["preco"] > p["custo"] * 1.1:
                com.append((est / dia_un, f, p, dia_un * p["custo"]))

    def escolher(minimo, maximo, ja):                           # a de maior giro em R$ nesta faixa de cobertura
        L = [t for t in com if t[2]["codprod"] not in ja]
        return max([t for t in L if minimo <= t[0] <= maximo] or L, key=lambda t: (t[3], t[2]["codprod"]))

    boa = escolher(3, 15, set())                                # perto de acabar
    ruim = escolher(60, 400, {boa[2]["codprod"]})               # já sobra
    recus = escolher(40, 400, {boa[2]["codprod"], ruim[2]["codprod"]})

    def oferta(t, dias_lote, desconto, vale, criado, **k):
        _c, f, p, _v = t
        cx = int(p["qtunitcx"])
        caixas = max(2, round(g[p["codprod"]][1] * dias_lote / cx))
        oid = store.oferta_criar({"contato_id": ct if f in (A, B) else None, "contato": "Marcos Vendedor" if f in (A, B) else "Vendas " + f[1].split()[0].title(),
                                  "codfornec": f[0], "fornecedor": f[1],
                                  "codcomprador": merc[0], "codfilial": "3", "codprod": p["codprod"], "descricao": p["descricao"],
                                  "emb_qt": cx, "qt_emb": caixas, "preco_emb": round(p["custo"] * (1 - desconto) * cx, 2),
                                  "validade": vale, **k})
        return oid, criado

    ofs = [oferta(boa, 24, .12, dia(6), _hora(hoje, 8, 20), frete=0, sem_frete=True, prazo_dias=3, condicao_pgto="28 dias",
                  obs="Lote do mês, consigo entregar esta semana"),
           oferta(ruim, 90, .18, dia(2), _hora(dia(-1), 11, 10), frete=0, sem_frete=True, prazo_dias=5, condicao_pgto="30/60 dias"),
           oferta(recus, 60, .05, dia(4), _hora(dia(-5), 15, 0), frete=120, sem_frete=False, prazo_dias=7, condicao_pgto="À vista")]
    txt = store.oferta_criar({"contato": "Renata Comercial", "codfornec": X[0], "fornecedor": X[1], "codcomprador": perec[0],
                              "codfilial": "5", "codprod": None, "descricao": "Linguiça toscana 800g, marca nova", "emb_qt": 12, "qt_emb": 40,
                              "preco_emb": 142.8, "frete": 0, "sem_frete": True, "prazo_dias": 2, "condicao_pgto": "21 dias",
                              "validade": dia(8), "obs": "Lançamento, com degustação por nossa conta"})
    ofs.append((txt, _hora(dia(-1), 16, 45)))
    store.oferta_decidir(ofs[2][0], "recusada", gestor, "Estoque alto e prazo longo")
    with store._conn() as c, c.cursor() as cur:
        for oid, criado in ofs:
            cur.execute("UPDATE neg_oportunidade SET criado_em = %s WHERE id = %s", (criado, oid))
        cur.execute("UPDATE neg_oportunidade SET decidido_em = %s WHERE id = %s", (_hora(dia(-4), 9, 30), ofs[2][0]))
        # endereço das lojas (sai no pedido)
        cur.execute("""INSERT INTO neg_config (chave, valor) VALUES ('enderecos', %s) ON CONFLICT (chave) DO NOTHING""",
                    (json.dumps({"3": "Av. Central, 500, Centro, Vitória - ES", "5": "Av. Beira-Mar, 1200, Praia, Vitória - ES"}),))
    store.config_set(CHAVE, {"cotacoes": cots, "ofertas": [o for o, _c in ofs], "contato": ct, "ancora": hoje.isoformat()}, None)
    return len(cots), len(peds), len(ofs)


# ───── entregas a marcar (Agendamento, fases 2 a 4) ─────
PED_BASE = 950300                     # pedidos de exemplo: longe dos do gerador e dos das negociações (950000 e 950100)


def _ddl_notas(cur):
    """Base montada antes destas tabelas existirem: o trecho do schema.sql é a fonte única."""
    from pathlib import Path
    sql = (Path(__file__).resolve().parent / "schema.sql").read_text(encoding="utf-8")
    cur.execute(sql[sql.index("CREATE TABLE IF NOT EXISTS nfe_recebida ("):])


def entregas(cur, hoje, forns, outros, comprador):
    """Pedidos em aberto do fornecedor do portal (para marcar ao vivo) e a nota que o ERP "já baixou" do primeiro, com
    uma diferença; mais dois pedidos de outros fornecedores, que viram a entrega menor e a nota diferente. → nº de pedidos."""
    from agendamento import core as AC, demo, routes as AR, store as AS
    cur.execute(AS.DDL)
    _ddl_notas(cur)
    cur.execute("DELETE FROM pcitem WHERE numped BETWEEN %s AND %s", (PED_BASE, PED_BASE + 99))
    cur.execute("DELETE FROM pcpedido WHERE numped BETWEEN %s AND %s", (PED_BASE, PED_BASE + 99))
    cur.execute("DELETE FROM nfe_recebida_item; DELETE FROM nfe_recebida")
    peds = []
    for k, (cod, nome, itens, filial, dias) in enumerate(
            [(*outros[0][:2], outros[0][2][:5], "3", 2), (*outros[1][:2], outros[1][2][:4], "3", 3),
             (*forns[0][:2], forns[0][2][:4], "3", 3), (*forns[0][:2], forns[0][2][4:6], "3", 5), (*forns[1][:2], forns[1][2][:3], "5", 4)]):
        num = PED_BASE + k + 1
        linhas = [{"codprod": p["codprod"], "descricao": p["descricao"], "qtunitcx": p["qtunitcx"],
                   "qt": p["qtunitcx"] * max(2, round(900 / (p["custo"] * p["qtunitcx"]))), "custo": p["custo"]} for p in itens]
        total = round(sum(i["qt"] * i["custo"] for i in linhas), 2)
        cur.execute("""INSERT INTO pcpedido (numped, dtemissao, codfilial, codfornec, codcomprador, vltotal, vlentregue, dtvenc, dtentradaestoque,
                         dtprevent) VALUES (%s,%s,%s,%s,%s,%s,0,%s,NULL,%s)""",
                    (num, hoje - timedelta(days=3), filial, cod, comprador, total, hoje + timedelta(days=28), hoje + timedelta(days=dias)))
        for i in linhas:
            cur.execute("INSERT INTO pcitem (numped, codprod, qtpedida, qtentregue, periipi, vlipi, percst, vlst) VALUES (%s,%s,%s,0,0,0,0,0)",
                        (num, i["codprod"], i["qt"]))
        peds.append({"numped": num, "codfornec": cod, "fornecedor": nome, "codfilial": filial, "itens": linhas, "total": total})
    meu = peds[2]                                                  # a nota do 1º pedido do contato: um produto com uma caixa a mais
    cur.execute("SELECT regexp_replace(coalesce(cgc, ''), '\\D', '', 'g') FROM pcfornec WHERE codfornec = %s", (meu["codfornec"],))
    chave = "32" + "1" * 33 + str(meu["numped"]).zfill(9)
    cur.execute("INSERT INTO nfe_recebida VALUES (%s,'20871',%s,%s,%s,%s)", (chave, hoje, cur.fetchone()[0], meu["total"], [meu["numped"]]))
    for n, i in enumerate(meu["itens"], 1):
        qt = i["qt"] + (i["qtunitcx"] if n == 1 else 0)
        cur.execute("INSERT INTO nfe_recebida_item VALUES (%s,%s,%s,NULL,NULL,%s,'UN',%s,'UN',%s,%s)",
                    (chave, n, i["codprod"], i["descricao"], qt, qt, round(qt * i["custo"], 2)))
    cur.execute("SELECT codfilial, docas, horarios FROM ag_local WHERE ativo ORDER BY codfilial")
    locais = [{"codfilial": r[0], "docas": r[1], "horarios": r[2]} for r in cur.fetchall()]
    if locais:
        agora = AC.agora_brt()
        demo.destaques(cur, locais, AR._regras(), agora.date(), agora, peds, [(f[0], f[1]) for f in forns], comprador)
    return len(peds)


def contato(forns):
    """Contato do portal com o e-mail de quem apresenta. Roda também em base já semeada: trocar a
    `DEMO_FORNECEDOR_EMAIL` na stack e reimplantar troca o e-mail (contato e pedidos)."""
    from negociacao import store
    from portal import store as PS
    email = _email() or EMAIL_INVALIDO
    reg = store.config(CHAVE) or {}
    atual = PS.contato_obter(reg["contato"]) if reg.get("contato") else None
    if forns is None:
        if not atual or not _email() or atual["email"] == email:
            return None
        forns = [(f["codfornec"], f["fornecedor"]) for f in atual["fornecedores"]]
        with store._conn() as c, c.cursor() as cur:
            cur.execute("UPDATE neg_fornecedor SET email_pedidos = %s WHERE email_pedidos = %s OR email_pedidos IS NULL", (email, atual["email"]))
            cur.execute("UPDATE neg_cotacao_forn SET email_pedidos = %s WHERE cotacao_id = ANY(%s)", (email, reg.get("cotacoes") or []))
    elif not atual:
        atual = next((x for x in PS.contatos_listar() if x["email"] == email), None)
    return PS.contato_salvar({"email": email, "nome": "Marcos Vendedor", "telefone": None, "ativo": True},
                             [{"codfornec": f[0], "fornecedor": f[1]} for f in forns], "demonstração", atual["id"] if atual else None)


def avancar(cur, hoje):
    """As cotações e ofertas de EXEMPLO andam com a base (a aberta continua aberta). O que alguém criou
    na apresentação não se mexe. → dias."""
    from datetime import date
    cur.execute("SELECT valor FROM neg_config WHERE chave = %s", (CHAVE,))
    r = cur.fetchone()
    if not r or not r[0]:
        return 0
    reg = r[0]
    dias = (hoje - date.fromisoformat(reg["ancora"])).days
    if dias <= 0:
        return 0
    cots, ofs = reg.get("cotacoes") or [], reg.get("ofertas") or []
    por_cot = "cotacao_id = ANY(%(c)s)"
    for tab, onde, horas, datas in (
            ("neg_cotacao", "id = ANY(%(c)s)", ("criado_em", "encerra_em", "encerrada_em"), ("prazo",)),
            ("neg_cotacao_forn", por_cot, ("link_gerado_em", "aberto_em", "respondido_em"), ("validade",)),
            ("neg_cotacao_apuracao", por_cot, ("apurado_em", "liberado_em"), ()),
            ("estoque_pedidos", por_cot, ("email_enviado_em",), ("data_pedido",)),
            ("neg_oportunidade", "id = ANY(%(o)s)", ("criado_em", "decidido_em"), ("validade",))):
        sets = [f"{k} = {k} + %(d)s * interval '1 day'" for k in horas] + [f"{k} = {k} + %(d)s" for k in datas]
        cur.execute(f"UPDATE {tab} SET {', '.join(sets)} WHERE {onde}", {"d": dias, "c": cots, "o": ofs})
    cur.execute("UPDATE estoque_pedidos SET mes = to_char(data_pedido, 'YYYY-MM') WHERE cotacao_id = ANY(%s)", (cots,))
    reg["ancora"] = hoje.isoformat()
    cur.execute("UPDATE neg_config SET valor = %s WHERE chave = %s", (json.dumps(reg), CHAVE))
    return dias
