"""O fornecedor marca a própria entrega (fase 2). Duas portas, a MESMA tela e as mesmas regras (`servico.py`):

1. **Portal do Fornecedor** (`/fornecedor/entregas`): quem tem e-mail cadastrado.
2. **Link do fornecedor** (`/entrega/<código>`): o recebimento manda uma vez pelo WhatsApp e ele repassa ao
   representante ou à transportadora. Sem login.

⚠️ Porta aberta a quem não tem login. Por isso:
- existe só com o módulo ligado (404 antes de tudo) e nunca cria a sessão do app;
- o código do link é ASSINADO com a chave do servidor (fornecedor + versão): não há o que vazar do banco, e
  "gerar outro link" muda a versão e mata o que está na rua. Trocar a SECRET_KEY também mata todos;
- cada chamada confere que o agendamento é de um fornecedor permitido; o resto responde 404;
- os mesmos freios e cabeçalhos do portal (`portal/routes.py`): limite por IP, POST de outro site recusado,
  no-store, noindex, no-referrer, sem iframe, CSP;
- não mostra nada de dentro: estoque, outro fornecedor, agenda dos outros (só os horários livres).

O **passe do motorista** (`/entrega/passe/<código>`) é outra assinatura, que só abre a própria entrega: dá para
mandar ao motorista sem entregar o link do fornecedor.
"""
import hashlib
import json
import os
from datetime import timezone

from flask import Blueprint, Response, current_app, jsonify, request, send_from_directory
from itsdangerous import BadSignature, URLSafeSerializer

from portal import routes as PR

from . import core, nfe, servico, store
from .routes import _filiais, _local_cfg, _locais, _regras, ligado

bp_externo = Blueprint("agendamento_externo", __name__, url_prefix="/entrega")
_AQUI = os.path.dirname(os.path.abspath(__file__))


# ───────────────────────── códigos assinados ─────────────────────────
def _assinador(sal):
    return URLSafeSerializer(current_app.secret_key, salt="agendamento:" + sal, signer_kwargs={"digest_method": hashlib.sha256})


def codigo_do_link(codfornec, versao):
    return _assinador("link").dumps([int(codfornec), int(versao)])


def url_do_link(codfornec, versao):
    return f"{PR.url_base()}/entrega/{codigo_do_link(codfornec, versao)}"


def _ler_link(codigo):
    """codfornec do link, se a assinatura confere, a versão é a atual e o link está ligado."""
    try:
        cf, versao = _assinador("link").loads(codigo or "")
    except (BadSignature, ValueError, TypeError):
        return None
    atual = store.link(cf)
    return cf if atual and atual["ativo"] and atual["versao"] == versao else None


def codigo_do_passe(aid):
    return _assinador("passe").dumps(int(aid))


def endereco(codfilial):
    """Endereço de entrega da loja: o que o gestor de compras configurou; senão, o da empresa."""
    try:
        from negociacao import store as NS
        from negociacao.routes import ligado as neg
        if neg():
            e = (NS.config("enderecos") or {}).get(str(codfilial))
            if e:
                return e
    except Exception:                                              # noqa: BLE001
        pass
    return ", ".join(x for x in (os.getenv("EMPRESA_ENDERECO"), os.getenv("EMPRESA_BAIRRO"), os.getenv("EMPRESA_CIDADE")) if x) or None


def _abertos():
    return [l for l in _locais(_regras()) if l["configurado"] and l["ativo"]]


def _loc(codfilial):
    loc, erro = _local_cfg(codfilial)
    if erro:
        raise servico.Erro("Escolha a loja da entrega.")
    return loc


def corpo_xml():
    """O arquivo cru do corpo, sem passar do limite (o tamanho declarado é conferido antes de ler)."""
    if (request.content_length or 0) > nfe.MAX_BYTES:
        raise servico.Erro("Arquivo grande demais: anexe só o XML da nota.", 413)
    return request.stream.read(nfe.MAX_BYTES + 1)


# ───────────────────────── a API, igual nas duas portas ─────────────────────────
def _api_inicio(cods, quem):
    j = servico.inicio(cods, _abertos(), _regras(), endereco)
    for a in j["agendamentos"]:
        a["passe"] = f"{PR.url_base()}/entrega/passe/{codigo_do_passe(a['id'])}"
    return j


def _api_dias(cods, quem):
    a = request.args
    if a.get("troca"):                                             # trocar o horário: a carga é a que já está marcada
        ag = servico.do_fornecedor_ou_erro(cods, a.get("troca", type=int))
        return servico.dias_livres(_loc(ag["codfilial"]), ag["carga"], None, ag["id"])
    loc = _loc(a.get("local"))
    try:
        carga = core.validar_carga({"tipo": a.get("tipo"), "batida": a.get("batida") == "1", "paletes": a.get("paletes"),
                                    "volumes": a.get("volumes")})
    except ValueError as e:
        raise servico.Erro(str(e)) from None
    return servico.dias_livres(loc, carga, a.get("a_partir"))


