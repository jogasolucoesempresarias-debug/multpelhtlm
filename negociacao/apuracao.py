"""Apuração da cotação (PLANO-COTACOES §5): a melhor combinação de fornecedores, sem planilha.

Regras da especificação:
- cada item vai para UM fornecedor elegível (quantidade integral, embalagem, prazo, validade —
  `core.oferta_item`) ou fica PENDENTE, com o motivo; item nunca é dividido;
- todo fornecedor que recebe item atinge o PEDIDO MÍNIMO só com mercadorias (frete fora);
- o frete de cada fornecedor escolhido entra UMA vez;
- primeiro, atender o MAIOR número de itens; entre as combinações com essa cobertura, a de MENOR
  custo total com frete; empate → as alternativas vão para o comprador escolher.

⚠️ É um problema de OTIMIZAÇÃO, não uma regra passo a passo: com pedido mínimo, um passo a passo
("dá ao mais barato e redistribui") erra em casos reais. Programação inteira (PuLP + CBC, que vem
dentro do pacote) acha o ótimo e prova que não há melhor. Sem o solver no servidor, o passo a passo
da especificação entra como reserva e o resultado sai marcado "aproximado".

Módulo PURO (sem banco, sem Flask): recebe os dados da cotação e devolve o resultado.
"""
from . import core

CENTAVO = 0.005
MAX_ALTERNATIVAS = 3


def _brl(v):
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def preparar(itens, fornecedores, precos, teto_pct=core.TETO_SOBRA_PCT, prazo_max=None, data_ref=None):
    """As ofertas julgadas: {(item_id, forn_id): oferta} só das ELEGÍVEIS, + o detalhe de todas
    (para escrever o motivo de cada pendência)."""
    pf = {}
    for p in precos:
        pf.setdefault(p["cot_forn_id"], {})[p["item_id"]] = p
    eleg, todas = {}, {}
    for it in itens:
        for f in fornecedores:
            if f.get("revogado_em"):
                continue
            o = core.oferta_item(it.get("qt_un"), pf.get(f["id"], {}).get(it["id"]), teto_pct, f.get("prazo_dias"),
                                 prazo_max, f.get("validade"), data_ref)
            todas[(it["id"], f["id"])] = o
            if o["elegivel"]:
                eleg[(it["id"], f["id"])] = o
    return eleg, todas


def _frete(f):
    return 0.0 if f.get("sem_frete") else core._f(f.get("frete"))


def _custo_total(aloc, eleg, fpor):
    usados = set(aloc.values())
    merc = sum(eleg[(i, f)]["custo"] for i, f in aloc.items())
    return round(merc + sum(_frete(fpor[f]) for f in usados), 2)


def _valida(aloc, eleg, fpor):
    """A alocação respeita o mínimo de todo fornecedor usado?"""
    por = {}
    for i, f in aloc.items():
        por[f] = por.get(f, 0.0) + eleg[(i, f)]["custo"]
    return all(v + CENTAVO >= core._f(fpor[f].get("pedido_minimo")) for f, v in por.items())


