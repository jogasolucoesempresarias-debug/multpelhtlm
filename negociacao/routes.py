"""Rotas do módulo Negociação (`/negociacao/...`).

⚠️ A guarda de LOGIN + área Compras é anexada pelo `server.py` (que conhece a sessão); aqui fica
só a guarda do MÓDULO, que roda antes dela: com o módulo desligado tudo responde 404, inclusive
para quem não está logado — "não existe", em vez de "existe mas você não pode", que já entregaria
informação sobre o produto (mesma política do Compras não contratado).

O interruptor é lido da env A CADA requisição (como `estoque/ia.modulo_ligado`), não importado do
`server`: em produção o container roda `python server.py`, então `server` é `__main__` e o import
traria uma segunda cópia do módulo.

⚠️ Este módulo LÊ o Compras e não muda conta nenhuma dele: produtos (`_build_produtos`), orçamento
(`core.orcamento_winthor`), lead time e pedidos da plataforma saem das MESMAS funções das abas.
Recalcular aqui seria a segunda implementação de um número que a tela do lado já mostra.
"""
import os
from datetime import date, datetime, timedelta

from flask import Blueprint, Response, current_app, jsonify, request, session

from estoque import core as EC
from estoque import routes as ER
from estoque import store as ES

from . import core, marketing, oportunidade, store

bp = Blueprint("negociacao", __name__, url_prefix="/negociacao")


def ligado():
    """O módulo está habilitado nesta instância? (`MODULOS=...,negociacao`). Independe do Compras: os dados do
    ERP vêm das funções do `estoque/`, que existem mesmo com a tela do Compras desligada."""
    mods = [m.strip() for m in os.getenv("MODULOS", "comercial,compras").split(",") if m.strip()]
    return "negociacao" in mods


@bp.before_request
def _modulo_ligado():
    if not ligado():
        if "/api/" in request.path:
            return jsonify({"ok": False, "error": "Módulo Negociação não contratado"}), 404
        return "Módulo Negociação não contratado", 404
    if not store.garantir():
        return jsonify({"ok": False, "error": "Banco indisponível"}), 503


def _erro(msg, status=400):
    return jsonify({"ok": False, "error": msg}), status


# ───────────────────────── quem está logado ─────────────────────────
def _quem():
    u = store.usuario(session.get("user_id"))
    cod = u.get("codcomprador") or session.get("codcomprador")
    return {
        "id": session.get("user_id"),
        "nome": u.get("nome") or session.get("nome"),
        "papel": core.papel(session.get("role"), u.get("gestor_compras"), cod, u.get("trade_marketing")),
        "codcomprador": int(cod) if cod else None,
        # quem aprova o preço de oferta (diretor comercial): marca própria; admin sempre
        "aprova_ofertas": bool(u.get("aprova_ofertas")) or session.get("role") == "admin",
    }


# O trade marketing entra SÓ na aba Marketing: produto, preço e período — nunca custo, margem, orçamento ou
# negociação. A régua é por caminho, para nenhuma rota nova do módulo abrir dado de compra por descuido.
@bp.before_request
def _so_marketing():
    if not session.get("user_id") or not ligado():
        return None
    p = request.path
    if p == "/negociacao/" or p == "/negociacao/api/contexto" or p.startswith("/negociacao/api/campanhas"):
        return None
    if _quem()["papel"] == "marketing":
        return _erro("Seu acesso é só à aba Marketing.", 403)
    return None


def _eh_dono(quem, neg):
    return quem["papel"] == "comprador" and quem["codcomprador"] == neg.get("codcomprador")


def _pode_ver(quem, neg):
    return quem["papel"] in ("gestor", "leitura") or _eh_dono(quem, neg)


def _nome_comprador(cod):
    if not cod:
        return None
    return ER._compradores_map().get(int(cod)) or f"COMPRADOR {cod}"


# ───────────────────────── orçamento (a régua da aba Orçamento) ─────────────────────────
def _orcamento_por_comprador():
    """{nome_comprador: {meta, comprado, pendentes}} do mês, na unidade da requisição.

    `meta` e `comprado` saem de `core.orcamento_winthor` com os MESMOS argumentos da aba Orçamento
    (meta automática = 65% da venda líquida de 30 dias). `pendentes` são os pedidos lançados na
    plataforma que ainda não voltaram do ERP: a aba os mostra à parte, mas aqui eles CONSOMEM o
    orçamento — senão fechar uma negociação (que vira pedido pendente) faria o livre subir."""
    mes, hoje, filiais = ER._mes_atual(), ER._hoje(), ER._filiais_estoque()
    pdata = ER._pedidos_data(filiais, hoje)
    venda_comp = ER._venda_comprador_30d(filiais, ER._filiais_venda(), hoje)
    metas, _metas_ant = ER.metas_do_modelo(mes)      # modelo "por comprador": a meta do gestor
    res = EC.orcamento_winthor(pdata["cab"], venda_comp, ER._compradores_map(),
                               ER._cadastro_fornecedores(), mes, "TODOS", pct=0.65, hoje=hoje,
                               meta_override=None, cnpj_empresa=ER.MULTPEL_EMPRESA["cnpj"],
                               metas_comprador=metas)
    out = {}
    for g in res.get("por_comprador") or []:
        out[g["comprador"]] = {"meta": float(g.get("meta") or 0), "comprado": float(g.get("comprado") or 0),
                               "pendentes": 0.0}
    if ES.ensure():
        manuais = EC.manuais_do_comprador(ES.pedidos_pendentes(mes), "TODOS",
                                          ER._cadastro_fornecedores(), ER._compradores_map())
        for pe in manuais:
            nome = pe.get("comprador")
            if nome:
                o = out.setdefault(nome, {"meta": 0.0, "comprado": 0.0, "pendentes": 0.0})
                o["pendentes"] += float(pe.get("valor_nf") or pe.get("valor") or 0)
    return out


def _orcamento(codcomprador, excluir=None, abertas=None, geral=None):
    """Orçamento do comprador com a faixa "em negociação". `livre` já desconta as OUTRAS
    negociações abertas dele (a `excluir` é a que está sendo avaliada). `None` = sem orçamento
    definido (meta zero ou BI fora) — aí o orçamento não trava nada, e a tela diz isso."""
    nome = _nome_comprador(codcomprador)
    try:
        geral = geral if geral is not None else _orcamento_por_comprador()
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] orçamento indisponível ({e}).")
        return None
    o = geral.get(nome) or {"meta": 0.0, "comprado": 0.0, "pendentes": 0.0}
    abertas = abertas if abertas is not None else store.abertas()
    em_neg = sum(float(a.get("valor_nf") or 0) for a in abertas
                 if a.get("codcomprador") == codcomprador and a.get("id") != excluir)
    if o["meta"] <= 0:
        return {**o, "em_negociacao": round(em_neg, 2), "livre": None, "comprador": nome}
    livre = o["meta"] - o["comprado"] - o["pendentes"] - em_neg
    return {"meta": round(o["meta"], 2), "comprado": round(o["comprado"], 2),
            "pendentes": round(o["pendentes"], 2), "em_negociacao": round(em_neg, 2),
            "livre": round(livre, 2), "comprador": nome}


def _alcada(codcomprador):
    return core.alcada_efetiva(store.alcadas().get(codcomprador), store.config("alcada_padrao"))


def _avaliar(codcomprador, valor_nf, excluir=None, abertas=None, geral=None, alcadas=None, padrao=None):
    """(motivos para o gestor, orçamento, alçada) de uma negociação com este valor.
    `abertas`/`geral`/`alcadas` evitam refazer as consultas quando o painel avalia várias."""
    orc = _orcamento(codcomprador, excluir=excluir, abertas=abertas, geral=geral)
    if alcadas is None:
        alc, sem_limite = _alcada(codcomprador)
    else:
        alc, sem_limite = core.alcada_efetiva(alcadas.get(codcomprador), padrao)
    livre_depois = None if not orc or orc.get("livre") is None else orc["livre"] - valor_nf
    motivos = core.motivos_aval(valor_nf, alc, sem_limite, livre_depois)
    return motivos, orc, {"alcada": alc, "sem_limite": sem_limite, "livre_depois": livre_depois}


# ───────────────────────── contexto ─────────────────────────
@bp.route("/api/contexto")
def api_contexto():
    """Quem está logado e o que pode fazer. É a primeira chamada da tela."""
    q = _quem()
    alc, sem_limite = _alcada(q["codcomprador"]) if q["codcomprador"] else (None, False)
    return jsonify({
        "ok": True, **q,
        "comprador_nome": _nome_comprador(q["codcomprador"]),
        "alcada": alc, "sem_limite": sem_limite,
        "alcada_padrao": store.config("alcada_padrao"),
        "modelo_orcamento": ER.modelo_orcamento(),
        "filiais": [{"codfilial": str(f), "nome": _nome_filial(f)} for f in ER._filiais_estoque()],
        "nomes_filial": {f: _nome_filial(f) for f in _todas_filiais()},
        "capacidade": store.config("capacidade") or {},
        "enderecos": store.config("enderecos") or {},
        "sem_recebimento": store.config("sem_recebimento", core.SEM_RECEBIMENTO_PADRAO),
        "dias_semana": core.DIAS_SEMANA,
        # a página própria do módulo escolhe a unidade (loja, rede) como o Compras fazia no cabeçalho dele
        "unidades": [{"id": k, "nome": u.get("nome") or k} for k, u in ER.UNIDADES.items()], "unidade_padrao": ER.UNIDADE_PADRAO,
        "status": core.STATUS, "abertos": core.ABERTOS, "tipos": core.TIPOS,
        "motivos_perda": core.MOTIVOS_PERDA,
        # aba Marketing: campanhas em que ainda dá para pôr oferta, e o que espera quem aprova
        "canais": marketing.CANAIS, "campanhas": [{"id": k["id"], "nome": k["nome"], "inicio": k["inicio"], "fim": k["fim"],
                                                   "prazo_negociacao": k.get("prazo_negociacao")}
                                                  for k in marketing.campanhas(incluir_encerradas=False)],
        "pode_campanha": q["papel"] in ("gestor", "marketing"),
        "ofertas_aguardando": marketing.aguardando() if q["aprova_ofertas"] else 0,
    })


# ───────────────────────── fornecedor e itens ─────────────────────────
@bp.route("/api/fornecedores")
def api_fornecedores():
    q = (request.args.get("q") or "").strip().lower()
    if len(q) < 2:
        return jsonify({"ok": True, "fornecedores": []})
    comp = ER._compradores_map()
    out = []
    for cf, f in ER._cadastro_fornecedores().items():
        nome = (f.get("FORNECEDOR") or "").strip()
        if q in str(cf) or q in nome.lower() or q in (f.get("FANTASIA") or "").lower():
            cc = int(EC._n(f.get("CODCOMPRADOR"))) or None
            out.append({"codfornec": cf, "fornecedor": nome, "codcomprador": cc,
                        "comprador": comp.get(cc) if cc else None})
    out.sort(key=lambda x: x["fornecedor"])
    return jsonify({"ok": True, "fornecedores": out[:20]})


# campos da ficha do produto que a tela de registro mostra (mesmos nomes do Compras)
_CAMPOS_PROD = ("codprod", "descricao", "embalagem", "caixa", "qtunitcx", "codepto", "curva_abc",
                "qtdisp", "giro_dia", "giro_mes", "cobertura_dias", "cobertura_proj",
                "estoque_projetado", "qtd_ja_pedida", "qt_transicao", "sugestao_compra", "sugestao_cx",
                "custo_unit", "custo_ult_ent", "preco_venda", "perc_ipi", "perc_st", "trib_firme",
                "status_abast", "previsao_entrega", "dias_sem_venda")


def _urgencia(p):
    """Ordem da lista: ruptura primeiro, depois quem tem sugestão de compra (menor cobertura
    antes), depois o resto pela curva."""
    zerado = (p.get("qtdisp") or 0) <= 0 and (p.get("giro_dia") or 0) > 0
    sug = (p.get("sugestao_compra") or 0) > 0
    cob = p.get("cobertura_dias")
    return (0 if zerado else 1 if sug else 2, cob if cob is not None else 99999,
            {"A": 0, "B": 1, "C": 2}.get(p.get("curva_abc"), 3), p.get("descricao") or "")


@bp.route("/api/fornecedor/<int:codfornec>")
def api_fornecedor(codfornec):
    """O fornecedor e os produtos DELE com a ficha do Compras — o ponto de partida do registro."""
    forn = ER._cadastro_fornecedores().get(codfornec)
    if not forn:
        return _erro("Fornecedor não encontrado.", 404)
    produtos, _params, _fil = ER._build_produtos()
    itens = sorted(({k: p.get(k) for k in _CAMPOS_PROD} for p in produtos
                    if int(p.get("codfornec") or 0) == codfornec), key=_urgencia)
    lead = next((l for l in ER._leadtime_res(ER._hoje()).get("fornecedores") or []
                 if l.get("codfornec") == codfornec), None)
    cc = int(EC._n(forn.get("CODCOMPRADOR"))) or None
    prazo_cad = int(EC._n(forn.get("PRAZOENTREGA"))) or None
    return jsonify({
        "entrega": _nota_de_entrega(codfornec),
        "prazo": core.prazo_fornecedor(lead, prazo_cad),
        "filial_sugerida": _filial_do_ultimo_pedido(codfornec),
        "ok": True,
        "fornecedor": {"codfornec": codfornec, "fornecedor": (forn.get("FORNECEDOR") or "").strip(),
                       "codcomprador": cc, "comprador": _nome_comprador(cc),
                       "prazo_cadastro": int(EC._n(forn.get("PRAZOENTREGA"))) or None},
        "lead": {k: lead.get(k) for k in ("lead_real", "lead_todos", "confiavel", "n", "prazo_manual")} if lead else None,
        "itens": itens,
    })


