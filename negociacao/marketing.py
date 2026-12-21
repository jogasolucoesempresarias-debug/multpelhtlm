"""Aba Marketing do módulo Negociação: campanhas e o preço de oferta negociado item a item.

O fluxo (pedido do comercial, 21/12/2026):
1. O trade marketing (ou o gestor) cria a CAMPANHA: nome, canais (encarte, Instagram, e-commerce,
   jornal…), período da oferta e até quando dá para negociar.
2. O comprador liga a negociação à campanha e informa, por produto, o PREÇO DE OFERTA ("de R$ X por
   R$ Y"). A tela mostra a margem na oferta e a economia contra a última compra.
3. Ao salvar, cada preço vai sozinho para a aba Marketing, "esperando aprovação".
4. Quem aprova ofertas (diretor comercial — marca `aprova_ofertas` no cadastro; admin sempre) aprova ou
   recusa item a item. É uma aprovação À PARTE do aval de compra do gestor.
5. O trade vê os itens, o período e o preço — nunca custo, margem nem verba — e exporta Excel/PDF.

Regras que valem em todo lugar:
- O preço aprovado é daquele produto, naquela negociação e naquela campanha. Mudou o preço ou a
  campanha → volta a "esperando aprovação" (aprovação velha não vale para preço novo).
- Tudo fica no histórico da negociação (`neg_evento`): quem mandou, quem aprovou ou recusou e por quê.
- O sistema NÃO muda preço no PDV/ERP: a aprovação é a decisão registrada; o cadastro da oferta no
  ERP segue sendo feito por quem já faz.
"""
import io
from datetime import date

from psycopg2.extras import Json, RealDictCursor

from . import core, store

CANAIS = {
    "encarte": "Encarte", "instagram": "Instagram", "ecommerce": "E-commerce", "jornal": "Jornal",
    "radio_tv": "Rádio / TV", "pdv": "Ponto de venda", "outro": "Outro",
}

SITUACOES = {
    "aguardando": "Esperando aprovação",
    "aprovada": "Preço aprovado · negociando",
    "confirmada": "Confirmado",
    "recusada": "Preço recusado",
    "nao_fechou": "Negociação não fechou",
}

# o que o trade marketing NÃO vê (custo e resultado da compra)
_SO_COMPRAS = ("custo_un", "custo_ref", "margem_oferta", "margem_normal", "economia_un", "verba_valor", "qt_un")


