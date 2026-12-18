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
-- fase 1: o agendamento e o histórico (só inclusão) da portaria
CREATE TABLE IF NOT EXISTS ag_agendamento (
    id              SERIAL PRIMARY KEY,
    codfilial       VARCHAR(10) NOT NULL,
    dia             DATE NOT NULL,
    inicio          TIMESTAMPTZ NOT NULL,
    fim             TIMESTAMPTZ NOT NULL,
    doca            INTEGER NOT NULL,
    codfornec       INTEGER,
    fornecedor      TEXT,
    numpeds         INTEGER[] DEFAULT '{}',
    carga           JSONB,
    placa           VARCHAR(10),
    obs             TEXT,
    origem          VARCHAR(12) NOT NULL DEFAULT 'interno',
    status          VARCHAR(16) NOT NULL DEFAULT 'agendado',
    motivo          VARCHAR(20),
    chegou_em       TIMESTAMPTZ,
    doca_em         TIMESTAMPTZ,
    descarregou_em  TIMESTAMPTZ,
    liberado_em     TIMESTAMPTZ,
    recusado_em     TIMESTAMPTZ,
    cancelado_em    TIMESTAMPTZ,
    criado_por      INTEGER,
    criado_em       TIMESTAMPTZ DEFAULT now(),
    atualizado_em   TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ag_agendamento_dia ON ag_agendamento (codfilial, dia);
CREATE INDEX IF NOT EXISTS ag_agendamento_forn ON ag_agendamento (codfornec, dia);
CREATE TABLE IF NOT EXISTS ag_evento (
    id              SERIAL PRIMARY KEY,
    agendamento_id  INTEGER NOT NULL REFERENCES ag_agendamento(id),
    quando          TIMESTAMPTZ NOT NULL DEFAULT now(),
    usuario_id      INTEGER,
    usuario_nome    TEXT,
    tipo            VARCHAR(20) NOT NULL,
    de_status       VARCHAR(16),
    para_status     VARCHAR(16),
    texto           TEXT,
    chave           VARCHAR(64) UNIQUE
);
CREATE INDEX IF NOT EXISTS ag_evento_ag ON ag_evento (agendamento_id, quando);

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


# ───────────────────────── fase 1: agendamentos ─────────────────────────
from psycopg2.extras import RealDictCursor  # noqa: E402

_COLS = ("id", "codfilial", "dia", "inicio", "fim", "doca", "codfornec", "fornecedor", "numpeds", "carga", "placa",
         "obs", "origem", "status", "motivo", "chegou_em", "doca_em", "descarregou_em", "liberado_em",
         "recusado_em", "cancelado_em", "criado_em")


def _iso(r):
    r = dict(r)
    for k, v in list(r.items()):
        if hasattr(v, "isoformat"):
            r[k] = v.isoformat()
    return r


def ocupados(cur, codfilial, ini, fim, excluir=None):
    """[(doca, ini, fim, origem)] que tomam doca entre ini e fim (cancelado, recusado e não
    compareceu liberam a doca)."""
    cur.execute("""SELECT doca, inicio, fim, origem FROM ag_agendamento
                    WHERE codfilial = %s AND inicio < %s AND fim > %s AND id <> %s
                      AND status IN ('agendado','chegou','na_doca','descarregado','liberado')""",
                (codfilial, fim, ini, excluir or 0))
    return cur.fetchall()


def ocupados_do_dia(codfilial, dia):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""SELECT doca, inicio, fim, origem FROM ag_agendamento
                        WHERE codfilial = %s AND dia = %s
                          AND status IN ('agendado','chegou','na_doca','descarregado','liberado')""", (codfilial, dia))
        return cur.fetchall()


def criar(dados, quem, escolher_doca):
    """Grava o agendamento SEM agenda dupla: trava o local (advisory lock da transação), relê o que
    está ocupado e só então escolhe a doca. Dois pedidos no último horário ao mesmo tempo → o
    segundo recebe None (a tela diz "esse horário acabou de ser ocupado")."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("ag:" + dados["codfilial"],))
        occ = ocupados(cur, dados["codfilial"], dados["inicio"], dados["fim"])
        doca = escolher_doca([(o["doca"], o["inicio"], o["fim"]) for o in occ], dados.get("doca"))
        if not doca:
            return None
        cur.execute("""INSERT INTO ag_agendamento (codfilial, dia, inicio, fim, doca, codfornec, fornecedor, numpeds,
                         carga, placa, obs, origem, status, chegou_em, criado_por)
                       VALUES (%(codfilial)s, %(dia)s, %(inicio)s, %(fim)s, %(doca)s, %(codfornec)s, %(fornecedor)s,
                         %(numpeds)s, %(carga)s, %(placa)s, %(obs)s, %(origem)s, %(status)s, %(chegou_em)s, %(uid)s)
                       RETURNING id""",
                    {**dados, "doca": doca, "carga": Json(dados.get("carga")), "uid": quem["id"],
                     "status": dados.get("status", "agendado"), "chegou_em": dados.get("chegou_em"),
                     "numpeds": dados.get("numpeds") or []})
        aid = cur.fetchone()["id"]
        cur.execute("""INSERT INTO ag_evento (agendamento_id, usuario_id, usuario_nome, tipo, para_status, texto)
                       VALUES (%s,%s,%s,%s,%s,%s)""",
                    (aid, quem["id"], quem["nome"], "encaixe" if dados["origem"] == "encaixe" else "agendado",
                     dados.get("status", "agendado"), dados.get("texto")))
        return {"id": aid, "doca": doca}


def dia(codfilial, d):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"SELECT {', '.join(_COLS)} FROM ag_agendamento WHERE codfilial = %s AND dia = %s "
                    "AND status <> 'cancelado' ORDER BY inicio, doca", (codfilial, d))
        return [_iso(r) for r in cur.fetchall()]