def _filial_do_ultimo_pedido(codfornec):
    """Onde este fornecedor entregou por último (dentro da unidade) — o padrão do "Entregar em"."""
    fil = [str(f) for f in ER._filiais_estoque()]
    try:
        cab = ER._pedidos_data(ER._filiais_estoque(), ER._hoje()).get("cab") or []
    except Exception:                                              # noqa: BLE001
        cab = []
    meus = sorted((r for r in cab if int(core._f(r.get("CODFORNEC"))) == codfornec
                   and str(r.get("CODFILIAL") or "").strip() in fil), key=lambda r: str(r.get("DTEMISSAO") or ""))
    if meus:
        return str(meus[-1].get("CODFILIAL")).strip()
    return fil[0] if fil else None


@bp.route("/api/orcamento")
def api_orcamento():
    """Orçamento + alçada de um comprador (o do formulário), descontando as outras negociações
    abertas dele. `?excluir=<id>` tira a própria negociação ao editar."""
    q = _quem()
    cod = request.args.get("codcomprador", type=int) or q["codcomprador"]
    if q["papel"] == "comprador":
        cod = q["codcomprador"]
    if not cod:
        return jsonify({"ok": True, "orcamento": None, "alcada": None, "sem_limite": False})
    alc, sem_limite = _alcada(cod)
    return jsonify({"ok": True, "orcamento": _orcamento(cod, excluir=request.args.get("excluir", type=int)),
                    "alcada": alc, "sem_limite": sem_limite})


# ───────────────────────── negociações ─────────────────────────
def _resumo_lista(n):
    return {**n, "status_rotulo": core.STATUS.get(n["status"], n["status"]),
            "tipo_rotulo": core.TIPOS.get(n.get("tipo"), n.get("tipo"))}


@bp.route("/api/negociacoes")
def api_listar():
    q = _quem()
    desde = date.today() - timedelta(days=60)          # abertas sempre; encerradas dos últimos 60 dias
    lista = store.listar(q["codcomprador"] if q["papel"] == "comprador" else None, desde=desde)
    return jsonify({"ok": True, "papel": q["papel"], "negociacoes": [_resumo_lista(n) for n in lista]})


def _deptos(codprods):
    cad = ER._cadastro_produtos()
    return {c: EC.cod_str((cad.get(c) or {}).get("CODEPTO")) or None for c in codprods}


@bp.route("/api/negociacoes/<int:neg_id>")
def api_obter(neg_id):
    q = _quem()
    neg = store.obter(neg_id)
    if not neg or not _pode_ver(q, neg):
        return _erro("Negociação não encontrada.", 404)
    abertas = store.abertas()
    motivos, orc, alc = ([], None, None)
    if neg["status"] in core.ABERTOS:
        motivos, orc, alc = _avaliar(neg["codcomprador"], float(neg.get("valor_nf") or 0), excluir=neg_id)
    codprods = [it["codprod"] for it in neg["itens"]] + [c for a in abertas for c in (a.get("itens") or [])]
    confl = core.conflitos(neg_id, neg["itens"], _deptos(set(codprods)), abertas) \
        if neg["status"] in core.ABERTOS else {"produto": [], "categoria": []}
    eh_dono = _eh_dono(q, neg)
    acoes = []
    for a in core.ACOES:
        try:
            core.transicao(neg["status"], a, q["papel"], eh_dono, motivos, neg.get("valor_nf"),
                           neg.get("valor_liberado"), texto="x", motivo_perda="preco")
            acoes.append(a)
        except ValueError:
            pass
    of = store.oferta_da_negociacao(neg_id) if neg.get("tipo") == "oportunidade" else None
    camp = marketing.campanha(neg["campanha_id"]) if neg.get("campanha_id") else None
    return jsonify({"ok": True, "negociacao": _resumo_lista(neg), "motivos": motivos, "orcamento": orc,
                    "campanha": {"id": camp["id"], "nome": camp["nome"], "inicio": camp["inicio"], "fim": camp["fim"]} if camp else None,
                    "ofertas": {str(k): v for k, v in marketing.ofertas_da_negociacao(neg_id).items()} if camp else {},
                    "oferta": {"id": of["id"], "validade": of["validade"],
                               "vencida": oportunidade.vencida(of, core.agora_brt().date())} if of else None,
                    "alcada": alc, "conflitos": confl, "acoes": acoes,
                    "pode_editar": neg["status"] in core.ABERTOS and (eh_dono or q["papel"] == "gestor"),
                    "precisa_aval": bool(motivos) and not core.cobre_liberacao(
                        neg["status"], neg.get("valor_nf"), neg.get("valor_liberado"))})


def _dados(body, quem, forn_cad, codfornec):
    if quem["papel"] == "comprador":
        cod = quem["codcomprador"]
    else:
        cod = body.get("codcomprador") or int(EC._n(forn_cad.get("CODCOMPRADOR"))) or None
    tipo = body.get("tipo") if body.get("tipo") in core.TIPOS else "regular"
    verba = core._f(body.get("verba_valor"))
    return {
        "unidade": (body.get("unidade") or ER.UNIDADE_PADRAO)[:30],
        "codfornec": codfornec, "fornecedor": (forn_cad.get("FORNECEDOR") or "").strip(),
        "codcomprador": int(cod) if cod else None, "comprador": _nome_comprador(cod),
        "tipo": tipo,
        "entrega_prevista": body.get("entrega_prevista") or None,
        "prazo_resposta": body.get("prazo_resposta") or None,
        "contrapartida": (body.get("contrapartida") or "").strip()[:500] or None,
        "obs": (body.get("obs") or "").strip()[:1000] or None,
        "verba_valor": round(verba, 2) if verba > 0 else None,
        "verba_motivo": (body.get("verba_motivo") or "").strip()[:200] or None,
        "verba_vencimento": body.get("verba_vencimento") or None,
        "filial_entrega": _filial_valida(body.get("filial_entrega")),
        "campanha_id": _campanha_valida(body.get("campanha_id")),
    }


def _campanha_valida(cid):
    cid = int(core._f(cid))
    return cid if cid and marketing.campanha(cid) else None


def _todas_filiais():
    """Filiais de estoque de TODAS as unidades configuradas (é onde o caminhão descarrega)."""
    out = []
    for u in ER.UNIDADES.values():
        for f in u.get("estoque") or []:
            if str(f) not in out:
                out.append(str(f))
    return out


def _filial_valida(f):
    f = str(f or "").strip()
    if f in _todas_filiais():
        return f
    fil = ER._filiais_estoque()
    return str(fil[0]) if len(fil) == 1 else None          # unidade de um lugar só: é ele


def _nome_filial(f):
    return ER.NOMES_FILIAL.get(str(f)) or f"Filial {f}"


def _texto_motivos(motivos):
    return "; ".join(m["texto"] for m in motivos)


@bp.route("/api/negociacoes", methods=["POST"])
def api_criar():
    q = _quem()
    if q["papel"] == "leitura":
        return _erro("Seu acesso é de leitura.", 403)
    body = request.get_json(silent=True) or {}
    codfornec = int(core._f(body.get("codfornec")))
    forn = ER._cadastro_fornecedores().get(codfornec)
    if not forn:
        return _erro("Escolha o fornecedor.")
    itens = core.limpar_itens(body.get("itens"))
    if not itens:
        return _erro("Inclua ao menos um produto com quantidade e custo.")
    dados = _dados(body, q, forn, codfornec)
    if not dados["codcomprador"]:
        return _erro("Fornecedor sem comprador no cadastro: escolha o comprador.")
    val = core.valores(itens)
    motivos, _orc, _alc = _avaliar(dados["codcomprador"], val["nf"])
    status = core.status_ao_salvar("conversa", motivos, val["nf"], None)
    if body.get("pedir_aval") and status == "conversa":
        status = "gestor"
    texto = "Negociação registrada." + (f" Vai para o gestor: {_texto_motivos(motivos)}." if motivos else "")
    if (body.get("comentario") or "").strip():
        texto += " " + body["comentario"].strip()[:500]
    neg_id = store.criar(dados, itens, val, status, q, texto)
    return jsonify({"ok": True, "id": neg_id, "status": status, "motivos": motivos})


@bp.route("/api/negociacoes/<int:neg_id>", methods=["PUT"])
def api_editar(neg_id):
    q = _quem()
    neg = store.obter(neg_id)
    if not neg or not _pode_ver(q, neg):
        return _erro("Negociação não encontrada.", 404)
    if not (_eh_dono(q, neg) or q["papel"] == "gestor"):
        return _erro("Você não pode alterar esta negociação.", 403)
    if neg["status"] not in core.ABERTOS:
        return _erro("Negociação encerrada não pode ser alterada.")
    body = request.get_json(silent=True) or {}
    forn = ER._cadastro_fornecedores().get(neg["codfornec"]) or {"FORNECEDOR": neg["fornecedor"]}
    itens = core.limpar_itens(body.get("itens"))
    if not itens:
        return _erro("Inclua ao menos um produto com quantidade e custo.")
    dados = _dados({**body, "codcomprador": body.get("codcomprador") or neg["codcomprador"]}, q, forn,
                   neg["codfornec"])
    if q["papel"] == "comprador":
        dados["codcomprador"], dados["comprador"] = neg["codcomprador"], neg["comprador"]
    val = core.valores(itens)
    motivos, _orc, _alc = _avaliar(dados["codcomprador"], val["nf"], excluir=neg_id)
    status = core.status_ao_salvar(neg["status"], motivos, val["nf"], neg.get("valor_liberado"))
    texto = "Negociação alterada." + (f" Vai para o gestor: {_texto_motivos(motivos)}."
                                      if status == "gestor" and neg["status"] != "gestor" else "")
    store.atualizar(neg_id, dados, itens, val, neg["status"], status, q, texto)
    return jsonify({"ok": True, "id": neg_id, "status": status, "motivos": motivos})


_TEXTO_ACAO = {
    "aguardar_fornecedor": "Esperando resposta do fornecedor.",
    "retomar": "Conversa retomada.",
    "pedir_aval": "Pediu o aval do gestor.",
    "liberar": "Liberada pelo gestor.",
    "renegociar": "Gestor pediu para renegociar.",
    "fechar": "Negócio fechado.",
    "nao_fechou": "Não fechou.",
    "comentar": None,
}


def _validar_acao(neg, q, body, acao, texto):
    """(status novo, texto) da ação — ou (None, resposta de erro). Fonte única de "pode fechar?" para o botão de fechar
    sem pedido e para o fechar que gera o pedido."""
    motivo_perda = body.get("motivo_perda")
    motivos = []
    if acao == "fechar" and neg.get("tipo") == "oportunidade" and neg["status"] in core.ABERTOS:
        of = store.oferta_da_negociacao(neg["id"])
        if of and oportunidade.vencida(of, core.agora_brt().date()):
            venceu = core._dia(of["validade"]).strftime("%d/%m/%Y")
            if body.get("confirmo_vencida") is not True:
                return None, _erro(f"A oferta do fornecedor venceu em {venceu}. Confirme com ele antes de fechar.", 409)
            texto = f"Oferta vencida em {venceu}: o fornecedor confirmou que mantém. {texto}".strip()
    if acao == "fechar" and neg["status"] in core.ABERTOS:
        motivos, _o, _a = _avaliar(neg["codcomprador"], float(neg.get("valor_nf") or 0), excluir=neg["id"])
    try:
        return core.transicao(neg["status"], acao, q["papel"], _eh_dono(q, neg), motivos,
                              neg.get("valor_nf"), neg.get("valor_liberado"), texto, motivo_perda), texto
    except ValueError as e:
        return None, _erro(str(e), 403 if "não pode" in str(e) else 400)


@bp.route("/api/negociacoes/<int:neg_id>/acao", methods=["POST"])
def api_acao(neg_id):
    q = _quem()
    neg = store.obter(neg_id)
    if not neg or not _pode_ver(q, neg):
        return _erro("Negociação não encontrada.", 404)
    body = request.get_json(silent=True) or {}
    acao, texto = body.get("acao"), (body.get("texto") or "").strip()[:1000]
    motivo_perda = body.get("motivo_perda")
    novo, texto = _validar_acao(neg, q, body, acao, texto)
    if novo is None:
        return texto
    extra = {}
    if acao == "liberar":
        extra["valor_liberado"] = neg.get("valor_nf")
    elif acao == "renegociar":
        extra["valor_liberado"] = None
    elif acao == "nao_fechou":
        extra["motivo_perda"] = motivo_perda
    elif acao == "fechar" and body.get("pedido_id"):
        extra["pedido_id"] = int(core._f(body.get("pedido_id"))) or None
    base = _TEXTO_ACAO.get(acao)
    if acao == "nao_fechou":
        base = f"Não fechou: {core.MOTIVOS_PERDA[motivo_perda].lower()}."
    frase = " ".join(t for t in (base, texto) if t)
    store.acao(neg_id, q, acao, neg["status"], novo, frase, extra)
    return jsonify({"ok": True, "status": novo})


# ───────────────────────── aba Marketing: campanhas e preço de oferta ─────────────────────────
@bp.route("/api/campanhas")
def api_campanhas():
    q = _quem()
    return jsonify({"ok": True, "papel": q["papel"], "canais": marketing.CANAIS,
                    "pode_campanha": q["papel"] in ("gestor", "marketing"), "aprova_ofertas": q["aprova_ofertas"],
                    "campanhas": marketing.campanhas()})


