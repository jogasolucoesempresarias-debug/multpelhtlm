"""
Builders das queries DAX para o dataset Estoque.

Espelham a metodologia OFICIAL do TI (query SQL fornecida pelo cliente):
- Universo: PCPRODUT REVENDA='S' e OBS2<>'FL'.
- QTDISP (endereçado): SUM(PCESTENDERECO[QT]) via PCENDERECO, RUA<>99, filiais selecionadas.
- Estoque gerencial: SUM(PCEST[QTESTGER]).
- Giro: ROUND((QTVENDMES1+QTVENDMES2+QTVENDMES3)/3) — média de 3 meses.
- Custo: PCEST[CUSTOFIN]. Validade: PCESTENDERECO[DTVAL].
- Comprador: PCFORNEC[CODCOMPRADOR] (nome vem do PCEMPR no dataset RCA).

Notas de modelagem:
- PCEST é tabela-ilha (sem relacionamento) -> merge por CODPROD em Python.
- PCESTENDERECO -> PCENDERECO TEM relacionamento -> filtro de filial/RUA propaga.
- CODFILIAL é TEXTO -> {"3","5"}. RUA é numérico -> <> 99.
- Filtro de filial via CALCULATETABLE (alcança os CALCULATE internos).
"""

FILIAIS_PADRAO = ["3", "5"]

# ⚠️ QUANTIDADE DE VENDA: o filtro `CODOPER="S"` é OBRIGATÓRIO e é o mesmo que a medida
# `[VENDA BRUTA]` aplica. `FATURAMENTO_VENDAS` registra TUDO que sai do armazém — "ST" é
# transferência entre filiais e "SB" é bonificação (sai com VLVENDA = 0,00). Somar `QT` sem ele
# põe no DENOMINADOR o que o numerador não conta, e todo preço médio (venda ÷ qtd) sai diluído.
#
# Achado em 09/2026 pelo diretor na Pesquisa de preço ("nosso preço aí está errado"): a esponja
# 58511 saía a R$ 2,07 quando o realizado era R$ 4,74 — 56% do denominador dela era transferência
# — e o relatório anunciava que estávamos 189% abaixo do concorrente quando estávamos 26%. O
# detergente 42253 saía a R$ 1,65 com CUSTOULTENT de R$ 1,87: a tela dizia que vendíamos abaixo
# do custo e ninguém viu, porque as duas colunas nunca ficaram lado a lado.
#
# Medido no BI (11/06→09/09/2026, filiais 3/7/8): das 3.026.236 unidades, 284.760 (9,4%) são ST e
# 15.548 (0,5%) são SB. Afeta 157 de 2.478 produtos, 22 deles com erro ≥ 25% e o pior a 90%.
#
# ⚠️ O sintoma NÃO é uniforme: item sem transferência sai certo (o 57433 batia no centavo), então
# conferir um punhado de produtos não prova nada — foi por isso que passou despercebido.
# ⚠️ Já tinha mordido uma vez, e o conserto foi na ponta errada: no top vendedores do drawer 360°
# a transferência aparece como `CODUSUR 999` com R$ 0,00, e a saída foi excluir esse código no
# `_vendedores_tecnicos()` em vez de filtrar o CODOPER aqui. Por isso o veneno seguiu chegando ao
# preço. Filtro de saneamento por código de vendedor não substitui a régua da natureza da operação.
QT_VENDA = 'CALCULATE(SUM(FATURAMENTO_VENDAS[QT]), FATURAMENTO_VENDAS[CODOPER] = "S")'

# Mesma armadilha do outro lado: `[TOTAL DEVOLUCAO]` exclui a devolução de TRANSFERÊNCIA
# (CODATIV=37 com CODDEVOL<>9) e a quantidade tem de excluir também. Sem isto o app subtraía
# 371.096 unidades onde a devolução real são 53.120 — 7x — e a "Qtd vendida" saía a menos.
# Validado no 42253: a linha excluída (CODATIV=37/CODDEVOL=65, 37.440 un, R$ 68.741,86) é
# EXATAMENTE a diferença entre `SUM(VLDEVOLUCAO)` e o que a medida devolve, e a devolução que
# sobra sai a R$ 2,4992/un — coerente com o preço de venda real de R$ 2,40. Confere em 3 de 3.
QT_DEVOL = ('CALCULATE(SUM(FATURAMENTO_DEVOLUCAO[QT]), '
            'NOT(FATURAMENTO_DEVOLUCAO[CODATIV] = 37 && FATURAMENTO_DEVOLUCAO[CODDEVOL] <> 9))')


def _lista_filiais_dax(filiais):
    """['3','5'] -> '{\"3\",\"5\"}'. Vazio/None -> None (sem filtro)."""
    if not filiais:
        return None
    itens = ", ".join(f'"{str(f).strip()}"' for f in filiais if str(f).strip())
    return "{" + itens + "}" if itens else None


# ───────────────────────── cadastro ─────────────────────────
_CAD_COLS = """    "CODPROD",   PCPRODUT[CODPROD],
    "DESCRICAO", PCPRODUT[DESCRICAO],
    "CODFAB",    PCPRODUT[CODFAB],
    "PERCIPI",   PCPRODUT[PERCIPI],
    "CODFORNEC", PCPRODUT[CODFORNEC],
    "CODEPTO",   PCPRODUT[CODEPTO],
    "CODSEC",    PCPRODUT[CODSEC],
    "EMBALAGEM", PCPRODUT[EMBALAGEM],
    "QTUNITCX",  PCPRODUT[QTUNITCX],
    "NCM",       PCPRODUT[CLASSIFICFISCAL],
    "MARCA",     PCPRODUT[MARCA],
    "PRAZOVAL",  PCPRODUT[PRAZOVAL],
    "CTRL_VALIDADE", PCPRODUT[CONTROLAVALIDADEDOLOTE],
    "VOLUME",    PCPRODUT[VOLUME],
    "ALTURAM3",  PCPRODUT[ALTURAM3],
    "LARGURAM3", PCPRODUT[LARGURAM3],
    "COMPRIMENTOM3", PCPRODUT[COMPRIMENTOM3],
    "PESOBRUTO", PCPRODUT[PESOBRUTO],
    "PESOLIQ",   PCPRODUT[PESOLIQ]
)"""


def q_cadastro_produto(industria_filiais=None):
    """Cadastro dos produtos.

    Sem argumento: só revenda e não 'fora de linha' (espelha `REVENDA='S' AND OBS2<>'FL'`) — o
    universo de sempre, byte a byte igual ao que o módulo sempre usou.

    `industria_filiais`: troca o filtro para **os produtos que aquelas filiais CONSOMEM na
    produção** (movimento `SP` da rotina 1122), SEM o corte de revenda. É por aqui que a
    matéria-prima entra no módulo: bobina de papel é `REVENDA='N'` e nunca passaria pelo filtro
    padrão.

    ⚠️ **O universo é o CONSUMO, não o `REVENDA='N'`.** Medido no BI (08/2026): admitir todo
    `REVENDA='N'` traria **+1.612 itens e +R$ 5,9 mi** ao Atacado (capital parado 5,9x, sem-giro
    45x); admitir só quem consome traz **43 itens, todos da filial 9**, e o Atacado ganha
    **R$ 423** — 0,007%. É a diferença entre uma feature e uma regressão.

    ⚠️ As duas variantes compartilham `_CAD_COLS` de propósito. Coluna nova entra uma vez e vale
    para as duas — listas separadas divergiriam no primeiro cadastro novo, e o modo indústria
    passaria a ler `None` numa chave que o `core` espera obrigatória.
    """
    if industria_filiais:
        lista = _lista_filiais_dax(industria_filiais)
        fil = " && CONSUMO_PRODUCAO[CODFILIAL] IN " + lista if lista else ""
        return ("EVALUATE\nVAR Consumidos = SELECTCOLUMNS(\n"
                '    FILTER(ALL(CONSUMO_PRODUCAO), CONSUMO_PRODUCAO[CODOPER] = "SP"' + fil + "),\n"
                '    "c", CONSUMO_PRODUCAO[CODPROD])\nRETURN\nSELECTCOLUMNS(\n'
                "    FILTER(PCPRODUT, PCPRODUT[CODPROD] IN Consumidos),\n" + _CAD_COLS)
    return ("EVALUATE\nSELECTCOLUMNS(\n"
            '    FILTER(PCPRODUT, PCPRODUT[REVENDA] = "S" && PCPRODUT[OBS2] <> "FL"),\n'
            + _CAD_COLS)


