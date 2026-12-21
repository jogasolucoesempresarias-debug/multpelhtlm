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
-- fase 5: onde o caminhão descarrega (filial de estoque). A capacidade é por LUGAR físico, e a
-- unidade "rede" tem mais de um.
ALTER TABLE neg_negociacao ADD COLUMN IF NOT EXISTS filial_entrega VARCHAR(10);

-- fase 4: o que a pessoa disse sobre o vínculo PROVÁVEL com o ERP (pedido ou verba).
-- O casamento é calculado na hora; aqui fica só a decisão humana: "é este" ou "não é este".
CREATE TABLE IF NOT EXISTS neg_vinculo (
    id             SERIAL PRIMARY KEY,
    negociacao_id  INTEGER NOT NULL REFERENCES neg_negociacao(id),
    tipo           TEXT NOT NULL,            -- 'pedido' | 'verba'
    ref            BIGINT NOT NULL,          -- NUMPED | NUMVERBA
    estado         TEXT NOT NULL,            -- 'confirmado' | 'recusado'
    usuario_id     INTEGER,
    quando         TIMESTAMPTZ DEFAULT now(),
    UNIQUE (negociacao_id, tipo, ref)
);

-- fase 3: cotação com link para o fornecedor. O link carrega um código aleatório; aqui fica só o
-- HASH dele (quem lê o banco não monta o link de volta). Link novo = código novo; o antigo morre.
CREATE TABLE IF NOT EXISTS neg_cotacao (
    id             SERIAL PRIMARY KEY,
    titulo         TEXT NOT NULL,
    codcomprador   INTEGER,
    comprador      TEXT,
    unidade        TEXT,
    prazo          DATE NOT NULL,
    status         TEXT NOT NULL DEFAULT 'aberta',
    obs            TEXT,
    criado_por     INTEGER,
    criado_em      TIMESTAMPTZ DEFAULT now(),
    encerrada_em   TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS neg_cotacao_item (
    id           SERIAL PRIMARY KEY,
    cotacao_id   INTEGER NOT NULL REFERENCES neg_cotacao(id),
    codprod      INTEGER NOT NULL,
    descricao    TEXT,
    qt_un        NUMERIC NOT NULL,
    qtunitcx     NUMERIC,
    custo_ref    NUMERIC,
    preco_venda  NUMERIC
);
CREATE INDEX IF NOT EXISTS ix_neg_cot_item ON neg_cotacao_item (cotacao_id);
CREATE TABLE IF NOT EXISTS neg_cotacao_forn (
    id             SERIAL PRIMARY KEY,
    cotacao_id     INTEGER NOT NULL REFERENCES neg_cotacao(id),
    codfornec      INTEGER NOT NULL,
    fornecedor     TEXT,
    token_hash     TEXT UNIQUE,
    link_gerado_em TIMESTAMPTZ,
    aberto_em      TIMESTAMPTZ,
    respondido_em  TIMESTAMPTZ,
    revogado_em    TIMESTAMPTZ,
    prazo_dias     INTEGER,
    obs            TEXT,
    origem         TEXT,
    UNIQUE (cotacao_id, codfornec)
);
CREATE TABLE IF NOT EXISTS neg_cotacao_preco (
    id            SERIAL PRIMARY KEY,
    cot_forn_id   INTEGER NOT NULL REFERENCES neg_cotacao_forn(id),
    item_id       INTEGER NOT NULL REFERENCES neg_cotacao_item(id),
    preco_un      NUMERIC NOT NULL,
    atualizado_em TIMESTAMPTZ DEFAULT now(),
    UNIQUE (cot_forn_id, item_id)
);
-- cotação 2.0 (PLANO-COTACOES §4): encerramento com hora, filial de entrega, prazo máximo; proposta
-- completa (embalagem, disponível, "não atende", frete, pagamento, validade, versão)
ALTER TABLE neg_cotacao ADD COLUMN IF NOT EXISTS encerra_em TIMESTAMPTZ;
ALTER TABLE neg_cotacao ADD COLUMN IF NOT EXISTS codfilial VARCHAR(10);
ALTER TABLE neg_cotacao ADD COLUMN IF NOT EXISTS prazo_max_dias INTEGER;
ALTER TABLE neg_cotacao_forn ADD COLUMN IF NOT EXISTS pedido_minimo NUMERIC;
ALTER TABLE neg_cotacao_forn ADD COLUMN IF NOT EXISTS email_pedidos TEXT;
ALTER TABLE neg_cotacao_forn ADD COLUMN IF NOT EXISTS frete NUMERIC;
ALTER TABLE neg_cotacao_forn ADD COLUMN IF NOT EXISTS sem_frete BOOLEAN;
ALTER TABLE neg_cotacao_forn ADD COLUMN IF NOT EXISTS condicao_pgto TEXT;
ALTER TABLE neg_cotacao_forn ADD COLUMN IF NOT EXISTS validade DATE;
ALTER TABLE neg_cotacao_forn ADD COLUMN IF NOT EXISTS versao INTEGER DEFAULT 0;
ALTER TABLE neg_cotacao_preco ALTER COLUMN preco_un DROP NOT NULL;
ALTER TABLE neg_cotacao_preco ADD COLUMN IF NOT EXISTS emb_qt NUMERIC DEFAULT 1;
ALTER TABLE neg_cotacao_preco ADD COLUMN IF NOT EXISTS preco_emb NUMERIC;
ALTER TABLE neg_cotacao_preco ADD COLUMN IF NOT EXISTS disponivel_emb NUMERIC;
ALTER TABLE neg_cotacao_preco ADD COLUMN IF NOT EXISTS nao_atende BOOLEAN DEFAULT false;
-- cada envio da proposta fica guardado: "vale a última versão enviada no prazo" e o histórico mostra as outras
CREATE TABLE IF NOT EXISTS neg_cotacao_envio (
    id           SERIAL PRIMARY KEY,
    cot_forn_id  INTEGER NOT NULL REFERENCES neg_cotacao_forn(id),
    enviado_em   TIMESTAMPTZ DEFAULT now(),
    versao       INTEGER,
    origem       TEXT,
    conteudo     JSONB
);
-- apuração (fase C): o resultado guardado, a alternativa escolhida (empate) e a liberação, que passa
-- pela MESMA regra de aval da Negociação (alçada e orçamento do comprador)
CREATE TABLE IF NOT EXISTS neg_cotacao_apuracao (
    cotacao_id     INTEGER PRIMARY KEY REFERENCES neg_cotacao(id),
    apurado_em     TIMESTAMPTZ DEFAULT now(),
    apurado_por    INTEGER,
    metodo         TEXT,
    resultado      JSONB,
    escolhida      INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'apurada',
    motivos_aval   JSONB,
    liberado_em    TIMESTAMPTZ,
    liberado_por   INTEGER,
    liberado_nome  TEXT
);
-- pedidos da cotação (fase D) são PEDIDOS DA PLATAFORMA (estoque_pedidos, origem COTACAO): estas colunas
-- só existem onde o módulo está ligado (a Multpel não ganha nada)
ALTER TABLE estoque_pedidos ADD COLUMN IF NOT EXISTS cotacao_id INTEGER;
ALTER TABLE estoque_pedidos ADD COLUMN IF NOT EXISTS email_status TEXT;
ALTER TABLE estoque_pedidos ADD COLUMN IF NOT EXISTS email_enviado_em TIMESTAMPTZ;
ALTER TABLE estoque_pedidos ADD COLUMN IF NOT EXISTS email_info TEXT;
ALTER TABLE estoque_pedidos ADD COLUMN IF NOT EXISTS email_tentativas INTEGER DEFAULT 0;
-- ficha comercial do fornecedor (termo comercial: mora na Negociação). O mínimo e o e-mail são
-- COPIADOS para a cotação na publicação: mudar a ficha depois não mexe em cotação em andamento.
CREATE TABLE IF NOT EXISTS neg_fornecedor (
    codfornec      INTEGER PRIMARY KEY,
    pedido_minimo  NUMERIC,
    email_pedidos  TEXT,
    condicao_pgto  TEXT,
    frete_padrao   NUMERIC,
    sem_frete      BOOLEAN DEFAULT false,
    atualizado_em  TIMESTAMPTZ DEFAULT now(),
    atualizado_por INTEGER
);

-- Oportunidades (fase E): o lote que o fornecedor oferece pelo portal. Fica FORA de `neg_negociacao`
-- até o comprador aceitar: negociação aberta consome o "em negociação" do orçamento dele, e fornecedor
-- nenhum pode mexer no orçamento do comprador só por oferecer.
CREATE TABLE IF NOT EXISTS neg_oportunidade (
    id             SERIAL PRIMARY KEY,
    contato_id     INTEGER,
    contato        TEXT,
    codfornec      INTEGER NOT NULL,
    fornecedor     TEXT,
    codcomprador   INTEGER,
    codfilial      TEXT NOT NULL,
    codprod        INTEGER,
    descricao      TEXT NOT NULL,
    emb_qt         INTEGER NOT NULL,
    qt_emb         INTEGER NOT NULL,
    preco_emb      NUMERIC NOT NULL,
    frete          NUMERIC,
    sem_frete      BOOLEAN DEFAULT false,
    prazo_dias     INTEGER,
    condicao_pgto  TEXT,
    validade       DATE NOT NULL,
    obs            TEXT,
    status         TEXT NOT NULL DEFAULT 'nova',
    motivo_recusa  TEXT,
    analise        JSONB,
    negociacao_id  INTEGER,
    criado_em      TIMESTAMPTZ DEFAULT now(),
    decidido_em    TIMESTAMPTZ,
    decidido_por   INTEGER,
    decidido_nome  TEXT
);
CREATE INDEX IF NOT EXISTS neg_oportunidade_forn ON neg_oportunidade (codfornec, status);

-- aba Marketing (21/12/2026): campanhas e o preço de oferta negociado item a item (ver marketing.py)
ALTER TABLE multpel_users ADD COLUMN IF NOT EXISTS aprova_ofertas BOOLEAN DEFAULT false;
ALTER TABLE multpel_users ADD COLUMN IF NOT EXISTS trade_marketing BOOLEAN DEFAULT false;
CREATE TABLE IF NOT EXISTS neg_campanha (
    id                SERIAL PRIMARY KEY,
    nome              TEXT NOT NULL,
    canais            JSONB NOT NULL DEFAULT '[]',
    inicio            DATE NOT NULL,
    fim               DATE NOT NULL,
    prazo_negociacao  DATE,
    obs               TEXT,
    criado_por        INTEGER,
    criado_nome       TEXT,
    criado_em         TIMESTAMPTZ DEFAULT now(),
    atualizado_em     TIMESTAMPTZ DEFAULT now(),
    excluido_em       TIMESTAMPTZ
);
ALTER TABLE neg_negociacao ADD COLUMN IF NOT EXISTS campanha_id INTEGER;
ALTER TABLE neg_item ADD COLUMN IF NOT EXISTS preco_oferta NUMERIC;
-- a decisão sobre o preço fica FORA de neg_item (que é reescrito a cada edição): por negociação × produto
CREATE TABLE IF NOT EXISTS neg_oferta_preco (
    negociacao_id  INTEGER NOT NULL REFERENCES neg_negociacao(id),
    codprod        INTEGER NOT NULL,
    campanha_id    INTEGER NOT NULL,
    preco_por      NUMERIC NOT NULL,
    status         TEXT NOT NULL DEFAULT 'aguardando',
    motivo         TEXT,
    decidido_por   INTEGER,
    decidido_nome  TEXT,
    decidido_em    TIMESTAMPTZ,
    atualizado_em  TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (negociacao_id, codprod)
);
CREATE INDEX IF NOT EXISTS ix_neg_oferta_preco_camp ON neg_oferta_preco (campanha_id, status);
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
               "verba_motivo", "verba_vencimento", "filial_entrega", "campanha_id")