# ───────────────────────── regras puras ─────────────────────────
def _data(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def limpar_campanha(body):
    """(dados, erro) da campanha vinda da tela."""
    nome = str(body.get("nome") or "").strip()[:120]
    canais = [c for c in (body.get("canais") or []) if c in CANAIS]
    inicio, fim, prazo = _data(body.get("inicio")), _data(body.get("fim")), _data(body.get("prazo_negociacao"))
    if not nome:
        return None, "Dê um nome à campanha."
    if not canais:
        return None, "Escolha ao menos um canal (encarte, Instagram…)."
    if not inicio or not fim:
        return None, "Informe o período da oferta."
    if fim < inicio:
        return None, "O fim da oferta é antes do início."
    if prazo and prazo > fim:
        return None, "O prazo para negociar passa do fim da oferta."
    return {"nome": nome, "canais": canais, "inicio": inicio, "fim": fim, "prazo_negociacao": prazo,
            "obs": str(body.get("obs") or "").strip()[:500] or None}, None


def situacao(status, neg_status):
    """A situação do item na aba Marketing (código, rótulo)."""
    if neg_status == "perdida":          # a negociação que não fechou fica com status "perdida"
        cod = "nao_fechou"
    elif status == "aprovada":
        cod = "confirmada" if neg_status == "fechada" else "aprovada"
    else:
        cod = status if status in SITUACOES else "aguardando"
    return cod, SITUACOES[cod]


def margem(preco, custo):
    """(preço − custo) ÷ preço, em % — a mesma régua da margem da negociação (custo sem impostos)."""
    preco, custo = core._f(preco), core._f(custo)
    return round(100 * (preco - custo) / preco, 2) if preco > 0 and custo > 0 else None


def desconto(de, por):
    de, por = core._f(de), core._f(por)
    return round(100 * (de - por) / de, 2) if de > 0 and por > 0 else None


def para_marketing(item):
    """O item como o trade marketing vê: produto, preço e período — sem custo, margem nem verba."""
    return {k: v for k, v in item.items() if k not in _SO_COMPRAS}


# ───────────────────────── banco ─────────────────────────
def campanhas(incluir_encerradas=True):
    with store._conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT k.*,
                         count(o.codprod) FILTER (WHERE n.status <> 'perdida') AS n_itens,
                         count(o.codprod) FILTER (WHERE o.status = 'aguardando' AND n.status <> 'perdida') AS n_aguardando,
                         count(o.codprod) FILTER (WHERE o.status = 'aprovada' AND n.status <> 'perdida') AS n_aprovados,
                         count(o.codprod) FILTER (WHERE o.status = 'aprovada' AND n.status = 'fechada') AS n_confirmados,
                         count(o.codprod) FILTER (WHERE o.status = 'recusada' AND n.status <> 'perdida') AS n_recusados
                       FROM neg_campanha k
                       LEFT JOIN neg_oferta_preco o ON o.campanha_id = k.id
                       LEFT JOIN neg_negociacao n ON n.id = o.negociacao_id AND n.excluido_em IS NULL
                       WHERE k.excluido_em IS NULL AND (%s OR k.fim >= CURRENT_DATE)
                       GROUP BY k.id ORDER BY k.inicio DESC, k.id DESC""", (incluir_encerradas,))
        return [store._iso(dict(r)) for r in cur.fetchall()]


def campanha(cid):
    with store._conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM neg_campanha WHERE id = %s AND excluido_em IS NULL", (cid,))
        r = cur.fetchone()
    return store._iso(dict(r)) if r else None


def campanha_salvar(dados, quem, cid=None):
    with store._conn() as c, c.cursor() as cur:
        if cid:
            cur.execute("""UPDATE neg_campanha SET nome=%s, canais=%s, inicio=%s, fim=%s, prazo_negociacao=%s, obs=%s,
                             atualizado_em=now() WHERE id=%s AND excluido_em IS NULL""",
                        (dados["nome"], Json(dados["canais"]), dados["inicio"], dados["fim"], dados["prazo_negociacao"],
                         dados["obs"], cid))
            return cid if cur.rowcount else None
        cur.execute("""INSERT INTO neg_campanha (nome, canais, inicio, fim, prazo_negociacao, obs, criado_por, criado_nome)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (dados["nome"], Json(dados["canais"]), dados["inicio"], dados["fim"], dados["prazo_negociacao"],
                     dados["obs"], quem.get("id"), quem.get("nome")))
        return cur.fetchone()[0]


def campanha_excluir(cid):
    with store._conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_campanha SET excluido_em = now() WHERE id = %s AND excluido_em IS NULL", (cid,))
        return cur.rowcount > 0


