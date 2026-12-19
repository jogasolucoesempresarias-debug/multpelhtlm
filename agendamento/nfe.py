"""Leitura do XML da NF-e e ligação com o cadastro do mercado (fase 3). Puro: sem banco, sem Flask.

⚠️ O arquivo vem de FORA (o fornecedor anexa). Por isso: tamanho limitado, e XML com DOCTYPE/ENTITY é recusado
antes de ler (a "bomba" de entidades, e a leitura de arquivo do servidor, entram por aí; nota de verdade não tem).
Não se confere a assinatura digital: a nota serve para AVISAR diferença antes do caminhão chegar, não é a
entrada fiscal — essa continua no ERP.
"""
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime

MAX_BYTES = 2 * 1024 * 1024
MAX_ITENS = 990                                   # limite da própria NF-e
_UNIDADE = {"UN", "UND", "UNID", "UNI", "PC", "PCT", "PEC", "PÇ", "EA", "1"}


def _so_digitos(v):
    return re.sub(r"\D", "", str(v or ""))


def _num(v):
    try:
        x = float(v)
        return x if x == x and abs(x) < 1e12 else 0.0
    except (TypeError, ValueError):
        return 0.0


def ler(dados):
    """bytes do XML → {chave, numero, serie, emissao, emit_cnpj, emit_nome, dest_cnpj, valor, pedidos, itens}.
    ValueError com a frase para a tela."""
    if not dados:
        raise ValueError("Arquivo vazio.")
    if len(dados) > MAX_BYTES:
        raise ValueError("Arquivo grande demais: anexe só o XML da nota.")
    cab = dados.replace(b"\x00", b"").upper()     # sem os zeros do UTF-16: a busca vale em qualquer codificação
    if b"<!DOCTYPE" in cab or b"<!ENTITY" in cab:
        raise ValueError("Este arquivo não é o XML de uma nota fiscal.")
    try:
        raiz = ET.fromstring(dados)
    except (ET.ParseError, ValueError, LookupError):
        raise ValueError("Não consegui ler o arquivo. Anexe o XML da nota (não o PDF do DANFE).") from None
    for e in raiz.iter():                         # tira o namespace: cada emissor escreve de um jeito
        if isinstance(e.tag, str) and "}" in e.tag:
            e.tag = e.tag.split("}", 1)[1]
    inf = raiz if raiz.tag == "infNFe" else raiz.find(".//infNFe")
    if inf is None:
        raise ValueError("Este arquivo não é o XML de uma nota fiscal.")

    def t(no, caminho):
        x = no.find(caminho) if no is not None else None
        return (x.text or "").strip() if x is not None else ""

    chave = _so_digitos(inf.get("Id"))
    if len(chave) != 44:
        raise ValueError("A nota está sem a chave de acesso.")
    emissao = t(inf, "ide/dhEmi") or t(inf, "ide/dEmi")
    try:
        emissao = datetime.fromisoformat(emissao.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        emissao = None
    itens, pedidos = [], set()
    for d in inf.findall("det")[:MAX_ITENS]:
        p = d.find("prod")
        ped = _so_digitos(t(p, "xPed"))
        if ped:
            pedidos.add(int(ped[:12]))
        itens.append({"cprod": t(p, "cProd")[:60], "ean": _so_digitos(t(p, "cEANTrib")) or _so_digitos(t(p, "cEAN")),
                      "descricao": t(p, "xProd")[:200], "un_com": t(p, "uCom").upper(), "qt_com": _num(t(p, "qCom")),
                      "un_trib": t(p, "uTrib").upper(), "qt_trib": _num(t(p, "qTrib")), "valor": _num(t(p, "vProd"))})
    if not itens:
        raise ValueError("A nota não tem produtos.")
    livre = t(inf, "infAdic/infCpl")              # muito emissor só escreve o pedido no texto livre
    for m in re.finditer(r"PED(?:IDO)?S?[^\d]{0,15}(\d{3,12})", livre.upper()):
        pedidos.add(int(m.group(1)))
    return {"chave": chave, "numero": _so_digitos(t(inf, "ide/nNF")), "serie": t(inf, "ide/serie")[:5], "emissao": emissao,
            "emit_cnpj": _so_digitos(t(inf, "emit/CNPJ")), "emit_nome": t(inf, "emit/xNome")[:120],
            "dest_cnpj": _so_digitos(t(inf, "dest/CNPJ")), "valor": _num(t(inf, "total/ICMSTot/vNF")),
            "pedidos": sorted(pedidos), "itens": itens}


def mesma_empresa(cnpj_a, cnpj_b):
    """Mesma raiz de CNPJ (8 dígitos): a nota pode sair de outra filial do mesmo fornecedor."""
    a, b = _so_digitos(cnpj_a), _so_digitos(cnpj_b)
    return len(a) == 14 and len(b) == 14 and a[:8] == b[:8]


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"(\d)\s+(KG|G|GR|ML|L|LT|UN)\b", r"\1\2", s)
    return set(re.findall(r"[A-Z0-9]+", s)) - {"DE", "DA", "DO", "COM", "C", "E", "X", "CX", "UN", "PCT"}


