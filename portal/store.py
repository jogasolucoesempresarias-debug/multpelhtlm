"""Tabelas do Portal do Fornecedor (Postgres do app).

Quem entra é um CONTATO (uma pessoa: o vendedor do atacadista, o representante de várias indústrias),
ligado a um ou mais fornecedores do cadastro. Nunca vira usuário do sistema do mercado: não tem
senha, não tem área, não usa a sessão do app.

Regras que o desenho protege:
- **Só o HASH** do link de entrada e da sessão vai para o banco (quem lê o banco não entra);
- link de entrada vale 15 minutos e serve UMA vez (`usado_em` marcado na mesma transação que cria a
  sessão — dois cliques no mesmo link não abrem duas sessões);
- contato desativado não entra e perde as sessões abertas na hora;
- link e sessão vencidos são apagados (LGPD: não guardar o que não serve mais).
"""
import hashlib
import os
import secrets
from contextlib import contextmanager
from datetime import timedelta, timezone

import psycopg2
from psycopg2.extras import RealDictCursor

LINK_MINUTOS = 15
SESSAO_HORAS = 12

DDL = """
CREATE TABLE IF NOT EXISTS portal_contato (
    id            SERIAL PRIMARY KEY,
    email         TEXT NOT NULL,
    nome          TEXT,
    telefone      TEXT,
    ativo         BOOLEAN NOT NULL DEFAULT true,
    criado_em     TIMESTAMPTZ DEFAULT now(),
    criado_por    TEXT,
    ultimo_acesso TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS portal_contato_email ON portal_contato (lower(email));

CREATE TABLE IF NOT EXISTS portal_vinculo (
    contato_id  INTEGER NOT NULL REFERENCES portal_contato(id) ON DELETE CASCADE,
    codfornec   INTEGER NOT NULL,
    fornecedor  TEXT,
    PRIMARY KEY (contato_id, codfornec)
);
CREATE INDEX IF NOT EXISTS portal_vinculo_forn ON portal_vinculo (codfornec);

CREATE TABLE IF NOT EXISTS portal_token (
    hash        TEXT PRIMARY KEY,
    contato_id  INTEGER NOT NULL REFERENCES portal_contato(id) ON DELETE CASCADE,
    criado_em   TIMESTAMPTZ DEFAULT now(),
    expira_em   TIMESTAMPTZ NOT NULL,
    usado_em    TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS portal_sessao (
    hash        TEXT PRIMARY KEY,
    contato_id  INTEGER NOT NULL REFERENCES portal_contato(id) ON DELETE CASCADE,
    criado_em   TIMESTAMPTZ DEFAULT now(),
    expira_em   TIMESTAMPTZ NOT NULL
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
    """Grava no fim e FECHA sempre (mesma regra do `negociacao/store.py`)."""
    c = get_db()
    try:
        with c:
            yield c
    finally:
        c.close()


BRT = timezone(timedelta(hours=-3), "BRT")


def _iso(row):
    """Hora com fuso sai no horário de Brasília (o banco de produção roda em UTC)."""
    for k, v in list(row.items()):
        if hasattr(v, "isoformat"):
            row[k] = (v.astimezone(BRT) if getattr(v, "tzinfo", None) else v).isoformat()
    return row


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
        print(f"[portal] tabelas indisponiveis ({e}).")
    return _PRONTO


def _hash(codigo):
    return hashlib.sha256(codigo.encode()).hexdigest()


def email_norm(email):
    return (email or "").strip().lower()


# ───────────────────────── contatos (quem o mercado cadastra) ─────────────────────────

def contatos_listar(codfornecs=None):
    """Contatos com os fornecedores de cada um. `codfornecs` filtra quem atende algum deles."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        sql = "SELECT * FROM portal_contato"
        args = ()
        if codfornecs:
            sql += " WHERE id IN (SELECT contato_id FROM portal_vinculo WHERE codfornec = ANY(%s))"
            args = ([int(x) for x in codfornecs],)
        cur.execute(sql + " ORDER BY ativo DESC, lower(coalesce(nome, email))", args)
        cts = [_iso(dict(r)) for r in cur.fetchall()]
        if cts:
            cur.execute("SELECT contato_id, codfornec, fornecedor FROM portal_vinculo WHERE contato_id = ANY(%s) ORDER BY fornecedor",
                        ([x["id"] for x in cts],))
            por = {}
            for r in cur.fetchall():
                por.setdefault(r["contato_id"], []).append({"codfornec": r["codfornec"], "fornecedor": r["fornecedor"]})
            for x in cts:
                x["fornecedores"] = por.get(x["id"], [])
    return cts


def contato_obter(cid):
    L = [x for x in contatos_listar() if x["id"] == cid]
    return L[0] if L else None