_CAMPOS_ITEM = ("codprod", "descricao", "qt_un", "custo_un", "custo_ref", "preco_venda",
                "qtunitcx", "perc_ipi", "perc_st", "preco_oferta")


def _iso(row):
    """Datas em texto. ⚠️ Hora com fuso sai SEMPRE no horário de Brasília: o banco de produção roda em UTC
    e as telas cortam o dia do texto — uma resposta às 22h aparecia com a data do dia seguinte."""
    from .core import BRT
    for k, v in list(row.items()):
        if hasattr(v, "isoformat"):
            row[k] = (v.astimezone(BRT) if getattr(v, "tzinfo", None) else v).isoformat()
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
        _sincronizar_ofertas(cur, neg_id, dados.get("campanha_id"), itens, quem)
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
        _sincronizar_ofertas(cur, neg_id, dados.get("campanha_id"), itens, quem)


def _sincronizar_ofertas(cur, neg_id, campanha_id, itens, quem):
    """Os preços de oferta da negociação vão para a aba Marketing (ver marketing.py). Preço ou campanha
    diferente do que estava → volta a "esperando aprovação"; o mesmo preço mantém a decisão; produto que
    saiu (ou negociação que saiu da campanha) sai da aba. O que mudou vai ao histórico."""
    cur.execute("SELECT codprod, campanha_id, preco_por FROM neg_oferta_preco WHERE negociacao_id = %s", (neg_id,))
    antes = {r[0]: r for r in cur.fetchall()}
    novos = {it["codprod"]: it for it in itens if campanha_id and it.get("preco_oferta")}
    sairam = [c for c in antes if c not in novos]
    if sairam:
        cur.execute("DELETE FROM neg_oferta_preco WHERE negociacao_id = %s AND codprod = ANY(%s)", (neg_id, sairam))
    mandados = []
    for cod, it in novos.items():
        a = antes.get(cod)
        if a and a[1] == campanha_id and abs(float(a[2]) - float(it["preco_oferta"])) < 0.005:
            continue
        cur.execute("""INSERT INTO neg_oferta_preco (negociacao_id, codprod, campanha_id, preco_por, status)
                       VALUES (%s,%s,%s,%s,'aguardando')
                       ON CONFLICT (negociacao_id, codprod) DO UPDATE SET campanha_id = EXCLUDED.campanha_id,
                         preco_por = EXCLUDED.preco_por, status = 'aguardando', motivo = NULL, decidido_por = NULL,
                         decidido_nome = NULL, decidido_em = NULL, atualizado_em = now()""",
                    (neg_id, cod, campanha_id, it["preco_oferta"]))
        mandados.append(it)
    if mandados:
        cur.execute("SELECT nome FROM neg_campanha WHERE id = %s", (campanha_id,))
        r = cur.fetchone()
        n = len(mandados)
        _evento(cur, neg_id, quem, "oferta", f"{n} {'preço' if n == 1 else 'preços'} de oferta para aprovação"
                f"{' (' + r[0] + ')' if r else ''}: " + "; ".join(
                    f"{(i.get('descricao') or i['codprod'])} por R$ {float(i['preco_oferta']):.2f}".replace(".", ",") for i in mandados[:5])
                + ("…" if n > 5 else "."))
    if sairam and not novos:
        _evento(cur, neg_id, quem, "oferta", "Saiu da campanha: os preços de oferta foram retirados da aba Marketing.")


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
                   n.status, n.prazo_resposta, n.atualizado_em, n.valor_liberado, n.entrega_prevista, n.filial_entrega,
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


