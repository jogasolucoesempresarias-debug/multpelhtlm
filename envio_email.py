"""Envio de e-mail transacional pelo Resend (a mesma conta dos relatórios agendados).

Usado pelos módulos opcionais (pedido da cotação ao fornecedor, link de entrada do Portal do
Fornecedor). Regras:
- sem `RESEND_API_KEY` NÃO envia (devolve o motivo; quem chama mostra "não saiu" e deixa reenviar);
- em teste (`PYTEST_CURRENT_TEST`) NUNCA envia, mesmo com a chave real carregada do `.env`;
- nunca levanta: devolve (ok, id_da_mensagem_ou_motivo).
"""
import base64
import os


def enviar(para, assunto, html, anexos=(), sem_para="destinatário sem e-mail"):
    chave = os.getenv("RESEND_API_KEY", "").strip()
    if not chave:
        return False, "envio de e-mail não configurado (RESEND_API_KEY)"
    if not para:
        return False, sem_para
    if os.getenv("PYTEST_CURRENT_TEST"):
        return False, "teste: e-mail não enviado"
    try:
        import resend
        resend.api_key = chave
        msg = {"from": os.getenv("RESEND_FROM", "onboarding@resend.dev"), "to": [para], "subject": assunto, "html": html}
        if anexos:
            msg["attachments"] = [{"filename": fn, "content": base64.b64encode(b).decode()} for fn, b in anexos]
        resp = resend.Emails.send(msg)
        mid = resp.get("id") if isinstance(resp, dict) else getattr(resp, "id", None)
        return True, mid
    except Exception as e:                                         # noqa: BLE001
        return False, str(e)[:300]