def contato_salvar(dados, fornecedores, quem, cid=None):
    """Cria ou altera um contato e troca os fornecedores dele. → id. E-mail repetido → ValueError.
    Desativar ou trocar o e-mail apaga as sessões e links abertos (sai na hora)."""
    email = email_norm(dados.get("email"))
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT id FROM portal_contato WHERE lower(email) = %s AND id IS DISTINCT FROM %s", (email, cid))
        if cur.fetchone():
            raise ValueError("Já existe um contato com este e-mail.")
        if cid is None:
            cur.execute("""INSERT INTO portal_contato (email, nome, telefone, ativo, criado_por)
                           VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                        (email, dados.get("nome"), dados.get("telefone"), bool(dados.get("ativo", True)), quem))
            cid = cur.fetchone()[0]
        else:
            cur.execute("SELECT lower(email) FROM portal_contato WHERE id = %s", (cid,))
            antes = cur.fetchone()
            if not antes:
                return None
            cur.execute("UPDATE portal_contato SET email=%s, nome=%s, telefone=%s, ativo=%s WHERE id=%s",
                        (email, dados.get("nome"), dados.get("telefone"), bool(dados.get("ativo", True)), cid))
            if not dados.get("ativo", True) or antes[0] != email:   # desativou ou trocou o e-mail: sai na hora
                cur.execute("DELETE FROM portal_sessao WHERE contato_id = %s", (cid,))
                cur.execute("DELETE FROM portal_token WHERE contato_id = %s", (cid,))
        cur.execute("DELETE FROM portal_vinculo WHERE contato_id = %s", (cid,))
        for f in fornecedores:
            cur.execute("INSERT INTO portal_vinculo (contato_id, codfornec, fornecedor) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                        (cid, int(f["codfornec"]), f.get("fornecedor")))
    return cid


# ───────────────────────── entrar: link por e-mail ─────────────────────────

def link_criar(email):
    """Contato ATIVO com este e-mail → (código do link, contato). Senão (None, None).
    Aproveita para apagar o que já venceu."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("DELETE FROM portal_token WHERE expira_em < now() - interval '1 day'")
        cur.execute("DELETE FROM portal_sessao WHERE expira_em < now()")
        cur.execute("""SELECT * FROM portal_contato WHERE lower(email) = %s AND ativo
                         AND EXISTS (SELECT 1 FROM portal_vinculo v WHERE v.contato_id = portal_contato.id)""",
                    (email_norm(email),))
        ct = cur.fetchone()
        if not ct:
            return None, None
        codigo = secrets.token_urlsafe(24)                      # 192 bits
        cur.execute("INSERT INTO portal_token (hash, contato_id, expira_em) VALUES (%s,%s, now() + %s)",
                    (_hash(codigo), ct["id"], timedelta(minutes=LINK_MINUTOS)))
    return codigo, dict(ct)


def link_valido(codigo):
    """O link ainda serve? (não usado, não vencido, contato ativo). Não gasta o link."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""SELECT 1 FROM portal_token t JOIN portal_contato ct ON ct.id = t.contato_id
                       WHERE t.hash = %s AND t.usado_em IS NULL AND t.expira_em > now() AND ct.ativo""",
                    (_hash(codigo or ""),))
        return cur.fetchone() is not None


def link_usar(codigo):
    """Gasta o link (uma vez só) e abre a sessão. → código da sessão, ou None."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""UPDATE portal_token t SET usado_em = now()
                       FROM portal_contato ct
                       WHERE t.hash = %s AND t.usado_em IS NULL AND t.expira_em > now()
                         AND ct.id = t.contato_id AND ct.ativo
                       RETURNING t.contato_id""", (_hash(codigo or ""),))
        r = cur.fetchone()
        if not r:
            return None
        sessao = secrets.token_urlsafe(32)
        cur.execute("INSERT INTO portal_sessao (hash, contato_id, expira_em) VALUES (%s,%s, now() + %s)",
                    (_hash(sessao), r[0], timedelta(hours=SESSAO_HORAS)))
        cur.execute("UPDATE portal_contato SET ultimo_acesso = now() WHERE id = %s", (r[0],))
    return sessao


def sessao_contato(sessao):
    """Contato da sessão (ativo, sessão não vencida), com os fornecedores dele. Senão None."""
    if not sessao:
        return None
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT ct.id, ct.email, ct.nome FROM portal_sessao s JOIN portal_contato ct ON ct.id = s.contato_id
                       WHERE s.hash = %s AND s.expira_em > now() AND ct.ativo""", (_hash(sessao),))
        ct = cur.fetchone()
        if not ct:
            return None
        cur.execute("SELECT codfornec, fornecedor FROM portal_vinculo WHERE contato_id = %s ORDER BY fornecedor", (ct["id"],))
        ct = dict(ct)
        ct["fornecedores"] = [dict(r) for r in cur.fetchall()]
    return ct


def sessao_encerrar(sessao):
    with _conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM portal_sessao WHERE hash = %s", (_hash(sessao or ""),))
