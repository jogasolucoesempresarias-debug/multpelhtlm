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
import secrets
from contextlib import contextmanager
from datetime import timedelta

import psycopg2
from psycopg2.extras import Json

from .core import OCUPA_DOCA

# agendamento que ainda vale (o pedido já tem horário): o cancelado, o recusado e quem faltou liberam o pedido
EM_PE = OCUPA_DOCA
_LETRAS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"       # sem O/0 e I/1: o porteiro digita lendo do celular


def novo_codigo():
    return "".join(secrets.choice(_LETRAS) for _ in range(7))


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

-- fase 2: o fornecedor agenda (pelo portal ou pelo link dele)
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS codigo        VARCHAR(10);
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS itens         JSONB;
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS pedidos_txt   TEXT;
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS corte_status  VARCHAR(12);
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS corte_por     TEXT;
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS corte_em      TIMESTAMPTZ;
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS codcomprador  INTEGER;
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS contato       TEXT;
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS contato_email TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS ag_agendamento_codigo ON ag_agendamento (codigo);
-- fase 3: a nota fiscal da entrega (só o resumo: o arquivo não é guardado)
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS nota_situacao VARCHAR(12);
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS conferencia   JSONB;
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS nota_ciente_em  TIMESTAMPTZ;
ALTER TABLE ag_agendamento ADD COLUMN IF NOT EXISTS nota_ciente_por TEXT;
CREATE TABLE IF NOT EXISTS ag_nota (
    id              SERIAL PRIMARY KEY,
    agendamento_id  INTEGER NOT NULL REFERENCES ag_agendamento(id) ON DELETE CASCADE,
    chave           VARCHAR(44) NOT NULL,
    numero          TEXT,
    emissao         DATE,
    valor           NUMERIC,
    origem          VARCHAR(10) NOT NULL,
    itens           JSONB,
    recebida_em     TIMESTAMPTZ DEFAULT now(),
    UNIQUE (agendamento_id, chave)
);
CREATE INDEX IF NOT EXISTS ag_nota_chave ON ag_nota (chave);
-- o link do fornecedor: o código é ASSINADO (nada para vazar do banco); trocar a versão mata o anterior
CREATE TABLE IF NOT EXISTS ag_link (
    codfornec      INTEGER PRIMARY KEY,
    versao         INTEGER NOT NULL DEFAULT 1,
    ativo          BOOLEAN NOT NULL DEFAULT true,
    ultimo_acesso  TIMESTAMPTZ,
    atualizado_em  TIMESTAMPTZ DEFAULT now(),
    atualizado_por TEXT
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
    """⚠️ `gestor_compras` só existe onde a Negociação está ligada: lida via to_jsonb, ausente vira falso."""
    if not uid:
        return {}
    with _conn() as c, c.cursor() as cur:
        cur.execute("""SELECT COALESCE(gestor_recebimento, false), nome, codcomprador,
                              COALESCE((to_jsonb(u) ->> 'gestor_compras')::boolean, false)
                         FROM multpel_users u WHERE id = %s""", (uid,))
        r = cur.fetchone()
    return {"gestor_recebimento": bool(r[0]), "nome": r[1], "codcomprador": r[2], "gestor_compras": bool(r[3])} if r else {}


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
         "recusado_em", "cancelado_em", "criado_em", "codigo", "itens", "pedidos_txt", "corte_status", "corte_por",
         "corte_em", "codcomprador", "contato", "contato_email", "nota_situacao", "conferencia", "nota_ciente_em",
         "nota_ciente_por")


def _iso(r):
    """Hora com fuso sai no horário de Brasília (o banco de produção roda em UTC)."""
    from .core import BRT
    r = dict(r)
    for k, v in list(r.items()):
        if hasattr(v, "isoformat"):
            r[k] = (v.astimezone(BRT) if getattr(v, "tzinfo", None) else v).isoformat()
    return r


def ocupados(cur, codfilial, ini, fim, excluir=None):
    """[(doca, ini, fim, origem)] que tomam doca entre ini e fim (cancelado, recusado e não
    compareceu liberam a doca)."""
    cur.execute("""SELECT doca, inicio, fim, origem FROM ag_agendamento
                    WHERE codfilial = %s AND inicio < %s AND fim > %s AND id <> %s
                      AND status = ANY(%s)""",
                (codfilial, fim, ini, excluir or 0, list(OCUPA_DOCA)))
    return cur.fetchall()


