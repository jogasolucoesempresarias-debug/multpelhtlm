"""Oportunidades (PLANO-COTACOES §7, fase E): o fornecedor oferece um lote pelo portal e o comprador
recebe a análise pronta. Conta PURA, sem banco nem tela (testável com o exemplo da especificação).

Réguas:
- quantidade sempre em UNIDADES; o vendedor digita como vende (embalagens × preço da embalagem);
- cobertura = disponível ÷ giro diário, arredondada PARA CIMA (a mesma do Gestão de Estoque);
  sem giro positivo é "não calculável" — nunca zero nem infinito;
- pedido em aberto é um cenário SEPARADO: pode atrasar ou não chegar, não entra na conta principal;
- custo do lote é com o frete diluído; a margem é BRUTA e estimada (antes de tributos e despesas);
- os sinais explicam, não decidem: custo abaixo do preço de venda nunca vira "pode comprar".
"""
import math
from datetime import timedelta

from . import core

VALIDADE_MAX_DIAS = 180
PERTO_DE_VENCER_DIAS = 2
SEM_GIRO = 9999                       # o Compras usa 9999 para "não calculável"

STATUS = {"nova": "Esperando o comprador", "aceita": "Aceita para negociar", "recusada": "Recusada",
          "retirada": "Retirada pelo fornecedor", "vencida": "Venceu sem resposta"}


def _numero(v, nome, minimo=0.0, maximo=1e9, inteiro=False, acima=False):
    """Número do formulário. ValueError com frase para a tela."""
    try:
        if isinstance(v, bool) or v in (None, ""):
            raise ValueError
        x = core._num_br(v)
        if not math.isfinite(x):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"Informe {nome}.") from None
    if x < minimo or (acima and x <= minimo) or x > maximo:
        raise ValueError(f"Confira {nome}.")
    if inteiro:
        if abs(x - round(x)) > 1e-9:
            raise ValueError(f"{nome[0].upper() + nome[1:]}: use número inteiro.")
        return int(round(x))
    return x


def validar_oferta(b, hoje):
    """Corpo do formulário do vendedor → campos da oferta. Produto, fornecedor e filial são conferidos
    por quem chama (dependem do cadastro)."""
    if not isinstance(b, dict):
        raise ValueError("Envio inválido.")
    validade = core._dia(b.get("validade"))
    if not validade:
        raise ValueError("Informe até quando a oferta vale.")
    if validade < hoje:
        raise ValueError("A validade da oferta já passou.")
    if validade > hoje + timedelta(days=VALIDADE_MAX_DIAS):
        raise ValueError(f"Validade de no máximo {VALIDADE_MAX_DIAS} dias.")
    sem_frete = b.get("sem_frete") is True
    out = {
        "emb_qt": _numero(b.get("emb_qt"), "quantas unidades vêm na embalagem", 1, 100000, inteiro=True),
        "qt_emb": _numero(b.get("qt_emb"), "quantas embalagens tem o lote", 1, 1000000, inteiro=True),
        "preco_emb": round(_numero(b.get("preco_emb"), "o preço da embalagem", 0, 1e7, acima=True), 4),
        "sem_frete": sem_frete,
        "frete": 0.0 if sem_frete else round(_numero(b.get("frete"), "o valor do frete (ou marque sem frete)", 0, 1e7), 2),
        "prazo_dias": _numero(b.get("prazo_dias"), "o prazo de entrega em dias", 0, 365, inteiro=True),
        "condicao_pgto": str(b.get("condicao_pgto") or "").strip()[:120] or None,
        "validade": validade,
        "obs": str(b.get("obs") or "").strip()[:500] or None,
    }
    return out


def vencida(of, hoje):
    v = core._dia(of.get("validade"))
    return bool(v and v < hoje)


def situacao(of, hoje):
    """Situação que se mostra: a oferta nova que passou da validade está VENCIDA (não depende de
    tarefa agendada que a marque)."""
    return "vencida" if of["status"] == "nova" and vencida(of, hoje) else of["status"]


def totais(of):
    qt = core._f(of["emb_qt"]) * core._f(of["qt_emb"])
    merc = core._f(of["preco_emb"]) * core._f(of["qt_emb"])
    frete = 0.0 if of.get("sem_frete") else core._f(of.get("frete"))
    return {"qt_un": qt, "mercadorias": round(merc, 2), "frete": round(frete, 2), "total": round(merc + frete, 2),
            "preco_un": merc / qt if qt else 0.0, "custo_un": (merc + frete) / qt if qt else 0.0}


def _cobertura(qt, giro):
    if giro <= 0:
        return None
    return 0 if qt <= 0 else math.ceil(round(qt / giro, 6))


