"""Gate do alerta de modelo do Power BI que não atualizou. Nenhum teste envia e-mail de verdade."""
import json
from datetime import datetime, timedelta

import pytest

import alerta_bi as ab

TODOS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
AGENDA = {'enabled': True, 'days': TODOS, 'times': ['06:00', '12:00', '15:00']}
AGORA = datetime(2026, 3, 10, 14, 0, tzinfo=ab.BRT)            # 14h BRT = 17h UTC
TIPO = json.dumps({'errorDescription': "Type mismatch. for table '<oii>TAB</oii>' column '<oii>COL</oii>'. "
                                       "unable to convert the value '1.2-3' from"})


def r(ini, fim, status, erro=None):
    return {'startTime': f'2026-03-10T{ini}:00.1Z', 'endTime': f'2026-03-10T{fim}:00.12Z' if fim else None,
            'status': status, 'serviceExceptionJson': erro}


OK12 = r('15:00', '15:30', 'Completed')
FALHA12 = r('15:00', '15:15', 'Failed', TIPO)
OK06 = r('09:00', '10:10', 'Completed')


def test_tudo_certo_nao_avisa():
    a = ab.avaliar([OK12, OK06], AGENDA, AGORA)
    assert a['tipo'] is None and ab.decidir(a, {}, AGORA) is None


def test_falha_explica_tabela_e_guarda_a_ultima_boa():
    a = ab.avaliar([FALHA12, OK06], AGENDA, AGORA)
    assert a['tipo'] == 'falha' and 'TAB' in a['que'] and 'COL' in a['que'] and '1.2-3' in a['que']
    assert a['ultima_ok'].strftime('%H:%M') == '07:10'          # BRT, não UTC


def test_em_andamento_nao_conta_como_falha():
    rodando = r('16:50', None, 'Unknown')
    assert ab.avaliar([rodando, OK12], AGENDA, AGORA)['tipo'] is None


def test_agendamento_desligado_com_e_sem_falha():
    off = {**AGENDA, 'enabled': False}
    assert ab.avaliar([OK12], off, AGORA)['tipo'] == 'desligado'
    assert ab.avaliar([FALHA12], off, AGORA)['tipo'] == 'falha_desligado'


def test_horario_perdido_so_depois_da_tolerancia():
    assert ab.avaliar([OK06], AGENDA, AGORA)['tipo'] == 'nao_rodou'
    assert ab.avaliar([OK06], AGENDA, AGORA.replace(hour=13))['tipo'] is None


def test_avisa_uma_vez_lembra_no_dia_seguinte_e_avisa_a_volta():
    ruim, bom = ab.avaliar([FALHA12], AGENDA, AGORA), ab.avaliar([OK12], AGENDA, AGORA)
    assert ab.decidir(ruim, {}, AGORA) == 'problema'
    est = {'tipo': 'falha', 'avisado_em': AGORA.isoformat()}
    assert ab.decidir(ruim, est, AGORA + timedelta(minutes=15)) is None
    assert ab.decidir(ruim, est, AGORA + timedelta(days=1)) == 'lembrete'
    assert ab.decidir(bom, est, AGORA) == 'normalizou'


def test_problema_que_ja_existia_ao_ligar_fica_quieto_ate_acabar():
    ruim, bom = ab.avaliar([FALHA12], AGENDA, AGORA), ab.avaliar([OK12], AGENDA, AGORA)
    assert ab.decidir(ruim, {}, AGORA, primeira=True) == 'silenciar'
    est = {'tipo': 'falha', 'avisado_em': AGORA.isoformat(), 'silencioso': True}
    assert ab.decidir(ruim, est, AGORA + timedelta(days=3)) is None      # sem lembrete
    assert ab.decidir(bom, est, AGORA) == 'limpar'                       # sem "voltou"
    assert ab.decidir(ruim, {}, AGORA) == 'problema'                     # o próximo avisa
    assert ab.decidir(bom, {}, AGORA, primeira=True) is None


def test_refresh_disabled_e_depois_nada_conta_como_nao_rodou():
    """Caso real do Estoque (20/12/2026): o Power BI registrou um 'Disabled' sem tentativa e parou."""
    desligado = r('09:04', '09:04', 'Disabled')
    a = ab.avaliar([desligado, OK06], AGENDA, AGORA)
    assert a['tipo'] == 'nao_rodou' and a['ultima_ok'].strftime('%H:%M') == '07:10'


