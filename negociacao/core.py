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
