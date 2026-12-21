"""Pedidos da cotação (PLANO-COTACOES §6): um por fornecedor contemplado na apuração liberada.

- São PEDIDOS DA PLATAFORMA (`estoque_pedidos`, `origem = COTACAO`, com o número da cotação): entram
  no Orçamento como pendentes e saem com a MESMA planilha de importação do ERP do Gestão de Estoque.
  Nunca se escreve no banco do ERP.
- Quantidade sempre em UNIDADES (a efetiva, já arredondada à embalagem do fornecedor); o fator de
  caixa gravado é o do CADASTRO do mercado (`qtunitcx`), que é o que a planilha do Winthor usa.
- O e-mail ao fornecedor leva o PDF; reenviar usa o MESMO pedido (mesmo número) — nunca cria outro.
  Teste nunca envia e-mail de verdade: sem `RESEND_API_KEY` o envio é registrado como "não configurado".
"""
import io
from datetime import date

from . import core


def _brl(v):
    return "R$ " + f"{float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def numero(cot_id, seq):
    """Número do pedido da cotação: legível e único ("C12-1", "C12-2"…)."""
    return f"C{cot_id}-{seq}"


def montar(cot, alt, hoje=None):
    """A alternativa escolhida da apuração → [pedido no formato de `estoque.store.pedido_add`]."""
    hoje = hoje or date.today()
    itens_cot = {it["id"]: it for it in cot["itens"]}
    out = []
    for seq, f in enumerate(alt.get("fornecedores") or [], start=1):
        itens = []
        for i in f["itens"]:
            ic = itens_cot.get(i["item_id"], {})
            itens.append({"codprod": i["codprod"], "descricao": i.get("descricao"),
                          "qtunitcx": core._f(ic.get("qtunitcx")) or None, "qtd": core._f(i["qt_efetiva"]),
                          "custo_unit": round(core._f(i["preco_un"]), 6), "valor": round(core._f(i["custo"]), 2),
                          "emb_qt": i.get("emb_qt"), "embalagens": i.get("embalagens")})
        frete = core._f(f.get("frete"))
        obs = [f"Cotação nº {cot['id']} ({cot.get('titulo') or ''})".strip()]
        obs.append("sem frete" if not frete else f"frete {_brl(frete)}")
        if f.get("prazo_dias") is not None:
            obs.append(f"entrega em {f['prazo_dias']} dias")
        out.append({"data_pedido": hoje.isoformat(), "mes": hoje.isoformat()[:7], "comprador": cot.get("comprador"),
                    "codfornec": f.get("codfornec"), "fornecedor": f.get("fornecedor"),
                    "n_pedido": numero(cot["id"], seq),
                    # `valor` = mercadorias (vira preço na planilha); `valor_nf` = o que sai do orçamento (com frete)
                    "valor": round(core._f(f["mercadorias"]), 2), "valor_nf": round(core._f(f["total"]), 2),
                    "prazo_dias": f.get("prazo_dias"), "forma_pgto": f.get("condicao_pgto"),
                    "obs": " · ".join(obs), "status": "ABERTO", "itens": itens,
                    "frete": frete, "email_pedidos": f.get("email_pedidos"), "forn_id": f.get("forn_id")})
    return out


def pdf(pedido, itens, cot, empresa, entrega, referencia=None):
    """PDF do pedido com tudo o que a especificação lista: número do pedido e da cotação, empresa,
    filial e endereço de entrega, itens (quantidade e embalagem), preço, subtotal, frete, total,
    condição de pagamento e prazo."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.4 * cm, bottomMargin=1.4 * cm,
                            title=f"Pedido {pedido.get('n_pedido')}")
    st = getSampleStyleSheet()
    p = ParagraphStyle("p", parent=st["Normal"], fontSize=9, leading=12)
    h = ParagraphStyle("h", parent=st["Title"], fontSize=15, leading=18, spaceAfter=4, alignment=0)
    frete = core._f(pedido.get("frete"))
    merc = sum(core._f(i.get("valor")) for i in itens)
    el = [Paragraph(f"Pedido de compra nº {pedido.get('n_pedido')}", h),
          Paragraph(f"{referencia[0] if referencia else 'Cotação nº ' + str(cot['id']) + ' · ' + (cot.get('titulo') or '')} · emitido em {date.today().strftime('%d/%m/%Y')}", p),
          Spacer(1, 8),
          Table([[Paragraph(f"<b>Comprador</b><br/>{empresa.get('razao', '')}<br/>CNPJ {empresa.get('cnpj', '')}"
                            f"<br/>Contato: {cot.get('comprador') or '—'}", p),
                  Paragraph(f"<b>Fornecedor</b><br/>{pedido.get('fornecedor') or ''}<br/>código {pedido.get('codfornec') or '—'}", p)],
                 [Paragraph(f"<b>Entregar em</b><br/>{entrega.get('nome') or ''}<br/>{entrega.get('endereco') or ''}", p),
                  Paragraph(f"<b>Condições</b><br/>Pagamento: {pedido.get('forma_pgto') or 'a combinar'}<br/>"
                            f"Prazo de entrega: {str(pedido['prazo_dias']) + ' dias' if pedido.get('prazo_dias') is not None else 'a combinar'}<br/>"
                            f"Frete: {_brl(frete) if frete else 'sem frete'}", p)]],
                colWidths=[9 * cm, 8.4 * cm], style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                                                ("BOX", (0, 0), (-1, -1), .5, colors.grey),
                                                                ("INNERGRID", (0, 0), (-1, -1), .5, colors.lightgrey),
                                                                ("BOTTOMPADDING", (0, 0), (-1, -1), 6)])),
          Spacer(1, 10)]
    linhas = [["Código", "Produto", "Embalagem", "Qtd (un)", "Preço un.", "Total"]]
    for i in itens:
        emb = int(core._f(i.get("emb_qt")) or 1)
        linhas.append([str(i.get("codprod") or ""), Paragraph(str(i.get("descricao") or ""), p),
                       f"{int(core._f(i.get('embalagens')))} × {emb}" if emb > 1 else "unidade",
                       f"{core._f(i.get('qtd')):,.0f}".replace(",", "."),
                       _brl(i.get("custo_unit")).replace("R$ ", ""), _brl(i.get("valor")).replace("R$ ", "")])
    t = Table(linhas, colWidths=[1.7 * cm, 7.3 * cm, 2.3 * cm, 1.9 * cm, 2 * cm, 2.2 * cm], repeatRows=1)
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                           ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 1), (-1, -1), .25, colors.lightgrey)]))
    el += [t, Spacer(1, 8),
           Table([["Mercadorias", _brl(merc)], ["Frete", _brl(frete) if frete else "sem frete"], ["Total do pedido", _brl(merc + frete)]],
                 colWidths=[13.4 * cm, 4 * cm], style=TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                                                                  ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
                                                                  ("LINEABOVE", (0, 2), (-1, 2), .8, colors.black)])),
           Spacer(1, 14),
           Paragraph(referencia[1] if referencia else "Pedido gerado a partir da cotação acima, com os preços, quantidades e condições da "
                     "proposta enviada pelo fornecedor. Em caso de divergência, fale com o comprador antes de faturar.", p)]
    doc.build(el)
    return buf.getvalue()


def enviar_email(para, assunto, html, anexos):
    """Resend, pelo envio compartilhado (`envio_email`: sem chave não envia; teste nunca envia).
    → (ok, id_ou_erro)."""
    import envio_email
    return envio_email.enviar(para, assunto, html, anexos, sem_para="fornecedor sem e-mail de pedidos")
