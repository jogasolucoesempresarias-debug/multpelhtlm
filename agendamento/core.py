"""Regras puras do Agendamento de recebimento (sem banco, sem Flask — testáveis direto).

Fase 0: a CONFIGURAÇÃO de cada local de recebimento (loja/depósito = filial de estoque) e a conta
que transforma "docas × horário × tempo de descarga" em quantos caminhões cabem no dia.

⚠️ O tempo de descarga é a base de toda a agenda: o documento que originou o módulo insiste que a
agenda só fecha se a descarga daquela carga cabe na doca livre. Valor chutado faz a agenda mentir
no primeiro dia — por isso a tela mostra o efeito ("≈ 18 caminhões por dia") a cada número mudado,
e a Portaria (fase 1) mede o tempo real para afinar.
"""
import math
import re

DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
TIPOS_CARGA = {"seco": "Seco", "resfriado": "Resfriado", "congelado": "Congelado"}

# Horário que vem pronto (o comum em supermercado): o gestor só ajusta o que for diferente.
HORARIOS_PADRAO = {"0": ["06:00", "14:00"], "1": ["06:00", "14:00"], "2": ["06:00", "14:00"],
                   "3": ["06:00", "14:00"], "4": ["06:00", "14:00"], "5": ["06:00", "11:00"], "6": None}
DOCAS_PADRAO = 2

REGRAS_PADRAO = {
    "slot_min": 30,            # a agenda anda de meia em meia hora
    "folga_pct": 10,           # % das vagas guardada para encaixe/imprevisto (só o recebimento usa)
    "antecedencia_h": 24,      # agendar, trocar e cancelar: no mínimo com esta antecedência
    "tolerancia_min": 30,      # passou disto sem chegar → "não compareceu"
    "descarga": {
        "base_min": 15,                                           # encostar, abrir, papelada
        "min_palete": {"seco": 3, "resfriado": 4, "congelado": 5},
        "volumes_por_palete": 60,                                 # carga batida → paletes equivalentes
        "fator_batida": 2.5,                                      # descarregar volume a volume demora mais
    },
    "carga_media_paletes": 12,                                    # só para a estimativa da tela
}