@bp.route("/api/campanhas", methods=["POST"])
@bp.route("/api/campanhas/<int:cid>", methods=["PUT"])
def api_campanha_salvar(cid=None):
    q = _quem()
    if q["papel"] not in ("gestor", "marketing"):
        return _erro("Quem cria campanhas é o trade marketing ou o gestor.", 403)
    dados, erro = marketing.limpar_campanha(request.get_json(silent=True) or {})
    if erro:
        return _erro(erro)
    cid = marketing.campanha_salvar(dados, q, cid)
    if not cid:
        return _erro("Campanha não encontrada.", 404)
    return jsonify({"ok": True, "id": cid})


@bp.route("/api/campanhas/<int:cid>", methods=["DELETE"])
def api_campanha_excluir(cid):
    q = _quem()
    if q["papel"] not in ("gestor", "marketing"):
        return _erro("Quem exclui campanhas é o trade marketing ou o gestor.", 403)
    if not marketing.campanha_excluir(cid):
        return _erro("Campanha não encontrada.", 404)
    return jsonify({"ok": True})


def _itens_para(q, cid):
    lista = marketing.itens(cid)
    return [marketing.para_marketing(x) for x in lista] if q["papel"] == "marketing" else lista


@bp.route("/api/campanhas/<int:cid>")
def api_campanha(cid):
    q = _quem()
    k = marketing.campanha(cid)
    if not k:
        return _erro("Campanha não encontrada.", 404)
    return jsonify({"ok": True, "campanha": k, "itens": _itens_para(q, cid), "aprova_ofertas": q["aprova_ofertas"],
                    "ve_custo": q["papel"] != "marketing"})


@bp.route("/api/campanhas/<int:cid>/decidir", methods=["POST"])
def api_campanha_decidir(cid):
    """Aprova ou recusa preços de oferta, item a item ou vários de uma vez. Só quem aprova ofertas."""
    q = _quem()
    if not q["aprova_ofertas"]:
        return _erro("Quem aprova o preço de oferta é a direção comercial.", 403)
    if not marketing.campanha(cid):
        return _erro("Campanha não encontrada.", 404)
    body = request.get_json(silent=True) or {}
    aprovar = body.get("aprovar") is True
    motivo = str(body.get("motivo") or "").strip()[:300]
    if not aprovar and not motivo:
        return _erro("Diga o motivo da recusa: o comprador vê no histórico da negociação.")
    chaves = [(int(core._f(x.get("negociacao_id"))), int(core._f(x.get("codprod")))) for x in (body.get("itens") or [])]
    chaves = [c for c in chaves if c[0] and c[1]]
    if not chaves:
        return _erro("Escolha ao menos um item.")
    n = marketing.decidir(cid, chaves, aprovar, motivo, q)
    return jsonify({"ok": True, "decididos": n})


@bp.route("/api/campanhas/<int:cid>.xlsx")
def api_campanha_xlsx(cid):
    q = _quem()
    k = marketing.campanha(cid)
    if not k:
        return _erro("Campanha não encontrada.", 404)
    import re as _re
    nome = _re.sub(r"[^A-Za-z0-9 ._-]", "", k["nome"]).strip() or f"campanha_{cid}"
    return Response(marketing.xlsx(k, _itens_para(q, cid), q["papel"] != "marketing"),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{nome}.xlsx"'})


@bp.route("/api/campanhas/<int:cid>.pdf")
def api_campanha_pdf(cid):
    q = _quem()
    k = marketing.campanha(cid)
    if not k:
        return _erro("Campanha não encontrada.", 404)
    return Response(marketing.pdf(k, _itens_para(q, cid), ER.MULTPEL_EMPRESA), mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="campanha_{cid}.pdf"'})


# ───────────────────────── fechar = pedido de compra, gerado aqui mesmo ─────────────────────────
@bp.route("/api/negociacoes/<int:neg_id>/pedido", methods=["POST"])
def api_fechar_com_pedido(neg_id):
    """Fecha o negócio e gera o PEDIDO DA PLATAFORMA com o que foi negociado (quantidade em unidades, custo, IPI e
    ST). O mesmo pedido de sempre: conta como pendente no Orçamento, sai na planilha de importação do ERP e em PDF,
    e a Conferência o liga ao pedido do ERP com certeza. Não depende da tela do Compras (o módulo é vendido sozinho).
    Dois cliques nunca geram dois pedidos (`store.pedido_da_negociacao` trava a negociação)."""
    q = _quem()
    neg = store.obter(neg_id)
    if not neg or not _pode_ver(q, neg):
        return _erro("Negociação não encontrada.", 404)
    body = request.get_json(silent=True) or {}
    if neg["status"] == "fechada" and neg.get("pedido_id"):
        return jsonify({"ok": True, "pedido_id": neg["pedido_id"], "repetido": True})
    novo, texto = _validar_acao(neg, q, body, "fechar", (body.get("texto") or "").strip()[:1000])
    if novo is None:
        return texto
    hoje = date.today()
    itens = [{"codprod": it["codprod"], "descricao": it.get("descricao"), "qtunitcx": core._f(it.get("qtunitcx")) or None,
              "qtd": core._f(it["qt_un"]), "custo_unit": round(core._f(it["custo_un"]), 6),
              "valor": round(core._f(it["qt_un"]) * core._f(it["custo_un"]), 2),
              "perc_ipi": core._f(it.get("perc_ipi")), "perc_st": core._f(it.get("perc_st"))} for it in neg["itens"]]
    pid, novo_ped = store.pedido_da_negociacao(neg_id, {
        "data_pedido": hoje.isoformat(), "mes": hoje.isoformat()[:7], "comprador": neg.get("comprador"),
        "codfornec": neg["codfornec"], "fornecedor": neg["fornecedor"], "n_pedido": f"N{neg_id}",
        "valor": round(core._f(neg.get("valor_merc")), 2), "valor_nf": round(core._f(neg.get("valor_nf")), 2),
        "obs": f"Negociação nº {neg_id}", "itens": itens})
    if novo_ped or (store.obter(neg_id) or {}).get("status") != "fechada":   # 2º clique não repete o histórico
        store.acao(neg_id, q, "fechar", neg["status"], novo, f"Negócio fechado. Pedido de compra nº N{neg_id} gerado. {texto}".strip(),
                   {"pedido_id": pid})
    return jsonify({"ok": True, "pedido_id": pid, "status": novo, **_ficha_email(neg["codfornec"])})


def _ficha_email(codfornec):
    return {"email_pedidos": (store.fornecedor_fichas([codfornec]).get(codfornec) or {}).get("email_pedidos")}


def _pedido_da_casa(pid, q):
    """(pedido, itens, origem) de um pedido gerado PELO módulo (negociação ou cotação), que o usuário pode ver."""
    pe = ES.pedido_get(pid) if ES.ensure() else None
    if not pe or pe.get("origem") not in ("NEGOCIACAO", "COTACAO"):
        return None, None, None
    if pe["origem"] == "NEGOCIACAO":
        neg = store.negociacao_do_pedido(pid)
        if not neg or not _pode_ver(q, neg):
            return None, None, None
        return pe, ES.pedido_itens(pid), neg
    cot = store.cotacao_obter(pe.get("cotacao_id")) if pe.get("cotacao_id") else None
    if not cot or not (q["papel"] in ("gestor", "leitura") or q["codcomprador"] == cot.get("codcomprador")):
        return None, None, None
    return pe, ES.pedido_itens(pid), cot


def _pdf_do_pedido(pe, itens, ref):
    from . import pedidos as P
    if pe["origem"] == "COTACAO":
        itens = next((x["itens"] for x in store.pedidos_da_cotacao(ref["id"]) if x["id"] == pe["id"]), itens)
        return P.pdf(pe, itens, ref, ER.MULTPEL_EMPRESA, _entrega(ref))
    return P.pdf(pe, itens, {"id": ref["id"], "titulo": "", "comprador": ref.get("comprador")}, ER.MULTPEL_EMPRESA,
                 _entrega({"codfilial": ref.get("filial_entrega")}),
                 referencia=(f"Negociação nº {ref['id']}", "Pedido gerado a partir da negociação acima, com os preços, quantidades e "
                                                           "condições combinados com o fornecedor. Em caso de divergência, fale com o comprador antes de faturar."))


@bp.route("/api/pedidos/<int:pid>.pdf")
def api_pedido_pdf(pid):
    pe, itens, ref = _pedido_da_casa(pid, _quem())
    if not pe:
        return _erro("Pedido não encontrado.", 404)
    return Response(_pdf_do_pedido(pe, itens, ref), mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="pedido_{pe["n_pedido"]}.pdf"'})


@bp.route("/api/pedidos/<int:pid>.xlsx")
def api_pedido_planilha(pid):
    """A planilha de importação do ERP — a MESMA do Gestão de Estoque (chamada por dentro, sem passar pela rota dele:
    o Compras pode nem estar contratado nesta instância)."""
    pe, _itens, _ref = _pedido_da_casa(pid, _quem())
    if not pe:
        return _erro("Pedido não encontrado.", 404)
    return ER.api_pedido_xlsx(pid)


@bp.route("/api/pedidos/<int:pid>/enviar", methods=["POST"])
def api_pedido_enviar(pid):
    """Manda o PDF ao fornecedor. O e-mail informado fica na ficha dele (vale para as próximas)."""
    from . import pedidos as P
    q = _quem()
    if q["papel"] == "leitura":
        return _erro("Seu acesso é de leitura.", 403)
    pe, itens, ref = _pedido_da_casa(pid, q)
    if not pe:
        return _erro("Pedido não encontrado.", 404)
    para = str((request.get_json(silent=True) or {}).get("email") or "").strip().lower()[:200]
    if not para or "@" not in para or " " in para:
        return _erro("Digite o e-mail de pedidos do fornecedor.")
    store.fornecedor_ficha_salvar(pe["codfornec"], {"email_pedidos": para}, q["id"])
    from html import escape
    emp = ER.MULTPEL_EMPRESA.get("razao") or "Comprador"
    ok, info = P.enviar_email(para, f"Pedido de compra nº {pe['n_pedido']} — {emp}",
                              f"<p>Olá,</p><p>Segue o <b>pedido de compra nº {escape(str(pe['n_pedido']))}</b> da {escape(emp)}.</p>"
                              f"<p>Total: <b>{P._brl(pe.get('valor_nf') or pe.get('valor'))}</b>. O PDF está em anexo.</p>",
                              [(f"pedido_{pe['n_pedido']}.pdf", _pdf_do_pedido(pe, itens, ref))])
    store.pedido_email_registrar(pid, ok, info)
    if not ok:
        return _erro(f"Não foi possível enviar: {info}.", 502)
    return jsonify({"ok": True})


@bp.route("/")
def pagina():
    """A tela do módulo. Módulo próprio da tela inicial (área `negociacao`), como o Agendamento."""
    from flask import send_from_directory
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "negociacao.html")


@bp.route("/api/produtos/busca")
def api_produtos_busca():
    """Busca de produto por nome ou código para os formulários do módulo (cotação, oportunidade). Antes usava a
    busca do Compras, que não existe onde só a Negociação foi contratada."""
    _quem()
    return ER.api_busca()


# ───────────────────────── compradores: orçamento e alçada (gestor) ─────────────────────────
@bp.route("/api/compradores")
def api_compradores():
    q = _quem()
    if q["papel"] != "gestor":
        return _erro("Só o gestor de compras vê esta lista.", 403)
    abertas = store.abertas()
    try:
        geral = _orcamento_por_comprador()
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] orçamento indisponível ({e}).")
        geral = None
    alcadas, padrao = store.alcadas(), store.config("alcada_padrao")
    out = []
    for c in ER.compradores_reais():
        cod = c["codcomprador"]
        alc, sem_limite = core.alcada_efetiva(alcadas.get(cod), padrao)
        abertas_dele = [a for a in abertas if a.get("codcomprador") == cod]
        out.append({**c, "alcada": (alcadas.get(cod) or {}).get("alcada"), "sem_limite": sem_limite,
                    "alcada_efetiva": alc,
                    "orcamento": _orcamento(cod, abertas=abertas, geral=geral) if geral is not None else None,
                    "n_abertas": len(abertas_dele)})
    return jsonify({"ok": True, "compradores": out, "alcada_padrao": padrao})


@bp.route("/api/compradores/<int:codcomprador>", methods=["PUT"])
def api_alcada(codcomprador):
    q = _quem()
    if q["papel"] != "gestor":
        return _erro("Só o gestor de compras define a alçada.", 403)
    body = request.get_json(silent=True) or {}
    alc = core._f(body.get("alcada"))
    store.salvar_alcada(codcomprador, round(alc, 2) if alc > 0 else None, bool(body.get("sem_limite")), q["id"])
    return jsonify({"ok": True})


@bp.route("/api/config", methods=["PUT"])
def api_config():
    q = _quem()
    if q["papel"] != "gestor":
        return _erro("Só o gestor de compras altera a configuração.", 403)
    body = request.get_json(silent=True) or {}
    if "alcada_padrao" in body:
        v = core._f(body.get("alcada_padrao"))
        store.config_set("alcada_padrao", round(v, 2) if v > 0 else None, q["id"])
    if "capacidade" in body:
        conhecidas = set(_todas_filiais())
        cap = dict(store.config("capacidade") or {})
        for f, n in (body.get("capacidade") or {}).items():
            if str(f) not in conhecidas:
                return _erro(f"Filial {f} não existe.")
            n = int(core._f(n))
            if n < 0 or n > 999:
                return _erro("Capacidade entre 0 e 999 entregas por dia.")
            cap[str(f)] = n or None
        store.config_set("capacidade", cap, q["id"])
    if "enderecos" in body:                                        # vai no pedido da cotação (PDF do fornecedor)
        conhecidas = set(_todas_filiais())
        novo = dict(store.config("enderecos") or {})
        for f, t in (body.get("enderecos") or {}).items():
            if str(f) not in conhecidas:
                return _erro(f"Filial {f} não existe.")
            novo[str(f)] = " ".join(str(t or "").split())[:200] or None
        store.config_set("enderecos", {k: v for k, v in novo.items() if v}, q["id"])
    if "sem_recebimento" in body:
        dias = sorted({int(core._f(d)) for d in body.get("sem_recebimento") or [] if 0 <= int(core._f(d)) <= 6})
        if len(dias) == 7:
            return _erro("Algum dia da semana precisa receber.")
        store.config_set("sem_recebimento", dias, q["id"])
    return jsonify({"ok": True})


# ───────────────────────── painel (fase 2) ─────────────────────────
def _soma_orc(orcs):
    """Total da equipe. Comprador SEM orçamento definido fica de fora da soma de meta e livre
    (somar o comprado dele contra uma meta zero faria o livre da equipe mentir para baixo), e a
    tela diz quantos ficaram fora."""
    com = [o for o in orcs if o and o.get("livre") is not None]
    t = {k: round(sum(float(o.get(k) or 0) for o in com), 2)
         for k in ("meta", "comprado", "pendentes", "em_negociacao", "livre")}
    t["sem_orcamento"] = sum(1 for o in orcs if not o or o.get("livre") is None)
    return t


@bp.route("/api/painel")
def api_painel():
    """O painel inteiro numa chamada: orçamento (total e por comprador), o que precisa de decisão
    e o resultado do período. Comprador vê só o dele; gestor e leitura veem a equipe."""
    q = _quem()
    hoje = date.today()
    abertas = store.abertas()
    try:
        geral = _orcamento_por_comprador()
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] orçamento indisponível ({e}).")
        geral = None
    alcadas, padrao = store.alcadas(), store.config("alcada_padrao")
    if q["papel"] == "comprador":
        lista_comp = [{"codcomprador": q["codcomprador"], "comprador": _nome_comprador(q["codcomprador"])}]
    else:
        lista_comp = ER.compradores_reais()
    cods = {c["codcomprador"] for c in lista_comp}
    ab = [a for a in abertas if a.get("codcomprador") in cods]
    orc_por_cod = {c["codcomprador"]: (_orcamento(c["codcomprador"], abertas=abertas, geral=geral)
                                       if geral is not None else None) for c in lista_comp}
    motivos = {}
    for a in ab:
        if a["status"] == "gestor":
            motivos[a["id"]] = _avaliar(a["codcomprador"], float(a.get("valor_nf") or 0), excluir=a["id"],
                                        abertas=abertas, geral=geral, alcadas=alcadas, padrao=padrao)[0]
    precisa = core.precisa_de_voce(ab, motivos, orc_por_cod, hoje)
    # fechadas que deram problema no ERP (pedido diferente, sem pedido, verba não lançada)
    fech = store.fechadas(hoje - timedelta(days=60), q["codcomprador"] if q["papel"] == "comprador" else None)
    erp = _erp() if fech else None
    if erp is not None:
        precisa = sorted(precisa + _pendencias_conferencia(fech, _conferir(fech, erp, hoje)), key=lambda x: -x["valor"])
    if q["papel"] == "gestor":                                    # dia lotado é decisão de quem vê a casa toda
        ag = _agenda(hoje, erp=erp)
        if ag:
            precisa += core.dias_lotados(ag["agenda"], ER.NOMES_FILIAL, hoje)
    if q["papel"] == "gestor":                                    # cotação cuja liberação espera o aval
        for a in store.apuracoes_aguardando():
            alts = (a.get("resultado") or {}).get("alternativas") or [{}]
            alt = alts[min(a.get("escolhida") or 0, len(alts) - 1)]
            precisa.append({"tipo": "cotacao_aval", "id": None, "cotacao_id": a["cotacao_id"], "valor": alt.get("total") or 0,
                            "titulo": f"Cotação \"{a['titulo']}\" espera o seu aval",
                            "texto": f"{a.get('comprador') or '—'} · " + "; ".join(m.get("texto", "") for m in (a.get("motivos_aval") or []))})
        precisa.sort(key=lambda x: -(x.get("valor") or 0))
    novas = store.ofertas_listar(q["codcomprador"] if q["papel"] == "comprador" else None, so_novas=True)
    if novas:                                                     # lote oferecido pelo fornecedor (fase E)
        precisa += [_pendencia_oferta(o) for o in novas]
        precisa.sort(key=lambda x: -(x.get("valor") or 0))
    precisa = _pendencias_entrega(q) + precisa                    # o caminhão tem hora para chegar: vem antes do valor
    ini, fim, rotulo = core.periodo(request.args.get("periodo", "mes"), hoje)
    negs = store.listar(q["codcomprador"] if q["papel"] == "comprador" else None,
                        desde=min(ini, hoje - timedelta(days=60)))
    compradores = []
    for c in lista_comp:
        cod = c["codcomprador"]
        alc, sem_limite = core.alcada_efetiva(alcadas.get(cod), padrao)
        compradores.append({**c, "orcamento": orc_por_cod.get(cod),
                            "alcada": (alcadas.get(cod) or {}).get("alcada"), "sem_limite": sem_limite,
                            "alcada_efetiva": alc,
                            "n_abertas": sum(1 for a in ab if a.get("codcomprador") == cod),
                            "n_gestor": sum(1 for a in ab if a.get("codcomprador") == cod and a["status"] == "gestor")})
    return jsonify({
        "ok": True, "papel": q["papel"], "modelo_orcamento": ER.modelo_orcamento(), "mes": ER._mes_atual(),
        "orcamento_disponivel": geral is not None,
        "total": _soma_orc(list(orc_por_cod.values())),
        "compradores": compradores, "alcada_padrao": padrao,
        "precisa": precisa,
        "periodo": {"ini": ini.isoformat(), "fim": fim.isoformat(), "rotulo": rotulo},
        "resultado": core.resultado(negs, ini, fim),
    })


