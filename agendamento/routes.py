"""Rotas do módulo Agendamento (`/agendamento/...`).

⚠️ A guarda de LOGIN + área `agendamento` é anexada pelo `server.py` (que conhece a sessão); aqui
fica só a guarda do MÓDULO, que roda antes dela: desligado, tudo responde 404, inclusive para quem
não está logado ("não existe", em vez de "existe mas você não pode").

O interruptor é lido da env A CADA requisição (como na Negociação), não importado do `server`.

Aqui fica a tela do MERCADO: Portaria, Agenda, Fornecedores e Configuração. O que o fornecedor faz (link e
portal) mora em `externo.py`; as regras comuns às duas portas, em `servico.py`.
"""
import os

from flask import Blueprint, jsonify, request, send_from_directory, session

from estoque import routes as ER

from . import core, store

bp = Blueprint("agendamento", __name__, url_prefix="/agendamento")
_AQUI = os.path.dirname(os.path.abspath(__file__))


def ligado():
    """O módulo está habilitado nesta instância? (`MODULOS=...,agendamento`)"""
    mods = [m.strip() for m in os.getenv("MODULOS", "comercial,compras").split(",") if m.strip()]
    return "agendamento" in mods


@bp.before_request
def _modulo_ligado():
    if not ligado():
        if "/api/" in request.path:
            return jsonify({"ok": False, "error": "Módulo Agendamento não contratado"}), 404
        return "Módulo Agendamento não contratado", 404
    if not store.garantir():
        return jsonify({"ok": False, "error": "Banco indisponível"}), 503


def _erro(msg, status=400):
    return jsonify({"ok": False, "error": msg}), status


def _quem():
    u = store.usuario(session.get("user_id"))
    admin = session.get("role") == "admin"
    return {"id": session.get("user_id"), "nome": u.get("nome") or session.get("nome"),
            "papel": core.papel(session.get("role"), u.get("gestor_recebimento")),
            "codcomprador": u.get("codcomprador"), "gestor_compras": bool(admin or u.get("gestor_compras"))}


def _pode_dar_acesso(q):
    """Cadastrar quem entra no Portal. ⚠️ O contato vê cotações, preços e pedidos do fornecedor: se o porteiro pudesse
    cadastrar, bastaria pôr o próprio e-mail para ver o que a tela dele não mostra. O LINK de marcar entrega pode:
    ele só abre pedido, quantidade e horário."""
    return q["papel"] == "gestor" or q["gestor_compras"] or bool(q["codcomprador"])


def _pode_decidir(q, ag):
    """Aceitar uma entrega menor e dar ciência de nota diferente é de quem COMPROU (ou dos gestores), não do
    porteiro: o recebimento vê a pendência, mas não decide pelo comprador."""
    return q["papel"] == "gestor" or q["gestor_compras"] or bool(q["codcomprador"] and q["codcomprador"] == ag.get("codcomprador"))


def _filiais():
    """Locais de recebimento possíveis = filiais de ESTOQUE de todas as unidades da instância."""
    out = []
    for u in ER.UNIDADES.values():
        for f in u.get("estoque") or []:
            if str(f) not in out:
                out.append(str(f))
    return out


def _nome(f):
    return ER.NOMES_FILIAL.get(str(f)) or f"Filial {f}"


def _regras():
    salvo = store.config("regras")
    return core.validar_regras(salvo) if salvo else core.REGRAS_PADRAO


def _locais(regras):
    salvos = store.locais()
    out = []
    for f in _filiais():
        s = salvos.get(f)
        loc = {"codfilial": f, "nome": _nome(f), "configurado": bool(s),
               "ativo": s["ativo"] if s else True,
               "docas": s["docas"] if s else core.DOCAS_PADRAO,
               "horarios": s["horarios"] if s else core.HORARIOS_PADRAO,
               "atualizado_em": s.get("atualizado_em") if s else None}
        loc["estimativa"] = core.estimativa(loc, regras)
        out.append(loc)
    return out


# ───────────────────────── página ─────────────────────────
@bp.route("/")
def pagina():
    return send_from_directory(_AQUI, "agendamento.html")


@bp.route("/sw.js")
def service_worker():
    """Portaria sem internet. Servido daqui (e não de /static) porque o alcance dele é a pasta de onde sai."""
    r = send_from_directory(_AQUI, "sw.js", mimetype="text/javascript")
    r.headers["Cache-Control"] = "no-cache"
    return r


# ───────────────────────── contexto e configuração ─────────────────────────
@bp.route("/api/contexto")
def api_contexto():
    q = _quem()
    regras = _regras()
    return jsonify({"ok": True, **q, "dias": core.DIAS, "tipos_carga": core.TIPOS_CARGA,
                    "regras": regras, "regras_padrao": core.REGRAS_PADRAO, "locais": _locais(regras)})