def _corpo():
    b = request.get_json(silent=True)
    if not isinstance(b, dict):
        raise servico.Erro("Envio inválido.")
    return b


def _api_agendar(cods, quem):
    b = _corpo()
    return servico.agendar(cods, quem, _loc(b.get("local")), b)


def _api_trocar(cods, quem, aid):
    ag = servico.do_fornecedor_ou_erro(cods, aid)
    return servico.trocar(cods, quem, _loc(ag["codfilial"]), aid, _corpo().get("inicio"))


def _api_cancelar(cods, quem, aid):
    ag = servico.do_fornecedor_ou_erro(cods, aid)
    return servico.cancelar(cods, quem, _loc(ag["codfilial"]), aid)


def _api_nota(cods, quem, aid):
    ag = servico.do_fornecedor_ou_erro(cods, aid)
    return {"ok": True, "situacao": servico.anexar_nota(ag, corpo_xml(), quem)["situacao"]}


_API = (("/inicio", "GET", _api_inicio), ("/dias", "GET", _api_dias), ("/agendar", "POST", _api_agendar),
        ("/<int:aid>/trocar", "POST", _api_trocar), ("/<int:aid>/cancelar", "POST", _api_cancelar),
        ("/<int:aid>/nota", "POST", _api_nota))


def _registrar(bp, base, nome, acesso):
    """Pendura a API em `bp`. `acesso(**kw)` → (fornecedores permitidos, quem) ou levanta `servico.Erro`."""
    def criar(fn):
        def view(**kw):
            aid = {"aid": kw.pop("aid")} if "aid" in kw else {}
            try:
                return jsonify(fn(*acesso(**kw), **aid))
            except servico.Erro as e:
                return jsonify({"ok": False, "error": str(e), "sair": e.status == 401}), e.status
        return view
    for caminho, metodo, fn in _API:
        bp.add_url_rule(base + caminho, nome + fn.__name__, criar(fn), methods=[metodo])


def _pagina(base, voltar=""):
    with open(os.path.join(_AQUI, "entrega.html"), encoding="utf-8") as fh:
        html = fh.read()
    return Response(html.replace("/*BASE*/''", json.dumps(base), 1).replace("/*VOLTAR*/''", json.dumps(voltar), 1), mimetype="text/html")


# ── porta 1: o link do fornecedor ──
@bp_externo.before_request
def _guarda():
    if not ligado():
        return jsonify({"ok": False, "error": "Página não encontrada."}), 404
    if PR.estourou(request.method if request.method in ("GET", "POST") else "POST"):
        return jsonify({"ok": False, "error": "Muitas tentativas. Aguarde alguns minutos."}), 429
    if request.method == "POST" and PR._outro_site():
        return jsonify({"ok": False, "error": "Origem recusada."}), 403
    if not store.garantir():
        return jsonify({"ok": False, "error": "Indisponível agora. Tente em instantes."}), 503


bp_externo.after_request(PR._cabecalhos)


def _acesso_link(codigo):
    cf = _ler_link(codigo)
    if not cf:
        raise servico.Erro("Este link não vale mais. Peça outro ao mercado.", 404)
    if request.path.endswith("/inicio"):
        store.link_acessado(cf)
    return {cf}, {"id": None, "nome": "Fornecedor (link)", "email": None}


@bp_externo.route("/<codigo>")
def pagina_link(codigo):
    if not _ler_link(codigo):
        return Response("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Link sem validade</title>"
                        "<p style='font:16px system-ui;padding:32px;max-width:420px;margin:auto'><b>Este link não vale mais.</b><br>"
                        "O mercado gerou outro ou o desligou. Peça o novo a quem mandou este.</p>", 404, mimetype="text/html")
    return _pagina(f"/entrega/{codigo}/api")            # o código passou pela assinatura: só letras, números e . _ -


_registrar(bp_externo, "/<codigo>/api", "link", _acesso_link)


# ── porta 2: o Portal do Fornecedor ──
def _acesso_portal():
    if not ligado():
        raise servico.Erro("Não encontrado.", 404)
    ct = PR.contato_atual()
    if not ct:
        raise servico.Erro("Sua sessão terminou. Entre de novo pelo e-mail.", 401)
    if not store.garantir():
        raise servico.Erro("Indisponível agora. Tente em instantes.", 503)
    return PR.fornecedores_do_contato(), {"id": None, "nome": ct.get("nome") or ct["email"], "email": ct["email"]}


