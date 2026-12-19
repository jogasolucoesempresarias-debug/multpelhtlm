"""Portal do Fornecedor — `/fornecedor/` (PLANO-COTACOES §3).

O vendedor digita o e-mail, recebe um link que vale 15 minutos e serve uma vez, toca em "Entrar" e
fica com uma sessão PRÓPRIA do portal (cookie `joga_fornecedor`, só no caminho `/fornecedor`).

⚠️ Porta aberta a quem não tem login do app. Por isso:
- existe só com um módulo que a usa ligado (Negociação ou Agendamento): 404 antes de tudo;
- a resposta ao "enviar link" é SEMPRE a mesma (não revela quem é cliente de quem) e o e-mail sai
  em segundo plano (o tempo de resposta também não revela);
- o link de entrada abre uma página com o botão "Entrar" — o GET não gasta o link (antivírus de
  e-mail que abre os links sozinho não queima o acesso do vendedor); quem gasta é o POST;
- NUNCA cria a sessão do app (`server._sessao_expira` pula `/fornecedor`): fornecedor não vira usuário;
- POST de outro site é recusado (Origin diferente do host) — o cookie é Lax, isto é a segunda tranca;
- limite de tentativas por IP (último X-Forwarded-For, o do nosso proxy) e por e-mail;
- cabeçalhos no-store, noindex, no-referrer, frame DENY e CSP — o pacote da página da cotação;
- cada módulo registra o que o vendedor vê (`registrar_secao`) e checa que o fornecedor pedido é
  um dos do contato (`fornecedores_do_contato`) — ninguém vê dado de outro fornecedor.
"""
import os
import re
import threading
import time
from collections import deque
from functools import wraps
from urllib.parse import urlparse

from flask import Blueprint, g, jsonify, make_response, request, send_from_directory

from . import store

bp = Blueprint("portal_fornecedor", __name__, url_prefix="/fornecedor")
_DIR = os.path.dirname(os.path.abspath(__file__))
COOKIE = "joga_fornecedor"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# módulos penduram aqui o que aparece no início do vendedor: nome → (função(contato) → dict, ligado())
SECOES = {}


def registrar_secao(nome, fn, ligado_fn):
    SECOES[nome] = (fn, ligado_fn)


def _mods():
    return [m.strip() for m in os.getenv("MODULOS", "comercial,compras").split(",") if m.strip()]


def ligado():
    """Há um módulo que usa o portal? (Negociação exige o Compras, como no `negociacao.ligado`.)"""
    m = _mods()
    return ("negociacao" in m and "compras" in m) or "agendamento" in m


def _producao():
    return os.getenv("FLASK_ENV", "").lower() == "production"


# ───────────────────────── freio de tentativas ─────────────────────────
_LIMITES = {"GET": (240, 600), "POST": (60, 600), "entrar": (10, 900), "email": (3, 900)}
_VISTOS = {}
_TRAVA = threading.Lock()


def _ip():
    xff = request.headers.get("X-Forwarded-For", "")
    return (xff.split(",")[-1].strip() if xff else request.remote_addr) or "?"


def estourou(balde, chave=None):
    lim, janela = _LIMITES[balde]
    agora, k = time.time(), (balde, chave or _ip())
    with _TRAVA:
        fila = _VISTOS.setdefault(k, deque())
        while fila and agora - fila[0] > janela:
            fila.popleft()
        if len(fila) >= lim:
            return True
        fila.append(agora)
        if len(_VISTOS) > 20000:
            for kk in [kk for kk, f in _VISTOS.items() if not f or agora - f[-1] > 900]:
                _VISTOS.pop(kk, None)
    return False


def _outro_site():
    """POST vindo de página de outro site? (Origin presente e com host diferente do nosso.)"""
    org = request.headers.get("Origin")
    if not org:
        return False
    return urlparse(org).netloc != request.host


@bp.before_request
def _guarda():
    if not ligado():
        return jsonify({"ok": False, "error": "Página não encontrada."}), 404
    if estourou(request.method if request.method in ("GET", "POST") else "POST"):
        return jsonify({"ok": False, "error": "Muitas tentativas. Aguarde alguns minutos."}), 429
    if request.method == "POST" and _outro_site():
        return jsonify({"ok": False, "error": "Origem recusada."}), 403
    if not store.garantir():
        return jsonify({"ok": False, "error": "Indisponível agora. Tente em instantes."}), 503


@bp.after_request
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


# ───────────────────────── sessão do portal ─────────────────────────

def contato_atual():
    if "portal_contato" not in g:
        g.portal_contato = store.sessao_contato(request.cookies.get(COOKIE))
    return g.portal_contato