def _so_gestor(q):
    if q["papel"] != "gestor":
        return _erro("Só o gestor de recebimento altera a configuração.", 403)
    return None


@bp.route("/api/locais/<codfilial>", methods=["PUT"])
def api_salvar_local(codfilial):
    q = _quem()
    negado = _so_gestor(q)
    if negado:
        return negado
    if codfilial not in _filiais():
        return _erro("Local de recebimento não existe.", 404)
    try:
        dados = core.validar_local(request.get_json(silent=True))
    except ValueError as e:
        return _erro(str(e))
    store.salvar_local(codfilial, dados, q["id"])
    return jsonify({"ok": True, "estimativa": core.estimativa(dados, _regras())})


@bp.route("/api/locais/<codfilial>/copiar", methods=["POST"])
def api_copiar_local(codfilial):
    """Copia docas e horários deste local para os outros escolhidos (a 2ª loja em 1 clique)."""
    q = _quem()
    negado = _so_gestor(q)
    if negado:
        return negado
    todos = _filiais()
    destinos = [str(f) for f in (request.get_json(silent=True) or {}).get("para") or []]
    if codfilial not in todos or not destinos or any(f not in todos for f in destinos):
        return _erro("Escolha os locais de destino.")
    origem = next(l for l in _locais(_regras()) if l["codfilial"] == codfilial)
    dados = core.validar_local(origem)
    for f in destinos:
        if f != codfilial:
            store.salvar_local(f, dados, q["id"])
    return jsonify({"ok": True, "copiados": len([f for f in destinos if f != codfilial])})


@bp.route("/api/regras", methods=["PUT"])
def api_regras():
    q = _quem()
    negado = _so_gestor(q)
    if negado:
        return negado
    try:
        regras = core.validar_regras(request.get_json(silent=True))
    except ValueError as e:
        return _erro(str(e))
    store.config_set("regras", regras, q["id"])
    return jsonify({"ok": True, "regras": regras, "locais": _locais(regras)})


@bp.route("/api/simular", methods=["POST"])
def api_simular():
    """A estimativa ("≈ N caminhões por dia") enquanto o gestor digita, SEM gravar — a mesma conta
    do servidor, para a tela nunca ter uma segunda versão dela."""
    b = request.get_json(silent=True) or {}
    try:
        regras = core.validar_regras(b["regras"]) if b.get("regras") else _regras()
        local = core.validar_local(b.get("local")) if b.get("local") else None
    except ValueError as e:
        return _erro(str(e))
    exemplos = {k: core.duracao_descarga(regras, paletes=regras["carga_media_paletes"], tipo=k) for k in core.TIPOS_CARGA}
    exemplos["batida"] = core.duracao_descarga(regras, volumes=regras["carga_media_paletes"] * regras["descarga"]["volumes_por_palete"],
                                               batida=True)
    return jsonify({"ok": True, "estimativa": core.estimativa(local, regras) if local else None, "duracoes": exemplos})


# ═════════════════════════ fase 1: agenda interna + portaria ═════════════════════════
from datetime import date, timedelta  # noqa: E402

from estoque import core as EC  # noqa: E402


