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
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
from negociacao.store import DDL as NEG_DDL  # noqa: E402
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


def _upsert(cur, email, nome, senha, role="viewer", codcomprador=None, gestor=False):
    cur.execute("SELECT id FROM multpel_users WHERE email = %s", (email,))
    r = cur.fetchone()
    campos = (nome, role, codcomprador, gestor, json.dumps(["compras"]), "compras")
    if r:
        cur.execute("""UPDATE multpel_users SET nome=%s, role=%s, codcomprador=%s, gestor_compras=%s,
                       areas=%s::jsonb, area_padrao=%s, ativo=true, must_change_password=false
                       WHERE id=%s""", campos + (r[0],))
    else:
        cur.execute("""INSERT INTO multpel_users (nome, email, password_hash, role, codcomprador,
                       gestor_compras, areas, area_padrao, ativo, must_change_password)
                       VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,%s,true,false)""",
                    (nome, email, generate_password_hash(senha), role, codcomprador, gestor,
                     json.dumps(["compras"]), "compras"))


def main():
    alvo = os.getenv("DB_NAME")
    erro = guardas(alvo)
    if erro:
        sys.exit(erro)
    senha = os.getenv("DEMO_USUARIOS_SENHA")
    if not senha:
        sys.exit("ABORTADO: defina DEMO_USUARIOS_SENHA (vem do env da stack).")
    with _auth_conn() as c, c.cursor() as cur:
        cur.execute(NEG_DDL)          # tabelas do módulo + coluna gestor_compras (idempotente)
        _upsert(cur, f"gestor@{DOMINIO}", "Gestor de Compras", senha, gestor=True)
        print(f"  gestor@{DOMINIO} -> gestor de compras")
        for login, depto, codepto in SETORES:
            cod, nome = _comprador_do_setor(cur, codepto)
            if not cod:
                print(f"  {login}: sem comprador para {depto} (base de mercado gerada?) — pulado")
                continue
            _upsert(cur, f"{login}@{DOMINIO}", nome.title(), senha, codcomprador=cod)
            print(f"  {login}@{DOMINIO} -> {nome} (comprador {cod}, {depto.lower()})")
        c.commit()


if __name__ == "__main__":
    main()
