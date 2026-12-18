"""Tabelas do módulo Negociação (Postgres do app, o mesmo do `estoque/store.py`).

O DDL é a fonte única: o `init_db.py` o aplica quando o módulo está ligado, e o `garantir()`
o reaplica em runtime como rede de segurança (Postgres que subiu depois do app).

Regras que o desenho protege:
- **Quantidade sempre em UNIDADES** (`neg_item.qt_un`). Caixa é só visão na tela — o Winthor
  multiplica preço × quantidade literal, e quantidade em caixa chegando ao pedido produz valor
  errado sem erro (armadilha do pedido de compra, README do Compras).
- **Histórico só recebe inclusão** (`neg_evento`). Negociação não se apaga: exclusão lógica
  (`excluido_em`), como o plano de ação do cliente.
- **Alçada fica no COMPRADOR** (`neg_comprador`, chave = código do comprador), não no usuário:
  um comprador pode ter dois logins, e apagar um login não pode apagar a regra (lição da meta
  de margem).
- Datas e horas com fuso (`TIMESTAMPTZ`): o banco de produção roda em UTC (lição do multpel_log).
"""
import json
import os
from contextlib import contextmanager

import psycopg2

DDL = """
ALTER TABLE multpel_users ADD COLUMN IF NOT EXISTS gestor_compras BOOLEAN DEFAULT false;

CREATE TABLE IF NOT EXISTS neg_negociacao (
    id                SERIAL PRIMARY KEY,
    unidade           TEXT,
    codfornec         INTEGER,
    fornecedor        TEXT,
    codcomprador      INTEGER,
    comprador         TEXT,
    tipo              TEXT NOT NULL DEFAULT 'regular',
    status            TEXT NOT NULL DEFAULT 'conversa',
    motivo_perda      TEXT,
    entrega_prevista  DATE,
    prazo_resposta    DATE,
    contrapartida     TEXT,
    obs               TEXT,
    verba_valor       NUMERIC,
    verba_motivo      TEXT,
    verba_vencimento  DATE,
    valor_merc        NUMERIC,
    valor_nf          NUMERIC,
    pedido_id         INTEGER,
    criado_por        INTEGER,
    criado_em         TIMESTAMPTZ DEFAULT now(),
    atualizado_em     TIMESTAMPTZ DEFAULT now(),
    fechado_em        TIMESTAMPTZ,
    excluido_em       TIMESTAMPTZ,
    excluido_por      INTEGER
);
CREATE INDEX IF NOT EXISTS ix_neg_comprador_status ON neg_negociacao (codcomprador, status);
CREATE INDEX IF NOT EXISTS ix_neg_fornec ON neg_negociacao (codfornec);

CREATE TABLE IF NOT EXISTS neg_item (
    id             SERIAL PRIMARY KEY,
    negociacao_id  INTEGER NOT NULL REFERENCES neg_negociacao(id),
    codprod        INTEGER,
    descricao      TEXT,
    qt_un          NUMERIC NOT NULL,
    custo_un       NUMERIC NOT NULL,
    custo_ref      NUMERIC,
    preco_venda    NUMERIC,
    qtunitcx       NUMERIC,
    perc_ipi       NUMERIC,
    perc_st        NUMERIC
);
CREATE INDEX IF NOT EXISTS ix_neg_item_neg ON neg_item (negociacao_id);
CREATE INDEX IF NOT EXISTS ix_neg_item_prod ON neg_item (codprod);

CREATE TABLE IF NOT EXISTS neg_evento (
    id             SERIAL PRIMARY KEY,
    negociacao_id  INTEGER NOT NULL REFERENCES neg_negociacao(id),
    quando         TIMESTAMPTZ DEFAULT now(),
    usuario_id     INTEGER,
    usuario_nome   TEXT,
    tipo           TEXT NOT NULL,
    de_status      TEXT,
    para_status    TEXT,
    texto          TEXT
);
CREATE INDEX IF NOT EXISTS ix_neg_evento_neg ON neg_evento (negociacao_id, quando);

CREATE TABLE IF NOT EXISTS neg_comprador (
    codcomprador   INTEGER PRIMARY KEY,
    alcada         NUMERIC,
    sem_limite     BOOLEAN DEFAULT false,
    atualizado_em  TIMESTAMPTZ DEFAULT now(),
    atualizado_por INTEGER
);

CREATE TABLE IF NOT EXISTS neg_config (
    chave          TEXT PRIMARY KEY,
    valor          JSONB,
    atualizado_em  TIMESTAMPTZ DEFAULT now(),
    atualizado_por INTEGER
);

-- fase 1: o valor (com impostos) que o gestor liberou — editar para MENOS não volta a pedir aval;
-- economia e margem gravadas ao salvar, para a lista não recalcular item a item.
ALTER TABLE neg_negociacao ADD COLUMN IF NOT EXISTS valor_liberado NUMERIC;
ALTER TABLE neg_negociacao ADD COLUMN IF NOT EXISTS economia NUMERIC;
ALTER TABLE neg_negociacao ADD COLUMN IF NOT EXISTS economia_pct NUMERIC;
ALTER TABLE neg_negociacao ADD COLUMN IF NOT EXISTS margem NUMERIC;
"""