def _so_gestor_modelo_comprador(q):
    if q["papel"] != "gestor":
        return _erro("Só o gestor de compras define o orçamento.", 403)
    if ER.modelo_orcamento() != "comprador":
        return _erro("Nesta empresa o orçamento é automático (65% da venda de 30 dias).", 400)
    return None


@bp.route("/api/compradores/<int:codcomprador>/meta", methods=["PUT"])
def api_meta_comprador(codcomprador):
    """Orçamento do comprador no mês (modelo "por comprador"). Grava na MESMA tabela da aba
    Orçamento (`estoque_orcamento`), que é de onde as duas telas leem."""
    q = _quem()
    erro = _so_gestor_modelo_comprador(q)
    if erro:
        return erro
    nome = _nome_comprador(codcomprador)
    valor = max(0.0, round(core._f((request.get_json(silent=True) or {}).get("meta")), 2))
    ES.orcamento_set(ER._mes_atual(), nome, valor)
    store.log(q["id"], "negociacao:meta", {"codcomprador": codcomprador, "comprador": nome,
                                          "mes": ER._mes_atual(), "meta": valor})
    return jsonify({"ok": True})


@bp.route("/api/metas/copiar", methods=["POST"])
def api_copiar_metas():
    """Copia o orçamento do mês passado para quem ainda não tem o deste mês (nunca sobrescreve)."""
    q = _quem()
    erro = _so_gestor_modelo_comprador(q)
    if erro:
        return erro
    mes = ER._mes_atual()
    atuais, anteriores = ES.metas_do_mes(mes), ES.metas_do_mes(EC.mes_anterior(mes))
    copiadas = 0
    for nome, valor in anteriores.items():
        if nome not in atuais and valor > 0:
            ES.orcamento_set(mes, nome, valor)
            copiadas += 1
    store.log(q["id"], "negociacao:metas_copiadas", {"mes": mes, "copiadas": copiadas})
    return jsonify({"ok": True, "copiadas": copiadas})


# ───────────────────────── cotação (fase 3) ─────────────────────────
PRAZO_MAX_COTACAO = 60


def _url_publica(token):
    """Link que vai para o fornecedor. Atrás do Traefik o esquema real vem no X-Forwarded-Proto
    (sem isso o link sairia http:// num domínio https)."""
    proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "https").split(",")[0].strip()
    return f"{proto}://{request.host}/cotacao/{token}"


def _cot_ou_erro(cid, q, mexer=False):
    cot = store.cotacao_obter(cid)
    if not cot or not (q["papel"] in ("gestor", "leitura") or q["codcomprador"] == cot.get("codcomprador")):
        return None, _erro("Cotação não encontrada.", 404)
    if mexer and not (q["papel"] == "gestor" or q["codcomprador"] == cot.get("codcomprador")):
        return None, _erro("Você não pode alterar esta cotação.", 403)
    return cot, None


def _teto_sobra():
    v = store.config("cot_teto_sobra_pct")
    return core.TETO_SOBRA_PCT if v is None else float(v)


@bp.route("/api/cotacoes")
def api_cotacoes():
    q = _quem()
    lista = store.cotacoes_listar(q["codcomprador"] if q["papel"] == "comprador" else None)
    agora = core.agora_brt()
    for c in lista:
        # "vencida" = passou do encerramento e ninguém encerrou à mão (a apuração já pode sair)
        c["vencida"] = c["status"] == "aberta" and not core.cotacao_aceita_resposta(c, {"id": 0}, agora)
    return jsonify({"ok": True, "cotacoes": lista})


def _fornecedores_da_cotacao(entrada, forn_cad, uid):
    """[(cod, nome, mínimo, e-mail)] dos convidados. A ficha comercial do fornecedor (mínimo, e-mail de
    pedidos) pode vir junto — e é gravada. ⚠️ Sem pedido mínimo DEFINIDO (0 vale) a cotação não sai:
    a apuração precisa dele (regra da especificação). → (lista, erro)."""
    pedidos, ordem = {}, []
    for x in entrada or []:
        d = x if isinstance(x, dict) else {"codfornec": x}
        cf = int(core._f(d.get("codfornec")))
        if cf in forn_cad and cf not in pedidos:
            pedidos[cf] = d; ordem.append(cf)
    fichas = store.fornecedor_fichas(ordem)
    out, sem_minimo = [], []
    for cf in ordem:
        d, fi = pedidos[cf], dict(fichas.get(cf) or {})
        novo = {}
        if d.get("pedido_minimo") not in (None, ""):
            try:
                novo["pedido_minimo"] = round(max(0.0, core._num_br(d["pedido_minimo"])), 2)
            except (TypeError, ValueError):
                return None, f"Pedido mínimo inválido para {(forn_cad[cf].get('FORNECEDOR') or '').strip()}."
        if d.get("email_pedidos") not in (None, ""):
            em = str(d["email_pedidos"]).strip().lower()[:200]
            if "@" not in em or " " in em:
                return None, f"E-mail de pedidos inválido para {(forn_cad[cf].get('FORNECEDOR') or '').strip()}."
            novo["email_pedidos"] = em
        if novo:
            store.fornecedor_ficha_salvar(cf, novo, uid)
            fi.update(novo)
        nome = (forn_cad[cf].get("FORNECEDOR") or "").strip()
        if fi.get("pedido_minimo") is None:
            sem_minimo.append(nome)
        out.append((cf, nome, fi.get("pedido_minimo"), fi.get("email_pedidos")))
    if sem_minimo:
        return None, ("Defina o pedido mínimo (0 se não houver) antes de publicar: " + ", ".join(sem_minimo) + ".")
    return out, None


@bp.route("/api/fornecedores/fichas")
def api_fichas():
    """Ficha comercial dos fornecedores (para a tela de abrir cotação preencher o mínimo)."""
    _quem()
    cods = [int(core._f(x)) for x in (request.args.get("cods") or "").split(",") if core._f(x) > 0][:200]
    return jsonify({"ok": True, "fichas": {str(k): v for k, v in store.fornecedor_fichas(cods).items()}})


@bp.route("/api/fornecedores/<int:cod>/ficha", methods=["PUT"])
def api_ficha_salvar(cod):
    q = _quem()
    if q["papel"] == "leitura":
        return _erro("Seu acesso é de leitura.", 403)
    if cod not in ER._cadastro_fornecedores():
        return _erro("Fornecedor não encontrado.", 404)
    b = request.get_json(silent=True) or {}
    dados = {}
    try:
        if "pedido_minimo" in b:
            dados["pedido_minimo"] = None if b["pedido_minimo"] in (None, "") else round(max(0.0, core._num_br(b["pedido_minimo"])), 2)
        if "frete_padrao" in b:
            dados["frete_padrao"] = None if b["frete_padrao"] in (None, "") else round(max(0.0, core._num_br(b["frete_padrao"])), 2)
    except (TypeError, ValueError):
        return _erro("Valor inválido.")
    if "email_pedidos" in b:
        em = str(b.get("email_pedidos") or "").strip().lower()[:200]
        if em and ("@" not in em or " " in em):
            return _erro("E-mail inválido.")
        dados["email_pedidos"] = em or None
    for k in ("condicao_pgto",):
        if k in b:
            dados[k] = str(b.get(k) or "").strip()[:120] or None
    if "sem_frete" in b:
        dados["sem_frete"] = bool(b.get("sem_frete"))
    if not dados:
        return _erro("Nada para salvar.")
    store.fornecedor_ficha_salvar(cod, dados, q["id"])
    return jsonify({"ok": True, "ficha": store.fornecedor_fichas([cod]).get(cod)})


