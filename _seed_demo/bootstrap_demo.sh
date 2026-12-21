#!/usr/bin/env bash
# Bootstrap idempotente da instância DEMO — roda 1x no primeiro deploy (serviço demo-seed).
# Monta a base sintética + auth/metas no MESMO banco `joga_demo` (as tabelas Winthor e as
# multpel_*/estoque_* não colidem), libera o admin e limpa o cache. Reexecuções pulam se já
# estiver populado. Tudo que ele usa já vem na imagem (psycopg2, dotenv, geradores).
set -eu
cd /app

echo "[bootstrap] aguardando Postgres em ${DB_HOST}..."
python -X utf8 - <<'PY'
import os, time, psycopg2
p = dict(host=os.getenv("DB_HOST"), port=os.getenv("DB_PORT", "5432"),
         dbname=os.getenv("DB_NAME"), user=os.getenv("DB_USER"), password=os.getenv("DB_PASSWORD"))
for _ in range(90):
    try:
        psycopg2.connect(**p).close(); print("  Postgres UP"); break
    except Exception:
        time.sleep(2)
else:
    raise SystemExit("Postgres nao subiu a tempo")
PY

JA=$(python -X utf8 - <<'PY'
import os, psycopg2
n = 0
try:
    c = psycopg2.connect(host=os.getenv("DB_HOST"), port=os.getenv("DB_PORT", "5432"),
                         dbname=os.getenv("DB_NAME"), user=os.getenv("DB_USER"), password=os.getenv("DB_PASSWORD"))
    cur = c.cursor()
    cur.execute("SELECT to_regclass('public.faturamento_vendas')")
    if cur.fetchone()[0] is not None:
        cur.execute("SELECT count(*) FROM faturamento_vendas")
        n = cur.fetchone()[0]
except Exception:
    n = 0
print(n)
PY
)
if [ "${JA:-0}" -gt 1000 ]; then
    echo "[bootstrap] joga_demo ja populado (${JA} linhas) — base mantida."
    # Usuarios de demonstracao por perfil (diretor/supervisor/vendedor) + metas do mes: roda
    # tambem numa demo JA populada, senao a instancia no ar nunca os receberia. Idempotente.
    # Demo de SUPERMERCADO (DEMO_PERFIL=mercado): so Compras + Negociacao — usuarios de compras.
    if [ "${DEMO_PERFIL:-}" = "mercado" ]; then
        DEMO_SEED=1 python -X utf8 _seed_demo/seed_mercado_demo.py || echo "[bootstrap] usuarios do mercado falharam — o resto segue."
        # Comercial (gestao de carteira) ligado na demo de mercado: diretor/supervisor/vendedor, metas e
        # tratativas (o seeder de tratativas nao refaz as que ja existem)
        case ",${MODULOS:-}," in *,comercial,*)
            DEMO_SEED=1 python -X utf8 _seed_demo/seed_usuarios_demo.py || echo "[bootstrap] usuarios do Comercial falharam — o resto segue."
            DEMO_SEED=1 python -X utf8 _seed_demo/seed_tratativas_demo.py || echo "[bootstrap] tratativas falharam — o resto segue." ;;
        esac
        # os pedidos de exemplo foram refeitos: sem limpar, o app mostraria os antigos do cache por meia hora
        python -X utf8 -c "import os, redis; redis.Redis(host=os.getenv('REDIS_HOST', 'localhost'), port=int(os.getenv('REDIS_PORT', '6379'))).flushall()" || true
    else
        DEMO_SEED=1 python -X utf8 _seed_demo/seed_usuarios_demo.py || echo "[bootstrap] usuarios de demo falharam — o resto segue."
    fi
    exit 0
fi

