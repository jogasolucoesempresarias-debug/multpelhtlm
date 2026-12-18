"""Rotas do módulo Agendamento (`/agendamento/...`).

⚠️ A guarda de LOGIN + área `agendamento` é anexada pelo `server.py` (que conhece a sessão); aqui
fica só a guarda do MÓDULO, que roda antes dela: desligado, tudo responde 404, inclusive para quem
não está logado ("não existe", em vez de "existe mas você não pode").

O interruptor é lido da env A CADA requisição (como na Negociação), não importado do `server`.

Fase 0: a página do módulo (menu próprio: Portaria, Agenda, Fornecedores, Configuração) e a
CONFIGURAÇÃO dos locais de recebimento. Agenda, portaria e o link do fornecedor vêm nas fases 1–2.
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
    return {"id": session.get("user_id"), "nome": u.get("nome") or session.get("nome"),
            "papel": core.papel(session.get("role"), u.get("gestor_recebimento"))}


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
