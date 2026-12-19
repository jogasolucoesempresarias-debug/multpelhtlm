"""O que o Agendamento faz por dentro, para qualquer porta: a tela do mercado (`routes.py`), o link do
fornecedor e o Portal (`externo.py`), a Negociação ("Precisa de você") e a leitura automática das notas.

Sem sessão nem permissão aqui: quem chama já decidiu QUEM é e o que pode. `cods` é sempre o conjunto de
fornecedores permitidos; o que não é deles responde como se não existisse.
"""
import os
import threading
import time
from datetime import date, timedelta
from html import escape

from estoque import core as EC
from estoque import routes as ER

from . import core, nfe, notas_erp, store


class Erro(Exception):
    """Recusa com a frase para a tela."""
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


def empresa():
    return os.getenv("EMPRESA_RAZAO", "").strip() or "Mercado"


def _n(v):
    return int(EC._n(v))


# ───────────────────────── pedidos em aberto, com os itens ─────────────────────────
def pedidos_abertos(codfilial, codfornecs=None):
    """{numped: {numped, codfornec, codfilial, codcomprador, previsao, itens, precos}} do ERP — ou None se o ERP
    estiver fora. Item = o que FALTA entregar, em unidades."""
    try:
        hoje = ER._hoje()
        pd = ER._pedidos_data([codfilial], hoje)
        forn, cad = ER._cadastro_fornecedores(), ER._cadastro_produtos()
    except Exception as e:                                         # noqa: BLE001
        print(f"[agendamento] pedidos do ERP indisponíveis ({e}).")
        return None
    out = {}
    for r in pd.get("cab") or []:
        cf = _n(r.get("CODFORNEC"))
        if str(r.get("CODFILIAL") or "").strip() != str(codfilial) or (codfornecs is not None and cf not in codfornecs):
            continue
        aberto = r.get("_itens_em_aberto") if "_itens_em_aberto" in r else \
            (not r.get("DTENTRADAESTOQUE") and EC._n(r.get("VLENTREGUE")) < EC._n(r.get("VLTOTAL")) - 0.01)
        if not aberto:
            continue
        prev, _est = EC.previsao_entrega(r, forn.get(cf))
        out[_n(r.get("NUMPED"))] = {"numped": _n(r.get("NUMPED")), "codfornec": cf, "codfilial": str(codfilial),
                                    "codcomprador": _n(r.get("CODCOMPRADOR")) or None,
                                    "previsao": prev.isoformat() if prev else None, "itens": [], "precos": {}}
    for i in pd.get("itens") or []:
        p = out.get(_n(i.get("NUMPED")))
        falta = EC._n(i.get("qtped")) - EC._n(i.get("qtentregue"))
        if not p or falta <= 0:
            continue
        cod = _n(i.get("CODPROD"))
        c = cad.get(cod) or {}
        fx = EC._n(c.get("QTUNITCX"))
        p["itens"].append({"codprod": cod, "descricao": (c.get("DESCRICAO") or f"Produto {cod}").strip(), "qt_aberta": float(falta),
                           "qtunitcx": float(fx) if fx and fx > 1 else None})
        ipi, vl = EC._n(i.get("periipi")), EC._n(i.get("vlipi"))        # o único preço que o item do ERP deixa deduzir
        if ipi > 0 and vl > 0:
            p["precos"][cod] = vl / (ipi / 100.0)
    for p in out.values():
        p["itens"].sort(key=lambda x: x["descricao"])
    return out


def comprador_do_fornecedor(codfornec, pedidos=()):
    """Quem decide o corte: o comprador do pedido; sem pedido, o do cadastro do fornecedor."""
    for p in pedidos:
        if p.get("codcomprador"):
            return p["codcomprador"]
    try:
        return _n((ER._cadastro_fornecedores().get(int(codfornec)) or {}).get("CODCOMPRADOR")) or None
    except Exception:                                              # noqa: BLE001
        return None