def analisar(of, produto, limite_dias, hoje, venda_periodo="últimos 90 dias"):
    """A oferta contra o estoque, o giro, o custo e a venda do item. `produto` = ficha do Gestão de
    Estoque (ou None: sem correspondência → só os totais, sem análise)."""
    t = totais(of)
    base = {**{k: round(v, 4) for k, v in t.items()}, "sem_analise": None, "sinais": [], "limite_dias": limite_dias,
            "venda_periodo": venda_periodo}
    if not produto:
        motivo = ("O fornecedor não achou o código no cadastro. Ligue a oferta ao produto para ver a análise."
                  if not of.get("codprod") else "Produto sem ficha de estoque nesta filial: não há giro nem custo para comparar.")
        return {**base, "sem_analise": motivo, "sinais": [{"codigo": "sem_produto", "nivel": "atencao", "texto": motivo}]}
    disp, giro = core._f(produto.get("qtdisp")), core._f(produto.get("giro_dia"))
    aberto = core._f(produto.get("qtd_ja_pedida"))
    venda = core._f(produto.get("preco_venda")) or None
    # referência: a última entrada; sem ela, o custo do cadastro — a MESMA escolha da negociação criada no aceite
    ult = core._f(produto.get("custo_ult_ent")) or None
    ref = ult or core._f(produto.get("custo_unit")) or None
    nome_ref = "da última entrada" if ult else "do custo do cadastro"
    atual, com = _cobertura(disp, giro), _cobertura(disp + t["qt_un"], giro)
    com_aberto = _cobertura(disp + aberto + t["qt_un"], giro) if aberto > 0 else None
    margem = 100.0 * (venda - t["custo_un"]) / venda if venda else None
    dif = 100.0 * (t["custo_un"] - ref) / ref if ref else None

    s = []

    def sinal(codigo, nivel, texto):
        s.append({"codigo": codigo, "nivel": nivel, "texto": texto})

    if atual is None:
        sinal("sem_giro", "atencao", "Cobertura não calculável: o item não tem venda média positiva.")
    elif limite_dias and com > limite_dias:
        sinal("excesso", "ruim", f"Com o lote a cobertura vai a {core._br(com)} dias, acima do limite de {int(limite_dias)}.")
    elif limite_dias and com_aberto and com_aberto > limite_dias:
        sinal("excesso_aberto", "atencao", f"Somando o pedido em aberto a cobertura vai a {core._br(com_aberto)} dias, "
                                           f"acima do limite de {int(limite_dias)}.")
    if dif is None:
        sinal("sem_custo", "atencao", "Sem custo anterior para comparar.")
    elif dif < -0.05:
        sinal("custo_abaixo", "bom", f"Custo {_pct(-dif)} abaixo {nome_ref}.")
    elif dif > 0.05:
        sinal("custo_acima", "ruim", f"Custo {_pct(dif)} acima {nome_ref}.")
    if margem is None:
        sinal("sem_venda", "atencao", f"Sem preço de venda nos {venda_periodo}: margem não calculável.")
    elif margem <= 0:
        sinal("margem_negativa", "ruim", "O custo com frete não deixa margem no preço de venda recente.")
    dias = (core._dia(of["validade"]) - hoje).days if of.get("validade") else None
    if dias is not None and dias < 0:
        sinal("vencida", "ruim", "A oferta venceu: não pode mais ser aceita.")
    elif dias is not None and dias <= PERTO_DE_VENCER_DIAS:
        sinal("vence_logo", "atencao", "A oferta vence hoje." if dias == 0 else f"A oferta vence em {dias} {'dia' if dias == 1 else 'dias'}.")
    return {**base, "disponivel": disp, "giro_dia": giro, "pedido_aberto": aberto or None,
            "cobertura_atual": atual, "cobertura_com": com, "cobertura_com_aberto": com_aberto,
            "preco_venda": venda, "custo_ref": ref, "custo_ref_fonte": ("entrada" if ult else "cadastro") if ref else None,
            "custo_ref_data": produto.get("dtultent") if ult else None,
            "custo_dif_pct": round(dif, 1) if dif is not None else None,
            "margem_pct": round(margem, 1) if margem is not None else None, "sinais": s}


def _pct(v):
    return f"{v:.1f}%".replace(".", ",")


def mudou(vistos, sinais):
    """Apareceu alerta que o comprador ainda não tinha visto? (dados novos entre abrir e aceitar)"""
    v = set(vistos or [])
    return [x for x in sinais if x["nivel"] != "bom" and x["codigo"] not in v]
