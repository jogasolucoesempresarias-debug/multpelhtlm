"""Visual novo por instância (`VISUAL=novo`): desligado não muda um byte; ligado só veste a página."""
import pathlib
import re

import flask
import pytest

import visual

RAIZ = pathlib.Path(__file__).resolve().parent.parent
PAGINAS = sorted(p for p in [*RAIZ.glob('*.html'), *RAIZ.glob('estoque/*.html'),
                             *RAIZ.glob('negociacao/*.html'), *RAIZ.glob('agendamento/*.html')])


def _app():
    app = flask.Flask('visual_teste', static_folder=None)

    @app.get('/tela')
    def tela():
        return flask.send_from_directory(str(RAIZ), 'carteira.html')

    @app.get('/fornecedor/x')
    def fornecedor():
        r = flask.make_response('<html lang="pt-BR"><head><title>x</title></head><body>oi</body></html>')
        r.headers['Content-Security-Policy'] = "style-src 'unsafe-inline'"
        return r

    @app.get('/api/x')
    def api():
        return {'html': '<html><head></head></html>'}

    @app.get('/anexo')
    def anexo():
        return flask.Response('<html><head></head></html>', mimetype='text/html',
                              headers={'Content-Disposition': 'attachment; filename=a.html'})
    return app


@pytest.fixture
def ligado(monkeypatch):
    monkeypatch.setenv('VISUAL', 'novo')
    app = _app()
    assert visual.ligar(app) is True
    return app.test_client()


@pytest.mark.parametrize('valor', [None, '', 'antigo', '0'])
def test_desligado_nao_registra_nada_e_a_pagina_sai_igual(monkeypatch, valor):
    monkeypatch.delenv('VISUAL', raising=False)
    if valor is not None:
        monkeypatch.setenv('VISUAL', valor)
    app = _app()
    assert visual.ligar(app) is False
    assert not app.before_request_funcs and not app.after_request_funcs
    r = app.test_client().get('/tela')
    assert r.data == (RAIZ / 'carteira.html').read_bytes()
    assert r.headers.get('ETag')                       # o cache de sempre continua


def test_ligado_so_acrescenta_no_head(ligado):
    html = ligado.get('/tela').get_data(as_text=True)
    assert '<html data-visual="novo" data-rota="/tela"' in html
    assert re.search(r'/static/visual/novo\.css\?v=\w{10}', html) and '/static/visual/novo.js?v=' in html
    original = (RAIZ / 'carteira.html').read_text(encoding='utf-8').replace('\r\n', '\n')
    corpo = lambda h: h.replace('\r\n', '\n').split('</head>', 1)[1]   # noqa: E731
    assert corpo(html) == corpo(original)              # o que a tela FAZ não muda


def test_ligado_nao_devolve_a_copia_antiga_do_navegador(ligado):
    etag = 'W/"qualquer"'
    r = ligado.get('/tela', headers={'Accept': 'text/html', 'If-None-Match': etag})
    assert r.status_code == 200 and 'ETag' not in r.headers


def test_pagina_do_fornecedor_recebe_css_embutido_e_sem_o_endereco(ligado):
    r = ligado.get('/fornecedor/x')
    html = r.get_data(as_text=True)
    assert '<style>' in html and '/static/visual/novo.css' not in html
    assert 'data-rota' not in html                     # o endereço carrega o código do link
    assert r.headers['Content-Security-Policy'] == "style-src 'unsafe-inline'"


def test_api_e_anexo_nao_sao_tocados(ligado):
    assert ligado.get('/api/x').get_json() == {'html': '<html><head></head></html>'}
    assert ligado.get('/anexo').data == b'<html><head></head></html>'


@pytest.mark.parametrize('pagina', PAGINAS, ids=lambda p: p.name)
def test_toda_pagina_do_app_aceita_o_visual(pagina):
    html = pagina.read_text(encoding='utf-8')
    if '</head>' not in html.lower():
        pytest.skip('fragmento, não é página')
    novo = visual.aplicar(html, '/x')
    assert 'data-visual="novo"' in novo and 'fonts.googleapis.com' not in novo
    assert visual.aplicar(novo, '/x') == novo          # aplicar duas vezes não duplica


def test_script_do_visual_nao_mexe_em_comportamento():
    js = (RAIZ / 'static/visual/novo.js').read_text(encoding='utf-8')
    for proibido in ("addEventListener('click", 'onclick', 'fetch(', 'XMLHttpRequest', 'localStorage.setItem',
                     'preventDefault'):
        assert proibido not in js, proibido


def test_so_as_demos_ligam_o_visual():
    for arq in RAIZ.glob('docker-compose*.yml'):
        texto = arq.read_text(encoding='utf-8')
        assert ('VISUAL: "novo"' in texto) == ('demo' in arq.name), arq.name
