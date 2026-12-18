"""Regras PURAS do módulo Negociação (sem banco, sem Flask) — tudo que se testa sem servidor.

Vocabulário (o mesmo da tela):
- **situação**: em conversa → esperando fornecedor / esperando gestor → liberada → fechada | não fechou;
- **alçada**: quanto o comprador fecha sozinho, por negociação (R$ com impostos, a régua do Orçamento);
- **livre**: orçamento do mês − comprado − pedidos da plataforma pendentes − outras negociações abertas.
"""

PAPEIS = ("gestor", "comprador", "leitura")

STATUS = {
    "conversa": "Em conversa",
    "fornecedor": "Esperando fornecedor",
    "gestor": "Esperando gestor",
    "liberada": "Liberada pelo gestor",
    "fechada": "Fechada",
    "perdida": "Não fechou",
}
ABERTOS = ("conversa", "fornecedor", "gestor", "liberada")

TIPOS = {
    "regular": "Pedido regular",
    "oportunidade": "Oportunidade",
    "encarte": "Encarte",
    "campanha": "Campanha",
    "cotacao": "Cotação",
}

MOTIVOS_PERDA = {
    "preco": "Preço",
    "prazo": "Prazo de entrega",
    "volume": "Volume mínimo",
    "pagamento": "Condição de pagamento",
    "desistimos": "Desistimos da compra",
    "fornecedor": "Fornecedor desistiu",
}

# Tolerância de centavos ao comparar com o valor que o gestor liberou (arredondamento do front).
_FOLGA = 0.01


def papel(role, gestor_compras, codcomprador):
    """Quem a pessoa é dentro da Negociação.

    - **gestor**: acompanha todos os compradores e libera. Admin é sempre gestor; os demais,
      pela marca "Gestor de compras" do cadastro.
    - **comprador**: tem comprador vinculado no cadastro (o mesmo `codcomprador` que o Compras já
      usa como filtro inicial). Vê e mexe só nas negociações dele.
    - **leitura**: tem a área Compras, mas nem é gestor nem comprador — vê, não registra.
    """
    if role == "admin" or gestor_compras:
        return "gestor"
    if codcomprador:
        return "comprador"
    return "leitura"


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return x if x == x else 0.0          # NaN → 0


def limpar_itens(itens):
    """Itens válidos, com QUANTIDADE EM UNIDADES (caixa é só visão na tela).

    Descarta o que não tem produto, quantidade ou custo. Alíquotas presas a 0–100: valor torto
    vindo da tela não pode, por exemplo, zerar o valor com imposto para escapar da alçada."""
    out = []
    for it in itens or []:
        cod = int(_f(it.get("codprod"))) or None
        qt, custo = _f(it.get("qt_un")), _f(it.get("custo_un"))
        if not cod or qt <= 0 or custo <= 0:
            continue
        out.append({
            "codprod": cod,
            "descricao": (it.get("descricao") or "").strip()[:200],
            "qt_un": round(qt, 4),
            "custo_un": round(custo, 6),
            "custo_ref": round(_f(it.get("custo_ref")), 6) or None,
            "preco_venda": round(_f(it.get("preco_venda")), 6) or None,
            "qtunitcx": _f(it.get("qtunitcx")) or None,
            "perc_ipi": min(100.0, max(0.0, _f(it.get("perc_ipi")))),
            "perc_st": min(100.0, max(0.0, _f(it.get("perc_st")))),
        })
    return out


def valores(itens):
    """Valores da negociação, item a item somados.

    - `merc`: mercadoria (o preço que vai na planilha do ERP);
    - `nf`: com IPI/ST — **a régua do Orçamento** (o realizado é a NF cheia). Alçada e orçamento
      são medidos nela;
    - `economia`: contra o custo da última compra, só nos itens que têm essa referência
      (`economia_pct` sobre esses mesmos itens — nunca misturar universos);
    - `margem`: (venda − custo) ÷ venda, só nos itens com preço de venda, ponderada (nunca média
      de margens)."""
    merc = nf = ref = custo_com_ref = venda = custo_com_venda = 0.0
    for it in itens:
        q, c = _f(it.get("qt_un")), _f(it.get("custo_un"))
        linha = q * c
        merc += linha
        nf += linha * (1 + (_f(it.get("perc_ipi")) + _f(it.get("perc_st"))) / 100.0)
        cref = _f(it.get("custo_ref"))
        if cref > 0:
            ref += q * cref
            custo_com_ref += linha
        pv = _f(it.get("preco_venda"))
        if pv > 0:
            venda += q * pv
            custo_com_venda += linha
    economia = ref - custo_com_ref
    return {
        "merc": round(merc, 2),
        "nf": round(nf, 2),
        "economia": round(economia, 2) if ref > 0 else None,
        "economia_pct": round(100.0 * economia / ref, 2) if ref > 0 else None,
        "margem": round(100.0 * (venda - custo_com_venda) / venda, 2) if venda > 0 else None,
        "n_itens": len(itens),
    }


