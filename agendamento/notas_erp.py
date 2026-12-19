"""Notas fiscais que o ERP do mercado JÁ baixou (nível integrado, fase 3).

Cada ERP guarda o XML num lugar diferente: quem lê o banco do cliente é o EXTRATOR, montado na implantação, que
grava no banco analítico sempre neste formato — é o contrato desta leitura:

  nfe_recebida      (chave, numero, dtemissao, cnpj_emit, valor, pedidos bigint[])
  nfe_recebida_item (chave, nitem, codprod NULL, cprod, ean, descricao, un_com, qt_com, un_trib, qt_trib, valor)

`codprod` preenchido = o ERP já sabe qual é o produto (é o melhor caso); vazio = liga aqui por EAN, código do
fabricante ou descrição (`nfe.ligar_produtos`). Sem as tabelas (cliente no nível simples, ou fonte Power BI) a
leitura devolve vazio e sobra o anexo do fornecedor. Só leitura: nada é escrito no banco do ERP.
"""
from estoque import pbi


def ler(desde):
    """[nota no formato de `nfe.ler`] emitidas desde `desde`. Erro de banco sobe: quem chama decide."""
    if pbi.CONFIG["data_source"] != "postgres":
        return []
    from estoque import provider_sql as PS
    with PS.analytics_conn() as c:
        cur = c.cursor()
        cur.execute("SELECT to_regclass('public.nfe_recebida') IS NOT NULL AND to_regclass('public.nfe_recebida_item') IS NOT NULL")
        if not cur.fetchone()[0]:
            return []
        cur.execute("SELECT chave, numero, dtemissao, cnpj_emit, valor, pedidos FROM nfe_recebida WHERE dtemissao >= %s", (desde,))
        notas = {r[0]: {"chave": r[0], "numero": r[1], "emissao": r[2].isoformat() if r[2] else None, "emit_cnpj": r[3] or "",
                        "valor": float(r[4] or 0), "pedidos": [int(x) for x in r[5] or []], "itens": []} for r in cur.fetchall()}
        if notas:
            cur.execute("""SELECT chave, codprod, cprod, ean, descricao, un_com, qt_com, un_trib, qt_trib, valor
                             FROM nfe_recebida_item WHERE chave = ANY(%s) ORDER BY chave, nitem""", (list(notas),))
            for ch, cod, cprod, ean, desc, uc, qc, ut, qt, v in cur.fetchall():
                notas[ch]["itens"].append({"codprod": cod, "cprod": cprod or "", "ean": ean or "", "descricao": desc or "",
                                           "un_com": (uc or "").upper(), "qt_com": float(qc or 0), "un_trib": (ut or "").upper(),
                                           "qt_trib": float(qt or 0), "valor": float(v or 0)})
    return list(notas.values())
