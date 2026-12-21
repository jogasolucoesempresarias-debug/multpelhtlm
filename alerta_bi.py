"""Alerta por e-mail quando um modelo do Power BI que o app lê não atualiza.

Regra pura: recebe o histórico e o agendamento que a API devolve e diz se há problema. Quem busca
na API, guarda o estado e envia é o `server.py` (`_verificar_refresh_bi`).

Três situações, nesta ordem:
  falha       → a última atualização que terminou deu erro
  desligado   → o agendamento está desativado (o Power BI desliga sozinho após 4 falhas seguidas)
  nao_rodou   → passou do horário agendado e nenhuma atualização começou

Avisa quando o problema começa, repete 1x por dia enquanto durar e avisa quando normaliza.
Destinatários só na env ALERTA_BI_PARA (o repositório é público); vazia = alerta desligado.
"""
import html
import json
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

BRT = ZoneInfo('America/Sao_Paulo')
TOLERANCIA = timedelta(minutes=90)      # o Power BI pode começar bem depois do horário marcado
ADIANTADO = timedelta(minutes=10)
REPETIR = timedelta(hours=23, minutes=50)
_DIAS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def _data(s):
    if not s:
        return None
    return datetime.fromisoformat(s.replace('Z', '').split('.')[0]).replace(tzinfo=timezone.utc).astimezone(BRT)


def _fmt(d):
    return d.strftime('%d/%m/%Y às %H:%M') if d else 'sem registro'


def destinatarios(texto):
    """'a@x.com; b@y.com' → lista sem repetição."""
    vistos = []
    for e in re.split(r'[;,\s]+', texto or ''):
        if '@' in e and e.lower() not in vistos:
            vistos.append(e.lower())
    return vistos


def _ultimo_horario(agenda, agora):
    """Último horário agendado que já deveria ter começado (descontada a tolerância)."""
    limite = agora - TOLERANCIA
    dias, horas = agenda.get('days') or [], agenda.get('times') or []
    for atras in range(8):
        dia = (limite - timedelta(days=atras)).date()
        if _DIAS[dia.weekday()] not in dias:
            continue
        for h in sorted(horas, reverse=True):
            hh, mm = h.split(':')[:2]
            d = datetime(dia.year, dia.month, dia.day, int(hh), int(mm), tzinfo=BRT)
            if d <= limite:
                return d
    return None


def explicar(erro):
    """Texto técnico do Power BI → (o que aconteceu, o que fazer)."""
    try:
        txt = json.loads(erro).get('errorDescription') or erro
    except (TypeError, ValueError, AttributeError):
        txt = erro or ''
    txt = re.sub(r'</?oii>|<\\/oii>', '', str(txt))
    baixo = txt.lower()
    if 'type mismatch' in baixo:
        m = re.search(r"table '([^']+)' column '([^']+)'", txt)
        v = re.search(r"convert the value '([^']*)'", txt)
        onde = f" (tabela {m.group(1)}, coluna {m.group(2)})" if m else ''
        valor = f" Valor recebido: {v.group(1)}." if v else ''
        return (f"O banco enviou um dado em formato diferente do que o modelo espera{onde}.{valor}",
                "Corrigir o cadastro na origem, ou abrir o arquivo .pbix oficial no Power BI Desktop, "
                "atualizar e publicar de novo.")
    if 'ora-01013' in baixo:
        return ("O Oracle cancelou a consulta antes de ela terminar (ORA-01013).",
                "Verificar no servidor Oracle e no gateway o tempo limite e as rotinas que rodam no "
                "mesmo horário.")
    ora = re.search(r'ORA-\d{5}[^\\\r\n"]*', txt)
    if ora:
        return (f"O banco Oracle devolveu um erro: {ora.group(0)[:200]}", "Verificar o banco Oracle.")
    if 'credential' in baixo or 'accessunauthorized' in baixo:
        return ("O Power BI não conseguiu entrar na fonte de dados com as credenciais cadastradas.",
                "Atualizar as credenciais nas configurações do modelo no Power BI.")
    if 'gateway' in baixo:
        return ("O Power BI não conseguiu ler os dados pelo gateway.",
                "Verificar se o servidor do gateway está ligado, com internet e com o serviço rodando.")
    return (f"O Power BI informou: {txt[:300]}" if txt else "O Power BI não informou o motivo.",
            "Ver o histórico de atualização do modelo no Power BI.")


