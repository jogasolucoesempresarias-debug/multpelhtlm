"""Demo de SUPERMERCADO (módulo Negociação): usuários por papel e, nas próximas fases, as
negociações, cotações e verbas de exemplo — para cada tela abrir com história.

Cria/atualiza (idempotente, upsert por e-mail), todos só com a área Compras:
  · gestor@jogasolucoes.com.br     → Gestor de compras: acompanha todos os compradores e libera
  · comprador@jogasolucoes.com.br  → comprador da MERCEARIA (setor 0 do gerador)
  · comprador2@jogasolucoes.com.br → comprador dos PERECÍVEIS (setor 3 do gerador)
Senha: env `DEMO_USUARIOS_SENHA` (vem do ENV DA STACK — este repo é público; nunca literal aqui).
O comprador de cada setor é MEDIDO na base (o que tem fornecedor do setor), não cravado.

⚠️ TRAVA (mesma do seed_usuarios_demo): exige DEMO_SEED=1, recusa `multpel_db` e banco sem
"demo" no nome.

Uso:  DEMO_SEED=1 DEMO_USUARIOS_SENHA=... DB_NAME=joga_demo python -X utf8 _seed_demo/seed_mercado_demo.py
"""
import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
from negociacao.store import DDL as NEG_DDL  # noqa: E402
import seed_cotacoes_demo as cotacoes_demo  # noqa: E402
from seed_usuarios_demo import DOMINIO, _auth_conn, guardas  # noqa: E402

# (login, departamento que identifica o setor, código do departamento no gerador do mercado:
# gen_deptos dá 2, 3, 5, 8, 11... na ordem de gerar.DEPTO_NOMES — mercearia é 2, açougue é 11)
SETORES = [("comprador", "MERCEARIA", 2), ("comprador2", "ACOUGUE", 11)]


def _comprador_do_setor(cur, codepto):
    """(codcomprador, nome) de quem compra o departamento — o comprador dos fornecedores dele."""
    cur.execute("""
        SELECT f.codcomprador, e.nome, count(*) AS n
          FROM pcprodut p
          JOIN pcfornec f ON f.codfornec = p.codfornec
          JOIN pcempr e ON e.matricula = f.codcomprador
         WHERE p.codepto = %s
         GROUP BY f.codcomprador, e.nome ORDER BY n DESC LIMIT 1""", (codepto,))
    r = cur.fetchone()
    return (r[0], r[1]) if r else (None, None)


def _upsert(cur, email, nome, senha, role="viewer", codcomprador=None, gestor=False, areas=None,
            gestor_receb=False):
    areas = areas or ["compras", "negociacao"]   # a Negociação é área própria desde 21/12/2026
    cur.execute("SELECT id FROM multpel_users WHERE email = %s", (email,))
    r = cur.fetchone()
    padrao = areas[0] if len(areas) == 1 else "portal"
    campos = (nome, role, codcomprador, gestor, json.dumps(areas), padrao)
    if r:
        cur.execute("""UPDATE multpel_users SET nome=%s, role=%s, codcomprador=%s, gestor_compras=%s,
                       areas=%s::jsonb, area_padrao=%s, ativo=true, must_change_password=false
                       WHERE id=%s""", campos + (r[0],))
        uid = r[0]
    else:
        cur.execute("""INSERT INTO multpel_users (nome, email, password_hash, role, codcomprador,
                       gestor_compras, areas, area_padrao, ativo, must_change_password)
                       VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,%s,true,false) RETURNING id""",
                    (nome, email, generate_password_hash(senha), role, codcomprador, gestor,
                     json.dumps(areas), padrao))
        uid = cur.fetchone()[0]
    if gestor_receb is not None and _agendamento_ligado():
        cur.execute("UPDATE multpel_users SET gestor_recebimento = %s WHERE id = %s", (bool(gestor_receb), uid))


def _agendamento_ligado():
    return "agendamento" in [m.strip() for m in os.getenv("MODULOS", "").split(",")]


def _areas_contratadas():
    """As áreas de trabalho ligadas nesta demo (MODULOS), na ordem da tela inicial. O gestor e o admin
    recebem TODAS: quem apresenta entra com um login só e mostra os módulos sem trocar de conta."""
    mods = [m.strip() for m in os.getenv("MODULOS", "").split(",")]
    return [a for a in ("comercial", "compras", "negociacao", "agendamento") if a in mods]


def _locais_recebimento(cur):
    """Módulo Agendamento (fase 0): os locais de recebimento já configurados — docas e horários
    diferentes por loja, para a demo mostrar a estimativa de cada uma — e o porteiro."""
    from agendamento import core as ag
    cur.execute("SELECT DISTINCT trim(codfilial::text) FROM pcpedido ORDER BY 1")
    filiais = [r[0] for r in cur.fetchall()]
    for i, f in enumerate(filiais):
        horarios = dict(ag.HORARIOS_PADRAO)
        if i:                                   # a 2ª loja é menor: abre mais tarde e não recebe sábado
            horarios.update({str(d): ["07:00", "13:00"] for d in range(5)})
            horarios["5"] = None
        dados = ag.validar_local({"docas": 3 if i == 0 else 2, "horarios": horarios})
        cur.execute("""INSERT INTO ag_local (codfilial, ativo, docas, horarios) VALUES (%s, true, %s, %s)
                       ON CONFLICT (codfilial) DO NOTHING""", (f, dados["docas"], json.dumps(dados["horarios"])))
    return len(filiais)