# ───────────── cotação (fase 3) ─────────────
import hashlib  # noqa: E402
import secrets  # noqa: E402


def hash_token(token):
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def _novo_token(cur, forn_id):
    """Gera o código do link, grava SÓ o hash e devolve o código (a única vez que ele existe)."""
    token = secrets.token_urlsafe(24)
    cur.execute("UPDATE neg_cotacao_forn SET token_hash=%s, link_gerado_em=now(), revogado_em=NULL WHERE id=%s",
                (hash_token(token), forn_id))
    return token


def cotacao_criar(dados, itens, fornecedores, uid):
    """→ (id, {codfornec: token}). Itens e fornecedores numa transação só."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO neg_cotacao (titulo, codcomprador, comprador, unidade, prazo, obs, criado_por,
                         encerra_em, codfilial, prazo_max_dias)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (dados["titulo"], dados["codcomprador"], dados["comprador"], dados.get("unidade"),
                     dados["prazo"], dados.get("obs"), uid, dados.get("encerra_em"), dados.get("codfilial"),
                     dados.get("prazo_max_dias")))
        cid = cur.fetchone()[0]
        for it in itens:
            cur.execute("""INSERT INTO neg_cotacao_item (cotacao_id, codprod, descricao, qt_un, qtunitcx, custo_ref, preco_venda)
                           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                        (cid, it["codprod"], it.get("descricao"), it["qt_un"], it.get("qtunitcx"),
                         it.get("custo_ref"), it.get("preco_venda")))
        tokens = {}
        for f in fornecedores:
            cod, nome = f[0], f[1]
            minimo, email = (f[2], f[3]) if len(f) > 3 else (None, None)
            cur.execute("""INSERT INTO neg_cotacao_forn (cotacao_id, codfornec, fornecedor, pedido_minimo, email_pedidos)
                           VALUES (%s,%s,%s,%s,%s) RETURNING id""", (cid, cod, nome, minimo, email))
            tokens[cod] = _novo_token(cur, cur.fetchone()[0])
    return cid, tokens