def alcada_efetiva(registro, padrao):
    """(valor ou None, sem_limite) do comprador: a dele, senão a padrão da empresa.
    `None` sem `sem_limite` = nenhuma alçada definida → não trava por alçada."""
    registro = registro or {}
    if registro.get("sem_limite"):
        return None, True
    a = registro.get("alcada")
    if a is not None and _f(a) > 0:
        return round(_f(a), 2), False
    p = _f(padrao)
    return (round(p, 2), False) if p > 0 else (None, False)


def motivos_aval(valor_nf, alcada, sem_limite, livre_depois):
    """Por que esta negociação precisa do gestor — lista vazia = o comprador fecha sozinho.

    Dois motivos, cada um com o número que o gestor precisa para decidir:
    - passa da ALÇADA do comprador (por negociação);
    - ESTOURA o orçamento dele no mês, contando o que já está comprometido."""
    out = []
    v = _f(valor_nf)
    if not sem_limite and alcada is not None and v > _f(alcada) + _FOLGA:
        out.append({"codigo": "alcada", "valor": round(v - _f(alcada), 2),
                    "texto": "passa da alçada do comprador"})
    if livre_depois is not None and _f(livre_depois) < -_FOLGA:
        out.append({"codigo": "orcamento", "valor": round(-_f(livre_depois), 2),
                    "texto": "estoura o orçamento do mês"})
    return out


def cobre_liberacao(status, valor_nf, valor_liberado):
    return (status == "liberada" and valor_liberado is not None
            and _f(valor_nf) <= _f(valor_liberado) + _FOLGA)


def status_ao_salvar(status_atual, motivos, valor_nf, valor_liberado):
    """Situação depois de salvar (criar ou editar).

    Com motivo para o gestor, vai para "esperando gestor" — a menos que já esteja LIBERADA por um
    valor que cobre o novo (editar para menos depois de liberado não volta a pedir aval). Sem
    motivo, fica onde estava: quem pediu o aval por conta própria continua esperando."""
    if status_atual in ("fechada", "perdida"):
        raise ValueError("Negociação encerrada não pode ser alterada.")
    if motivos:
        return "liberada" if cobre_liberacao(status_atual, valor_nf, valor_liberado) else "gestor"
    return status_atual or "conversa"


# ação → (situações de onde sai, quem pode: "dono"/"gestor", situação para onde vai)
ACOES = {
    "aguardar_fornecedor": (("conversa",), ("dono", "gestor"), "fornecedor"),
    "retomar": (("fornecedor",), ("dono", "gestor"), "conversa"),
    "pedir_aval": (("conversa", "fornecedor"), ("dono",), "gestor"),
    "liberar": (("gestor",), ("gestor",), "liberada"),
    "renegociar": (("gestor", "liberada"), ("gestor",), "conversa"),
    "fechar": (ABERTOS, ("dono", "gestor"), "fechada"),
    "nao_fechou": (ABERTOS, ("dono", "gestor"), "perdida"),
    "comentar": (tuple(STATUS), ("dono", "gestor"), None),
}


def transicao(status, acao, papel_, eh_dono, motivos=(), valor_nf=0, valor_liberado=None,
              texto=None, motivo_perda=None):
    """Nova situação depois da ação, ou ValueError com a frase para a tela.

    Regras que a tela não pode contornar (o servidor decide):
    - comprador só mexe nas DELE; gestor mexe em todas; leitura não mexe;
    - o comprador não FECHA o que precisa de aval sem a liberação cobrindo o valor atual;
    - renegociar exige a orientação escrita; não fechou exige o motivo."""
    if acao not in ACOES:
        raise ValueError("Ação desconhecida.")
    de, quem, para = ACOES[acao]
    pode = (papel_ == "gestor" and "gestor" in quem) or (eh_dono and papel_ == "comprador" and "dono" in quem)
    if not pode:
        raise ValueError("Você não pode fazer isso nesta negociação.")
    if status not in de:
        raise ValueError(f"Não dá para fazer isso com a negociação {STATUS.get(status, status).lower()}.")
    if acao == "renegociar" and not (texto or "").strip():
        raise ValueError("Escreva a orientação para o comprador.")
    if acao == "comentar" and not (texto or "").strip():
        raise ValueError("Escreva o comentário.")
    if acao == "nao_fechou" and motivo_perda not in MOTIVOS_PERDA:
        raise ValueError("Escolha o motivo.")
    if acao == "fechar" and papel_ != "gestor" and motivos and not cobre_liberacao(status, valor_nf, valor_liberado):
        raise ValueError("Esta negociação precisa do aval do gestor antes de fechar.")
    return para or status


def conflitos(neg_id, itens, deptos_por_prod, abertas):
    """Outras negociações ABERTAS que disputam a mesma compra.

    - **mesmo produto** (forte): duas negociações do mesmo item ao mesmo tempo — a canibalização
      do exemplo do sabão em pó;
    - **mesma categoria** (informativo): outro fornecedor do mesmo departamento.
    `abertas`: [{id, comprador, fornecedor, codfornec, itens:[codprod], valor_nf}]."""
    meus = {it["codprod"] for it in itens}
    meus_deptos = {deptos_por_prod.get(c) for c in meus} - {None}
    produto, categoria = [], []
    for a in abertas:
        if a.get("id") == neg_id:
            continue
        deles = set(a.get("itens") or [])
        comum = meus & deles
        resumo = {k: a.get(k) for k in ("id", "comprador", "fornecedor", "valor_nf")}
        if comum:
            produto.append({**resumo, "produtos": sorted(comum)})
        elif meus_deptos & {deptos_por_prod.get(c) for c in deles}:
            categoria.append(resumo)
    return {"produto": produto, "categoria": categoria}