def itens(cid):
    """Os preços de oferta da campanha, com o que a compra sabe (custo, margem, economia)."""
    with store._conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT DISTINCT ON (o.negociacao_id, o.codprod)
                         o.negociacao_id, o.codprod, o.preco_por, o.status, o.motivo, o.decidido_nome, o.decidido_em,
                         o.atualizado_em, n.status AS neg_status, n.fornecedor, n.codfornec, n.comprador, n.codcomprador,
                         n.verba_valor, i.descricao, i.qt_un, i.custo_un, i.custo_ref, i.preco_venda, i.qtunitcx
                       FROM neg_oferta_preco o
                       JOIN neg_negociacao n ON n.id = o.negociacao_id AND n.excluido_em IS NULL
                       JOIN neg_item i ON i.negociacao_id = o.negociacao_id AND i.codprod = o.codprod
                       WHERE o.campanha_id = %s
                       ORDER BY o.negociacao_id, o.codprod, i.id""", (cid,))
        rows = [store._iso(dict(r)) for r in cur.fetchall()]
    out = []
    for r in rows:
        cod, rot = situacao(r["status"], r["neg_status"])
        ref, custo = core._f(r.get("custo_ref")), core._f(r.get("custo_un"))
        out.append({**r, "situacao": cod, "situacao_rotulo": rot, "preco_de": r.get("preco_venda"),
                    "desconto_pct": desconto(r.get("preco_venda"), r["preco_por"]),
                    "margem_oferta": margem(r["preco_por"], custo), "margem_normal": margem(r.get("preco_venda"), custo),
                    "economia_un": round(ref - custo, 4) if ref > 0 else None})
    out.sort(key=lambda x: (x["situacao"] != "aguardando", (x.get("descricao") or "").upper()))
    return out


def aguardando():
    """Quantos preços de oferta esperam aprovação (campanhas não excluídas, negociação viva)."""
    with store._conn() as c, c.cursor() as cur:
        cur.execute("""SELECT count(*) FROM neg_oferta_preco o
                       JOIN neg_campanha k ON k.id = o.campanha_id AND k.excluido_em IS NULL
                       JOIN neg_negociacao n ON n.id = o.negociacao_id AND n.excluido_em IS NULL AND n.status <> 'perdida'
                       WHERE o.status = 'aguardando'""")
        return cur.fetchone()[0]


def ofertas_da_negociacao(neg_id):
    """{codprod: {status, situacao, rótulo, motivo, quem decidiu}} — para o detalhe da negociação."""
    with store._conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT o.*, n.status AS neg_status FROM neg_oferta_preco o JOIN neg_negociacao n ON n.id = o.negociacao_id
                       WHERE o.negociacao_id = %s""", (neg_id,))
        out = {}
        for r in cur.fetchall():
            cod, rot = situacao(r["status"], r["neg_status"])
            out[r["codprod"]] = {"status": r["status"], "situacao": cod, "situacao_rotulo": rot, "motivo": r["motivo"],
                                 "decidido_nome": r["decidido_nome"], "preco_por": float(r["preco_por"])}
        return out


def decidir(cid, chaves, aprovar, motivo, quem):
    """Aprova ou recusa os preços (`chaves` = [(negociacao_id, codprod)]) desta campanha. Cada decisão vai ao
    histórico da negociação. → quantos mudaram."""
    novo = "aprovada" if aprovar else "recusada"
    n = 0
    with store._conn() as c, c.cursor() as cur:
        cur.execute("SELECT nome FROM neg_campanha WHERE id = %s", (cid,))
        r = cur.fetchone()
        nome = r[0] if r else ""
        for neg_id, codprod in chaves:
            cur.execute("""UPDATE neg_oferta_preco o SET status = %s, motivo = %s, decidido_por = %s, decidido_nome = %s,
                             decidido_em = now()
                           FROM neg_negociacao n
                           WHERE o.negociacao_id = %s AND o.codprod = %s AND o.campanha_id = %s AND o.status <> %s
                             AND n.id = o.negociacao_id AND n.excluido_em IS NULL AND n.status <> 'perdida'
                           RETURNING o.preco_por""",
                        (novo, motivo if not aprovar else None, quem.get("id"), quem.get("nome"), neg_id, codprod, cid, novo))
            row = cur.fetchone()
            if not row:
                continue
            n += 1
            cur.execute("SELECT descricao, preco_venda FROM neg_item WHERE negociacao_id = %s AND codprod = %s ORDER BY id LIMIT 1",
                        (neg_id, codprod))
            it = cur.fetchone() or (str(codprod), None)
            de = f"de {_brl(it[1])} " if it[1] else ""
            texto = (f"Preço de oferta {'APROVADO' if aprovar else 'RECUSADO'} ({nome}): {it[0]} {de}por {_brl(row[0])}."
                     + (f" Motivo: {motivo}" if motivo and not aprovar else ""))
            store._evento(cur, neg_id, quem, "oferta", texto)
    return n