def cotacoes_listar(codcomprador=None):
    args, filtro = [], ""
    if codcomprador:
        filtro, args = "WHERE c.codcomprador = %s", [codcomprador]
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""
            SELECT c.*, (SELECT count(*) FROM neg_cotacao_item i WHERE i.cotacao_id = c.id) AS n_itens,
                   (SELECT count(*) FROM neg_cotacao_forn f WHERE f.cotacao_id = c.id) AS n_forn,
                   (SELECT count(*) FROM neg_cotacao_forn f WHERE f.cotacao_id = c.id AND f.respondido_em IS NOT NULL) AS n_resp
                   , a.status AS apuracao_status
              FROM neg_cotacao c LEFT JOIN neg_cotacao_apuracao a ON a.cotacao_id = c.id
              {filtro} ORDER BY c.criado_em DESC LIMIT 200""", args)
        return [_iso(dict(r)) for r in cur.fetchall()]


def cotacao_obter(cid):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM neg_cotacao WHERE id = %s", (cid,))
        cot = cur.fetchone()
        if not cot:
            return None
        cur.execute("SELECT * FROM neg_cotacao_item WHERE cotacao_id = %s ORDER BY id", (cid,))
        itens = [_iso(dict(r)) for r in cur.fetchall()]
        cur.execute("""SELECT id, codfornec, fornecedor, link_gerado_em, aberto_em, respondido_em, revogado_em,
                              prazo_dias, obs, origem, token_hash IS NOT NULL AS tem_link, pedido_minimo, email_pedidos,
                              frete, sem_frete, condicao_pgto, validade, COALESCE(versao, 0) AS versao
                         FROM neg_cotacao_forn WHERE cotacao_id = %s ORDER BY id""", (cid,))
        forns = [_iso(dict(r)) for r in cur.fetchall()]
        for f in forns:
            for k in ("pedido_minimo", "frete"):
                f[k] = float(f[k]) if f.get(k) is not None else None
        cur.execute("""SELECT p.cot_forn_id, p.item_id, p.preco_un, p.emb_qt, p.preco_emb, p.disponivel_emb,
                              COALESCE(p.nao_atende, false) AS nao_atende FROM neg_cotacao_preco p
                         JOIN neg_cotacao_forn f ON f.id = p.cot_forn_id WHERE f.cotacao_id = %s""", (cid,))
        precos = [_iso(dict(r)) for r in cur.fetchall()]
    return {**_iso(dict(cot)), "itens": itens, "fornecedores": forns, "precos": precos}


def cotacao_add_fornecedor(cid, cod, nome, minimo=None, email=None):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO neg_cotacao_forn (cotacao_id, codfornec, fornecedor, pedido_minimo, email_pedidos)
                       VALUES (%s,%s,%s,%s,%s)
                       ON CONFLICT (cotacao_id, codfornec) DO NOTHING RETURNING id""", (cid, cod, nome, minimo, email))
        r = cur.fetchone()
        if not r:
            return None
        return _novo_token(cur, r[0])


def cotacao_link_novo(cid, forn_id):
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT 1 FROM neg_cotacao_forn WHERE id = %s AND cotacao_id = %s", (forn_id, cid))
        if not cur.fetchone():
            return None
        return _novo_token(cur, forn_id)


def cotacao_revogar(cid, forn_id):
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao_forn SET revogado_em = now(), token_hash = NULL "
                    "WHERE id = %s AND cotacao_id = %s", (forn_id, cid))
        return cur.rowcount


def cotacao_encerrar(cid):
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao SET status = 'encerrada', encerrada_em = now() WHERE id = %s AND status = 'aberta'", (cid,))
        return cur.rowcount


def cotacao_salvar_precos(forn_id, precos, prazo_dias=None, obs=None, origem="fornecedor"):
    """Grava (ou corrige) os preços de um fornecedor. `precos` = {item_id: preço por unidade};
    preço `None` apaga o daquele item (o fornecedor desistiu de cotá-lo)."""
    with _conn() as c, c.cursor() as cur:
        for item_id, preco in precos.items():
            if preco is None:
                cur.execute("DELETE FROM neg_cotacao_preco WHERE cot_forn_id=%s AND item_id=%s", (forn_id, item_id))
            else:
                cur.execute("""INSERT INTO neg_cotacao_preco (cot_forn_id, item_id, preco_un) VALUES (%s,%s,%s)
                               ON CONFLICT (cot_forn_id, item_id) DO UPDATE SET preco_un=EXCLUDED.preco_un, atualizado_em=now()""",
                            (forn_id, item_id, preco))
        cur.execute("""UPDATE neg_cotacao_forn SET respondido_em = now(), prazo_dias = %s, obs = %s, origem = %s
                       WHERE id = %s""", (prazo_dias, obs, origem, forn_id))


def cotacao_salvar_proposta(forn_id, itens, cab, origem="fornecedor"):
    """Grava a proposta (portal, link ou digitada pelo comprador): ofertas dos itens enviados (None =
    tirou o item), cabeçalho, versão + 1 e uma cópia do envio no histórico. → versão nova."""
    with _conn() as c, c.cursor() as cur:
        for iid, of in itens.items():
            if of is None:
                cur.execute("DELETE FROM neg_cotacao_preco WHERE cot_forn_id=%s AND item_id=%s", (forn_id, iid))
                continue
            cur.execute("""INSERT INTO neg_cotacao_preco (cot_forn_id, item_id, preco_un, emb_qt, preco_emb, disponivel_emb, nao_atende)
                           VALUES (%s,%s,%s,%s,%s,%s,%s)
                           ON CONFLICT (cot_forn_id, item_id) DO UPDATE SET preco_un=EXCLUDED.preco_un, emb_qt=EXCLUDED.emb_qt,
                             preco_emb=EXCLUDED.preco_emb, disponivel_emb=EXCLUDED.disponivel_emb,
                             nao_atende=EXCLUDED.nao_atende, atualizado_em=now()""",
                        (forn_id, iid, of.get("preco_un"), of.get("emb_qt") or 1, of.get("preco_emb"),
                         of.get("disponivel_emb"), bool(of.get("nao_atende"))))
        sets = ["respondido_em = now()", "origem = %s", "versao = COALESCE(versao, 0) + 1", "prazo_dias = %s", "obs = %s"]
        vals = [origem, cab.get("prazo_dias"), cab.get("obs")]
        for k in ("frete", "sem_frete", "condicao_pgto", "validade"):
            if k in cab:
                sets.append(f"{k} = %s"); vals.append(cab[k])
        cur.execute(f"UPDATE neg_cotacao_forn SET {', '.join(sets)} WHERE id = %s RETURNING versao", vals + [forn_id])
        versao = cur.fetchone()[0]
        conteudo = {"itens": {str(k): v for k, v in itens.items()},
                    "cabecalho": {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in cab.items()}}
        cur.execute("INSERT INTO neg_cotacao_envio (cot_forn_id, versao, origem, conteudo) VALUES (%s,%s,%s,%s)",
                    (forn_id, versao, origem, Json(conteudo)))
        return versao


