"""Página PÚBLICA da cotação: o fornecedor abre o link (sem login) e responde os preços.

⚠️ É a ÚNICA porta do sistema aberta a quem não tem login. Por isso:
- existe só com o módulo ligado (404 antes de qualquer coisa, como o resto do módulo);
- o link carrega um código aleatório de 192 bits; o banco guarda só o HASH (quem lê o banco não
  monta o link). Link novo = código novo; o antigo morre. O comprador pode revogar;
- responde só a cotação daquele fornecedor: itens e quantidades. NADA de custo, estoque, preço de
  venda, código interno, outro fornecedor ou preço de concorrente;
- aceita proposta só até o ENCERRAMENTO (data e hora) e só para itens da própria cotação (`core.validar_proposta`);
- limite de requisições por IP (memória do processo — é freio, não muro: o código do link é que
  protege), e cabeçalhos que impedem cache, indexação, vazamento do link pelo Referer e iframe;
- a página é autocontida (CSS e JS inline): não carrega nada do painel.
"""
import os
import threading
import time
from collections import deque

from flask import Blueprint, jsonify, request, send_from_directory

from . import core, store
from .routes import ligado

bp_publico = Blueprint("cotacao_publica", __name__, url_prefix="/cotacao")
_DIR = os.path.dirname(os.path.abspath(__file__))

_LIMITES = {"GET": (120, 600), "POST": (20, 600)}       # (requisições, janela em segundos) por IP
_VISTOS = {}
_TRAVA = threading.Lock()


def _ip():
    """IP de quem chamou. ⚠️ O PRIMEIRO item do X-Forwarded-For é o que o cliente mandou — qualquer
    um inventa e burla o limite trocando o cabeçalho. O confiável é o ÚLTIMO, que o nosso proxy
    (Traefik) acrescenta. Sem proxy (dev), o endereço da conexão."""
    xff = request.headers.get("X-Forwarded-For", "")
    return (xff.split(",")[-1].strip() if xff else request.remote_addr) or "?"


def _estourou():
    lim, janela = _LIMITES.get(request.method, _LIMITES["GET"])
    agora, chave = time.time(), (_ip(), request.method)
    with _TRAVA:
        fila = _VISTOS.setdefault(chave, deque())
        while fila and agora - fila[0] > janela:
            fila.popleft()
        if len(fila) >= lim:
            return True
        fila.append(agora)
        if len(_VISTOS) > 20000:                 # memória: descarta o que esfriou
            for k in [k for k, f in _VISTOS.items() if not f or agora - f[-1] > janela]:
                _VISTOS.pop(k, None)
    return False


@bp_publico.before_request
def _guarda():
    if not ligado():
        return jsonify({"ok": False, "error": "Página não encontrada."}), 404
    if _estourou():
        return jsonify({"ok": False, "error": "Muitas tentativas. Aguarde alguns minutos."}), 429
    if not store.garantir():
        return jsonify({"ok": False, "error": "Indisponível agora. Tente em instantes."}), 503