def _brl(v):
    return "R$ " + f"{float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ───────────────────────── exportação ─────────────────────────
def _periodo(k):
    a, b = _data(k["inicio"]), _data(k["fim"])
    return f"{a:%d/%m/%Y} a {b:%d/%m/%Y}" if a and b else ""


def xlsx(k, lista, com_compras):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook(); ws = wb.active; ws.title = "Campanha"
    ws.append([k["nome"]]); ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"Período: {_periodo(k)}", "Canais: " + ", ".join(CANAIS.get(c, c) for c in k.get("canais") or [])])
    ws.append([])
    cab = ["Código", "Produto", "Fornecedor", "Preço normal (de)", "Preço oferta (por)", "Desconto %", "Situação"]
    if com_compras:
        cab += ["Custo un.", "Margem na oferta %", "Margem normal %", "Economia un.", "Comprador", "Negociação nº"]
    ws.append(cab)
    for c in ws[4]:
        c.font = Font(bold=True)
    for x in lista:
        linha = [x["codprod"], x.get("descricao"), x.get("fornecedor"), x.get("preco_de"), x.get("preco_por"),
                 x.get("desconto_pct"), x.get("situacao_rotulo")]
        if com_compras:
            linha += [x.get("custo_un"), x.get("margem_oferta"), x.get("margem_normal"), x.get("economia_un"),
                      x.get("comprador"), x.get("negociacao_id")]
        ws.append(linha)
    for col, larg in zip("ABCDEFGHIJKLM", (10, 46, 30, 16, 16, 11, 26, 11, 15, 15, 13, 26, 13)):
        ws.column_dimensions[col].width = larg
    bio = io.BytesIO(); wb.save(bio)
    return bio.getvalue()


def pdf(k, lista, empresa):
    """A lista do ENCARTE: só o que tem preço aprovado (produto, de, por). Sem custo nem margem — é o
    papel que vai para a agência / o trade."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.4 * cm,
                            bottomMargin=1.4 * cm, title=k["nome"])
    st = getSampleStyleSheet()
    p = ParagraphStyle("p", parent=st["Normal"], fontSize=9, leading=12)
    h = ParagraphStyle("h", parent=st["Title"], fontSize=15, leading=18, spaceAfter=4, alignment=0)
    ok = [x for x in lista if x["situacao"] in ("aprovada", "confirmada")]
    el = [Paragraph(k["nome"], h),
          Paragraph(f"{empresa.get('razao') or ''} · oferta de {_periodo(k)} · "
                    + ", ".join(CANAIS.get(c, c) for c in k.get("canais") or []), p),
          Paragraph(f"Itens com preço aprovado: {len(ok)} · emitido em {date.today():%d/%m/%Y}", p), Spacer(1, 10)]
    linhas = [["Código", "Produto", "De", "Por", "Desconto", "Situação"]]
    for x in ok:
        linhas.append([str(x["codprod"]), Paragraph(str(x.get("descricao") or ""), p),
                       _brl(x["preco_de"]) if x.get("preco_de") else "—", _brl(x["preco_por"]),
                       f"{x['desconto_pct']:.0f}%".replace(".", ",") if x.get("desconto_pct") is not None else "—",
                       "confirmado" if x["situacao"] == "confirmada" else "aprovado"])
    if len(linhas) == 1:
        linhas.append(["", Paragraph("Nenhum preço aprovado ainda.", p), "", "", "", ""])
    t = Table(linhas, colWidths=[1.8 * cm, 8 * cm, 2.2 * cm, 2.2 * cm, 1.7 * cm, 1.9 * cm], repeatRows=1)
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                           ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("ALIGN", (2, 1), (4, -1), "RIGHT"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 1), (-1, -1), .25, colors.lightgrey)]))
    el += [t, Spacer(1, 12),
           Paragraph("Preços aprovados pela direção comercial. O cadastro da oferta no sistema de vendas segue o "
                     "processo de sempre.", p)]
    doc.build(el)
    return buf.getvalue()
