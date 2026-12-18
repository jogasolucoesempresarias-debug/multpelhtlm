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
from datetime import date, datetime, timedelta, timezone  # noqa: E402

BRT = timezone(timedelta(hours=-3), "BRT")

STATUS = {
    "agendado": "Agendado", "chegou": "Chegou", "na_doca": "Na doca", "descarregado": "Descarregado",
    "liberado": "Liberado", "nao_compareceu": "Não compareceu", "recusado": "Recusado", "cancelado": "Cancelado",
}
ATIVOS = ("agendado", "chegou", "na_doca", "descarregado", "nao_compareceu")   # ocupam ou podem ocupar a doca
OCUPA_DOCA = ("agendado", "chegou", "na_doca", "descarregado", "liberado")     # contam na agenda do dia
MOTIVOS_RECUSA = {"divergencia": "Nota diferente do pedido", "avaria": "Avaria", "fora_horario": "Fora do horário",
                  "sem_agendamento": "Sem agendamento", "outro": "Outro motivo"}

# Ação da portaria → de onde pode sair, para onde vai e qual hora ela grava.
TRANSICOES = {
    "chegou":      {"de": ("agendado", "nao_compareceu"), "para": "chegou", "campo": "chegou_em"},
    "doca":        {"de": ("chegou",), "para": "na_doca", "campo": "doca_em"},
    "descarregou": {"de": ("na_doca",), "para": "descarregado", "campo": "descarregou_em"},
    "liberar":     {"de": ("descarregado",), "para": "liberado", "campo": "liberado_em"},
    "recusar":     {"de": ("agendado", "chegou", "na_doca", "nao_compareceu"), "para": "recusado", "campo": "recusado_em"},
    "nao_veio":    {"de": ("agendado",), "para": "nao_compareceu", "campo": None},
    "cancelar":    {"de": ("agendado",), "para": "cancelado", "campo": "cancelado_em"},
}
PROXIMO = {"agendado": "chegou", "nao_compareceu": "chegou", "chegou": "doca", "na_doca": "descarregou",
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
    return ag["status"] == "agendado" and agora > _dt(ag["inicio"]) + timedelta(minutes=int(tolerancia_min))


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
        "aguardando": sum(1 for a in ags if a["status"] == "agendado"),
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
