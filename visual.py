"""Visual novo (12/2026), ligado por instância com a env `VISUAL=novo`.

O mesmo código serve a Multpel e as demos. Sem a env, `ligar()` volta na primeira linha: nenhum
gancho é registrado e as páginas saem byte a byte como sempre. Com ela, cada página HTML ganha,
no fim do <head>, uma folha de estilo e um script que só mexem em cor, letra, espaço e ícone —
as telas, os filtros e os cliques continuam sendo os das próprias páginas.

Por que injetar em vez de editar as ~29 páginas: a aparência fica num lugar só (`static/visual/`),
dá para voltar atrás trocando a env, e página nova já nasce com o visual certo.

As páginas do FORNECEDOR têm CSP própria (`style-src 'unsafe-inline'`, sem 'self'), que recusa
folha externa. Nelas o CSS vai embutido, em vez de afrouxar a política de segurança.
"""
import hashlib
import os
import re
from html import escape

from flask import request

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'visual')
_FONTES_GOOGLE = re.compile(r'[ \t]*<link[^>]+fonts\.(?:googleapis|gstatic)\.com[^>]*>\r?\n?', re.I)
_HTML = re.compile(r'<html\b', re.I)
_FIM_HEAD = re.compile(r'</head\s*>', re.I)
# Páginas sem `tema.css`: têm paleta própria e recebem a folha `externo.css`.
_COM_TEMA = 'static/tema.css'


def ligado():
    return os.getenv('VISUAL', '').strip().lower() == 'novo'


def _ler(nome):
    with open(os.path.join(_DIR, nome), encoding='utf-8') as f:
        return f.read()


def _versao(nome):
    with open(os.path.join(_DIR, nome), 'rb') as f:
        return hashlib.sha1(f.read()).hexdigest()[:10]


def aplicar(html, rota, inline=False):
    """Devolve a página com o visual novo. `rota` vira `data-rota` no <html>, para o CSS saber
    em que tela está; nas páginas do fornecedor ela não vai (o endereço contém o código do link)."""
    if 'data-visual=' in html or not _FIM_HEAD.search(html):
        return html
    html = _FONTES_GOOGLE.sub('', html)
    com_tema = _COM_TEMA in html
    if com_tema and not inline:
        marca = f'<html data-visual="novo" data-rota="{escape(rota, quote=True)}"'
        extra = (
            '<link rel="preload" as="font" type="font/woff2" crossorigin href="/static/visual/archivo.woff2">\n'
            f'<link rel="stylesheet" href="/static/visual/novo.css?v={_versao("novo.css")}">\n'
            f'<script src="/static/visual/novo.js?v={_versao("novo.js")}"></script>\n')
    else:
        marca = '<html data-visual="novo"' + (' data-tela="campo"' if rota.endswith('/pesquisa') else '')
        extra = f'<style>\n{_ler("externo.css")}</style>\n'
    html = _HTML.sub(lambda _: marca, html, count=1)
    return _FIM_HEAD.sub(lambda m: extra + m.group(0), html, count=1)


def ligar(app):
    if not ligado():
        return False

    @app.before_request
    def _visual_sem_304():
        # A página é um arquivo que não mudou, então o navegador receberia "304, use a sua cópia" —
        # e a cópia dele é a do visual anterior. Só para páginas; JS, CSS e imagem seguem com cache.
        if request.method == 'GET' and 'text/html' in (request.headers.get('Accept') or ''):
            for k in ('HTTP_IF_NONE_MATCH', 'HTTP_IF_MODIFIED_SINCE'):
                request.environ.pop(k, None)

    @app.after_request
    def _visual_novo(resp):
        # Nunca derruba a página: qualquer falha devolve a resposta original.
        try:
            if resp.mimetype != 'text/html' or resp.status_code in (204, 304) or request.method == 'HEAD':
                return resp
            if 'attachment' in (resp.headers.get('Content-Disposition') or '').lower():
                return resp
            resp.direct_passthrough = False
            antes = resp.get_data(as_text=True)
            inline = 'Content-Security-Policy' in resp.headers
            depois = aplicar(antes, request.path, inline=inline)
            if depois != antes:
                resp.set_data(depois)
                resp.headers.pop('ETag', None)
                resp.headers.pop('Last-Modified', None)
        except Exception as e:                                     # noqa: BLE001
            app.logger.warning('visual novo: página servida sem ele (%s)', e)
        return resp

    return True