def q_cadastro_fornecedor():
    return """EVALUATE
SELECTCOLUMNS(PCFORNEC,
    "CODFORNEC",      PCFORNEC[CODFORNEC],
    "FORNECEDOR",     PCFORNEC[FORNECEDOR],
    "FANTASIA",       PCFORNEC[FANTASIA],
    "CODCOMPRADOR",   PCFORNEC[CODCOMPRADOR],
    "TIPOFORNEC",     PCFORNEC[TIPOFORNEC],
    "PRAZOENTREGA",   PCFORNEC[PRAZOENTREGA],
    "VLMINPEDCOMPRA", PCFORNEC[VLMINPEDCOMPRA],
    "CGC",            PCFORNEC[CGC],
    "IE",             PCFORNEC[IE],
    "NUMEROEND",      PCFORNEC[NUMEROEND],
    "BAIRRO",         PCFORNEC[BAIRRO],
    "CEP",            PCFORNEC[CEP],
    "CIDADE",         PCFORNEC[CIDADE],
    "ESTADO",         PCFORNEC[ESTADO],
    "EMAIL",          PCFORNEC[EMAIL]
)"""


def q_filiais():
    return "EVALUATE SUMMARIZE(PCEST, PCEST[CODFILIAL])"


# ───── PCEMPR (nome do comprador) — roda no dataset RCA ─────
def q_compradores_rca():
    return """EVALUATE
SELECTCOLUMNS(PCEMPR, "MATRICULA", PCEMPR[MATRICULA], "NOME", PCEMPR[NOME])"""


# ───── PCEMPR no dataset Estoque (nome do comprador, sem cruzar RCA) ─────
def q_compradores_estoque():
    """{matricula: nome} direto do dataset Estoque (PCEMPR existe nos dois datasets)."""
    return """EVALUATE
SELECTCOLUMNS(PCEMPR, "MATRICULA", PCEMPR[MATRICULA], "NOME", PCEMPR[NOME])"""


# ───────────────────────── pedido de compra real (Winthor) ─────────────────────
# Modelo tem tabelas-ilha → o "join" PCPEDIDO×PCITEM é feito em Python (por NUMPED).
def q_pedido_cab(desde, filiais=None):
    """Cabeçalho dos pedidos (PCPEDIDO) emitidos a partir de `desde` (date).
    1 registro por NUMPED. VLTOTAL = valor do pedido; DTENTRADAESTOQUE vazio = ainda aberto
    (não recebido). Não há campo de cancelamento no modelo (alinha com a planilha v3)."""
    lista = _lista_filiais_dax(filiais)
    filtros = [f"PCPEDIDO[DTEMISSAO] >= {_date_dax(desde)}"]
    if lista:
        filtros.append(f"PCPEDIDO[CODFILIAL] IN {lista}")
    return f"""EVALUATE
SELECTCOLUMNS(
    FILTER(PCPEDIDO, {" && ".join(filtros)}),
    "NUMPED",           PCPEDIDO[NUMPED],
    "DTEMISSAO",        PCPEDIDO[DTEMISSAO],
    "CODFILIAL",        PCPEDIDO[CODFILIAL],
    "CODFORNEC",        PCPEDIDO[CODFORNEC],
    "CODCOMPRADOR",     PCPEDIDO[CODCOMPRADOR],
    "VLTOTAL",          PCPEDIDO[VLTOTAL],
    "VLENTREGUE",       PCPEDIDO[VLENTREGUE],
    "DTVENC",           PCPEDIDO[DTVENC],
    "DTENTRADAESTOQUE", PCPEDIDO[DTENTRADAESTOQUE],
    "DTPREVENT",        PCPEDIDO[DTPREVENT]
)"""


def q_pedido_itens(numped_min):
    """Itens (PCITEM) dos pedidos com NUMPED >= numped_min (limita o volume sem depender de
    relacionamento). Agrega por (NUMPED, CODPROD): qtd pedida, qtd já entregue e a TRIBUTAÇÃO
    praticada na linha (IPI/ST), que alimenta `core.montar_tributacao`.

    ⚠️ `VLIPI`/`VLST` são UNITÁRIOS (por unidade do item, não da linha) — validado contra o
    relatório 211 do pedido 565684: Σ QTPEDIDA×VLIPI = 5.445,73, o IPI impresso. Por isso
    entram com MAX (é atributo da linha, não valor a somar). `PCITEM[PTABELA]` está vazio nesta
    base, então o preço unitário se deriva de VLIPI÷(PERIPI/100) — ver montar_tributacao."""
    return f"""EVALUATE
CALCULATETABLE(
    ADDCOLUMNS(
        SUMMARIZE(PCITEM, PCITEM[NUMPED], PCITEM[CODPROD]),
        "qtped",      CALCULATE(SUM(PCITEM[QTPEDIDA])),
        "qtentregue", CALCULATE(SUM(PCITEM[QTENTREGUE])),
        "periipi",    CALCULATE(MAX(PCITEM[PERIPI])),
        "vlipi",      CALCULATE(MAX(PCITEM[VLIPI])),
        "percst",     CALCULATE(MAX(PCITEM[PERCST])),
        "vlst",       CALCULATE(MAX(PCITEM[VLST]))
    ),
    PCITEM[NUMPED] >= {int(numped_min)}
)"""


def q_pedido_itens_um(numped):
    """Itens (PCITEM) de UM pedido específico — drill 'ver itens comprados' no Orçamento."""
    return f"""EVALUATE
FILTER(
    ADDCOLUMNS(
        SUMMARIZE(PCITEM, PCITEM[NUMPED], PCITEM[CODPROD]),
        "qtped",      CALCULATE(SUM(PCITEM[QTPEDIDA])),
        "qtentregue", CALCULATE(SUM(PCITEM[QTENTREGUE]))
    ),
    PCITEM[NUMPED] = {int(numped)}
)"""


def q_trib_entrada():
    """Tributação de ENTRADA do ERP (rotina 212) — `TRIB_ENTRADA`, publicada no dataset com o
    join `PCTRIBENTPROD × PCTRIBFIGURA` já resolvido e filtrada nas filiais 3/5 + revenda.

    É a **fonte primária** da alíquota de IPI/ST da sugestão de compra: mede 100% de acerto nas
    linhas em que a figura existe. A chave é produto × filial × UF de origem × tipo de fornecedor
    — o mesmo produto muda de alíquota conforme de onde vem (ver `core.montar_trib_entrada`).

    ⚠️ Tabela publicada sob demanda (como a PEDIDO_ENTRADA). Instância sem ela degrada para o
    cadastro/histórico — por isso o loader trata a ausência como aviso, não erro."""
    return """EVALUATE
SELECTCOLUMNS(TRIB_ENTRADA,
    "CODPROD",    TRIB_ENTRADA[CODPROD],
    "CODFILIAL",  TRIB_ENTRADA[CODFILIAL],
    "UFORIGEM",   TRIB_ENTRADA[UFORIGEM],
    "TIPOFORNEC", TRIB_ENTRADA[TIPOFORNEC],
    "PERIPI",     TRIB_ENTRADA[PERIPI],
    "PERCST",     TRIB_ENTRADA[PERCST]
)"""


def q_verbas():
    """Verbas de fornecedor (PCVERBA, publicada do Oracle desde 2024) — aba Verbas.
    Rotina Winthor 1801 (Incluir Verba/Bonif.Fornecedor). REFERENCIA = texto livre da
    campanha (PCTIPOVERBA está vazia nesta base); CODCONTA: 250009 = rebaixa de custo,
    250008 = conta corrente, 200013 = premiações. DTCANCEL preenchida = cancelada
    (regra aplicada no core, não aqui — dado cru de propósito)."""
    return """EVALUATE
SELECTCOLUMNS(PCVERBA,
    "NUMVERBA",     PCVERBA[NUMVERBA],
    "CODFILIAL",    PCVERBA[CODFILIAL],
    "CODFORNEC",    PCVERBA[CODFORNEC],
    "CODCOMPRADOR", PCVERBA[CODCOMPRADOR],
    "VALOR",        PCVERBA[VALOR],
    "TIPO",         PCVERBA[TIPO],
    "FORMAPGTO",    PCVERBA[FORMAPGTO],
    "REFERENCIA",   PCVERBA[REFERENCIA],
    "CODCONTA",     PCVERBA[CODCONTA],
    "DTEMISSAO",    PCVERBA[DTEMISSAO],
    "DTVENC",       PCVERBA[DTVENC],
    "DTCANCEL",     PCVERBA[DTCANCEL]
)"""


def q_verba_aplic():
    """Aplicações de verba (PCAPLICVERBA): quanto de cada NUMVERBA já baixou, quando e
    em qual entrada (NUMTRANSENT). DTESTORNO preenchida = aplicação estornada (fora)."""
    return """EVALUATE
SELECTCOLUMNS(PCAPLICVERBA,
    "NUMVERBA",  PCAPLICVERBA[NUMVERBA],
    "VLAPLIC",   PCAPLICVERBA[VLAPLIC],
    "DTAPLIC",   PCAPLICVERBA[DTAPLIC],
    "DTESTORNO", PCAPLICVERBA[DTESTORNO]
)"""