@bp.route("/api/cotacoes", methods=["POST"])
def api_cotacao_criar():
    q = _quem()
    if q["papel"] == "leitura":
        return _erro("Seu acesso é de leitura.", 403)
    body = request.get_json(silent=True) or {}
    titulo = (body.get("titulo") or "").strip()[:120]
    if not titulo:
        return _erro("Dê um nome à cotação (ex.: Mercearia da semana).")
    agora = core.agora_brt()
    encerra = core.encerramento(body.get("encerra_em")) if body.get("encerra_em") else None
    if encerra is None and body.get("prazo"):            # formato antigo: só a data (vale o dia inteiro)
        pz = core._dia(body.get("prazo"))
        encerra = datetime(pz.year, pz.month, pz.day, 23, 59, tzinfo=core.BRT) if pz else None
    if not encerra or encerra <= agora:
        return _erro("Escolha a data e a hora de encerramento (no futuro).")
    if encerra > agora + timedelta(days=PRAZO_MAX_COTACAO):
        return _erro(f"O encerramento vai até {PRAZO_MAX_COTACAO} dias: link público não fica aberto para sempre.")
    prazo = encerra.date()
    codfilial = str(body.get("codfilial") or "").strip() or None
    if codfilial and codfilial not in _todas_filiais():
        return _erro("Filial de entrega inválida.")
    prazo_max = body.get("prazo_max_dias")
    try:
        prazo_max = None if prazo_max in (None, "") else int(core._num_br(prazo_max))
    except (TypeError, ValueError):
        return _erro("Prazo máximo de entrega inválido.")
    if prazo_max is not None and not (0 <= prazo_max <= 365):
        return _erro("Prazo máximo de entrega inválido.")
    cad = ER._cadastro_produtos()
    pedidos = {}
    for it in body.get("itens") or []:
        cod, qt = int(core._f(it.get("codprod"))), core._f(it.get("qt_un"))
        if cod in cad and qt > 0:
            pedidos[cod] = qt
    if not pedidos:
        return _erro("Inclua ao menos um produto com quantidade.")
    forn_cad = ER._cadastro_fornecedores()
    forns, erro = _fornecedores_da_cotacao(body.get("fornecedores"), forn_cad, q["id"])
    if erro:
        return _erro(erro)
    if not forns:
        return _erro("Escolha ao menos um fornecedor.")
    # referência de cada item (último custo e preço de venda) — a mesma ficha do Compras
    ficha = {}
    try:
        produtos, _p, _f = ER._build_produtos()
        ficha = {p["codprod"]: p for p in produtos if p["codprod"] in pedidos}
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] ficha dos itens indisponível ({e}).")
    itens = []
    for cod, qt in pedidos.items():
        p, c = ficha.get(cod, {}), cad[cod]
        fx = p.get("caixa") or EC._n(c.get("QTUNITCX")) or None
        itens.append({"codprod": cod, "descricao": (c.get("DESCRICAO") or "").strip(), "qt_un": qt,
                      "qtunitcx": fx if fx and fx > 1 else None,
                      "custo_ref": p.get("custo_ult_ent") or p.get("custo_unit"), "preco_venda": p.get("preco_venda")})
    cod = q["codcomprador"] if q["papel"] == "comprador" else (body.get("codcomprador") or None)
    dados = {"titulo": titulo, "codcomprador": cod, "comprador": _nome_comprador(cod) if cod else q["nome"],
             "unidade": (body.get("unidade") or ER.UNIDADE_PADRAO)[:30], "prazo": prazo,
             "obs": (body.get("obs") or "").strip()[:500] or None,
             "encerra_em": encerra, "codfilial": codfilial, "prazo_max_dias": prazo_max}
    cid, tokens = store.cotacao_criar(dados, itens, forns, q["id"])
    store.log(q["id"], "negociacao:cotacao_criada", {"cotacao": cid, "fornecedores": len(forns), "itens": len(itens)})
    return jsonify({"ok": True, "id": cid, "encerra_em": encerra.isoformat(),
                    "links": [{"codfornec": f[0], "fornecedor": f[1], "url": _url_publica(tokens[f[0]])} for f in forns]})


@bp.route("/api/cotacoes/<int:cid>")
def api_cotacao(cid):
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q)
    if erro:
        return erro
    agora = core.agora_brt()
    aceita = core.cotacao_aceita_resposta(cot, {"id": 0}, agora)
    apu = store.apuracao_obter(cid)
    if not apu and not aceita and cot["status"] in ("aberta", "encerrada"):
        # encerrou (pela hora ou à mão): ao abrir, a apuração já sai — o comprador não precisa pedir
        store.apuracao_salvar(cid, _apurar(cot), q["id"])
        apu = store.apuracao_obter(cid)
        cot = store.cotacao_obter(cid)
    return jsonify({"ok": True, "apuracao": _apuracao_para_tela(apu, cot, q),
                    "pedidos": _pedidos_para_tela(cid, cot, apu) if apu and apu["status"] == "liberada" else [],
                    "cotacao": {**{k: v for k, v in cot.items() if k not in ("itens", "fornecedores", "precos")},
                                            "filial_nome": _nome_filial(cot["codfilial"]) if cot.get("codfilial") else None},
                    "fornecedores": cot["fornecedores"], "teto_sobra_pct": _teto_sobra(),
                    "comparativo": core.comparativo(cot["itens"], cot["fornecedores"], cot["precos"], _teto_sobra(),
                                                    cot.get("prazo_max_dias"), agora.date()),
                    "aberta": core.cotacao_aceita_resposta(cot, {"id": 0}, agora),
                    "portal": _contatos_por_fornecedor([f["codfornec"] for f in cot["fornecedores"]]),
                    "pode_mexer": q["papel"] == "gestor" or q["codcomprador"] == cot.get("codcomprador")})


@bp.route("/api/cotacoes/<int:cid>/fornecedores", methods=["POST"])
def api_cotacao_add_forn(cid):
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q, mexer=True)
    if erro:
        return erro
    b = request.get_json(silent=True) or {}
    forns, erro = _fornecedores_da_cotacao([b], ER._cadastro_fornecedores(), q["id"])
    if erro:
        return _erro(erro)
    if not forns:
        return _erro("Fornecedor não encontrado.")
    cf, nome, minimo, email = forns[0]
    token = store.cotacao_add_fornecedor(cid, cf, nome, minimo, email)
    if not token:
        return _erro("Este fornecedor já está na cotação.")
    return jsonify({"ok": True, "url": _url_publica(token)})


@bp.route("/api/cotacoes/<int:cid>/fornecedores/<int:fid>/link", methods=["POST"])
def api_cotacao_link(cid, fid):
    """Link NOVO (o código antigo deixa de valer). É a única forma de ver um link de novo: o banco
    guarda só o hash."""
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q, mexer=True)
    if erro:
        return erro
    token = store.cotacao_link_novo(cid, fid)
    if not token:
        return _erro("Fornecedor não está nesta cotação.", 404)
    store.log(q["id"], "negociacao:cotacao_link", {"cotacao": cid, "forn": fid})
    return jsonify({"ok": True, "url": _url_publica(token)})


@bp.route("/api/cotacoes/<int:cid>/fornecedores/<int:fid>/revogar", methods=["POST"])
def api_cotacao_revogar(cid, fid):
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q, mexer=True)
    if erro:
        return erro
    if not store.cotacao_revogar(cid, fid):
        return _erro("Fornecedor não está nesta cotação.", 404)
    store.log(q["id"], "negociacao:cotacao_revogada", {"cotacao": cid, "forn": fid})
    return jsonify({"ok": True})


# ───────────────────────── Portal do Fornecedor (fase A): quem entra ─────────────────────────
def _portal_store():
    from portal import store as PS
    return PS if PS.garantir() else None


def _contatos_por_fornecedor(cods):
    """{codfornec: nº de contatos ATIVOS no portal} — para a tela da cotação."""
    PS = _portal_store()
    if not PS or not cods:
        return {}
    out = {}
    for ct in PS.contatos_listar(cods):
        if ct["ativo"]:
            for f in ct["fornecedores"]:
                out[str(f["codfornec"])] = out.get(str(f["codfornec"]), 0) + 1
    return out


def _encerra_txt(cot):
    """"21/12/2026 às 17:00" (hora de Brasília); cotação antiga só com data → "21/12/2026"."""
    enc = cot.get("encerra_em")
    if enc:
        d = (datetime.fromisoformat(enc) if isinstance(enc, str) else enc).astimezone(core.BRT)
        return d.strftime("%d/%m/%Y às %H:%M")
    p = core._dia(cot.get("prazo"))
    return p.strftime("%d/%m/%Y") if p else ""


@bp.route("/api/portal/contatos")
def api_portal_contatos():
    _quem()
    PS = _portal_store()
    if not PS:
        return _erro("Portal indisponível agora.", 503)
    return jsonify({"ok": True, "contatos": PS.contatos_listar()})


def _contato_do_corpo(b):
    """Valida o corpo do cadastro → (dados, fornecedores, erro)."""
    email = str(b.get("email") or "").strip().lower()[:200]
    if not email or "@" not in email or " " in email or "." not in email.split("@")[-1]:
        return None, None, "E-mail inválido."
    cad = ER._cadastro_fornecedores()
    forns = []
    for x in b.get("fornecedores") or []:
        cod = int(core._f(x.get("codfornec") if isinstance(x, dict) else x) or 0)
        if cod not in cad:
            return None, None, f"Fornecedor {cod} não encontrado no cadastro."
        forns.append({"codfornec": cod, "fornecedor": (cad[cod].get("FORNECEDOR") or "").strip()})
    if not forns:
        return None, None, "Escolha ao menos um fornecedor que este contato atende."
    dados = {"email": email, "nome": (str(b.get("nome") or "").strip()[:120] or None),
             "telefone": (str(b.get("telefone") or "").strip()[:40] or None), "ativo": b.get("ativo", True) is not False}
    return dados, forns, None


@bp.route("/api/portal/contatos", methods=["POST"])
@bp.route("/api/portal/contatos/<int:ctid>", methods=["PUT"])
def api_portal_contato_salvar(ctid=None):
    q = _quem()
    if q["papel"] == "leitura":
        return _erro("Seu acesso é de leitura.", 403)
    PS = _portal_store()
    if not PS:
        return _erro("Portal indisponível agora.", 503)
    dados, forns, erro = _contato_do_corpo(request.get_json(silent=True) or {})
    if erro:
        return _erro(erro)
    try:
        novo = PS.contato_salvar(dados, forns, q["nome"], ctid)
    except ValueError as e:
        return _erro(str(e))
    if not novo:
        return _erro("Contato não encontrado.", 404)
    store.log(q["id"], "negociacao:portal_contato", {"contato": novo, "ativo": dados["ativo"], "fornecedores": len(forns)})
    return jsonify({"ok": True, "id": novo})


@bp.route("/api/cotacoes/<int:cid>/avisar-portal", methods=["POST"])
def api_cotacao_avisar_portal(cid):
    """Avisa por e-mail os contatos do portal dos fornecedores convidados (que ainda podem responder).
    O e-mail NÃO leva acesso: leva o endereço do portal com o e-mail preenchido — entrar continua
    sendo pelo link de 15 minutos."""
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q, mexer=True)
    if erro:
        return erro
    agora = core.agora_brt()
    if not core.cotacao_aceita_resposta(cot, {"id": 0}, agora):
        return _erro("A cotação já encerrou.", 409)
    PS = _portal_store()
    if not PS:
        return _erro("Portal indisponível agora.", 503)
    import envio_email
    from urllib.parse import quote
    abertos = {f["codfornec"]: f for f in cot["fornecedores"] if core.cotacao_aceita_resposta(cot, f, agora)}
    contatos = [ct for ct in PS.contatos_listar(list(abertos)) if ct["ativo"]]
    proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "https").split(",")[0].strip()
    base = f"{proto}://{request.host}/fornecedor/"
    from html import escape
    emp = escape(os.getenv("EMPRESA_RAZAO", "").strip() or "Comprador")
    titulo = escape(cot["titulo"] or "")
    enc = _encerra_txt(cot)
    enviados, falhas = 0, []
    for ct in contatos:
        url = base + "?email=" + quote(ct["email"])
        html = (f"<p>Olá{', ' + escape(ct['nome'].split()[0].title()) if ct.get('nome') else ''},</p>"
                f"<p>A <b>{emp}</b> abriu a cotação <b>{titulo}</b> ({len(cot['itens'])} produtos) e espera a sua proposta "
                f"até <b>{enc}</b>.</p>"
                f'<p><a href="{url}" style="display:inline-block;background:#1f6feb;color:#fff;padding:12px 22px;'
                f'border-radius:8px;text-decoration:none;font-weight:bold">Abrir o portal</a></p>'
                "<p style=\"color:#666\">Para entrar, o portal manda um link para este e-mail.</p>")
        ok, info = envio_email.enviar(ct["email"], f"Nova cotação: {cot['titulo']} — {os.getenv('EMPRESA_RAZAO', '').strip() or 'Comprador'}", html)
        if ok:
            enviados += 1
        else:
            falhas.append(info)
    com = {f["codfornec"] for ct in contatos for f in ct["fornecedores"]}
    sem = [abertos[c]["fornecedor"] for c in abertos if c not in com]
    store.log(q["id"], "negociacao:cotacao_aviso_portal", {"cotacao": cid, "enviados": enviados, "falhas": len(falhas)})
    return jsonify({"ok": True, "enviados": enviados, "falhas": len(falhas), "motivo": falhas[0] if falhas else None,
                    "sem_contato": sem})


