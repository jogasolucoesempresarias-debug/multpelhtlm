"""Agenda de DEMONSTRAÇÃO (só com `DEMO_AGENDA=1` e banco com "demo" no nome).

Gera um histórico de entregas com fornecedores de perfis diferentes (o pontual, o que atrasa,
o que falta) — para a aba Fornecedores ter história — e o DIA DE HOJE coerente com a hora em que
alguém abre a tela: o que já passou está descarregado/liberado, um caminhão na doca, um no pátio,
o resto por vir. Sem isso, a agenda gerada de madrugada amanheceria cheia de "não compareceu".

O dia de hoje é refeito sozinho (no máximo a cada 30 min) ENQUANTO ninguém mexeu nele: a partir
do primeiro toque de uma pessoa, a demo passa a ser dela.
"""
import os
import random
from datetime import datetime, timedelta

from psycopg2.extras import Json

from . import core, store

PERFIS = ("pontual", "pontual", "pontual", "atrasa", "pontual", "falta", "pontual", "atrasa")


def ligado():
    return os.getenv("DEMO_AGENDA") == "1" and "demo" in (os.getenv("DB_NAME") or "")


def _fornecedores(cur, n=28):
    cur.execute("""SELECT f.codfornec, f.fornecedor FROM pcfornec f
                    WHERE EXISTS (SELECT 1 FROM pcprodut p WHERE p.codfornec = f.codfornec)
                    ORDER BY f.codfornec LIMIT %s""", (n,))
    rows = cur.fetchall()
    return [(int(c), (nome or "").strip(), PERFIS[i % len(PERFIS)]) for i, (c, nome) in enumerate(rows)]


def _carga(rng):
    tipo = rng.choice(["seco", "seco", "seco", "resfriado", "congelado"])
    if rng.random() < 0.2:
        return {"tipo": tipo, "batida": True, "paletes": 0, "volumes": rng.choice([240, 360, 480, 600]), "peso": None, "veiculo": "Truck"}
    return {"tipo": tipo, "batida": False, "paletes": rng.randint(4, 18), "volumes": 0, "peso": None,
            "veiculo": rng.choice(["Truck", "Toco", "Carreta", "3/4"])}


def _placa(rng):
    letras = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    return "".join(rng.choice(letras) for _ in range(3)) + str(rng.randint(1, 9)) + rng.choice(letras) + f"{rng.randint(0, 99):02d}"


def _evento(cur, aid, quando, tipo, de, para, texto=None):
    cur.execute("""INSERT INTO ag_evento (agendamento_id, quando, usuario_nome, tipo, de_status, para_status, texto)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""", (aid, quando, "Demonstração", tipo, de, para, texto))


def _nota_e_itens(rng, perfil, st, ini):
    """(itens, situação da nota, ciente) do histórico: quem atrasa também erra mais a nota e manda menos."""
    if st in ("agendado", "nao_compareceu"):
        return None, None, None
    ruim = perfil != "pontual"
    menos = rng.random() < (0.25 if ruim else 0.06)
    nota = None if rng.random() < 0.2 else "diferente" if rng.random() < (0.35 if ruim else 0.08) else "igual"
    itens = [{"numped": 0, "codprod": 0, "descricao": "Produto", "qt_aberta": 100, "qt_vai": 70 if menos else 100}]
    return Json(itens), nota, ini if nota == "diferente" else None