def _data(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return core.agora_brt().date()


def _local_cfg(codfilial):
    """(local configurado, regras) — ou (None, msg) se não dá para agendar ali."""
    if str(codfilial) not in _filiais():
        return None, "Local de recebimento não existe."
    regras = _regras()
    loc = next(l for l in _locais(regras) if l["codfilial"] == str(codfilial))
    if not loc["configurado"] or not loc["ativo"]:
        return None, "Configure as docas e o horário deste local antes de agendar."
    return {**loc, "regras": regras}, None


def _enfeitar(ag, regras):
    """O que a tela precisa de cada agendamento, já pronto: próximo passo, rótulos e medidas."""
    prox = core.PROXIMO.get(ag["status"])
    return {**ag, "status_rotulo": core.STATUS.get(ag["status"], ag["status"]),
            "proximo": prox, "proximo_rotulo": core.ROTULO_ACAO.get(prox),
            "motivo_rotulo": core.MOTIVOS_RECUSA.get(ag.get("motivo")),
            "duracao_min": int((core._dt(ag["fim"]) - core._dt(ag["inicio"])).total_seconds() // 60),
            **core.medidas(ag, regras["tolerancia_min"])}


_LIMPEZA = {"dia": None}
DIAS_DA_PLACA = 180


def _rotina_do_dia(codfilial, hoje):
    """Sem segurar a tela: procura no ERP as notas das próximas entregas (no máximo a cada 10 min) e, uma vez por dia,
    apaga a placa das entregas antigas (dado do motorista: guardar o mínimo)."""
    from . import servico
    servico.em_segundo_plano(servico.ler_notas_do_erp, codfilial)
    if _LIMPEZA["dia"] != hoje:
        _LIMPEZA["dia"] = hoje
        servico.em_segundo_plano(store.esquecer_placas, hoje - timedelta(days=DIAS_DA_PLACA))


@bp.route("/api/dia")
def api_dia():
    """A agenda de UM dia num local. É a chamada da Portaria e da Agenda: só banco, sem ERP —
    tem de abrir em menos de 1 segundo."""
    loc, erro = _local_cfg(request.args.get("local"))
    if erro:
        return _erro(erro, 404 if "não existe" in erro else 400)
    d, agora = _data(request.args.get("data")), core.agora_brt()
    regras = loc["regras"]
    if d == agora.date():
        from . import demo
        if demo.ligado():            # só na demonstração: hoje coerente com a hora (ver demo.py)
            demo.talvez_refazer_hoje([l for l in _locais(regras) if l["configurado"] and l["ativo"]], regras)
    _rotina_do_dia(loc["codfilial"], agora.date())
    ags = store.dia(loc["codfilial"], d)
    vencidos = [a["id"] for a in ags if core.atrasado_demais(a, agora, regras["tolerancia_min"])]
    if vencidos:
        store.marcar_nao_compareceu(vencidos)
        ags = store.dia(loc["codfilial"], d)
    jd = core.janela_do_dia(loc, d)
    return jsonify({"ok": True, "data": d.isoformat(), "dia_semana": core.DIAS[d.weekday()],
                    "hoje": d == agora.date(), "agora": agora.isoformat(),
                    "local": {"codfilial": loc["codfilial"], "nome": loc["nome"], "docas": loc["docas"]},
                    "abre": jd[0].isoformat() if jd else None, "fecha": jd[1].isoformat() if jd else None,
                    "agendamentos": [_enfeitar(a, regras) for a in ags],
                    "notas": _notas([a["codfornec"] for a in ags], regras) if request.args.get("notas") else {},
                    "resumo": core.resumo(ags, regras["tolerancia_min"]),
                    "motivos_recusa": core.MOTIVOS_RECUSA, "tipos_carga": core.TIPOS_CARGA})


@bp.route("/api/semana")
def api_semana():
    """Os próximos 7 dias de um local: quantos caminhões e quanto da capacidade já está tomada."""
    loc, erro = _local_cfg(request.args.get("local"))
    if erro:
        return _erro(erro, 400)
    de = _data(request.args.get("de"))
    regras = loc["regras"]
    ags = store.periodo(loc["codfilial"], de, de + timedelta(days=6))
    out = []
    for i in range(7):
        d = de + timedelta(days=i)
        jd = core.janela_do_dia(loc, d)
        do_dia = [a for a in ags if a["dia"] == d.isoformat() and a["status"] in core.OCUPA_DOCA]
        cap = loc["docas"] * (jd[1] - jd[0]).total_seconds() / 60 if jd else 0
        usado = sum((core._dt(a["fim"]) - core._dt(a["inicio"])).total_seconds() / 60 for a in do_dia)
        out.append({"data": d.isoformat(), "dia_semana": core.DIAS[d.weekday()], "aberto": bool(jd),
                    "caminhoes": len(do_dia), "ocupacao_pct": round(100 * usado / cap) if cap else None,
                    "limite_pct": 100 - regras["folga_pct"]})
    return jsonify({"ok": True, "dias": out})


@bp.route("/api/fornecedores")
def api_fornecedores():
    q = (request.args.get("q") or "").strip().upper()
    if len(q) < 2:
        return jsonify({"ok": True, "fornecedores": []})
    try:
        cad = ER._cadastro_fornecedores()
    except Exception:                                              # noqa: BLE001
        return _erro("Cadastro de fornecedores indisponível agora.", 503)
    out = []
    for cod, f in cad.items():
        nome = (f.get("FORNECEDOR") or "").strip()
        if q in nome.upper() or q == str(cod):
            out.append({"codfornec": int(cod), "fornecedor": nome})
    out.sort(key=lambda x: (not x["fornecedor"].upper().startswith(q), x["fornecedor"]))
    return jsonify({"ok": True, "fornecedores": out[:15]})


def _abertos(codfilial):
    """Pedidos de compra em aberto do ERP neste local, com a previsão de chegada (a MESMA regra do
    Compras). Lista vazia se o ERP estiver fora: a agenda continua funcionando sem pedido."""
    try:
        hoje = ER._hoje()
        pd = ER._pedidos_data([codfilial], hoje)
        forn = ER._cadastro_fornecedores()
    except Exception:                                              # noqa: BLE001
        return None
    out = []
    for r in pd.get("cab") or []:
        if str(r.get("CODFILIAL") or "").strip() != str(codfilial):
            continue
        aberto = r.get("_itens_em_aberto") if "_itens_em_aberto" in r else \
            (not r.get("DTENTRADAESTOQUE") and EC._n(r.get("VLENTREGUE")) < EC._n(r.get("VLTOTAL")) - 0.01)
        if not aberto:
            continue
        cf = int(EC._n(r.get("CODFORNEC")))
        prev, estimada = EC.previsao_entrega(r, forn.get(cf))
        out.append({"numped": int(EC._n(r.get("NUMPED"))), "codfornec": cf,
                    "fornecedor": ((forn.get(cf) or {}).get("FORNECEDOR") or str(cf)).strip(),
                    "emissao": str(r.get("DTEMISSAO") or "")[:10], "previsao": prev.isoformat() if prev else None,
                    "estimada": bool(estimada), "valor": round(EC._n(r.get("VLTOTAL")) - EC._n(r.get("VLENTREGUE")), 2)})
    return out


@bp.route("/api/pedidos")
def api_pedidos():
    """Pedidos em aberto de UM fornecedor neste local (para marcar no agendamento)."""
    f, cf = str(request.args.get("local")), request.args.get("codfornec", type=int)
    abertos = _abertos(f)
    if abertos is None:
        return jsonify({"ok": True, "disponivel": False, "pedidos": []})
    ja = store.numpeds_agendados(f, core.agora_brt().date() - timedelta(days=30))
    peds = sorted([{**p, "agendado": p["numped"] in ja} for p in abertos if p["codfornec"] == cf],
                  key=lambda p: p["previsao"] or "")
    return jsonify({"ok": True, "disponivel": True, "pedidos": peds})


@bp.route("/api/pendentes")
def api_pendentes():
    """Pedidos em aberto que devem chegar nos próximos 7 dias (ou já atrasados até 7) e ainda não
    têm agendamento — agrupados por fornecedor, porque vêm no mesmo caminhão."""
    f = str(request.args.get("local"))
    abertos = _abertos(f)
    if abertos is None:
        return jsonify({"ok": True, "disponivel": False, "fornecedores": []})
    hoje = core.agora_brt().date()
    ja = store.numpeds_agendados(f, hoje - timedelta(days=30))
    grupos = {}
    for p in abertos:
        if p["numped"] in ja or not p["previsao"]:
            continue
        prev = date.fromisoformat(p["previsao"])
        if not (hoje - timedelta(days=7) <= prev <= hoje + timedelta(days=7)):
            continue
        g = grupos.setdefault(p["codfornec"], {"codfornec": p["codfornec"], "fornecedor": p["fornecedor"],
                                               "pedidos": [], "valor": 0, "previsao": p["previsao"]})
        g["pedidos"].append(p["numped"]); g["valor"] = round(g["valor"] + p["valor"], 2)
        g["previsao"] = min(g["previsao"], p["previsao"])
    out = sorted(grupos.values(), key=lambda g: g["previsao"])
    for g in out:
        g["atrasado"] = g["previsao"] < hoje.isoformat()
    return jsonify({"ok": True, "disponivel": True, "fornecedores": out[:40], "total": len(out)})


def _ocupacao(loc, d, excluir=None):
    from . import servico
    return servico.ocupacao(loc, d, excluir)


def _notas(codfornecs, regras, dias=90):
    """{codfornec: nota} dos fornecedores do dia, para o bloco da agenda avisar de quem costuma dar trabalho."""
    cods = {c for c in codfornecs if c}
    por = {}
    for a in store.do_fornecedor(cods, core.agora_brt().date() - timedelta(days=dias)):
        por.setdefault(a["codfornec"], []).append(a)
    return {str(c): core.nota_fornecedor(v, regras)["nota"] for c, v in por.items()}


@bp.route("/api/janelas", methods=["POST"])
def api_janelas():
    """Os horários em que ESTA carga cabe, no dia escolhido (e o tempo de doca que ela ocupa)."""
    b = request.get_json(silent=True) or {}
    loc, erro = _local_cfg(b.get("local"))
    if erro:
        return _erro(erro)
    try:
        carga = core.validar_carga(b.get("carga"))
    except ValueError as e:
        return _erro(str(e))
    d = _data(b.get("data"))
    dur = core.duracao_descarga(loc["regras"], paletes=carga["paletes"], volumes=carga["volumes"],
                                tipo=carga["tipo"], batida=carga["batida"])
    todos, normais = _ocupacao(loc, d)
    js = core.janelas(loc, loc["regras"], d, dur, todos, agora=core.agora_brt(), encaixe=bool(b.get("encaixe")),
                      ocupados_normais=normais)
    return jsonify({"ok": True, "duracao": dur, "janelas": js, "fechado": core.janela_do_dia(loc, d) is None})


@bp.route("/api/agendamentos", methods=["POST"])
def api_agendar():
    """Agenda (o recebimento marcando o que combinou por telefone; o link do fornecedor é a fase 2).
    O horário é revalidado aqui: a tela pode estar velha."""
    q = _quem()
    b = request.get_json(silent=True) or {}
    loc, erro = _local_cfg(b.get("local"))
    if erro:
        return _erro(erro)
    try:
        carga = core.validar_carga(b.get("carga"))
    except ValueError as e:
        return _erro(str(e))
    cf = int(EC._n(b.get("codfornec")))
    try:
        forn = ER._cadastro_fornecedores().get(cf)
    except Exception:                                              # noqa: BLE001
        forn = None
    if not forn:
        return _erro("Escolha o fornecedor.")
    d = _data(b.get("data"))
    dur = core.duracao_descarga(loc["regras"], paletes=carga["paletes"], volumes=carga["volumes"],
                                tipo=carga["tipo"], batida=carga["batida"])
    encaixe = bool(b.get("encaixe"))
    todos, normais = _ocupacao(loc, d)
    validas = {j["inicio"] for j in core.janelas(loc, loc["regras"], d, dur, todos, agora=core.agora_brt(),
                                                  encaixe=encaixe, ocupados_normais=normais)}
    try:
        ini = core._dt(b.get("inicio"))
    except (TypeError, ValueError):
        ini = None
    if not ini or ini.isoformat() not in validas:
        return _erro("Esse horário acabou de ser ocupado ou não cabe mais. Escolha outro.", 409)
    fim = ini + timedelta(minutes=dur)
    numpeds = sorted({int(EC._n(n)) for n in (b.get("numpeds") or []) if int(EC._n(n)) > 0})
    r = store.criar({"codfilial": loc["codfilial"], "dia": d, "inicio": ini, "fim": fim, "codfornec": cf,
                     "fornecedor": (forn.get("FORNECEDOR") or "").strip(), "numpeds": numpeds, "carga": carga,
                     "codcomprador": int(EC._n(forn.get("CODCOMPRADOR"))) or None,
                     "placa": core.placa_limpa(b.get("placa")), "obs": (b.get("obs") or "").strip()[:300] or None,
                     "origem": "encaixe" if encaixe else "interno",
                     "texto": f"Agendado por {q['nome']} para {ini.strftime('%d/%m %H:%M')}."},
                    q, lambda occ, _pedida: (core.docas_livres(occ, loc["docas"], ini, fim) or [None])[0])
    if not r:
        return _erro("Esse horário acabou de ser ocupado. Escolha outro.", 409)
    return jsonify({"ok": True, **r})


@bp.route("/api/encaixe", methods=["POST"])
def api_encaixe():
    """Caminhão que CHEGOU sem agendamento: entra agora, já como "chegou", usando a folga."""
    q = _quem()
    b = request.get_json(silent=True) or {}
    loc, erro = _local_cfg(b.get("local"))
    if erro:
        return _erro(erro)
    try:
        carga = core.validar_carga(b.get("carga"))
    except ValueError as e:
        return _erro(str(e))
    cf = int(EC._n(b.get("codfornec")))
    try:
        forn = ER._cadastro_fornecedores().get(cf)
    except Exception:                                              # noqa: BLE001
        forn = None
    if not forn:
        return _erro("Escolha o fornecedor.")
    agora = core.agora_brt().replace(second=0, microsecond=0)
    dur = core.duracao_descarga(loc["regras"], paletes=carga["paletes"], volumes=carga["volumes"],
                                tipo=carga["tipo"], batida=carga["batida"])
    fim = agora + timedelta(minutes=dur)
    r = store.criar({"codfilial": loc["codfilial"], "dia": agora.date(), "inicio": agora, "fim": fim, "codfornec": cf,
                     "fornecedor": (forn.get("FORNECEDOR") or "").strip(), "numpeds": [], "carga": carga,
                     "placa": core.placa_limpa(b.get("placa")), "obs": None, "origem": "encaixe",
                     "status": "chegou", "chegou_em": agora, "texto": "Chegou sem agendamento (encaixe)."},
                    q, lambda occ, _p: (core.docas_livres(occ, loc["docas"], agora, fim) or [1])[0])
    return jsonify({"ok": True, **r})


def _quando(v):
    """Hora do TOQUE (a fila do tablet manda quando a rede volta). Só vale no passado recente."""
    agora = core.agora_brt()
    try:
        t = core._dt(v) if v else None
    except (TypeError, ValueError):
        t = None
    if not t or t > agora + timedelta(minutes=2) or t < agora - timedelta(hours=12):
        return agora
    return t


@bp.route("/api/agendamentos/<int:aid>/acao", methods=["POST"])
def api_acao(aid):
    q = _quem()
    b = request.get_json(silent=True) or {}
    ag = store.obter(aid)
    if not ag or ag["codfilial"] not in _filiais():
        return _erro("Agendamento não encontrado.", 404)
    acao = b.get("acao")
    chave = (b.get("chave") or "")[:64] or None
    if store.toque_ja_gravado(chave):
        # a fila do tablet reenviou um toque que JÁ entrou (a resposta se perdeu na rede): não é
        # erro — sem isto, o reenvio de "chegou" bateria em "não dá para chegar quem já chegou"
        loc, _e = _local_cfg(ag["codfilial"])
        return jsonify({"ok": True, "repetido": True,
                        "agendamento": _enfeitar(ag, loc["regras"] if loc else core.REGRAS_PADRAO)})
    try:
        para, campo = core.transicao(ag["status"], acao)
    except ValueError as e:
        return _erro(str(e), 409)
    extra, texto = {}, None
    if acao == "doca":
        loc, _e = _local_cfg(ag["codfilial"])
        doca = int(EC._n(b.get("doca") or ag["doca"]))
        if not loc or not (1 <= doca <= loc["docas"]):
            return _erro("Doca inválida.")
        extra["doca"], texto = doca, f"Doca {doca}."
    if acao in ("chegou",) and b.get("placa"):
        extra["placa"] = core.placa_limpa(b.get("placa"))
    if acao == "recusar":
        if b.get("motivo") not in core.MOTIVOS_RECUSA:
            return _erro("Escolha o motivo.")
        extra["motivo"], texto = b["motivo"], core.MOTIVOS_RECUSA[b["motivo"]]
    if acao == "cancelar":                       # quem pediu: o cancelamento do fornecedor em cima da hora pesa na nota dele
        extra["motivo"] = "fornecedor" if b.get("motivo") == "fornecedor" else "mercado"
        texto = core.MOTIVOS_CANCELA[extra["motivo"]] + "."
    res = store.aplicar(aid, acao, para, campo, _quando(b.get("quando")), q, chave, extra, texto)
    if res is None:
        return _erro("Agendamento não encontrado.", 404)
    if acao == "cancelar" and res == "ok" and extra["motivo"] == "mercado":
        from . import servico
        servico.avisar(ag, "cancelado")
    loc, _e = _local_cfg(ag["codfilial"])
    return jsonify({"ok": True, "repetido": res == "repetido",
                    "agendamento": _enfeitar(store.obter(aid), loc["regras"] if loc else core.REGRAS_PADRAO)})


@bp.route("/api/agendamentos/<int:aid>/desfazer", methods=["POST"])
def api_desfazer(aid):
    q = _quem()
    ag = store.obter(aid)
    if not ag or ag["codfilial"] not in _filiais():
        return _erro("Agendamento não encontrado.", 404)
    volta = store.desfazer(aid, q)
    if volta is None:
        return _erro("Só dá para desfazer o último passo, seu, de poucos minutos atrás.", 409)
    loc, _e = _local_cfg(ag["codfilial"])
    return jsonify({"ok": True, "agendamento": _enfeitar(store.obter(aid), loc["regras"] if loc else core.REGRAS_PADRAO)})


@bp.route("/api/agendamentos/<int:aid>")
def api_obter(aid):
    ag = store.obter(aid)
    if not ag or ag["codfilial"] not in _filiais():
        return _erro("Agendamento não encontrado.", 404)
    from . import externo
    loc, _e = _local_cfg(ag["codfilial"])
    regras = loc["regras"] if loc else core.REGRAS_PADRAO
    return jsonify({"ok": True, "agendamento": {**_enfeitar(ag, regras), "cortes": core.cortes(ag.get("itens"))},
                    "notas": store.notas(aid), "pode_decidir": _pode_decidir(_quem(), ag),
                    "nota_fornecedor": _notas([ag["codfornec"]], regras).get(str(ag["codfornec"])),
                    "passe": f"{externo.PR.url_base()}/entrega/passe/{externo.codigo_do_passe(aid)}" if ag.get("codigo") else None})


@bp.route("/api/codigo/<codigo>")
def api_codigo(codigo):
    """O porteiro leu o QR do motorista (ou digitou o código): qual entrega é?"""
    aid = store.por_codigo(codigo.upper().removeprefix("AG:"))
    ag = store.obter(aid) if aid else None
    if not ag or ag["codfilial"] not in _filiais():
        return _erro("Código não encontrado.", 404)
    return jsonify({"ok": True, "id": aid, "codfilial": ag["codfilial"], "local": _nome(ag["codfilial"]), "dia": ag["dia"],
                    "inicio": ag["inicio"], "fornecedor": ag["fornecedor"], "status": ag["status"],
                    "hoje": ag["dia"] == core.agora_brt().date().isoformat()})


# ═════════════════════════ fases 2 e 3: corte, nota, troca de horário ═════════════════════════
def _ag_ou_404(aid):
    ag = store.obter(aid)
    return ag if ag and ag["codfilial"] in _filiais() else None


def _tentar(fn):
    from . import servico
    try:
        return fn()
    except servico.Erro as e:
        return _erro(str(e), e.status)


@bp.route("/api/pendencias")
def api_pendencias():
    """O que pede ação na agenda: entrega menor esperando o aceite e nota diferente do pedido."""
    from . import servico
    q = _quem()
    f = request.args.get("local")
    if f not in _filiais():
        return _erro("Local de recebimento não existe.", 404)
    L = store.pendencias(core.agora_brt().date() - timedelta(days=2), codfilial=f)
    return jsonify({"ok": True, "pendencias": [{**servico.resumo_pendencia(a, _nome(f)), "pode_decidir": _pode_decidir(q, a)} for a in L]})


@bp.route("/api/agendamentos/<int:aid>/corte", methods=["POST"])
def api_corte(aid):
    from . import servico
    q, ag = _quem(), _ag_ou_404(aid)
    if not ag:
        return _erro("Agendamento não encontrado.", 404)
    if not _pode_decidir(q, ag):
        return _erro("Quem decide a entrega menor é o comprador ou o gestor.", 403)
    aceitar = (request.get_json(silent=True) or {}).get("aceitar")
    if not isinstance(aceitar, bool):
        return _erro("Diga se aceita ou se espera completar.")
    return _tentar(lambda: jsonify({"ok": True, "status": servico.decidir_corte(aid, aceitar, q)}))


@bp.route("/api/agendamentos/<int:aid>/ciente", methods=["POST"])
def api_ciente(aid):
    q, ag = _quem(), _ag_ou_404(aid)
    if not ag:
        return _erro("Agendamento não encontrado.", 404)
    if not _pode_decidir(q, ag):
        return _erro("Quem dá ciência da diferença é o comprador ou o gestor.", 403)
    if not store.nota_ciente(aid, q):
        return _erro("Não há diferença pendente nesta entrega.", 409)
    return jsonify({"ok": True})


@bp.route("/api/agendamentos/<int:aid>/nota", methods=["POST"])
def api_nota(aid):
    """O recebimento anexa o XML (o fornecedor mandou por e-mail, por exemplo)."""
    from . import externo, servico
    q, ag = _quem(), _ag_ou_404(aid)
    if not ag:
        return _erro("Agendamento não encontrado.", 404)
    return _tentar(lambda: jsonify({"ok": True, "conferencia": servico.anexar_nota(ag, externo.corpo_xml(), q)}))


@bp.route("/api/agendamentos/<int:aid>/mover", methods=["POST"])
def api_mover(aid):
    """Arrastou o bloco na agenda: outro horário, outro dia ou outra doca, com a duração que já tinha. O recebimento
    pode usar a folga. Mudou o horário → o fornecedor é avisado sozinho."""
    from . import servico
    q, ag = _quem(), _ag_ou_404(aid)
    if not ag:
        return _erro("Agendamento não encontrado.", 404)
    loc, erro = _local_cfg(ag["codfilial"])
    if erro:
        return _erro(erro)
    b = request.get_json(silent=True) or {}
    try:
        ini = core._dt(b.get("inicio"))
    except (TypeError, ValueError):
        ini = None
    if not ini:
        return _erro("Horário inválido.")
    ini = ini.replace(second=0, microsecond=0)
    fim = ini + (core._dt(ag["fim"]) - core._dt(ag["inicio"]))
    jd = core.janela_do_dia(loc, ini.date())
    if not jd or ini < jd[0] or fim > jd[1]:
        return _erro("Fora do horário de recebimento deste dia.", 409)
    if ini < core.agora_brt() and ini != core._dt(ag["inicio"]):
        return _erro("Esse horário já passou.", 409)
    doca = int(EC._n(b.get("doca"))) or None
    if doca and not 1 <= doca <= loc["docas"]:
        return _erro("Doca inválida.")

    def escolher(occ):
        livres = core.docas_livres(occ, loc["docas"], ini, fim)
        return (doca if doca in livres else None) if doca else (livres or [None])[0]
    mudou = ini != core._dt(ag["inicio"])
    r = store.remarcar(aid, {"codfilial": ag["codfilial"], "dia": ini.date(), "inicio": ini, "fim": fim}, q, escolher,
                       f"Mudou para {ini.strftime('%d/%m %H:%M')}, doca {doca}." if doca else f"Mudou para {ini.strftime('%d/%m %H:%M')}.")
    if r == "fechado":
        return _erro("Só dá para mudar entrega que ainda não chegou.", 409)
    if not r:
        return _erro("Já há outro caminhão nessa doca nesse horário.", 409)
    avisados = servico.avisar(store.obter(aid), "remarcado") if mudou else 0
    return jsonify({"ok": True, "doca": r["doca"], "avisados": avisados})


# ───────────────────────── o acesso do fornecedor: link e contatos do portal ─────────────────────────
def _forn_ou_none(cod):
    try:
        return ER._cadastro_fornecedores().get(cod)
    except Exception:                                              # noqa: BLE001
        return None


@bp.route("/api/fornecedores/<int:cod>")
def api_fornecedor(cod):
    """Tudo de um fornecedor: a nota com a conta aberta, o link e quem entra no portal."""
    from portal import store as PS

    from . import externo, servico
    f = _forn_ou_none(cod)
    if not f:
        return _erro("Fornecedor não encontrado.", 404)
    l = store.link(cod)
    contatos = PS.contatos_listar([cod]) if PS.garantir() else []
    return jsonify({"ok": True, "codfornec": cod, "fornecedor": (f.get("FORNECEDOR") or "").strip(),
                    "nota": servico.nota_do_fornecedor(cod, _regras(), min(365, max(7, request.args.get("dias", default=90, type=int)))),
                    "link": {"url": externo.url_do_link(cod, l["versao"]), "ultimo_acesso": l["ultimo_acesso"]} if l and l["ativo"] else None,
                    "portal": f"{externo.PR.url_base()}/fornecedor/", "pode_cadastrar": _pode_dar_acesso(_quem()),
                    "contatos": [{k: c[k] for k in ("id", "nome", "email", "ativo", "ultimo_acesso")} for c in contatos]})


@bp.route("/api/fornecedores/<int:cod>/link", methods=["POST", "DELETE"])
def api_link(cod):
    """Liga o link do fornecedor (o mesmo sempre), gera OUTRO (`novo`: o anterior para de abrir) ou desliga."""
    from . import externo
    q = _quem()
    if not _forn_ou_none(cod):
        return _erro("Fornecedor não encontrado.", 404)
    if request.method == "DELETE":
        store.link_desligar(cod, q)
        return jsonify({"ok": True})
    v = store.link_ativar(cod, q, novo=(request.get_json(silent=True) or {}).get("novo") is True)
    return jsonify({"ok": True, "url": externo.url_do_link(cod, v)})


@bp.route("/api/fornecedores/<int:cod>/contatos", methods=["POST"])
def api_contato(cod):
    """Cadastra quem entra no Portal por este fornecedor. E-mail que já existe ganha mais este fornecedor (o
    representante que atende várias indústrias), sem perder os que tinha."""
    from portal import store as PS
    q, f = _quem(), _forn_ou_none(cod)
    if not _pode_dar_acesso(q):
        return _erro("Quem dá acesso ao portal é o gestor ou o comprador. Você pode mandar o link.", 403)
    if not f:
        return _erro("Fornecedor não encontrado.", 404)
    if not PS.garantir():
        return _erro("Portal indisponível agora.", 503)
    b = request.get_json(silent=True) or {}
    email = PS.email_norm(b.get("email"))[:200]
    if "@" not in email or " " in email or "." not in email.split("@")[-1]:
        return _erro("E-mail inválido.")
    atual = next((c for c in PS.contatos_listar() if PS.email_norm(c["email"]) == email), None)
    forns = [x for x in (atual or {}).get("fornecedores", []) if x["codfornec"] != cod]
    forns.append({"codfornec": cod, "fornecedor": (f.get("FORNECEDOR") or "").strip()})
    PS.contato_salvar({"email": email, "nome": str(b.get("nome") or (atual or {}).get("nome") or "").strip()[:120] or None,
                       "telefone": (atual or {}).get("telefone"), "ativo": True}, forns, q["nome"], (atual or {}).get("id"))
    return jsonify({"ok": True})


@bp.route("/api/medicao")
def api_medicao():
    """O tempo de descarga que a Portaria mediu nos últimos 60 dias, contra o configurado."""
    hoje = core.agora_brt().date()
    return jsonify({"ok": True, "tipos": core.calibrar(store.periodo(None, hoje - timedelta(days=60), hoje), _regras())})


@bp.route("/api/indicadores")
def api_indicadores():
    """Por fornecedor, no período: a nota e os números que a formam, do pior para o melhor. E a régua do próprio
    mercado: quanto esperou o caminhão que chegou no horário."""
    dias = min(365, max(7, request.args.get("dias", default=90, type=int)))
    f = request.args.get("local") or None
    hoje = core.agora_brt().date()
    ags = store.periodo(f, hoje - timedelta(days=dias), hoje)
    regras = _regras()
    tol = regras["tolerancia_min"]
    por = {}
    for a in ags:
        por.setdefault(a["codfornec"], []).append(a)
    forns = core.por_fornecedor(ags, tol)
    for x in forns:
        x["nota"] = core.nota_fornecedor(por[x["codfornec"]], regras)["nota"]
        x["faixa"] = core.faixa_nota(x["nota"])
    forns.sort(key=lambda x: (x["nota"] is None, x["nota"] or 0, -(x["faltas"] or 0)))
    return jsonify({"ok": True, "dias": dias, "resumo": core.resumo([a for a in ags if a["status"] != "cancelado"], tol),
                    "mercado": core.regua_do_mercado(ags, tol), "fornecedores": forns})