def q_pedido_entrada():
    """Ponte NUMPED → data da 1ª ENTRADA da NF no estoque (aba Lead time).

    A tabela PEDIDO_ENTRADA é publicada no dataset a partir do Oracle
    (PCMOV×PCNFENT: MIN(DTENT) por NUMPED) porque nenhuma tabela nativa do modelo
    tem essa data: PCPEDIDO[DTENTRADAESTOQUE] é 100% nulo nesta base (validado
    07/2026 — 4.629 pedidos, zero preenchidos) e o PCMOV do dataset vem escopado
    na conta 200042 (só perda por validade). ⚠️ Não confundir DTENTRADA (entrada
    física da NF) com DTEMISSAO (digitação do pedido)."""
    return """EVALUATE
SELECTCOLUMNS(PEDIDO_ENTRADA,
    "NUMPED",    PEDIDO_ENTRADA[NUMPED],
    "DTENTRADA", PEDIDO_ENTRADA[DTENTRADA]
)"""


# ───────────────────────── embalagem / cubagem (PCEMBALAGEM) ────────────────────
def q_embalagem():
    """Por CODPROD: caixa (MAX QTUNIT) + cubagem (VOLUME/dimensões) + peso.
    Agregado no servidor p/ não esbarrar no teto de 100k linhas do executeQueries."""
    return """EVALUATE
ADDCOLUMNS(
    SUMMARIZE(PCEMBALAGEM, PCEMBALAGEM[CODPROD]),
    "qtunit",      CALCULATE(MAX(PCEMBALAGEM[QTUNIT])),
    "embalagem",   CALCULATE(MAXX(TOPN(1,
                       SUMMARIZE(PCEMBALAGEM, PCEMBALAGEM[EMBALAGEM], PCEMBALAGEM[QTUNIT]),
                       PCEMBALAGEM[QTUNIT], DESC), PCEMBALAGEM[EMBALAGEM])),
    "volume",      CALCULATE(MAX(PCEMBALAGEM[VOLUME])),
    "altura",      CALCULATE(MAX(PCEMBALAGEM[ALTURA])),
    "largura",     CALCULATE(MAX(PCEMBALAGEM[LARGURA])),
    "comprimento", CALCULATE(MAX(PCEMBALAGEM[COMPRIMENTO])),
    "pesobruto",   CALCULATE(MAX(PCEMBALAGEM[PESOBRUTO]))
)"""


# ───── Venda real por produto — roda no dataset RCA (medidas nativas) ─────
def _d(d):
    return f"DATE({d.year},{d.month},{d.day})"


def _filiais_txt_dax(filiais):
    """[3,7,8] -> '{"3", "7", "8"}' p/ FATURAMENTO_*[CODFILIAL] (TEXTO no RCA). Vazio/None -> None."""
    if not filiais:
        return None
    itens = ", ".join(f'"{str(f).strip()}"' for f in filiais if str(f).strip())
    return "{" + itens + "}" if itens else None


def _fv_and(tab, filiais):
    """Cláusula ' && TAB[CODFILIAL] IN {..}' (ou '' se sem filial) p/ escopar a venda por unidade."""
    lst = _filiais_txt_dax(filiais)
    return f" && {tab}[CODFILIAL] IN {lst}" if lst else ""


def q_vendas_rca(data_ini, data_fim, filiais=None):
    """Venda bruta + custo + qtd por CODPROD no período (DTSAIDA). Usa as medidas do RCA."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_VENDAS[CODPROD],
        FILTER(FATURAMENTO_VENDAS,
            FATURAMENTO_VENDAS[DTSAIDA] >= {_d(data_ini)} && FATURAMENTO_VENDAS[DTSAIDA] <= {_d(data_fim)}{_fv_and('FATURAMENTO_VENDAS', filiais)}),
        "venda", [VENDA BRUTA],
        "custo", [CUSTO TOTAL],
        "qtd",   {QT_VENDA}
    ),
    [venda] <> 0 || [qtd] <> 0
)"""


def q_ultima_venda_rca(filiais=None):
    """Última VENDA (CODOPER='S') por CODPROD em todo o histórico do RCA + o 1º dia dele.

    Régua de "dias sem venda" (ver `core.data_ultima_venda`): o `PCEST[DTULTSAIDA]` é a última
    saída de QUALQUER tipo. ⚠️ Filtro de COLUNA (`TREATAS`), não `FILTER(FATURAMENTO_VENDAS, …)`:
    o histórico inteiro num filtro de tabela é o que estoura o teto de memória
    por consulta do RCA (README, armadilha 24). Medido em 25/11/2026: segundos, uma linha por item.
    `desde` sai do histórico inteiro (sem filtro de filial), igual em toda unidade."""
    lst = _filiais_txt_dax(filiais)
    fil = f",\n        TREATAS({lst}, FATURAMENTO_VENDAS[CODFILIAL])" if lst else ""
    return f"""EVALUATE
VAR Desde = CALCULATE(MIN(FATURAMENTO_VENDAS[DTSAIDA]), ALL(FATURAMENTO_VENDAS))
RETURN
ADDCOLUMNS(
    SUMMARIZECOLUMNS(
        FATURAMENTO_VENDAS[CODPROD],
        TREATAS({{"S"}}, FATURAMENTO_VENDAS[CODOPER]){fil},
        "ult", MAX(FATURAMENTO_VENDAS[DTSAIDA])
    ),
    "desde", Desde
)"""


def q_devol_rca(data_ini, data_fim, filiais=None):
    """Devolução (valor+custo+QUANTIDADE) por CODPROD no período (DTENT) — alinha receita líquida.

    `qtdev` entrou em 08/2026: a devolução era abatida do VALOR mas não da QUANTIDADE, então
    "Qtd vendida" saía inflada e qualquer preço médio (valor líquido ÷ qtd bruta) saía baixo.
    Não é resíduo: medido em julho/2026 no BI real, a devolução foi 140.608 un contra 1.206.349
    vendidas — **11,7% da quantidade**. Vem de carona na query que já rodava (mesmo grão, mesmas
    linhas); a measure oficial cuida do valor, e a quantidade é SUM da coluna do fato."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_DEVOLUCAO[CODPROD],
        FILTER(FATURAMENTO_DEVOLUCAO,
            FATURAMENTO_DEVOLUCAO[DTENT] >= {_d(data_ini)} && FATURAMENTO_DEVOLUCAO[DTENT] <= {_d(data_fim)}{_fv_and('FATURAMENTO_DEVOLUCAO', filiais)}),
        "dev",  [TOTAL DEVOLUCAO],
        "cdev", [CUSTO TOTAL DEVOLUCAO],
        "qtdev", {QT_DEVOL}
    ),
    [dev] <> 0
)"""


def q_vendas_mensal_rca(data_ini, filiais=None):
    """Venda (QT) por CODPROD × mês (AnoMes YYYYMM) desde data_ini. Base do forecast.
    GROUPBY autossuficiente (não depende de relacionamento com CALENDARIO)."""
    return f"""EVALUATE
VAR base =
    ADDCOLUMNS(
        FILTER(FATURAMENTO_VENDAS, FATURAMENTO_VENDAS[DTSAIDA] >= {_d(data_ini)}{_fv_and('FATURAMENTO_VENDAS', filiais)}),
        "AM", YEAR(FATURAMENTO_VENDAS[DTSAIDA]) * 100 + MONTH(FATURAMENTO_VENDAS[DTSAIDA])
    )
RETURN
GROUPBY(
    base,
    FATURAMENTO_VENDAS[CODPROD], [AM],
    "qtd", SUMX(CURRENTGROUP(),
        IF(FATURAMENTO_VENDAS[CODOPER] = "S", FATURAMENTO_VENDAS[QT], 0))
)"""


# ───── Desempenho comercial por COMPRADOR (espelha aba RECEITA COMPRADOR) ─────
def q_receita_comprador_rca(data_ini, data_fim, filiais=None):
    """Venda bruta + custo + qtd + positivação (clientes distintos) + nº fornecedores,
    agrupado por CODCOMPRADOR no período (DTSAIDA). CODCOMPRADOR está no próprio fato."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_VENDAS[CODCOMPRADOR],
        FILTER(FATURAMENTO_VENDAS,
            FATURAMENTO_VENDAS[DTSAIDA] >= {_d(data_ini)} && FATURAMENTO_VENDAS[DTSAIDA] <= {_d(data_fim)}{_fv_and('FATURAMENTO_VENDAS', filiais)}),
        "venda",        [VENDA BRUTA],
        "custo",        [CUSTO TOTAL],
        "qtd",          {QT_VENDA},
        "clientes_pos", DISTINCTCOUNT(FATURAMENTO_VENDAS[CODCLI]),
        "fornecedores", DISTINCTCOUNT(FATURAMENTO_VENDAS[CODFORNEC])
    ),
    [venda] <> 0 || [qtd] <> 0
)"""


