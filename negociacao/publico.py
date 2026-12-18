"""Página PÚBLICA da cotação: o fornecedor abre o link (sem login) e responde os preços.

⚠️ É a ÚNICA porta do sistema aberta a quem não tem login. Por isso:
- existe só com o módulo ligado (404 antes de qualquer coisa, como o resto do módulo);
- o link carrega um código aleatório de 192 bits; o banco guarda só o HASH (quem lê o banco não
  monta o link). Link novo = código novo; o antigo morre. O comprador pode revogar;
- responde só a cotação daquele fornecedor: itens e quantidades. NADA de custo, estoque, preço de
  venda, código interno, outro fornecedor ou preço de concorrente;
- aceita preço só até o fim do dia do prazo e só para itens da própria cotação (`core.validar_precos`);
- limite de requisições por IP (memória do processo — é freio, não muro: o código do link é que
  protege), e cabeçalhos que impedem cache, indexação, vazamento do link pelo Referer e iframe;
- a página é autocontida (CSS e JS inline): não carrega nada do painel.
"""
import os
import threading
import time
from collections import deque
from datetime import date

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


@bp_publico.route("/<token>/dados")
def dados(token):
    cot, forn, erro = _carregar(token)
    if erro:
        return erro
    store.cotacao_marcar_aberto(forn["id"])
    c = store.cotacao_obter(cot["id"])
    meus = {p["item_id"]: p["preco_un"] for p in c["precos"] if p["cot_forn_id"] == forn["id"]}
    return jsonify({
        "ok": True,
        "empresa": os.getenv("EMPRESA_RAZAO", "").strip() or "Comprador",
        "titulo": cot["titulo"],
        "comprador": ((cot.get("comprador") or "").split() or [""])[0].title(),
        "fornecedor": forn.get("fornecedor"),
        "prazo": cot["prazo"],
        "obs_cotacao": cot.get("obs"),
        "aceita": core.cotacao_aceita_resposta(cot, forn, date.today()),
        "respondido_em": forn.get("respondido_em"),
        "prazo_dias": forn.get("prazo_dias"),
        "obs": forn.get("obs"),
        # SÓ o que o fornecedor precisa para cotar: o que é e quanto. Nada de custo, estoque,
        # preço de venda, código interno ou outro fornecedor.
        "itens": [{"id": it["id"], "descricao": it.get("descricao"), "qt_un": it["qt_un"],
                   "qtunitcx": it.get("qtunitcx"), "preco_un": meus.get(it["id"])} for it in c["itens"]],
    })


@bp_publico.route("/<token>", methods=["POST"])
def responder(token):
    cot, forn, erro = _carregar(token)
    if erro:
        return erro
    if not core.cotacao_aceita_resposta(cot, forn, date.today()):
        return jsonify({"ok": False, "error": "Esta cotação está encerrada."}), 410
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"ok": False, "error": "Envio inválido."}), 400
    c = store.cotacao_obter(cot["id"])
    try:
        precos = core.validar_precos(body.get("precos"), [it["id"] for it in c["itens"]])
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    if not any(v for v in precos.values()):
        return jsonify({"ok": False, "error": "Informe o preço de ao menos um item."}), 400
    try:
        prazo_dias = int(body.get("prazo_dias")) if body.get("prazo_dias") not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Prazo de entrega inválido."}), 400
    if prazo_dias is not None and not (0 <= prazo_dias <= 365):
        return jsonify({"ok": False, "error": "Prazo de entrega inválido."}), 400
    obs = (body.get("obs") or "").strip()[:500] or None
    store.cotacao_salvar_precos(forn["id"], precos, prazo_dias, obs, origem="fornecedor")
    return jsonify({"ok": True})
