"""O que a Negociação mostra no Portal do Fornecedor (PLANO-COTACOES §3.3, fase A).

- Início: os convites de cotação dos fornecedores do contato (abertas e encerradas recentes, com a
  situação da PRÓPRIA proposta) e os pedidos de cotação recebidos (PDF para baixar).
- Responder: a MESMA tela de proposta do link avulso (`cotacao.html`, com `window.COT_BASE`) e a
  MESMA validação/gravação (`publico.proposta_para_tela` / `publico.receber_proposta`).
- Todo acesso confere que o fornecedor do convite/pedido é um dos do contato; o que não é responde
  igual ao que não existe (404), sem dizer qual dos dois.
- Oportunidades (fase E): o vendedor oferece um lote e acompanha a resposta. Vê só as próprias ofertas e
  a situação — o motivo da recusa é interno e a análise (estoque, giro, margem) nunca sai daqui.
- Nunca: estoque, giro, preço de venda, oferta de concorrente, resultado da apuração de outro.
"""
import os

from flask import Response, jsonify, request

from portal import routes as PR

from . import core, oportunidade, store
from .publico import proposta_para_tela, receber_proposta
from .routes import ER, _nome_filial, _todas_filiais, ligado

_DIR = os.path.dirname(os.path.abspath(__file__))
_NAO = ({"ok": False, "error": "Não encontrado."}, 404)


def _secao(contato):
    cods = [f["codfornec"] for f in contato.get("fornecedores") or []]
    agora = core.agora_brt()
    cots = []
    for r in store.portal_cotacoes(cods):
        aceita = core.cotacao_aceita_resposta(r, r, agora)
        cots.append({"cfid": r["cfid"], "titulo": r["titulo"], "codfornec": r["codfornec"], "fornecedor": r["fornecedor"], "n_itens": int(r["n_itens"] or 0),
                     "encerra_em": r.get("encerra_em"), "prazo": r.get("prazo"), "aberta": aceita,
                     "encerrada_em": r.get("encerrada_em"),
                     "respondido_em": r.get("respondido_em"), "versao": r.get("versao") or 0,
                     "cancelado": bool(r.get("revogado_em"))})
    # `numped`: o número que o pedido ganhou no ERP, quando o comprador confirmou a ligação ("É este"). É por ele que
    # a tela junta o pedido de cotação com a entrega marcada.
    peds = [{"id": p["id"], "n_pedido": p["n_pedido"], "codfornec": p["codfornec"], "fornecedor": p["fornecedor"],
             "data": p.get("data_pedido"), "numped": int(core._f(p.get("numped_winthor"))) or None,
             "valor": float(p["valor_nf"]) if p.get("valor_nf") is not None else None, "cotacao": p.get("cotacao")}
            for p in store.portal_pedidos(cods)]
    ofertas = [_oferta_para_vendedor(o, agora.date()) for o in store.ofertas_listar(codfornecs=cods)]
    return {"cotacoes": cots, "pedidos": peds, "ofertas": ofertas,
            "filiais": [{"codfilial": f, "nome": _nome_filial(f)} for f in _todas_filiais()]}


# situação da NEGOCIAÇÃO que nasceu da oferta, na língua do vendedor
_NEG_VENDEDOR = {"fechada": "fechada", "perdida": "não fechou"}


def _oferta_para_vendedor(o, hoje):
    """SÓ o que ele mesmo digitou + a situação."""
    sit = oportunidade.situacao(o, hoje)
    t = oportunidade.totais(o)
    return {"id": o["id"], "descricao": o["descricao"], "codfornec": o["codfornec"], "fornecedor": o["fornecedor"], "filial": _nome_filial(o["codfilial"]),
            "emb_qt": o["emb_qt"], "qt_emb": o["qt_emb"], "preco_emb": float(o["preco_emb"]), "total": t["total"],
            "validade": o["validade"], "criado_em": o["criado_em"], "situacao": sit,
            "negocio": _NEG_VENDEDOR.get(o.get("neg_status"), "em negociação") if sit == "aceita" else None}


PR.registrar_secao("negociacao", _secao, ligado)


def _convite(cfid):
    if not ligado():
        return None, None
    return store.cotacao_por_convite(cfid, PR.fornecedores_do_contato())


@PR.bp.route("/cotacao/<int:cfid>")
def pagina_cotacao(cfid):
    """A tela de proposta, apontada para a API do portal. Sem sessão: volta para a entrada."""
    if not PR.contato_atual():
        return Response("", 302, {"Location": "/fornecedor/"})
    cot, _f = _convite(cfid)
    if not cot:
        return Response("", 302, {"Location": "/fornecedor/"})
    with open(os.path.join(_DIR, "cotacao.html"), encoding="utf-8") as fh:
        html = fh.read()
    gancho = f"<script>window.COT_BASE = '/fornecedor/api/cotacao/{int(cfid)}'; window.COT_VOLTAR = '/fornecedor/';</script>\n<script>"
    html = html.replace("<script>", gancho, 1)
    return Response(html, mimetype="text/html")


@PR.bp.route("/api/cotacao/<int:cfid>/dados")
@PR.exige_contato
def api_cotacao_dados(cfid):
    cot, forn = _convite(cfid)
    if not cot:
        return jsonify(_NAO[0]), _NAO[1]
    store.cotacao_marcar_aberto(forn["id"])
    return jsonify(proposta_para_tela(cot["id"], forn, core.cotacao_aceita_resposta(cot, forn, core.agora_brt())))