def get_db():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "multpel_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
        connect_timeout=5,
    )


@contextmanager
def _conn():
    """Conexão que GRAVA no fim e FECHA sempre. ⚠️ `with psycopg2.connect() as c` só fecha a
    transação, não a conexão — usado direto, cada requisição deixaria uma conexão aberta."""
    c = get_db()
    try:
        with c:
            yield c
    finally:
        c.close()


_PRONTO = False


def garantir():
    """Aplica o DDL uma vez por processo. Falha não derruba nada: devolve False e a rota
    responde com erro claro em vez de 500."""
    global _PRONTO
    if _PRONTO:
        return True
    try:
        with _conn() as c, c.cursor() as cur:
            cur.execute(DDL)
        _PRONTO = True
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] tabelas indisponiveis ({e}).")
    return _PRONTO


from psycopg2.extras import Json, RealDictCursor  # noqa: E402

_CAMPOS_NEG = ("unidade", "codfornec", "fornecedor", "codcomprador", "comprador", "tipo",
               "entrega_prevista", "prazo_resposta", "contrapartida", "obs", "verba_valor",
               "verba_motivo", "verba_vencimento")
_CAMPOS_ITEM = ("codprod", "descricao", "qt_un", "custo_un", "custo_ref", "preco_venda",
                "qtunitcx", "perc_ipi", "perc_st")


def _iso(row):
    for k, v in list(row.items()):
        if hasattr(v, "isoformat"):
            row[k] = v.isoformat()
        elif v is not None and type(v).__name__ == "Decimal":
            row[k] = float(v)
    return row


def _inserir_itens(cur, neg_id, itens):
    for it in itens:
        cur.execute(f"INSERT INTO neg_item (negociacao_id, {', '.join(_CAMPOS_ITEM)}) "
                    f"VALUES (%s, {', '.join(['%s'] * len(_CAMPOS_ITEM))})",
                    (neg_id, *[it.get(k) for k in _CAMPOS_ITEM]))


def _evento(cur, neg_id, quem, tipo, texto=None, de=None, para=None):
    cur.execute("""INSERT INTO neg_evento (negociacao_id, usuario_id, usuario_nome, tipo, de_status,
                   para_status, texto) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (neg_id, quem.get("id"), quem.get("nome"), tipo, de, para, texto))


def criar(dados, itens, val, status, quem, texto_evento):
    """Grava a negociação, os itens e o primeiro evento numa transação só."""
    with _conn() as c, c.cursor() as cur:
        cur.execute(f"""INSERT INTO neg_negociacao ({', '.join(_CAMPOS_NEG)}, status, valor_merc,
                        valor_nf, economia, economia_pct, margem, criado_por)
                        VALUES ({', '.join(['%s'] * len(_CAMPOS_NEG))}, %s,%s,%s,%s,%s,%s,%s)
                        RETURNING id""",
                    (*[dados.get(k) for k in _CAMPOS_NEG], status, val["merc"], val["nf"],
                     val["economia"], val["economia_pct"], val["margem"], quem.get("id")))
        neg_id = cur.fetchone()[0]
        _inserir_itens(cur, neg_id, itens)
        _evento(cur, neg_id, quem, "registro", texto_evento, None, status)
    return neg_id


def atualizar(neg_id, dados, itens, val, status_antes, status, quem, texto_evento):
    """Troca cabeçalho e itens (os itens são reescritos; o HISTÓRICO não — só recebe o evento)."""
    with _conn() as c, c.cursor() as cur:
        sets = ", ".join(f"{k} = %s" for k in _CAMPOS_NEG)
        cur.execute(f"""UPDATE neg_negociacao SET {sets}, status=%s, valor_merc=%s, valor_nf=%s,
                        economia=%s, economia_pct=%s, margem=%s, atualizado_em=now() WHERE id=%s""",
                    (*[dados.get(k) for k in _CAMPOS_NEG], status, val["merc"], val["nf"],
                     val["economia"], val["economia_pct"], val["margem"], neg_id))
        cur.execute("DELETE FROM neg_item WHERE negociacao_id = %s", (neg_id,))
        _inserir_itens(cur, neg_id, itens)
        _evento(cur, neg_id, quem, "edicao", texto_evento, status_antes, status)


def acao(neg_id, quem, tipo, de, para, texto=None, extra=None):
    """Muda a situação (ou só comenta) e registra no histórico."""
    extra = dict(extra or {})
    with _conn() as c, c.cursor() as cur:
        if para != de or extra:
            sets = ["status = %s", "atualizado_em = now()"] + [f"{k} = %s" for k in extra]
            if para == "fechada":
                sets.append("fechado_em = now()")
            cur.execute(f"UPDATE neg_negociacao SET {', '.join(sets)} WHERE id = %s",
                        (para, *extra.values(), neg_id))
        _evento(cur, neg_id, quem, tipo, texto, de, para)


def obter(neg_id):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM neg_negociacao WHERE id = %s AND excluido_em IS NULL", (neg_id,))
        neg = cur.fetchone()
        if not neg:
            return None
        cur.execute("SELECT * FROM neg_item WHERE negociacao_id = %s ORDER BY id", (neg_id,))
        itens = [_iso(dict(r)) for r in cur.fetchall()]
        cur.execute("SELECT * FROM neg_evento WHERE negociacao_id = %s ORDER BY quando, id", (neg_id,))
        eventos = [_iso(dict(r)) for r in cur.fetchall()]
    return {**_iso(dict(neg)), "itens": itens, "eventos": eventos}


def listar(codcomprador=None, desde=None):
    """Negociações (mais novas primeiro), com o resumo dos itens. `codcomprador` restringe."""
    filtros, args = ["n.excluido_em IS NULL"], []
    if codcomprador:
        filtros.append("n.codcomprador = %s")
        args.append(codcomprador)
    if desde:
        filtros.append("(n.status IN ('conversa','fornecedor','gestor','liberada') OR n.atualizado_em >= %s)")
        args.append(desde)
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""
            SELECT n.*, COALESCE(i.n_itens, 0) AS n_itens, i.primeiro, i.codprods,
                   (SELECT max(e.quando) FROM neg_evento e WHERE e.negociacao_id = n.id) AS ultimo_evento
              FROM neg_negociacao n
              LEFT JOIN LATERAL (
                  SELECT count(*) AS n_itens, (array_agg(descricao ORDER BY qt_un * custo_un DESC))[1] AS primeiro,
                         array_agg(codprod) AS codprods
                    FROM neg_item WHERE negociacao_id = n.id) i ON true
             WHERE {' AND '.join(filtros)}
             ORDER BY n.atualizado_em DESC, n.id DESC
             LIMIT 500""", args)
        return [_iso(dict(r)) for r in cur.fetchall()]