def obter(aid):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"SELECT {', '.join(_COLS)} FROM ag_agendamento WHERE id = %s", (aid,))
        r = cur.fetchone()
        if not r:
            return None
        cur.execute("SELECT quando, usuario_nome, tipo, de_status, para_status, texto FROM ag_evento "
                    "WHERE agendamento_id = %s ORDER BY quando, id", (aid,))
        return {**_iso(r), "eventos": [_iso(e) for e in cur.fetchall()]}


def toque_ja_gravado(chave):
    if not chave:
        return False
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT 1 FROM ag_evento WHERE chave = %s", (chave,))
        return cur.fetchone() is not None


def aplicar(aid, acao, para, campo, quando, quem, chave, extra=None, texto=None):
    """Muda o status e grava a hora. Idempotente pela `chave` (a fila do tablet reenvia o mesmo
    toque quando a rede volta): toque já gravado → devolve 'repetido' sem mexer em nada."""
    extra = extra or {}
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        if chave:
            cur.execute("SELECT 1 FROM ag_evento WHERE chave = %s", (chave,))
            if cur.fetchone():
                return "repetido"
        cur.execute("SELECT status FROM ag_agendamento WHERE id = %s FOR UPDATE", (aid,))
        r = cur.fetchone()
        if not r:
            return None
        sets, vals = ["status = %s", "atualizado_em = now()"], [para]
        if campo:
            sets.append(f"{campo} = %s"); vals.append(quando)
        for k in ("doca", "placa", "motivo"):
            if extra.get(k) is not None:
                sets.append(f"{k} = %s"); vals.append(extra[k])
        cur.execute(f"UPDATE ag_agendamento SET {', '.join(sets)} WHERE id = %s", vals + [aid])
        cur.execute("""INSERT INTO ag_evento (agendamento_id, quando, usuario_id, usuario_nome, tipo, de_status,
                         para_status, texto, chave) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (aid, quando, quem["id"], quem["nome"], acao, r["status"], para, texto, chave))
        return "ok"


def desfazer(aid, quem, janela_min=10):
    """Volta o ÚLTIMO passo da portaria, se foi da mesma pessoa há poucos minutos. O histórico
    não perde nada: o passo fica e o "desfeito" entra depois dele."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT id, tipo, de_status, para_status, usuario_id, quando FROM ag_evento
                        WHERE agendamento_id = %s ORDER BY quando DESC, id DESC LIMIT 1""", (aid,))
        e = cur.fetchone()
        if not e or e["tipo"] not in ("chegou", "doca", "descarregou", "liberar", "recusar", "nao_veio", "cancelar") \
                or e["usuario_id"] != quem["id"]:
            return None
        cur.execute("SELECT now() - %s > %s * interval '1 minute' AS velho", (e["quando"], janela_min))
        if cur.fetchone()["velho"]:
            return None
        campo = {"chegou": "chegou_em", "doca": "doca_em", "descarregou": "descarregou_em", "liberar": "liberado_em",
                 "recusar": "recusado_em", "cancelar": "cancelado_em"}.get(e["tipo"])
        sets = ["status = %s", "atualizado_em = now()"] + ([f"{campo} = NULL"] if campo else [])
        if e["tipo"] == "recusar":
            sets.append("motivo = NULL")
        cur.execute(f"UPDATE ag_agendamento SET {', '.join(sets)} WHERE id = %s", (e["de_status"], aid))
        cur.execute("""INSERT INTO ag_evento (agendamento_id, usuario_id, usuario_nome, tipo, de_status, para_status, texto)
                       VALUES (%s,%s,%s,'desfeito',%s,%s,%s)""",
                    (aid, quem["id"], quem["nome"], e["para_status"], e["de_status"], f"Desfeito: {e['tipo']}"))
        return e["de_status"]


def marcar_nao_compareceu(ids):
    """Automático (passou da tolerância): sem usuário, com o motivo no histórico."""
    if not ids:
        return
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE ag_agendamento SET status = 'nao_compareceu', atualizado_em = now() "
                    "WHERE id = ANY(%s) AND status = 'agendado'", (list(ids),))
        for i in ids:
            cur.execute("""INSERT INTO ag_evento (agendamento_id, tipo, de_status, para_status, texto)
                           VALUES (%s, 'nao_veio', 'agendado', 'nao_compareceu', 'Automático: passou da tolerância sem chegar.')""", (i,))


def periodo(codfilial, ini, fim):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        filtro = "AND codfilial = %s" if codfilial else ""
        args = [ini, fim] + ([codfilial] if codfilial else [])
        cur.execute(f"SELECT {', '.join(_COLS)} FROM ag_agendamento WHERE dia BETWEEN %s AND %s {filtro}", args)
        return [_iso(r) for r in cur.fetchall()]


def numpeds_agendados(codfilial, desde):
    """Pedidos do ERP que já têm agendamento ativo (para a lista de "sem agendamento")."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""SELECT DISTINCT unnest(numpeds) FROM ag_agendamento
                        WHERE codfilial = %s AND dia >= %s AND status NOT IN ('cancelado','recusado','nao_compareceu')""",
                    (codfilial, desde))
        return {r[0] for r in cur.fetchall()}