def _agenda_demo(cur):
    """Fase 1: 45 dias de histórico (fornecedores pontuais, atrasados e faltosos), hoje coerente
    com a hora e os próximos 6 dias — sempre pelas janelas da regra de verdade (agendamento/demo.py)."""
    from agendamento import core as ag, demo
    cur.execute("SELECT codfilial, docas, horarios FROM ag_local WHERE ativo ORDER BY codfilial")
    locais = [{"codfilial": r[0], "docas": r[1], "horarios": r[2]} for r in cur.fetchall()]
    cur.execute("SELECT valor FROM ag_config WHERE chave = 'regras'")
    r = cur.fetchone()
    regras = ag.validar_regras(r[0]) if r and r[0] else ag.REGRAS_PADRAO
    agora = ag.agora_brt()
    return demo.montar(cur, locais, regras, agora.date(), agora)


# ───────────────────────── orçamento, alçada e negociações de exemplo ─────────────────────────
# Orçamento "por comprador" (ORCAMENTO_MODELO=comprador): fração da venda de 30 dias do setor,
# diferente por comprador para o painel ter quem sobra e quem aperta.
FATOR_META = {0: 0.62, 1: 0.70, 2: 0.55, 3: 0.72}
# alçada: o sênior da mercearia fecha mais sozinho, o de limpeza é o novato
ALCADA_PADRAO = 20000
ALCADA_POR_SETOR = {0: 60000, 2: 12000}


def _compradores(cur):
    """[(cod, nome)] na ordem do gerador (40, 41, 42, 43 = setores 0..3)."""
    cur.execute("SELECT matricula, nome FROM pcempr ORDER BY matricula")
    return cur.fetchall()