# ───────────────────────── Oportunidades (fase E): o lote oferecido pelo fornecedor ─────────────────────────
def _pendencia_oferta(o):
    v = core._dia(o["validade"])
    return {"tipo": "oferta", "id": None, "oferta_id": o["id"], "valor": oportunidade.totais(o)["total"],
            "titulo": f"{o['fornecedor']} ofereceu um lote",
            "texto": f"{_nome_comprador(o.get('codcomprador')) or 'sem comprador'} · {o['descricao']} · vale até {v.strftime('%d/%m')}"}


def _unidade_da_filial(filial):
    """Unidade do Compras que melhor representa a filial da oferta: a que só tem ela; senão, a menor
    que a contém (a tela diz qual foi usada)."""
    cand = [(len(u.get("estoque") or []), uid) for uid, u in ER.UNIDADES.items()
            if str(filial) in [str(f) for f in u.get("estoque") or []]]
    return min(cand)[1] if cand else ER.UNIDADE_PADRAO


def _ficha_da_oferta(of):
    """(produto, parâmetros, unidade) com os dados de AGORA do Gestão de Estoque, na unidade da filial da
    oferta — não na que está selecionada na tela."""
    uid = _unidade_da_filial(of["codfilial"])
    if not of.get("codprod"):
        return None, {}, uid
    with current_app.test_request_context(f"/estoque/api/oferta?unidade={uid}&venda_periodo=90d"):
        produtos, params, _f = ER._build_produtos()
    return next((p for p in produtos if p["codprod"] == of["codprod"]), None), params, uid


def _analisar_oferta(of):
    p, params, uid = _ficha_da_oferta(of)
    a = oportunidade.analisar(of, p, core._f(params.get("cobertura_total")) or None, core.agora_brt().date())
    a["unidade"], a["unidade_nome"] = uid, (ER.UNIDADES.get(uid) or {}).get("nome") or uid
    return a, p


def _oferta_para_tela(o, hoje):
    sit = oportunidade.situacao(o, hoje)
    return {**{k: v for k, v in o.items() if k != "analise"}, **{k: round(v, 4) for k, v in oportunidade.totais(o).items()},
            "situacao": sit, "situacao_rotulo": oportunidade.STATUS.get(sit, sit), "filial_nome": _nome_filial(o["codfilial"]),
            "comprador": _nome_comprador(o.get("codcomprador"))}


def _oferta_ou_erro(oid, q, mexer=False):
    o = store.oferta_obter(oid)
    dono = q["papel"] == "comprador" and o and q["codcomprador"] == o.get("codcomprador")
    if not o or not (q["papel"] in ("gestor", "leitura") or dono):
        return None, _erro("Oferta não encontrada.", 404)
    if mexer:
        if not (q["papel"] == "gestor" or dono):
            return None, _erro("Seu acesso é de leitura.", 403)
        if o["status"] != "nova":
            return None, _erro("Esta oferta já foi respondida.", 409)
    return o, None


@bp.route("/api/oportunidades")
def api_ofertas():
    q = _quem()
    hoje = core.agora_brt().date()
    L = store.ofertas_listar(q["codcomprador"] if q["papel"] == "comprador" else None)
    return jsonify({"ok": True, "ofertas": [_oferta_para_tela(o, hoje) for o in L]})


@bp.route("/api/oportunidades/<int:oid>")
def api_oferta(oid):
    """A oferta com a análise de AGORA; a já aceita/recusada mostra a análise do dia da decisão."""
    q = _quem()
    o, erro = _oferta_ou_erro(oid, q)
    if erro:
        return erro
    hoje = core.agora_brt().date()
    nova = o["status"] == "nova"
    analise = _analisar_oferta(o)[0] if nova else o.get("analise")
    pode = nova and q["papel"] != "leitura"
    return jsonify({"ok": True, "oferta": _oferta_para_tela(o, hoje), "analise": analise,
                    "pode_decidir": pode, "pode_aceitar": pode and bool(o.get("codprod")) and not oportunidade.vencida(o, hoje)})


@bp.route("/api/oportunidades/<int:oid>/produto", methods=["PUT"])
def api_oferta_produto(oid):
    """O comprador liga a oferta descrita em texto ao produto do cadastro (aí sai a análise)."""
    q = _quem()
    o, erro = _oferta_ou_erro(oid, q, mexer=True)
    if erro:
        return erro
    cod = int(core._f((request.get_json(silent=True) or {}).get("codprod")))
    cad = ER._cadastro_produtos().get(cod)
    if not cad:
        return _erro("Produto não encontrado.")
    store.oferta_ligar_produto(oid, cod, (cad.get("DESCRICAO") or "").strip() or f"PRODUTO {cod}")
    return jsonify({"ok": True})


@bp.route("/api/oportunidades/<int:oid>/recusar", methods=["POST"])
def api_oferta_recusar(oid):
    q = _quem()
    o, erro = _oferta_ou_erro(oid, q, mexer=True)
    if erro:
        return erro
    motivo = str((request.get_json(silent=True) or {}).get("motivo") or "").strip()[:300]
    if len(motivo) < 3:
        return _erro("Escreva o motivo da recusa (fica só aqui dentro).")
    try:
        analise = _analisar_oferta(o)[0]
    except Exception as e:                                         # noqa: BLE001 — recusar não depende do ERP
        print(f"[negociacao] análise da oferta {oid} indisponível ({e}).")
        analise = None
    if not store.oferta_decidir(oid, "recusada", q, motivo, analise):
        return _erro("Esta oferta já foi respondida.", 409)
    store.log(q["id"], "negociacao:oferta_recusada", {"oferta": oid})
    return jsonify({"ok": True})


@bp.route("/api/oportunidades/<int:oid>/aceitar", methods=["POST"])
def api_oferta_aceitar(oid):
    """Aceitar = virar NEGOCIAÇÃO do tipo Oportunidade, já preenchida, pela mesma regra de aval. A
    análise é refeita aqui: se apareceu alerta que a tela não mostrou (`vistos`), devolve 409 para o
    comprador olhar de novo. O custo gravado é o da MERCADORIA (é o que vai na planilha do ERP); o
    frete vai escrito na observação e na conversa."""
    q = _quem()
    o, erro = _oferta_ou_erro(oid, q, mexer=True)
    if erro:
        return erro
    hoje = core.agora_brt().date()
    if oportunidade.vencida(o, hoje):
        return _erro("A oferta venceu e não pode mais ser aceita.", 409)
    if not o.get("codprod"):
        return _erro("Ligue a oferta a um produto do cadastro antes de aceitar.")
    body = request.get_json(silent=True) or {}
    forn = ER._cadastro_fornecedores().get(o["codfornec"])
    if not forn:
        return _erro("Fornecedor não encontrado no cadastro.")
    a, p = _analisar_oferta(o)
    novos = oportunidade.mudou(body.get("vistos"), a["sinais"])
    if novos:
        return jsonify({"ok": False, "mudou": True, "error": "Os dados mudaram desde que você abriu: "
                        + " ".join(x["texto"] for x in novos)}), 409
    p = p or {}
    frete = "sem frete" if o.get("sem_frete") else f"frete de R$ {core._br(o.get('frete'), 2)} por fora do custo"
    dados = _dados({"codcomprador": body.get("codcomprador") or o.get("codcomprador"), "tipo": "oportunidade",
                    "unidade": a["unidade"], "filial_entrega": o["codfilial"], "prazo_resposta": o["validade"],
                    "entrega_prevista": (hoje + timedelta(days=int(o.get("prazo_dias") or 0))).isoformat(),
                    "obs": " · ".join(x for x in (f"Oferta nº {oid} do portal", frete, o.get("condicao_pgto"),
                                                  f"entrega em {o['prazo_dias']} dias" if o.get("prazo_dias") is not None else None,
                                                  o.get("obs")) if x)}, q, forn, o["codfornec"])
    if not dados["codcomprador"]:
        return _erro("Fornecedor sem comprador no cadastro do ERP: defina o comprador dele antes de aceitar.")
    itens = core.limpar_itens([{"codprod": o["codprod"], "descricao": o["descricao"], "qt_un": a["qt_un"], "custo_un": a["preco_un"],
                                "custo_ref": p.get("custo_ult_ent") or p.get("custo_unit"), "preco_venda": p.get("preco_venda"),
                                "qtunitcx": p.get("caixa") or p.get("qtunitcx"), "perc_ipi": p.get("perc_ipi"), "perc_st": p.get("perc_st")}])
    val = core.valores(itens)
    motivos, _orc, _alc = _avaliar(dados["codcomprador"], val["nf"])
    status = core.status_ao_salvar("conversa", motivos, val["nf"], None)
    if not store.oferta_decidir(oid, "aceita", q, None, a):         # reserva a oferta ANTES de criar: nunca duas
        return _erro("Esta oferta já foi respondida.", 409)
    try:
        cob = f" Cobertura: {a['cobertura_atual']} para {a['cobertura_com']} dias." if a.get("cobertura_com") is not None else ""
        neg_id = store.criar(dados, itens, val, status, q,
                             f"Oferta nº {oid} do fornecedor aceita para negociar ({frete}).{cob}"
                             + (f" Vai para o gestor: {_texto_motivos(motivos)}." if motivos else ""))
    except Exception:
        store.oferta_reabrir(oid)                                   # não virou negociação: volta para a fila
        raise
    store.oferta_ligar_negociacao(oid, neg_id)
    store.log(q["id"], "negociacao:oferta_aceita", {"oferta": oid, "negociacao": neg_id})
    return jsonify({"ok": True, "negociacao_id": neg_id, "status": status})


@bp.route("/api/cotacoes/<int:cid>/fornecedores/<int:fid>/precos", methods=["POST"])
def api_cotacao_precos_manual(cid, fid):
    """O comprador digita o preço que recebeu por fora (WhatsApp, telefone)."""
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q, mexer=True)
    if erro:
        return erro
    if not any(f["id"] == fid for f in cot["fornecedores"]):
        return _erro("Fornecedor não está nesta cotação.", 404)
    body = request.get_json(silent=True) or {}
    try:
        itens, cab = core.validar_proposta(body, [it["id"] for it in cot["itens"]], core.agora_brt().date())
    except ValueError as e:
        return _erro(str(e))
    store.cotacao_salvar_proposta(fid, itens, cab, origem="comprador")
    return jsonify({"ok": True})


# ───────────────────────── apuração (fase C) ─────────────────────────
def _apurar(cot):
    from . import apuracao
    enc = core._dia(cot.get("encerra_em")) or core._dia(cot.get("prazo")) or core.agora_brt().date()
    return apuracao.apurar(cot["itens"], cot["fornecedores"], cot["precos"], _teto_sobra(), cot.get("prazo_max_dias"),
                           max(enc, core.agora_brt().date()))


def _alternativa(apu):
    alts = (apu.get("resultado") or {}).get("alternativas") or [{}]
    return alts[min(apu.get("escolhida") or 0, len(alts) - 1)]


def _apuracao_para_tela(apu, cot, q):
    if not apu:
        return None
    alt = _alternativa(apu)
    dono = q["papel"] == "gestor" or q["codcomprador"] == cot.get("codcomprador")
    motivos = []
    if apu["status"] == "apurada" and alt.get("total"):
        motivos = _avaliar(cot.get("codcomprador"), float(alt["total"]))[0] if cot.get("codcomprador") else []
    return {**apu, "pode_mexer": dono and apu["status"] != "liberada",
            "pode_liberar": (apu["status"] == "apurada" and dono) or (apu["status"] == "aguardando_gestor" and q["papel"] == "gestor"),
            "vai_ao_gestor": bool(motivos) and q["papel"] != "gestor", "motivos": motivos}


@bp.route("/api/cotacoes/<int:cid>/apurar", methods=["POST"])
def api_cotacao_apurar(cid):
    """Apura (ou refaz, antes de liberar). Com a cotação ainda aberta, só com `encerrar: true`:
    encerrar antes da hora corta quem ainda ia responder, e isso tem de ser uma decisão explícita."""
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q, mexer=True)
    if erro:
        return erro
    apu = store.apuracao_obter(cid)
    if apu and apu["status"] == "liberada":
        return _erro("Os pedidos desta cotação já foram liberados.", 409)
    if core.cotacao_aceita_resposta(cot, {"id": 0}, core.agora_brt()):
        if not (request.get_json(silent=True) or {}).get("encerrar"):
            return _erro("A cotação ainda está aberta. Encerre antes de apurar.", 409)
        store.cotacao_encerrar(cid)
        cot = store.cotacao_obter(cid)
    res = _apurar(cot)
    store.apuracao_salvar(cid, res, q["id"])
    store.log(q["id"], "negociacao:cotacao_apurada", {"cotacao": cid, "metodo": res["metodo"],
                                                      "atendidos": res["alternativas"][0]["atendidos"]})
    return jsonify({"ok": True, "apuracao": _apuracao_para_tela(store.apuracao_obter(cid), cot, q)})


@bp.route("/api/cotacoes/<int:cid>/escolher", methods=["POST"])
def api_cotacao_escolher(cid):
    """Empate: o comprador escolhe entre as combinações com a mesma cobertura e o mesmo custo."""
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q, mexer=True)
    if erro:
        return erro
    apu = store.apuracao_obter(cid)
    n = len((apu or {}).get("resultado", {}).get("alternativas") or [])
    idx = int(core._f((request.get_json(silent=True) or {}).get("alternativa")))
    if not apu or not (0 <= idx < n):
        return _erro("Opção inválida.")
    if not store.apuracao_escolher(cid, idx):
        return _erro("Os pedidos desta cotação já foram liberados.", 409)
    return jsonify({"ok": True})


