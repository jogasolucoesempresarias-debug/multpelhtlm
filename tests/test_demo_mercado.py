"""Gate da base sintética de SUPERMERCADO (DEMO_PERFIL=mercado), a demo do módulo Negociação.

A tela de negociação começa escolhendo o FORNECEDOR e lista os produtos dele. Numa base em que
o fornecedor vende de tudo, a primeira tela da apresentação mostraria um laticínio vendendo
detergente. E o perfil novo não pode mexer na demo atual (atacado): sem a env, nada muda.

Roda o gerador em processo separado porque o perfil é lido no import (`perfil.PERFIL`).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

SEED_DIR = Path(__file__).resolve().parent.parent / "_seed_demo"

_SONDA = r"""
import json, random, collections
import perfil as P, gerar as G
G.rng = random.Random(P.SEED)
d = G.gen_deptos(); s = G.gen_secoes(d); c = G.gen_compradores(); su = G.gen_supervisores()
v = G.gen_vendedores(su); f = G.gen_fornecedores(c); p = G.gen_produtos(d, s, f)
dep = {x[0]: x[1] for x in d}
fn = {x[0]: x for x in f}
deptos_do_forn = collections.defaultdict(set)
for x in p:
    deptos_do_forn[x["codfornec"]].add(x["codepto"])
print(json.dumps({
    "perfil": P.PERFIL, "filiais": P.FILIAIS, "n_compradores": len(c),
    "forn_multicategoria": sum(1 for ds in deptos_do_forn.values() if len(ds) > 1),
    "forn_sem_item": len(f) - len(deptos_do_forn),
    "nomes_repetidos": len(f) - len({x[1] for x in f}),
    "comprador_diferente_do_forn": sum(1 for x in p if x["codcomprador"] != fn[x["codfornec"]][3]),
    "deptos": sorted(dep.values()),
    "hortifruti_com_marca": sum(1 for x in p if dep[x["codepto"]] == "HORTIFRUTI" and x["marca"]),
    "concentrado_fora_da_limpeza": sum(1 for x in p if "CONCENTRADO" in x["descricao"]
                                       and dep[x["codepto"]] != "LIMPEZA"),
}))
"""


def _mundo(perfil=None):
    env = {k: v for k, v in os.environ.items() if k != "DEMO_PERFIL"}
    if perfil:
        env["DEMO_PERFIL"] = perfil
    env["DEMO_DATA_FIM"] = "2026-12-18"   # janela fixa: o teste não depende do dia
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", _SONDA], cwd=SEED_DIR, env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_mercado_cada_fornecedor_vende_uma_categoria_so():
    m = _mundo("mercado")
    assert m["perfil"] == "mercado"
    assert m["forn_multicategoria"] == 0
    assert m["forn_sem_item"] == 0, "fornecedor sem produto abriria a negociação vazia"
    assert m["comprador_diferente_do_forn"] == 0
    assert m["nomes_repetidos"] == 0, "a negociação começa buscando o fornecedor pelo nome"


def test_mercado_tem_setores_de_supermercado_e_quatro_compradores():
    m = _mundo("mercado")
    assert m["n_compradores"] == 4
    for setor in ("HORTIFRUTI", "ACOUGUE", "PADARIA", "FRIOS E LATICINIOS", "CONGELADOS"):
        assert setor in m["deptos"]
    assert all(f["uf"] == "ES" and not f["st"] for f in m["filiais"].values())


def test_mercado_descricao_nao_denuncia_a_base():
    m = _mundo("mercado")
    assert m["hortifruti_com_marca"] == 0
    assert m["concentrado_fora_da_limpeza"] == 0


def test_sem_a_env_a_demo_atual_segue_atacado():
    m = _mundo()
    assert m["perfil"] == "atacado"
    assert m["n_compradores"] == 8
    assert "HORTIFRUTI" not in m["deptos"]
    assert m["filiais"]["5"]["uf"] == "BA"
