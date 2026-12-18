"""Tabelas do módulo Agendamento (Postgres do app, o mesmo do `estoque/store.py`).

O DDL é a fonte única: o `init_db.py` o aplica quando o módulo está ligado, e o `garantir()` o
reaplica em runtime como rede de segurança (Postgres que subiu depois do app).

- **Local de recebimento = filial de estoque** (a mesma "filial de entrega" da Negociação): é o
  lugar físico onde o caminhão descarrega. Local sem linha aqui ainda não foi configurado e usa o
  padrão do `core` (a tela mostra "não configurado").
- Datas e horas com fuso (`TIMESTAMPTZ`): o banco de produção roda em UTC.
- Toda mudança de configuração vai para o `multpel_log` (mesmo lugar do resto do app).
"""
import json
import os
from contextlib import contextmanager

import psycopg2
from psycopg2.extras import Json

DDL = """
ALTER TABLE multpel_users ADD COLUMN IF NOT EXISTS gestor_recebimento BOOLEAN DEFAULT false;

CREATE TABLE IF NOT EXISTS ag_local (
    codfilial      VARCHAR(10) PRIMARY KEY,
    ativo          BOOLEAN NOT NULL DEFAULT true,
    docas          INTEGER NOT NULL DEFAULT 1,
    horarios       JSONB NOT NULL,
    atualizado_em  TIMESTAMPTZ DEFAULT now(),
    atualizado_por INTEGER
);
CREATE TABLE IF NOT EXISTS ag_config (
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


@contextmanager
def _conn():
    """Conexão que GRAVA no fim e FECHA sempre (`with psycopg2.connect()` só fecha a transação)."""
    c = get_db()
    try:
        with c:
            yield c
    finally:
        c.close()


_PRONTO = False


def garantir():
    global _PRONTO
    if _PRONTO:
        return True
    try:
        with _conn() as c, c.cursor() as cur:
            cur.execute(DDL)
        _PRONTO = True
    except Exception as e:                                         # noqa: BLE001
        print(f"[agendamento] tabelas indisponiveis ({e}).")
    return _PRONTO


def _log(cur, uid, rota, params):
    cur.execute("INSERT INTO multpel_log (usuario_id, rota, parametros) VALUES (%s, %s, %s)",
                (uid, rota, json.dumps(params, ensure_ascii=False)))


def usuario(uid):
    if not uid:
        return {}
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT COALESCE(gestor_recebimento, false), nome FROM multpel_users WHERE id = %s", (uid,))
        r = cur.fetchone()
    return {"gestor_recebimento": bool(r[0]), "nome": r[1]} if r else {}


def locais():
    """{codfilial: {ativo, docas, horarios, atualizado_em}} dos locais já configurados."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT codfilial, ativo, docas, horarios, atualizado_em FROM ag_local")
        return {r[0]: {"ativo": r[1], "docas": r[2], "horarios": r[3],
                       "atualizado_em": r[4].isoformat() if r[4] else None} for r in cur.fetchall()}


def salvar_local(codfilial, dados, uid):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO ag_local (codfilial, ativo, docas, horarios, atualizado_em, atualizado_por)
                       VALUES (%s,%s,%s,%s,now(),%s)
                       ON CONFLICT (codfilial) DO UPDATE SET ativo=EXCLUDED.ativo, docas=EXCLUDED.docas,
                         horarios=EXCLUDED.horarios, atualizado_em=now(), atualizado_por=EXCLUDED.atualizado_por""",
                    (codfilial, dados["ativo"], dados["docas"], Json(dados["horarios"]), uid))
        _log(cur, uid, "agendamento:local", {"codfilial": codfilial, **dados})


def config(chave, padrao=None):
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT valor FROM ag_config WHERE chave = %s", (chave,))
        r = cur.fetchone()
    return r[0] if r and r[0] is not None else padrao


def config_set(chave, valor, uid):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO ag_config (chave, valor, atualizado_em, atualizado_por) VALUES (%s,%s,now(),%s)
                       ON CONFLICT (chave) DO UPDATE SET valor=EXCLUDED.valor, atualizado_em=now(),
                         atualizado_por=EXCLUDED.atualizado_por""", (chave, Json(valor), uid))
        _log(cur, uid, f"agendamento:{chave}", valor)