def _separar(occ):
    """(tudo que ocupa doca, só os agendamentos normais) — a folga do dia é dos encaixes."""
    todos = [(o[0], core._dt(o[1]), core._dt(o[2])) for o in occ]
    return todos, [t for t, o in zip(todos, occ) if o[3] != "encaixe"]


def ocupacao(loc, d, excluir=None):
    return _separar(store.ocupados_do_dia(loc["codfilial"], d, excluir))


def duracao(regras, carga):
    return core.duracao_descarga(regras, paletes=carga["paletes"], volumes=carga["volumes"], tipo=carga["tipo"], batida=carga["batida"])


# ───────────────────────── o fornecedor vê e agenda ─────────────────────────
def publico(ag, regras, nome_local, endereco=None, agora=None):
    """O agendamento como o FORNECEDOR vê: o dele, sem nada de dentro do mercado."""
    agora = agora or core.agora_brt()
    mexe = ag["status"] in ("agendado", "pendente") and core.dentro_do_prazo(ag["inicio"], agora, regras["antecedencia_h"])
    conf = ag.get("conferencia") or {}
    return {"id": ag["id"], "codigo": ag.get("codigo"), "status": ag["status"], "status_rotulo": core.STATUS.get(ag["status"]),
            "codfornec": ag["codfornec"], "fornecedor": ag["fornecedor"], "codfilial": ag["codfilial"], "local": nome_local,
            "endereco": endereco, "data": ag["dia"], "inicio": ag["inicio"], "fim": ag["fim"], "doca": ag["doca"],
            "pedidos": ag.get("numpeds") or [], "pedidos_txt": ag.get("pedidos_txt"), "carga": ag.get("carga"),
            "cortes": [{"descricao": i["descricao"], "qt_aberta": i["qt_aberta"], "qt_vai": i["qt_vai"]} for i in core.cortes(ag.get("itens"))],
            "corte": ag.get("corte_status"),
            "motivo": core.MOTIVOS_CANCELA.get(ag.get("motivo")) or core.MOTIVOS_RECUSA.get(ag.get("motivo")),
            "nota": ag.get("nota_situacao"),
            "divergencias": [{"descricao": d.get("descricao"), "texto": d["texto"]} for d in conf.get("divergencias") or []],
            "chegou_em": ag.get("chegou_em"), "doca_em": ag.get("doca_em"), "descarregou_em": ag.get("descarregou_em"),
            "liberado_em": ag.get("liberado_em"), "pode_mexer": mexe,
            "pode_anexar": ag["status"] in ("agendado", "pendente", "chegou")}


def _recente(previsao, hoje):
    """Pedido previsto há mais de 60 dias e ainda aberto é pedido esquecido no ERP, não entrega a marcar."""
    return not previsao or date.fromisoformat(previsao) >= hoje - timedelta(days=60)


