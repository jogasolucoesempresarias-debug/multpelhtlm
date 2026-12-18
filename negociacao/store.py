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
import os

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


_PRONTO = False


def garantir():
    """Aplica o DDL uma vez por processo. Falha não derruba nada: devolve False e a rota
    responde com erro claro em vez de 500."""
    global _PRONTO
    if _PRONTO:
        return True
    try:
        with get_db() as c, c.cursor() as cur:
            cur.execute(DDL)
        _PRONTO = True
    except Exception as e:                                         # noqa: BLE001
        print(f"[negociacao] tabelas indisponiveis ({e}).")
    return _PRONTO


def usuario(uid):
    """{gestor_compras, codcomprador, nome} do usuário logado, lido na hora (sem mexer no login)."""
    if not uid:
        return {}
    with get_db() as c, c.cursor() as cur:
        cur.execute("SELECT COALESCE(gestor_compras, false), codcomprador, nome "
                    "FROM multpel_users WHERE id = %s", (uid,))
        r = cur.fetchone()
    return {"gestor_compras": bool(r[0]), "codcomprador": r[1], "nome": r[2]} if r else {}