def _parecido(a, b):
    """Semelhança das descrições. Tamanho diferente (500G × 1KG) zera: é outro produto."""
    med = lambda s: {x for x in s if re.fullmatch(r"\d+(KG|G|GR|ML|L|LT)", x)}     # noqa: E731
    if med(a) and med(b) and med(a) != med(b):
        return 0.0
    return len(a & b) / len(a | b) if a and b else 0.0


def ligar_produtos(itens_nota, candidatos):
    """Acha o produto do mercado para cada item da nota. `candidatos`: [{codprod, descricao, codfab, ean, qtunitcx}] —
    só os produtos DESTE fornecedor. Ordem: EAN, código do fabricante, descrição muito parecida (e sem empate).

    → itens com codprod (ou None), qt_un (em UNIDADES) e vl_un. Caixa vira unidade pelo fator do cadastro."""
    por_ean = {_so_digitos(c.get("ean")): c for c in candidatos if _so_digitos(c.get("ean"))}
    por_cod = {c["codprod"]: c for c in candidatos}
    por_fab = {}
    for c in candidatos:
        fab = str(c.get("codfab") or "").strip().upper()
        if fab:
            por_fab.setdefault(fab, []).append(c)
    nomes = [(c, _norm(c.get("descricao"))) for c in candidatos]
    out = []
    for i in itens_nota:
        c = por_cod.get(i.get("codprod")) or ({"codprod": i["codprod"]} if i.get("codprod") else None)   # o ERP já sabe
        c = c or (por_ean.get(i.get("ean")) if i.get("ean") else None)
        if not c:
            fab = por_fab.get(str(i.get("cprod") or "").strip().upper()) or []
            c = fab[0] if len(fab) == 1 else None
        if not c:
            meu = _norm(i.get("descricao"))
            rank = sorted(((_parecido(meu, n), x["codprod"], x) for x, n in nomes), key=lambda r: -r[0])
            if rank and rank[0][0] >= 0.75 and (len(rank) == 1 or rank[1][0] < rank[0][0] - 0.1):
                c = rank[0][2]
        if i.get("un_trib") in _UNIDADE and i.get("qt_trib"):
            qt = i["qt_trib"]
        elif i.get("un_com") in _UNIDADE:
            qt = i["qt_com"]
        else:
            qt = i["qt_com"] * float((c or {}).get("qtunitcx") or 1)
        out.append({"codprod": c["codprod"] if c else None, "descricao": (c or {}).get("descricao") or i.get("descricao"),
                    "qt_un": qt, "vl_un": i["valor"] / qt if qt else 0.0})
    return out