@bp.route("/api/cotacoes/<int:cid>/liberar", methods=["POST"])
def api_cotacao_liberar(cid):
    """Libera os pedidos da apuração. Passa pela MESMA regra de aval da Negociação: acima da alçada ou
    do orçamento do comprador, vai ao gestor (que libera pelo painel). Sem isto, a cotação viraria um
    atalho para passar por cima do aval."""
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q)
    if erro:
        return erro
    apu = store.apuracao_obter(cid)
    if not apu:
        return _erro("Apure a cotação antes de liberar.", 409)
    if apu["status"] == "liberada":
        return _erro("Os pedidos desta cotação já foram liberados.", 409)
    alt = _alternativa(apu)
    if not alt.get("fornecedores"):
        return _erro("Nenhum item atendido: não há pedido para liberar.", 409)
    dono = q["codcomprador"] == cot.get("codcomprador")
    if q["papel"] != "gestor" and not dono:
        return _erro("Você não pode liberar esta cotação.", 403)
    if q["papel"] != "gestor":
        motivos = _avaliar(cot.get("codcomprador"), float(alt["total"]))[0] if cot.get("codcomprador") else []
        if motivos:
            store.apuracao_status(cid, "aguardando_gestor", motivos, q["id"], q["nome"])
            return jsonify({"ok": True, "status": "aguardando_gestor", "motivos": motivos})
    store.apuracao_status(cid, "liberada", None, q["id"], q["nome"])
    envio = _gerar_e_enviar(cid, cot, store.apuracao_obter(cid))
    return jsonify({"ok": True, "status": "liberada", **envio})


# ───────────────────────── pedidos da cotação (fase D) ─────────────────────────
def _entrega(cot):
    """Filial e endereço de entrega (vão no pedido). Endereço por filial em `neg_config.enderecos`;
    sem ele, o da empresa (EMPRESA_*)."""
    emp = ER.MULTPEL_EMPRESA
    f = cot.get("codfilial")
    end = (store.config("enderecos") or {}).get(str(f)) if f else None
    if not end:
        end = ", ".join(x for x in (emp.get("endereco"), emp.get("bairro"), ("CEP " + emp["cep"]) if emp.get("cep") else None) if x)
    return {"nome": _nome_filial(f) if f else emp.get("razao"), "endereco": end}


def _email_do_fornecedor(cot, codfornec):
    f = next((x for x in cot["fornecedores"] if x["codfornec"] == codfornec), {})
    return f.get("email_pedidos")


def _enviar_pedido(cot, pe):
    from . import pedidos as P
    pdf = P.pdf(pe, pe["itens"], cot, ER.MULTPEL_EMPRESA, _entrega(cot))
    from html import escape
    emp = ER.MULTPEL_EMPRESA.get("razao") or "Comprador"
    html = (f"<p>Olá,</p><p>Segue o <b>pedido de compra nº {escape(pe['n_pedido'])}</b> da {escape(emp)}, resultado da cotação "
            f"nº {cot['id']} ({escape(cot.get('titulo') or '')}).</p><p>Total: <b>{P._brl(pe['valor_nf'])}</b>"
            f"{' · entrega em ' + escape(_entrega(cot)['nome']) if cot.get('codfilial') else ''}.</p>"
            "<p>O PDF está em anexo. Qualquer divergência, fale com o comprador antes de faturar.</p>")
    ok, info = P.enviar_email(_email_do_fornecedor(cot, pe["codfornec"]), f"Pedido de compra nº {pe['n_pedido']} — {emp}",
                              html, [(f"pedido_{pe['n_pedido']}.pdf", pdf)])
    store.pedido_email_registrar(pe["id"], ok, info)
    return ok, info


def _gerar_e_enviar(cid, cot, apu):
    """Um pedido por fornecedor (uma vez só) e o e-mail de cada um que ainda não saiu."""
    from . import pedidos as P
    store.gerar_pedidos(cid, P.montar(cot, _alternativa(apu)))
    res = []
    for pe in store.pedidos_da_cotacao(cid):
        if pe.get("email_status") != "enviado":
            ok, info = _enviar_pedido(cot, pe)
            res.append({"pedido": pe["n_pedido"], "enviado": ok, "info": info})
    return {"emails": res}


def _pedidos_para_tela(cid, cot, apu):
    peds = store.pedidos_da_cotacao(cid)
    erp = _erp() if any(not pe.get("numped_winthor") for pe in peds) else None
    out = []
    for pe in peds:
        no_erp = None
        if pe.get("numped_winthor"):
            no_erp = {"numped": int(core._f(pe["numped_winthor"])), "estado": "confirmado"}
        elif erp is not None:
            neg = {"codfornec": pe.get("codfornec"), "fechado_em": apu.get("liberado_em") or apu.get("apurado_em"),
                   "itens": [{"codprod": int(core._f(i["codprod"]))} for i in pe["itens"]]}
            casado = core.casar_pedido(neg, erp["cab"], erp["itens"], {"confirmado": None, "recusados": set()})
            if casado:
                no_erp = {"numped": casado["numped"], "estado": "provavel"}
        out.append({k: pe.get(k) for k in ("id", "n_pedido", "fornecedor", "codfornec", "valor", "valor_nf", "forma_pgto",
                                           "prazo_dias", "email_status", "email_enviado_em", "email_info", "email_tentativas")}
                   | {"email_para": _email_do_fornecedor(cot, pe["codfornec"]), "n_itens": len(pe["itens"]), "no_erp": no_erp})
    return out


def _pedido_da_cotacao(cid, pid, q, mexer=False):
    cot, erro = _cot_ou_erro(cid, q, mexer=mexer)
    if erro:
        return None, None, erro
    pe = next((x for x in store.pedidos_da_cotacao(cid) if x["id"] == pid), None)
    if not pe:
        return None, None, _erro("Pedido não encontrado.", 404)
    return cot, pe, None


@bp.route("/api/cotacoes/<int:cid>/pedidos/<int:pid>.pdf")
def api_cotacao_pedido_pdf(cid, pid):
    from flask import Response
    from . import pedidos as P
    cot, pe, erro = _pedido_da_cotacao(cid, pid, _quem())
    if erro:
        return erro
    return Response(P.pdf(pe, pe["itens"], cot, ER.MULTPEL_EMPRESA, _entrega(cot)), mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="pedido_{pe["n_pedido"]}.pdf"'})


@bp.route("/api/cotacoes/<int:cid>/pedidos/<int:pid>/reenviar", methods=["POST"])
def api_cotacao_pedido_reenviar(cid, pid):
    """Reenvia o MESMO pedido (mesmo número) — nunca cria outro."""
    cot, pe, erro = _pedido_da_cotacao(cid, pid, _quem(), mexer=True)
    if erro:
        return erro
    ok, info = _enviar_pedido(cot, pe)
    if not ok:
        return _erro(f"Não foi possível enviar: {info}.", 502)
    return jsonify({"ok": True})


@bp.route("/api/cotacoes/<int:cid>/pedidos/<int:pid>/erp", methods=["POST"])
def api_cotacao_pedido_erp(cid, pid):
    """"É este": liga o pedido da cotação ao pedido que apareceu no ERP (sai dos pendentes do Orçamento)."""
    cot, pe, erro = _pedido_da_cotacao(cid, pid, _quem(), mexer=True)
    if erro:
        return erro
    numped = int(core._f((request.get_json(silent=True) or {}).get("numped")))
    if numped <= 0:
        return _erro("Número do pedido do ERP inválido.")
    store.pedido_vincular_erp(pid, numped)
    store.log(_quem()["id"], "negociacao:cotacao_pedido_erp", {"cotacao": cid, "pedido": pid, "numped": numped})
    return jsonify({"ok": True})


@bp.route("/api/cotacoes/<int:cid>/encerrar", methods=["POST"])
def api_cotacao_encerrar(cid):
    q = _quem()
    cot, erro = _cot_ou_erro(cid, q, mexer=True)
    if erro:
        return erro
    store.cotacao_encerrar(cid)
    return jsonify({"ok": True})


# ───────────────────────── conferência com o ERP (fase 4) ─────────────────────────
def _erp():
    """Pedidos (180 dias) e verbas do ERP — as MESMAS funções, com cache, das abas Orçamento e
    Verbas. `None` se o ERP/BI estiver fora: aí a tela diz "conferência indisponível" em vez de
    marcar tudo como "sem pedido" (falso alarme)."""
    try:
        pdata = ER._pedidos_data(ER._filiais_estoque(), ER._hoje())
        itens = {}
        for i in pdata.get("itens") or []:
            itens.setdefault(int(core._f(i.get("NUMPED"))), []).append(i)
        verbas = ER._verbas_raw(ER._hoje()).get("verbas") or []
        return {"cab": pdata.get("cab") or [], "itens": itens, "verbas": verbas}
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] ERP indisponível para a conferência ({e}).")
        return None


def _conferir(negs, erp, hoje):
    """{neg_id: {'pedido': {...}, 'verba': {...}}} — pedido e verba de cada negociação fechada."""
    vinc = store.vinculos([n["id"] for n in negs])
    casados = _casados(negs, erp, vinc)
    out = {}
    for n in negs:
        casado = casados[n["id"]]
        conf = None
        if casado:
            conf = core.conferir_pedido(n, erp["itens"].get(casado["numped"], []), casado["cab"].get("VLTOTAL"))
        ped = {"situacao": core.situacao_pedido(n, casado, conf, hoje)}
        if casado:
            ped.update({"numped": casado["numped"], "estado": casado["estado"],
                        "data": casado["cab"].get("DTEMISSAO"), "valor": round(core._f(casado["cab"].get("VLTOTAL")), 2),
                        **conf})
        verba = core.casar_verba(n, erp["verbas"], hoje, vinc.get(n["id"], {}).get("verba"))
        out[n["id"]] = {"pedido": ped, "verba": verba}
    return out


def _pendencias_conferencia(negs, conf):
    """O que da conferência entra no "precisa de você" do painel, com o valor em jogo."""
    out = []
    for n in negs:
        c = conf.get(n["id"])
        if not c:
            continue
        p, v = c["pedido"], c["verba"]
        if p["situacao"] == "divergente":
            out.append({"tipo": "pedido_divergente", "id": n["id"], "valor": p.get("impacto") or core._f(n.get("valor_nf")),
                        "titulo": f"Pedido {p['numped']} diferente do negociado",
                        "texto": f"{n['fornecedor']} · {n.get('comprador') or '—'} · " + "; ".join(d["texto"] for d in p["divergencias"][:2])})
        elif p["situacao"] == "sem_pedido":
            out.append({"tipo": "sem_pedido", "id": n["id"], "valor": core._f(n.get("valor_nf")),
                        "titulo": f"{n['fornecedor']}: fechada e sem pedido no ERP",
                        "texto": f"{n.get('comprador') or '—'} · fechada em {core._dia(n.get('fechado_em')).strftime('%d/%m')}"})
        if v.get("estado") == "vencida":
            out.append({"tipo": "verba_vencida", "id": n["id"], "valor": core._f(n.get("verba_valor")),
                        "titulo": f"Verba de {n['fornecedor']} não lançada",
                        "texto": f"{n.get('comprador') or '—'} · prometida para {core._dia(v.get('vencimento')).strftime('%d/%m') if v.get('vencimento') else '—'}"})
    return out


@bp.route("/api/conferencia")
def api_conferencia():
    """Negociações fechadas × o que aconteceu no ERP (pedido e verba), + os pedidos do ERP feitos
    sem negociação registrada. Comprador vê só as dele."""
    q = _quem()
    hoje = date.today()
    dias = min(180, max(7, request.args.get("dias", default=60, type=int)))
    negs = store.fechadas(hoje - timedelta(days=dias), q["codcomprador"] if q["papel"] == "comprador" else None)
    erp = _erp()
    if erp is None:
        return jsonify({"ok": True, "disponivel": False, "negociacoes": [], "resumo": {}})
    conf = _conferir(negs, erp, hoje)
    linhas = [{"id": n["id"], "fornecedor": n["fornecedor"], "comprador": n.get("comprador"), "fechado_em": n.get("fechado_em"),
               "valor_nf": n.get("valor_nf"), "verba_valor": n.get("verba_valor"), "n_itens": len(n.get("itens") or []),
               **conf[n["id"]]} for n in negs]
    casados = {c["pedido"].get("numped") for c in conf.values() if c["pedido"].get("numped")}
    comp = ER._compradores_map()
    escopo = {q["codcomprador"]} if q["papel"] == "comprador" else None
    sem_neg = core.pedidos_sem_negociacao(erp["cab"], casados, escopo, hoje - timedelta(days=30), comp)
    forn = ER._cadastro_fornecedores()
    for p in sem_neg:
        p["fornecedor"] = ((forn.get(p["codfornec"]) or {}).get("FORNECEDOR") or str(p["codfornec"])).strip()
    sit = lambda s: [l for l in linhas if l["pedido"]["situacao"] == s]          # noqa: E731
    return jsonify({
        "ok": True, "disponivel": True, "dias": dias, "negociacoes": linhas,
        "resumo": {
            "fechadas": len(linhas),
            "conferidas": len(sit("confirmado")) + len(sit("provavel")),
            "divergentes": len(sit("divergente")),
            "impacto": round(sum(core._f(l["pedido"].get("impacto")) for l in sit("divergente")), 2),
            "sem_pedido": len(sit("sem_pedido")), "aguardando": len(sit("aguardando")),
            "verba_vencida": round(sum(core._f(l["verba_valor"]) for l in linhas if l["verba"].get("estado") == "vencida"), 2),
            "verba_lancada": round(sum(core._f(l["verba"].get("valor")) for l in linhas if l["verba"].get("estado") == "lancada"), 2),
        },
        "sem_negociacao": {"n": len(sem_neg), "valor": round(sum(p["valor"] for p in sem_neg), 2), "maiores": sem_neg[:15]},
    })