def inicio(cods, locais, regras, endereco):
    """A primeira tela do fornecedor: o que falta agendar, o que já está marcado e os números dele."""
    agora = core.agora_brt()
    hoje = agora.date()
    cods = {int(c) for c in cods}
    meus = store.do_fornecedor(cods, hoje - timedelta(days=90))
    nomes = {l["codfilial"]: l["nome"] for l in locais}
    com_hora = {n for a in meus if a["status"] in store.EM_PE and a["dia"] >= (hoje - timedelta(days=30)).isoformat()
                for n in a.get("numpeds") or []}
    peds, erp = [], True
    for l in locais:
        ab = pedidos_abertos(l["codfilial"], cods)
        if ab is None:
            erp = False
            continue
        peds += [{**{k: p[k] for k in ("numped", "codfornec", "codfilial", "previsao", "itens")}, "local": l["nome"]}
                 for n, p in ab.items() if n not in com_hora and p["itens"] and _recente(p["previsao"], hoje)]
    peds.sort(key=lambda p: (p["previsao"] or "9", p["numped"]))
    try:
        cad = ER._cadastro_fornecedores()
    except Exception:                                              # noqa: BLE001
        cad = {}
    nota = core.nota_fornecedor(meus, regras)
    r = core.resumo([a for a in meus if a["status"] != "cancelado"], regras["tolerancia_min"])
    mostra = [a for a in meus if a["dia"] >= (hoje - timedelta(days=7)).isoformat()]
    return {"ok": True, "empresa": empresa(), "erp": erp,
            "fornecedores": [{"codfornec": c, "fornecedor": ((cad.get(c) or {}).get("FORNECEDOR") or f"Fornecedor {c}").strip()}
                             for c in sorted(cods)],
            "locais": [{"codfilial": l["codfilial"], "nome": l["nome"], "endereco": endereco(l["codfilial"])} for l in locais],
            "pedidos": peds[:60], "tipos_carga": core.TIPOS_CARGA, "antecedencia_h": regras["antecedencia_h"],
            "tolerancia_min": regras["tolerancia_min"],
            "agendamentos": [publico(a, regras, nomes.get(a["codfilial"], a["codfilial"]), endereco(a["codfilial"]), agora) for a in mostra],
            "numeros": {"entregas": nota["entregas"], "nota": nota["nota"], "pontual_pct": r["pontual_pct"],
                        "espera_media": r["espera_media"], "faltas": nota.get("faltas", 0)} if len(cods) == 1 else None}


def dias_livres(loc, carga, a_partir=None, excluir=None):
    """Os próximos dias com horário para ESTA carga, e o sugerido (o 1º a partir da previsão do pedido)."""
    agora, regras = core.agora_brt(), loc["regras"]
    dur = duracao(regras, carga)
    hoje = agora.date()
    occ = store.ocupados_periodo(loc["codfilial"], hoje, hoje + timedelta(days=core.DIAS_A_FRENTE), excluir)
    dias = []
    for i in range(core.DIAS_A_FRENTE + 1):
        d = hoje + timedelta(days=i)
        todos, normais = _separar(occ.get(d, []))
        js = core.janelas_fornecedor(loc, regras, d, dur, todos, normais, agora)
        if js:
            dias.append({"data": d.isoformat(), "dia_semana": core.DIAS[d.weekday()],
                         "janelas": [{"inicio": j["inicio"], "hora": j["hora"]} for j in js]})
    sug = next((d for d in dias if a_partir and d["data"] >= a_partir), dias[0] if dias else None)
    return {"ok": True, "duracao": dur, "dias": dias, "sugerido": sug["data"] if sug else None}


def _horario(loc, carga, inicio_txt, excluir=None):
    """Revalida o horário escolhido (a tela pode estar velha). → (inicio, fim)."""
    regras, agora = loc["regras"], core.agora_brt()
    dur = duracao(regras, carga)
    try:
        ini = core._dt(inicio_txt)
    except (TypeError, ValueError):
        ini = None
    if not ini:
        raise Erro("Escolha o horário.")
    if not core.dentro_do_prazo(ini, agora, regras["antecedencia_h"]):
        raise Erro(f"É preciso marcar com pelo menos {regras['antecedencia_h']} horas de antecedência.", 409)
    todos, normais = ocupacao(loc, ini.date(), excluir)
    livres = {j["inicio"] for j in core.janelas_fornecedor(loc, regras, ini.date(), dur, todos, normais, agora)}
    if ini.isoformat() not in livres or ini.date() > agora.date() + timedelta(days=core.DIAS_A_FRENTE):
        raise Erro("Esse horário acabou de ser ocupado. Escolha outro.", 409)
    return ini, ini + timedelta(minutes=dur)