@PR.bp.route("/entregas")
def pagina_portal():
    if not ligado() or not PR.contato_atual():
        return Response("", 302, {"Location": "/fornecedor/"})
    return _pagina("/fornecedor/api/entregas", "/fornecedor/#pedidos")


_registrar(PR.bp, "/api/entregas", "entregas", _acesso_portal)


def _secao(contato):
    """O que o portal junta com os pedidos: os que faltam marcar e as entregas (marcadas e as dos últimos dias)."""
    if not store.garantir():
        return {"erro": True}
    j = servico.inicio([f["codfornec"] for f in contato.get("fornecedores") or []], _abertos(), _regras(), endereco)
    nomes = {f["codfornec"]: f["fornecedor"] for f in j["fornecedores"]}
    return {"a_marcar": len(j["pedidos"]),
            "pedidos": [{**{k: p[k] for k in ("numped", "codfornec", "local", "previsao")}, "fornecedor": nomes.get(p["codfornec"]),
                         "n_itens": len(p["itens"])} for p in j["pedidos"]],
            "entregas": [{k: a[k] for k in ("id", "codfornec", "fornecedor", "local", "inicio", "status", "status_rotulo", "pedidos",
                                            "pedidos_txt", "nota")} for a in j["agendamentos"]]}


PR.registrar_secao("agendamento", _secao, ligado)


# ───────────────────────── o passe do motorista ─────────────────────────
def _do_passe(codigo):
    try:
        ag = store.obter(int(_assinador("passe").loads(codigo or "")))
    except (BadSignature, ValueError, TypeError):
        return None
    return ag if ag and ag.get("codigo") and ag["codfilial"] in _filiais() else None


@bp_externo.route("/passe/<codigo>")
def passe(codigo):
    if not _do_passe(codigo):
        return Response("Passe não encontrado.", 404)
    return send_from_directory(_AQUI, "passe.html")


@bp_externo.route("/passe/<codigo>/dados")
def passe_dados(codigo):
    ag = _do_passe(codigo)
    if not ag:
        return jsonify({"ok": False, "error": "Passe não encontrado."}), 404
    regras = _regras()
    nome = next((l["nome"] for l in _locais(regras) if l["codfilial"] == ag["codfilial"]), "")
    c = ag.get("carga") or {}
    return jsonify({"ok": True, "empresa": servico.empresa(), "codigo": ag["codigo"], "fornecedor": ag["fornecedor"], "local": nome,
                    "endereco": endereco(ag["codfilial"]), "inicio": ag["inicio"], "doca": ag["doca"], "status": ag["status"],
                    "status_rotulo": core.STATUS.get(ag["status"]), "pedidos": ag.get("numpeds") or [], "pedidos_txt": ag.get("pedidos_txt"),
                    "carga": f"{c.get('volumes')} volumes" if c.get("batida") else f"{c.get('paletes')} paletes",
                    "tolerancia_min": regras["tolerancia_min"]})


@bp_externo.route("/passe/<codigo>/qr.svg")
def passe_qr(codigo):
    ag = _do_passe(codigo)
    if not ag:
        return Response("", 404)
    from reportlab.graphics import renderSVG
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    d = Drawing(220, 220)
    d.add(QrCodeWidget("AG:" + ag["codigo"], barWidth=220, barHeight=220, barLevel="M"))
    return Response(renderSVG.drawToString(d), mimetype="image/svg+xml")


@bp_externo.route("/passe/<codigo>/agenda.ics")
def passe_ics(codigo):
    """"Adicionar ao calendário" do celular."""
    ag = _do_passe(codigo)
    if not ag:
        return Response("", 404)

    def z(v):
        return core._dt(v).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def limpo(s):
        return " ".join(str(s or "").replace("\\", "").split()).replace(",", "\\,").replace(";", "\\;")
    ics = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//JOGA//Agendamento//PT", "BEGIN:VEVENT", f"UID:ag-{ag['codigo']}@joga",
                       f"DTSTAMP:{z(ag['criado_em'])}", f"DTSTART:{z(ag['inicio'])}", f"DTEND:{z(ag['fim'])}",
                       f"SUMMARY:{limpo('Entrega em ' + servico.empresa())}", f"LOCATION:{limpo(endereco(ag['codfilial']))}",
                       f"DESCRIPTION:{limpo('Código ' + ag['codigo'] + ' · doca ' + str(ag['doca']))}", "END:VEVENT", "END:VCALENDAR", ""])
    return Response(ics, mimetype="text/calendar", headers={"Content-Disposition": 'attachment; filename="entrega.ics"'})