# ═════════════════════════ painel do gestor (fase 2) ═════════════════════════
from datetime import date, timedelta  # noqa: E402

DIAS_LIBERADA_PARADA = 3


def _dia(v):
    """'2026-12-18T10:41:00-03:00' / date / None → date ou None (só o dia importa no painel)."""
    if not v:
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def precisa_de_voce(abertas, motivos_por_id, orcamento_por_cod, hoje):
    """O que espera uma decisão, em ordem de DINHEIRO (o maior primeiro).

    `abertas`: negociações em aberto [{id, status, valor_nf, comprador, codcomprador, fornecedor,
    prazo_resposta, atualizado_em, itens:[codprod], descricoes:[...]}]; `motivos_por_id`: os
    motivos de aval das que esperam o gestor; `orcamento_por_cod`: {codcomprador: orçamento com
    `livre` já descontando TODAS as abertas dele}."""
    out = []
    for n in abertas:
        v = _f(n.get("valor_nf"))
        if n["status"] == "gestor":
            mot = motivos_por_id.get(n["id"]) or []
            out.append({"tipo": "aval", "id": n["id"], "valor": v,
                        "titulo": f"{n['fornecedor']} espera o seu aval",
                        "texto": f"{n.get('comprador') or '—'}" + (f" · {'; '.join(m['texto'] for m in mot)}" if mot else " · pedido do comprador")})
        prazo = _dia(n.get("prazo_resposta"))
        if n["status"] in ("conversa", "fornecedor") and prazo and prazo < hoje:
            out.append({"tipo": "sem_resposta", "id": n["id"], "valor": v,
                        "titulo": f"{n['fornecedor']} não respondeu",
                        "texto": f"{n.get('comprador') or '—'} · o prazo venceu em {prazo.strftime('%d/%m')}"})
        atual = _dia(n.get("atualizado_em"))
        if n["status"] == "liberada" and atual and (hoje - atual).days >= DIAS_LIBERADA_PARADA:
            out.append({"tipo": "liberada_parada", "id": n["id"], "valor": v,
                        "titulo": f"Liberada há {(hoje - atual).days} dias e não fechada",
                        "texto": f"{n['fornecedor']} · {n.get('comprador') or '—'}"})
    # mesmo produto em mais de uma negociação aberta (canibalização)
    por_prod = {}
    for n in abertas:
        for cod, desc in zip(n.get("itens") or [], n.get("descricoes") or [None] * len(n.get("itens") or [])):
            por_prod.setdefault(cod, {"desc": desc, "negs": {}})["negs"][n["id"]] = n
    for cod, g in por_prod.items():
        if len(g["negs"]) > 1:
            negs = list(g["negs"].values())
            out.append({"tipo": "produto", "ids": sorted(g["negs"]), "id": negs[0]["id"],
                        "valor": sum(_f(x.get("valor_nf")) for x in negs),
                        "titulo": f"Mesmo produto em {len(negs)} negociações",
                        "texto": f"{g['desc'] or cod} · " + ", ".join(f"nº {x['id']} {x['fornecedor']} ({x.get('comprador') or '—'})" for x in negs)})
    for cod, o in (orcamento_por_cod or {}).items():
        if o and o.get("livre") is not None and o["livre"] < -_FOLGA:
            out.append({"tipo": "orcamento", "codcomprador": cod, "valor": -o["livre"],
                        "titulo": f"{o.get('comprador') or cod} passa do orçamento se fechar tudo",
                        "texto": "contando o que já comprou e o que está negociando"})
    out.sort(key=lambda x: -x["valor"])
    return out


def periodo(token, hoje):
    """(início, fim, rótulo) do período do resultado: `mes` (este mês até hoje), `7d`, `mes_ant`."""
    if token == "7d":
        return hoje - timedelta(days=6), hoje, "últimos 7 dias"
    if token == "mes_ant":
        fim = hoje.replace(day=1) - timedelta(days=1)
        return fim.replace(day=1), fim, "mês passado"
    return hoje.replace(day=1), hoje, "este mês"