def ocupados_periodo(codfilial, de, ate, excluir=None):
    """{dia: [(doca, ini, fim, origem)]} de um intervalo, numa consulta só (o link mostra 3 semanas)."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""SELECT dia, doca, inicio, fim, origem FROM ag_agendamento
                        WHERE codfilial = %s AND dia BETWEEN %s AND %s AND id <> %s AND status = ANY(%s)""",
                    (codfilial, de, ate, excluir or 0, list(OCUPA_DOCA)))
        out = {}
        for d, *resto in cur.fetchall():
            out.setdefault(d, []).append(tuple(resto))
        return out


def ocupados_do_dia(codfilial, dia, excluir=None):
    return ocupados_periodo(codfilial, dia, dia, excluir).get(dia, [])


def criar(dados, quem, escolher_doca):
    """Grava o agendamento SEM agenda dupla: trava o local (advisory lock da transação), relê o que
    está ocupado e só então escolhe a doca. Dois pedidos no último horário ao mesmo tempo → o
    segundo recebe None (a tela diz "esse horário acabou de ser ocupado")."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("ag:" + dados["codfilial"],))
        if dados.get("pedido_unico") and dados.get("numpeds"):      # dois cliques, ou duas pessoas com o mesmo link
            cur.execute("""SELECT id FROM ag_agendamento WHERE codfornec = %s AND numpeds && %s::int[]
                             AND status = ANY(%s) AND dia >= %s LIMIT 1""",
                        (dados["codfornec"], dados["numpeds"], list(EM_PE), dados["dia"] - timedelta(days=30)))
            r = cur.fetchone()
            if r:
                return {"repetido": r["id"]}
        occ = ocupados(cur, dados["codfilial"], dados["inicio"], dados["fim"])
        doca = escolher_doca([(o["doca"], o["inicio"], o["fim"]) for o in occ], dados.get("doca"))
        if not doca:
            return None
        cur.execute("""INSERT INTO ag_agendamento (codfilial, dia, inicio, fim, doca, codfornec, fornecedor, numpeds,
                         carga, placa, obs, origem, status, chegou_em, criado_por, codigo, itens, pedidos_txt, corte_status,
                         codcomprador, contato, contato_email)
                       VALUES (%(codfilial)s, %(dia)s, %(inicio)s, %(fim)s, %(doca)s, %(codfornec)s, %(fornecedor)s,
                         %(numpeds)s, %(carga)s, %(placa)s, %(obs)s, %(origem)s, %(status)s, %(chegou_em)s, %(uid)s,
                         %(codigo)s, %(itens)s, %(pedidos_txt)s, %(corte_status)s, %(codcomprador)s, %(contato)s, %(contato_email)s)
                       RETURNING id""",
                    {**{k: None for k in ("pedidos_txt", "corte_status", "codcomprador", "contato", "contato_email")},
                     **dados, "doca": doca, "carga": Json(dados.get("carga")), "uid": quem["id"],
                     "codigo": novo_codigo(), "itens": Json(dados["itens"]) if dados.get("itens") else None,
                     "status": dados.get("status", "agendado"), "chegou_em": dados.get("chegou_em"),
                     "numpeds": dados.get("numpeds") or []})
        aid = cur.fetchone()["id"]
        cur.execute("""INSERT INTO ag_evento (agendamento_id, usuario_id, usuario_nome, tipo, para_status, texto)
                       VALUES (%s,%s,%s,%s,%s,%s)""",
                    (aid, quem["id"], quem["nome"], "encaixe" if dados["origem"] == "encaixe" else "agendado",
                     dados.get("status", "agendado"), dados.get("texto")))
        return {"id": aid, "doca": doca}


def remarcar(aid, novo, quem, escolher_doca, texto):
    """Troca o horário (fornecedor pelo link, ou o recebimento arrastando na agenda) com a MESMA trava do
    `criar`. → {'doca'} | None (não coube mais) | 'fechado' (já chegou, saiu ou foi cancelado)."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("ag:" + novo["codfilial"],))
        cur.execute("SELECT status FROM ag_agendamento WHERE id = %s AND codfilial = %s FOR UPDATE", (aid, novo["codfilial"]))
        r = cur.fetchone()
        if not r or r["status"] not in ("agendado", "pendente", "nao_compareceu"):
            return "fechado"
        occ = ocupados(cur, novo["codfilial"], novo["inicio"], novo["fim"], aid)
        doca = escolher_doca([(o["doca"], o["inicio"], o["fim"]) for o in occ])
        if not doca:
            return None
        para = "agendado" if r["status"] == "nao_compareceu" else r["status"]
        cur.execute("""UPDATE ag_agendamento SET dia = %s, inicio = %s, fim = %s, doca = %s, status = %s, atualizado_em = now()
                        WHERE id = %s""", (novo["dia"], novo["inicio"], novo["fim"], doca, para, aid))
        cur.execute("""INSERT INTO ag_evento (agendamento_id, usuario_id, usuario_nome, tipo, de_status, para_status, texto)
                       VALUES (%s,%s,%s,'remarcado',%s,%s,%s)""", (aid, quem.get("id"), quem.get("nome"), r["status"], para, texto))
        return {"doca": doca}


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
        if e["tipo"] in ("recusar", "cancelar"):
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
                    "WHERE id = ANY(%s) AND status IN ('agendado', 'pendente') RETURNING id", (list(ids),))
        for (i,) in cur.fetchall():             # só quem mudou AGORA: duas telas abertas não gravam duas vezes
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