def agendar(cods, quem, loc, b):
    """O fornecedor marca. Mandou menos que o pedido → segura o horário e espera o comprador aceitar."""
    if not isinstance(b.get("carga"), dict) or not all(isinstance(b.get(k) or [], list) for k in ("pedidos", "mudancas")) \
            or not all(isinstance(m, dict) for m in b.get("mudancas") or []):
        raise Erro("Envio inválido.")
    cods = {int(c) for c in cods}
    cf = _n(b.get("codfornec")) or (next(iter(cods)) if len(cods) == 1 else 0)
    if cf not in cods:
        raise Erro("Escolha o fornecedor.")
    try:
        carga = core.validar_carga(b.get("carga"))
    except ValueError as e:
        raise Erro(str(e)) from None
    numpeds = sorted({_n(n) for n in b.get("pedidos") or [] if _n(n) > 0})[:30]
    txt = " ".join(str(b.get("pedidos_txt") or "").split())[:120] or None
    if not numpeds and not txt:
        raise Erro("Diga qual pedido vai nesta entrega.")
    itens, corte, escolhidos = [], False, []
    if numpeds:
        ab = pedidos_abertos(loc["codfilial"], {cf})
        if ab is None:
            raise Erro("Os pedidos estão indisponíveis agora. Tente em alguns minutos.", 503)
        if any(n not in ab for n in numpeds):
            raise Erro("Um dos pedidos não está mais em aberto. Atualize a página.", 409)
        escolhidos = [ab[n] for n in numpeds]
        try:
            itens, corte = core.itens_da_entrega({p["numped"]: p["itens"] for p in escolhidos}, b.get("mudancas"))
        except ValueError as e:
            raise Erro(str(e)) from None
    futuros = [a for a in store.do_fornecedor({cf}, core.agora_brt().date()) if a["status"] in ("agendado", "pendente")]
    if len(futuros) >= 30:
        raise Erro("Este fornecedor já tem 30 entregas marcadas. Fale com o recebimento.", 429)
    ini, fim = _horario(loc, carga, b.get("inicio"))
    nome = (ER._cadastro_fornecedores().get(cf) or {}).get("FORNECEDOR") or f"Fornecedor {cf}"
    r = store.criar({"codfilial": loc["codfilial"], "dia": ini.date(), "inicio": ini, "fim": fim, "codfornec": cf, "fornecedor": nome.strip(),
                     "numpeds": numpeds, "pedidos_txt": txt, "itens": itens, "carga": carga, "placa": core.placa_limpa(b.get("placa")),
                     "obs": " ".join(str(b.get("obs") or "").split())[:300] or None, "origem": "fornecedor",
                     "status": "pendente" if corte else "agendado", "corte_status": "pendente" if corte else None,
                     "codcomprador": comprador_do_fornecedor(cf, escolhidos), "contato": quem.get("nome"), "contato_email": quem.get("email"),
                     "pedido_unico": True,
                     "texto": f"Agendado pelo fornecedor para {ini.strftime('%d/%m %H:%M')}."
                              + (" Vai menos que o pedido: espera o comprador." if corte else "")},
                    quem, lambda occ, _p: (core.docas_livres(occ, loc["docas"], ini, fim) or [None])[0])
    if not r:
        raise Erro("Esse horário acabou de ser ocupado. Escolha outro.", 409)
    if r.get("repetido"):
        raise Erro("Um destes pedidos já tem horário marcado.", 409)
    em_segundo_plano(ler_notas_do_erp, loc["codfilial"], True)      # a nota pode já ter chegado antes do agendamento
    return {"ok": True, "id": r["id"], "status": "pendente" if corte else "agendado"}


def do_fornecedor_ou_erro(cods, aid):
    ag = store.obter(aid)
    if not ag or ag["codfornec"] not in {int(c) for c in cods}:
        raise Erro("Agendamento não encontrado.", 404)
    return ag


def _exige_prazo(ag, regras):
    if ag["status"] not in ("agendado", "pendente"):
        raise Erro("Esta entrega não pode mais ser alterada.", 409)
    if not core.dentro_do_prazo(ag["inicio"], core.agora_brt(), regras["antecedencia_h"]):
        raise Erro(f"Faltam menos de {regras['antecedencia_h']} horas: fale com o recebimento do mercado.", 409)