def q_devol_comprador_rca(data_ini, data_fim, filiais=None):
    """Devolução (valor + custo) por CODCOMPRADOR no período (DTENT). O valor entra na
    venda líquida; o custo (cdev) é devolvido ao lucro (RCA: lucro = líq − (custo − cdev))."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_DEVOLUCAO[CODCOMPRADOR],
        FILTER(FATURAMENTO_DEVOLUCAO,
            FATURAMENTO_DEVOLUCAO[DTENT] >= {_d(data_ini)} && FATURAMENTO_DEVOLUCAO[DTENT] <= {_d(data_fim)}{_fv_and('FATURAMENTO_DEVOLUCAO', filiais)}),
        "dev",  [TOTAL DEVOLUCAO],
        "cdev", [CUSTO TOTAL DEVOLUCAO]
    ),
    [dev] <> 0
)"""


def q_venda_comprador_periodo_rca(data_ini, data_fim, filiais=None):
    """Venda bruta + custo por CODCOMPRADOR num período (p/ comparativo ano×ano de venda E lucro)."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_VENDAS[CODCOMPRADOR],
        FILTER(FATURAMENTO_VENDAS,
            FATURAMENTO_VENDAS[DTSAIDA] >= {_d(data_ini)} && FATURAMENTO_VENDAS[DTSAIDA] <= {_d(data_fim)}{_fv_and('FATURAMENTO_VENDAS', filiais)}),
        "venda", [VENDA BRUTA],
        "custo", [CUSTO TOTAL]
    ),
    [venda] <> 0
)"""


def q_venda_comprador_mensal_rca(data_ini, filiais=None):
    """Venda BRUTA por CODCOMPRADOR × mês (CALENDARIO[AnoMes]) desde data_ini.
    Base do % da aba Vencidos. Usa a measure oficial [VENDA BRUTA] (≠ SUM(VLVENDA),
    diferem ~0,5%) e o relacionamento DTSAIDA→CALENDARIO. Líquida = esta − devolução."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_VENDAS[CODCOMPRADOR],
        CALENDARIO[AnoMes],
        FILTER(FATURAMENTO_VENDAS,
            FATURAMENTO_VENDAS[DTSAIDA] >= {_d(data_ini)}{_fv_and('FATURAMENTO_VENDAS', filiais)}),
        "venda", [VENDA BRUTA]
    ),
    [venda] <> 0
)"""


def q_venda_produto_mensal_rca(data_ini, filiais=None):
    """Venda BRUTA por CODPROD × mês (CALENDARIO[AnoMes]) desde data_ini.
    Alimenta SÓ o gráfico "venda 12m" do 360° — NÃO encosta no giro/forecast (que continua
    usando a q_vendas_mensal_rca, em QT). Mesmo padrão da q_venda_comprador_mensal_rca:
    measure oficial [VENDA BRUTA] + relacionamento DTSAIDA→CALENDARIO.
    Líquida = esta − q_devol_produto_mensal_rca.

    `clientes` = POSITIVAÇÃO do item no mês (clientes distintos que o compraram). Pedido do
    diretor 07/2026: "além da venda, estamos perdendo positivação em clientes?" — separa queda
    por perda de BASE (menos clientes) de queda por VOLUME (os mesmos comprando menos), que são
    problemas diferentes. Vem de carona nesta query: mesmo grão, mesmas linhas, nenhuma consulta
    nova. O DISTINCTCOUNT custou +0,09s (+5%) medido no BI real em 3 rodadas alternadas — barato
    porque a distinção acontece dentro de grupos pequenos (um produto, um mês), não na tabela
    toda. ⚠️ É positivação DO PRODUTO; a do vendedor é outra métrica e vive no Comercial."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_VENDAS[CODPROD],
        CALENDARIO[AnoMes],
        FILTER(FATURAMENTO_VENDAS,
            FATURAMENTO_VENDAS[DTSAIDA] >= {_d(data_ini)}{_fv_and('FATURAMENTO_VENDAS', filiais)}),
        "venda", [VENDA BRUTA],
        "clientes", DISTINCTCOUNT(FATURAMENTO_VENDAS[CODCLI])
    ),
    [venda] <> 0
)"""


def q_vendedores_do_produto_rca(codprod, data_ini, data_fim, filiais=None):
    """Quem vendeu ESTE produto no período: CODUSUR × (qtd, valor). Alimenta o "top vendedores"
    do drawer 360° do produto (pedido do diretor 07/2026).

    ⚠️ É por PRODUTO, sob demanda — de propósito. A versão "todos os produtos × todos os
    vendedores" daria ~2.900 × ~50 ≈ 145 mil linhas e estouraria o corte de 100.000 do
    `executeQueries` **em silêncio** (a armadilha que já mordeu este projeto no PCEST). Aqui o
    filtro por CODPROD entra ANTES do agrupamento, então voltam algumas dezenas de linhas.

    Bruta, sem parear devolução: o objetivo é "quem sabe vender este item" (ranking), não fechar
    centavo com o RCA. Parear devolução por vendedor exigiria uma 2ª query (DTENT ≠ DTSAIDA) para
    mudar a ordem em quase nada — e o drawer já traz a venda líquida do item logo acima.

    ⚠️ Bruta, mas **de venda** (`QT_VENDA`). A lista ordena por QUANTIDADE, então a transferência
    entre filiais chegava aqui como o "top vendedor": no cód. 42253, o `CODUSUR 999` sozinho tinha
    110.808 un com R$ 0,00 de faturamento. Ela não aparecia na tela porque o
    `_vendedores_tecnicos()` exclui o 999 pelo nome — um saneamento por CÓDIGO DE VENDEDOR que
    vinha segurando um problema de NATUREZA DE OPERAÇÃO, e que ruiria no dia em que uma
    transferência saísse com o código de uma pessoa de verdade. O filtro do 999 continua, pela
    razão dele: não existe ninguém para ligar."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_VENDAS[CODUSUR],
        FILTER(FATURAMENTO_VENDAS,
            FATURAMENTO_VENDAS[CODPROD] = {int(codprod)}
            && FATURAMENTO_VENDAS[DTSAIDA] >= {_d(data_ini)}
            && FATURAMENTO_VENDAS[DTSAIDA] <= {_d(data_fim)}{_fv_and('FATURAMENTO_VENDAS', filiais)}),
        "qtd",   {QT_VENDA},
        "valor", [VENDA BRUTA]
    ),
    [qtd] <> 0 || [valor] <> 0
)"""


def q_vendedores_do_fornecedor_rca(codfornec, data_ini, data_fim, filiais=None):
    """Quem vendeu deste FORNECEDOR no período: CODUSUR × (qtd, valor). Alimenta o "top
    vendedores" do drawer 360° do fornecedor (pedido do diretor 08/2026, "igual traz nos
    produtos").

    ⚠️ Filtra por `FATURAMENTO_VENDAS[CODFORNEC]`, e **não** pela lista de produtos do cadastro.
    A lista parece equivalente e não é: ela só tem o que é revenda HOJE, então perde o item que
    saiu de linha — é o bug do YoY (`core.yoy_fornecedor`) em miniatura. Medido no MAGNATECH
    (10471, 90d): lista de produtos R$ 16.017,39 / 616 un contra R$ 16.055,89 / 617 un no fato.
    Sempre no mesmo sentido: a lista SUBESTIMA. De quebra a query cai de ~2.100 para ~300
    caracteres e não depende do cadastro de revenda.

    Agrupa por CODUSUR no servidor, então voltam ~40 linhas mesmo num fornecedor de 300
    produtos — longe do corte de 100.000 do `executeQueries` (a armadilha que já mordeu no
    PCEST). Medido: 1,1s no maior fornecedor da base.

    Bruta, sem parear devolução — mesma decisão da versão por produto: o objetivo é o ranking
    de "quem sabe vender", não fechar centavo com o RCA."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_VENDAS[CODUSUR],
        FILTER(FATURAMENTO_VENDAS,
            FATURAMENTO_VENDAS[CODFORNEC] = {int(codfornec)}
            && FATURAMENTO_VENDAS[DTSAIDA] >= {_d(data_ini)}
            && FATURAMENTO_VENDAS[DTSAIDA] <= {_d(data_fim)}{_fv_and('FATURAMENTO_VENDAS', filiais)}),
        "qtd",   {QT_VENDA},
        "valor", [VENDA BRUTA]
    ),
    [qtd] <> 0 || [valor] <> 0
)"""