def _meses(hoje):
    atual = hoje.strftime("%Y-%m")
    ant = (hoje.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    return atual, ant


def _metas(cur, hoje, so_faltantes=True):
    """Orçamento do mês e do mês passado por comprador. Nunca sobrescreve o que o gestor lançou."""
    cur.execute("SELECT max(dtsaida) FROM faturamento_vendas")
    fim = cur.fetchone()[0] or hoje
    cur.execute("""SELECT codcomprador, sum(vlvenda) FROM faturamento_vendas
                    WHERE codoper = 'S' AND dtsaida > %s GROUP BY codcomprador""", (fim - timedelta(days=30),))
    venda = dict(cur.fetchall())
    n = 0
    for i, (cod, nome) in enumerate(_compradores(cur)):
        base = float(venda.get(cod) or 0) * FATOR_META.get(i, 0.65)
        for mes in _meses(hoje):
            cur.execute("SELECT 1 FROM estoque_orcamento WHERE mes=%s AND comprador=%s", (mes, nome))
            if cur.fetchone() and so_faltantes:
                continue
            cur.execute("""INSERT INTO estoque_orcamento (mes, comprador, meta_valor) VALUES (%s,%s,%s)
                           ON CONFLICT (mes, comprador) DO UPDATE SET meta_valor=EXCLUDED.meta_valor""",
                        (mes, nome, round(base / 5000) * 5000))
            n += 1
    return n


def _alcadas(cur):
    cur.execute("""INSERT INTO neg_config (chave, valor) VALUES ('alcada_padrao', %s)
                   ON CONFLICT (chave) DO NOTHING""", (json.dumps(ALCADA_PADRAO),))
    for i, (cod, _n) in enumerate(_compradores(cur)):
        if i in ALCADA_POR_SETOR:
            cur.execute("""INSERT INTO neg_comprador (codcomprador, alcada) VALUES (%s,%s)
                           ON CONFLICT (codcomprador) DO NOTHING""", (cod, ALCADA_POR_SETOR[i]))


# (setor, status, dias atrás da criação, motivo da perda, nº de itens, caixas por item, tipo)
_ROTEIRO = [
    (0, "fechada", 34, None, 2, 40, "regular"), (1, "fechada", 30, None, 3, 30, "encarte"),
    (3, "fechada", 26, None, 2, 25, "oportunidade"), (2, "fechada", 22, None, 2, 20, "regular"),
    (0, "fechada", 18, None, 1, 60, "campanha"), (1, "fechada", 12, None, 2, 35, "regular"),
    (3, "fechada", 8, None, 3, 15, "encarte"), (0, "fechada", 4, None, 2, 30, "oportunidade"),
    (2, "perdida", 28, "preco", 2, 20, "cotacao"), (0, "perdida", 20, "prazo", 1, 50, "regular"),
    (3, "perdida", 15, "volume", 2, 40, "oportunidade"), (1, "perdida", 9, "preco", 1, 30, "encarte"),
    (0, "perdida", 6, "pagamento", 2, 20, "regular"),
    (0, "conversa", 3, None, 2, 25, "regular"), (1, "conversa", 2, None, 2, 20, "oportunidade"),
    (3, "conversa", 6, None, 1, 30, "regular"),          # prazo de resposta vencido
    (2, "conversa", 1, None, 2, 15, "cotacao"), (0, "conversa", 1, None, 1, 20, "encarte"),
    (1, "fornecedor", 5, None, 2, 30, "regular"),         # prazo de resposta vencido
    (3, "fornecedor", 2, None, 2, 20, "oportunidade"), (0, "fornecedor", 2, None, 1, 25, "regular"),
    (0, "gestor", 2, None, 3, 120, "encarte"), (2, "gestor", 1, None, 2, 90, "campanha"),
    (3, "gestor", 1, None, 2, 140, "oportunidade"),
    (1, "liberada", 6, None, 2, 70, "encarte"),           # liberada há dias e não fechada
    (0, "liberada", 1, None, 2, 90, "campanha"),
]
_CONTRA = ["ponta de gôndola em 2 lojas", "pagamento em 28 dias", "levar também o lançamento",
           "volume mínimo de 1 carreta", "exclusividade no encarte"]
_VERBA = ["encarte do mês", "rebaixa de preço", "aniversário da loja", "ponta de gôndola"]
_COMENT_GESTOR = ["Tenta mais 3% que eu libero.", "Ok, mas segura a entrega para a semana que vem.",
                  "Pode fechar, está dentro do que combinamos."]


def _dia_util(d):
    """Entrega de exemplo não cai no domingo (a demo não recebe aos domingos)."""
    return d + timedelta(days=1) if d.weekday() == 6 else d


def _produtos_do_comprador(cur, cod):
    """Produtos dos fornecedores do comprador, com custo e preço de venda dos últimos 90 dias."""
    cur.execute("""
        WITH pv AS (SELECT codprod, sum(vlvenda) / NULLIF(sum(qt), 0) AS preco FROM faturamento_vendas
                     WHERE codoper = 'S' AND dtsaida > (SELECT max(dtsaida) - 90 FROM faturamento_vendas)
                     GROUP BY codprod),
             cu AS (SELECT codprod, max(custofin) AS custo FROM pcest GROUP BY codprod)
        SELECT p.codfornec, f.fornecedor, p.codprod, p.descricao, COALESCE(p.qtunitcx, 1), cu.custo, pv.preco
          FROM pcprodut p JOIN pcfornec f ON f.codfornec = p.codfornec
          JOIN cu ON cu.codprod = p.codprod LEFT JOIN pv ON pv.codprod = p.codprod
         WHERE f.codcomprador = %s AND cu.custo > 0 AND pv.preco > 0
         ORDER BY p.codfornec, p.codprod""", (cod,))
    out = {}
    for cf, fn, cp, desc, cx, custo, preco in cur.fetchall():
        out.setdefault(cf, {"fornecedor": fn.strip(), "itens": []})["itens"].append(
            {"codprod": cp, "descricao": desc, "qtunitcx": float(cx), "custo": float(custo), "preco": float(preco)})
    return out


def _negociacoes(cur, hoje, refazer=False):
    """Negociações de exemplo com história (fechadas, perdidas, esperando gestor, sem resposta...).
    Só semeia base vazia (ou com --refazer). As contas passam pela MESMA `negociacao.core`."""
    import random
    from negociacao import core
    cur.execute("SELECT count(*) FROM neg_negociacao")
    if cur.fetchone()[0] and not refazer:
        return 0
    # cotações também: o que sobrou de teste (links de fornecedor de mentira) não fica na demo
    cotacoes_demo.apagar(cur)
    cur.execute("""DELETE FROM neg_vinculo; DELETE FROM neg_evento; DELETE FROM neg_oferta_preco; DELETE FROM neg_campanha;
                   DELETE FROM neg_item; DELETE FROM neg_negociacao;""")
    rng = random.Random(7)
    comps = _compradores(cur)
    cur.execute("SELECT id, nome FROM multpel_users WHERE gestor_compras AND email = %s", (f"gestor@{DOMINIO}",))
    g = cur.fetchone()
    gestor = {"id": g[0] if g else None, "nome": g[1] if g else "Gestor de Compras"}
    cur.execute("SELECT codcomprador, id, nome FROM multpel_users WHERE codcomprador IS NOT NULL")
    login = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    alc = {c[0]: ALCADA_POR_SETOR.get(i, ALCADA_PADRAO) for i, c in enumerate(comps)}
    produtos = {c[0]: _produtos_do_comprador(cur, c[0]) for c in comps}
    repetido = None          # um produto em DUAS negociações abertas (o alerta de canibalização)
    n = 0
    for setor, status, dias, motivo, n_itens, cx_base, tipo in _ROTEIRO:
        cod, nome = comps[setor]
        forns = [f for f in produtos[cod].values() if len(f["itens"]) >= n_itens]
        forn_cod = rng.choice([k for k, f in produtos[cod].items() if f in forns])
        forn = produtos[cod][forn_cod]
        escolhidos = rng.sample(forn["itens"], n_itens)
        if status == "conversa" and setor == 0 and dias == 3:
            repetido = (forn_cod, escolhidos[0])
        if status == "fornecedor" and setor == 0 and repetido:
            forn_cod, forn = repetido[0], produtos[cod][repetido[0]]
            escolhidos = [repetido[1]] + [x for x in rng.sample(forn["itens"], min(2, len(forn["itens"]))) if x is not repetido[1]][:n_itens - 1]
        itens = []
        for it in escolhidos:
            caixas = max(1, int(cx_base * rng.uniform(0.6, 1.4)))
            desconto = rng.uniform(-0.02, 0.09) if status != "perdida" else rng.uniform(-0.04, 0.02)
            itens.append({"codprod": it["codprod"], "descricao": it["descricao"], "qt_un": caixas * it["qtunitcx"],
                          "custo_un": round(it["custo"] * (1 - desconto), 4), "custo_ref": it["custo"],
                          "preco_venda": round(it["preco"], 4), "qtunitcx": it["qtunitcx"], "perc_ipi": 0, "perc_st": 0})
        val = core.valores(itens)
        # coerência com a regra: quem espera (ou passou pel)o gestor passou da alçada; o resto cabe nela
        if status in ("gestor", "liberada") and val["nf"] <= alc[cod] * 1.05:
            f = (alc[cod] * rng.uniform(1.15, 1.6)) / max(val["nf"], 1)
            for it in itens:
                it["qt_un"] = max(it["qtunitcx"], round(it["qt_un"] * f / it["qtunitcx"]) * it["qtunitcx"])
            val = core.valores(itens)
        if status in ("conversa", "fornecedor") and val["nf"] > alc[cod]:
            f = (alc[cod] * 0.85) / val["nf"]
            for it in itens:
                it["qt_un"] = max(it["qtunitcx"], round(it["qt_un"] * f / it["qtunitcx"]) * it["qtunitcx"])
            val = core.valores(itens)
        criado = datetime.combine(hoje - timedelta(days=dias), datetime.min.time()).replace(hour=9 + rng.randint(0, 8), minute=rng.randint(0, 59))
        lead = rng.randint(5, 12)
        prazo = (hoje - timedelta(days=1)) if (status in ("conversa", "fornecedor") and dias >= 5) else (criado.date() + timedelta(days=max(2, dias + 1)))
        verba = round(val["merc"] * rng.uniform(0.02, 0.05), -2) if tipo in ("encarte", "campanha") else None
        fechado = criado + timedelta(days=rng.randint(1, max(1, min(5, dias - 1))), hours=2) if status == "fechada" else None
        atualizado = fechado or (criado + timedelta(days=min(dias, rng.randint(0, 2)), hours=3))
        if status == "liberada" and dias >= 5:
            atualizado = criado + timedelta(hours=5)
        uid, unome = login.get(cod, (None, nome.title()))
        cur.execute("""INSERT INTO neg_negociacao (unidade, codfornec, fornecedor, codcomprador, comprador, tipo, status,
                         motivo_perda, entrega_prevista, prazo_resposta, contrapartida, verba_valor, verba_motivo,
                         verba_vencimento, valor_merc, valor_nf, economia, economia_pct, margem, valor_liberado,
                         criado_por, criado_em, atualizado_em, fechado_em)
                       VALUES ('todas',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (forn_cod, forn["fornecedor"], cod, nome, tipo, status, motivo,
                     _dia_util(criado.date() + timedelta(days=lead)), prazo,
                     rng.choice(_CONTRA) if rng.random() < 0.5 else None,
                     verba, rng.choice(_VERBA) if verba else None,
                     (criado.date() + timedelta(days=21)) if verba else None,
                     val["merc"], val["nf"], val["economia"], val["economia_pct"], val["margem"],
                     val["nf"] if status in ("liberada", "fechada") and val["nf"] > alc[cod] else None,
                     uid, criado, atualizado, fechado))
        nid = cur.fetchone()[0]
        for it in itens:
            cur.execute("""INSERT INTO neg_item (negociacao_id, codprod, descricao, qt_un, custo_un, custo_ref,
                             preco_venda, qtunitcx, perc_ipi, perc_st) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0,0)""",
                        (nid, it["codprod"], it["descricao"], it["qt_un"], it["custo_un"], it["custo_ref"],
                         it["preco_venda"], it["qtunitcx"]))
        ev = [(criado, uid, unome, "registro", None, "conversa", "Negociação registrada.")]
        if status in ("gestor", "liberada") or (status == "fechada" and val["nf"] > alc[cod]):
            ev.append((criado + timedelta(minutes=2), uid, unome, "pedir_aval", "conversa", "gestor",
                       "Vai para o gestor: passa da alçada do comprador."))
        if status in ("liberada", "fechada") and val["nf"] > alc[cod]:
            ev.append((criado + timedelta(hours=4), gestor["id"], gestor["nome"], "liberar", "gestor", "liberada",
                       "Liberada pelo gestor. " + rng.choice(_COMENT_GESTOR)))
        if status == "fornecedor":
            ev.append((criado + timedelta(hours=1), uid, unome, "aguardar_fornecedor", "conversa", "fornecedor",
                       "Esperando resposta do fornecedor."))
        if status == "fechada":
            ev.append((fechado, uid, unome, "fechar", ev[-1][5], "fechada", "Negócio fechado."))
        if status == "perdida":
            ev.append((atualizado, uid, unome, "nao_fechou", "conversa", "perdida",
                       f"Não fechou: {core.MOTIVOS_PERDA[motivo].lower()}."))
        for q, u, un, tipo_ev, de, para, texto in ev:
            cur.execute("""INSERT INTO neg_evento (negociacao_id, quando, usuario_id, usuario_nome, tipo, de_status,
                             para_status, texto) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (nid, q, u, un, tipo_ev, de, para, texto))
        n += 1
    cur.execute("""INSERT INTO neg_config (chave, valor) VALUES ('demo_ancora', %s)
                   ON CONFLICT (chave) DO UPDATE SET valor = EXCLUDED.valor""", (json.dumps(hoje.isoformat()),))
    return n