def apuracao_salvar(cid, res, uid):
    """Grava (ou refaz) a apuração. Refazer só antes da liberação — quem chama confere."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""INSERT INTO neg_cotacao_apuracao (cotacao_id, apurado_em, apurado_por, metodo, resultado, escolhida,
                         status, motivos_aval, liberado_em, liberado_por, liberado_nome)
                       VALUES (%s, now(), %s, %s, %s, 0, 'apurada', NULL, NULL, NULL, NULL)
                       ON CONFLICT (cotacao_id) DO UPDATE SET apurado_em = now(), apurado_por = EXCLUDED.apurado_por,
                         metodo = EXCLUDED.metodo, resultado = EXCLUDED.resultado, escolhida = 0, status = 'apurada',
                         motivos_aval = NULL, liberado_em = NULL, liberado_por = NULL, liberado_nome = NULL""",
                    (cid, uid, res["metodo"], Json(res)))
        cur.execute("UPDATE neg_cotacao SET status = 'encerrada', encerrada_em = COALESCE(encerrada_em, now()) "
                    "WHERE id = %s AND status = 'aberta'", (cid,))


def apuracao_obter(cid):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM neg_cotacao_apuracao WHERE cotacao_id = %s", (cid,))
        r = cur.fetchone()
    return _iso(dict(r)) if r else None


def apuracao_escolher(cid, idx):
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao_apuracao SET escolhida = %s WHERE cotacao_id = %s AND status <> 'liberada'", (idx, cid))
        return cur.rowcount


def apuracao_status(cid, status, motivos, uid, nome):
    with _conn() as c, c.cursor() as cur:
        lib = status == "liberada"
        cur.execute("""UPDATE neg_cotacao_apuracao SET status = %s, motivos_aval = %s,
                         liberado_em = CASE WHEN %s THEN now() ELSE NULL END,
                         liberado_por = CASE WHEN %s THEN %s ELSE NULL END,
                         liberado_nome = CASE WHEN %s THEN %s ELSE NULL END
                       WHERE cotacao_id = %s AND status <> 'liberada'""",
                    (status, Json(motivos) if motivos else None, lib, lib, uid, lib, nome, cid))
        cur.execute("INSERT INTO multpel_log (usuario_id, rota, parametros) VALUES (%s, %s, %s)",
                    (uid, "negociacao:cotacao_" + status, json.dumps({"cotacao": cid, "motivos": motivos}, default=str)))
        return cur.rowcount


def apuracoes_aguardando():
    """Cotações cuja liberação espera o gestor (para o "Precisa de você" do painel)."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT a.cotacao_id, a.resultado, a.escolhida, a.motivos_aval, a.apurado_em, c.titulo, c.comprador,
                              c.codcomprador
                         FROM neg_cotacao_apuracao a JOIN neg_cotacao c ON c.id = a.cotacao_id
                        WHERE a.status = 'aguardando_gestor' ORDER BY a.apurado_em""")
        return [_iso(dict(r)) for r in cur.fetchall()]


def pedidos_da_cotacao(cid):
    """Pedidos gerados pela cotação, com os itens. A embalagem do fornecedor (caixa de quantas
    unidades, quantas caixas) não cabe em `estoque_pedido_itens`, que é de todo o app: vem da
    alternativa escolhida na apuração, que não muda mais depois de liberada."""
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM estoque_pedidos WHERE cotacao_id = %s ORDER BY id", (cid,))
        peds = [_iso(dict(r)) for r in cur.fetchall()]
        cur.execute("SELECT resultado, escolhida FROM neg_cotacao_apuracao WHERE cotacao_id = %s", (cid,))
        apu = cur.fetchone()
        emb = {}
        if apu:
            alts = (apu["resultado"] or {}).get("alternativas") or [{}]
            alt = alts[min(apu["escolhida"] or 0, len(alts) - 1)]
            for f in alt.get("fornecedores") or []:
                for i in f.get("itens") or []:
                    emb[(str(f.get("codfornec")), str(i.get("codprod")))] = (i.get("emb_qt"), i.get("embalagens"))
        for pe in peds:
            for k in ("valor", "valor_nf"):
                pe[k] = float(pe[k]) if pe.get(k) is not None else None
            cur.execute("SELECT * FROM estoque_pedido_itens WHERE pedido_id = %s ORDER BY id", (pe["id"],))
            pe["itens"] = [_iso(dict(r)) for r in cur.fetchall()]
            for it in pe["itens"]:
                it["emb_qt"], it["embalagens"] = emb.get((str(pe.get("codfornec")), str(it.get("codprod"))), (None, None))
    return peds