def q_venda_fornecedor_mensal_rca(data_ini, filiais=None):
    """Venda BRUTA por CODFORNEC × mês desde data_ini — série do drawer 360° do FORNECEDOR.

    ⚠️ Agrega no DAX pelo `FATURAMENTO_VENDAS[CODFORNEC]`, e **não** somando os produtos da tela.
    Somar os produtos do snapshot é o bug do YoY já corrigido (`core.yoy_fornecedor`): a tela só
    tem o que está em estoque HOJE, então todo item que saiu de linha some do histórico — medido
    no BI: 18 fornecedores erravam >10 p.p. e 6 **trocavam de sinal**. Agregando no fato, o
    universo é completo por construção (nem depende do cadastro de revenda).

    Custo: ~245 fornecedores × 24 meses ≈ 6k linhas, contra ~54k da série por produto na mesma
    janela — e o `executeQueries` corta em 100.000 (armadilha real, já pegou no PCEST).
    Validado: `CODFORNEC` e `CODFORNECPRINC` dão o MESMO total (R$ 86.832,88 bruta em 12m no
    fornecedor 11909) e batem com a régua do cadastro. Líquida = esta − q_devol_fornecedor_mensal_rca."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_VENDAS[CODFORNEC],
        CALENDARIO[AnoMes],
        FILTER(FATURAMENTO_VENDAS,
            FATURAMENTO_VENDAS[DTSAIDA] >= {_d(data_ini)}{_fv_and('FATURAMENTO_VENDAS', filiais)}),
        "venda", [VENDA BRUTA]
    ),
    [venda] <> 0
)"""


def q_devol_fornecedor_mensal_rca(data_ini, filiais=None):
    """Devolução por CODFORNEC × mês (DTENT) — o que torna a série do fornecedor LÍQUIDA,
    mesma régua da coluna `Venda` da aba (senão o gráfico não fecharia com a tabela)."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_DEVOLUCAO[CODFORNEC],
        CALENDARIO[AnoMes],
        FILTER(FATURAMENTO_DEVOLUCAO,
            FATURAMENTO_DEVOLUCAO[DTENT] >= {_d(data_ini)}{_fv_and('FATURAMENTO_DEVOLUCAO', filiais)}),
        "dev", [TOTAL DEVOLUCAO]
    ),
    [dev] <> 0
)"""


def q_devol_produto_mensal_rca(data_ini, filiais=None):
    """Devolução por CODPROD × mês (CALENDARIO[AnoMes]) desde data_ini (DTENT).
    Espelha a q_devol_comprador_mensal_rca, mas por produto — p/ a venda LÍQUIDA do
    gráfico de 12 meses do 360° bater com o "Venda no período" do mesmo drawer."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_DEVOLUCAO[CODPROD],
        CALENDARIO[AnoMes],
        FILTER(FATURAMENTO_DEVOLUCAO,
            FATURAMENTO_DEVOLUCAO[DTENT] >= {_d(data_ini)}{_fv_and('FATURAMENTO_DEVOLUCAO', filiais)}),
        "dev", [TOTAL DEVOLUCAO]
    ),
    [dev] <> 0
)"""


def q_devol_comprador_mensal_rca(data_ini, filiais=None):
    """Devolução por CODCOMPRADOR × mês (CALENDARIO[AnoMes]) desde data_ini (DTENT).
    Espelha o q_devol_comprador_rca, mas mensal — p/ a venda líquida do % da aba Vencidos."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_DEVOLUCAO[CODCOMPRADOR],
        CALENDARIO[AnoMes],
        FILTER(FATURAMENTO_DEVOLUCAO,
            FATURAMENTO_DEVOLUCAO[DTENT] >= {_d(data_ini)}{_fv_and('FATURAMENTO_DEVOLUCAO', filiais)}),
        "dev", [TOTAL DEVOLUCAO]
    ),
    [dev] <> 0
)"""


def q_devol_av_rca(data_ini, data_fim, filiais=None):
    """Devolução avulsa (valor+custo) por CODPROD no período (DTENT)."""
    return f"""EVALUATE
FILTER(
    SUMMARIZECOLUMNS(
        FATURAMENTO_DEVOLUCAO_AVULSA[CODPROD],
        FILTER(FATURAMENTO_DEVOLUCAO_AVULSA,
            FATURAMENTO_DEVOLUCAO_AVULSA[DTENT] >= {_d(data_ini)} && FATURAMENTO_DEVOLUCAO_AVULSA[DTENT] <= {_d(data_fim)}{_fv_and('FATURAMENTO_DEVOLUCAO_AVULSA', filiais)}),
        "devav",  [TOTAL DEVOLUCAO AVULSA],
        "cdevav", [CUSTO TOTAL DEVOLUCAO AVULSA],
        "qtdevav", SUM(FATURAMENTO_DEVOLUCAO_AVULSA[QT])
    ),
    [devav] <> 0
)"""


# ───────────────────────── snapshot PCEST (giro, gerencial, custo, datas) ───────
def q_snapshot_estoque(filiais=None, codprods=None):
    """Agrega PCEST por CODPROD nas filiais dadas. Giro = média 3 meses; custo = CUSTOFIN.

    Sem `codprods`: só item com estoque OU venda nos 3 meses fechados — corta o catálogo morto
    (~1.600 itens de revenda zerados e parados no Atacado, 10/2026).

    `codprods`: a MESMA linha para uma lista de códigos, sem o corte de atividade. É por aqui que
    volta o item zerado que vendeu no mês corrente (ver `core.zerados_com_venda_no_mes`): o corte
    acima o descartava, e ele é justamente uma ruptura. Mesmas colunas de propósito — as duas
    respostas são concatenadas e o `construir_produtos` não pode distinguir uma da outra."""
    inner = """ADDCOLUMNS(
        SUMMARIZE(PCEST, PCEST[CODPROD]),
        "qtestger",   CALCULATE(SUM(PCEST[QTESTGER])),
        "qtreserv",   CALCULATE(SUM(PCEST[QTRESERV])),
        "qtbloq",     CALCULATE(SUM(PCEST[QTBLOQUEADA])),
        "qtpend",     CALCULATE(SUM(PCEST[QTPENDENTE])),
        "qttransito", CALCULATE(SUM(PCEST[QTTRANSITO])),
        "giro_m1",    CALCULATE(SUM(PCEST[QTVENDMES1])),
        "giro_m2",    CALCULATE(SUM(PCEST[QTVENDMES2])),
        "giro_m3",    CALCULATE(SUM(PCEST[QTVENDMES3])),
        "custofin",   CALCULATE(MAX(PCEST[CUSTOFIN])),
        "custoultent", CALCULATE(MAX(PCEST[CUSTOULTENT])),
        "dtultsaida", CALCULATE(MAX(PCEST[DTULTSAIDA])),
        "dtultent",   CALCULATE(MAX(PCEST[DTULTENT]))
    )"""
    lista = _lista_filiais_dax(filiais)
    tabela = f"CALCULATETABLE({inner}, PCEST[CODFILIAL] IN {lista})" if lista else inner
    if codprods is not None:
        # lista vazia = nenhuma linha (DAX não aceita `IN {}`). Cair no corte de atividade aqui
        # devolveria o snapshot inteiro, e quem concatena as duas respostas duplicaria tudo.
        cods = ", ".join(str(int(c)) for c in codprods)
        cond = f"PCEST[CODPROD] IN {{{cods}}}" if cods else "FALSE()"
        return f"""EVALUATE
FILTER(
    {tabela},
    {cond}
)"""
    return f"""EVALUATE
FILTER(
    {tabela},
    [qtestger] <> 0 || [giro_m1] <> 0 || [giro_m2] <> 0 || [giro_m3] <> 0
)"""