# ───── aba Marketing: campanhas com preço de oferta em cada situação ─────
# (nome, canais, início, fim e prazo para negociar em dias a partir de hoje, observação, grupo)
_CAMPANHAS = [
    ("Ofertas de Natal", ["encarte", "instagram", "jornal"], -26, -3, -33, "Encarte de 8 páginas nas duas lojas", "natal"),
    ("Encarte da semana", ["encarte", "instagram"], -2, 4, -6, "Capa com mercearia e açougue", "semana"),
    ("Ofertas de verão", ["encarte", "ecommerce", "jornal"], 9, 22, 5, "Bebidas, mercearia e limpeza", "verao"),
    ("Festival de frios e hortifrúti", ["instagram", "pdv"], 18, 24, 12, "Hortifrúti, frios e laticínios", "churrasco"),
]
_MOTIVO_RECUSA = "Margem abaixo do mínimo para encarte. Tenta mais 5% de desconto com o fornecedor."


def _rs(v):
    return f"R$ {v:.2f}".replace(".", ",")


def _preco_oferta(preco, custo, desconto):
    """Preço "de prateleira" (termina em ,x9), abaixo do preço de hoje."""
    por = int(preco * (1 - desconto) * 10) / 10 + 0.09
    if por >= preco:
        por -= 0.10
    return round(max(por, 0.09), 2)