# ───────────────────────── fases 2 e 3: fornecedor, corte e nota ─────────────────────────
def por_codigo(codigo):
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT id FROM ag_agendamento WHERE codigo = %s", ((codigo or "").strip().upper(),))
        r = cur.fetchone()
    return r[0] if r else None


def do_fornecedor(codfornecs, desde):
    """Agendamentos dos fornecedores de quem acessa (lista vazia = nenhum, nunca todos)."""
    cods = [int(x) for x in codfornecs or []]
    if not cods:
        return []
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"SELECT {', '.join(_COLS)} FROM ag_agendamento WHERE codfornec = ANY(%s) AND dia >= %s ORDER BY inicio DESC",
                    (cods, desde))
        return [_iso(r) for r in cur.fetchall()]


def evento(aid, quem, tipo, texto):
    with _conn() as c, c.cursor() as cur:
        cur.execute("INSERT INTO ag_evento (agendamento_id, usuario_id, usuario_nome, tipo, texto) VALUES (%s,%s,%s,%s,%s)",
                    (aid, quem.get("id"), quem.get("nome"), tipo, texto))


def corte_decidir(aid, aceitar, quem):
    """Aceita a entrega menor (confirma o horário) ou pede para esperar completar (libera a doca). Uma vez só.
    → status novo | None (já decidido) | 'tarde' (o caminhão já está aqui: não dá mais para pedir que espere)."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT status, corte_status FROM ag_agendamento WHERE id = %s FOR UPDATE", (aid,))
        r = cur.fetchone()
        if not r or r["corte_status"] != "pendente" or r["status"] in ("cancelado", "recusado"):
            return None
        if not aceitar and r["status"] not in ("pendente", "nao_compareceu"):
            return "tarde"
        para = ("agendado" if r["status"] == "pendente" else r["status"]) if aceitar else "cancelado"
        cur.execute("""UPDATE ag_agendamento SET status = %s, corte_status = %s, corte_por = %s, corte_em = now(), atualizado_em = now(),
                         motivo = CASE WHEN %s THEN motivo ELSE 'completar' END,
                         cancelado_em = CASE WHEN %s THEN cancelado_em ELSE now() END WHERE id = %s""",
                    (para, "aceito" if aceitar else "recusado", quem.get("nome"), aceitar, aceitar, aid))
        cur.execute("""INSERT INTO ag_evento (agendamento_id, usuario_id, usuario_nome, tipo, de_status, para_status, texto)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                    (aid, quem.get("id"), quem.get("nome"), "corte", r["status"], para,
                     "Entrega menor aceita: horário confirmado." if aceitar else "Entrega menor não aceita: esperar o pedido completo."))
        return para


def pendencias(desde, codcomprador=None, codfilial=None):
    """O que pede decisão: corte esperando aceite e nota diferente que ninguém viu."""
    filtros, args = ["dia >= %s"], [desde]
    if codcomprador:
        filtros.append("codcomprador = %s"); args.append(codcomprador)
    if codfilial:
        filtros.append("codfilial = %s"); args.append(codfilial)
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""SELECT {', '.join(_COLS)} FROM ag_agendamento WHERE {' AND '.join(filtros)}
                          AND status NOT IN ('cancelado', 'recusado')
                          AND (corte_status = 'pendente' OR (nota_situacao = 'diferente' AND nota_ciente_em IS NULL))
                        ORDER BY inicio""", args)
        return [_iso(r) for r in cur.fetchall()]


def nota_ciente(aid, quem):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""UPDATE ag_agendamento SET nota_ciente_em = now(), nota_ciente_por = %s
                        WHERE id = %s AND nota_situacao = 'diferente' AND nota_ciente_em IS NULL""", (quem.get("nome"), aid))
        if not cur.rowcount:
            return False
        cur.execute("INSERT INTO ag_evento (agendamento_id, usuario_id, usuario_nome, tipo, texto) VALUES (%s,%s,%s,'nota',%s)",
                    (aid, quem.get("id"), quem.get("nome"), "Ciente da diferença entre a nota e o pedido."))
        return True