@bp.route("/api/negociacoes/<int:neg_id>/conferencia")
def api_conferencia_uma(neg_id):
    q = _quem()
    neg = store.obter(neg_id)
    if not neg or not _pode_ver(q, neg):
        return _erro("Negociação não encontrada.", 404)
    if neg["status"] != "fechada":
        return jsonify({"ok": True, "aplicavel": False})
    erp = _erp()
    if erp is None:
        return jsonify({"ok": True, "aplicavel": True, "disponivel": False})
    conf = _conferir([neg], erp, date.today())[neg_id]
    return jsonify({"ok": True, "aplicavel": True, "disponivel": True, **conf, "cortes": _cortes_do_pedido(conf["pedido"].get("numped")),
                    "pode_mexer": _eh_dono(q, neg) or q["papel"] == "gestor"})


# ───────────────────────── com o Agendamento ligado: o comprador decide de onde ele já está ─────────────────────────
def _nota_de_entrega(codfornec):
    """A nota de entrega do fornecedor (90 dias), ao lado do prazo real. None sem o módulo."""
    if not _agendamento():
        return None
    from agendamento import routes as AR, servico
    try:
        return servico.nota_do_fornecedor(codfornec, AR._regras())
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] nota de entrega indisponível ({e}).")
        return None


def _cortes_do_pedido(numped):
    """Entrega menor já ACEITA para este pedido: a quantidade que chega a menos não é surpresa."""
    if not numped or not _agendamento():
        return []
    from agendamento import core as AC, store as AS
    return [{"descricao": i["descricao"], "qt_aberta": i["qt_aberta"], "qt_vai": i["qt_vai"], "por": a.get("corte_por"), "dia": a["dia"]}
            for a in AS.com_pedido(numped) if a.get("corte_status") == "aceito"
            for i in AC.cortes(a.get("itens")) if i["numped"] == int(numped)]


def _pendencias_entrega(q):
    """Entrega menor esperando o aceite e nota diferente do pedido, no "Precisa de você" (comprador: só as dele)."""
    if q["papel"] == "leitura" or not _agendamento():
        return []
    from agendamento import core as AC, servico, store as AS
    L = AS.pendencias(AC.agora_brt().date() - timedelta(days=2), q["codcomprador"] if q["papel"] == "comprador" else None)
    out = []
    for a in L:
        p = servico.resumo_pendencia(a, _nome_filial(a["codfilial"]))
        quando = f"{p['dia'][8:10]}/{p['dia'][5:7]} às {p['inicio'][11:16]}, {p['local']}"
        if p["tipo"] == "corte":
            tit, txt = f"{p['fornecedor']} quer entregar menos", f"{len(p['cortes'])} de {p['itens']} produtos a menos · {quando}"
        else:
            tit, txt = f"Nota de {p['fornecedor']} diferente do pedido", f"{len(p['divergencias'])} diferença(s) · {quando}"
        out.append({"tipo": "entrega", "id": None, "entrega_id": p["id"], "valor": p["impacto"] if p["tipo"] == "nota" else None,
                    "titulo": tit, "texto": f"{txt} · {_nome_comprador(a.get('codcomprador')) or 'sem comprador'}"})
    return out


def _entrega_do_comprador(aid, q):
    from agendamento import store as AS
    a = AS.obter(aid) if _agendamento() else None
    if not a or not (q["papel"] == "gestor" or (q["papel"] == "comprador" and q["codcomprador"] == a.get("codcomprador"))):
        return None
    return a


@bp.route("/api/entregas/<int:aid>")
def api_entrega_marcada(aid):
    """A entrega marcada que pede decisão, sem o comprador precisar ter acesso ao Agendamento."""
    from agendamento import servico
    a = _entrega_do_comprador(aid, _quem())
    if not a:
        return _erro("Entrega não encontrada.", 404)
    return jsonify({"ok": True, "entrega": {**servico.resumo_pendencia(a, _nome_filial(a["codfilial"])), "corte_status": a.get("corte_status"),
                                            "nota": a.get("nota_situacao"), "ciente": bool(a.get("nota_ciente_em")), "obs": a.get("obs"),
                                            "contato": a.get("contato")}})


@bp.route("/api/entregas/<int:aid>/<acao>", methods=["POST"])
def api_entrega_decidir(aid, acao):
    from agendamento import servico, store as AS
    q = _quem()
    if acao not in ("aceitar", "completar", "ciente"):
        return _erro("Ação desconhecida.", 404)
    if not _entrega_do_comprador(aid, q):
        return _erro("Entrega não encontrada.", 404)
    if acao == "ciente":
        return jsonify({"ok": True}) if AS.nota_ciente(aid, q) else _erro("Não há diferença pendente nesta entrega.", 409)
    try:
        return jsonify({"ok": True, "status": servico.decidir_corte(aid, acao == "aceitar", q)})
    except servico.Erro as e:
        return _erro(str(e), e.status)


@bp.route("/api/negociacoes/<int:neg_id>/vinculo", methods=["POST"])
def api_vinculo(neg_id):
    """"É este" / "não é este" para o pedido ou a verba que o sistema achou."""
    q = _quem()
    neg = store.obter(neg_id)
    if not neg or not _pode_ver(q, neg):
        return _erro("Negociação não encontrada.", 404)
    if not (_eh_dono(q, neg) or q["papel"] == "gestor"):
        return _erro("Você não pode alterar esta negociação.", 403)
    b = request.get_json(silent=True) or {}
    tipo, estado, ref = b.get("tipo"), b.get("estado"), int(core._f(b.get("ref")))
    if tipo not in ("pedido", "verba") or estado not in ("confirmado", "recusado") or ref <= 0:
        return _erro("Pedido inválido.")
    store.vinculo_set(neg_id, tipo, ref, estado, q["id"])
    store.acao(neg_id, q, "vinculo", neg["status"], neg["status"],
               f"{'Pedido' if tipo == 'pedido' else 'Verba'} nº {ref} do ERP {'confirmado' if estado == 'confirmado' else 'marcado como não sendo desta negociação'}.")
    return jsonify({"ok": True})


# ───────────────────────── entregas × capacidade (fase 5) ─────────────────────────
def _casados(negs, erp, vinc=None):
    """{neg_id: pedido casado ou None}. O vínculo da pessoa vence; o número que voltou do ERP
    para um pedido lançado pela plataforma é certeza."""
    vinc = store.vinculos([n["id"] for n in negs]) if vinc is None else vinc
    da_plataforma = store.numped_da_plataforma([n["pedido_id"] for n in negs if n.get("pedido_id")])
    out = {}
    for n in negs:
        vp = dict(vinc.get(n["id"], {}).get("pedido") or {"confirmado": None, "recusados": set()})
        if not vp.get("confirmado") and n.get("pedido_id") in da_plataforma:
            vp["confirmado"] = da_plataforma[n["pedido_id"]]
        out[n["id"]] = core.casar_pedido(n, erp["cab"], erp["itens"], vp)
    return out


def _agenda(hoje, erp=None, dias=14):
    """Eventos + agenda das filiais da unidade. None se o ERP estiver fora: sem os pedidos em
    aberto, a agenda mostraria dias vazios — e o comprador marcaria entrega num dia cheio."""
    erp = erp or _erp()
    if erp is None:
        return None
    fech = store.fechadas(hoje - timedelta(days=60))
    casados = _casados(fech, erp)
    sem_ped = [n for n in fech if not casados.get(n["id"])]
    eventos, atrasados = core.entregas_previstas(
        erp["cab"], ER._cadastro_fornecedores(), sem_ped, store.abertas(), hoje,
        lambda r, f: EC.previsao_entrega(r, f))
    fil = [str(f) for f in ER._filiais_estoque()]
    eventos = [e for e in eventos if e["filial"] in fil]
    atrasados = [e for e in atrasados if e["filial"] in fil]
    cap = store.config("capacidade") or {}
    sem = store.config("sem_recebimento", core.SEM_RECEBIMENTO_PADRAO)
    ag = _do_agendamento(hoje, dias)
    if ag:                                        # capacidade e dias são uma configuração só: a do Agendamento
        eventos, atrasados = core.com_horario_marcado(
            eventos, atrasados, [a for a in ag["agendados"] if a["filial"] in fil],
            {int(core._f(r.get("NUMPED"))): core._f(r.get("VLTOTAL")) - core._f(r.get("VLENTREGUE")) for r in erp["cab"]})
        cap, sem = {**cap, **ag["capacidade"]}, {f: ag["fechados"].get(f, sem) for f in fil}
    return {"eventos": eventos, "atrasados": atrasados, "filiais": fil, "capacidade": cap, "sem_recebimento": sem,
            "agenda": core.agenda(eventos, fil, cap, sem, hoje, dias)}


def _agendamento():
    """O módulo Agendamento, quando está ligado nesta instância — ou None. Um erro nele não derruba a Negociação."""
    try:
        import agendamento
        from agendamento import store as AS
        return agendamento if agendamento.ligado() and AS.garantir() else None
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] Agendamento indisponível ({e}).")
        return None


def _do_agendamento(hoje, dias):
    """{agendados, capacidade: {filial: [seg..dom]}, fechados: {filial: [dias]}} das lojas já configuradas lá."""
    if not _agendamento():
        return None
    from agendamento import core as AC, routes as AR, store as AS
    try:
        regras = AR._regras()
        locais = [l for l in AR._locais(regras) if l["configurado"] and l["ativo"]]
        ags = [a for a in AS.periodo(None, hoje, hoje + timedelta(days=dias)) if a["status"] in AC.OCUPA_DOCA]
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] agenda de recebimento indisponível ({e}).")
        return None
    if not locais:
        return None
    return {"agendados": [{"id": a["id"], "filial": a["codfilial"], "data": a["dia"], "hora": a["inicio"][11:16], "codfornec": a["codfornec"],
                           "fornecedor": a["fornecedor"], "numpeds": a.get("numpeds") or [], "codcomprador": a.get("codcomprador")} for a in ags],
            "capacidade": {l["codfilial"]: AC.capacidade_semana(l, regras) for l in locais},
            "fechados": {l["codfilial"]: [i for i in range(7) if not l["horarios"].get(str(i))] for l in locais}}


def _evento_visivel(q, e):
    """Comprador vê de quem é cada entrega (precisa saber por que o dia lotou), mas o VALOR só das dele."""
    out = {k: e[k] for k in ("origem", "ref", "fornecedor", "estimada", "hora") if k in e}
    if q["papel"] != "comprador" or e.get("codcomprador") == q["codcomprador"]:
        out["valor"] = e.get("valor")
    return out


@bp.route("/api/entregas")
def api_entregas():
    q = _quem()
    hoje = date.today()
    dias = min(31, max(7, request.args.get("dias", default=14, type=int)))
    ag = _agenda(hoje, dias=dias)
    if ag is None:
        return jsonify({"ok": True, "disponivel": False, "filiais": []})
    por = {}
    for e in ag["eventos"]:
        por.setdefault((e["filial"], e["data"]), []).append(e)
    filiais = []
    for f in ag["filiais"]:
        linha = []
        for d in ag["agenda"][f]:
            lista = sorted(por.get((f, d["data"]), []), key=lambda e: (e["origem"] != "pedido", e["fornecedor"] or ""))
            linha.append({**d, "lista": [_evento_visivel(q, e) for e in lista]})
        cap = ag["capacidade"].get(f)
        filiais.append({"codfilial": f, "nome": _nome_filial(f), "capacidade": max(cap) if isinstance(cap, list) else cap,
                        "do_agendamento": isinstance(cap, list), "dias": linha})
    return jsonify({"ok": True, "disponivel": True, "filiais": filiais, "sem_recebimento": ag["sem_recebimento"],
                    "atrasados": {"n": sum(1 for e in ag["atrasados"] if not e["esquecido"]),
                                  "esquecidos": sum(1 for e in ag["atrasados"] if e["esquecido"]),
                                  "lista": [{**_evento_visivel(q, e), "data": e["data"], "dias_atraso": e["dias_atraso"],
                                             "filial": _nome_filial(e["filial"])}
                                            for e in ag["atrasados"] if not e["esquecido"]][:15]}})


@bp.route("/api/entregas/checar")
def api_entregas_checar():
    """A data escolhida no formulário cabe na filial? Responde com o próximo dia com vaga."""
    _quem()
    hoje = date.today()
    filial = _filial_valida(request.args.get("filial"))
    data = request.args.get("data")
    if not filial or not data:
        return jsonify({"ok": True, "disponivel": True, "resultado": {"ok": True}})
    ag = _agenda(hoje, dias=1)
    if ag is None:
        return jsonify({"ok": True, "disponivel": False})
    r = core.checar_dia(ag["eventos"], filial, data, request.args.get("codfornec", type=int), ag["capacidade"],
                        ag["sem_recebimento"], hoje, excluir=request.args.get("excluir", type=int))
    return jsonify({"ok": True, "disponivel": True, "filial": _nome_filial(filial), "resultado": r})