@pytest.mark.parametrize('erro,trecho', [
    ('{"errorDescription": "Oracle: ORA-01013: cancelado"}', 'ORA-01013'),
    ('{"errorDescription": "Oracle: ORA-12541: sem listener"}', 'ORA-12541'),
    ('{"errorDescription": "DM_GWPipeline_Gateway_Offline"}', 'gateway'),
    (None, 'não informou'), ('texto solto', 'texto solto'),
])
def test_explicar(erro, trecho):
    assert trecho in ab.explicar(erro)[0]


def test_email_escapa_o_texto_que_vem_do_banco():
    a = {**ab.avaliar([FALHA12], AGENDA, AGORA), 'que': '<script>x</script>'}
    assert '<script>' not in ab.montar('problema', 'RCA', 'o Comercial', a, AGORA)[1]


def test_destinatarios():
    assert ab.destinatarios(' a@x.com; B@y.com,a@x.com ') == ['a@x.com', 'b@y.com']
    assert ab.destinatarios('') == []


@pytest.fixture
def srv(monkeypatch, clean_redis):
    import server
    enviados = []

    class Resp:
        def __init__(self, j): self.j = j
        def raise_for_status(self): pass
        def json(self): return self.j

    hist = {'v': [FALHA12, OK06]}
    monkeypatch.setattr(server.requests, 'get', lambda url, **k: Resp(
        {**AGENDA, 'enabled': True} if url.endswith('refreshSchedule') else {'value': hist['v']}))
    monkeypatch.setattr(server, 'get_token_cached', lambda: 't')
    monkeypatch.setattr(server, '_log_background', lambda *a, **k: None)
    monkeypatch.setattr(server.resend.Emails, 'send', lambda p: enviados.append(p))
    monkeypatch.setattr(server.resend, 'api_key', 'fake')
    monkeypatch.setattr(server, 'CRON_HABILITADO', True)
    monkeypatch.setitem(server.CONFIG, 'data_source', 'powerbi')
    monkeypatch.setenv('ALERTA_BI_PARA', 'a@x.com,b@y.com')
    monkeypatch.setenv('MODULOS', 'comercial,compras')
    monkeypatch.setattr(server, '_ALERTA_BI_MEM', {})
    # app já ligado há tempo: a primeira olhada (que silencia problema velho) tem teste próprio
    monkeypatch.setattr(server, '_ALERTA_BI_VISTOS', {'RCA', 'Estoque', 'META'})
    # "agora" é o relógio real: tolerância enorme tira o horário perdido da conta destes testes
    monkeypatch.setattr(ab, '_ultimo_horario', lambda *a: None)
    return server, enviados, hist


def test_job_envia_uma_vez_por_modelo_e_avisa_a_volta(srv):
    server, enviados, hist = srv
    server._verificar_refresh_bi()
    server._verificar_refresh_bi()
    assert len(enviados) == 3 and enviados[0]['to'] == ['a@x.com', 'b@y.com']
    hist['v'] = [OK12]
    server._verificar_refresh_bi()
    assert len(enviados) == 6 and 'voltou' in enviados[-1]['subject']


def test_ao_subir_versao_nova_problema_velho_nao_manda_email(srv, monkeypatch):
    server, enviados, hist = srv
    monkeypatch.setattr(server, '_ALERTA_BI_VISTOS', set())             # app acabou de ligar
    server._verificar_refresh_bi()
    server._verificar_refresh_bi()
    assert enviados == []
    hist['v'] = [OK12]                                                   # resolveram: sem "voltou"
    server._verificar_refresh_bi()
    assert enviados == []
    hist['v'] = [r('16:00', '16:20', 'Failed', TIPO), OK12]              # problema novo: avisa
    server._verificar_refresh_bi()
    assert len(enviados) == 3 and 'não atualizou' in enviados[0]['subject']


def test_envio_que_falha_e_tentado_de_novo(srv, monkeypatch):
    server, enviados, _ = srv
    bom = server.resend.Emails.send
    def quebra(p): raise RuntimeError('fora do ar')
    monkeypatch.setattr(server.resend.Emails, 'send', quebra)
    server._verificar_refresh_bi()
    monkeypatch.setattr(server.resend.Emails, 'send', bom)
    server._verificar_refresh_bi()
    assert len(enviados) == 3


@pytest.mark.parametrize('trava', ['env', 'cron', 'demo'])
def test_travas_nao_enviam(srv, monkeypatch, trava):
    server, enviados, _ = srv
    if trava == 'env': monkeypatch.setenv('ALERTA_BI_PARA', '')
    if trava == 'cron': monkeypatch.setattr(server, 'CRON_HABILITADO', False)
    if trava == 'demo': monkeypatch.setitem(server.CONFIG, 'data_source', 'postgres')
    server._verificar_refresh_bi()
    assert enviados == []