def trocar(cods, quem, loc, aid, inicio_txt):
    ag = do_fornecedor_ou_erro(cods, aid)
    _exige_prazo(ag, loc["regras"])
    ini, fim = _horario(loc, ag["carga"], inicio_txt, excluir=aid)
    r = store.remarcar(aid, {"codfilial": ag["codfilial"], "dia": ini.date(), "inicio": ini, "fim": fim}, quem,
                       lambda occ: (core.docas_livres(occ, loc["docas"], ini, fim) or [None])[0],
                       f"Fornecedor trocou para {ini.strftime('%d/%m %H:%M')}.")
    if r == "fechado":
        raise Erro("Esta entrega não pode mais ser alterada.", 409)
    if not r:
        raise Erro("Esse horário acabou de ser ocupado. Escolha outro.", 409)
    return {"ok": True}


def cancelar(cods, quem, loc, aid):
    ag = do_fornecedor_ou_erro(cods, aid)
    _exige_prazo(ag, loc["regras"])
    store.aplicar(aid, "cancelar", "cancelado", "cancelado_em", core.agora_brt(), quem, None, {"motivo": "fornecedor"},
                  "Cancelado pelo fornecedor.")
    return {"ok": True}


# ───────────────────────── a nota fiscal ─────────────────────────
def _candidatos(codfornec, itens):
    """Produtos do mercado que podem estar na nota: os deste fornecedor e os dos pedidos da entrega."""
    cad = ER._cadastro_produtos()
    cods = {i["codprod"] for i in itens} | {c for c, p in cad.items() if _n(p.get("CODFORNEC")) == int(codfornec or 0)}
    return [{"codprod": c, "descricao": (cad[c].get("DESCRICAO") or "").strip(), "codfab": cad[c].get("CODFAB"),
             "ean": cad[c].get("CODAUXILIAR"), "qtunitcx": EC._n(cad[c].get("QTUNITCX")) or None} for c in cods if c in cad]


def _itens_esperados(ag):
    """(o que se espera na nota, preços do pedido). Agendado pelo recebimento não tem item confirmado: vale o
    que está em aberto nos pedidos marcados."""
    ab = pedidos_abertos(ag["codfilial"], {ag["codfornec"]}) or {}
    meus = [n for n in ag.get("numpeds") or [] if n in ab]
    precos = {c: v for n in meus for c, v in ab[n]["precos"].items()}
    itens = ag.get("itens")
    if not itens and meus:
        itens, _c = core.itens_da_entrega({n: ab[n]["itens"] for n in meus}, None)
    return itens or [], precos


def registrar_nota(ag, nota, origem, quem=None):
    """Guarda a nota nesta entrega e confere tudo de novo (o caminhão pode trazer mais de uma nota)."""
    itens, precos = _itens_esperados(ag)
    ligados = nfe.ligar_produtos(nota["itens"], _candidatos(ag["codfornec"], itens))
    if not store.nota_gravar(ag["id"], nota, ligados, origem):
        raise Erro("Esta nota já está nesta entrega.", 409)
    todas = [i for n in store.notas(ag["id"]) for i in n["itens"] or []]
    if itens:
        conf = core.conferir_nota(itens, todas, precos)
    else:                                                          # sem pedido no ERP não há com o que comparar
        conf = {"situacao": "recebida", "divergencias": [], "impacto": 0}
    frase = {"igual": "igual ao pedido", "diferente": "DIFERENTE do pedido",
             "recebida": "recebida (sem pedido no ERP para comparar)"}[conf["situacao"]]
    store.conferencia_gravar(ag["id"], conf, f"Nota {nota['numero'] or nota['chave'][-9:]} {frase}.", quem)
    if conf["situacao"] == "diferente":
        avisar({**ag, "conferencia": conf}, "nota")
    return conf