def _campanhas_demo(cur, hoje):
    """Campanhas de exemplo para a aba Marketing, ligadas às negociações de exemplo: uma encerrada (histórico,
    tudo confirmado), uma em vigor (aprovados, um negociando e um que não fechou), uma próxima com preços
    esperando aprovação e um recusado, e a do segundo comprador esperando. Só semeia onde não há campanha nenhuma."""
    import random
    cur.execute("SELECT count(*) FROM neg_campanha")
    if cur.fetchone()[0]:
        return 0
    cur.execute("""SELECT id, status, codcomprador, criado_por, criado_em FROM neg_negociacao
                   WHERE excluido_em IS NULL ORDER BY criado_em, id""")
    negs = cur.fetchall()
    if not negs:
        return 0
    rng = random.Random(11)
    cur.execute("SELECT id, nome FROM multpel_users WHERE email = %s", (f"gestor@{DOMINIO}",))
    g = cur.fetchone() or (None, "Gestor de Compras")
    cur.execute("SELECT codcomprador FROM multpel_users WHERE email = %s", (f"comprador2@{DOMINIO}",))
    r = cur.fetchone()
    acougue = r[0] if r else None
    fechadas = [n for n in negs if n[1] == "fechada"]
    abertas = [n for n in negs if n[1] in ("conversa", "fornecedor", "gestor")]
    grupos = {
        "natal": [(n, "aprovada") for n in fechadas[:3]],
        "semana": [(n, "aprovada") for n in fechadas[3:]] + [(n, "aprovada") for n in negs if n[1] == "liberada"]
                  + [(n, "aprovada") for n in [x for x in negs if x[1] == "perdida"][-1:]],
        "churrasco": [(n, "aguardando") for n in abertas if acougue and n[2] == acougue],
    }
    resto = [n for n in abertas if not (acougue and n[2] == acougue)]
    grupos["verao"] = [(n, "recusada" if i == 0 else "aprovada" if i == 1 else "aguardando") for i, n in enumerate(resto)]
    nomes = {}
    cur.execute("SELECT id, nome FROM multpel_users")
    for uid, nome in cur.fetchall():
        nomes[uid] = nome
    n_itens = 0
    for nome, canais, ini, fim, prazo, obs, grupo in _CAMPANHAS:
        if not grupos.get(grupo):
            continue
        criada = datetime.combine(hoje + timedelta(days=min(prazo, ini) - 10), datetime.min.time()).replace(hour=10)
        cur.execute("""INSERT INTO neg_campanha (nome, canais, inicio, fim, prazo_negociacao, obs, criado_por, criado_nome, criado_em)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (nome, json.dumps(canais), hoje + timedelta(days=ini), hoje + timedelta(days=fim),
                     hoje + timedelta(days=prazo), obs, g[0], "Trade Marketing", criada))
        cid = cur.fetchone()[0]
        for (nid, _st, _cc, autor, criado), situ in grupos[grupo]:
            cur.execute("UPDATE neg_negociacao SET campanha_id = %s WHERE id = %s", (cid, nid))
            cur.execute("SELECT id, codprod, descricao, custo_un, preco_venda FROM neg_item WHERE negociacao_id = %s ORDER BY id", (nid,))
            mandados = []
            for iid, codprod, desc, custo, preco in cur.fetchall():
                custo, preco = float(custo or 0), float(preco or 0)
                if preco <= 0:
                    continue
                por = _preco_oferta(preco, custo, 0.02 if situ == "recusada" else rng.uniform(0.08, 0.18))
                if situ != "recusada" and por < custo * 1.04:
                    por = _preco_oferta(preco, custo, max(0.0, 1 - custo * 1.08 / preco))
                cur.execute("UPDATE neg_item SET preco_oferta = %s WHERE id = %s", (por, iid))
                mandado = criado + timedelta(hours=1)
                decidido = criado + timedelta(hours=5) if situ != "aguardando" else None
                cur.execute("""INSERT INTO neg_oferta_preco (negociacao_id, codprod, campanha_id, preco_por, status, motivo,
                                 decidido_por, decidido_nome, decidido_em, atualizado_em)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                            (nid, codprod, cid, por, situ, _MOTIVO_RECUSA if situ == "recusada" else None,
                             g[0] if decidido else None, g[1] if decidido else None, decidido, mandado))
                mandados.append((desc, preco, por))
                if decidido:
                    cur.execute("""INSERT INTO neg_evento (negociacao_id, quando, usuario_id, usuario_nome, tipo, texto)
                                   VALUES (%s,%s,%s,%s,'oferta',%s)""",
                                (nid, decidido, g[0], g[1],
                                 f"Preço de oferta {'APROVADO' if situ == 'aprovada' else 'RECUSADO'} ({nome}): {desc} de "
                                 f"{_rs(preco)} por {_rs(por)}."
                                 + (f" Motivo: {_MOTIVO_RECUSA}" if situ == "recusada" else "")))
                n_itens += 1
            if mandados:
                cur.execute("""INSERT INTO neg_evento (negociacao_id, quando, usuario_id, usuario_nome, tipo, texto)
                               VALUES (%s,%s,%s,%s,'oferta',%s)""",
                            (nid, criado + timedelta(hours=1), autor, nomes.get(autor, "Comprador"),
                             f"{len(mandados)} {'preço' if len(mandados) == 1 else 'preços'} de oferta para aprovação ({nome}): "
                             + "; ".join(f"{d} por {_rs(p)}" for d, _pv, p in mandados) + "."))
    return n_itens