def avaliar(historico, agenda, agora):
    """→ {'tipo', 'que', 'fazer', 'quando', 'ultima_ok'}; tipo None = tudo certo."""
    terminadas = [r for r in historico if r.get('endTime') and r.get('status') in ('Completed', 'Failed')]
    terminadas.sort(key=lambda r: r['endTime'], reverse=True)
    ok = next((r for r in terminadas if r['status'] == 'Completed'), None)
    out = {'tipo': None, 'que': '', 'fazer': '', 'quando': None,
           'ultima_ok': _data(ok['endTime']) if ok else None}
    falhou = bool(terminadas) and terminadas[0]['status'] == 'Failed'
    if falhou:
        que, fazer = explicar(terminadas[0].get('serviceExceptionJson'))
        out.update(tipo='falha', que=que, fazer=fazer, quando=_data(terminadas[0]['endTime']))
    if agenda.get('enabled') is False:
        religar = "Religar a atualização agendada nas configurações do modelo no Power BI."
        if falhou:
            out.update(tipo='falha_desligado', fazer=f"{out['fazer']} Depois: {religar}",
                       que=f"{out['que']} A atualização agendada também está desligada.")
        else:
            out.update(tipo='desligado', que="A atualização agendada está desligada.", fazer=religar)
        return out
    if falhou or not agenda.get('enabled'):
        return out
    previsto = _ultimo_horario(agenda, agora)
    inicios = [_data(r.get('startTime')) for r in historico if r.get('startTime')]
    if previsto and not any(i >= previsto - ADIANTADO for i in inicios):
        out.update(tipo='nao_rodou', quando=previsto,
                   que=f"A atualização prevista para {_fmt(previsto)} não começou.",
                   fazer="Verificar o agendamento do modelo e o gateway no Power BI.")
    return out


def decidir(aval, estado, agora, primeira=False):
    """→ 'problema' | 'lembrete' | 'normalizou' | 'silenciar' | 'limpar' | None, comparando com o
    último aviso enviado.

    `primeira` = primeira olhada neste modelo desde que o app ligou. Problema que já existia nessa
    hora e nunca foi avisado vira 'silenciar': guarda sem enviar, para que subir uma versão nova não
    dispare e-mail de coisa velha. Esse problema não manda lembrete nem "voltou"; quando acaba,
    'limpar' apaga o registro, também sem e-mail. O próximo problema avisa normalmente."""
    estado = estado or {}
    anterior = estado.get('tipo')
    if estado.get('silencioso'):
        return None if aval['tipo'] else 'limpar'
    if not aval['tipo']:
        return 'normalizou' if anterior else None
    if not anterior and primeira:
        return 'silenciar'
    if aval['tipo'] != anterior:
        return 'problema'
    if agora - datetime.fromisoformat(estado['avisado_em']) >= REPETIR:
        return 'lembrete'
    return None


def montar(acao, nome, usado_em, aval, agora):
    """→ (assunto, html) do e-mail."""
    if acao == 'normalizou':
        assunto = f"[Power BI Multpel] {nome} voltou a atualizar"
        abertura = f"O modelo <b>{html.escape(nome)}</b> do Power BI voltou a atualizar normalmente."
        linhas = [('Última atualização concluída', _fmt(aval['ultima_ok']))]
    else:
        ainda = 'ainda não atualizou' if acao == 'lembrete' else 'não atualizou'
        assunto = f"[Power BI Multpel] {nome} {ainda}"
        abertura = (f"O modelo <b>{html.escape(nome)}</b> do Power BI {ainda}. Até ser resolvido, "
                    f"{html.escape(usado_em)} mostra os dados da última atualização concluída.")
        linhas = [('O que aconteceu', aval['que']), ('O que fazer', aval['fazer']),
                  ('Quem resolve', 'TI da Multpel (Winthor, Oracle, gateway e Power BI)'),
                  ('Ocorrência', _fmt(aval['quando'] or agora)),
                  ('Última atualização concluída', _fmt(aval['ultima_ok']))]
    tabela = ''.join(
        f'<tr><td style="padding:8px 14px 8px 0;color:#555;vertical-align:top;white-space:nowrap">{r}</td>'
        f'<td style="padding:8px 0">{html.escape(v)}</td></tr>' for r, v in linhas)
    corpo = (f'<div style="font-family:Arial,sans-serif;font-size:14px;color:#222;max-width:640px">'
             f'<p>{abertura}</p><table style="border-collapse:collapse;font-size:14px">{tabela}</table>'
             f'<p style="color:#777;font-size:12px;margin-top:20px">Aviso automático. O painel apenas lê '
             f'os modelos do Power BI da Multpel; a atualização dos dados acontece no ambiente da '
             f'Multpel.</p></div>')
    return assunto, corpo