def _gravar(cur, f, dia, ini, fim, doca, forn, carga, origem, rng, agora):
    """Um agendamento com a história que a hora permite: o que já devia ter acontecido aconteceu."""
    cod, nome, perfil = forn
    falta = (perfil == "falta" and rng.random() < 0.18) or rng.random() < 0.02
    atraso = (rng.randint(25, 95) if perfil == "atrasa" and rng.random() < 0.6 else rng.randint(-15, 12))
    chegou = ini + timedelta(minutes=atraso)
    espera = rng.randint(5, 45) + (20 if 7 <= ini.hour <= 9 else 0)
    doca_em = chegou + timedelta(minutes=espera)
    dur = (fim - ini).total_seconds() / 60
    descarregou = doca_em + timedelta(minutes=max(10, dur * rng.uniform(0.8, 1.35)))
    liberado = descarregou + timedelta(minutes=rng.randint(4, 15))
    tol = 30
    st, campos = "agendado", {}
    if falta and agora > ini + timedelta(minutes=tol):
        st = "nao_compareceu"
    elif agora >= chegou and not falta:
        st, campos = "chegou", {"chegou_em": chegou}
        if agora >= doca_em:
            st, campos["doca_em"] = "na_doca", doca_em
        if agora >= descarregou:
            st, campos["descarregou_em"] = "descarregado", descarregou
        if agora >= liberado:
            st, campos["liberado_em"] = "liberado", liberado
    elif agora > ini + timedelta(minutes=tol):
        st = "nao_compareceu" if atraso <= tol else "agendado"     # o atrasado ainda vai chegar
    cur.execute("""INSERT INTO ag_agendamento (codfilial, dia, inicio, fim, doca, codfornec, fornecedor, numpeds, carga,
                     placa, origem, status, chegou_em, doca_em, descarregou_em, liberado_em, criado_em, codigo, itens, nota_situacao,
                     nota_ciente_em)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,'{}',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (f, dia, ini, fim, doca, cod, nome, Json(carga), _placa(rng) if campos else None, origem, st,
                 campos.get("chegou_em"), campos.get("doca_em"), campos.get("descarregou_em"), campos.get("liberado_em"),
                 ini - timedelta(days=rng.randint(1, 4)), store.novo_codigo(), *_nota_e_itens(rng, perfil, st, ini)))
    aid = cur.fetchone()[0]
    _evento(cur, aid, ini - timedelta(days=2), "agendado", None, "agendado", "Agendado (demonstração).")
    seq = [("chegou", "agendado", "chegou"), ("doca", "chegou", "na_doca"),
           ("descarregou", "na_doca", "descarregado"), ("liberar", "descarregado", "liberado")]
    for (tipo, de, para), campo in zip(seq, ("chegou_em", "doca_em", "descarregou_em", "liberado_em")):
        if campo in campos:
            _evento(cur, aid, campos[campo], tipo, de, para, f"Doca {doca}." if tipo == "doca" else None)
    if st == "nao_compareceu":
        _evento(cur, aid, ini + timedelta(minutes=tol), "nao_veio", "agendado", "nao_compareceu",
                "Automático: passou da tolerância sem chegar.")
    return st


def _encher_dia(cur, loc, regras, dia, fornecedores, rng, agora, fracao):
    """Agenda ~`fracao` da capacidade do dia, sempre nas janelas que a REGRA de verdade oferece."""
    jd = core.janela_do_dia(loc, dia)
    if not jd:
        return 0
    alvo = max(1, int(core.estimativa(loc, regras)["por_dia"][dia.weekday()]["caminhoes"] * fracao))
    ocupados, n, tentativas = [], 0, 0
    usados = set()
    while n < alvo and tentativas < alvo * 6:
        tentativas += 1
        forn = rng.choice([x for x in fornecedores if x[0] not in usados] or fornecedores)
        carga = _carga(rng)
        dur = core.duracao_descarga(regras, paletes=carga["paletes"], volumes=carga["volumes"], tipo=carga["tipo"],
                                    batida=carga["batida"])
        js = core.janelas(loc, regras, dia, dur, ocupados)
        if not js:
            continue
        j = rng.choice(js[: max(1, len(js) // 2)] if rng.random() < 0.6 else js)   # manhã mais cheia
        ini = datetime.fromisoformat(j["inicio"])
        fim = ini + timedelta(minutes=dur)
        _gravar(cur, loc["codfilial"], dia, ini, fim, j["doca"], forn, carga, "interno", rng, agora)
        ocupados.append((j["doca"], ini, fim))
        usados.add(forn[0])
        n += 1
    return n


def montar(cur, locais, regras, hoje, agora, historico_dias=45, futuro_dias=6, semente=11):
    """Apaga a agenda e refaz: histórico, hoje (coerente com `agora`) e os próximos dias."""
    rng = random.Random(semente)
    cur.execute("DELETE FROM ag_evento; DELETE FROM ag_agendamento;")
    forn = _fornecedores(cur)
    total = 0
    for loc in locais:
        for i in range(historico_dias, 0, -1):
            total += _encher_dia(cur, loc, regras, hoje - timedelta(days=i), forn, rng, agora, rng.uniform(0.45, 0.75))
        total += _encher_dia(cur, loc, regras, hoje, forn, random.Random(semente + hash(loc["codfilial"]) % 97), agora, 0.6)
        for i in range(1, futuro_dias + 1):
            total += _encher_dia(cur, loc, regras, hoje + timedelta(days=i), forn, rng, agora, max(0.15, 0.6 - 0.08 * i))
    cur.execute("""INSERT INTO ag_config (chave, valor) VALUES ('demo_dia', %s)
                   ON CONFLICT (chave) DO UPDATE SET valor = EXCLUDED.valor""",
                (Json({"data": hoje.isoformat(), "construido_em": agora.isoformat()}),))
    return total


def refazer_hoje(cur, locais, regras, hoje, agora):
    """Só o DIA DE HOJE, coerente com a hora atual (o histórico e o futuro ficam)."""
    cur.execute("DELETE FROM ag_evento WHERE agendamento_id IN (SELECT id FROM ag_agendamento WHERE dia = %s)", (hoje,))
    cur.execute("DELETE FROM ag_agendamento WHERE dia = %s", (hoje,))
    forn = _fornecedores(cur)
    n = sum(_encher_dia(cur, loc, regras, hoje, forn, random.Random(7 + hash(loc["codfilial"]) % 97), agora, 0.6)
            for loc in locais)
    cur.execute("""INSERT INTO ag_config (chave, valor) VALUES ('demo_dia', %s)
                   ON CONFLICT (chave) DO UPDATE SET valor = EXCLUDED.valor""",
                (Json({"data": hoje.isoformat(), "construido_em": agora.isoformat()}),))
    return n


def _vaga(cur, loc, regras, dia, carga):
    """Primeira janela livre do dia para a carga — a regra de verdade, contra o que já está gravado."""
    cur.execute("SELECT doca, inicio, fim FROM ag_agendamento WHERE codfilial = %s AND dia = %s AND status = ANY(%s)",
                (loc["codfilial"], dia, list(core.OCUPA_DOCA)))
    occ = [(d, core._dt(i), core._dt(f)) for d, i, f in cur.fetchall()]
    dur = core.duracao_descarga(regras, paletes=carga["paletes"], volumes=carga["volumes"], tipo=carga["tipo"], batida=carga["batida"])
    js = core.janelas(loc, regras, dia, dur, occ, encaixe=True)
    if not js:
        return None
    ini = datetime.fromisoformat(js[len(js) // 2]["inicio"])
    return ini, ini + timedelta(minutes=dur), js[len(js) // 2]["doca"]


def destaques(cur, locais, regras, hoje, agora, pedidos, contatos, comprador, semente=5):
    """O que a apresentação mostra ao vivo nas fases 2 a 4. `pedidos`: [{numped, codfornec, fornecedor, codfilial, itens:
    [{codprod, descricao, qt, qtunitcx}]}] em aberto, dos quais os dois primeiros viram: uma entrega MENOR esperando o
    comprador e uma com a nota DIFERENTE. `contatos`: [(cod, nome)] do portal, que ganham histórico para terem nota."""
    rng = random.Random(semente)
    por = {l["codfilial"]: l for l in locais}
    loc0 = locais[0]
    for cod, nome in contatos:
        for i in (4, 8, 13, 19, 26, 33):
            dia = hoje - timedelta(days=i)
            carga = _carga(rng)
            v = _vaga(cur, loc0, regras, dia, carga)
            if v:
                _gravar(cur, loc0["codfilial"], dia, v[0], v[1], v[2], (cod, nome, "pontual"), carga, "interno", rng, agora)
    n = 0
    for k, p in enumerate(pedidos[:2]):
        loc = por.get(p["codfilial"]) or loc0
        carga = {"tipo": "seco", "batida": False, "paletes": 8 + 4 * k, "volumes": 0, "peso": None, "veiculo": "Truck"}
        v = next((x for d in range(2, 9) for x in (_vaga(cur, loc, regras, hoje + timedelta(days=d), carga),) if x), None)
        if not v:
            continue
        itens, corte = core.itens_da_entrega(
            {p["numped"]: [{**i, "qt_aberta": i["qt"]} for i in p["itens"]]},
            [{"numped": p["numped"], "codprod": i["codprod"], "qt": i["qt"] // 2 if j else 0} for j, i in enumerate(p["itens"][:2])] if k == 0 else None)
        cur.execute("""INSERT INTO ag_agendamento (codfilial, dia, inicio, fim, doca, codfornec, fornecedor, numpeds, carga, origem, status,
                         codigo, itens, corte_status, codcomprador, contato, obs)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'fornecedor',%s,%s,%s,%s,%s,'Central de entregas',%s) RETURNING id""",
                    (loc["codfilial"], v[0].date(), v[0], v[1], v[2], p["codfornec"], p["fornecedor"], [p["numped"]], Json(carga),
                     "pendente" if corte else "agendado", store.novo_codigo(), Json(itens), "pendente" if corte else None, comprador,
                     "Faltou na fábrica, completo na semana que vem" if corte else None))
        aid = cur.fetchone()[0]
        _evento(cur, aid, agora - timedelta(hours=3), "agendado", None, "pendente" if corte else "agendado",
                "Agendado pelo fornecedor." + (" Vai menos que o pedido: espera o comprador." if corte else ""))
        if not corte:
            nota = [{"codprod": i["codprod"], "descricao": i["descricao"], "qt_un": i["qt_vai"] * (1.2 if j == 0 else 1), "vl_un": 8.9}
                    for j, i in enumerate(itens)]
            conf = core.conferir_nota(itens, nota)
            cur.execute("UPDATE ag_agendamento SET nota_situacao = %s, conferencia = %s WHERE id = %s", (conf["situacao"], Json(conf), aid))
            cur.execute("INSERT INTO ag_nota (agendamento_id, chave, numero, emissao, valor, origem, itens) VALUES (%s,%s,%s,%s,%s,'erp',%s)",
                        (aid, "9" * 36 + f"{aid:08d}", "48213", hoje, round(sum(x["qt_un"] * x["vl_un"] for x in nota), 2), Json(nota)))
            _evento(cur, aid, agora - timedelta(hours=1), "nota", None, None, "Nota 48213 DIFERENTE do pedido.")
        n += 1
    return n


def talvez_refazer_hoje(locais, regras):
    """Chamado ao abrir o dia de hoje na demo: refaz se o dia ainda não foi tocado por ninguém e a
    última montagem tem mais de 30 min (ou é de outro dia)."""
    if not ligado():
        return False
    agora = core.agora_brt()
    hoje = agora.date()
    with store._conn() as c, c.cursor() as cur:
        cur.execute("SELECT valor FROM ag_config WHERE chave = 'demo_dia'")
        r = cur.fetchone()
        info = r[0] if r and r[0] else {}
        recente = info.get("data") == hoje.isoformat() and \
            agora - datetime.fromisoformat(info["construido_em"]) < timedelta(minutes=30)
        if recente:
            return False
        cur.execute("""SELECT 1 FROM ag_evento e JOIN ag_agendamento a ON a.id = e.agendamento_id
                        WHERE a.dia = %s AND e.usuario_id IS NOT NULL LIMIT 1""", (hoje,))
        if cur.fetchone():
            return False                     # alguém já mexeu no dia: a demo é dele agora
        cur.execute("SELECT pg_try_advisory_xact_lock(hashtext('ag:demo'))")
        if not cur.fetchone()[0]:
            return False
        refazer_hoje(cur, locais, regras, hoje, agora)
    return True