# ───────────────────────── consumo de produção (rotina 1122) ──────────────────
def q_consumo_producao(filiais=None, meses=None, oper="SP"):
    """Consumo por PRODUÇÃO (`CODOPER='SP'`) por produto e mês — tabela `CONSUMO_PRODUCAO`.

    ⚠️ **Isto é demanda que NÃO é venda.** A rotina 1122 (Montar Produtos) dá baixa no componente
    e o Winthor registra o movimento em PCMOV com `NUMNOTA = 0` — movimento interno. Resultado: a
    baixa atualiza o `DTULTSAIDA` do item mas **não entra em `QTVENDMES1..3`**, que é de onde o
    módulo tira o giro. O item consome e o painel enxerga giro zero.

    Medido no BI (08/2026): na filial 3 são **54 produtos de revenda** com consumo, e o consumo
    equivale a **38,7%** da venda deles no mesmo período — ou seja, o painel via ~72% da demanda
    real desses itens e sugeria comprar de menos. Na filial 9 (JID, a indústria) é a régua
    INTEIRA: as bobinas não vendem, só se transformam.

    `oper`: `SP` = saída de produção (consumo do componente) · `EP` = entrada (o produto montado).
    `meses`: lista de `AnoMes` (YYYYMM) — normalmente `core._meses_anteriores(hoje, 3)`, os mesmos
    3 meses fechados que o `QTVENDMES1..3` cobre. Alinhar as janelas é obrigatório: somar consumo
    de 4 meses com venda de 3 inflaria o giro sem ninguém perceber.

    Tabela publicada sob demanda (como `TRIB_ENTRADA`/`PEDIDO_ENTRADA`). Instância sem ela → a
    chamada falha, o mapa sai vazio e o giro volta a ser só venda, idêntico ao de antes.
    """
    lista = _lista_filiais_dax(filiais)
    fil = f' && CONSUMO_PRODUCAO[CODFILIAL] IN {lista}' if lista else ""
    if meses:
        datas = ", ".join(f"DATE({int(m)//100}, {int(m)%100}, 1)" for m in meses)
        jan = f" && CONSUMO_PRODUCAO[MES] IN {{{datas}}}"
    else:
        jan = ""
    return f"""EVALUATE
SELECTCOLUMNS(
    SUMMARIZECOLUMNS(
        CONSUMO_PRODUCAO[CODPROD],
        CONSUMO_PRODUCAO[MES],
        FILTER(ALL(CONSUMO_PRODUCAO),
            CONSUMO_PRODUCAO[CODOPER] = "{oper}"{fil}{jan}),
        "qt", SUM(CONSUMO_PRODUCAO[QT])
    ),
    "codprod", [CODPROD], "mes", [MES], "qt", [qt]
)"""


# ───────────────────────── bloqueio POR FILIAL (pré-entrada × avaria) ──────────
def q_entradas_recentes(desde, filiais=None):
    """Última entrada por PRODUTO × FILIAL, só das linhas com `DTULTENT >= desde`.

    Serve o filtro "Entrou nos últimos X dias" da aba Cobertura (João Victor, 10/11/2026: avisar
    o time de vendas do que chegou na semana) e duas coisas que o snapshot não dá:
    - a QUANTIDADE da última entrada: o snapshot agrega `MAX(DTULTENT)` e não tem `QTULTENT`; somar
      o `QTULTENT` de todas as filiais misturaria a entrada de hoje de uma com a de meses atrás de
      outra. No grão por filial dá para somar só as filiais cuja entrada é a mais recente;
    - o item que CHEGOU E JÁ SAIU (70283/70284: 1 cx e 10 un em 06/11, bonificação em 07/11): estoque
      zero e sem venda nos 3 meses fechados, o corte de atividade do snapshot o descarta.
    Barata: só as linhas com entrada na janela (centenas), nunca o catálogo."""
    inner = """ADDCOLUMNS(
        SUMMARIZE(PCEST, PCEST[CODPROD], PCEST[CODFILIAL]),
        "qtultent", CALCULATE(SUM(PCEST[QTULTENT])),
        "dtultent", CALCULATE(MAX(PCEST[DTULTENT]))
    )"""
    lista = _lista_filiais_dax(filiais)
    tabela = f"CALCULATETABLE({inner}, PCEST[CODFILIAL] IN {lista})" if lista else inner
    return f"""EVALUATE
FILTER(
    {tabela},
    [dtultent] >= {_d(desde)}
)"""


def q_bloqueio_filial(filiais=None):
    """Posição de bloqueio no grão PRODUTO × FILIAL — a que `core.qt_em_transicao` precisa para
    separar pré-entrada de avaria.

    ⚠️ Query SEPARADA do `q_snapshot_estoque` de propósito. O snapshot é o coração do módulo
    (toda tela depende dele); acrescentar colunas lá arriscaria derrubar tudo se o DAX novo não
    agradasse ao modelo. Aqui, se falhar, o app degrada para a heurística agregada antiga.
    É barata: só linhas com bloqueio (algumas centenas), não o catálogo inteiro.

    `QTULTENT` (quantidade da última entrada) vem junto porque é ela que limita quanto do
    bloqueio pode ser explicado pela entrada recente — sem esse teto, 200 un bloqueadas viram
    "chegando" por causa de uma entrada de 12 un no mesmo dia."""
    inner = """ADDCOLUMNS(
        SUMMARIZE(PCEST, PCEST[CODPROD], PCEST[CODFILIAL]),
        "qtbloq",   CALCULATE(SUM(PCEST[QTBLOQUEADA])),
        "qtultent", CALCULATE(SUM(PCEST[QTULTENT])),
        "dtultent", CALCULATE(MAX(PCEST[DTULTENT]))
    )"""
    lista = _lista_filiais_dax(filiais)
    tabela = f"CALCULATETABLE({inner}, PCEST[CODFILIAL] IN {lista})" if lista else inner
    return f"""EVALUATE
FILTER(
    {tabela},
    [qtbloq] <> 0
)"""


# ───────────────────────── saldo nas filiais de ORIGEM (falta na filial de venda) ─────────
def q_estoque_origem(filiais):
    """Saldo no grão PRODUTO × FILIAL, só nas filiais de estoque que NÃO vendem (no Atacado, o
    Depósito 5) e só onde há saldo — ver `core.falta_na_filial_venda`.

    ⚠️ Não traz a filial de venda de propósito: o disponível dela sai de "disponível da unidade
    − disponível daqui", na régua do card. Assim a consulta é minúscula (o Depósito guarda poucos
    itens), em vez do corte produto × filial de todas as filiais, que pesaria em toda tela.
    Colunas iguais às do `q_snapshot_estoque` para a subtração fechar no centavo."""
    lista = _lista_filiais_dax(filiais)
    if not lista:
        return None
    return f"""EVALUATE
FILTER(
    CALCULATETABLE(
        ADDCOLUMNS(
            SUMMARIZE(PCEST, PCEST[CODPROD], PCEST[CODFILIAL]),
            "qtestger", CALCULATE(SUM(PCEST[QTESTGER])),
            "qtreserv", CALCULATE(SUM(PCEST[QTRESERV])),
            "qtbloq",   CALCULATE(SUM(PCEST[QTBLOQUEADA]))
        ),
        PCEST[CODFILIAL] IN {lista}
    ),
    [qtestger] <> 0
)"""


# ───────────────────────── estoque de UM produto em cada filial (drawer 360°) ─────────
def q_estoque_filiais_produto(codprod):
    """Posição de UM produto em TODAS as filiais — o bloco "Estoque por filial" do drawer.

    Pedido do comprador (10/2026): o item zera no Atacado e, para saber se alguma filial tem,
    ele trocava a unidade do topo uma por uma. ⚠️ **Sem recorte de filial, de propósito**: a
    pergunta é justamente o que está FORA da unidade selecionada.

    Filtra por CODPROD antes de agrupar (uma linha por filial, ~15). As colunas são as do
    `q_snapshot_estoque`, para disponível e giro saírem na mesma régua do card."""
    return f"""EVALUATE
CALCULATETABLE(
    ADDCOLUMNS(
        SUMMARIZE(PCEST, PCEST[CODFILIAL]),
        "qtestger", CALCULATE(SUM(PCEST[QTESTGER])),
        "qtreserv", CALCULATE(SUM(PCEST[QTRESERV])),
        "qtbloq",   CALCULATE(SUM(PCEST[QTBLOQUEADA])),
        "giro_m1",  CALCULATE(SUM(PCEST[QTVENDMES1])),
        "giro_m2",  CALCULATE(SUM(PCEST[QTVENDMES2])),
        "giro_m3",  CALCULATE(SUM(PCEST[QTVENDMES3]))
    ),
    PCEST[CODPROD] = {int(codprod)}
)"""


def q_consumo_filiais_produto(codprod, meses, oper="SP"):
    """Consumo de PRODUÇÃO (rotina 1122) de UM produto por filial × mês — o pedaço do giro que
    não passa por venda (ver `q_consumo_producao`). Sem ele, a linha da Matriz de um item de kit
    e a da JID (matéria-prima, que só consome) sairiam com giro menor que o do card."""
    datas = ", ".join(f"DATE({int(m)//100}, {int(m)%100}, 1)" for m in meses)
    return f"""EVALUATE
SELECTCOLUMNS(
    SUMMARIZECOLUMNS(
        CONSUMO_PRODUCAO[CODFILIAL],
        CONSUMO_PRODUCAO[MES],
        FILTER(ALL(CONSUMO_PRODUCAO),
            CONSUMO_PRODUCAO[CODPROD] = {int(codprod)}
            && CONSUMO_PRODUCAO[CODOPER] = "{oper}"
            && CONSUMO_PRODUCAO[MES] IN {{{datas}}}),
        "qt", SUM(CONSUMO_PRODUCAO[QT])
    ),
    "codfilial", [CODFILIAL], "mes", [MES], "qt", [qt]
)"""