def resultado(negs, ini, fim):
    """O que o time negociou no período.

    - registradas: criadas no período; fechadas: FECHADAS no período (pela data de fechamento);
      não fecharam: encerradas sem negócio no período (pela última atualização);
    - economia e verba só das FECHADAS (negociação perdida não economizou nada);
    - taxa de fechamento = fechadas ÷ (fechadas + não fecharam) — as que seguem abertas não contam."""
    dentro = lambda d: d is not None and ini <= d <= fim          # noqa: E731
    reg = [n for n in negs if dentro(_dia(n.get("criado_em")))]
    fec = [n for n in negs if n.get("status") == "fechada" and dentro(_dia(n.get("fechado_em")))]
    per = [n for n in negs if n.get("status") == "perdida" and dentro(_dia(n.get("atualizado_em")))]
    soma = lambda arr, k: round(sum(_f(x.get(k)) for x in arr), 2)  # noqa: E731
    motivos = {}
    for n in per:
        m = motivos.setdefault(n.get("motivo_perda") or "sem_motivo", {"n": 0, "valor": 0.0})
        m["n"] += 1
        m["valor"] += _f(n.get("valor_nf"))
    comps = {}
    for grupo, arr in (("registradas", reg), ("fechadas", fec), ("perdidas", per)):
        for n in arr:
            c = comps.setdefault(n.get("comprador") or "—", {"comprador": n.get("comprador") or "—", "registradas": 0,
                                                             "fechadas": 0, "valor_fechado": 0.0, "economia": 0.0,
                                                             "perdidas": 0, "_dias": []})
            c[grupo] += 1
            if grupo == "fechadas":
                c["valor_fechado"] += _f(n.get("valor_nf"))
                c["economia"] += _f(n.get("economia"))
                a, b = _dia(n.get("criado_em")), _dia(n.get("fechado_em"))
                if a and b:
                    c["_dias"].append((b - a).days)
    por_comprador = []
    for c in comps.values():
        d = sorted(c.pop("_dias"))
        c["dias_ate_fechar"] = d[len(d) // 2] if d else None
        c["valor_fechado"] = round(c["valor_fechado"], 2)
        c["economia"] = round(c["economia"], 2)
        por_comprador.append(c)
    por_comprador.sort(key=lambda c: -c["valor_fechado"])
    enc = len(fec) + len(per)
    return {
        "registradas": {"n": len(reg), "valor": soma(reg, "valor_nf")},
        "fechadas": {"n": len(fec), "valor": soma(fec, "valor_nf"), "economia": soma(fec, "economia"),
                     "verba": soma(fec, "verba_valor")},
        "perdidas": {"n": len(per), "valor": soma(per, "valor_nf"),
                     "por_motivo": sorted(({"motivo": k, "rotulo": MOTIVOS_PERDA.get(k, "Sem motivo"), "n": v["n"],
                                            "valor": round(v["valor"], 2)} for k, v in motivos.items()),
                                          key=lambda x: -x["valor"])},
        "taxa_fechamento": round(100.0 * len(fec) / enc, 1) if enc else None,
        "por_comprador": por_comprador,
    }


# ═════════════════════════ cotação (fase 3) ═════════════════════════
PRECO_MAX = 1_000_000.0      # por unidade: acima disso é erro de digitação, não preço


def cotacao_aceita_resposta(cot, forn, hoje):
    """O link ainda recebe preço? Aberta, dentro do prazo (o dia do prazo inteiro vale) e não revogado."""
    if not cot or not forn or forn.get("revogado_em"):
        return False
    prazo = _dia(cot.get("prazo"))
    return cot.get("status") == "aberta" and prazo is not None and hoje <= prazo


def validar_precos(entrada, item_ids):
    """Preços que chegam do FORNECEDOR (fora do login) → {item_id: preço por unidade ou None}.

    Recusa item que não é da cotação e valor que não é preço (negativo, zero, absurdo, texto).
    Campo vazio = None (o fornecedor não cota aquele item). Aceita vírgula decimal."""
    validos = set(item_ids)
    if not isinstance(entrada, list) or len(entrada) > max(len(validos), 1) * 2:
        raise ValueError("Envio inválido.")          # lista gigante não é cotação: é abuso
    out = {}
    for e in entrada or []:
        try:
            iid = int(e.get("item_id"))
        except (TypeError, ValueError, AttributeError):
            raise ValueError("Item inválido.")
        if iid not in validos:
            raise ValueError("Item inválido.")
        bruto = e.get("preco_un")
        if bruto in (None, ""):
            out[iid] = None
            continue
        try:
            preco = float(str(bruto).replace(".", "").replace(",", ".")) if isinstance(bruto, str) and "," in bruto else float(bruto)
        except (TypeError, ValueError):
            raise ValueError("Preço inválido.")
        if not (0 < preco <= PRECO_MAX) or preco != preco:
            raise ValueError("Preço inválido.")
        out[iid] = round(preco, 4)
    return out


def comparativo(itens, fornecedores, precos):
    """Matriz da cotação.

    - por item: preço de cada fornecedor, o MELHOR (menor) e quem;
    - por fornecedor: total dos itens que cotou e se cotou TODOS (só esses entram em "tudo com um só");
    - totais: pelo melhor preço de cada item, o "tudo com" mais barato entre quem cotou tudo, e a
      economia contra a última compra (só nos itens com referência e com preço)."""
    pf = {}
    for p in precos:
        pf.setdefault(p["cot_forn_id"], {})[p["item_id"]] = _f(p["preco_un"])
    linhas, melhor_total, ref_total, custo_com_ref = [], 0.0, 0.0, 0.0
    for it in itens:
        q = _f(it.get("qt_un"))
        ofertas = {f["id"]: pf.get(f["id"], {}).get(it["id"]) for f in fornecedores}
        validas = {k: v for k, v in ofertas.items() if v}
        melhor_id = min(validas, key=validas.get) if validas else None
        melhor = validas.get(melhor_id)
        if melhor:
            melhor_total += q * melhor
            if _f(it.get("custo_ref")) > 0:
                ref_total += q * _f(it["custo_ref"])
                custo_com_ref += q * melhor
        linhas.append({"item_id": it["id"], "codprod": it["codprod"], "descricao": it.get("descricao"),
                       "qt_un": q, "qtunitcx": it.get("qtunitcx"), "custo_ref": it.get("custo_ref"),
                       "ofertas": ofertas, "melhor_forn": melhor_id, "melhor": melhor})
    por_forn = []
    for f in fornecedores:
        meus = pf.get(f["id"], {})
        total = sum(_f(it.get("qt_un")) * meus[it["id"]] for it in itens if meus.get(it["id"]))
        por_forn.append({"id": f["id"], "codfornec": f["codfornec"], "fornecedor": f["fornecedor"],
                         "n_cotados": sum(1 for it in itens if meus.get(it["id"])),
                         "completo": bool(itens) and all(meus.get(it["id"]) for it in itens),
                         "total": round(total, 2)})
    completos = [x for x in por_forn if x["completo"]]
    tudo_com = min(completos, key=lambda x: x["total"]) if completos else None
    return {"itens": linhas, "fornecedores": por_forn,
            "melhor_total": round(melhor_total, 2),
            "tudo_com": tudo_com,
            "economia": round(ref_total - custo_com_ref, 2) if ref_total else None,
            "n_respondidos": sum(1 for f in fornecedores if f.get("respondido_em"))}


# ═════════════════════════ conferência com o ERP (fase 4) ═════════════════════════
# O ERP não guarda o número da nossa negociação: o vínculo é PROVÁVEL (mesmo fornecedor, mesmos
# produtos, data perto do fechamento) e a tela diz isso. A pessoa confirma ou recusa — e a decisão
# dela vence o cálculo dali em diante.
PEDIDO_ANTES, PEDIDO_DEPOIS = 2, 15          # dias em torno do fechamento em que o pedido pode cair
VERBA_ANTES, VERBA_DEPOIS = 7, 15            # dias em torno da negociação/vencimento da verba
TOL_QTD, TOL_PRECO, TOL_TOTAL = 0.01, 0.005, 0.01


def _n(v):
    return int(_f(v))


def _br(v, casas=0):
    """1234.5 → '1.234,50' (casas=2) — o texto da divergência é lido por gente, não por máquina."""
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def casar_pedido(neg, cab, itens_por_ped, vinc=None):
    """O pedido do ERP que corresponde à negociação FECHADA — ou None.

    Confirmado pela pessoa (ou pelo número que voltou do ERP) vence. Senão, entre os pedidos do
    MESMO fornecedor emitidos de `PEDIDO_ANTES` dias antes a `PEDIDO_DEPOIS` depois do
    fechamento e não recusados, o que tem mais produtos em comum; empate → o mais perto da data.
    Precisa ter pelo menos METADE dos produtos negociados: fornecedor de supermercado recebe pedido
    toda semana, e um pedido com 1 de 3 produtos viraria "pedido diferente do negociado" — alarme
    falso no painel do gestor. Pedido partido em dois a pessoa confirma à mão."""
    vinc = vinc or {}
    por_num = {_n(r.get("NUMPED")): r for r in cab}
    conf = vinc.get("confirmado")
    if conf and conf in por_num:
        return {"numped": conf, "estado": "confirmado", "cab": por_num[conf]}
    fech = _dia(neg.get("fechado_em"))
    if not fech:
        return None
    meus = {it["codprod"] for it in neg.get("itens") or []}
    minimo = max(1, -(-len(meus) // 2))
    melhor = None
    for r in cab:
        num = _n(r.get("NUMPED"))
        if _n(r.get("CODFORNEC")) != _n(neg.get("codfornec")) or num in vinc.get("recusados", set()):
            continue
        dt = _dia(r.get("DTEMISSAO"))
        if not dt or not (fech - timedelta(days=PEDIDO_ANTES) <= dt <= fech + timedelta(days=PEDIDO_DEPOIS)):
            continue
        comuns = len(meus & {_n(i.get("CODPROD")) for i in itens_por_ped.get(num, [])})
        if comuns < minimo:
            continue
        chave = (comuns, -abs((dt - fech).days))
        if melhor is None or chave > melhor[0]:
            melhor = (chave, num, r)
    return {"numped": melhor[1], "estado": "provavel", "cab": melhor[2]} if melhor else None


def conferir_pedido(neg, ped_itens, vltotal):
    """Diferenças entre o negociado e o pedido. Cada uma com o impacto em R$ quando dá para medir.

    ⚠️ O item do pedido no ERP não traz o preço unitário (o preço de tabela vem vazio no Winthor):
    ele só se deduz pelo IPI (VLIPI ÷ PERIPI). Sem IPI, o preço só se confere pelo TOTAL da nota,
    e só quando o pedido tem exatamente os produtos negociados. Fora disso, "não conferível"."""
    neg_it = {it["codprod"]: it for it in neg.get("itens") or []}
    ped = {_n(i.get("CODPROD")): i for i in ped_itens}
    dif, preco_conferido = [], False
    for cod, it in neg_it.items():
        p = ped.get(cod)
        if not p:
            dif.append({"tipo": "falta", "codprod": cod, "descricao": it.get("descricao"),
                        "texto": "negociado e não está no pedido"})
            continue
        qn, qp = _f(it.get("qt_un")), _f(p.get("qtped"))
        if qn and abs(qp - qn) > max(1.0, qn * TOL_QTD):
            dif.append({"tipo": "qtd", "codprod": cod, "descricao": it.get("descricao"), "negociado": qn, "pedido": qp,
                        "valor": round((qp - qn) * _f(it.get("custo_un")), 2),
                        "texto": f"pedido com {_br(qp)} un, negociado {_br(qn)}"})
        ipi, vlipi = _f(p.get("periipi")), _f(p.get("vlipi"))
        if ipi > 0 and vlipi > 0:
            preco_conferido = True
            pp, pn = vlipi / (ipi / 100.0), _f(it.get("custo_un"))
            if pn and pp > pn * (1 + TOL_PRECO):
                dif.append({"tipo": "preco", "codprod": cod, "descricao": it.get("descricao"),
                            "negociado": round(pn, 4), "pedido": round(pp, 4), "valor": round((pp - pn) * min(qn, qp or qn), 2),
                            "texto": f"preço R$ {_br(pp, 2)} no pedido, negociado R$ {_br(pn, 2)}"})
    # produto a MAIS no pedido não é divergência: o comprador negocia 2 itens e pede 30 no mesmo
    # pedido. Só se conta, para a tela dizer — e para o total não ser comparado (não é o mesmo).
    outros = sum(1 for cod in ped if cod not in neg_it)
    mesmos = set(ped) == set(neg_it)
    if not preco_conferido and mesmos and _f(vltotal) > 0 and _f(neg.get("valor_nf")) > 0:
        preco_conferido = True
        vn, vp = _f(neg["valor_nf"]), _f(vltotal)
        if vp > vn * (1 + TOL_TOTAL):
            dif.append({"tipo": "total", "valor": round(vp - vn, 2),
                        "texto": f"nota do pedido R$ {_br(vp, 2)} contra R$ {_br(vn, 2)} negociados"})
    return {"divergencias": dif, "preco_conferido": preco_conferido, "outros_produtos": outros,
            "impacto": round(sum(_f(d.get("valor")) for d in dif if _f(d.get("valor")) > 0), 2)}


def situacao_pedido(neg, casado, conferencia, hoje):
    """`confirmado` | `provavel` | `divergente` | `aguardando` (ainda no prazo) | `sem_pedido`."""
    if casado:
        if conferencia and conferencia["divergencias"]:
            return "divergente"
        return casado["estado"]
    fech = _dia(neg.get("fechado_em"))
    return "aguardando" if fech and (hoje - fech).days <= PEDIDO_DEPOIS else "sem_pedido"


def casar_verba(neg, verbas, hoje, vinc=None):
    """A verba lançada no ERP que corresponde à verba PROMETIDA na negociação.

    → {'estado': 'lancada'|'a_lancar'|'vencida'|None, 'numverba', 'valor', 'data', 'provavel'}.
    Candidata: mesmo fornecedor, não cancelada, emitida de `VERBA_ANTES` dias antes da negociação
    até `VERBA_DEPOIS` depois do vencimento prometido; a de valor mais perto do prometido."""
    prometida = _f(neg.get("verba_valor"))
    if prometida <= 0:
        return {"estado": None}
    vinc = vinc or {}
    por_num = {_n(v.get("NUMVERBA")): v for v in verbas}
    conf = vinc.get("confirmado")
    if conf and conf in por_num:
        v = por_num[conf]
        return {"estado": "lancada", "numverba": conf, "valor": _f(v.get("VALOR")), "data": v.get("DTEMISSAO"), "provavel": False}
    ini = _dia(neg.get("criado_em"))
    venc = _dia(neg.get("verba_vencimento")) or ((_dia(neg.get("fechado_em")) or ini) + timedelta(days=60) if ini else None)
    melhor = None
    for v in verbas:
        num = _n(v.get("NUMVERBA"))
        if _n(v.get("CODFORNEC")) != _n(neg.get("codfornec")) or v.get("DTCANCEL") or num in vinc.get("recusados", set()):
            continue
        dt = _dia(v.get("DTEMISSAO"))
        if not dt or not ini or not venc or not (ini - timedelta(days=VERBA_ANTES) <= dt <= venc + timedelta(days=VERBA_DEPOIS)):
            continue
        dist = abs(_f(v.get("VALOR")) - prometida)
        if melhor is None or dist < melhor[0]:
            melhor = (dist, num, v)
    if melhor:
        v = melhor[2]
        return {"estado": "lancada", "numverba": melhor[1], "valor": _f(v.get("VALOR")), "data": v.get("DTEMISSAO"), "provavel": True}
    return {"estado": "vencida" if venc and hoje > venc else "a_lancar", "vencimento": venc.isoformat() if venc else None}


def pedidos_sem_negociacao(cab, numpeds_casados, cods_comprador, ini, comp_por_cod):
    """Pedidos do ERP emitidos desde `ini`, dos compradores no escopo, que não casaram com
    nenhuma negociação — a medida de quanto a compra passa por fora do registro."""
    out = []
    for r in cab:
        num = _n(r.get("NUMPED"))
        dt = _dia(r.get("DTEMISSAO"))
        cc = _n(r.get("CODCOMPRADOR"))
        if num in numpeds_casados or not dt or dt < ini or (cods_comprador is not None and cc not in cods_comprador):
            continue
        out.append({"numped": num, "data": dt.isoformat(), "codfornec": _n(r.get("CODFORNEC")),
                    "comprador": comp_por_cod.get(cc), "valor": round(_f(r.get("VLTOTAL")), 2)})
    out.sort(key=lambda x: -x["valor"])
    return out


# ═════════════════════════ entregas × capacidade e prazo do fornecedor (fase 5) ═════════════════════════
# A capacidade é do LUGAR que recebe (filial de estoque), em ENTREGAS por dia: vários pedidos do mesmo
# fornecedor no mesmo dia chegam no mesmo caminhão e contam UMA vez. O que ocupa o dia:
#   · pedido do ERP em aberto, na data prevista da MESMA regra do Compras (`EC.previsao_entrega`);
#   · negociação FECHADA cujo pedido ainda não apareceu no ERP (é compra certa, só não lançada);
#   · negociação em aberto com data de entrega — mostrada à parte ("em negociação"), porque pode não fechar.
# Pedido em aberto com a previsão vencida não tem dia: vai para "atrasados" (pode chegar a qualquer hora).
# Vencido há mais de `ATRASO_MAX` dias quase sempre é pedido esquecido aberto no ERP: conta à parte,
# senão o número vira ruído (na base de teste eram 200).
ATRASO_MAX = 30
DIAS_SEMANA = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
SEM_RECEBIMENTO_PADRAO = [6]                     # domingo


def prazo_fornecedor(lead, prazo_cadastro, padrao=7):
    """Em quantos dias este fornecedor entrega DE VERDADE, e quanto atrasa contra o que promete.

    `lead` = linha da aba Lead time (`lead_real` só dos pedidos que não entraram no mesmo dia, e
    `confiavel` com amostra suficiente). Sem histórico confiável, vale o cadastro; sem cadastro, o padrão."""
    lead = lead or {}
    real, prom = _f(lead.get("lead_real")) or None, (_f(lead.get("prazo_manual")) or _f(prazo_cadastro)) or None
    if real and lead.get("confiavel"):
        atraso = round(real - prom) if prom and real - prom >= 1 else 0
        txt = f"costuma levar {real:.0f} dias ({int(_f(lead.get('n')))} pedidos)"
        if atraso:
            txt += f"; promete {prom:.0f}: atrasa {atraso}"
        return {"dias": int(round(real)), "fonte": "historico", "atraso": atraso, "texto": txt}
    if prom:
        return {"dias": int(prom), "fonte": "cadastro", "atraso": 0,
                "texto": f"{prom:.0f} dias pelo cadastro" + (" (poucos pedidos para medir)" if real else " (sem histórico)")}
    return {"dias": padrao, "fonte": "padrao", "atraso": 0, "texto": f"sem prazo conhecido: {padrao} dias"}


def _aberto(r):
    if "_itens_em_aberto" in r:
        return bool(r["_itens_em_aberto"])
    return not r.get("DTENTRADAESTOQUE") and _f(r.get("VLENTREGUE")) < _f(r.get("VLTOTAL")) - 0.01


def entregas_previstas(cab, forn_map, fechadas_sem_pedido, abertas, hoje, previsao):
    """→ (eventos com dia, atrasados). Cada evento: {data, filial, codfornec, fornecedor, origem, ref,
    valor, codcomprador}. `previsao(row, forn)` é a do Compras (injetada: este módulo é puro)."""
    eventos, atrasados = [], []
    for r in cab:
        if not _aberto(r):
            continue
        cf = _n(r.get("CODFORNEC"))
        forn = (forn_map or {}).get(cf) or {}
        dt, estimada = previsao(r, forn)
        ev = {"filial": str(r.get("CODFILIAL") or "").strip(), "codfornec": cf, "origem": "pedido",
              "fornecedor": (forn.get("FORNECEDOR") or str(cf)).strip(), "ref": _n(r.get("NUMPED")),
              "valor": round(_f(r.get("VLTOTAL")) - _f(r.get("VLENTREGUE")), 2), "estimada": bool(estimada),
              "codcomprador": _n(r.get("CODCOMPRADOR")) or None}
        if not dt:
            continue
        if dt < hoje:
            atrasados.append({**ev, "data": dt.isoformat(), "dias_atraso": (hoje - dt).days,
                              "esquecido": (hoje - dt).days > ATRASO_MAX})
        else:
            eventos.append({**ev, "data": dt.isoformat()})
    for origem, negs in (("fechada", fechadas_sem_pedido), ("negociacao", abertas)):
        for n in negs:
            dt = _dia(n.get("entrega_prevista"))
            if not dt or dt < hoje or not n.get("filial_entrega"):
                continue
            eventos.append({"data": dt.isoformat(), "filial": str(n["filial_entrega"]), "codfornec": _n(n.get("codfornec")),
                            "fornecedor": n.get("fornecedor"), "origem": origem, "ref": n["id"],
                            "valor": _f(n.get("valor_nf")), "estimada": False, "codcomprador": n.get("codcomprador")})
    atrasados.sort(key=lambda x: -x["dias_atraso"])
    return eventos, atrasados


def _ocupacao(evs):
    """Entregas do dia = fornecedores distintos; "certas" se ao menos um evento do fornecedor é pedido/fechada."""
    por_forn = {}
    for e in evs:
        por_forn.setdefault(e["codfornec"], set()).add(e["origem"])
    certas = sum(1 for o in por_forn.values() if o & {"pedido", "fechada"})
    return {"entregas": len(por_forn), "certas": certas, "em_negociacao": len(por_forn) - certas}


def agenda(eventos, filiais, capacidade, sem_recebimento, hoje, dias=14):
    """{filial: [{data, dia_semana, entregas, certas, em_negociacao, capacidade, lotado, sem_recebimento}]}.
    Capacidade ausente ou 0 = sem limite (nunca lota)."""
    capacidade, fechado = capacidade or {}, set(sem_recebimento if sem_recebimento is not None else SEM_RECEBIMENTO_PADRAO)
    por = {}
    for e in eventos:
        por.setdefault((e["filial"], e["data"]), []).append(e)
    out = {}
    for f in filiais:
        cap = _n(capacidade.get(str(f)))
        linha = []
        for i in range(dias):
            d = hoje + timedelta(days=i)
            oc = _ocupacao(por.get((str(f), d.isoformat()), []))
            linha.append({"data": d.isoformat(), "dia_semana": DIAS_SEMANA[d.weekday()], **oc,
                          "capacidade": cap or None, "lotado": bool(cap) and oc["entregas"] > cap,
                          "cheio": bool(cap) and oc["entregas"] >= cap, "sem_recebimento": d.weekday() in fechado})
        out[str(f)] = linha
    return out


def checar_dia(eventos, filial, data, codfornec, capacidade, sem_recebimento, hoje, excluir=None, busca=30):
    """A data escolhida no formulário cabe? → {ok, motivo, entregas, capacidade, ja_vem, proximo_livre}.

    `ja_vem`: o fornecedor já tem entrega nesse dia e lugar — vem no mesmo caminhão, não ocupa vaga.
    `excluir`: a própria negociação (ao editar) não conta contra ela mesma."""
    filial, codfornec = str(filial), _n(codfornec)
    cap = _n((capacidade or {}).get(filial))
    fechado = set(sem_recebimento if sem_recebimento is not None else SEM_RECEBIMENTO_PADRAO)
    evs = [e for e in eventos if e["filial"] == filial and not (excluir and e["origem"] != "pedido" and e["ref"] == excluir)]

    def situacao(d):
        do_dia = [e for e in evs if e["data"] == d.isoformat()]
        ja = any(e["codfornec"] == codfornec for e in do_dia)
        n = len({e["codfornec"] for e in do_dia})
        if d.weekday() in fechado:
            return "sem_recebimento", n, ja
        if cap and not ja and n >= cap:
            return "lotado", n, ja
        return None, n, ja

    d = _dia(data)
    if not d:
        return {"ok": True}
    motivo, n, ja = situacao(d)
    out = {"ok": motivo is None, "motivo": motivo, "entregas": n, "capacidade": cap or None, "ja_vem": ja,
           "dia_semana": DIAS_SEMANA[d.weekday()]}
    if motivo:
        x = max(d, hoje)
        for _ in range(busca):
            x += timedelta(days=1)
            if situacao(x)[0] is None:
                out["proximo_livre"] = x.isoformat()
                out["proximo_dia_semana"] = DIAS_SEMANA[x.weekday()]
                break
    return out


def dias_lotados(ag, nomes, hoje, dias=7):
    """Pendências do painel: dia (nos próximos `dias`) com mais entregas que a capacidade."""
    out = []
    for f, linha in ag.items():
        for d in linha[:dias]:
            if d["lotado"] and not d["sem_recebimento"]:
                out.append({"tipo": "dia_lotado", "filial": f, "data": d["data"], "valor": 0,
                            "titulo": f"{nomes.get(f) or 'Filial ' + f}: {d['entregas']} entregas em {d['dia_semana']} "
                                      f"{_dia(d['data']).strftime('%d/%m')}",
                            "texto": f"a capacidade é {d['capacidade']} por dia"
                                     + (f"; {d['em_negociacao']} ainda em negociação — dá para mudar a data" if d["em_negociacao"] else "")})
    return out
