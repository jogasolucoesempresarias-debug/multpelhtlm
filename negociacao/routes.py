"""Rotas do módulo Negociação (`/negociacao/...`).

⚠️ A guarda de LOGIN + área Compras é anexada pelo `server.py` (que conhece a sessão); aqui fica
só a guarda do MÓDULO, que roda antes dela: com o módulo desligado tudo responde 404, inclusive
para quem não está logado — "não existe", em vez de "existe mas você não pode", que já entregaria
informação sobre o produto (mesma política do Compras não contratado).

O interruptor é lido da env A CADA requisição (como `estoque/ia.modulo_ligado`), não importado do
`server`: em produção o container roda `python server.py`, então `server` é `__main__` e o import
traria uma segunda cópia do módulo.
"""
import os

from flask import Blueprint, jsonify, request, session

from . import core, store

bp = Blueprint("negociacao", __name__, url_prefix="/negociacao")


def ligado():
    """O módulo está habilitado nesta instância? (`MODULOS=...,negociacao`)"""
    mods = [m.strip() for m in os.getenv("MODULOS", "comercial,compras").split(",") if m.strip()]
    return "negociacao" in mods and "compras" in mods


@bp.before_request
def _modulo_ligado():
    if not ligado():
        if "/api/" in request.path:
            return jsonify({"ok": False, "error": "Módulo Negociação não contratado"}), 404
        return "Módulo Negociação não contratado", 404


@bp.route("/api/contexto")
def api_contexto():
    """Quem está logado e o que pode fazer. É a primeira chamada da tela."""
    if not store.garantir():
        return jsonify({"ok": False, "error": "Banco indisponível"}), 503
    u = store.usuario(session.get("user_id"))
    codcomprador = u.get("codcomprador") or session.get("codcomprador")
    return jsonify({
        "ok": True,
        "papel": core.papel(session.get("role"), u.get("gestor_compras"), codcomprador),
        "nome": u.get("nome") or session.get("nome"),
        "codcomprador": codcomprador,
    })