def anexar_nota(ag, dados, quem):
    """O XML que o fornecedor (ou o recebimento) anexou. Tem de ser nota DESTE fornecedor e não estar em outra entrega."""
    if ag["status"] not in ("agendado", "pendente", "chegou", "na_doca"):
        raise Erro("Esta entrega não recebe mais nota.", 409)
    try:
        nota = nfe.ler(dados)
    except ValueError as e:
        raise Erro(str(e)) from None
    cnpj = (ER._cadastro_fornecedores().get(ag["codfornec"]) or {}).get("CGC")
    if nfe._so_digitos(cnpj) and not nfe.mesma_empresa(nota["emit_cnpj"], cnpj):
        raise Erro(f"Esta nota é de {nota['emit_nome'] or 'outra empresa'}, não de {ag['fornecedor']}.")
    if store.nota_usada(nota["chave"], ag["id"]):
        raise Erro("Esta nota já está em outra entrega.", 409)
    if len(store.notas(ag["id"])) >= 20:
        raise Erro("Esta entrega já tem 20 notas.")
    return registrar_nota(ag, nota, "anexo", quem)


def casar_notas(ags, notas, em_comum, cnpjs, usadas, hoje):
    """Qual nota do ERP é de qual entrega. Mesmo fornecedor (raiz do CNPJ) e: o número do pedido escrito na nota;
    ou, se a nota não diz o pedido, pelo menos METADE dos produtos esperados. A entrega mais próxima escolhe primeiro.
    → [(ag, nota)]. Puro: `em_comum(ag, nota)` devolve a fração de produtos esperados que está na nota."""
    livres = [n for n in notas if n["chave"] not in usadas]
    out = []
    for ag in sorted(ags, key=lambda a: a["inicio"]):
        meus = set(ag.get("numpeds") or [])
        for n in list(livres):
            if not nfe.mesma_empresa(n["emit_cnpj"], cnpjs.get(ag["codfornec"])):
                continue
            if n["pedidos"]:
                ok = bool(meus & set(n["pedidos"]))
            else:
                em = date.fromisoformat(n["emissao"]) if n["emissao"] else None
                ok = bool(em) and em <= hoje and abs((date.fromisoformat(ag["dia"]) - em).days) <= 7 and em_comum(ag, n) >= 0.5
            if ok:
                out.append((ag, n))
                livres.remove(n)
    return out


_ULTIMA, _TRAVA = {}, threading.Lock()


def ler_notas_do_erp(codfilial, forcar=False):
    """Procura no banco do cliente as notas das próximas entregas. Roda sozinha (agendador do app) e ao abrir a agenda,
    no máximo a cada 10 min por local. Nunca derruba a tela: ERP fora = tenta na próxima. → nº de notas ligadas."""
    with _TRAVA:
        if not forcar and time.time() - _ULTIMA.get(codfilial, 0) < 600:
            return 0
        _ULTIMA[codfilial] = time.time()
    hoje = core.agora_brt().date()
    n = 0
    try:
        ags = store.sem_nota(codfilial, hoje - timedelta(days=2), hoje + timedelta(days=core.DIAS_A_FRENTE))
        notas = notas_erp.ler(hoje - timedelta(days=30)) if ags else []
        if not notas:
            return 0
        cad = ER._cadastro_fornecedores()

        def em_comum(ag, nota):
            itens, _p = _itens_esperados(ag)
            quero = {i["codprod"] for i in itens}
            tem = {i["codprod"] for i in nfe.ligar_produtos(nota["itens"], _candidatos(ag["codfornec"], itens)) if i["codprod"]}
            return len(quero & tem) / len(quero) if quero else 0.0

        pares = casar_notas(ags, notas, em_comum, {c: (f or {}).get("CGC") for c, f in cad.items()},
                            store.chaves_usadas(hoje - timedelta(days=120)), hoje)
        for ag, nota in pares:
            try:
                registrar_nota(ag, nota, "erp")
                n += 1
            except Erro:                                           # duas leituras ao mesmo tempo: a outra já gravou
                pass
    except Exception as e:                                         # noqa: BLE001
        print(f"[agendamento] leitura das notas falhou ({e}).")
    return n