# ───── o "ERP" das negociações fechadas (fase 4: conferência negociado × pedido × verba) ─────
# Números ≥ 950000 — longe dos do gerador (pedidos 500 mil, verbas 700 mil) — para apagar e
# refazer sem tocar no resto da base. As datas andam com a base (`avancar_demo` desloca
# pcpedido/pcverba), as negociações com o `--avancar` deste script: os dois andam juntos.
ERP_BASE = 950000


def _erp_das_fechadas(cur, hoje):
    """Pedido e verba no ERP para cada negociação fechada, com uma história de cada tipo:
    a mais antiga SEM pedido, a mais nova AGUARDANDO (ainda no prazo), uma com pedido DIFERENTE
    (quantidade e preço acima do negociado), uma com produtos a mais conferida pelo IPI, e o resto
    igual ao negociado. Verba: a mais antiga vencida sem lançar, a seguinte lançada, a última a lançar."""
    cur.execute("DELETE FROM pcitem WHERE numped >= %s", (ERP_BASE,))
    cur.execute("DELETE FROM pcpedido WHERE numped >= %s", (ERP_BASE,))
    cur.execute("DELETE FROM pcaplicverba WHERE numverba >= %s", (ERP_BASE,))
    cur.execute("DELETE FROM pcverba WHERE numverba >= %s", (ERP_BASE,))
    cur.execute("SELECT codfilial FROM pcpedido GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
    r = cur.fetchone()
    filial = r[0] if r else "1"
    cur.execute("""SELECT id, codfornec, codcomprador, fechado_em::date, entrega_prevista, verba_valor, verba_vencimento
                     FROM neg_negociacao WHERE status = 'fechada' ORDER BY fechado_em""")
    fechadas = cur.fetchall()
    numped, numverba, n_ped, n_verba = ERP_BASE, ERP_BASE, 0, 0
    com_verba = [f for f in fechadas if f[5]]
    for pos, (nid, cf, cc, fech, entrega, verba, venc) in enumerate(fechadas):
        if pos == 0 or pos == len(fechadas) - 1:
            continue                                         # sem pedido / aguardando
        cur.execute("SELECT codprod, qt_un, custo_un FROM neg_item WHERE negociacao_id = %s ORDER BY id", (nid,))
        itens = [(cp, float(q), float(c)) for cp, q, c in cur.fetchall()]
        linhas, divergente, com_ipi = [], pos == 2, pos == 3
        for i, (cp, q, c) in enumerate(itens):
            if divergente and i == 0:
                q, c = round(q * 1.2), c * 1.06                     # pediu 20% a mais, 6% mais caro
            ipi = 5.0 if (com_ipi or (divergente and i == 0)) else 0.0
            linhas.append((cp, q, c, ipi, round(c * ipi / 100, 4)))
        if com_ipi:                                          # e mais dois produtos do fornecedor
            cur.execute("""SELECT codprod FROM pcprodut WHERE codfornec = %s AND codprod <> ALL(%s)
                            ORDER BY codprod LIMIT 2""", (cf, [x[0] for x in itens]))
            linhas += [(x[0], 24.0, 10.0, 5.0, 0.5) for x in cur.fetchall()]
        emissao = fech + timedelta(days=1)
        total = round(sum(q * c * (1 + ipi / 100) for _cp, q, c, ipi, _v in linhas), 2)
        if not divergente and not com_ipi:                   # igual ao negociado: o total da nota bate
            cur.execute("SELECT valor_nf FROM neg_negociacao WHERE id = %s", (nid,))
            total = float(cur.fetchone()[0])
        chegou = entrega and entrega <= hoje
        numped += 1
        cur.execute("""INSERT INTO pcpedido (numped, dtemissao, codfilial, codfornec, codcomprador, vltotal, vlentregue,
                         dtvenc, dtentradaestoque, dtprevent) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (numped, emissao, filial, cf, cc, total, total if chegou else 0,
                     emissao + timedelta(days=28), entrega if chegou else None, entrega))
        for cp, q, c, ipi, vlipi in linhas:
            cur.execute("""INSERT INTO pcitem (numped, codprod, qtpedida, qtentregue, periipi, vlipi, percst, vlst)
                           VALUES (%s,%s,%s,%s,%s,%s,0,0)""", (numped, cp, q, q if chegou else 0, ipi, vlipi))
        n_ped += 1
    if len(com_verba) >= 2:                                  # a 1ª vence sem lançar; a 2ª é lançada
        nid, cf, cc, fech, _e, verba, venc = com_verba[1]
        numverba += 1
        cur.execute("""INSERT INTO pcverba (numverba, codfilial, codfornec, codcomprador, valor, tipo, formapgto,
                         referencia, codconta, dtemissao, dtvenc, dtcancel)
                       VALUES (%s,%s,%s,%s,%s,'CC','DESCONTO',%s,NULL,%s,%s,NULL)""",
                    (numverba, filial, cf, cc, float(verba), f"NEGOCIACAO {nid}", fech + timedelta(days=3), venc))
        n_verba += 1
    return n_ped, n_verba


def _recebimento(cur, hoje):
    """Capacidade de recebimento (fase 5), as filiais de entrega das negociações e UM dia lotado
    para o painel mostrar. As filiais saem da base (as do pedido de compra), não cravadas."""
    cur.execute("SELECT codfilial, count(*) FROM pcpedido WHERE numped < %s GROUP BY 1 ORDER BY 2 DESC", (ERP_BASE,))
    filiais = [str(r[0]).strip() for r in cur.fetchall()]
    if not filiais:
        return 0
    cur.execute("""INSERT INTO neg_config (chave, valor) VALUES ('capacidade', %s), ('sem_recebimento', '[6]')
                   ON CONFLICT (chave) DO NOTHING""", (json.dumps({f: 3 for f in filiais}),))
    # onde cada negociação descarrega: onde o fornecedor entregou por último
    cur.execute("""UPDATE neg_negociacao n SET filial_entrega = COALESCE(
                     (SELECT trim(p.codfilial::text) FROM pcpedido p WHERE p.codfornec = n.codfornec
                       ORDER BY p.dtemissao DESC LIMIT 1), %s) WHERE n.filial_entrega IS NULL""", (filiais[0],))
    # dia lotado: daqui a 3 dias (pulando domingo) na filial principal, 4 entregas para capacidade 3
    dia = hoje + timedelta(days=3)
    if dia.weekday() == 6:
        dia += timedelta(days=1)
    cur.execute("""SELECT f.codfornec, f.codcomprador, min(p.codprod) FROM pcfornec f JOIN pcprodut p ON p.codfornec = f.codfornec
                    WHERE f.codcomprador IS NOT NULL GROUP BY 1, 2 ORDER BY 1 LIMIT 4""")
    numped = ERP_BASE + 100
    for cf, cc, cp in cur.fetchall():
        numped += 1
        cur.execute("""INSERT INTO pcpedido (numped, dtemissao, codfilial, codfornec, codcomprador, vltotal, vlentregue,
                         dtvenc, dtentradaestoque, dtprevent) VALUES (%s,%s,%s,%s,%s,%s,0,%s,NULL,%s)""",
                    (numped, hoje - timedelta(days=4), filiais[0], cf, cc, 4800.0 + 700 * (numped % 5),
                     hoje + timedelta(days=24), dia))
        cur.execute("""INSERT INTO pcitem (numped, codprod, qtpedida, qtentregue, periipi, vlipi, percst, vlst)
                       VALUES (%s,%s,240,0,0,0,0,0)""", (numped, cp))
    return numped - ERP_BASE - 100


def _avancar(cur, hoje):
    """A demo anda sozinha (job diário): as negociações de exemplo envelhecem junto, senão em um
    mês o painel "deste mês" abriria vazio. Desloca TODAS as datas pela diferença desde a última
    âncora, e garante o orçamento do mês novo."""
    cur.execute("SELECT valor FROM neg_config WHERE chave = 'demo_ancora'")
    r = cur.fetchone()
    if not r or not r[0]:
        return 0
    dias = (hoje - date.fromisoformat(r[0])).days
    if dias > 0:
        cur.execute("""UPDATE neg_negociacao SET criado_em = criado_em + %(d)s * interval '1 day',
                         atualizado_em = atualizado_em + %(d)s * interval '1 day',
                         fechado_em = fechado_em + %(d)s * interval '1 day',
                         entrega_prevista = entrega_prevista + %(d)s, prazo_resposta = prazo_resposta + %(d)s,
                         verba_vencimento = verba_vencimento + %(d)s""", {"d": dias})
        cur.execute("UPDATE neg_evento SET quando = quando + %s * interval '1 day'", (dias,))
        # as campanhas de exemplo andam junto (senão a "em vigor" vira encerrada em uma semana)
        cur.execute("""UPDATE neg_campanha SET inicio = inicio + %(d)s, fim = fim + %(d)s, prazo_negociacao = prazo_negociacao + %(d)s,
                         criado_em = criado_em + %(d)s * interval '1 day'""", {"d": dias})
        cur.execute("""UPDATE neg_oferta_preco SET decidido_em = decidido_em + %(d)s * interval '1 day',
                         atualizado_em = atualizado_em + %(d)s * interval '1 day'""", {"d": dias})
        if _agendamento_ligado():        # a agenda anda junto; o dia de hoje se refaz sozinho ao abrir
            cur.execute("""UPDATE ag_agendamento SET dia = dia + %(d)s, inicio = inicio + %(d)s * interval '1 day',
                             fim = fim + %(d)s * interval '1 day', chegou_em = chegou_em + %(d)s * interval '1 day',
                             doca_em = doca_em + %(d)s * interval '1 day', descarregou_em = descarregou_em + %(d)s * interval '1 day',
                             liberado_em = liberado_em + %(d)s * interval '1 day', recusado_em = recusado_em + %(d)s * interval '1 day',
                             cancelado_em = cancelado_em + %(d)s * interval '1 day', criado_em = criado_em + %(d)s * interval '1 day'""",
                        {"d": dias})
            cur.execute("UPDATE ag_evento SET quando = quando + %s * interval '1 day'", (dias,))
        cur.execute("UPDATE neg_config SET valor = %s WHERE chave = 'demo_ancora'", (json.dumps(hoje.isoformat()),))
    _metas(cur, hoje)
    return dias


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--avancar", action="store_true", help="só desloca as datas e garante o orçamento do mês")
    ap.add_argument("--refazer", action="store_true", help="refaz as negociações de exemplo")
    a = ap.parse_args()
    alvo = os.getenv("DB_NAME")
    erro = guardas(alvo)
    if erro:
        sys.exit(erro)
    hoje = date.today()
    if a.avancar:
        with _auth_conn() as c, c.cursor() as cur:
            cur.execute(NEG_DDL)
            print(f"  negociações deslocadas {_avancar(cur, hoje)} dia(s)")
            print(f"  cotações e ofertas de exemplo deslocadas {cotacoes_demo.avancar(cur, hoje)} dia(s)")
            c.commit()
        return
    senha = os.getenv("DEMO_USUARIOS_SENHA")
    if not senha:
        sys.exit("ABORTADO: defina DEMO_USUARIOS_SENHA (vem do env da stack).")
    with _auth_conn() as c, c.cursor() as cur:
        cur.execute(NEG_DDL)          # tabelas do módulo + coluna gestor_compras (idempotente)
        ag = _agendamento_ligado()
        if ag:
            from agendamento.store import DDL as AG_DDL
            cur.execute(AG_DDL)
        _upsert(cur, f"gestor@{DOMINIO}", "Gestor de Compras", senha, gestor=True,
                areas=_areas_contratadas() or None, gestor_receb=ag)
        # o admin da stack também vê tudo o que está ligado (o bootstrap o criou só com Comercial + Compras)
        if os.getenv("ADMIN_EMAIL") and _areas_contratadas():
            cur.execute("UPDATE multpel_users SET areas = %s::jsonb WHERE email = %s",
                        (json.dumps(_areas_contratadas()), os.getenv("ADMIN_EMAIL")))
        print(f"  gestor@{DOMINIO} -> gestor de compras" + (" e de recebimento" if ag else "") + " · aprova preços de oferta")
        # aba Marketing: o gestor da demo aprova ofertas (um login só mostra tudo) e o trade marketing tem login próprio
        cur.execute("UPDATE multpel_users SET aprova_ofertas = true WHERE email = %s", (f"gestor@{DOMINIO}",))
        _upsert(cur, f"marketing@{DOMINIO}", "Trade Marketing", senha, areas=["negociacao"])
        cur.execute("UPDATE multpel_users SET trade_marketing = true WHERE email = %s", (f"marketing@{DOMINIO}",))
        print(f"  marketing@{DOMINIO} -> trade marketing (só a aba Marketing, sem custo nem margem)")
        if ag:
            _upsert(cur, f"recebimento@{DOMINIO}", "Portaria Recebimento", senha, areas=["agendamento"])
            print(f"  recebimento@{DOMINIO} -> só o Agendamento (portaria)")
            print(f"  locais de recebimento configurados: {_locais_recebimento(cur)}")
            print(f"  agenda de demonstração: {_agenda_demo(cur)} agendamentos (histórico, hoje e próximos dias)")
        for login, depto, codepto in SETORES:
            cod, nome = _comprador_do_setor(cur, codepto)
            if not cod:
                print(f"  {login}: sem comprador para {depto} (base de mercado gerada?) — pulado")
                continue
            _upsert(cur, f"{login}@{DOMINIO}", nome.title(), senha, codcomprador=cod)
            print(f"  {login}@{DOMINIO} -> {nome} (comprador {cod}, {depto.lower()})")
        print(f"  orçamento por comprador: {_metas(cur, hoje)} lançamento(s)")
        _alcadas(cur)
        n = _negociacoes(cur, hoje, refazer=a.refazer)
        print(f"  negociações de exemplo: {n}")
        print(f"  campanhas de marketing: {_campanhas_demo(cur, hoje)} preço(s) de oferta")
        if n:
            print("  pedidos e verbas no ERP das fechadas: %s pedido(s), %s verba(s)" % _erp_das_fechadas(cur, hoje))
            print(f"  recebimento: capacidade por filial e {_recebimento(cur, hoje)} pedido(s) no dia lotado")
        comps = _compradores(cur)
        produtos = {x[0]: _produtos_do_comprador(cur, x[0]) for x in comps}
        cur.execute("SELECT id, nome FROM multpel_users WHERE email = %s", (f"gestor@{DOMINIO}",))
        g = cur.fetchone()
        cur.execute("SELECT codcomprador, id, nome FROM multpel_users WHERE codcomprador IS NOT NULL")
        login = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
        c.commit()
    # depois do commit: usa as funções do módulo, que abrem a própria conexão
    print("  cotações de exemplo: %s cotação(ões), %s pedido(s), %s oferta(s)" % cotacoes_demo.semear(
        hoje, comps, produtos, login, {"id": g[0], "nome": g[1]},
        {x[0]: ALCADA_POR_SETOR.get(i, ALCADA_PADRAO) for i, x in enumerate(comps)}))


if __name__ == "__main__":
    main()