def gerar_pedidos(cid, pedidos):
    """Grava os pedidos da cotação UMA vez: trava a cotação e, se já existem, devolve os que existem
    (liberar duas vezes, ou dois cliques, nunca duplica). → [ids]."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("neg:cot-ped:" + str(cid),))
        cur.execute("SELECT id FROM estoque_pedidos WHERE cotacao_id = %s ORDER BY id", (cid,))
        ja = [r[0] for r in cur.fetchall()]
        if ja:
            return ja
        ids = []
        for d in pedidos:
            cur.execute("""INSERT INTO estoque_pedidos (data_pedido, mes, comprador, codfornec, fornecedor, n_pedido, valor,
                             valor_nf, prazo_dias, status, forma_pgto, obs, origem, cotacao_id)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'ABERTO',%s,%s,'COTACAO',%s) RETURNING id""",
                        (d["data_pedido"], d["mes"], d.get("comprador"), d.get("codfornec"), d.get("fornecedor"),
                         d["n_pedido"], d["valor"], d["valor_nf"], d.get("prazo_dias"), d.get("forma_pgto"), d.get("obs"), cid))
            pid = cur.fetchone()[0]
            for it in d["itens"]:
                cur.execute("""INSERT INTO estoque_pedido_itens (pedido_id, codprod, descricao, qtunitcx, qtd, custo_unit, valor,
                                 perc_ipi, perc_st) VALUES (%s,%s,%s,%s,%s,%s,%s,0,0)""",
                            (pid, it["codprod"], it.get("descricao"), it.get("qtunitcx"), it["qtd"], it["custo_unit"], it["valor"]))
            ids.append(pid)
        return ids


def pedido_da_negociacao(neg_id, d):
    """Grava o pedido da negociação UMA vez (trava a negociação; se já tem pedido, devolve o que existe).
    → (id, gravou_agora)."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("neg:pedido:" + str(neg_id),))
        cur.execute("SELECT pedido_id FROM neg_negociacao WHERE id = %s", (neg_id,))
        r = cur.fetchone()
        if r and r[0]:
            return r[0], False
        cur.execute("""INSERT INTO estoque_pedidos (data_pedido, mes, comprador, codfornec, fornecedor, n_pedido, valor, valor_nf,
                         status, obs, origem) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'ABERTO',%s,'NEGOCIACAO') RETURNING id""",
                    (d["data_pedido"], d["mes"], d.get("comprador"), d["codfornec"], d["fornecedor"], d["n_pedido"], d["valor"],
                     d["valor_nf"], d.get("obs")))
        pid = cur.fetchone()[0]
        for it in d["itens"]:
            cur.execute("""INSERT INTO estoque_pedido_itens (pedido_id, codprod, descricao, qtunitcx, qtd, custo_unit, valor, perc_ipi, perc_st)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (pid, it["codprod"], it.get("descricao"), it.get("qtunitcx"), it["qtd"], it["custo_unit"], it["valor"],
                         it.get("perc_ipi"), it.get("perc_st")))
        cur.execute("UPDATE neg_negociacao SET pedido_id = %s WHERE id = %s", (pid, neg_id))
        return pid, True


def negociacao_do_pedido(pid):
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT id FROM neg_negociacao WHERE pedido_id = %s AND excluido_em IS NULL", (pid,))
        r = cur.fetchone()
    return obter(r[0]) if r else None


def pedido_email_registrar(pid, ok, info):
    with _conn() as c, c.cursor() as cur:
        cur.execute("""UPDATE estoque_pedidos SET email_status = %s, email_info = %s,
                         email_enviado_em = CASE WHEN %s THEN now() ELSE email_enviado_em END,
                         email_tentativas = COALESCE(email_tentativas, 0) + 1 WHERE id = %s""",
                    ("enviado" if ok else "falhou", str(info or "")[:300], ok, pid))


def pedido_vincular_erp(pid, numped):
    """O pedido importado apareceu no ERP: liga os dois e o pedido da plataforma sai dos pendentes do
    Orçamento (não conta duas vezes)."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""UPDATE estoque_pedidos SET numped_winthor = %s, sincronizado_winthor = true
                       WHERE id = %s AND origem = 'COTACAO'""", (str(numped), pid))
        return cur.rowcount


def fornecedor_fichas(cods):
    """{codfornec: ficha} dos fornecedores pedidos (só os que têm ficha)."""
    if not cods:
        return {}
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM neg_fornecedor WHERE codfornec = ANY(%s)", (list(cods),))
        out = {}
        for r in cur.fetchall():
            d = _iso(dict(r))
            for k in ("pedido_minimo", "frete_padrao"):
                d[k] = float(d[k]) if d.get(k) is not None else None
            out[r["codfornec"]] = d
        return out


def fornecedor_ficha_salvar(cod, dados, uid):
    with _conn() as c, c.cursor() as cur:
        cols = [k for k in ("pedido_minimo", "email_pedidos", "condicao_pgto", "frete_padrao", "sem_frete") if k in dados]
        cur.execute(f"""INSERT INTO neg_fornecedor (codfornec, {', '.join(cols)}, atualizado_em, atualizado_por)
                        VALUES (%s, {', '.join(['%s'] * len(cols))}, now(), %s)
                        ON CONFLICT (codfornec) DO UPDATE SET {', '.join(f'{k} = EXCLUDED.{k}' for k in cols)},
                          atualizado_em = now(), atualizado_por = EXCLUDED.atualizado_por""",
                    [cod] + [dados[k] for k in cols] + [uid])
        cur.execute("INSERT INTO multpel_log (usuario_id, rota, parametros) VALUES (%s, %s, %s)",
                    (uid, "negociacao:ficha_fornecedor", json.dumps({"codfornec": cod, **{k: dados[k] for k in cols}}, default=str)))


def cotacao_por_token(token):
    """(cotação, fornecedor) do link — ou (None, None). Só pelo HASH."""
    if not token or len(token) > 100:
        return None, None
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM neg_cotacao_forn WHERE token_hash = %s", (hash_token(token),))
        f = cur.fetchone()
        if not f:
            return None, None
        cur.execute("SELECT * FROM neg_cotacao WHERE id = %s", (f["cotacao_id"],))
        return _iso(dict(cur.fetchone())), _iso(dict(f))


def cotacao_marcar_aberto(forn_id):
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_cotacao_forn SET aberto_em = COALESCE(aberto_em, now()) WHERE id = %s", (forn_id,))


# ───────────── Portal do Fornecedor (fase A): SEMPRE filtrado pelos fornecedores do contato ─────────────
def cotacao_por_convite(cfid, codfornecs):
    """(cotação, fornecedor) do convite `cfid` — só se o fornecedor for um dos do contato."""
    cods = [int(x) for x in codfornecs or []]
    if not cods:
        return None, None
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM neg_cotacao_forn WHERE id = %s AND codfornec = ANY(%s)", (cfid, cods))
        f = cur.fetchone()
        if not f:
            return None, None
        cur.execute("SELECT * FROM neg_cotacao WHERE id = %s", (f["cotacao_id"],))
        return _iso(dict(cur.fetchone())), _iso(dict(f))


def portal_cotacoes(codfornecs, dias=60):
    """Convites dos fornecedores do contato (abertas e as encerradas recentes). Só o que é do convite:
    título, prazo, nº de itens, situação da PRÓPRIA proposta — nada de outro fornecedor."""
    cods = [int(x) for x in codfornecs or []]
    if not cods:
        return []
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT f.id AS cfid, f.codfornec, f.fornecedor, f.respondido_em, f.revogado_em, f.versao,
                              c.id, c.titulo, c.prazo, c.encerra_em, c.status, c.encerrada_em, c.criado_em,
                              (SELECT count(*) FROM neg_cotacao_item i WHERE i.cotacao_id = c.id) AS n_itens
                         FROM neg_cotacao_forn f JOIN neg_cotacao c ON c.id = f.cotacao_id
                        WHERE f.codfornec = ANY(%s) AND (c.status = 'aberta' OR c.criado_em > now() - %s * interval '1 day')
                        ORDER BY c.status = 'aberta' DESC, COALESCE(c.encerra_em, c.prazo::timestamptz), c.id DESC""",
                    (cods, dias))
        return [_iso(dict(r)) for r in cur.fetchall()]