@bp_publico.after_request
def _cabecalhos(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    resp.headers["Referrer-Policy"] = "no-referrer"          # o código do link está na URL
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'unsafe-inline'; "
                                               "script-src 'unsafe-inline' 'self'; img-src 'self' data:; "
                                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    return resp


def _carregar(token):
    cot, forn = store.cotacao_por_token(token)
    if not cot:
        return None, None, (jsonify({"ok": False, "error": "Link inválido ou substituído por um novo."}), 404)
    return cot, forn, None


@bp_publico.route("/<token>")
def pagina(token):
    cot, _forn, erro = _carregar(token)
    if erro:
        return send_from_directory(_DIR, "cotacao_invalida.html"), 404
    return send_from_directory(_DIR, "cotacao.html")


def _f(v):
    return float(v) if v not in (None, "") else None


def proposta_para_tela(cot_id, forn, aceita):
    """O que a tela de proposta precisa (link público E portal usam a mesma): o pedido e a proposta
    atual. SÓ o que o fornecedor precisa para cotar — nada de custo, estoque, preço de venda, código
    interno ou outro fornecedor."""
    c = store.cotacao_obter(cot_id)
    cot = {k: v for k, v in c.items() if k not in ("itens", "fornecedores", "precos")}
    meus = {p["item_id"]: p for p in c["precos"] if p["cot_forn_id"] == forn["id"]}
    f = next((x for x in c["fornecedores"] if x["id"] == forn["id"]), forn)
    ficha = {} if f.get("respondido_em") else (store.fornecedor_fichas([f["codfornec"]]).get(f["codfornec"]) or {})
    try:
        from estoque import routes as ER
        entrega = ER.NOMES_FILIAL.get(str(cot.get("codfilial"))) if cot.get("codfilial") else None
    except Exception:                                              # noqa: BLE001
        entrega = None
    return {
        "ok": True,
        "empresa": os.getenv("EMPRESA_RAZAO", "").strip() or "Comprador",
        "titulo": cot["titulo"],
        "comprador": ((cot.get("comprador") or "").split() or [""])[0].title(),
        "fornecedor": f.get("fornecedor"),
        "prazo": cot["prazo"], "encerra_em": cot.get("encerra_em"),
        "entrega": entrega, "prazo_max_dias": cot.get("prazo_max_dias"),
        "obs_cotacao": cot.get("obs"),
        "aceita": aceita,
        "respondido_em": f.get("respondido_em"), "versao": f.get("versao") or 0,
        "prazo_dias": f.get("prazo_dias"), "obs": f.get("obs"),
        "frete": f.get("frete") if f.get("respondido_em") else ficha.get("frete_padrao"),
        "sem_frete": f.get("sem_frete") if f.get("respondido_em") else ficha.get("sem_frete"),
        "condicao_pgto": f.get("condicao_pgto") if f.get("respondido_em") else ficha.get("condicao_pgto"),
        "validade": f.get("validade"),
        "itens": [{"id": it["id"], "descricao": it.get("descricao"), "qt_un": _f(it["qt_un"]),
                   "qtunitcx": _f(it.get("qtunitcx")),
                   "oferta": ({"nao_atende": bool(meus[it["id"]].get("nao_atende")), "emb_qt": _f(meus[it["id"]].get("emb_qt")) or 1,
                               "preco_emb": _f(meus[it["id"]].get("preco_emb")) or _f(meus[it["id"]].get("preco_un")),
                               "disponivel_emb": _f(meus[it["id"]].get("disponivel_emb"))} if it["id"] in meus else None)}
                  for it in c["itens"]],
    }


def receber_proposta(cot, forn, body, origem):
    """Valida e grava a proposta (link público ou portal). → (resposta, status)."""
    if not core.cotacao_aceita_resposta(cot, forn, core.agora_brt()):
        return {"ok": False, "error": "Esta cotação está encerrada."}, 410
    if not isinstance(body, dict):
        return {"ok": False, "error": "Envio inválido."}, 400
    c = store.cotacao_obter(cot["id"])
    try:
        itens, cab = core.validar_proposta(body, [it["id"] for it in c["itens"]], core.agora_brt().date())
    except ValueError as e:
        return {"ok": False, "error": str(e)}, 400
    if not any(v for v in itens.values()):
        return {"ok": False, "error": "Informe o preço de ao menos um item (ou marque \"não atende\")."}, 400
    versao = store.cotacao_salvar_proposta(forn["id"], itens, cab, origem=origem)
    return {"ok": True, "versao": versao}, 200


@bp_publico.route("/<token>/dados")
def dados(token):
    cot, forn, erro = _carregar(token)
    if erro:
        return erro
    store.cotacao_marcar_aberto(forn["id"])
    return jsonify(proposta_para_tela(cot["id"], forn, core.cotacao_aceita_resposta(cot, forn, core.agora_brt())))


@bp_publico.route("/<token>", methods=["POST"])
def responder(token):
    cot, forn, erro = _carregar(token)
    if erro:
        return erro
    resp, status = receber_proposta(cot, forn, request.get_json(silent=True), "fornecedor")
    return jsonify(resp), status
