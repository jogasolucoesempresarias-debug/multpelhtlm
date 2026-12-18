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