def portal_pedidos(codfornecs, dias=90):
    """Pedidos de cotação recebidos pelos fornecedores do contato."""
    cods = [int(x) for x in codfornecs or []]
    if not cods:
        return []
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT p.id, p.n_pedido, p.codfornec, p.fornecedor, p.data_pedido, p.valor_nf, p.cotacao_id, p.numped_winthor,
                              c.titulo AS cotacao
                         FROM estoque_pedidos p LEFT JOIN neg_cotacao c ON c.id = p.cotacao_id
                        WHERE p.origem = 'COTACAO' AND p.codfornec = ANY(%s) AND p.data_pedido > now() - %s * interval '1 day'
                        ORDER BY p.data_pedido DESC, p.id DESC""", (cods, dias))
        return [_iso(dict(r)) for r in cur.fetchall()]


# ───────────── Oportunidades (fase E) ─────────────
_CAMPOS_OF = ("contato_id", "contato", "codfornec", "fornecedor", "codcomprador", "codfilial", "codprod", "descricao",
              "emb_qt", "qt_emb", "preco_emb", "frete", "sem_frete", "prazo_dias", "condicao_pgto", "validade", "obs")


def oferta_criar(d, max_abertas=None):
    """Grava a oferta. → id, ou None se o contato já tem `max_abertas` esperando resposta."""
    with _conn() as c, c.cursor() as cur:
        if max_abertas is not None:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"neg:oferta:{d.get('contato_id')}",))
            cur.execute("""SELECT count(*) FROM neg_oportunidade WHERE contato_id = %s AND status = 'nova'
                             AND validade >= (now() AT TIME ZONE 'America/Sao_Paulo')::date""", (d.get("contato_id"),))
            if cur.fetchone()[0] >= max_abertas:
                return None
        cur.execute(f"INSERT INTO neg_oportunidade ({', '.join(_CAMPOS_OF)}) VALUES ({', '.join(['%s'] * len(_CAMPOS_OF))}) RETURNING id",
                    [d.get(k) for k in _CAMPOS_OF])
        return cur.fetchone()[0]


def oferta_obter(oid):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM neg_oportunidade WHERE id = %s", (oid,))
        r = cur.fetchone()
    return _iso(dict(r)) if r else None


def ofertas_listar(codcomprador=None, codfornecs=None, so_novas=False, dias=60):
    """Ofertas (as que esperam primeiro, pela validade). `codcomprador`: as dos fornecedores dele;
    `codfornecs`: as dos fornecedores do contato do portal (lista vazia = nenhuma, nunca todas)."""
    filtros, args = [], []
    if codfornecs is not None:
        filtros.append("o.codfornec = ANY(%s)")
        args.append([int(x) for x in codfornecs])
    if codcomprador:
        filtros.append("o.codcomprador = %s")
        args.append(codcomprador)
    if so_novas:
        filtros.append("o.status = 'nova' AND o.validade >= (now() AT TIME ZONE 'America/Sao_Paulo')::date")
    else:
        filtros.append("(o.status = 'nova' OR o.criado_em > now() - %s * interval '1 day')")
        args.append(dias)
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""SELECT o.*, n.status AS neg_status FROM neg_oportunidade o
                          LEFT JOIN neg_negociacao n ON n.id = o.negociacao_id
                         WHERE {' AND '.join(filtros)}
                         ORDER BY o.status = 'nova' DESC, CASE WHEN o.status = 'nova' THEN o.validade END, o.id DESC""", args)
        return [_iso(dict(r)) for r in cur.fetchall()]