def notas(aid):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT chave, numero, emissao, valor::float AS valor, origem, itens, recebida_em FROM ag_nota "
                    "WHERE agendamento_id = %s ORDER BY id", (aid,))
        return [_iso(r) for r in cur.fetchall()]


def nota_usada(chave, fora=None):
    """Esta nota já está em OUTRO agendamento que ainda vale?"""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""SELECT n.agendamento_id FROM ag_nota n JOIN ag_agendamento a ON a.id = n.agendamento_id
                        WHERE n.chave = %s AND a.id <> %s AND a.status = ANY(%s) LIMIT 1""", (chave, fora or 0, list(EM_PE)))
        r = cur.fetchone()
    return r[0] if r else None


def chaves_usadas(desde):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""SELECT n.chave FROM ag_nota n JOIN ag_agendamento a ON a.id = n.agendamento_id
                        WHERE a.dia >= %s AND a.status = ANY(%s)""", (desde, list(EM_PE)))
        return {r[0] for r in cur.fetchall()}


def nota_gravar(aid, nota, itens, origem):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO ag_nota (agendamento_id, chave, numero, emissao, valor, origem, itens) VALUES (%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (agendamento_id, chave) DO NOTHING""",
                    (aid, nota["chave"], nota["numero"], nota["emissao"], nota["valor"], origem, Json(itens)))
        return cur.rowcount == 1


def conferencia_gravar(aid, conf, texto, quem=None):
    """Guarda o resultado da conferência. Mudou o resultado → o "ciente" antigo deixa de valer."""
    quem = quem or {}
    with _conn() as c, c.cursor() as cur:
        cur.execute("""UPDATE ag_agendamento SET nota_situacao = %s, conferencia = %s, nota_ciente_em = NULL, nota_ciente_por = NULL
                        WHERE id = %s""", (conf["situacao"], Json(conf), aid))
        cur.execute("INSERT INTO ag_evento (agendamento_id, usuario_id, usuario_nome, tipo, texto) VALUES (%s,%s,%s,'nota',%s)",
                    (aid, quem.get("id"), quem.get("nome"), texto))


def com_pedido(numped):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"SELECT {', '.join(_COLS)} FROM ag_agendamento WHERE %s = ANY(numpeds) ORDER BY inicio", (int(numped),))
        return [_iso(r) for r in cur.fetchall()]


def sem_nota(codfilial, de, ate):
    """Entregas com pedido e ainda sem nota — o que a leitura do ERP tenta completar."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""SELECT {', '.join(_COLS)} FROM ag_agendamento WHERE codfilial = %s AND dia BETWEEN %s AND %s
                          AND nota_situacao IS NULL AND cardinality(numpeds) > 0
                          AND status IN ('pendente', 'agendado', 'chegou', 'na_doca') ORDER BY inicio""", (codfilial, de, ate))
        return [_iso(r) for r in cur.fetchall()]


def link(codfornec):
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT versao, ativo, ultimo_acesso FROM ag_link WHERE codfornec = %s", (codfornec,))
        r = cur.fetchone()
    return {"versao": r[0], "ativo": r[1], "ultimo_acesso": _iso({"u": r[2]})["u"]} if r else None


def link_ativar(codfornec, quem, novo=False):
    """Liga o link do fornecedor; `novo` troca a versão (o link que está na rua deixa de abrir). → versão."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO ag_link (codfornec, atualizado_por) VALUES (%s, %s)
                       ON CONFLICT (codfornec) DO UPDATE SET ativo = true, atualizado_em = now(), atualizado_por = EXCLUDED.atualizado_por,
                         versao = ag_link.versao + CASE WHEN %s OR NOT ag_link.ativo THEN 1 ELSE 0 END
                       RETURNING versao""", (codfornec, quem.get("nome"), bool(novo)))
        return cur.fetchone()[0]


def link_desligar(codfornec, quem):
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE ag_link SET ativo = false, atualizado_em = now(), atualizado_por = %s WHERE codfornec = %s", (quem.get("nome"), codfornec))
        return cur.rowcount == 1


def link_acessado(codfornec):
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE ag_link SET ultimo_acesso = now() WHERE codfornec = %s", (codfornec,))


def esquecer_placas(antes_de):
    """LGPD: a placa é dado do motorista e só serve no dia. As horas e os números da entrega ficam."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE ag_agendamento SET placa = NULL WHERE placa IS NOT NULL AND dia < %s", (antes_de,))
        return cur.rowcount