# ───────────────────────── exato: programação inteira ─────────────────────────
def _resolver_pulp(itens, eleg, fpor):
    import pulp

    I = [it["id"] for it in itens]
    F = list(fpor)
    pares = list(eleg)
    if not pares:
        return [], "otimo"
    x = {k: pulp.LpVariable(f"x_{k[0]}_{k[1]}", cat="Binary") for k in pares}
    y = {f: pulp.LpVariable(f"y_{f}", cat="Binary") for f in F}
    solver = pulp.PULP_CBC_CMD(msg=0, timeLimit=20)

    def base(prob):
        for i in I:
            vs = [x[k] for k in pares if k[0] == i]
            if vs:
                prob += pulp.lpSum(vs) <= 1
        for f in F:
            meus = [k for k in pares if k[1] == f]
            for k in meus:
                prob += x[k] <= y[f]
            prob += y[f] <= pulp.lpSum(x[k] for k in meus) if meus else y[f] <= 0
            minimo = core._f(fpor[f].get("pedido_minimo"))
            if minimo > 0:
                prob += pulp.lpSum(eleg[k]["custo"] * x[k] for k in meus) >= minimo * y[f]

    custo = pulp.lpSum(eleg[k]["custo"] * x[k] for k in pares) + pulp.lpSum(_frete(fpor[f]) * y[f] for f in F)
    # etapa 1: o maior número de itens atendidos
    p1 = pulp.LpProblem("cobertura", pulp.LpMaximize)
    p1 += pulp.lpSum(x.values())
    base(p1)
    p1.solve(solver)
    if pulp.LpStatus[p1.status] != "Optimal":
        raise RuntimeError("solver sem solução ótima")
    cob = round(pulp.value(p1.objective) or 0)
    # etapa 2: com essa cobertura, o menor custo total com frete; depois, as empatadas
    alts, cortes = [], []
    for _ in range(MAX_ALTERNATIVAS):
        p2 = pulp.LpProblem("custo", pulp.LpMinimize)
        p2 += custo
        base(p2)
        p2 += pulp.lpSum(x.values()) == cob
        if alts:
            p2 += custo <= alts[0][1] + CENTAVO
        for corte in cortes:                         # proíbe a combinação já encontrada
            p2 += pulp.lpSum(x[k] for k in corte) - pulp.lpSum(x[k] for k in pares if k not in corte) <= len(corte) - 1
        p2.solve(solver)
        if pulp.LpStatus[p2.status] != "Optimal":
            break
        sel = [k for k in pares if (x[k].value() or 0) > 0.5]
        valor = round(pulp.value(custo), 2)
        if alts and valor > alts[0][1] + CENTAVO:
            break
        alts.append(({i: f for i, f in sel}, valor))
        cortes.append(sel)
    return [a for a, _v in alts], "otimo"


# ───────────────────────── reserva: o passo a passo da especificação ─────────────────────────
def _resolver_passo_a_passo(itens, eleg, fpor):
    """Cada item ao mais barato; fornecedor abaixo do mínimo perde os itens para o próximo elegível,
    e o conjunto é recalculado — sem excluir de saída todos os que estão abaixo do mínimo."""
    fora = set()
    for _ in range(len(fpor) + 1):
        aloc = {}
        for it in itens:
            ops = [(o["custo"], f) for (i, f), o in eleg.items() if i == it["id"] and f not in fora]
            if ops:
                aloc[it["id"]] = min(ops)[1]
        por = {}
        for i, f in aloc.items():
            por[f] = por.get(f, 0.0) + eleg[(i, f)]["custo"]
        abaixo = [f for f, v in por.items() if v + CENTAVO < core._f(fpor[f].get("pedido_minimo"))]
        if not abaixo:
            return [aloc], "aproximado"
        fora.add(min(abaixo, key=lambda f: por[f]))   # tira o que está mais longe e tenta de novo
    return [{}], "aproximado"


# ───────────────────────── resultado para a tela ─────────────────────────
def _motivo_pendencia(it, todas, eleg, fpor):
    meus = [(fpor[f]["fornecedor"], o) for (i, f), o in todas.items() if i == it["id"] and f in fpor]
    if any(i == it["id"] for (i, _f) in eleg):
        nomes = sorted({fpor[f]["fornecedor"] for (i, f) in eleg if i == it["id"]})
        return ("quem poderia levar não atinge o pedido mínimo (ou o frete) com o que levaria: " + ", ".join(nomes))
    if not meus or all(o.get("motivo") == "não cotou" for _n, o in meus):
        return "ninguém cotou"
    partes = [f"{n}: {o['motivo']}" for n, o in meus if o.get("motivo") and o["motivo"] != "não cotou"]
    return "; ".join(partes) or "ninguém cotou"