def oferta_decidir(oid, status, quem=None, motivo=None, analise=None):
    """Tira a oferta de 'nova' UMA vez (dois cliques, ou comprador e vendedor ao mesmo tempo: só o
    primeiro vale). → True se foi esta chamada que decidiu."""
    quem = quem or {}
    with _conn() as c, c.cursor() as cur:
        cur.execute("""UPDATE neg_oportunidade SET status = %s, motivo_recusa = %s, analise = %s, decidido_em = now(),
                         decidido_por = %s, decidido_nome = %s WHERE id = %s AND status = 'nova'""",
                    (status, motivo, Json(analise) if analise else None, quem.get("id"), quem.get("nome"), oid))
        return cur.rowcount == 1


def oferta_reabrir(oid):
    """Desfaz o aceite que não chegou a virar negociação (falha no meio)."""
    with _conn() as c, c.cursor() as cur:
        cur.execute("""UPDATE neg_oportunidade SET status = 'nova', analise = NULL, decidido_em = NULL, decidido_por = NULL,
                         decidido_nome = NULL WHERE id = %s AND status = 'aceita' AND negociacao_id IS NULL""", (oid,))


def oferta_ligar_negociacao(oid, neg_id):
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_oportunidade SET negociacao_id = %s WHERE id = %s", (neg_id, oid))


def oferta_ligar_produto(oid, codprod, descricao):
    with _conn() as c, c.cursor() as cur:
        cur.execute("UPDATE neg_oportunidade SET codprod = %s, descricao = %s WHERE id = %s AND status = 'nova'",
                    (codprod, descricao, oid))
        return cur.rowcount == 1


def oferta_da_negociacao(neg_id):
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM neg_oportunidade WHERE negociacao_id = %s", (neg_id,))
        r = cur.fetchone()
    return _iso(dict(r)) if r else None


def portal_produtos(codfornecs, limite=200):
    """Produtos que os fornecedores do contato JÁ cotaram aqui (o vendedor escolhe sem saber o código)."""
    cods = [int(x) for x in codfornecs or []]
    if not cods:
        return []
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT DISTINCT i.codprod, i.descricao FROM neg_cotacao_item i
                         JOIN neg_cotacao_forn f ON f.cotacao_id = i.cotacao_id
                        WHERE f.codfornec = ANY(%s) AND i.descricao IS NOT NULL ORDER BY i.descricao LIMIT %s""", (cods, limite))
        return [dict(r) for r in cur.fetchall()]


# ───────────── conferência com o ERP (fase 4) ─────────────
def fechadas(desde, codcomprador=None):
    """Negociações FECHADAS desde `desde`, com os itens (para casar com pedido e verba do ERP)."""
    args, extra = [desde], ""
    if codcomprador:
        extra, args = " AND n.codcomprador = %s", [desde, codcomprador]
    with _conn() as c, c.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""SELECT n.* FROM neg_negociacao n
                         WHERE n.excluido_em IS NULL AND n.status = 'fechada' AND n.fechado_em >= %s{extra}
                         ORDER BY n.fechado_em DESC""", args)
        negs = [_iso(dict(r)) for r in cur.fetchall()]
        if negs:
            cur.execute("SELECT * FROM neg_item WHERE negociacao_id = ANY(%s) ORDER BY id", ([n["id"] for n in negs],))
            por = {}
            for r in cur.fetchall():
                por.setdefault(r["negociacao_id"], []).append(_iso(dict(r)))
            for n in negs:
                n["itens"] = por.get(n["id"], [])
    return negs


def vinculos(neg_ids):
    """{neg_id: {'pedido': {'confirmado': ref|None, 'recusados': set}, 'verba': {...}}}"""
    out = {}
    if not neg_ids:
        return out
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT negociacao_id, tipo, ref, estado FROM neg_vinculo WHERE negociacao_id = ANY(%s)", (list(neg_ids),))
        for nid, tipo, ref, estado in cur.fetchall():
            d = out.setdefault(nid, {}).setdefault(tipo, {"confirmado": None, "recusados": set()})
            if estado == "confirmado":
                d["confirmado"] = ref
            else:
                d["recusados"].add(ref)
    return out


def vinculo_set(neg_id, tipo, ref, estado, uid):
    """Confirmar um vínculo desfaz qualquer outro confirmado do mesmo tipo; recusar só marca."""
    with _conn() as c, c.cursor() as cur:
        if estado == "confirmado":
            cur.execute("DELETE FROM neg_vinculo WHERE negociacao_id=%s AND tipo=%s AND estado='confirmado'", (neg_id, tipo))
        cur.execute("""INSERT INTO neg_vinculo (negociacao_id, tipo, ref, estado, usuario_id) VALUES (%s,%s,%s,%s,%s)
                       ON CONFLICT (negociacao_id, tipo, ref) DO UPDATE SET estado=EXCLUDED.estado,
                         usuario_id=EXCLUDED.usuario_id, quando=now()""", (neg_id, tipo, ref, estado, uid))


def numped_da_plataforma(pedido_ids):
    """{pedido_id da plataforma: NUMPED do ERP} quando o pedido lançado aqui já voltou do ERP."""
    if not pedido_ids:
        return {}
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT to_regclass('estoque_pedidos')")
        if not cur.fetchone()[0]:
            return {}
        cur.execute("SELECT id, numped_winthor FROM estoque_pedidos WHERE id = ANY(%s) AND numped_winthor IS NOT NULL",
                    (list(pedido_ids),))
        out = {}
        for pid, np in cur.fetchall():
            try:
                out[pid] = int(str(np).strip())
            except ValueError:
                pass
        return out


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
    """{gestor_compras, codcomprador, nome, aprova_ofertas, trade_marketing} do usuário logado, lido na hora
    (sem mexer no login)."""
    if not uid:
        return {}
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT COALESCE(gestor_compras, false), codcomprador, nome, COALESCE(aprova_ofertas, false), "
                    "COALESCE(trade_marketing, false) FROM multpel_users WHERE id = %s", (uid,))
        r = cur.fetchone()
    return {"gestor_compras": bool(r[0]), "codcomprador": r[1], "nome": r[2], "aprova_ofertas": bool(r[3]),
            "trade_marketing": bool(r[4])} if r else {}