echo "[bootstrap] 1/7 schema (joga_demo)..."   && python -X utf8 _seed_demo/setup_db.py
echo "[bootstrap] 2/7 dimensoes..."            && python -X utf8 _seed_demo/gerar.py
echo "[bootstrap] 3/7 fato de vendas (~1,17M)..." && python -X utf8 _seed_demo/gerar_fato.py
echo "[bootstrap] 4/7 estoque..."              && python -X utf8 _seed_demo/gerar_estoque.py
echo "[bootstrap] 5/7 auth/config (init_db)..." && python -X utf8 init_db.py
if [ "${DEMO_PERFIL:-}" = "mercado" ]; then
    # Supermercado: sem Comercial (metas de vendedor, usuarios de RCA e tratativas nao fazem sentido).
    echo "[bootstrap] 6/7 usuarios de compras (gestor + compradores)..."
    DEMO_SEED=1 python -X utf8 _seed_demo/seed_mercado_demo.py || echo "[bootstrap] usuarios do mercado falharam — o resto segue."
    case ",${MODULOS:-}," in *,comercial,*)
        DEMO_SEED=1 python -X utf8 _seed_demo/seed_usuarios_demo.py || echo "[bootstrap] usuarios do Comercial falharam — o resto segue." ;;
    esac
else
echo "[bootstrap] 6/7 metas + admin..."
DEMO_SEED=1 python -X utf8 _seed_demo/seed_metas_demo.py
# usuarios de demonstracao por perfil (Agente de IA do Comercial) + metas do mes fechado
DEMO_SEED=1 python -X utf8 _seed_demo/seed_usuarios_demo.py || echo "[bootstrap] usuarios de demo falharam — o resto segue."
fi
# Historico do estoque (aba Evolucao). A demo tem "hoje" ancorado, entao o robo de foto
# nao roda la — sem este seed a aba abriria VAZIA na apresentacao comercial.
echo "[bootstrap] 7/7 historico de estoque (aba Evolucao)..."
DEMO_SEED=1 python -X utf8 _seed_demo/seed_historico_demo.py --dias 90 || echo "[bootstrap] historico falhou — a aba Evolucao abre vazia, o resto da demo segue."
if [ "${DEMO_PERFIL:-}" != "mercado" ] || case ",${MODULOS:-}," in *,comercial,*) true ;; *) false ;; esac; then
DEMO_SEED=1 python -X utf8 _seed_demo/seed_tratativas_demo.py --refazer || echo "[bootstrap] tratativas falharam — a pagina Tratativas abre vazia, o resto da demo segue."
fi
python -X utf8 - <<'PY'
import os, json, psycopg2
c = psycopg2.connect(host=os.getenv("DB_HOST"), port=os.getenv("DB_PORT", "5432"),
                     dbname=os.getenv("DB_NAME"), user=os.getenv("DB_USER"), password=os.getenv("DB_PASSWORD"))
cur = c.cursor()
mods = [m.strip() for m in os.getenv("MODULOS", "comercial,compras").split(",")]
areas = [a for a in ("comercial", "compras", "negociacao", "agendamento") if a in mods] or ["comercial", "compras"]
cur.execute("UPDATE multpel_users SET areas=%s::jsonb, must_change_password=false WHERE email=%s",
            (json.dumps(areas), os.getenv("ADMIN_EMAIL", "admin@multpel.com.br")))
c.commit(); print("  admin liberado (" + "+".join(areas) + ")")
PY

# limpa o cache (o prewarm do app pode ter cacheado vazio antes do seed terminar)
python -X utf8 - <<'PY'
import os
try:
    import redis
    redis.Redis(host=os.getenv("REDIS_HOST", "demo-redis"), port=int(os.getenv("REDIS_PORT", "6379"))).flushall()
    print("  redis limpo")
except Exception as e:
    print("  (redis flush pulado:", e, ")")
PY
# não imprime a senha: log de container é lido por quem tem acesso ao Portainer e vira print
echo "[bootstrap] DEMO PRONTA. Acesso: ${ADMIN_EMAIL:-admin@multpel.com.br} (senha = ADMIN_SENHA da stack)"