# ───────────────────────── o comprador decide ─────────────────────────
def decidir_corte(aid, aceitar, quem):
    r = store.corte_decidir(aid, aceitar, quem)
    if r == "tarde":
        raise Erro("O caminhão já chegou: aceite a entrega ou recuse na Portaria.", 409)
    if not r:
        raise Erro("Esta entrega já foi decidida.", 409)
    avisar(store.obter(aid), "aceito" if aceitar else "completar")
    return r


def resumo_pendencia(a, nome_local):
    """A pendência pronta para a tela: o que é, quanto falta, o que dá para fazer."""
    conf = a.get("conferencia") or {}
    return {"id": a["id"], "tipo": "corte" if a.get("corte_status") == "pendente" else "nota", "fornecedor": a["fornecedor"],
            "codfornec": a["codfornec"], "codcomprador": a.get("codcomprador"), "local": nome_local, "dia": a["dia"],
            "inicio": a["inicio"], "status": a["status"], "pedidos": a.get("numpeds") or [],
            "cortes": [{**i, "falta": i["qt_aberta"] - i["qt_vai"]} for i in core.cortes(a.get("itens"))], "itens": len(a.get("itens") or []),
            "divergencias": conf.get("divergencias") or [], "impacto": conf.get("impacto") or 0, "pode_esperar": a["status"] == "pendente"}


def nota_do_fornecedor(codfornec, regras, dias=90):
    """A nota de entrega para a mesa de negociação (§7 do plano)."""
    ags = store.do_fornecedor([codfornec], core.agora_brt().date() - timedelta(days=dias))
    n = core.nota_fornecedor(ags, regras)
    return {**n, "faixa": core.faixa_nota(n["nota"]), "dias": dias}


# ───────────────────────── avisos por e-mail ao fornecedor ─────────────────────────
def em_segundo_plano(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def avisar(ag, tipo):
    """E-mail para quem agendou pelo portal; agendado por telefone, para os contatos do fornecedor no portal. Quem usa
    só o link não tem e-mail: vê o andamento no próprio link."""
    para = [ag["contato_email"]] if ag.get("contato_email") else []
    if not para:
        try:
            from portal import store as PS
            if PS.garantir():
                para = [c["email"] for c in PS.contatos_listar([ag["codfornec"]]) if c["ativo"]][:5]
        except Exception as e:                                     # noqa: BLE001
            print(f"[agendamento] contatos do portal indisponíveis ({e}).")
    if not para:
        return 0
    quando = core._dt(ag["inicio"]).strftime("%d/%m às %H:%M")
    divs = "".join(f"<li>{escape(d.get('descricao') or '')}: {escape(d['texto'])}</li>"
                   for d in ((ag.get("conferencia") or {}).get("divergencias") or [])[:15])
    assunto, corpo = {
        "aceito": (f"Entrega confirmada: {quando}", f"O comprador aceitou a entrega menor. O horário de <b>{quando}</b> está confirmado."),
        "completar": ("Entrega não confirmada: esperar o pedido completo",
                      f"O comprador prefere receber o pedido completo. O horário de {quando} foi liberado: marque outro quando tiver tudo."),
        "remarcado": (f"Novo horário de entrega: {quando}", f"O recebimento mudou a sua entrega para <b>{quando}</b>. Não serve? Troque pelo portal."),
        "cancelado": ("Entrega cancelada pelo recebimento", f"O recebimento cancelou a entrega de {quando}. Marque outro horário pelo portal."),
        "nota": (f"Nota diferente do pedido: entrega de {quando}",
                 f"A nota fiscal desta entrega está diferente do pedido:<ul>{divs}</ul>Acerte antes de o caminhão sair."),
    }[tipo]
    emp = empresa()
    html = (f"<p>{escape(ag['fornecedor'] or '')},</p><p>{corpo}</p>"
            f"<p style=\"color:#666\">{escape(emp)} · agendamento {escape(ag.get('codigo') or str(ag['id']))}</p>")
    from envio_email import enviar
    for e in para:
        em_segundo_plano(enviar, e, f"{assunto} — {emp}", html)
    return len(para)