def _montar(itens, aloc, eleg, todas, fpor):
    item_por_id = {it["id"]: it for it in itens}
    grupos = {}
    for i, f in aloc.items():
        grupos.setdefault(f, []).append(i)
    forns = []
    for f, ids in grupos.items():
        fo = fpor[f]
        merc = round(sum(eleg[(i, f)]["custo"] for i in ids), 2)
        fr = _frete(fo)
        minimo = core._f(fo.get("pedido_minimo"))
        forns.append({"forn_id": f, "codfornec": fo.get("codfornec"), "fornecedor": fo.get("fornecedor"),
                      "itens": [{"item_id": i, "codprod": item_por_id[i]["codprod"], "descricao": item_por_id[i].get("descricao"),
                                 "qt_pedida": core._f(item_por_id[i]["qt_un"]), **eleg[(i, f)]} for i in ids],
                      "mercadorias": merc, "frete": fr, "frete_informado": bool(fo.get("sem_frete")) or fo.get("frete") is not None,
                      "total": round(merc + fr, 2), "pedido_minimo": minimo, "acima_do_minimo": round(merc - minimo, 2),
                      "prazo_dias": fo.get("prazo_dias"), "condicao_pgto": fo.get("condicao_pgto"),
                      "email_pedidos": fo.get("email_pedidos")})
    forns.sort(key=lambda x: -x["total"])
    redist = []
    for i, f in aloc.items():
        ops = sorted(((o["custo"], ff) for (ii, ff), o in eleg.items() if ii == i), key=lambda t: t[0])
        if ops and ops[0][1] != f and ops[0][0] + CENTAVO < eleg[(i, f)]["custo"]:
            barato = fpor[ops[0][1]]["fornecedor"]
            redist.append({"item_id": i, "descricao": item_por_id[i].get("descricao"), "de": barato,
                           "para": fpor[f]["fornecedor"],
                           "texto": f"o menor preço era de {barato} ({_brl(ops[0][0])}); ficou com {fpor[f]['fornecedor']} "
                                    f"({_brl(eleg[(i, f)]['custo'])}) porque {barato} não atingia o pedido mínimo "
                                    "ou o frete não compensava na combinação"})
    pend = [{"item_id": it["id"], "codprod": it["codprod"], "descricao": it.get("descricao"),
             "motivo": _motivo_pendencia(it, todas, eleg, fpor)} for it in itens if it["id"] not in aloc]
    merc = round(sum(x["mercadorias"] for x in forns), 2)
    frete = round(sum(x["frete"] for x in forns), 2)
    return {"fornecedores": forns, "pendencias": pend, "redistribuidos": redist,
            "alocacao": {str(i): f for i, f in aloc.items()}, "atendidos": len(aloc),
            "mercadorias": merc, "frete": frete, "total": round(merc + frete, 2)}


def apurar(itens, fornecedores, precos, teto_pct=core.TETO_SOBRA_PCT, prazo_max=None, data_ref=None):
    """→ {metodo, itens_total, alternativas: [...], empate}. Cada alternativa: fornecedores com os
    itens, mercadorias, frete, total e folga do mínimo; pendências com motivo; itens redistribuídos."""
    fpor = {f["id"]: f for f in fornecedores if not f.get("revogado_em")}
    eleg, todas = preparar(itens, fornecedores, precos, teto_pct, prazo_max, data_ref)
    try:
        alts, metodo = _resolver_pulp(itens, eleg, fpor)
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] apuração exata indisponível ({e}); usando o passo a passo.")
        alts, metodo = _resolver_passo_a_passo(itens, eleg, fpor)
    if not alts:
        alts = [{}]
    montadas = [_montar(itens, a, eleg, todas, fpor) for a in alts if _valida(a, eleg, fpor)] or [_montar(itens, {}, eleg, todas, fpor)]
    return {"metodo": metodo, "itens_total": len(itens), "alternativas": montadas, "empate": len(montadas) > 1}