def exige_contato(fn):
    @wraps(fn)
    def _f(*a, **kw):
        if not contato_atual():
            return jsonify({"ok": False, "error": "Sua sessão terminou. Entre de novo pelo e-mail.", "sair": True}), 401
        return fn(*a, **kw)
    return _f


def fornecedores_do_contato():
    ct = contato_atual() or {}
    return {int(f["codfornec"]) for f in ct.get("fornecedores") or []}


def empresa():
    return os.getenv("EMPRESA_RAZAO", "").strip() or "Comprador"


def url_base():
    """Esquema + host como o vendedor vê (atrás do Traefik o esquema real vem no X-Forwarded-Proto)."""
    proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "https").split(",")[0].strip()
    return f"{proto}://{request.host}"


# ───────────────────────── páginas ─────────────────────────

@bp.route("/")
def pagina():
    return send_from_directory(_DIR, "portal.html")


@bp.route("/entrar/<codigo>")
def pagina_link(codigo):
    """Só a página com o botão "Entrar": abrir o link NÃO o gasta."""
    return send_from_directory(_DIR, "portal.html")


# ───────────────────────── entrar ─────────────────────────

def _mandar_link(para, nome, url):
    from html import escape
    from envio_email import enviar
    emp = escape(empresa())
    html = (f"<p>Olá{', ' + escape(nome.split()[0].title()) if nome else ''},</p>"
            f"<p>Para entrar no portal de fornecedores da <b>{emp}</b>, toque no botão:</p>"
            f'<p><a href="{url}" style="display:inline-block;background:#1f6feb;color:#fff;padding:12px 22px;'
            f'border-radius:8px;text-decoration:none;font-weight:bold">Entrar no portal</a></p>'
            f"<p style=\"color:#666\">O link vale {store.LINK_MINUTOS} minutos e serve uma vez. "
            "Se não foi você que pediu, ignore este e-mail.</p>")
    ok, info = enviar(para, f"Seu acesso ao portal de fornecedores — {emp}", html)
    if not ok:
        print(f"[portal] link não enviado: {info}")


def em_segundo_plano(fn, *args):
    """O e-mail sai sem segurar a resposta (o tempo dela não pode revelar se o e-mail é cadastrado)."""
    threading.Thread(target=fn, args=args, daemon=True).start()


@bp.route("/api/entrar", methods=["POST"])
def api_entrar():
    b = request.get_json(silent=True) or {}
    email = store.email_norm(b.get("email"))[:200]
    if not _EMAIL_RE.match(email):
        return jsonify({"ok": False, "error": "Digite um e-mail válido."}), 400
    if estourou("entrar"):
        return jsonify({"ok": False, "error": "Muitas tentativas. Aguarde alguns minutos."}), 429
    resposta = {"ok": True, "mensagem": "Se este e-mail estiver cadastrado, enviamos o link de entrada. "
                                        f"Ele vale {store.LINK_MINUTOS} minutos."}
    if estourou("email", email):                     # mesmo e-mail pedindo demais: não manda, responde igual
        return jsonify(resposta)
    codigo, ct = store.link_criar(email)
    if codigo:
        url = f"{url_base()}/fornecedor/entrar/{codigo}"
        em_segundo_plano(_mandar_link, ct["email"], ct.get("nome"), url)
    return jsonify(resposta)


@bp.route("/api/link/<codigo>")
def api_link(codigo):
    """A página do link pergunta se ele ainda serve (para dizer "vencido" antes do toque)."""
    return jsonify({"ok": True, "valido": store.link_valido(codigo), "empresa": empresa()})


@bp.route("/api/entrar/<codigo>", methods=["POST"])
def api_entrar_link(codigo):
    sessao = store.link_usar(codigo)
    if not sessao:
        return jsonify({"ok": False, "error": "Este link venceu ou já foi usado. Peça outro com o seu e-mail."}), 410
    resp = make_response(jsonify({"ok": True}))
    resp.set_cookie(COOKIE, sessao, max_age=store.SESSAO_HORAS * 3600, httponly=True, secure=_producao(),
                    samesite="Lax", path="/fornecedor")
    return resp


@bp.route("/api/sair", methods=["POST"])
def api_sair():
    store.sessao_encerrar(request.cookies.get(COOKIE))
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie(COOKIE, path="/fornecedor")
    return resp


@bp.route("/api/inicio")
@exige_contato
def api_inicio():
    ct = contato_atual()
    secoes = {}
    for nome, (fn, lig) in SECOES.items():
        if lig():
            try:
                secoes[nome] = fn(ct)
            except Exception as e:                                 # noqa: BLE001
                print(f"[portal] seção {nome} falhou: {e}")
                secoes[nome] = {"erro": True}
    return jsonify({"ok": True, "empresa": empresa(), "nome": ct.get("nome"), "email": ct["email"],
                    "fornecedores": ct["fornecedores"], "secoes": secoes})