# ───────────────────────── estoque endereçado (QTDISP oficial) ─────────────────
def q_estoque_endereco(filiais=None):
    """SUM(PCESTENDERECO[QT]) por CODPROD, RUA<>99, filiais dadas (= ESTQ_ENDEREÇO do TI)."""
    inner = """ADDCOLUMNS(
        SUMMARIZE(PCESTENDERECO, PCESTENDERECO[CODPROD]),
        "qt_end", CALCULATE(SUM(PCESTENDERECO[QT]))
    )"""
    lista = _lista_filiais_dax(filiais)
    filtros = ["PCENDERECO[RUA] <> 99"]
    if lista:
        filtros.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    return f"""EVALUATE
FILTER(
    CALCULATETABLE({inner}, {", ".join(filtros)}),
    [qt_end] <> 0
)"""


# ───────────────────────── validade / FEFO ─────────────────────────
def _date_dax(d):
    return f"DATE({d.year},{d.month},{d.day})"


def q_validade(data_ini, data_fim, filiais=None):
    """Lotes vencendo na janela, estoque endereçado (RUA<>99, filiais). Grão produto+lote+validade."""
    lista = _lista_filiais_dax(filiais)
    filtros = ["PCENDERECO[RUA] <> 99"]
    if lista:
        filtros.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    # DESCRICAO via LOOKUPVALUE (PCESTENDERECO e PCPRODUT são ilhas, sem relacionamento):
    # garante o nome mesmo p/ item zerado no gerencial que não entra na lista principal.
    inner = """ADDCOLUMNS(
        SUMMARIZE(PCESTENDERECO,
            PCESTENDERECO[CODPROD], PCESTENDERECO[NUMLOTE], PCESTENDERECO[DTVAL]),
        "qt", CALCULATE(SUM(PCESTENDERECO[QT])),
        "DESCRICAO", LOOKUPVALUE(PCPRODUT[DESCRICAO], PCPRODUT[CODPROD], PCESTENDERECO[CODPROD])
    )"""
    return f"""EVALUATE
FILTER(
    CALCULATETABLE({inner}, {", ".join(filtros)}),
    PCESTENDERECO[DTVAL] >= {_date_dax(data_ini)}
    && PCESTENDERECO[DTVAL] <= {_date_dax(data_fim)}
    && [qt] > 0
)"""


def q_prox_venc(codprods, hoje, filiais=None):
    """Próximo vencimento (menor DTVAL futuro) do estoque endereçado, por CODPROD, p/ uma
    lista de códigos. Usado na aba Vencidos: no painel "já venceu e ainda está em estoque",
    mostra QUANDO o estoque atual vence — transforma "já perdi" em "aja antes de perder de novo".
    Só lotes com qt>0, RUA<>99, DTVAL>=hoje (o que já venceu no endereço é outro problema)."""
    if not codprods:
        return None
    lista = _lista_filiais_dax(filiais)
    filtros = ["PCENDERECO[RUA] <> 99"]
    if lista:
        filtros.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    cods = "{" + ",".join(str(int(c)) for c in codprods) + "}"
    inner = """ADDCOLUMNS(
        SUMMARIZE(PCESTENDERECO, PCESTENDERECO[CODPROD], PCESTENDERECO[DTVAL]),
        "qt", CALCULATE(SUM(PCESTENDERECO[QT]))
    )"""
    return f"""EVALUATE
GROUPBY(
    FILTER(
        CALCULATETABLE({inner}, {", ".join(filtros)}),
        PCESTENDERECO[CODPROD] IN {cods} && [qt] > 0
        && PCESTENDERECO[DTVAL] >= {_date_dax(hoje)}
    ),
    PCESTENDERECO[CODPROD],
    "prox_venc", MINX(CURRENTGROUP(), PCESTENDERECO[DTVAL])
)"""


def q_lotes_produto(codprod, filiais=None):
    """Todos os lotes/validades de um produto (drill 360°), estoque endereçado."""
    lista = _lista_filiais_dax(filiais)
    filtros = ["PCENDERECO[RUA] <> 99"]
    if lista:
        filtros.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    inner = """ADDCOLUMNS(
        SUMMARIZE(PCESTENDERECO,
            PCESTENDERECO[CODPROD], PCESTENDERECO[NUMLOTE], PCESTENDERECO[DTVAL]),
        "qt", CALCULATE(SUM(PCESTENDERECO[QT]))
    )"""
    return f"""EVALUATE
FILTER(
    CALCULATETABLE({inner}, {", ".join(filtros)}),
    PCESTENDERECO[CODPROD] = {int(codprod)} && [qt] > 0
)"""


# ───────────────────────── ocupação / WMS ─────────────────────────
def q_produto_enderecos(codprod, filiais=None):
    """Posições WMS de 1 produto (drawer): RUA/PREDIO/NIVEL/APTO + TIPOENDER + QT.
    QT>0, RUA<>99. Endereço vem por LOOKUPVALUE em PCENDERECO[CODENDERECO]."""
    lista = _lista_filiais_dax(filiais)
    filtros = ["PCENDERECO[RUA] <> 99"]
    if lista:
        filtros.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    inner = f"""SELECTCOLUMNS(
        FILTER(PCESTENDERECO, PCESTENDERECO[CODPROD] = {int(codprod)} && PCESTENDERECO[QT] > 0),
        "rua",    LOOKUPVALUE(PCENDERECO[RUA],       PCENDERECO[CODENDERECO], PCESTENDERECO[CODENDERECO]),
        "predio", LOOKUPVALUE(PCENDERECO[PREDIO],    PCENDERECO[CODENDERECO], PCESTENDERECO[CODENDERECO]),
        "nivel",  LOOKUPVALUE(PCENDERECO[NIVEL],     PCENDERECO[CODENDERECO], PCESTENDERECO[CODENDERECO]),
        "apto",   LOOKUPVALUE(PCENDERECO[APTO],      PCENDERECO[CODENDERECO], PCESTENDERECO[CODENDERECO]),
        "tipo",   LOOKUPVALUE(PCENDERECO[TIPOENDER], PCENDERECO[CODENDERECO], PCESTENDERECO[CODENDERECO]),
        "q",      PCESTENDERECO[QT],
        "dtval",  PCESTENDERECO[DTVAL],
        "numlote", PCESTENDERECO[NUMLOTE]
    )"""
    return f"""EVALUATE CALCULATETABLE({inner}, {", ".join(filtros)})"""


def q_ocupacao_kpis(filiais=None):
    """KPIs de ocupação na RÉGUA DO WMS (consulta 1772): exclui BLOQUEADO (BLOQUEIO="N") e
    inclui TODAS as ruas (a 99 conta como física no WMS). Bloqueados vão à parte.
    'com_estoque' = posições com estoque físico agora (QT>0) — leitura secundária."""
    lista = _lista_filiais_dax(filiais)
    fpos = ['PCENDERECO[ATIVO] = "S"', 'PCENDERECO[BLOQUEIO] = "N"']
    focc = ['PCESTENDERECO[QT] > 0', 'PCENDERECO[BLOQUEIO] = "N"']
    fbloq = ['PCENDERECO[ATIVO] = "S"', 'PCENDERECO[BLOQUEIO] = "S"']
    if lista:
        for f in (fpos, focc, fbloq):
            f.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    focc_situ = fpos + ['PCENDERECO[SITUACAO] = "O"']
    return f"""EVALUATE ROW(
    "posicoes", CALCULATE(COUNTROWS(PCENDERECO), {", ".join(fpos)}),
    "ocupadas", CALCULATE(COUNTROWS(PCENDERECO), {", ".join(focc_situ)}),
    "bloqueados", CALCULATE(COUNTROWS(PCENDERECO), {", ".join(fbloq)}),
    "com_estoque", CALCULATE(DISTINCTCOUNT(PCESTENDERECO[CODENDERECO]), {", ".join(focc)}),
    "produtos", CALCULATE(DISTINCTCOUNT(PCESTENDERECO[CODPROD]), {", ".join(focc)}),
    "pares", CALCULATE(COUNTROWS(SUMMARIZE(PCESTENDERECO, PCESTENDERECO[CODPROD], PCESTENDERECO[CODENDERECO])), {", ".join(focc)})
)"""


