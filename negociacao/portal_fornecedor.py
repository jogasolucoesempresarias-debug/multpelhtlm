"""O que a Negociação mostra no Portal do Fornecedor (PLANO-COTACOES §3.3, fase A).

- Início: os convites de cotação dos fornecedores do contato (abertas e encerradas recentes, com a
  situação da PRÓPRIA proposta) e os pedidos de cotação recebidos (PDF para baixar).
- Responder: a MESMA tela de proposta do link avulso (`cotacao.html`, com `window.COT_BASE`) e a
  MESMA validação/gravação (`publico.proposta_para_tela` / `publico.receber_proposta`).
- Todo acesso confere que o fornecedor do convite/pedido é um dos do contato; o que não é responde
  igual ao que não existe (404), sem dizer qual dos dois.
- Nunca: estoque, giro, preço de venda, oferta de concorrente, resultado da apuração de outro.
"""
import os

from flask import Response, jsonify, request

from portal import routes as PR

from . import core, store
from .publico import proposta_para_tela, receber_proposta
from .routes import ligado

_DIR = os.path.dirname(os.path.abspath(__file__))
_NAO = ({"ok": False, "error": "Não encontrado."}, 404)


def _secao(contato):
    cods = [f["codfornec"] for f in contato.get("fornecedores") or []]
    agora = core.agora_brt()
    cots = []
    for r in store.portal_cotacoes(cods):
        aceita = core.cotacao_aceita_resposta(r, r, agora)
        cots.append({"cfid": r["cfid"], "titulo": r["titulo"], "fornecedor": r["fornecedor"], "n_itens": int(r["n_itens"] or 0),
                     "encerra_em": r.get("encerra_em"), "prazo": r.get("prazo"), "aberta": aceita,
                     "encerrada_em": r.get("encerrada_em"),
                     "respondido_em": r.get("respondido_em"), "versao": r.get("versao") or 0,
                     "cancelado": bool(r.get("revogado_em"))})
    peds = [{"id": p["id"], "n_pedido": p["n_pedido"], "fornecedor": p["fornecedor"], "data": p.get("data_pedido"),
             "valor": float(p["valor_nf"]) if p.get("valor_nf") is not None else None, "cotacao": p.get("cotacao")}
            for p in store.portal_pedidos(cods)]
    return {"cotacoes": cots, "pedidos": peds}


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
    from estoque import routes as ER

    from . import pedidos as P
    from .routes import _entrega
    cot = store.cotacao_obter(pe["cotacao_id"])
    pe = next((x for x in store.pedidos_da_cotacao(pe["cotacao_id"]) if x["id"] == pid), None)
    if not cot or not pe:
        return jsonify(_NAO[0]), _NAO[1]
    return Response(P.pdf(pe, pe["itens"], cot, ER.MULTPEL_EMPRESA, _entrega(cot)), mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="pedido_{pe["n_pedido"]}.pdf"'})