@PR.bp.route("/api/cotacao/<int:cfid>", methods=["POST"])
@PR.exige_contato
def api_cotacao_responder(cfid):
    cot, forn = _convite(cfid)
    if not cot:
        return jsonify(_NAO[0]), _NAO[1]
    resp, status = receber_proposta(cot, forn, request.get_json(silent=True), "portal")
    return jsonify(resp), status


@PR.bp.route("/api/pedidos/<int:pid>.pdf")
@PR.exige_contato
def api_pedido_pdf(pid):
    if not ligado():
        return jsonify(_NAO[0]), _NAO[1]
    pe = next((p for p in store.portal_pedidos(PR.fornecedores_do_contato(), dias=3650) if p["id"] == pid), None)
    if not pe:
        return jsonify(_NAO[0]), _NAO[1]
    from . import pedidos as P
    from .routes import _entrega
    cot = store.cotacao_obter(pe["cotacao_id"])
    pe = next((x for x in store.pedidos_da_cotacao(pe["cotacao_id"]) if x["id"] == pid), None)
    if not cot or not pe:
        return jsonify(_NAO[0]), _NAO[1]
    return Response(P.pdf(pe, pe["itens"], cot, ER.MULTPEL_EMPRESA, _entrega(cot)), mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="pedido_{pe["n_pedido"]}.pdf"'})


# ───────────────────────── Oportunidades (fase E) ─────────────────────────
MAX_OFERTAS_ABERTAS = 30                 # por contato, esperando resposta: freio contra enxurrada
PR._LIMITES.setdefault("produto", (60, 600))


@PR.bp.route("/api/produtos")
@PR.exige_contato
def api_produtos_do_vendedor():
    """Para escolher o produto da oferta: os que os fornecedores dele já cotaram aqui e, com `?cod=`, a
    descrição do código EXATO (não há busca por nome: o vendedor não navega no cadastro do mercado)."""
    if not ligado():
        return jsonify(_NAO[0]), _NAO[1]
    if "cod" not in request.args:
        return jsonify({"ok": True, "produtos": store.portal_produtos(PR.fornecedores_do_contato())})
    if PR.estourou("produto"):
        return jsonify({"ok": False, "error": "Muitas buscas. Aguarde alguns minutos."}), 429
    p = _produto(request.args.get("cod"))
    if not p:
        return jsonify({"ok": False, "error": "Código não encontrado no cadastro do mercado. Descreva o produto."}), 404
    return jsonify({"ok": True, "codprod": p[0], "descricao": p[1]})


def _produto(cod):
    cod = str(cod or "").strip()
    if not cod.isdigit() or len(cod) > 9:
        return None
    c = ER._cadastro_produtos().get(int(cod))
    return (int(cod), (c.get("DESCRICAO") or "").strip() or f"PRODUTO {cod}") if c else None


@PR.bp.route("/api/ofertas", methods=["POST"])
@PR.exige_contato
def api_oferta_criar():
    if not ligado():
        return jsonify(_NAO[0]), _NAO[1]
    b = request.get_json(silent=True)
    erro = lambda m: (jsonify({"ok": False, "error": m}), 400)      # noqa: E731
    try:
        d = oportunidade.validar_oferta(b, core.agora_brt().date())
    except ValueError as e:
        return erro(str(e))
    ct = PR.contato_atual()
    cods = {str(f["codfornec"]): f for f in ct["fornecedores"]}
    f = cods.get(str(b.get("codfornec"))) or (ct["fornecedores"][0] if len(cods) == 1 and not b.get("codfornec") else None)
    if not f:
        return erro("Escolha o fornecedor.")
    filial = str(b.get("codfilial") or "").strip()
    if filial not in _todas_filiais():
        return erro("Escolha a loja de entrega.")
    if b.get("codprod") not in (None, ""):
        p = _produto(b.get("codprod"))
        if not p:
            return erro("Código não encontrado no cadastro do mercado. Descreva o produto.")
        d["codprod"], d["descricao"] = p
    else:                                                       # sem correspondência: pendente, sem análise
        d["codprod"], d["descricao"] = None, str(b.get("descricao") or "").strip()[:200]
        if len(d["descricao"]) < 5:
            return erro("Descreva o produto (marca, tipo e tamanho).")
    cad = ER._cadastro_fornecedores().get(int(f["codfornec"])) or {}
    d.update(contato_id=ct["id"], contato=ct.get("nome") or ct["email"], codfornec=int(f["codfornec"]),
             fornecedor=(cad.get("FORNECEDOR") or f.get("fornecedor") or "").strip(),
             codcomprador=int(core._f(cad.get("CODCOMPRADOR"))) or None, codfilial=filial)
    oid = store.oferta_criar(d, MAX_OFERTAS_ABERTAS)
    if not oid:
        return erro(f"Você já tem {MAX_OFERTAS_ABERTAS} ofertas esperando resposta. Retire alguma antes de enviar outra.")
    return jsonify({"ok": True, "id": oid})


@PR.bp.route("/api/ofertas/<int:oid>/retirar", methods=["POST"])
@PR.exige_contato
def api_oferta_retirar(oid):
    o = store.oferta_obter(oid) if ligado() else None
    if not o or o["codfornec"] not in PR.fornecedores_do_contato():
        return jsonify(_NAO[0]), _NAO[1]
    if not store.oferta_decidir(oid, "retirada"):
        return jsonify({"ok": False, "error": "Esta oferta já foi respondida."}), 409
    return jsonify({"ok": True})