_HORA = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def minutos(hhmm):
    m = _HORA.match(str(hhmm or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _num(v, minimo, maximo, nome, inteiro=False):
    try:
        x = float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError(f"{nome}: número inválido.")
    if not (minimo <= x <= maximo):
        raise ValueError(f"{nome}: entre {minimo:g} e {maximo:g}.")
    return int(round(x)) if inteiro else x


def validar_local(d):
    """{docas, horarios, ativo} vindo da tela → dados limpos. ValueError com a mensagem para a tela."""
    d = d or {}
    docas = _num(d.get("docas"), 1, 50, "Docas", inteiro=True)
    horarios, algum = {}, False
    for i in range(7):
        h = (d.get("horarios") or {}).get(str(i))
        if not h:
            horarios[str(i)] = None
            continue
        ab, fe = minutos(h[0] if len(h) > 0 else None), minutos(h[1] if len(h) > 1 else None)
        if ab is None or fe is None:
            raise ValueError(f"{DIAS[i]}: horário no formato 06:00.")
        if fe - ab < 30:
            raise ValueError(f"{DIAS[i]}: o recebimento fecha antes de abrir (ou fica aberto menos de 30 min).")
        horarios[str(i)] = [h[0], h[1]]
        algum = True
    if not algum:
        raise ValueError("Algum dia da semana precisa receber.")
    return {"docas": docas, "horarios": horarios, "ativo": bool(d.get("ativo", True))}


def validar_regras(d):
    d = d or {}
    desc = d.get("descarga") or {}
    mp = desc.get("min_palete") or {}
    out = {
        "slot_min": int(_num(d.get("slot_min", 30), 15, 120, "Intervalo da agenda", inteiro=True)),
        "folga_pct": _num(d.get("folga_pct"), 0, 50, "Folga para encaixe (%)", inteiro=True),
        "antecedencia_h": _num(d.get("antecedencia_h"), 0, 168, "Antecedência mínima (h)", inteiro=True),
        "tolerancia_min": _num(d.get("tolerancia_min"), 5, 240, "Tolerância de atraso (min)", inteiro=True),
        "descarga": {
            "base_min": _num(desc.get("base_min"), 0, 120, "Tempo fixo por caminhão (min)", inteiro=True),
            "min_palete": {k: _num(mp.get(k), 0.5, 60, f"Minutos por palete ({TIPOS_CARGA[k].lower()})")
                           for k in TIPOS_CARGA},
            "volumes_por_palete": _num(desc.get("volumes_por_palete"), 5, 500, "Volumes por palete (carga batida)", inteiro=True),
            "fator_batida": _num(desc.get("fator_batida"), 1, 10, "Carga batida demora (vezes)"),
        },
        "carga_media_paletes": _num(d.get("carga_media_paletes", 12), 1, 60, "Carga média (paletes)", inteiro=True),
    }
    if out["slot_min"] not in (15, 20, 30, 45, 60, 90, 120):
        raise ValueError("Intervalo da agenda: 15, 20, 30, 45, 60, 90 ou 120 minutos.")
    return out


def duracao_descarga(regras, paletes=0, volumes=0, tipo="seco", batida=False):
    """Minutos de doca que a carga ocupa, arredondados para o intervalo da agenda.

    Paletizada: fixo + paletes × minutos do tipo. Batida (volume solto): os volumes viram paletes
    equivalentes e cada um demora `fator_batida` vezes mais. Nunca menos que um intervalo."""
    r = regras or REGRAS_PADRAO
    d = r["descarga"]
    por = float(d["min_palete"].get(tipo, d["min_palete"]["seco"]))
    if batida:
        eq = (float(volumes or 0) / float(d["volumes_por_palete"])) if volumes else float(paletes or 0)
        corpo = eq * por * float(d["fator_batida"])
    else:
        corpo = float(paletes or 0) * por
    total = float(d["base_min"]) + corpo
    slot = int(r["slot_min"])
    return max(slot, int(math.ceil(total / slot) * slot))


def minutos_abertos(horarios, dia):
    h = (horarios or {}).get(str(dia))
    if not h:
        return 0
    return max(0, minutos(h[1]) - minutos(h[0]))


def estimativa(local, regras):
    """Quantos caminhões de carga média cabem por dia, já tirando a folga — o número que diz ao
    gestor se a configuração faz sentido. Por dia da semana e no total da semana."""
    r = regras or REGRAS_PADRAO
    dur = duracao_descarga(r, paletes=r.get("carga_media_paletes", 12))
    livre = 1 - float(r["folga_pct"]) / 100
    por_dia = []
    for i in range(7):
        m = minutos_abertos(local.get("horarios"), i)
        n = int((m // dur) * int(local.get("docas") or 0) * livre) if m else 0
        por_dia.append({"dia": DIAS[i], "aberto": bool(m), "caminhoes": n,
                        "janela": (local.get("horarios") or {}).get(str(i))})
    return {"duracao_carga_media": dur, "por_dia": por_dia,
            "semana": sum(d["caminhoes"] for d in por_dia),
            "dia_util": max((d["caminhoes"] for d in por_dia), default=0)}


def papel(role, gestor_recebimento):
    """`gestor` configura (lojas, docas, horários, regras); `recebimento` opera (agenda e portaria)."""
    return "gestor" if role == "admin" or gestor_recebimento else "recebimento"


# ═════════════════════════ fase 1: agenda interna + portaria ═════════════════════════
# ⚠️ HORA: o servidor de produção roda em UTC. Toda hora é gravada com fuso (TIMESTAMPTZ) e
# calculada no horário de Brasília. Fuso FIXO −03:00 de propósito: o Brasil não tem horário de
# verão desde 2019, e o contêiner pode não ter a base de fusos (zoneinfo) instalada.
from datetime import datetime, timedelta, timezone  # noqa: E402

BRT = timezone(timedelta(hours=-3), "BRT")

STATUS = {
    "pendente": "Esperando o comprador", "agendado": "Agendado", "chegou": "Chegou", "na_doca": "Na doca", "descarregado": "Descarregado",
    "liberado": "Liberado", "nao_compareceu": "Não compareceu", "recusado": "Recusado", "cancelado": "Cancelado",
}
# ⚠️ "pendente" (corte esperando o aceite do comprador) SEGURA a doca: o fornecedor escolheu e coube. Só não
# está confirmado. Quem filtra situação no banco usa estas tuplas (`store.py`), nunca uma lista à mão.
ATIVOS = ("pendente", "agendado", "chegou", "na_doca", "descarregado", "nao_compareceu")   # ocupam ou podem ocupar a doca
OCUPA_DOCA = ("pendente", "agendado", "chegou", "na_doca", "descarregado", "liberado")     # contam na agenda do dia
MOTIVOS_RECUSA = {"divergencia": "Nota diferente do pedido", "avaria": "Avaria", "fora_horario": "Fora do horário",
                  "sem_agendamento": "Sem agendamento", "outro": "Outro motivo"}

# Ação da portaria → de onde pode sair, para onde vai e qual hora ela grava.
TRANSICOES = {
    "chegou":      {"de": ("agendado", "pendente", "nao_compareceu"), "para": "chegou", "campo": "chegou_em"},
    "doca":        {"de": ("chegou",), "para": "na_doca", "campo": "doca_em"},
    "descarregou": {"de": ("na_doca",), "para": "descarregado", "campo": "descarregou_em"},
    "liberar":     {"de": ("descarregado",), "para": "liberado", "campo": "liberado_em"},
    "recusar":     {"de": ("agendado", "pendente", "chegou", "na_doca", "nao_compareceu"), "para": "recusado", "campo": "recusado_em"},
    "nao_veio":    {"de": ("agendado", "pendente"), "para": "nao_compareceu", "campo": None},
    "cancelar":    {"de": ("agendado", "pendente"), "para": "cancelado", "campo": "cancelado_em"},
}
PROXIMO = {"agendado": "chegou", "pendente": "chegou", "nao_compareceu": "chegou", "chegou": "doca", "na_doca": "descarregou",
           "descarregado": "liberar"}
ROTULO_ACAO = {"chegou": "Chegou", "doca": "Na doca", "descarregou": "Descarregou", "liberar": "Liberar"}


def agora_brt():
    return datetime.now(BRT)


def _dt(v):
    if v is None or isinstance(v, datetime):
        return v.astimezone(BRT) if v else None
    return datetime.fromisoformat(str(v)).astimezone(BRT)


def em_brt(dia, hhmm):
    """date + "06:30" → datetime com fuso de Brasília."""
    m = minutos(hhmm)
    return datetime(dia.year, dia.month, dia.day, m // 60, m % 60, tzinfo=BRT)


def janela_do_dia(local, dia):
    h = (local.get("horarios") or {}).get(str(dia.weekday()))
    if not h:
        return None
    return em_brt(dia, h[0]), em_brt(dia, h[1])


def _sobrepoe(a_ini, a_fim, b_ini, b_fim):
    return a_ini < b_fim and b_ini < a_fim


def docas_livres(ocupados, docas, ini, fim):
    """Docas (1..n) sem nada marcado entre ini e fim. `ocupados` = [(doca, ini, fim)]."""
    tomadas = {d for d, oi, of in ocupados if _sobrepoe(ini, fim, oi, of)}
    return [d for d in range(1, int(docas) + 1) if d not in tomadas]


def minutos_reservados(ocupados_normais):
    return sum((of - oi).total_seconds() / 60 for _d, oi, of in ocupados_normais)


def janelas(local, regras, dia, duracao, ocupados, agora=None, encaixe=False, ocupados_normais=None):
    """Horários em que a carga CABE: [{inicio, hora, doca}] em ordem.

    - só dentro do horário de recebimento do dia e nunca no passado;
    - com uma doca livre durante TODA a descarga (`duracao` minutos);
    - a FOLGA (% da capacidade do dia) fica para o recebimento: um agendamento normal só entra se o
      tempo de doca já reservado no dia + esta descarga couber no que sobra tirando a folga.
      Encaixe (`encaixe=True`) pode usar a folga."""
    jd = janela_do_dia(local, dia)
    if not jd:
        return []
    abre, fecha = jd
    passo = timedelta(minutes=int(regras["slot_min"]))
    dur = timedelta(minutes=int(duracao))
    if not encaixe:
        cap = int(local["docas"]) * (fecha - abre).total_seconds() / 60 * (1 - float(regras["folga_pct"]) / 100)
        if minutos_reservados(ocupados_normais if ocupados_normais is not None else ocupados) + duracao > cap + 1e-6:
            return []
    out, t = [], abre
    while t + dur <= fecha:
        if agora is None or t >= agora:
            livres = docas_livres(ocupados, local["docas"], t, t + dur)
            if livres:
                out.append({"inicio": t.isoformat(), "hora": t.strftime("%H:%M"), "doca": livres[0]})
        t += passo
    return out


def transicao(status, acao):
    """Status novo para a ação da portaria — ou ValueError com a frase para a tela."""
    t = TRANSICOES.get(acao)
    if not t:
        raise ValueError("Ação desconhecida.")
    if status not in t["de"]:
        raise ValueError(f"Não dá para \"{acao}\" um caminhão {STATUS.get(status, status).lower()}.")
    return t["para"], t["campo"]


def atrasado_demais(ag, agora, tolerancia_min):
    """Agendado que passou da tolerância sem chegar vira "não compareceu" (o motivo é automático)."""
    return ag["status"] in ("agendado", "pendente") and agora > _dt(ag["inicio"]) + timedelta(minutes=int(tolerancia_min))


def _min(a, b):
    a, b = _dt(a), _dt(b)
    return (b - a).total_seconds() / 60 if a and b else None


def medidas(ag, tolerancia_min):
    """Os números que a portaria mede: espera na fila, tempo de doca, atraso na chegada."""
    atraso = _min(ag.get("inicio"), ag.get("chegou_em"))
    return {"espera_min": _min(ag.get("chegou_em"), ag.get("doca_em")),
            "doca_min": _min(ag.get("doca_em"), ag.get("descarregou_em")),
            "atraso_min": atraso,
            "pontual": None if atraso is None else atraso <= int(tolerancia_min)}


def _media(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def resumo(ags, tolerancia_min):
    """Painel do dia / período: quantos, quantos pontuais, espera e doca médias, faltas."""
    ms = [medidas(a, tolerancia_min) for a in ags]
    vieram = [m for a, m in zip(ags, ms) if a.get("chegou_em")]
    return {
        "total": len(ags),
        "no_patio": sum(1 for a in ags if a["status"] == "chegou"),
        "na_doca": sum(1 for a in ags if a["status"] == "na_doca"),
        "descarregados": sum(1 for a in ags if a["status"] in ("descarregado", "liberado")),
        "aguardando": sum(1 for a in ags if a["status"] in ("agendado", "pendente")),
        "nao_compareceu": sum(1 for a in ags if a["status"] == "nao_compareceu"),
        "recusados": sum(1 for a in ags if a["status"] == "recusado"),
        "pontual_pct": round(100 * sum(1 for m in vieram if m["pontual"]) / len(vieram)) if vieram else None,
        "espera_media": _media([m["espera_min"] for m in ms]),
        "doca_media": _media([m["doca_min"] for m in ms]),
    }


def por_fornecedor(ags, tolerancia_min):
    """Por fornecedor: entregas, % pontual, faltas, recusas, espera e doca médias, doca contra o
    previsto. É a matéria-prima da nota do fornecedor (fase 4); aqui só os números, abertos."""
    grupos = {}
    for a in ags:
        if a["status"] == "cancelado":
            continue
        grupos.setdefault(a["codfornec"], []).append(a)
    out = []
    for cod, lista in grupos.items():
        r = resumo(lista, tolerancia_min)
        prev = [(_min(a["inicio"], a["fim"]), medidas(a, tolerancia_min)["doca_min"]) for a in lista]
        acima = [d - p for p, d in prev if p and d is not None]
        out.append({"codfornec": cod, "fornecedor": lista[0].get("fornecedor"), "agendados": len(lista),
                    "entregas": sum(1 for a in lista if a.get("chegou_em")),
                    "pontual_pct": r["pontual_pct"], "faltas": r["nao_compareceu"], "recusas": r["recusados"],
                    "espera_media": r["espera_media"], "doca_media": r["doca_media"],
                    "doca_vs_previsto": _media(acima)})
    out.sort(key=lambda x: (-(x["faltas"] or 0), x["pontual_pct"] if x["pontual_pct"] is not None else 101))
    return out


def validar_carga(d):
    """{tipo, batida, paletes, volumes, peso, veiculo, obs} vindo da tela."""
    d = d or {}
    tipo = d.get("tipo") if d.get("tipo") in TIPOS_CARGA else "seco"
    batida = bool(d.get("batida"))
    paletes = _num(d.get("paletes") or 0, 0, 60, "Paletes", inteiro=True)
    volumes = _num(d.get("volumes") or 0, 0, 20000, "Volumes", inteiro=True)
    if batida and not volumes and not paletes:
        raise ValueError("Carga batida: informe os volumes.")
    if not batida and not paletes:
        raise ValueError("Informe quantos paletes.")
    return {"tipo": tipo, "batida": batida, "paletes": paletes, "volumes": volumes,
            "peso": _num(d.get("peso") or 0, 0, 60000, "Peso (kg)", inteiro=True) or None,
            "veiculo": (str(d.get("veiculo") or "").strip()[:40] or None)}


def placa_limpa(p):
    p = re.sub(r"[^A-Za-z0-9]", "", str(p or "")).upper()
    return p[:8] or None

# ═════════════════════════ fase 2: o fornecedor agenda (link ou portal) ═════════════════════════
CORTE = {"pendente": "Esperando o comprador aceitar", "aceito": "Entrega menor aceita", "recusado": "O comprador prefere esperar completar"}
MOTIVOS_CANCELA = {"fornecedor": "Cancelado pelo fornecedor", "mercado": "Cancelado pelo mercado",
                   "completar": "O comprador prefere receber o pedido completo"}
DIAS_A_FRENTE = 21                        # até quando o link oferece horário


def itens_da_entrega(abertos, entrada):
    """O que vai no caminhão, item a item. `abertos`: {numped: [{codprod, descricao, qt_aberta, qtunitcx}]} dos
    pedidos escolhidos; `entrada`: [{numped, codprod, qt}] só do que MUDOU (padrão: vai tudo).

    → (itens, tem_corte). Mandar a mais que o pedido não é opção: vira nota diferente do pedido."""
    mudou = {}
    for e in entrada or []:
        try:
            chave = (int(e["numped"]), int(e["codprod"]))
        except (KeyError, TypeError, ValueError):
            raise ValueError("Item inválido.")
        mudou[chave] = _num(e.get("qt"), 0, 1e7, "Quantidade")
    itens, corte = [], False
    for numped, lista in (abertos or {}).items():
        for it in lista:
            ab = float(it["qt_aberta"])
            vai = mudou.pop((int(numped), int(it["codprod"])), ab)
            if vai > ab + 1e-6:
                raise ValueError(f"{it.get('descricao') or it['codprod']}: o pedido tem {ab:g} em aberto.")
            corte = corte or vai < ab - 1e-6
            itens.append({"numped": int(numped), "codprod": int(it["codprod"]), "descricao": it.get("descricao"),
                          "qt_aberta": ab, "qt_vai": vai, "qtunitcx": it.get("qtunitcx")})
    if mudou:
        raise ValueError("Há item que não é destes pedidos.")
    if itens and not any(i["qt_vai"] > 0 for i in itens):
        raise ValueError("Nenhum produto vai nesta entrega.")
    return itens, corte


def cortes(itens):
    """Só os itens que vão a menos que o pedido."""
    return [i for i in itens or [] if float(i["qt_vai"]) < float(i["qt_aberta"]) - 1e-6]


def dentro_do_prazo(inicio, agora, antecedencia_h):
    """O fornecedor ainda pode marcar, trocar ou cancelar este horário? (antecedência mínima)"""
    return _dt(inicio) - agora >= timedelta(hours=float(antecedencia_h))


def janelas_fornecedor(local, regras, dia, duracao, ocupados, normais, agora):
    """As janelas do dia que o FORNECEDOR pode escolher: sem folga e respeitando a antecedência mínima."""
    return [j for j in janelas(local, regras, dia, duracao, ocupados, agora=agora, ocupados_normais=normais)
            if dentro_do_prazo(j["inicio"], agora, regras["antecedencia_h"])]


# ═════════════════════════ fase 3: nota × pedido × confirmado ═════════════════════════
TOL_QTD, TOL_PRECO = 0.005, 0.01          # 0,5% na quantidade (mínimo 1 un) e 1% no preço: o resto é arredondamento


def _br(v, casas=0):
    return f"{float(v):,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def conferir_nota(itens, nota_itens, precos=None):
    """Confere a NOTA contra o que foi confirmado para esta entrega (pedido menos o corte aceito).

    `itens`: o que vai no caminhão (`itens_da_entrega`); `nota_itens`: [{codprod|None, descricao, qt_un, vl_un}] de
    todas as notas da entrega somadas; `precos`: {codprod: preço do pedido}, quando o ERP deixa saber.
    → {situacao: 'igual'|'diferente', divergencias: [{tipo, codprod, descricao, texto, valor}], impacto}.

    Produto da nota que não deu para reconhecer no cadastro sai como "não reconhecido", nunca como produto a
    mais: acusar o fornecedor de um erro que pode ser do nosso cadastro queima a confiança na tela."""
    precos = precos or {}
    esperado, nota, dif = {}, {}, []
    for i in itens or []:
        e = esperado.setdefault(i["codprod"], {"qt": 0.0, "descricao": i.get("descricao")})
        e["qt"] += float(i["qt_vai"])
    sem_cadastro = []
    for n in nota_itens or []:
        if not n.get("codprod"):
            sem_cadastro.append(n)
            continue
        x = nota.setdefault(int(n["codprod"]), {"qt": 0.0, "valor": 0.0, "descricao": n.get("descricao")})
        x["qt"] += float(n.get("qt_un") or 0)
        x["valor"] += float(n.get("qt_un") or 0) * float(n.get("vl_un") or 0)
    for cod, e in esperado.items():
        n = nota.get(cod)
        if not n:
            if e["qt"] > 0:
                dif.append({"tipo": "falta", "codprod": cod, "descricao": e["descricao"], "valor": None,
                            "texto": f"{_br(e['qt'])} un confirmadas e fora da nota"})
            continue
        un = n["valor"] / n["qt"] if n["qt"] else 0.0
        if abs(n["qt"] - e["qt"]) > max(1.0, e["qt"] * TOL_QTD):
            dif.append({"tipo": "qtd", "codprod": cod, "descricao": e["descricao"], "valor": round((n["qt"] - e["qt"]) * un, 2),
                        "texto": f"nota com {_br(n['qt'])} un, confirmado {_br(e['qt'])}"})
        p = float(precos.get(cod) or 0)
        if p > 0 and un > p * (1 + TOL_PRECO):
            dif.append({"tipo": "preco", "codprod": cod, "descricao": e["descricao"], "valor": round((un - p) * n["qt"], 2),
                        "texto": f"preço R$ {_br(un, 2)} na nota, R$ {_br(p, 2)} no pedido"})
    for cod, n in nota.items():
        if cod not in esperado:
            dif.append({"tipo": "a_mais", "codprod": cod, "descricao": n["descricao"], "valor": round(n["valor"], 2),
                        "texto": f"{_br(n['qt'])} un na nota e fora do pedido"})
    for n in sem_cadastro:
        dif.append({"tipo": "nao_reconhecido", "codprod": None, "descricao": n.get("descricao"),
                    "valor": round(float(n.get("qt_un") or 0) * float(n.get("vl_un") or 0), 2),
                    "texto": "não deu para reconhecer no cadastro: confira na doca"})
    # item não reconhecido explica o que "faltou": os dois juntos quase sempre são o mesmo produto
    return {"situacao": "diferente" if dif else "igual", "divergencias": dif,
            "impacto": round(sum(abs(d["valor"]) for d in dif if d["valor"] and d["tipo"] != "nao_reconhecido"), 2)}


# ═════════════════════════ fase 4: a nota do fornecedor (e a régua do mercado) ═════════════════════════
PESOS = {"pontualidade": 35, "comparecimento": 25, "nota_certa": 20, "entrega_completa": 10, "tempo_doca": 10}
ROTULO_PESO = {"pontualidade": "Chega no horário", "comparecimento": "Comparece", "nota_certa": "Nota igual ao pedido",
               "entrega_completa": "Manda o pedido completo", "tempo_doca": "Descarrega no tempo previsto"}
MIN_ENTREGAS_NOTA = 3


def _em_cima_da_hora(a, antecedencia_h):
    """Cancelamento do FORNECEDOR dentro da antecedência mínima: a doca ficou vazia, vale como falta."""
    return a["status"] == "cancelado" and a.get("motivo") == "fornecedor" and a.get("cancelado_em") and \
        not dentro_do_prazo(a["inicio"], _dt(a["cancelado_em"]), antecedencia_h)


def nota_fornecedor(ags, regras):
    """Nota de 0 a 100 com a conta ABERTA: cada critério com o peso, o resultado e de onde veio.

    Critério sem dado (ex.: nenhuma nota fiscal conferida) sai da conta e o peso dele se reparte entre os
    outros; menos de 3 entregas previstas → sem nota ("poucos dados"), para uma falta não virar zero."""
    tol, ant = int(regras["tolerancia_min"]), float(regras["antecedencia_h"])
    previstas = [a for a in ags if a["status"] in ("liberado", "descarregado", "na_doca", "chegou", "recusado", "nao_compareceu")
                 or _em_cima_da_hora(a, ant)]
    if len(previstas) < MIN_ENTREGAS_NOTA:
        return {"nota": None, "entregas": len(previstas), "conta": []}
    ms = [(a, medidas(a, tol)) for a in previstas]
    vieram = [(a, m) for a, m in ms if a.get("chegou_em") and a.get("origem") != "encaixe"]
    faltas = sum(1 for a in previstas if a["status"] == "nao_compareceu")
    em_cima = sum(1 for a in previstas if a["status"] == "cancelado")
    com_nf = [a for a in previstas if a.get("nota_situacao") in ("igual", "diferente")]
    com_itens = [a for a in previstas if a.get("itens")]
    docas = [(m["doca_min"], _min(a["inicio"], a["fim"])) for a, m in vieram if m["doca_min"] is not None]
    dados = {}
    if vieram:
        ok = sum(1 for _a, m in vieram if m["pontual"])
        dados["pontualidade"] = (ok / len(vieram), f"{ok} de {len(vieram)} chegaram até {tol} min depois do horário")
    dados["comparecimento"] = (1 - (faltas + em_cima) / len(previstas),
                               f"{faltas} {'falta' if faltas == 1 else 'faltas'} e {em_cima} "
                               f"{'cancelamento' if em_cima == 1 else 'cancelamentos'} em cima da hora em {len(previstas)}")
    if com_nf:
        ok = sum(1 for a in com_nf if a["nota_situacao"] == "igual")
        dados["nota_certa"] = (ok / len(com_nf), f"{ok} de {len(com_nf)} notas iguais ao pedido")
    if com_itens:
        ok = sum(1 for a in com_itens if not cortes(a["itens"]))
        dados["entrega_completa"] = (ok / len(com_itens), f"{ok} de {len(com_itens)} entregas com o pedido inteiro")
    if docas:
        ok = sum(1 for d, p in docas if d <= p * 1.15)
        dados["tempo_doca"] = (ok / len(docas), f"{ok} de {len(docas)} dentro do tempo previsto (com 15% de margem)")
    soma = sum(PESOS[k] for k in dados)
    conta = [{"codigo": k, "rotulo": ROTULO_PESO[k], "peso": round(100 * PESOS[k] / soma), "pct": round(100 * v),
              "pontos": round(100 * PESOS[k] / soma * v, 1), "detalhe": d} for k, (v, d) in dados.items()]
    return {"nota": round(sum(100 * PESOS[k] / soma * v for k, (v, _d) in dados.items())), "entregas": len(previstas),
            "faltas": faltas + em_cima, "conta": conta}


def faixa_nota(n):
    return None if n is None else "boa" if n >= 80 else "media" if n >= 60 else "ruim"


def regua_do_mercado(ags, tolerancia_min):
    """Como o MERCADO cumpre a própria agenda: quanto o caminhão que chegou no horário esperou. Só conta quem
    foi pontual — a espera de quem chegou atrasado não é culpa da casa. Por hora do dia, para saber onde aperta."""
    ok = [(a, m) for a in ags for m in (medidas(a, tolerancia_min),) if m["pontual"] and m["espera_min"] is not None]
    horas = {}
    for a, m in ok:
        horas.setdefault(_dt(a["inicio"]).hour, []).append(m["espera_min"])
    ate30 = sum(1 for _a, m in ok if m["espera_min"] <= 30)
    return {"caminhoes": len(ok), "espera_media": _media([m["espera_min"] for _a, m in ok]),
            "ate_30_pct": round(100 * ate30 / len(ok)) if ok else None,
            "mais_de_2h": sum(1 for _a, m in ok if m["espera_min"] > 120),
            "por_hora": [{"hora": h, "caminhoes": len(v), "espera": _media(v)} for h, v in sorted(horas.items())]}


def calibrar(ags, regras, minimo=10):
    """O tempo de descarga que a Portaria MEDIU, por tipo de carga, contra o configurado. Mediana, para um
    caminhão que ficou esquecido na doca não estragar a conta. → {tipo: {configurado, medido, amostras}}."""
    d = regras["descarga"]
    por = {}
    for a in ags:
        c, real = a.get("carga") or {}, _min(a.get("doca_em"), a.get("descarregou_em"))
        if real is None or c.get("batida") or not c.get("paletes"):
            continue
        por.setdefault(c.get("tipo", "seco"), []).append(max(0.0, real - float(d["base_min"])) / float(c["paletes"]))
    out = {}
    for t, v in por.items():
        if len(v) >= minimo and t in d["min_palete"]:
            v.sort()
            m = v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2
            out[t] = {"configurado": float(d["min_palete"][t]), "medido": max(0.5, round(m, 1)), "amostras": len(v)}
    return out


def capacidade_semana(local, regras):
    """[entregas que cabem] de seg a dom (0 = não recebe) — a capacidade que a Negociação passa a ler. Dia ABERTO
    vale pelo menos 1: na Negociação, zero quer dizer "sem limite", e um sábado curto viraria dia infinito."""
    return [max(1, d["caminhoes"]) if d["aberto"] else 0 for d in estimativa(local, regras)["por_dia"]]