def q_posicoes_por_produto(filiais=None):
    """Mapa CODPROD -> nº de posições ocupadas (DISTINCTCOUNT CODENDERECO, QT>0)."""
    lista = _lista_filiais_dax(filiais)
    filtros = ["PCENDERECO[RUA] <> 99"]
    if lista:
        filtros.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    inner = """ADDCOLUMNS(
        SUMMARIZE(FILTER(PCESTENDERECO, PCESTENDERECO[QT] > 0), PCESTENDERECO[CODPROD]),
        "pos", CALCULATE(DISTINCTCOUNT(PCESTENDERECO[CODENDERECO]))
    )"""
    return f"""EVALUATE
FILTER(
    CALCULATETABLE({inner}, {", ".join(filtros)}),
    [pos] > 0
)"""


def q_ocupacao_por_rua(filiais=None):
    """Por RUA: posições (não bloqueadas) e ocupadas (SITUACAO="O") — régua do WMS."""
    lista = _lista_filiais_dax(filiais)
    fpos = ['PCENDERECO[ATIVO] = "S"', 'PCENDERECO[BLOQUEIO] = "N"']
    if lista:
        fpos.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    inner = """ADDCOLUMNS(
        SUMMARIZE(PCENDERECO, PCENDERECO[RUA]),
        "posicoes", CALCULATE(COUNTROWS(PCENDERECO)),
        "ocupadas", CALCULATE(COUNTROWS(PCENDERECO), PCENDERECO[SITUACAO] = "O")
    )"""
    return f"""EVALUATE CALCULATETABLE({inner}, {", ".join(fpos)})"""


def q_ocupacao_por_tipo(filiais=None):
    """Por TIPOENDER (AP=picking / AE=pulmão): posições (não bloqueadas) e ocupadas — régua WMS."""
    lista = _lista_filiais_dax(filiais)
    fpos = ['PCENDERECO[ATIVO] = "S"', 'PCENDERECO[BLOQUEIO] = "N"']
    if lista:
        fpos.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    inner = """ADDCOLUMNS(
        SUMMARIZE(PCENDERECO, PCENDERECO[TIPOENDER]),
        "posicoes", CALCULATE(COUNTROWS(PCENDERECO)),
        "ocupadas", CALCULATE(COUNTROWS(PCENDERECO), PCENDERECO[SITUACAO] = "O")
    )"""
    return f"""EVALUATE CALCULATETABLE({inner}, {", ".join(fpos)})"""


def q_rua_itens(rua, filiais=None):
    """Posições COM ESTOQUE de uma RUA (conferência): endereço + produto + qtd + validade."""
    lista = _lista_filiais_dax(filiais)
    filtros = [f"PCENDERECO[RUA] = {int(rua)}"]
    if lista:
        filtros.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    inner = """SELECTCOLUMNS(
        FILTER(PCESTENDERECO, PCESTENDERECO[QT] > 0),
        "predio",  LOOKUPVALUE(PCENDERECO[PREDIO],    PCENDERECO[CODENDERECO], PCESTENDERECO[CODENDERECO]),
        "nivel",   LOOKUPVALUE(PCENDERECO[NIVEL],     PCENDERECO[CODENDERECO], PCESTENDERECO[CODENDERECO]),
        "apto",    LOOKUPVALUE(PCENDERECO[APTO],      PCENDERECO[CODENDERECO], PCESTENDERECO[CODENDERECO]),
        "tipo",    LOOKUPVALUE(PCENDERECO[TIPOENDER], PCENDERECO[CODENDERECO], PCESTENDERECO[CODENDERECO]),
        "codprod", PCESTENDERECO[CODPROD],
        "qt",      PCESTENDERECO[QT],
        "dtval",   PCESTENDERECO[DTVAL]
    )"""
    return f"""EVALUATE CALCULATETABLE({inner}, {", ".join(filtros)})"""


def q_ocupacao_vazias(filiais=None, rua=None):
    """Posições que o WMS marca Ocupada (SITUACAO="O") mas SEM estoque físico
    (nenhum registro com QT>0) — o 'reservado vazio' — + o produto alocado à vaga.
    `rua` opcional restringe a uma rua (usado na conferência)."""
    lista = _lista_filiais_dax(filiais)
    fbase = ['PCENDERECO[SITUACAO] = "O"', 'PCENDERECO[RUA] <> 99', 'PCENDERECO[ATIVO] = "S"', 'PCENDERECO[BLOQUEIO] = "N"']
    if rua is not None:
        fbase.append(f"PCENDERECO[RUA] = {int(rua)}")
    if lista:
        fbase.append(f"PCENDERECO[CODFILIAL] IN {lista}")
    cond = " && ".join(fbase) + ' && CALCULATE(COUNTROWS(PCESTENDERECO), PCESTENDERECO[QT] > 0) = 0'
    return f"""EVALUATE
SELECTCOLUMNS(
    FILTER(PCENDERECO, {cond}),
    "rua",     PCENDERECO[RUA],
    "predio",  PCENDERECO[PREDIO],
    "nivel",   PCENDERECO[NIVEL],
    "apto",    PCENDERECO[APTO],
    "tipo",    PCENDERECO[TIPOENDER],
    "codprod", CALCULATE(MAX(PCESTENDERECO[CODPROD])),
    "nprod",   CALCULATE(DISTINCTCOUNT(PCESTENDERECO[CODPROD]))
)"""


def q_desc_de(codprods):
    """DESCRICAO de uma lista de códigos direto do PCPRODUT (SEM filtro REVENDA/FL) —
    resolve nome de item zerado/fora-de-linha que não está no snapshot nem no cadastro."""
    lista = "{" + ",".join(str(int(c)) for c in codprods) + "}"
    return (f'EVALUATE SELECTCOLUMNS(FILTER(PCPRODUT, PCPRODUT[CODPROD] IN {lista}), '
            f'"CODPROD", PCPRODUT[CODPROD], "DESCRICAO", PCPRODUT[DESCRICAO])')


# ───────────────────────── vencidos (perda de validade) ─────────────────────────
def q_vencidos(filiais=None):
    """Itens baixados por PERDA VALIDADE (conta 200042). Grão = item da nota.

    PCMOV/PCNFSAID/PCLANC já vêm escopados na conta 200042 pela origem (Oracle),
    por isso PCMOV é o fato e não precisa filtrar conta aqui.

    ⚠️ O join é por NUMTRANSVENDA, **não** por NUMNOTA: NUMNOTA se repete ao longo
    dos anos (a nota 5548 aparece com 15 datas distintas) e juntar por ela infla o
    resultado ~3,5x (1.308 linhas vs. 377 reais). NUMTRANSVENDA é 1:1 com a nota.

    Como PCMOV/PCNFSAID/PCPRODUT/PCFORNEC/PCEMPR são ilhas (sem relacionamento no
    modelo), a costura é por LOOKUPVALUE — mesmo padrão do q_validade.
    """
    lista = _lista_filiais_dax(filiais)
    fato = f"FILTER(PCMOV, PCMOV[CODFILIAL] IN {lista})" if lista else "PCMOV"
    return f"""EVALUATE
VAR Base = ADDCOLUMNS({fato},
    "@dtsaida",   LOOKUPVALUE(PCNFSAID[DTSAIDA],   PCNFSAID[NUMTRANSVENDA], PCMOV[NUMTRANSVENDA]),
    "@descricao", LOOKUPVALUE(PCPRODUT[DESCRICAO], PCPRODUT[CODPROD], PCMOV[CODPROD]),
    "@codfornec", LOOKUPVALUE(PCPRODUT[CODFORNEC], PCPRODUT[CODPROD], PCMOV[CODPROD])
)
VAR ComForn = ADDCOLUMNS(Base,
    "@fornecedor", LOOKUPVALUE(PCFORNEC[FORNECEDOR],   PCFORNEC[CODFORNEC], [@codfornec]),
    "@codcompr",   LOOKUPVALUE(PCFORNEC[CODCOMPRADOR], PCFORNEC[CODFORNEC], [@codfornec])
)
VAR Full = ADDCOLUMNS(ComForn,
    "@comprador", LOOKUPVALUE(PCEMPR[NOME], PCEMPR[MATRICULA], [@codcompr])
)
RETURN
SELECTCOLUMNS(Full,
    "dtsaida",      [@dtsaida],
    "numnota",      PCMOV[NUMNOTA],
    "codprod",      PCMOV[CODPROD],
    "descricao",    [@descricao],
    "qt",           PCMOV[QT],
    "punit",        PCMOV[PUNIT],
    "total",        PCMOV[QT] * PCMOV[PUNIT],
    "codfornec",    [@codfornec],
    "fornecedor",   [@fornecedor],
    "codcomprador", [@codcompr],
    "comprador",    [@comprador],
    "codfilial",    PCMOV[CODFILIAL]
)"""