def abertas():
    """Todas as negociações em aberto — para o orçamento comprometido e os conflitos."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT n.id, n.codcomprador, n.comprador, n.codfornec, n.fornecedor, n.valor_nf, n.unidade,
                   n.status, n.prazo_resposta, n.atualizado_em, n.valor_liberado,
                   COALESCE((SELECT array_agg(codprod ORDER BY id) FROM neg_item WHERE negociacao_id = n.id), '{}') AS itens,
                   COALESCE((SELECT array_agg(descricao ORDER BY id) FROM neg_item WHERE negociacao_id = n.id), '{}') AS descricoes
              FROM neg_negociacao n
             WHERE n.excluido_em IS NULL AND n.status IN ('conversa','fornecedor','gestor','liberada')""")
        return [_iso(dict(r)) for r in cur.fetchall()]


# ───────────── alçada (por COMPRADOR) e configuração ─────────────
def alcadas():
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT codcomprador, alcada, sem_limite FROM neg_comprador")
        return {r["codcomprador"]: _iso(dict(r)) for r in cur.fetchall()}


def salvar_alcada(codcomprador, alcada, sem_limite, uid):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO neg_comprador (codcomprador, alcada, sem_limite, atualizado_em, atualizado_por)
                       VALUES (%s,%s,%s,now(),%s)
                       ON CONFLICT (codcomprador) DO UPDATE SET alcada=EXCLUDED.alcada,
                         sem_limite=EXCLUDED.sem_limite, atualizado_em=now(), atualizado_por=EXCLUDED.atualizado_por""",
                    (codcomprador, alcada, bool(sem_limite), uid))
        # auditoria no mesmo lugar do resto do app: alçada decide o que a pessoa fecha sozinha
        cur.execute("INSERT INTO multpel_log (usuario_id, rota, parametros) VALUES (%s, %s, %s)",
                    (uid, "negociacao:alcada", json.dumps({"codcomprador": codcomprador,
                                                           "alcada": alcada, "sem_limite": bool(sem_limite)})))


def log(uid, rota, parametros):
    """Auditoria no `multpel_log`, o mesmo lugar do resto do app."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("INSERT INTO multpel_log (usuario_id, rota, parametros) VALUES (%s, %s, %s)",
                    (uid, rota, json.dumps(parametros)))


def config(chave, padrao=None):
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT valor FROM neg_config WHERE chave = %s", (chave,))
        r = cur.fetchone()
    return r[0] if r and r[0] is not None else padrao


def config_set(chave, valor, uid):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO neg_config (chave, valor, atualizado_em, atualizado_por)
                       VALUES (%s,%s,now(),%s)
                       ON CONFLICT (chave) DO UPDATE SET valor=EXCLUDED.valor, atualizado_em=now(),
                         atualizado_por=EXCLUDED.atualizado_por""", (chave, Json(valor), uid))


def usuario(uid):
    """{gestor_compras, codcomprador, nome} do usuário logado, lido na hora (sem mexer no login)."""
    if not uid:
        return {}
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT COALESCE(gestor_compras, false), codcomprador, nome "
                    "FROM multpel_users WHERE id = %s", (uid,))
        r = cur.fetchone()
    return {"gestor_compras": bool(r[0]), "codcomprador": r[1], "nome": r[2]} if r else {}
