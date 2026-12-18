"""
Motor de cálculo do painel de estoque — metodologia OFICIAL (query do TI).

Giro = média de 3 meses (QTVENDMES1..3); QTDISP = estoque endereçado (default) ou
gerencial; custo = CUSTOFIN. Produz lista de produtos enriquecida + cockpit +
ranking de fornecedores + FEFO de validade.

Técnicas: Days of Supply, ABC (Pareto), XYZ (variabilidade), matriz ABC-XYZ,
ponto de reposição (ROP) com lead time por fornecedor, ruptura, dead stock, FEFO.
"""

import calendar
import math
import statistics
from datetime import datetime, date, timedelta


# ───────────────────────── parâmetros (configuráveis) ─────────────────────────
DEFAULTS = {
    "giro_base":        "media3",  # media3 (oficial) | m1 (último mês)
    "base_estoque":     "gerencial",  # gerencial (QTESTGER cru, oficial v3) | endereco (WMS)
    "lead_time":        10,        # dias (fallback quando o fornecedor não tem prazo)
    "dias_seguranca":   25,        # dias de estoque de segurança
    "cobertura_total":  45,        # dias-alvo de cobertura p/ COMPRA (N2 da planilha = 45d)
    "ruptura_dias":     30,        # cobertura <= isso = ruptura
    "horizonte_val":    30,        # janela de risco de vencimento
    "parado_atencao":   60,        # dias sem venda
    "parado_critico":   90,
    "parado_mcritico":  120,
    "excesso_cob":      120,       # cobertura acima disso = excesso
    "abc_a":            80.0,      # % acumulado
    "abc_b":            95.0,
    "xyz_x":            0.5,       # coeficiente de variação
    "xyz_y":            1.0,
    "forecast":         0,         # 1 = giro vem do forecast (RCA mensal); 0 = média3 oficial
    "forecast_meses":   6,         # janela da média móvel simples do forecast bruto
    "forecast_sazonal": 0,         # 1 = aplica fator sazonal ano-a-ano (implica forecast on)
    "arredonda_cx":     1,         # 1 = arredonda sugestão/pedido p/ caixa fechada (QTUNITCX)
    # ⚠️ Os dois abaixo são a RÉGUA DE MEDIÇÃO do "Estoque ideal" (Painel gerencial) — NÃO alteram
    # a sugestão de compra. `cobertura_total` (alvo de COMPRA) segue independente de propósito:
    # um diz até onde comprar, o outro diz a partir de quanto o SKU conta como coberto. Antes de
    # 07/2026 os dois valores estavam cravados em resumo_estoque_ideal(); viraram parâmetro a
    # pedido do diretor p/ calibrar na prática antes de fixar o número.
    "ideal_dias":       45,        # cobertura mínima (dias) p/ o SKU contar como "ideal"
    "ideal_meta_pct":   90,        # % dos SKUs que giram que precisa estar na faixa ideal
    # Janela do "produto novo" no Estoque parado (⚙ Parâmetros → "Produtos novos"). Ver
    # `parado_faixa_de`: item que nunca vendeu e chegou dentro dela não é dead stock, é
    # mercadoria que ainda não teve chance. Parâmetro (e não 15 cravado) pelo mesmo motivo do
    # `ideal_dias`: é calibração de negócio, e o diretor quer olhar o número antes de fixá-lo.
    "novo_dias":        15,        # dias desde a ENTRADA p/ o item contar como "produto novo"
    # ── Watchlist "Em desaceleração" (08/2026, pedido do diretor) ──────────────────────────────
    # ⚠️ Isto NÃO é capital parado e NÃO pode virar capital parado. Nasceu de um pedido para
    # DERRUBAR o piso do parado de 60 para 20 dias; medido no BI, a faixa 20-59 é **100% curva C**
    # (o item de curva A que está há mais tempo sem vender está há 14 dias, o de B há 16) e 392 dos
    # 413 itens TÊM giro — eles vendem, só não venderam nas últimas semanas. Baixar o piso dobrava
    # o KPI de capital parado (R$ 179k → R$ 366k) com rotação normal de curva C. A saída acordada
    # foi uma lista à parte: quem está desacelerando aparece cedo sem contaminar o placar.
    "desacel_de":        20,       # dias sem venda: início da janela de desaceleração
    "desacel_ate":       60,       # fim (exclusivo) — daqui pra frente já é capital parado
    # ⚠️ 90 é PISO, não preferência. A cobertura MEDIANA de um item de curva C que está vendendo
    # normal é de **84 dias** nesta base (p25 40 · p75 195 · p90 463): ter 3 meses de estoque é o
    # comportamento normal do item C. Em 90 o filtro ainda separa (deixa passar 61% da janela);
    # em 45 ele deixaria passar 82% e viraria enfeite. Descer daqui exige refazer a medição.
    "desacel_cob":       90,       # cobertura (dias) acima da qual o item entra na watchlist
    # Piso de valor: 41% da lista custava menos de R$ 200 por item e somava 6,8% do dinheiro.
    # Sem ele a lista tem 249 linhas; com ele tem 147 e ainda carrega 93,2% do valor.
    # ⚠️ É PISO DE VALOR, de propósito, e não um "top 50": lista de tamanho fixo NUNCA melhora —
    # mostraria 50 itens hoje e 50 depois do problema resolvido pela metade. Numa métrica que a
    # Evolução usa para provar gestão, número constante por construção é pior que não ter métrica.
    "desacel_valor_min": 200,      # R$ mínimos de estoque parado no item p/ entrar na lista
    # ── Meta de ruptura por curva (placar da aba Meta de ruptura) ──
    # ⚠️ Estes três são consumidos SÓ NO FRONT (o placar é montado em JS). Entram no DEFAULTS
    # mesmo assim porque são régua de PLACAR, e desde 08/2026 a régua de placar tem de ser uma
    # por empresa: sem estarem aqui, ficariam de fora do padrão oficial (`multpel_config`) e
    # seguiriam sendo a única parte do ⚙ presa ao navegador de cada pessoa — exatamente o
    # problema que a mudança veio resolver. Nenhum cálculo do servidor os lê hoje.
    "meta_rup_a":        2.0,      # % s/ pedido tolerado na curva A
    "meta_rup_b":        5.0,      # curva B
    "meta_rup_c":       10.0,      # curva C
}
_STR_PARAMS = {"giro_base", "base_estoque"}


def _aplica(p, q):
    """Sobrepõe `q` em `p`, só chaves conhecidas, com cast numérico. Valor ilegível é IGNORADO
    (fica o que já estava) — nunca vira zero, que é o modo de falha silenciosa que os clamps
    abaixo existem para evitar."""
    for k, v in (q or {}).items():
        if k not in p or v in (None, ""):
            continue
        if k in _STR_PARAMS:
            p[k] = str(v)
        else:
            try:
                p[k] = float(v) if "." in str(v) else int(v)
            except (TypeError, ValueError):
                pass
    return p


def merge_params(q, base=None):
    """Mescla querystring (dict) sobre a régua vigente, com cast numérico.

    TRÊS camadas, nesta ordem — cada uma sobrepõe a anterior:
      1. `DEFAULTS`  — o que o código traz;
      2. `base`      — a régua OFICIAL da empresa (`store.params_oficiais()`), definida por quem
                       tem a flag `pode_parametrizar`. `None`/vazio ⇒ vale o DEFAULTS, que é o
                       caso normal enquanto ninguém salvou nada;
      3. `q`         — a querystring, que é a SIMULAÇÃO de sessão de quem está na tela.

    ⚠️ A querystring continua vencendo, e isso é de propósito: é o que mantém o e-mail, o export
    e o recorte de tela funcionando exatamente como antes. Tirar essa precedência quebraria o
    fluxo que o diretor descreveu em 08/2026 — ver o lead real do fornecedor, ajustar, gerar o
    pedido daquele fornecedor.

    ⚠️ **A função continua PURA** (não lê banco). Quem busca a régua oficial é o chamador
    (`routes._params_oficiais`). Fosse ela a ler, cada teste de parâmetro precisaria de Postgres
    e o `agregar` do histórico perderia a pureza que permite recalcular o passado.
    """
    p = dict(DEFAULTS)
    _aplica(p, base)
    _aplica(p, q)
    # Clamp do que vem do usuário. `novo_dias` = 0 não erraria alto: simplesmente esvaziaria o
    # card "Novos" e devolveria os itens ao 121+ sem ninguém perceber — o mesmo modo de falha
    # silenciosa que o `regua_estoque_ideal` já trata para o limiar do Estoque ideal.
    p["novo_dias"] = max(1, int(_n(p["novo_dias"]) or DEFAULTS["novo_dias"]))
    # Clamps da watchlist, pelo mesmo motivo do `novo_dias`: nenhum deles erraria ALTO. Cobertura
    # ou valor negativos, ou uma janela invertida (`de` >= `ate`), esvaziariam o card em silêncio —
    # e card vazio é lido como "não tem problema nenhum", não como "o parâmetro está quebrado".
    p["desacel_de"] = max(1, int(_n(p["desacel_de"]) or DEFAULTS["desacel_de"]))
    p["desacel_ate"] = max(p["desacel_de"] + 1, int(_n(p["desacel_ate"]) or DEFAULTS["desacel_ate"]))
    p["desacel_cob"] = max(0, int(_n(p["desacel_cob"])))
    p["desacel_valor_min"] = max(0.0, _n(p["desacel_valor_min"]))
    return p


# ───────────────────────── helpers ─────────────────────────
def _n(x):
    if x in (None, ""):
        return 0.0
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def cod_str(v):
    """Código numérico do BI -> string SEM o `.0`. `7.0` vira `"7"`; texto passa limpo.

    ⚠️ Nasceu de um bug de PRODUÇÃO no filtro de Departamento (08/2026, achado pelo diretor no
    1º clique). O Power BI devolve `PCPRODUT[CODEPTO]` como FLOAT, e os dois lados do filtro
    formatavam diferente:

        Python  str(7.0)    -> "7.0"   (virava o `value` da <option>)
        JS      String(7.0) -> "7"     (era o que o `filtered()` comparava)

    O JavaScript derruba o `.0` de um inteiro, o Python mantém — `"7" !== "7.0"` e **nenhum
    produto casava**. Selecionar qualquer departamento esvaziava a tela nas 22 abas, enquanto o
    Excel saía com os 152 itens (o `_aplicar_filtros_cliente` comparava com a régua do Python e
    acertava). Tela vazia ao lado de export cheio.

    Também conserta a ordenação: `sorted()` de string punha `"2.0"` DEPOIS de `"18.0"`.

    ⚠️ Use nas DUAS pontas — na `<option>` e no campo do produto. Normalizar só um lado troca o
    lado que quebra, não conserta."""
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return str(int(f)) if f.is_integer() else str(f)


def _parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "")).date()
    except ValueError:
        return None


def data_ultima_venda(dt_saida_estoque, dt_venda, desde):
    """Data da última VENDA de verdade — a régua de "dias sem venda" (Parado, Cockpit, foto).

    ⚠️ O `PCEST[DTULTSAIDA]` é a última SAÍDA de qualquer tipo, não a última venda. Caso de
    25/11/2026 (João Victor): dois itens tinham `DTULTSAIDA` na véspera com o estoque
    intacto e **nenhuma** linha na FATURAMENTO_VENDAS havia meses — nem venda, nem
    transferência, nem bonificação. O painel os dava
    como "saíram ontem" e eles sumiam do Estoque parado. Medido no BI no mesmo dia: outros itens
    escondidos do Parado assim e mais de cem em faixa de dias errada.

    `dt_venda` = MAX(DTSAIDA) com CODOPER='S' no RCA (filiais de venda da unidade); `desde` = 1º dia
    do histórico do RCA. Sem venda no histórico, o RCA não sabe se o item vendeu antes dele:
    - `DTULTSAIDA` anterior ao histórico → vale ela (é o que se sabe);
    - `DTULTSAIDA` DENTRO do histórico sem venda nele → essa saída não foi venda; a última venda,
      se houve, é anterior ao histórico. Fica em `desde − 1` (cai em 121+, o lado conservador:
      na dúvida aparece como parado em vez de sumir). Nunca `None`: `None` = "nunca vendeu", e
      com entrada recente viraria "Novo", escondendo item que pode ter vendido em 2023.
    `desde=None` (RCA fora) → devolve a `DTULTSAIDA` crua, o comportamento de antes."""
    if desde is None:
        return dt_saida_estoque
    if dt_venda is not None:
        return dt_venda
    if dt_saida_estoque is None or dt_saida_estoque < desde:
        return dt_saida_estoque
    return desde - timedelta(days=1)


def _giro_mensal(row, base, consumo=None):
    """Giro mensal do item = venda + CONSUMO DE PRODUÇÃO, nos mesmos 3 meses fechados.

    ⚠️ `consumo` é a demanda que não passa por venda: a rotina 1122 baixa o componente com
    `NUMNOTA = 0`, movimento interno, e o Winthor **não soma isso em `QTVENDMES1..3`**. Sem ele o
    módulo enxergava só parte da demanda dos itens de kit — medido no BI, 54 produtos do Atacado
    com consumo equivalente a 38,7% da venda, cobertura inflada ~3x e sugestão de compra abaixo do
    necessário. Ver `queries.q_consumo_producao`.

    ⚠️ **As janelas TÊM de estar alinhadas**: `m1/m2/m3` do consumo são os MESMOS 3 meses fechados
    do `QTVENDMES1/2/3`. Somar 4 meses de consumo com 3 de venda inflaria o giro em silêncio.

    `consumo=None` (default) devolve exatamente o comportamento anterior — é o que mantém a
    instância sem a tabela `CONSUMO_PRODUCAO` publicada rodando idêntica."""
    c = consumo or {}
    g1 = _n(row.get("giro_m1")) + _n(c.get("m1"))
    g2 = _n(row.get("giro_m2")) + _n(c.get("m2"))
    g3 = _n(row.get("giro_m3")) + _n(c.get("m3"))
    if base == "m1":
        return g1
    return round((g1 + g2 + g3) / 3)  # media3 — oficial do TI


def _meses_anteriores(hoje, n):
    """Lista dos N AnoMes (YYYYMM) imediatamente anteriores ao mês de `hoje` (mais recente 1º)."""
    out, ano, mes = [], hoje.year, hoje.month
    for _ in range(n):
        mes -= 1
        if mes == 0:
            mes, ano = 12, ano - 1
        out.append(ano * 100 + mes)
    return out


def _meses_ate(hoje, n):
    """Lista dos N AnoMes terminando NO MÊS CORRENTE (ordem cronológica, mais antigo 1º).
    Usada SÓ pelo gráfico de venda 12m do 360°, que precisa mostrar o mês em andamento
    (o comprador quer ver a venda de hoje). NÃO usar em giro/forecast/sazonal: lá a janela
    é de meses FECHADOS de propósito — um mês pela metade subestimaria a previsão."""
    out, ano, mes = [], hoje.year, hoje.month
    for _ in range(int(n)):
        out.append(ano * 100 + mes)
        mes -= 1
        if mes == 0:
            mes, ano = 12, ano - 1
    return list(reversed(out))


def previsao_giro_mensal(serie_am, meses, hoje):
    """Forecast bruto: média móvel SIMPLES da QT vendida nos N meses fechados anteriores.
    serie_am: {AnoMes: qtd}. Retorna giro mensal previsto (qtd/mês) ou None se sem histórico."""
    if not serie_am:
        return None
    chaves = _meses_anteriores(hoje, int(meses))
    total = sum(_n(serie_am.get(am)) for am in chaves)
    return round(total / len(chaves)) if chaves else None


def giro_novo_item(serie_am, hoje, janela=6):
    """Giro mensal p/ ITEM NOVO cujo giro média-3m oficial deu 0 (os campos QTVENDMES1..3 do
    PCEST são os 3 meses FECHADOS anteriores — ainda zerados p/ item com <3 meses de casa),
    mas que já teve venda REAL recente (RCA). Média da qtd vendida sobre os meses ativos, do
    1º mês com venda (dentro da janela) até o mês fechado mais recente — não dilui pelos meses
    anteriores ao lançamento. serie_am: {AnoMes: qtd}. None se nunca vendeu na janela."""
    if not serie_am:
        return None
    chaves = _meses_anteriores(hoje, int(janela))          # meses fechados, mais recente 1º
    com_dado = [am for am in chaves if _n(serie_am.get(am)) > 0]
    if not com_dado:
        return None
    prim = min(com_dado)                                    # 1º mês com venda dentro da janela
    ativos = [am for am in chaves if am >= prim]            # do lançamento até o mês fechado atual
    total = sum(_n(serie_am.get(am)) for am in ativos)
    return round(total / len(ativos)) if ativos else None


def giro_mes_corrente(serie_am, hoje):
    """Giro mensal = venda CRUA acumulada do MÊS CORRENTE (RCA). Último recurso quando não há
    média-3m NEM meses fechados com venda — item que só começou a girar no mês em andamento.
    Sem isto o giro fica 0, o item some do abastecimento e gera ruptura mesmo vendendo (decisão
    do sócio 07/2026: 'trazer a venda do item no mês quando não tiver a média dos 3 meses').
    NÃO anualiza — usa a venda do mês como está; o número sobe conforme o mês avança.
    serie_am: {AnoMes: qtd}. None se o mês corrente ainda não teve venda."""
    if not serie_am:
        return None
    am = hoje.year * 100 + hoje.month
    q = _n(serie_am.get(am))
    return round(q) if q > 0 else None


def zerados_com_venda_no_mes(snapshot, prod_map, venda_mensal_map, hoje):
    """Códigos do universo que ficaram FORA do snapshot e venderam no mês corrente (RCA).

    O snapshot do PCEST corta quem tem estoque zero E venda zero nos 3 meses fechados — certo
    para o catálogo morto (~1.600 itens no Atacado), errado para o item que ficou sem estoque por
    3 meses e voltou a vender: ele some do painel justamente quando é uma ruptura. Caso que
    originou isto (João Victor, 20/10/2026): o 56664 vendeu em abr–jun, nada em jul–set, 8 un em
    10/10, zerado em todas as filiais — e não aparecia em tela nenhuma.

    ⚠️ **Só o mês corrente, de propósito** (opção estreita, decisão do Gabriel). Abrir para "vendeu
    nos últimos 6 meses" traria ~60 itens, muitos de pico pontual ou fora de linha — o 55465
    vendeu 2.209 un em abril e quase nada depois, e o `giro_novo_item` projetaria 414/mês com
    sugestão de compra. O critério é o MESMO do `giro_mes_corrente`, então todo item que volta
    tem giro > 0 (o `giro_novo_item` ou, na falta dele, a venda do mês) e entra como ruptura,
    nunca como "sem giro" de estoque zero.

    Item zerado com pedido em aberto e sem venda no mês continua fora (ver README)."""
    no_snap = {int(_n(r.get("CODPROD"))) for r in snapshot}
    return sorted(c for c, serie in (venda_mensal_map or {}).items()
                  if c in prod_map and c not in no_snap and giro_mes_corrente(serie, hoje))


def fatores_sazonais(serie_am, hoje, janela=24, min_meses=12):
    """Índices sazonais ano-a-ano a partir da venda mensal (RCA).
    media_mensal = média dos últimos `janela` meses (naturalmente dessazonalizada);
    fator[m] = média do mês-calendário m ÷ media_mensal, clampado a [0.3, 3.0].
    Retorna {"media_mensal", "fatores": {1..12}} ou None se histórico < min_meses."""
    if not serie_am:
        return None
    chaves = _meses_anteriores(hoje, int(janela))
    com_dado = [am for am in chaves if am in serie_am]
    if len(com_dado) < int(min_meses):
        return None
    media_mensal = sum(_n(serie_am.get(am)) for am in chaves) / len(chaves)
    if media_mensal <= 0:
        return None
    fatores = {}
    for m in range(1, 13):
        obs = [_n(serie_am.get(am)) for am in chaves if am % 100 == m and am in serie_am]
        fatores[m] = max(0.3, min(3.0, (sum(obs) / len(obs)) / media_mensal)) if obs else 1.0
    return {"media_mensal": media_mensal, "fatores": fatores}


def previsao_giro_sazonal(saz, mes):
    """Giro mensal previsto p/ um mês-calendário: nível dessazonalizado × fator do mês."""
    return round(saz["media_mensal"] * saz["fatores"].get(mes, 1.0))


DIAS_TRANSICAO = 7        # janela do bloqueio recente (ver qt_em_transicao)
FRACAO_MIN_ENTRADA = 0.5  # bloqueio < metade da última entrada = sobra de avaria (ver qt_em_transicao)


def qt_em_transicao(qtbloq, dtultent, hoje=None, dias=DIAS_TRANSICAO, linhas=None):
    """Mercadoria que JÁ CHEGOU e está entre o pedido e o estoque disponível ("pré-entrada":
    recebida, aguardando conferência/liberação). Nas palavras do diretor: *"tá bloqueado pq sai
    de pedido e fica na transição para estoque disponível"*.

    **Por que existe:** o Winthor, na pré-entrada, baixa o `PCITEM[QTENTREGUE]` (o item sai de
    "já pedido") e lança a quantidade em `QTESTGER` **e** em `QTBLOQUEADA` — disponível fica 0.
    Sem isto, a mercadoria some das DUAS contas ao mesmo tempo e o item volta a aparecer como
    "ruptura sem pedido" → o app **sugere comprar de novo o que já está no armazém**. Medido em
    07/2026: 130 linhas, **R$ 198.683** de mercadoria em transição (22 viravam ruptura falsa,
    108 inflavam a sugestão em silêncio).

    ⚠️ **Heurística, não fato.** O Winthor usa o MESMO `QTBLOQUEADA` para avaria e para
    pré-entrada, e o `MOTIVOBLOQESTOQUE` vem vazio nesta base — não há campo que os separe.
    Discrimina-se pela DATA: bloqueio com entrada recente é transição; bloqueio velho é avaria
    de verdade (e essa deve mesmo continuar sugerindo compra). Validado contra uma 2ª fonte
    independente (`PEDIDO_ENTRADA`, a data em que a NF do pedido entrou): **21 de 21** itens com
    bloqueio ≤3d têm NF entrando junto, contra **2 de 122** no bloqueio >30d.

    `linhas` = posição do item POR FILIAL (`[{qtbloq, dtultent, qtultent}, ...]`) — o caminho bom
    desde 08/2026, quando o diretor reportou itens em AVARIA aparecendo como pré-entrada.
    Duas correções, e nenhuma delas é ajuste de limiar:

    1. **Parear filial a filial.** O snapshot agrega o produto com `SUM(QTBLOQUEADA)` e
       `MAX(DTULTENT)` — some as filiais dos dois lados e cruza o bloqueio de UMA com a data de
       OUTRA. No Atacado (filiais 3+5) bastava uma entrada recente na Matriz para carimbar como
       "chegando" uma avaria velha parada no Depósito. Não era mudança de rotina no ERP: a
       agregação já misturava as duas coisas desde sempre.
    2. **Teto na quantidade da última entrada (`QTULTENT`).** `DTULTENT` é a data da última
       entrada de QUALQUER natureza, e nada garante que ela explique o que está bloqueado hoje.
       Se há 200 un bloqueadas e a última entrada trouxe 12, no máximo 12 podem ser pré-entrada —
       as outras 188 são avaria e devem continuar contando como ruptura (e sugerindo compra).
       Cap, não filtro: descartar a linha inteira jogaria fora a parte legítima.
    3. **Piso de METADE da última entrada** (10/11/2026, aprovado pelo João Victor "aplicar e
       avaliar"). Depois que a NF é liberada, a avaria que sobra continua casando com a entrada
       recente por até 7 dias: o 46459 tinha 433 bloqueadas (73 avaria + 360 da NF de 06/11);
       liberados os 360, as 73 viraram "a liberar". A pré-entrada bloqueia a NF inteira — então
       bloqueio menor que metade da última entrada é sobra (avaria). Medido no BI de 09/11
       (Atacado): 103 → 19 itens a liberar; sugestão NF +0,4% (erro na direção de comprar).
       Ainda é estimativa: as últimas 60 de uma entrada de 600, todas bloqueadas, não dá para
       separar. O dado exato é a `PCMOVPREENT` (abaixo).

    Sem `linhas` (fixtures antigas, modo BD sem a query) cai no comportamento anterior — errado
    a favor de comprar de novo, que é o erro que já existia e não uma regressão nova.

    🔁 **Trocar por dado exato quando der:** `PCMOVPREENT` (107.566 linhas no Oracle) é a tabela
    da pré-entrada. Falta descobrir como marcar a que ainda está pendente e publicá-la no dataset
    (mesmo caminho da `TRIB_ENTRADA`). Aí só o corpo desta função muda — o resto do app não sabe
    de onde vem o número. (`PCNFENT.CONFERIDO` foi testado e é campo morto: 'N' em 2.287 linhas,
    nulo em 26, nenhum 'S'.) Pista forte ainda não explorada: no WMS a **RUA 99** é o endereço de
    avaria (o app já a exclui do endereçado) — bloqueio endereçado ali é avaria por definição.

    Retorna a quantidade em transição (float)."""
    hoje = hoje or date.today()
    lim = int(dias)

    def _uma(qb, dt_raw, qult=None):
        q = _n(qb)
        if q <= 0:
            return 0.0
        dt = _parse_dt(dt_raw)
        if dt is None or (hoje - dt).days > lim:
            return 0.0
        qu = _n(qult)
        if qu <= 0:
            return q
        # 3. menos da METADE da última entrada bloqueada = sobra, não NF esperando liberação
        if q < FRACAO_MIN_ENTRADA * qu:
            return 0.0
        return min(q, qu)

    if linhas:
        return float(sum(_uma(l.get("qtbloq"), l.get("dtultent"), l.get("qtultent"))
                         for l in linhas))
    return _uma(qtbloq, dtultent)


ENTRADA_JANELA_DIAS = 30   # quanto para trás o filtro "Entrou nos últimos X dias" alcança


def ultima_entrada_por_produto(linhas):
    """{cod: {"dtultent": "AAAA-MM-DD", "qtultent": qt}} a partir das linhas POR FILIAL.

    A quantidade soma só as filiais cuja entrada é a MAIS RECENTE do produto: o `QTULTENT` de cada
    filial é a quantidade da última entrada DELA, e somar todas juntaria a NF de hoje da Matriz com
    uma de agosto do Depósito."""
    por_cod = {}
    for l in linhas or []:
        dt = _parse_dt(l.get("dtultent"))
        if dt is None:
            continue
        cod = int(_n(l.get("CODPROD")))
        cur = por_cod.get(cod)
        if cur is None or dt > cur[0]:
            por_cod[cod] = [dt, _n(l.get("qtultent"))]
        elif dt == cur[0]:
            cur[1] += _n(l.get("qtultent"))
    return {c: {"dtultent": dt.isoformat(), "qtultent": _round(qt)} for c, (dt, qt) in por_cod.items()}


def arredonda_caixa(qt, qtunitcx):
    """Arredonda `qt` PRA CIMA em caixas fechadas. Retorna (qt_arredondado, n_caixas).
    No-op (qt, None) se qtunitcx<=1 ou qt<=0."""
    if not qtunitcx or qtunitcx <= 1 or qt <= 0:
        return qt, None
    cx = math.ceil(qt / qtunitcx)
    return cx * qtunitcx, cx


# ───────────────── medidas logísticas (peso e cubagem) — FONTE ÚNICA ─────────────────
# Caixa maior que isto é fisicamente impossível no negócio: não passa em palete/porta, e
# ninguém movimenta na mão. Serve de GUARDA contra cadastro em que alguém gravou o dado do
# MÁSTER no registro da unidade — aí o "× fator de caixa" infla o resultado pelo fator inteiro.
MAX_M3_CAIXA = 1.5
MAX_KG_CAIXA = 50.0


def medidas_unitarias(cad, fator=1):
    """Volume (m³), peso bruto e peso líquido de UMA unidade + se o cadastro é confiável.

    ⚠️ A fonte é o **PCPRODUT**, não a PCEMBALAGEM. Validado contra o pedido 565848 do
    Winthor (fornecedor 9406, 22 itens): `PCPRODUT × quantidade em UNIDADES` reproduz os
    TRÊS totais do rodapé do 211 ao centavo — líquido 14.482,02, bruto 14.497,64 e volume
    23,50 m³. A PCEMBALAGEM não serve: `PESOBRUTO` está vazio em **75,6%** dos produtos de
    revenda e `VOLUME` em **100%**. Era ela a fonte do peso até 08/2026, e por isso o PDF
    saía com 6.758 kg onde o ERP dizia 14.497,64 (−53%) — o item de maior peso do pedido
    (49447, 350 caixas) simplesmente contava zero.

    ⚠️ Havia um segundo defeito na fonte antiga: `qtunit` e `pesobruto` vinham de dois
    `MAX()` INDEPENDENTES da PCEMBALAGEM, que tem uma linha por embalagem. O fator de uma
    linha casava com o peso de outra (cód. 46661: fator 24 com o peso do pacote de 12).

    `confiavel=False` quando a caixa implicada é impossível — a tela mostra "—" e diz
    quantos itens ficaram de fora, em vez de exibir 730 kg/caixa como se fosse fato.
    Os cadastros nessa situação estão em `cubagem_a_corrigir.csv` (70 produtos, 08/2026).
    """
    cad = cad or {}
    f = fator if fator and fator > 1 else 1
    vol, bruto, liq = _n(cad.get("VOLUME")), _n(cad.get("PESOBRUTO")), _n(cad.get("PESOLIQ"))
    if vol <= 0:   # sem VOLUME, deriva das dimensões (A×L×C em cm → m³)
        a, l, c = _n(cad.get("ALTURAM3")), _n(cad.get("LARGURAM3")), _n(cad.get("COMPRIMENTOM3"))
        vol = (a * l * c) / 1e6 if (a > 0 and l > 0 and c > 0) else 0.0
    confiavel = not ((vol > 0 and vol * f > MAX_M3_CAIXA)
                     or (bruto > 0 and bruto * f > MAX_KG_CAIXA))
    return {"vol": vol, "bruto": bruto, "liq": liq, "confiavel": confiavel}


def item_master(qtd_un, qtunitcx, custo_unit, embalagem=None):
    """Converte um item do pedido (gravado sempre em UNIDADES) para a **unidade master**,
    que é como o pedido tem de sair no PDF e na planilha de importação do Winthor.

    Fonte única de verdade dos dois documentos — antes a regra estava duplicada no PDF e na
    planilha e elas divergiram: o PDF saía em caixa e o Excel em unidade (pedido do diretor
    07/2026, "tem que sair tudo em unidade Master").

    Devolve `(qtd, preco, unidade)`, com **`qtd × preco` sempre igual a `qtd_un × custo_unit`** —
    o valor da linha não pode mudar por causa da conversão.
    • com fator (`qtunitcx` > 1): qtd em CAIXAS e preço da CAIXA (`custo_unit × fator`);
    • sem fator: a unidade do Winthor já É a master → devolve como está ("un").
    O fator vem do `QTUNITCX`/`QTUNIT`, não do texto da embalagem — os dois divergem em alguns
    cadastros (ex.: cód. 57474, embalagem diz CX/0100/UN mas o fator real é 10).

    ⚠️ Só o RÓTULO da unidade sai do texto da `embalagem` (`FD/8X192/UN` → "FD"); o NÚMERO
    continua vindo do fator, pelo motivo acima. Antes devolvia "CX" sempre que houvesse
    fator, e o comprador — que confere o PDF da JOGA contra o 211 linha a linha — via "CX"
    onde o Winthor imprime "FD" (achado 08/2026, comparando o pedido 565848)."""
    q = _n(qtd_un)
    cx = _n(qtunitcx)
    custo = _n(custo_unit)
    if cx > 1 and q > 0:
        n_cx = math.ceil(q / cx)
        return n_cx, _round(custo * cx, 4), _rotulo_master(embalagem)
    return int(round(q)), _round(custo, 4), "UN"


def _rotulo_master(embalagem):
    """"FD/8X192/UN" → "FD". Só letras, no máx. 3; qualquer coisa estranha cai em "CX"."""
    pref = (str(embalagem or "").split("/")[0] or "").strip().upper()
    return pref if (pref.isalpha() and 1 <= len(pref) <= 3) else "CX"


def _round(v, n=2):
    return round(v, n) if isinstance(v, (int, float)) else v


# cobertura em dias (regra OFICIAL da planilha: ROUNDUP(QTDISP/(GIROMESUNID/30));
# giro<=0 -> 9999 não calculável; estoque<=0 com giro -> 0). Faixas fixas (independem de
# parâmetro) — espelham GRAFICO COBERTURA ESTOQUE / resumo_cobertura.
_FAIXAS_COB_LIM = [("0-30", 30), ("31-60", 60), ("61-90", 90), ("91-120", 120), ("121+", 10**9)]


def cobertura_dias_oficial(qtdisp, giro_dia):
    if giro_dia <= 0:
        return 9999
    if qtdisp <= 0:
        return 0
    return math.ceil(qtdisp / giro_dia)


def cobertura_faixa_de(cob_dias):
    for nome, hi in _FAIXAS_COB_LIM:
        if cob_dias <= hi:
            return nome
    return "121+"


def estoque_por_filial(linhas, params, nomes=None, filiais_unidade=None, filiais_estoque=None,
                       consumo=None, consumo_12m=None, filiais_industria=None):
    """Disponível · giro · cobertura de UM produto em cada filial — bloco "Estoque por filial" do
    drawer 360° (pedido do comprador, 10/2026: "preciso saber se alguma filial tem o produto,
    pois na filial atacado está zerado, aí tenho que entrar filial por filial").

    `linhas`: PCEST do produto, uma por filial (`queries.q_estoque_filiais_produto`).
    `consumo`: {filial: {m1, m2, m3}} — produção nos 3 meses fechados do QTVENDMES.
    `consumo_12m`: {filial: qt} — produção de 12 meses (régua da matéria-prima).

    ⚠️ **As réguas são as do card, filial a filial** — numa unidade de uma filial só (A&M, AC)
    a linha tem de repetir o KPI:
      · disponível = gerencial − avaria − reserva, sem piso (negativo é erro de saldo e fica à vista);
      · giro = `_giro_mensal` com o consumo de produção somado; na filial INDUSTRIAL com consumo
        ele é substituído pelo consumo de 12m ÷ 12, como no `construir_produtos`;
      · cobertura = disponível ÷ giro diário, `None` sem giro ou sem estoque — o mesmo campo do
        card (`p["cobertura"]`), e o front formata os dois pela mesma função.
    O giro é sempre a média oficial: forecast/sazonal/item novo vêm do RCA, que não tem grão de
    filial de estoque.

    ⚠️ **Filial de faturamento não entra só por ter giro.** Na Multpel as filiais 7 e 8 faturam
    sem ter estoque e carregam QTVENDMES no PCEST (1.528 itens na 8, medido em 10/2026): sem esta
    regra o bloco listaria "Atacado 0 un · giro 30/mês" em quase todo item. Filial entra se tem
    saldo, ou se tem giro E é filial de estoque de alguma unidade (`filiais_estoque`). Filial com
    saldo entra mesmo fora de toda unidade — a 10 tinha 12 itens em 10/2026 e não aparece em
    nenhuma tela; é exatamente o que o comprador está procurando.
    """
    nomes = nomes or {}
    consumo = consumo or {}
    consumo_12m = consumo_12m or {}
    unidade = {cod_str(f) for f in (filiais_unidade or [])}
    de_estoque = {cod_str(f) for f in (filiais_estoque or [])}
    industria = {cod_str(f) for f in (filiais_industria or [])}
    base = (params or {}).get("giro_base", DEFAULTS["giro_base"])
    out = []
    for r in linhas or []:
        fil = cod_str(r.get("CODFILIAL"))
        if not fil:
            continue
        ger, bloq, res = _n(r.get("qtestger")), _n(r.get("qtbloq")), _n(r.get("qtreserv"))
        c12 = _n(consumo_12m.get(fil))
        if fil in industria and c12 > 0:
            giro = round(c12 / 12.0)
        else:
            giro = _giro_mensal(r, base, consumo.get(fil))
        if ger == 0 and not (giro > 0 and fil in de_estoque):
            continue
        disp = ger - bloq - res
        giro_dia = giro / 30.0
        cobertura = disp / giro_dia if giro_dia > 0 and disp > 0 else None
        out.append({
            "codfilial": fil, "nome": nomes.get(fil) or f"Filial {fil}",
            "na_unidade": fil in unidade,
            "disponivel": _round(disp), "gerencial": _round(ger),
            "avaria": _round(bloq), "reserva": _round(res),
            "giro_mes": _round(giro, 1),
            "cobertura": _round(cobertura, 1) if cobertura is not None else None,
        })
    out.sort(key=lambda x: (int(x["codfilial"]) if x["codfilial"].isdigit() else 10**9, x["codfilial"]))
    return out


def falta_na_filial_venda(produtos, origem_rows, gatilho=15, alvo=30):
    """Item que está acabando na filial que VENDE com saldo parado em outra filial da unidade —
    "Falta na Matriz" da aba Estoque zerado (João Victor, 08/12/2026: "os vendedores só conseguem
    vender pela filial 3, porém a logística recebe pela 3 e pela 5").

    O Atacado soma o estoque da 3 e da 5: item zerado na 3 com saldo na 5 não aparece como zerado
    em tela nenhuma — o vendedor não tem o que vender e o painel diz que tem.

    `produtos`: os da unidade (`construir_produtos`), já com `qtdisp`, `giro_dia` e `caixa`.
    `origem_rows`: PCEST das filiais de ORIGEM (sem a de venda), uma linha por produto × filial
    (`queries.q_estoque_origem`).

    Réguas (decididas com o João em 08/12/2026):
    · disponível na venda = disponível da UNIDADE − disponível das origens. Mesma conta do card
      (gerencial − avaria − reserva), por isso a subtração fecha sem consultar a filial de venda;
    · cobertura na venda = disponível na venda ÷ giro diário da UNIDADE. O giro do PCEST da 3 já
      inclui o que as filiais 7 e 8 faturam (medido em 08/12/2026: nos itens que a 7/8 venderam
      no mês, o QTVENDMES da 3 bate com a venda 3+7+8 e praticamente nunca com a da 3 sozinha)
      — que é a regra do João ("considerar a venda das três filiais");
    · entra com cobertura < `gatilho` (zerado incluso), giro > 0 e saldo POSITIVO na origem;
    · transferir = o que leva a filial de venda a `alvo` dias, em caixas fechadas, limitado ao
      saldo da origem. ⚠️ Pedido de compra em aberto NÃO abate: o João quer esvaziar o depósito
      primeiro (é o estoque mais antigo) — o pedido aparece ao lado, como informação.

    Muta os produtos (campos abaixo em TODOS, para o drawer e o export) e devolve quantos faltam.
    """
    origem = {}
    for r in origem_rows or []:
        cod = int(_n(r.get("CODPROD")))
        disp = _n(r.get("qtestger")) - _n(r.get("qtbloq")) - _n(r.get("qtreserv"))
        o = origem.setdefault(cod, {"liquido": 0.0, "transferivel": 0.0})
        o["liquido"] += disp                 # entra na subtração com sinal (fecha com o card)
        o["transferivel"] += max(0.0, disp)  # saldo negativo é erro de saldo, não se transfere
    n = 0
    for p in produtos:
        o = origem.get(p["codprod"]) or {"liquido": 0.0, "transferivel": 0.0}
        disp_venda = _n(p.get("qtdisp")) - o["liquido"]
        giro_dia = _n(p.get("giro_dia"))
        cob = (max(0.0, disp_venda) / giro_dia) if giro_dia > 0 else None
        p["disp_venda"] = _round(disp_venda)
        p["disp_origem"] = _round(o["transferivel"])
        p["cob_venda"] = _round(cob, 1) if cob is not None else None
        p["falta_venda"] = False
        p["transferir_un"] = p["transferir_cx"] = p["cob_venda_apos"] = None
        p["transferir_tudo"] = False
        if cob is None or cob >= gatilho or o["transferivel"] <= 0:
            continue
        precisa = alvo * giro_dia - max(0.0, disp_venda)
        if precisa <= 0:                     # gatilho > alvo mal configurado
            continue
        caixa = _n(p.get("caixa"))
        saldo = o["transferivel"]
        if caixa > 1 and saldo >= caixa:
            # caixa fechada; a sobra solta fica na origem
            cx = min(math.ceil(precisa / caixa), int(saldo // caixa))
            un = cx * caixa
        else:
            # sem fator de caixa, ou menos de uma caixa na origem: em unidades
            cx = None
            un = min(math.ceil(precisa), saldo)
        p["falta_venda"] = True
        p["transferir_un"] = _round(un)
        p["transferir_cx"] = cx
        p["transferir_tudo"] = un < precisa      # o depósito não basta para chegar ao alvo
        p["cob_venda_apos"] = _round((max(0.0, disp_venda) + un) / giro_dia, 1)
        n += 1
    return n


# Status/faixa de "produto novo": item que NUNCA vendeu e acabou de chegar. Vale nos dois eixos
# (`parado_faixa`, da aba Estoque parado, e `status_parado`, do Cockpit) — é o mesmo conceito, e
# duas grafias diferentes era como a Ruptura acabou com três implementações fora de sincronia.
PARADO_NOVO = "novo"

# Item que JÁ VENDEU um dia, parou, e acabou de receber mercadoria (08/2026, pedido do diretor:
# "não precisa mudar a regra toda, temos que mudar só os itens que chegaram recentemente e a
# última venda é maior que 60 dias").
#
# ⚠️ **É condição DIFERENTE do `novo`, e por isso tem chave própria.** O `novo` nunca vendeu — não
# teve chance. Este vendeu, parou, e alguém comprou de novo: é COMPRA QUESTIONÁVEL, não mercadoria
# à espera. Medido no BI real (27/08/2026, Atacado): 30 itens / R$ 51.214,10, e entre eles bandejas
# paradas há **2.893, 2.905 e 3.934 dias** (7,9 · 8,0 · 10,8 ANOS) que chegaram há 3 dias. Jogá-las
# no mesmo card chamado "Novos" faria a tela chamar de novo um item parado há uma década — por isso
# saem do parado juntas (é o que o diretor pediu) mas aparecem em cards SEPARADOS.
#
# ⚠️ Isto **afrouxa os dois placares sem ninguém mexer na operação**. Medido no BI real em dois
# dias seguidos, e a diferença entre eles é a lição:
#   27/08: 30 itens / R$ 51.214,10 · 121+ −32,0% · capital parado −24,9%
#   28/08: 20 itens / R$ 22.351,70 · 121+ −14,5% · capital parado −12,4%
# A queda pela metade em 24h não é instabilidade da régua: é o cód. 59289 (milho, R$ 24,4 mil,
# sozinho metade do recorte) que **VENDEU** 4 dias depois de chegar e saiu do parado pela porta
# normal. Ou seja, a caixa esvazia quando o problema se resolve — que é a propriedade que o piso
# de valor da watchlist "Em desaceleração" também persegue, e o oposto de uma lista top-N.
# Comparar antes×depois uma vez ao ligar, senão parece ganho de gestão.
PARADO_RECEM_CHEGADO = "recem_chegado"

# Piso de dias sem venda a partir do qual o item é dead stock. É a MESMA banda que o
# `status_parado_de` usa para "atencao" (manual da planilha: 60-90-120) e a que o `eh_parado`
# responde. Virou constante para o recorte novo não cravar um segundo 60 no código.
# ⚠️ NÃO confundir com `desacel_ate` (⚙ Parâmetros), que hoje também vale 60: aquele é editável e
# marca o FIM da watchlist; este é banda fixa do dead stock. Se um dia divergirem, é de propósito.
PARADO_DIAS_MIN = 60

# Os status que NÃO são capital parado. Conjunto (e não uma cadeia de `!=`) porque a lista já
# cresceu uma vez: quem acrescentar o terceiro só precisa mexer aqui.
_STATUS_FORA_DO_PARADO = frozenset({PARADO_NOVO, PARADO_RECEM_CHEGADO})


def _recem_chegado(dias_sem_venda, dias_sem_entrada, novo_dias):
    """True quando o item JÁ VENDEU, virou dead stock (≥ `PARADO_DIAS_MIN` dias sem venda) e
    recebeu mercadoria dentro da janela de `novo_dias`.

    ⚠️ A fronteira é **inclusiva** (`<= novo_dias`) e a do `novo` foi alinhada nela no mesmo
    commit. O pedido do diretor foi "chegaram até 20 dias", que em pt-BR inclui o 20 — e dois
    cards vizinhos com fronteiras diferentes (`<` num, `<=` no outro) é exatamente o defeito que
    já custou os R$ 26,79 do item de 60 dias exatos documentado logo abaixo."""
    return (dias_sem_venda is not None
            and dias_sem_venda >= PARADO_DIAS_MIN
            and dias_sem_entrada is not None
            and dias_sem_entrada <= novo_dias)


# Bandas FIXAS de dead stock (manual da planilha): ATENCAO 60-90, CRITICO 90-120, M.CRITICO 120+.
# ⚠️ Extraído do `construir_produtos` em 08/2026 para virar FONTE ÚNICA. Antes esta regra existia
# aqui (Cockpit, via `status_parado`) e o `parado_faixa_de` implementava a MESMA ideia com piso 15
# (aba Estoque parado e série da Evolução). Medido no BI real no mesmo dia: R$ 181.181,76 contra
# R$ 433.647,22 — e, somando só as faixas de 61 dias para cima, R$ 181.154,97. Os R$ 26,79 de
# resto eram o item com exatamente 60 dias (uma banda começa em 60, a outra em 61). Ou seja: as
# duas nunca foram conceitos diferentes, eram a mesma conta concordando por sorte.
def status_parado_de(dias_sem_venda, qtdisp, dias_sem_entrada=None, novo_dias=15):
    """Status de dead stock do item — `None` quando não é capital parado.

    ⚠️ Quem NUNCA vendeu conta os dias a partir da ENTRADA (mesma régua do `parado_faixa_de`);
    quem chegou dentro de `novo_dias` é `novo` e fica fora do capital parado.

    ⚠️ Quem JÁ VENDEU, parou há ≥ `PARADO_DIAS_MIN` e acabou de receber mercadoria é
    `recem_chegado` — também fora do capital parado, mas em caixa própria (ver
    `PARADO_RECEM_CHEGADO`). São os DOIS eixos: mexer só neste e esquecer o `parado_faixa_de`
    é a armadilha da Ruptura, que passou meses com três implementações fora de sincronia."""
    d = dias_sem_venda
    if d is None and dias_sem_entrada is not None:
        d = dias_sem_entrada
    if (qtdisp or 0) <= 0:
        return None
    if dias_sem_venda is None and dias_sem_entrada is not None and dias_sem_entrada <= novo_dias:
        return PARADO_NOVO           # chegou agora e ainda não teve chance de vender
    if _recem_chegado(dias_sem_venda, dias_sem_entrada, novo_dias):
        return PARADO_RECEM_CHEGADO  # vendeu, parou, e chegou mercadoria nova
    if d is None:
        return "muito_critico"       # nunca vendeu e sem data de entrada → pior caso
    if d >= 120:
        return "muito_critico"
    if d >= 90:
        return "critico"
    if d >= 60:
        return "atencao"
    return None


def eh_parado(p):
    """True quando o item conta como CAPITAL PARADO de verdade.

    FONTE ÚNICA da pergunta "isto está parado?" — a resposta é lida em 4 lugares (KPI de capital
    parado e alerta do Cockpit, "maiores ofensores", coluna de valor parado da aba Fornecedores).
    `status_parado` deixou de ser booleano quando ganhou o `novo`: quem testar só a verdade do
    campo volta a somar produto recém-chegado como dead stock.

    ⚠️ Hoje são DOIS os valores que não são capital parado (`novo` e `recem_chegado`) — por isso
    a checagem é de PERTENCIMENTO, não uma comparação a mais. Valor novo entra no conjunto e mais
    nada; um `!=` encadeado é como se esquece o terceiro."""
    st = p.get("status_parado")
    return bool(st) and st not in _STATUS_FORA_DO_PARADO


def em_desaceleracao(p, params=None):
    """True quando o item entra na watchlist **Em desaceleração** — o aviso ANTES do dead stock.

    FONTE ÚNICA da pergunta "isto está desacelerando?" (espelhada em `emDesaceleracao` no JS).

    Três condições, e cada uma existe por um motivo medido no BI real:
    1. **parou de vender há [`desacel_de`, `desacel_ate`) dias** — o sinal;
    2. **cobertura > `desacel_cob`** — sem isto a lista vira "todo item de curva C do mês". Os 72
       itens da janela com cobertura ≤ 45d somavam R$ 9.773: item C com pouco estoque que não
       vendeu esse mês não é problema, é o ciclo dele;
    3. **valor ≥ `desacel_valor_min`** — corta a poeira (41% das linhas, 6,8% do dinheiro).

    ⚠️ **NUNCA pode intersectar o capital parado.** O `eh_parado` na primeira linha é o que garante
    isso *independentemente dos parâmetros*: se alguém subir `desacel_ate` acima do piso do parado
    (60), o item não é contado duas vezes — ele já é dead stock e sai daqui. Sem essa guarda, o
    "Capital parado + Em desaceleração" que a tela mostra lado a lado poderia somar mais que o
    estoque, que é o modo de falha clássico de duas medidas com universos que se tocam.

    ⚠️ **Item com giro 0 e venda recente ENTRA** de propósito. `_giro_mensal` arredonda para
    inteiro, então quem vendeu 1 unidade em 3 meses tem giro 0 e cobertura 9999 — e um item que
    vendeu há 30 dias e cuja média trimestral zerou é exatamente o que a aba quer pegar cedo.
    São 14 itens hoje. Eles também aparecem no "sem giro" do Cockpit; essa sobreposição é entre
    duas LENTES e é aceita — a que não pode existir é com o capital parado, tratada acima."""
    if eh_parado(p):
        return False
    pr = params or DEFAULTS
    d = p.get("dias_sem_venda")
    if d is None or not (pr["desacel_de"] <= d < pr["desacel_ate"]):
        return False
    if (p.get("qtdisp") or 0) <= 0:
        return False
    cob = p.get("cobertura_dias")
    if cob is None or cob <= pr["desacel_cob"]:
        return False
    return (p.get("valor") or 0) >= pr["desacel_valor_min"]


def resumo_desaceleracao(produtos, params=None):
    """{qt, valor, itens} da watchlist — `itens` já ordenados por valor (maior ofensor primeiro).

    A ordenação vive AQUI e não na tela porque o export lê deste mesmo lugar: a lista que o
    comprador vê no Cockpit tem de ser a mesma que sai no Excel, na mesma ordem."""
    itens = sorted((p for p in produtos if em_desaceleracao(p, params)),
                   key=lambda x: -(x.get("valor") or 0))
    return {"qt": len(itens), "valor": _round(sum(p.get("valor") or 0 for p in itens)),
            "itens": itens}


# faixa de "dias parado" p/ o relatório de Estoque Parado — indicador.
# Partição inteira ≥ início (sem gap/overlap); <15 dias ou sem estoque = fora do parado (None).
def parado_faixa_de(dias_sem_venda, qtdisp, dias_sem_entrada=None, novo_dias=15):
    """⚠️ **Quem nunca vendeu conta os dias a partir da ENTRADA, não do infinito.**

    Até 08/2026 `dias_sem_venda is None` virava 10**9 e caía direto em "121+" — mesmo que a
    mercadoria tivesse chegado ontem. Reclamação do diretor: "os produtos novos estão caindo
    como itens parados, sem venda". Medido no BI real: dos 272 itens em 121+, **41 nunca
    venderam**, e só 23 desses tinham entrada de fato antiga; os outros 18 estavam rotulados
    "parado 121+ dias" com chegada de 3 a 90 dias — o rótulo era simplesmente falso.

    Agora: nunca vendeu + entrada dentro de `novo_dias` → **`novo`** (10 itens, R$ 10,3k);
    nunca vendeu + entrada mais velha → a faixa VERDADEIRA da chegada (mais 8 itens saem do
    121+). Total da aba intacto: 927 itens / R$ 447.784,24 nos dois lados — a invariante
    "as faixas somam o total" continua valendo.

    ⚠️ **NÃO basta "chegou há menos de 15 dias"** (foi a leitura literal do pedido). Ela pega
    85 itens, e 75 já venderam antes — é reposição de item normal, não produto novo. Pior: o
    cód. 57071 (última venda há **1.249 dias**, chegado há 9, R$ 2.607) sairia do 121+ para um
    card chamado "Produtos novos", escondendo exatamente a compra que precisa aparecer. É por
    isso que a regra exige NUNCA TER VENDIDO, e não só a entrada recente.

    ⚠️ Sem data de entrada o item continua em "121+" (comportamento de antes). São 0 casos hoje,
    mas é o lado conservador: na dúvida ele aparece como parado, não some atrás de "novo".

    ⚠️ Isto **afrouxa o 121+ sem ninguém mexer na operação** (R$ 116.744 → R$ 102.680).
    Comparar antes×depois uma vez, senão parece ganho de gestão.

    ⚠️ **`recem_chegado` é a exceção IRMÃ, para quem JÁ vendeu** (08/2026). A regra acima exige
    NUNCA ter vendido, e foi por isso que o cód. 59289 (milho, última venda há 317 dias, 1.632 un
    recebidas há 3 dias, R$ 24.438,68) continuava em "121+" — corretamente, pela régua de venda, e
    incomodamente, porque o dinheiro tem 3 dias de casa. Capital parado é valor × TEMPO, e ali a
    tela multiplicava dinheiro novo por ociosidade velha. Agora ele sai do 121+ pela porta certa,
    com nome próprio, em vez de a régua inteira passar a contar pela entrada — o que moveria
    **146 itens / R$ 172.176,33** e levaria junto item saudável (o 51312 gira 376/mês, tem 51 dias
    de cobertura e só ficou 22 dias sem vender).
    """
    if qtdisp <= 0:
        return None
    if dias_sem_venda is None:
        if dias_sem_entrada is None:
            return "121+"
        if dias_sem_entrada <= novo_dias:
            return PARADO_NOVO
        d = dias_sem_entrada
    else:
        if _recem_chegado(dias_sem_venda, dias_sem_entrada, novo_dias):
            return PARADO_RECEM_CHEGADO
        d = dias_sem_venda
    if d < 15:
        return None
    if d <= 30:
        return "15-30"
    if d <= 60:
        return "31-60"
    if d <= 90:
        return "61-90"
    if d <= 120:
        return "91-120"
    return "121+"


# ───────────────────────── pedido de compra real (Winthor) ─────────────────────────
def montar_ja_pedida(cab_rows, item_rows, hoje=None, dias=180):
    """Pedido de compra REAL em ABERTO por produto, a partir do Winthor (PCPEDIDO×PCITEM).
    Ativo = emitido nos últimos `dias` (DTEMISSAO) — regra v3 da planilha (validada).
    Aberto = max(0, QTPEDIDA − QTENTREGUE): o gerencial já reflete o recebido, então só o
    aberto entra na projeção (não duplica estoque). Retorna {cod: qt_aberta}."""
    hoje = hoje or date.today()
    corte = hoje - timedelta(days=int(dias))
    ativos = {int(_n(r.get("NUMPED"))) for r in cab_rows
              if (_parse_dt(r.get("DTEMISSAO")) or date.min) >= corte}
    out = {}
    for r in item_rows:
        if int(_n(r.get("NUMPED"))) not in ativos:
            continue
        aberto = _n(r.get("qtped")) - _n(r.get("qtentregue"))
        if aberto <= 0:
            continue
        cod = int(_n(r.get("CODPROD")))
        out[cod] = out.get(cod, 0.0) + aberto
    return out


def previsao_entrega(cab_row, forn, lead_padrao=10):
    """(data, estimada) da chegada de UM pedido.

    A `DTPREVENT` só vale quando é promessa de verdade: **mais de 1 dia após a emissão**. Nesta
    base o Winthor a preenche sozinho com emissão+1 (validado 07/2026, ver `leadtime_*`), e esse
    "chega amanhã" ia parar no relatório do time de vendas e dali para o cliente. Sem promessa,
    a data é emissão + prazo do fornecedor (`PRAZOENTREGA`, ou o padrão) e sai marcada `estimada`.

    ⚠️ É mais rígida que o híbrido do `orcamento_winthor` (> emissão), que segue aceitando o
    emissão+1 — mexer lá muda os cards de prazo do Orçamento e ficou fora deste pedido."""
    dtem = _parse_dt(cab_row.get("DTEMISSAO"))
    dtprev = _parse_dt(cab_row.get("DTPREVENT"))
    if dtprev and dtem and (dtprev - dtem).days > 1:
        return dtprev, False
    if dtem:
        lead = _n((forn or {}).get("PRAZOENTREGA"))
        return dtem + timedelta(days=int(lead) if lead > 0 else int(lead_padrao)), True
    return None, None


def chegadas_por_produto(cab_rows, item_rows, forn_map, hoje=None, dias=180, lead_padrao=10):
    """{cod: {previsao_entrega, previsao_estimada, previsao_atraso, pedidos_abertos}} — quando
    chega o que já foi comprado (pedido do João, 30/10/2026: o time de vendas pergunta no grupo
    pelos itens zerados que já foram comprados).

    Mesmo universo do `montar_ja_pedida` (emitido nos últimos `dias`, item com QTPEDIDA −
    QTENTREGUE > 0): todo produto com "Já ped." ganha previsão e nenhum outro. A previsão do
    produto é a do pedido que chega PRIMEIRO; se ela já passou, `previsao_atraso` diz há quantos
    dias, porque uma data vencida no relatório só devolve a pergunta ao grupo."""
    hoje = hoje or date.today()
    corte = hoje - timedelta(days=int(dias))
    ativos = {int(_n(r.get("NUMPED"))): r for r in cab_rows
              if (_parse_dt(r.get("DTEMISSAO")) or date.min) >= corte}
    out = {}
    for it in item_rows:
        r = ativos.get(int(_n(it.get("NUMPED"))))
        if r is None or _n(it.get("qtped")) - _n(it.get("qtentregue")) <= 0:
            continue
        cod = int(_n(it.get("CODPROD")))
        dt, estimada = previsao_entrega(r, (forn_map or {}).get(int(_n(r.get("CODFORNEC")))), lead_padrao)
        d = out.setdefault(cod, {"previsao_entrega": None, "previsao_estimada": None,
                                 "previsao_atraso": None, "pedidos_abertos": 0})
        d["pedidos_abertos"] += 1
        if dt and (d["previsao_entrega"] is None or dt.isoformat() < d["previsao_entrega"]):
            d["previsao_entrega"] = dt.isoformat()
            d["previsao_estimada"] = estimada
            d["previsao_atraso"] = (hoje - dt).days if dt < hoje else None
    return out


# ───────────────────────── tributação prevista do pedido ─────────────────────────
# O Orçamento mede o realizado por PCPEDIDO[VLTOTAL], que é a NF CHEIA (mercadoria + IPI + ST) —
# validado no pedido 565684: VLTOTAL 44.982,01 = 39.536,28 de mercadoria + 5.445,73 de IPI.
# A sugestão de compra saía só em mercadoria, então o comprador planejava numa régua e consumia
# a meta em outra (7,1% no agregado de 120d; 13,8% num fornecedor com IPI cheio).
#
# FONTE PRIMÁRIA = a TRIBUTAÇÃO DE ENTRADA do próprio ERP (rotina 212), publicada no dataset
# como `TRIB_ENTRADA` (PCTRIBENTPROD × PCTRIBFIGURA): produto × filial × UF de origem × tipo de
# fornecedor → figura → PERIPI/PERCST. Medida em pedidos reais: **acerta 100%** das linhas em
# que a figura existe (54% dos itens). É a única fonte determinística — e, por ser cadastro
# fiscal, muda ANTES do histórico, que é justamente onde toda previsão por histórico falha.
#
# ⚠️ NÃO troque a ordem da cascata sem medir. O que já foi testado e REPROVADO como primária:
#   · `PCPRODUT[PERCIPI]` cru — é o IPI de VENDA (rotina 271), não o de compra. Erra as viradas.
#   · histórico de `PCITEM[PERIPI]` — é o passado; em 21/07/2026 o redutor de 35% do IPI caiu
#     (9,75 = 15 × 0,65) e o histórico continuou prevendo a alíquota velha por semanas.
#   · `PCEST[PERCIPIULTENT]`, pedido anterior, NCM, figura sem o cadastro — todos abaixo.
# O cadastro entra só nos dois papéis em que é bom: dizer quem é ISENTO (alíquota 0, acerto
# 97%) e cobrir o item sem figura. Regra completa e números em `docs/estoque/planilha_v3.md`.
def montar_tributacao(cab_rows, item_rows, hoje=None, dias=180):
    """Alíquotas EFETIVAS de IPI/ST praticadas, extraídas do pedido de compra REAL
    (PCPEDIDO×PCITEM — os mesmos dados que o já-pedido já carrega, sem query nova).

    `VLIPI`/`VLST` do PCITEM são UNITÁRIOS (validado: Σ QTPEDIDA×VLIPI = 5.445,73 = o IPI do
    relatório 211 do pedido 565684). Como `PCITEM[PTABELA]` vem vazio nesta base, o preço
    unitário é derivado de `VLIPI ÷ (PERIPI/100)` — e com ele sai o **ST efetivo sobre a
    mercadoria** (`VLST ÷ preço`), que é o que a sugestão precisa: evita reconstruir MVA/base
    reduzida/crédito de ICMS. Medido no fornecedor 113: VLST/preço = 20,71% constante em todas
    as linhas, contra PERCST=20,05% (a diferença é a majoração da base, que o fator já embute).

    Retorna {"par": {(codfornec, codprod): {ipi, st, fonte}}, "forn": {codfornec: {ipi, st}}},
    com as alíquotas em % (15.0 = 15%). Alíquota do par = MODA das ocorrências na janela."""
    hoje = hoje or date.today()
    corte = hoje - timedelta(days=int(dias))
    # NUMPED é sequencial → serve de desempate "mais recente" sem depender da data do item
    forn_de, emissao_de = {}, {}
    for r in cab_rows:
        dt = _parse_dt(r.get("DTEMISSAO")) or date.min
        if dt < corte:
            continue
        n = int(_n(r.get("NUMPED")))
        forn_de[n] = int(_n(r.get("CODFORNEC")))
        emissao_de[n] = dt

    par, forn_acc = {}, {}
    for r in item_rows:
        n = int(_n(r.get("NUMPED")))
        if n not in forn_de:
            continue
        ipi = _n(r.get("periipi"))
        st_perc = _n(r.get("percst"))
        vlipi, vlst = _n(r.get("vlipi")), _n(r.get("vlst"))
        # ST efetivo sobre a mercadoria: só dá pra derivar o preço quando a linha tem IPI.
        # Sem isso, cai no PERCST cru (aproximação — subestima um pouco, não inventa imposto).
        if vlst > 0 and ipi > 0 and vlipi > 0:
            st = vlst / (vlipi / (ipi / 100.0)) * 100.0
        elif vlst > 0:
            st = st_perc
        else:
            st = 0.0
        cod = int(_n(r.get("CODPROD")))
        f = forn_de[n]
        par.setdefault((f, cod), {"ipi": [], "st": []})
        par[(f, cod)]["ipi"].append(ipi)
        par[(f, cod)]["st"].append(st)
        a = forn_acc.setdefault(f, {"ipi": [], "st": []})
        a["ipi"].append(ipi)
        a["st"].append(st)

    # MODA das ocorrências do par, não a do último pedido: medindo 1.487 linhas fora da amostra,
    # a moda acerta 86,4% contra 85,7% do "último vence" e é mais estável — a alíquota do MESMO
    # produto oscila (a GALVANOTEK alterna 9,75% e 15% no cód. 42334 entre pedidos da mesma
    # semana), então o último pedido pode ser o atípico.
    par = {k: {"ipi": _moda(a["ipi"]), "st": _moda(a["st"]), "fonte": "pedido_real"}
           for k, a in par.items()}
    # perfil do fornecedor = MODA das linhas (não a média): o fornecedor que nunca cobra IPI
    # tem de projetar 0 mesmo tendo um item atípico, e o que cobra sempre tem de projetar a
    # alíquota cheia mesmo com uma linha isenta no meio.
    forn = {}
    for f, a in forn_acc.items():
        forn[f] = {"ipi": _moda(a["ipi"]), "st": _moda(a["st"]), "n": len(a["ipi"])}
    return {"par": par, "forn": forn}


def _moda(vals):
    """Valor mais frequente (arredondado a 2 casas); 0.0 se vazio. Empate → o maior."""
    if not vals:
        return 0.0
    cont = {}
    for v in vals:
        k = round(float(v or 0), 2)
        cont[k] = cont.get(k, 0) + 1
    return max(cont.items(), key=lambda kv: (kv[1], kv[0]))[0]


def montar_trib_entrada(rows):
    """Indexa a `TRIB_ENTRADA` (tributação de entrada do ERP) por
    (codprod, codfilial, uforigem, tipofornec) → {ipi, st}.

    A tabela vem do dataset já com o join PCTRIBENTPROD × PCTRIBFIGURA resolvido e filtrada
    nas filiais do estoque. Chave completa importa: o MESMO produto tem figuras diferentes por
    UF de origem (cód. 42313 vindo de SP → figura 91 = 15%; vindo de SC → figura 33 = 0%)."""
    out = {}
    for r in (rows or []):
        cod = int(_n(r.get("CODPROD")))
        chave = (cod, str(r.get("CODFILIAL") or "").strip(),
                 str(r.get("UFORIGEM") or "").strip().upper(),
                 str(r.get("TIPOFORNEC") or "").strip().upper())
        out[chave] = {"ipi": _round(_n(r.get("PERIPI")), 2), "st": _round(_n(r.get("PERCST")), 2)}
    return out


def tributacao_de(trib_map, codfornec, codprod, percipi_cadastro=None,
                  trib_entrada=None, uf_fornec=None, tipo_fornec="I", filiais=None):
    """(ipi%, st%, fonte) para um item que ainda NÃO foi pedido.

    Cascata — a ordem foi medida em pedidos reais, não escolhida por intuição:
      1. cadastro = 0            → **isento**  (acerto 97%; o cadastro é confiável p/ dizer quem
                                   NÃO tem IPI, mesmo não servindo p/ dizer a alíquota)
      2. TRIB_ENTRADA (figura)   → alíquota do ERP (acerto **100%** onde existe)
      3. cadastro                → item sem figura para aquela UF (acerto baixo — vira estimativa)
      4. histórico do par        → sem cadastro
      5. zero                    → nunca inventa imposto

    A `fonte` viaja até a tela: os degraus 3 e 4 saem marcados como estimativa, com o percentual
    editável no pedido, porque é neles que mora todo o erro residual."""
    cad = _n(percipi_cadastro) if percipi_cadastro is not None else None
    # 1) isento no cadastro manda em tudo
    if cad is not None and cad == 0:
        return (0.0, 0.0, "isento_cadastro")
    # 2) tributação de entrada do ERP (a única fonte determinística)
    if trib_entrada and uf_fornec:
        cod = int(_n(codprod))
        uf = str(uf_fornec).strip().upper()
        tipo = str(tipo_fornec or "I").strip().upper()
        for fil in (filiais or FILIAIS_TRIB_PADRAO):
            hit = trib_entrada.get((cod, str(fil), uf, tipo))
            if hit and hit["ipi"] > 0:
                return (hit["ipi"], hit["st"], "trib_entrada")
    # 3) cadastro (sem figura para esta origem)
    if cad:
        return (cad, 0.0, "cadastro")
    # 4) histórico do pedido real
    f, c = int(_n(codfornec)), int(_n(codprod))
    hit = ((trib_map or {}).get("par") or {}).get((f, c))
    if hit:
        return (hit["ipi"], hit["st"], "pedido_real")
    pf = ((trib_map or {}).get("forn") or {}).get(f)
    if pf:
        return (pf["ipi"], pf["st"], "perfil_fornecedor")
    return (0.0, 0.0, "sem_dado")


# filiais do estoque, na ordem de preferência da busca da figura (o snapshot é agregado por
# produto, então a figura é procurada na 1ª filial que tiver regra cadastrada)
FILIAIS_TRIB_PADRAO = ("3", "5")

# fontes em que o número é CONFIÁVEL (o resto vira "estimativa" na tela e no PDF)
TRIB_FONTES_FIRMES = ("isento_cadastro", "trib_entrada")


# ───────────────────────── produtos ─────────────────────────
def construir_produtos(snapshot, end_map, prod_map, forn_map, comprador_map, venda_map, params,
                       hoje=None, venda_mensal_map=None, ja_pedida_map=None, embalagem_map=None,
                       preco_venda_map=None, venda_ant_map=None, venda_mensal_rs_map=None,
                       tributacao_map=None, trib_entrada_map=None, bloqueio_map=None,
                       consumo_map=None, giro_industria_map=None, ultima_venda=None):
    """snapshot: linhas do PCEST; end_map: {cod: qt_end}; prod_map/forn_map: cadastro;
    comprador_map: {matricula: nome}; venda_map: {cod:{venda,custo,qtd}} líquido do RCA.
    venda_mensal_map: {cod:{AnoMes:qtd}} p/ forecast (opcional; só quando forecast ligado).
    ja_pedida_map: {cod: qt} pedido de compra REAL em ABERTO (Winthor, qtped−entregue, 180d).
    embalagem_map: {cod: {qtunit, volume, ...}} caixa/cubagem do PCEMBALAGEM.
    tributacao_map: saída de `montar_tributacao` — histórico de IPI/ST (fallback da cascata).
    trib_entrada_map: saída de `montar_trib_entrada` — tributação de entrada do ERP (primária).
    bloqueio_map: {cod: [{qtbloq, dtultent, qtultent}]} — posição de bloqueio POR FILIAL, para
      separar pré-entrada de avaria sem o falso positivo da agregação (ver `qt_em_transicao`).
      Opcional: sem ele, a pré-entrada cai no cálculo agregado antigo.
    consumo_map: {cod: {m1, m2, m3}} — consumo de PRODUÇÃO (rotina 1122) nos mesmos 3 meses
      fechados do QTVENDMES1..3. É demanda que não passa por venda; sem ele o giro dos itens de
      kit sai subestimado (ver `_giro_mensal`). Opcional: ausente = comportamento anterior.
    giro_industria_map: {cod: giro MENSAL} da matéria-prima — demanda que vem 100% do consumo de
      produção, nunca de venda (bobina não vende, se transforma). Quando o item está aqui, este
      giro SUBSTITUI o de venda em vez de somar: somar seria contar a mesma demanda duas vezes
      se um dia o item passasse a ter venda também. Janela de 12 meses (ver `routes._industria`).
    ultima_venda: {"por_cod": {cod: date}, "desde": date} — última venda REAL (CODOPER='S') do RCA
      e o início do histórico. Troca o `DTULTSAIDA` (qualquer saída) em "dias sem venda" — ver
      `data_ultima_venda`. ⚠️ Item que se move por CONSUMO de produção (matéria-prima ou consumo
      1122 nos 3 meses) segue no `DTULTSAIDA`: bobina da fábrica não vende, e pela régua de venda
      viraria parada. `None` (RCA fora) = comportamento anterior.
    Mantém só produtos do cadastro (revenda/não-FL, + a matéria-prima quando a unidade produz)."""
    hoje = hoje or date.today()
    base = params["base_estoque"]
    forecast_on = bool(params.get("forecast"))
    sazonal_on = bool(params.get("forecast_sazonal")) and forecast_on
    fc_meses = int(params.get("forecast_meses", 6))
    arred_cx = bool(params.get("arredonda_cx"))
    out = []
    for r in snapshot:
        cod = int(_n(r.get("CODPROD")))
        cad = prod_map.get(cod)
        if cad is None:
            continue  # fora do universo (não-revenda / FL)

        qtestger   = _n(r.get("qtestger"))
        qtreserv   = _n(r.get("qtreserv"))
        qtbloq     = _n(r.get("qtbloq"))
        qtpend     = _n(r.get("qtpend"))
        qttransito = _n(r.get("qttransito"))
        custofin   = _n(r.get("custofin"))
        qt_end     = _n(end_map.get(cod))

        # QTDISP conforme a base escolhida
        # gerencial = DISPONÍVEL = QTESTGER − avaria (QTBLOQUEADA) − reserva (QTRESERV): itens em
        # avaria ou reservados não estão disponíveis p/ venda (decisão do diretor 2026-07;
        # substitui o "QTESTGER cru" anterior). Ex.: item 44094 = 86 − 81 − 5 = 0.
        # endereco = estoque WMS endereçado (usado só na validade/FEFO).
        if base == "endereco":
            qtdisp = qt_end
        else:  # gerencial (default v3) — desconta avaria e reserva
            qtdisp = qtestger - qtbloq - qtreserv
        # valor financeiro com piso em zero: estoque negativo é erro de saldo, não vale R$ negativo
        # (alinha o total ao BASE PRODUTOS; mantém qtdisp negativo visível na tela)
        valor = max(0.0, qtdisp) * custofin

        # pedido de compra REAL em aberto (Winthor) — já descontado o que foi entregue
        qtd_ja_pedida = _n((ja_pedida_map or {}).get(cod))
        # caixa: QTUNIT do PCEMBALAGEM (oficial v3), fallback QTUNITCX do cadastro
        emb = (embalagem_map or {}).get(cod) or {}
        qtunit_emb = _n(emb.get("qtunit"))

        # ⚠️ Matéria-prima tem giro PRÓPRIO (consumo de 12m) e ele SUBSTITUI o de venda — não
        # soma. Item de indústria não vende; se um dia vender, somar contaria a demanda 2x.
        giro_ind = (giro_industria_map or {}).get(cod)
        if giro_ind is not None:
            giro_media3 = round(giro_ind)
        else:
            giro_media3 = _giro_mensal(r, params["giro_base"], (consumo_map or {}).get(cod))
        serie_am = (venda_mensal_map or {}).get(cod)
        giro_forecast = previsao_giro_mensal(serie_am, fc_meses, hoje) if forecast_on else None
        saz = fatores_sazonais(serie_am, hoje) if sazonal_on else None
        nivel_base_dia = None
        if saz is not None:
            giro_mes, giro_fonte = previsao_giro_sazonal(saz, hoje.month), "sazonal"
            nivel_base_dia = saz["media_mensal"] / 30.0
        elif forecast_on and giro_forecast is not None:
            giro_mes, giro_fonte = giro_forecast, "forecast"
        else:
            giro_mes, giro_fonte = giro_media3, "media3"
        # fallback ITEM NOVO: giro média-3m deu 0 (3 meses fechados ainda zerados p/ item novo)
        # mas há venda real recente no RCA → deriva o giro dos meses desde o lançamento. Só no
        # caminho oficial (media3); forecast/sazonal já tratam item novo pela própria série RCA.
        if giro_fonte == "media3" and giro_mes <= 0:
            gnovo = giro_novo_item(serie_am, hoje)
            if gnovo and gnovo > 0:
                giro_mes, giro_fonte = gnovo, "novo_item"
            else:
                # ainda 0: item que só vendeu no mês corrente → usa a venda crua do mês (sócio 07/2026)
                gmes = giro_mes_corrente(serie_am, hoje)
                if gmes and gmes > 0:
                    giro_mes, giro_fonte = gmes, "mes_corrente"
        giro_dia = giro_mes / 30.0
        serie = [_n(r.get("giro_m1")), _n(r.get("giro_m2")), _n(r.get("giro_m3"))]
        # série mensal (12 meses, ordem cronológica) p/ sparkline e gráfico do 360°.
        # INCLUI o mês corrente (_meses_ate) — o diretor precisa ver a venda do mês em
        # andamento; a tela marca a última barra como parcial p/ não parecer queda.
        serie_meses = _meses_ate(hoje, 12)
        serie_mensal = ([_round(_n(serie_am.get(am))) for am in serie_meses]
                        if serie_am else None)
        # mesma janela em R$ — alimenta SÓ o gráfico "venda 12m" do 360°. Mapa separado de
        # propósito: o de quantidade continua intocado alimentando giro/forecast/item novo.
        serie_am_rs = (venda_mensal_rs_map or {}).get(cod)
        serie_mensal_rs = ([_round(_n(serie_am_rs.get(am)), 2) for am in serie_meses]
                           if serie_am_rs else None)

        cobertura = (qtdisp / giro_dia) if giro_dia > 0 and qtdisp > 0 else None
        # cobertura em dias inteiros + faixa (regra oficial da planilha; faixa fixa)
        cobertura_dias = cobertura_dias_oficial(qtdisp, giro_dia)
        cobertura_faixa = cobertura_faixa_de(cobertura_dias)
        # excesso real só quando a cobertura é CALCULÁVEL e alta (separa de "sem giro" no 121+)
        excesso_real = giro_dia > 0 and cobertura_dias > 120

        dt_saida = _parse_dt(r.get("dtultsaida"))
        _move_por_consumo = giro_ind is not None or any(
            _n(v) > 0 for v in (((consumo_map or {}).get(cod)) or {}).values())
        if ultima_venda is not None and not _move_por_consumo:
            dt_saida = data_ultima_venda(dt_saida, (ultima_venda.get("por_cod") or {}).get(cod),
                                         ultima_venda.get("desde"))
        dias_sem_venda = (hoje - dt_saida).days if dt_saida else None
        # última ENTRADA (PCEST[DTULTENT]) — pedido do diretor 07/2026: sem ela dá pra ver que o
        # item não sai, mas não dá pra saber se é estoque velho parado ou compra recente errada.
        # Já vinha na query do snapshot (as duas fontes); só não era repassada.
        dt_entrada = _parse_dt(r.get("dtultent"))
        dias_sem_entrada = (hoje - dt_entrada).days if dt_entrada else None

        # fornecedor / comprador
        fornec_cod = cad.get("CODFORNEC")
        forn = forn_map.get(int(_n(fornec_cod))) if fornec_cod not in (None, "") else None
        codcomprador = int(_n((forn or {}).get("CODCOMPRADOR"))) if forn and (forn.get("CODCOMPRADOR") not in (None, "")) else None
        comprador = comprador_map.get(codcomprador) if codcomprador is not None else None

        # lead time do abastecimento = parâmetro da tela (o comprador controla manual;
        # decisão 07/2026). Antes priorizava o PRAZOENTREGA do fornecedor, mas mexer no
        # slider não afetava quem já tinha prazo cadastrado (~95% dos itens) e parecia
        # "não funcionar" — agora o slider vale p/ todos. (A previsão de ENTREGA do
        # orçamento segue usando o prazo real do fornecedor; é outra finalidade.)
        lead = params["lead_time"]
        est_seg = giro_dia * params["dias_seguranca"]
        rop = giro_dia * lead + est_seg
        # alvo medido NO MOMENTO DA ENTREGA: soma o consumo do lead time. O pedido só
        # chega em `lead` dias e o estoque continua caindo até lá — sem isso a compra
        # assume "entrega hoje" e sub-dimensiona (verificado pelo diretor 07/2026).
        # Ex.: lead 10 + cobertura 45 = alvo de 55 dias de giro.
        est_alvo = giro_dia * (lead + params["cobertura_total"])
        # posição efetiva = disponível + pedido de compra REAL em aberto (Winthor).
        # Como o gerencial já reflete o que foi recebido, o "já pedido" é só o ABERTO
        # (qtped−entregue) — evita comprar de novo o que já está pedido e não duplica estoque.
        # + o que está EM TRANSIÇÃO (pré-entrada: chegou, aguarda liberação). Entra aqui e NÃO no
        # `qtdisp` de propósito: a mercadoria ainda não pode ser vendida, então continua contando
        # como ruptura e fora do valor de estoque — mas não se compra de novo o que já chegou.
        qt_transicao = qt_em_transicao(r.get("qtbloq"), r.get("dtultent"), hoje=hoje,
                                       linhas=(bloqueio_map or {}).get(cod))
        estoque_projetado = qtdisp + qtd_ja_pedida + qt_transicao
        cobertura_proj = (estoque_projetado / giro_dia) if giro_dia > 0 and estoque_projetado > 0 else None
        sugestao = max(0.0, est_alvo - estoque_projetado)

        # prioridade de abastecimento sobre o ESTOQUE PROJETADO (metodologia v3)
        lead_un = giro_dia * lead
        seg_un = giro_dia * params["dias_seguranca"]
        if giro_dia <= 0:
            status_abast = "sem_giro" if qtdisp > 0 else "ok"
        elif estoque_projetado <= lead_un:
            status_abast = "urgente"
        elif estoque_projetado <= lead_un + seg_un:
            status_abast = "alta"
        elif estoque_projetado < est_alvo:
            status_abast = "atencao"
        elif cobertura_proj is not None and cobertura_proj > params["excesso_cob"]:
            status_abast = "excesso"
        else:
            status_abast = "ok"

        # cobertura crítica / atenção de abastecimento — bandas FIXAS (manual: cobertura até 30
        # dias = atenção, dividida em 0-15 urgente / 16-30). Não depende de parâmetro de compra.
        estoque_zero = qtdisp <= 0
        if giro_dia <= 0:
            status_ruptura = None
        else:
            cob_eff = cobertura if (cobertura is not None) else 0.0
            if cob_eff <= 15:
                status_ruptura = "0-15"
            elif cob_eff <= 30:
                status_ruptura = "16-30"
            else:
                status_ruptura = None

        # estoque parado / dead stock — bandas FIXAS por dias sem venda (manual da planilha:
        # ATENCAO 60-90, CRITICO 90-120, MUITO CRITICO 120+). Independe de parâmetro — o campo
        # "parado_atencao" vira só filtro de exibição (mín. dias) na tela/export, não desloca faixa.
        # ⚠️ Mesma régua do `parado_faixa_de`: quem NUNCA vendeu conta os dias a partir da
        # ENTRADA. Os dois eixos têm de concordar — a aba Estoque parado lê `parado_faixa` e o
        # Cockpit lê `status_parado`, e deixar só um corrigido é a armadilha da Ruptura de novo
        # (a tela dizia 4 e o drill 3 porque duas das três implementações não foram atualizadas).
        sem_giro = giro_dia <= 0 and qtdisp > 0
        status_parado = status_parado_de(dias_sem_venda, qtdisp, dias_sem_entrada,
                                         int(params["novo_dias"]))

        if dt_saida is None:
            status_saida = "sem_saida"
        elif dias_sem_venda <= 30:
            status_saida = "recente"
        elif dias_sem_venda <= 90:
            status_saida = "media"
        else:
            status_saida = "antiga"

        # compra suspensa: tem giro (média 3m, defasada) mas parou de vender há tempo
        # → não sugerir comprar estoque morto (giro está "preso" no histórico). Limiar FIXO 60d
        # (alinha com a faixa "atenção" do parado; não depende mais do parâmetro de exibição).
        compra_suspensa = (giro_dia > 0 and dias_sem_venda is not None
                           and dias_sem_venda >= 60)

        # venda real (RCA, líquida) do período
        vd = venda_map.get(cod) or {}
        venda = vd.get("venda", 0.0)
        custo_vendido = vd.get("custo", 0.0)
        qtd_vendida = vd.get("qtd", 0.0)
        lucro = venda - custo_vendido
        margem = (lucro / venda) if venda else None
        # Preço médio REALIZADO no período do seletor (pedido do diretor 08/2026: "o preço é muito
        # volátil"). Média ponderada pela quantidade — um cliente grande comprando barato puxa
        # para baixo, que é o certo: responde "quanto eu realizo por unidade", não preço de tabela.
        # ⚠️ As duas pontas são LÍQUIDAS. Enquanto a quantidade vinha bruta, esta divisão saía
        # ~12% baixa (a devolução foi 11,7% da quantidade em julho/2026) — foi por isso que abater
        # a quantidade veio junto com este número, e não depois.
        # Difere do `preco_venda` abaixo, que é fixo em 3 meses porque alimenta a venda perdida
        # (tem de acompanhar a janela do giro, não a do seletor).
        preco_medio = (venda / qtd_vendida) if qtd_vendida else None

        # crescimento vs. o MESMO período do ANO ANTERIOR (líquida × líquida — comparar com a
        # bruta inflaria o número). Sem venda no ano passado (item novo, ou período anterior a
        # 2024, que é onde o RCA começa) → None ⇒ a tela mostra "—", nunca −100% nem infinito.
        venda_ant = _n(((venda_ant_map or {}).get(cod) or {}).get("venda"))
        crescimento = ((venda - venda_ant) / venda_ant) if venda_ant > 0 else None

        # XYZ — coeficiente de variação da série de 3 meses
        media = statistics.mean(serie) if serie else 0.0
        if media > 0:
            cv = statistics.pstdev(serie) / media
            xyz = "X" if cv < params["xyz_x"] else ("Y" if cv < params["xyz_y"] else "Z")
        else:
            cv, xyz = None, None

        qtunitcx = _n(cad.get("QTUNITCX"))
        # caixa oficial v3 = QTUNIT do PCEMBALAGEM; fallback no QTUNITCX do cadastro
        caixa = qtunit_emb if qtunit_emb > 1 else qtunitcx
        # sugestão em CAIXAS quando há fator (>1); SEM fator (=1, cadastro incompleto) fica em
        # UNIDADES — não força "1 cx". Normaliza sozinho quando o TI cadastrar o QTUNIT no Winthor.
        sugestao_bruta = sugestao
        if sugestao <= 0:
            sugestao_cx = 0
        elif caixa > 1:
            sugestao_cx = math.ceil(sugestao / caixa)   # caixas fechadas
        else:
            sugestao_cx = math.ceil(sugestao)           # sem fator: unidades (o front mostra "un")
        if arred_cx and caixa > 1 and sugestao > 0:
            sugestao = sugestao_cx * caixa  # sugestão em unidades, arredondada p/ caixa fechada
        # valor da compra líquida sugerida (caixa fechada × custo, ou unidades × custo se sem fator).
        # ⚠️ Usa o custo JÁ ARREDONDADO a 4 casas — o mesmo que sai em `custo_unit` e vai virar
        # preço no pedido/PDF/planilha. Com o `custofin` cru, a tela somava numa precisão e o
        # documento em outra: no pedido 45 (GALVANOTEK, 49 itens) a tela dizia R$ 39.536,38 e o
        # PDF R$ 39.536,28 — e quem bate com o Winthor é o PDF, porque é o preço arredondado que
        # a planilha de importação entrega ao ERP.
        custo_doc = _round(custofin, 4)
        valor_sugerido_liq = (sugestao_cx * caixa * custo_doc) if caixa > 1 else (sugestao_cx * custo_doc)
        # régua da NF (= a do Orçamento, que lê PCPEDIDO[VLTOTAL]): mercadoria + IPI + ST previstos.
        # A UF/tipo do FORNECEDOR entram na chave: a mesma peça tem alíquota diferente conforme a
        # origem (é o cadastro fiscal de entrada do ERP que manda, não o cadastro do produto).
        _f_cad = (forn_map or {}).get(int(_n(cad.get("CODFORNEC")))) or {}
        perc_ipi, perc_st, trib_fonte = tributacao_de(
            tributacao_map, cad.get("CODFORNEC"), cod, cad.get("PERCIPI"),
            trib_entrada=trib_entrada_map, uf_fornec=_f_cad.get("ESTADO"),
            tipo_fornec=_f_cad.get("TIPOFORNEC") or "I")
        vl_ipi = valor_sugerido_liq * perc_ipi / 100.0
        vl_st = valor_sugerido_liq * perc_st / 100.0
        valor_sugerido_nf = valor_sugerido_liq + vl_ipi + vl_st

        # cubagem da caixa: PCEMBALAGEM[VOLUME] (oficial); se faltar (muito item sem cadastro
        # na embalagem), deriva do PCPRODUT[VOLUME] (unitário × fator de caixa) — mesma fonte
        # que a aba Logística usa. Assim a cubagem deixa de vir vazia p/ a maioria.
        _fator_cx = caixa if caixa and caixa > 1 else 1
        _med = medidas_unitarias(cad, _fator_cx)
        cub_caixa = _med["vol"] * _fator_cx if _med["confiavel"] else 0.0
        peso_caixa = _med["bruto"] * _fator_cx if _med["confiavel"] else 0.0

        # VENDA PERDIDA acumulada na ruptura = dias em ruptura × giro/dia × PREÇO DE VENDA.
        # dias em ruptura: proxy = dias_sem_venda (dias desde a última venda), com TETO de 60 dias.
        # preço de venda: realizado médio de 3m (janela FIXA, estável — não muda com o filtro de
        # período); o preço de tabela do BI (PCPRODUT[PVENDA]) está vazio. Fallback no custo se
        # não houver preço realizado. Só p/ item em ruptura (estoque<=0 e giro>0); senão 0.
        preco_venda = _n((preco_venda_map or {}).get(cod)) or custofin
        if qtdisp <= 0 and giro_dia > 0:
            _dias_rup = min(dias_sem_venda if dias_sem_venda is not None else 30, 60)
            venda_perdida = _dias_rup * giro_dia * preco_venda
        else:
            venda_perdida = 0.0

        # status executivo + ação recomendada (taxonomia v3 — clareza pro comprador)
        tem_compra = sugestao_cx > 0
        if qtdisp <= 0:
            if qt_transicao > 0:
                # Chegou e aguarda liberação. Ganha da rotulagem de ruptura MESMO quando ainda
                # sobra compra a fazer: dizer "ruptura sem pedido" para mercadoria que está no
                # armazém foi exatamente o que levou o comprador a pedir de novo. O quanto ainda
                # falta comprar continua visível na coluna Sugerido.
                status_exec = "aguardando_liberacao"
            elif qtd_ja_pedida <= 0:
                status_exec = "ruptura_sem_pedido"
            else:
                status_exec = "ruptura_pedido_parcial" if tem_compra else "ruptura_pedido_cobre"
        elif tem_compra:
            if qtd_ja_pedida > 0:
                status_exec = "compra_complementar"
            else:
                status_exec = {"urgente": "compra_urgente", "alta": "compra_alta"}.get(status_abast, "programar_compra")
        else:
            status_exec = "pedido_cobre" if qtd_ja_pedida > 0 else "estoque_ok"
        if not tem_compra:
            acao_rec = "acompanhar_entrega" if qtd_ja_pedida > 0 else "sem_compra"
        elif estoque_projetado <= lead_un:
            acao_rec = "comprar_imediato"
        elif estoque_projetado <= lead_un + seg_un:
            acao_rec = "negociar_pedido"
        else:
            acao_rec = "programar_compra"
        out.append({
            "codprod": cod,
            "descricao": cad.get("DESCRICAO") or f"PRODUTO {cod}",
            "codfornec": int(_n(fornec_cod)) if fornec_cod not in (None, "") else None,
            "fornecedor": (forn or {}).get("FORNECEDOR") if forn else None,
            "codcomprador": codcomprador,
            "comprador": comprador,
            "codepto": cod_str(cad.get("CODEPTO")),   # sem o `.0` — ver `cod_str`
            "ncm": cad.get("NCM"), "marca": cad.get("MARCA"),
            "embalagem": cad.get("EMBALAGEM"),
            "qtunitcx": qtunitcx or None,
            "qtdisp": _round(qtdisp), "disponivel": _round(qtdisp),
            "qtestger": _round(qtestger), "qt_end": _round(qt_end),
            "qtreserv": _round(qtreserv), "qtbloq": _round(qtbloq),
            "qttransito": _round(qttransito), "qtpend": _round(qtpend),
            "custo_unit": _round(custofin, 4),
            # custo da ÚLTIMA ENTRADA — pedido do diretor 09/2026 na Pesquisa de preço. NÃO é o
            # `custo_unit`: aquele é o CUSTOFIN (financeiro, custo de reposição contábil) e este é
            # o que a mercadoria custou de fato ao entrar. Vazio quando o item nunca entrou.
            "custo_ult_ent": _round(_n(r.get("custoultent")), 4) or None,
            "valor": _round(valor),
            "giro_mes": _round(giro_mes), "giro_dia": _round(giro_dia, 3),
            "giro_media3": _round(giro_media3), "giro_forecast": _round(giro_forecast) if giro_forecast is not None else None,
            "giro_fonte": giro_fonte, "serie_mensal": serie_mensal,
            "nivel_base_dia": _round(nivel_base_dia, 3) if nivel_base_dia is not None else None,
            "fatores_sazonais": saz["fatores"] if saz else None,
            "giro_cx": _round(giro_mes / qtunitcx, 2) if qtunitcx else None,
            "venda": _round(venda), "lucro": _round(lucro), "qtd_vendida": _round(qtd_vendida),
            "preco_medio": _round(preco_medio, 4) if preco_medio is not None else None,
            "venda_ano_ant": _round(venda_ant) if venda_ant else None,
            "crescimento": _round(crescimento * 100, 1) if crescimento is not None else None,
            "serie_mensal_rs": serie_mensal_rs, "serie_mensal_meses": serie_meses,
            "margem": _round(margem * 100, 1) if margem is not None else None,
            "preco_venda": _round(preco_venda, 4), "venda_perdida": _round(venda_perdida),
            "serie_giro": [_round(x) for x in serie],
            "cobertura": _round(cobertura, 1) if cobertura is not None else None,
            "cobertura_dias": cobertura_dias, "cobertura_faixa": cobertura_faixa,
            "excesso_real": excesso_real,
            "dias_sem_venda": dias_sem_venda,
            "dtultsaida": dt_saida.isoformat() if dt_saida else None,
            "dias_sem_entrada": dias_sem_entrada,
            "dtultent": dt_entrada.isoformat() if dt_entrada else None,
            "cv": _round(cv, 3) if cv is not None else None,
            "xyz": xyz,
            "lead_efetivo": _round(lead),
            "rop": _round(rop), "est_seguranca": _round(est_seg),
            "est_alvo": _round(est_alvo), "sugestao_compra": _round(sugestao),
            "sugestao_bruta": _round(sugestao_bruta), "sugestao_cx": sugestao_cx,
            "caixa": _round(caixa) if caixa else None,
            "embalagem_caixa": emb.get("embalagem"),
            "qtd_ja_pedida": _round(qtd_ja_pedida),
            "estoque_projetado": _round(estoque_projetado),
            "qt_transicao": _round(qt_transicao),   # pré-entrada: chegou, aguarda liberação
            # o resto do QTBLOQUEADA, que é avaria de verdade. O Explorador mostrava o `qtbloq`
            # cru como "Avaria" e somava a pré-entrada: no 46459 (09/11/2026) eram 433 = 73 de
            # avaria + 360 da NF de 06/11 esperando liberação. Piso em zero porque o snapshot
            # soma filiais e uma delas pode vir com bloqueio negativo (67264 na filial 3).
            "qt_avaria": _round(max(0.0, qtbloq - qt_transicao)),
            "cobertura_proj": _round(cobertura_proj, 1) if cobertura_proj is not None else None,
            "valor_sugerido_liq": _round(valor_sugerido_liq),
            # régua da NF — é ESTA que consome a meta do Orçamento (PCPEDIDO[VLTOTAL])
            "valor_sugerido_nf": _round(valor_sugerido_nf),
            "vl_ipi_sug": _round(vl_ipi), "vl_st_sug": _round(vl_st),
            "perc_ipi": perc_ipi, "perc_st": perc_st, "trib_fonte": trib_fonte,
            # False = veio de estimativa (item sem regra fiscal p/ esta origem) → a tela avisa
            # e o comprador pode corrigir o % antes de gerar o pedido
            "trib_firme": trib_fonte in TRIB_FONTES_FIRMES,
            "status_exec": status_exec, "acao_rec": acao_rec,
            "cubagem_caixa_m3": _round(cub_caixa, 5) if cub_caixa else None,
            "peso_caixa_kg": _round(peso_caixa, 3) if peso_caixa else None,
            # ⚠️ Peso e volume por UNIDADE, além dos por caixa (08/2026, pedido do diretor:
            # "consegue colocar para aparecer o kg aqui, pois quando vamos alterando o pedido,
            # não aparece o peso total mais"). É esta a régua do rodapé do modal de pedido —
            # e é ela que faz o total bater com o PDF, que soma `qtd em UNIDADES × unitário`
            # (validado contra o rodapé do 211: 14.497,64 kg no pedido 565848). Somar por
            # CAIXA divergiria no primeiro item digitado fora do múltiplo do fator, que é
            # justamente o caso dos itens SEM fator de caixa.
            # ⚠️ Vão como campo próprio em vez de o front dividir `peso_caixa_kg ÷ caixa`:
            # aquele já está arredondado a 3 casas, e re-derivar dele é o mesmo erro do card
            # "Em risco" (789 SKUs × 791). Mesma grafia que `qualidade_cadastro` já usa.
            "peso_un_kg": _round(_med["bruto"], 4) if _med["confiavel"] and _med["bruto"] else None,
            "volume_un_m3": _round(_med["vol"], 6) if _med["confiavel"] and _med["vol"] else None,
            "medidas_confiaveis": _med["confiavel"],
            "compra_suspensa": compra_suspensa,
            "status_abast": status_abast,
            "status_ruptura": status_ruptura, "estoque_zero": estoque_zero,
            "status_parado": status_parado,
            "status_saida": status_saida,
            "sem_giro": sem_giro,
            "parado_faixa": parado_faixa_de(dias_sem_venda, qtdisp, dias_sem_entrada,
                                            params["novo_dias"]),
            "curva_abc": None, "curva_giro": None, "abc_xyz": None,
        })

    # curva ABC por VENDA (faturamento do período selecionado) — leitura clássica: A = campeões
    # de venda. Segue o seletor de período (o campo `venda` já é do período). O valor de estoque
    # continua nas visões de capital (Cobertura/Parado/Fornecedores) e `curva_giro` é outra lente.
    _aplicar_curva(out, "venda", "curva_abc", params["abc_a"], params["abc_b"])
    _aplicar_curva(out, "giro_mes", "curva_giro", params["abc_a"], params["abc_b"])
    for p in out:
        if p["curva_abc"] and p["xyz"]:
            p["abc_xyz"] = p["curva_abc"] + p["xyz"]
    return out


def _aplicar_curva(produtos, chave_valor, campo, a, b):
    """Classifica curva ABC por Pareto (% acumulado) sobre `chave_valor`."""
    total = sum(p[chave_valor] or 0 for p in produtos)
    if total <= 0:
        for p in produtos:
            p[campo] = "C"
        return
    acum = 0.0
    for p in sorted(produtos, key=lambda x: x[chave_valor] or 0, reverse=True):
        acum += (p[chave_valor] or 0)
        pct = acum / total * 100
        p[campo] = "A" if pct <= a else ("B" if pct <= b else "C")


# ───────────────────────── cockpit ─────────────────────────
FAIXAS_COB = [
    ("0-30", 0, 30), ("31-60", 31, 60), ("61-90", 61, 90),
    ("91-120", 91, 120), ("121+", 121, float("inf")),
]


def cockpit(produtos, params=None):
    """⚠️ `params` é OPCIONAL e cai nos DEFAULTS: só a watchlist "Em desaceleração" o usa, e
    deixá-lo obrigatório quebraria os chamadores existentes (e todo fixture de teste) por uma
    métrica nova. Quem quiser a watchlist calibrada tem de passá-lo (o `/api/snapshot` passa)."""
    valor_total = sum(p["valor"] or 0 for p in produtos)
    venda_total = sum(p["venda"] or 0 for p in produtos)
    lucro_total = sum(p["lucro"] or 0 for p in produtos)
    com_estoque = [p for p in produtos if (p["qtdisp"] or 0) > 0]
    com_giro = [p for p in produtos if (p["giro_dia"] or 0) > 0]
    sem_giro = [p for p in com_estoque if (p["giro_dia"] or 0) <= 0]

    valor_parado = sum(p["valor"] or 0 for p in produtos if eh_parado(p))   # `novo` fica fora
    desacel = resumo_desaceleracao(produtos, params)   # disjunto do parado por construção
    valor_sem_giro = sum(p["valor"] or 0 for p in sem_giro)

    faixas = []
    for nome, lo, hi in FAIXAS_COB:
        itens = [p for p in com_giro if p["cobertura"] is not None and lo <= p["cobertura"] <= hi]
        faixas.append({"faixa": nome, "qt": len(itens),
                       "valor": _round(sum(p["valor"] or 0 for p in itens))})
    faixas.append({"faixa": "sem giro", "qt": len(sem_giro), "valor": _round(valor_sem_giro)})

    abc = {}
    for c in ("A", "B", "C"):
        itens = [p for p in produtos if p["curva_abc"] == c]
        abc[c] = {"qt": len(itens), "valor": _round(sum(p["valor"] or 0 for p in itens)),
                  "venda": _round(sum(p["venda"] or 0 for p in itens))}

    matriz = {}
    for p in produtos:
        if p["abc_xyz"]:
            cell = matriz.setdefault(p["abc_xyz"], {"qt": 0, "valor": 0.0, "venda": 0.0})
            cell["qt"] += 1
            cell["valor"] += (p["valor"] or 0)
            cell["venda"] += (p["venda"] or 0)
    for v in matriz.values():
        v["valor"] = _round(v["valor"]); v["venda"] = _round(v["venda"])

    def _cont(field, val):
        itens = [p for p in produtos if p[field] == val]
        return {"qt": len(itens), "valor": _round(sum(p["valor"] or 0 for p in itens))}

    repor = [p for p in produtos if (p["sugestao_compra"] or 0) > 0
             and (p["giro_dia"] or 0) > 0 and not p.get("compra_suspensa")]
    suspensos = [p for p in produtos if p.get("compra_suspensa")]
    em_ruptura = [p for p in produtos if p["status_ruptura"]]

    return {
        "valor_total": _round(valor_total),
        "venda_total": _round(venda_total),
        "lucro_total": _round(lucro_total),
        "margem_total": _round(lucro_total / venda_total * 100, 1) if venda_total else None,
        "n_total": len(produtos),
        "n_com_estoque": len(com_estoque),
        "n_com_giro": len(com_giro),
        "n_sem_giro": len(sem_giro),
        "valor_parado": _round(valor_parado),
        "pct_capital_parado": _round(valor_parado / valor_total * 100, 1) if valor_total else 0,
        "valor_sem_giro": _round(valor_sem_giro),
        # watchlist "Em desaceleração" — o aviso ANTECIPADO, reportado à PARTE do capital parado
        # (os dois conjuntos são disjuntos; ver `em_desaceleracao`). Sem `itens` aqui: o payload
        # do /api/snapshot já é o mais pesado do módulo e a tela remonta a lista do `produtos`
        # que ela própria recebeu — mandar os itens de novo seria duplicá-los na rede.
        "desaceleracao": {"qt": desacel["qt"], "valor": desacel["valor"]},
        "faixas_cobertura": faixas,
        "abc": abc,
        "matriz_abc_xyz": matriz,
        "parado": {
            "atencao": _cont("status_parado", "atencao"),
            "critico": _cont("status_parado", "critico"),
            "muito_critico": _cont("status_parado", "muito_critico"),
            # reportado à parte, como o "sem giro": é mercadoria recém-chegada que ainda não
            # vendeu — não entra no capital parado nem no alerta de 120+ dias
            "novo": _cont("status_parado", PARADO_NOVO),
            "sem_giro": {"qt": len(sem_giro), "valor": _round(valor_sem_giro)},
        },
        "ruptura": {
            "f0_15": _cont("status_ruptura", "0-15"),
            "f16_30": _cont("status_ruptura", "16-30"),
            "estoque_zero": sum(1 for p in produtos if p["estoque_zero"] and (p["giro_dia"] or 0) > 0),
            "total": len(em_ruptura),
            "valor": _round(sum(p["valor"] or 0 for p in em_ruptura)),
        },
        "abastecimento": {
            "urgente": _cont("status_abast", "urgente"),
            "alta": _cont("status_abast", "alta"),
            "atencao": _cont("status_abast", "atencao"),
            "excesso": _cont("status_abast", "excesso"),
            "n_repor": len(repor),
            "qt_sugerida": _round(sum(p["sugestao_compra"] or 0 for p in repor)),
            "valor_sugerido": _round(sum((p["sugestao_compra"] or 0) * (p["custo_unit"] or 0) for p in repor)),
            # o mesmo total na régua da NF (mercadoria + IPI + ST), p/ confrontar com o Orçamento
            "valor_sugerido_nf": _round(sum((p["sugestao_compra"] or 0) * (p["custo_unit"] or 0)
                                            * (1 + ((p.get("perc_ipi") or 0) + (p.get("perc_st") or 0)) / 100)
                                            for p in repor)),
            "n_suspensos": len(suspensos),
            "valor_suspenso": _round(sum((p["sugestao_compra"] or 0) * (p["custo_unit"] or 0) for p in suspensos)),
        },
        "valor_risco_venc": None,  # preenchido pelo app a partir do FEFO
    }


# ───────── ciclo de compras + verba por fornecedor (colunas da aba Fornecedores) ─────────
# Pedido do consultor/diretor 07/2026. As duas alimentam `fornecedores()` por um mapa `extra`,
# porque NENHUMA das duas sai de `produtos` (posição de estoque): compra vem de PCPEDIDO e verba
# de PCVERBA. Ambas reusam raw que a aba Lead time / Verbas JÁ carregam — zero query nova.

def ciclo_compras(cab, ini, fim, filiais=None, forn_map=None, cnpj_empresa=None, ciclo_desde=None):
    """{codfornec: {n_pedidos, ciclo_dias, ultima_compra, n_ciclo}} a partir do cabeçalho de
    pedidos (PCPEDIDO).

    Duas perguntas DIFERENTES, de propósito em janelas diferentes:
    • `n_pedidos` = QUANTAS VEZES compramos — conta pedidos (NUMPED distintos) dentro de
      [ini, fim], que é a janela do seletor "Venda" do topo (o "período filtrado no parâmetro"
      que o consultor pediu).
    • `ciclo_dias` = de quanto em quanto tempo compramos — média dos intervalos, apurada sobre
      `ciclo_desde` (12m fixo). Ciclo é COMPORTAMENTO do fornecedor, igual ao lead time: numa
      janela de "mês atual" quase todo fornecedor teria 0 ou 1 pedido e o ciclo sairia nulo,
      então ele andaria conforme o filtro e deixaria de ser comparável.

    ⚠️ O ciclo conta DATAS distintas de emissão, não pedidos: o mesmo fornecedor costuma receber
    vários NUMPED no mesmo dia (um por filial/condição) e contá-los criaria intervalos de 0 dia
    que derrubam a média artificialmente. `n_pedidos` conta pedidos porque a pergunta é outra.

    Transferência entre filiais (mesma raiz de CNPJ da empresa) fica fora — não é compra, mesma
    régua do orçamento e da aba Verbas.
    """
    forn_map = forn_map or {}
    raiz = _cnpj_raiz(cnpj_empresa)
    fil = {str(f) for f in filiais} if filiais else None
    peds, datas = {}, {}
    for r in cab or []:
        cod = int(_n(r.get("CODFORNEC")))
        if not cod:
            continue
        if raiz and _cnpj_raiz((forn_map.get(cod) or {}).get("CGC")) == raiz:
            continue
        if fil is not None and str(r.get("CODFILIAL") or "").strip() not in fil:
            continue
        dt = _parse_dt(r.get("DTEMISSAO"))
        if not dt:
            continue
        if ciclo_desde is None or dt >= ciclo_desde:
            datas.setdefault(cod, set()).add(dt)
        if ini <= dt <= fim:
            peds.setdefault(cod, set()).add(int(_n(r.get("NUMPED"))))

    out = {}
    for cod in set(peds) | set(datas):
        ds = sorted(datas.get(cod, ()))
        # média dos intervalos = (última − primeira) ÷ (nº de intervalos). Com 1 só data não há
        # intervalo: ciclo indefinido (None), não zero — zero mentiria "compra todo dia".
        ciclo = _round((ds[-1] - ds[0]).days / (len(ds) - 1), 1) if len(ds) >= 2 else None
        out[cod] = {
            "n_pedidos": len(peds.get(cod, ())),
            "ciclo_dias": ciclo,
            "n_ciclo": len(ds),
            "ultima_compra": ds[-1].isoformat() if ds else None,
        }
    return out


# conta de verba que NÃO é redução de custo do produto (é ação comercial). Fica separada para o
# refinamento pedido pelo diretor 07/2026 ("nem toda verba vai pro preço, algumas vão pra
# campanha") — hoje ENTRA no total, por decisão dele; virar opt-out é trocar o filtro abaixo.
CONTAS_VERBA_CAMPANHA = {200013}


def verba_por_fornecedor(verbas, aplic_rows, ini, fim, forn_map=None, cnpj_empresa=None):
    """{codfornec: {verba, verba_campanha}} — verba NEGOCIADA (PCVERBA.VALOR) por data de
    emissão dentro de [ini, fim].

    ⚠️ A janela é a MESMA do lucro (seletor "Venda" do topo), não os 12m fixos da aba Verbas.
    Somar lucro de 1 mês com verba de 12 meses daria um "lucro com verba" inflado e sem
    significado — é o erro mais fácil de cometer aqui.

    Usa NEGOCIADO (o que o fornecedor concedeu no período), não APLICADO: aplicado é quando a
    verba foi consumida, um evento de caixa/acerto que pode cair meses depois e descolaria da
    competência do lucro. Canceladas/estornos já saem no `_verbas_prep`.
    """
    forn_map = forn_map or {}
    raiz = _cnpj_raiz(cnpj_empresa)
    V, _, _, _ = _verbas_prep(verbas, aplic_rows)
    out = {}
    for v in V:
        cod = v["_forn"]
        if not cod:
            continue
        if raiz and _cnpj_raiz((forn_map.get(cod) or {}).get("CGC")) == raiz:
            continue
        emis = v["_emis"]
        if not emis or not (ini <= emis <= fim):
            continue
        o = out.setdefault(cod, {"verba": 0.0, "verba_campanha": 0.0})
        o["verba"] += v["_valor"]
        if int(_n(v.get("CODCONTA"))) in CONTAS_VERBA_CAMPANHA:
            o["verba_campanha"] += v["_valor"]
    return {c: {"verba": _round(o["verba"]), "verba_campanha": _round(o["verba_campanha"])}
            for c, o in out.items()}


def yoy_fornecedor(venda_map, venda_ant_map, fornec_de_produto):
    """{codfornec: {venda_yoy, venda_ant_yoy}} — venda líquida do fornecedor nas DUAS janelas,
    somada sobre TODOS os produtos vendidos, não só os que ainda estão em estoque hoje.

    ⚠️ É a correção do crescimento (bug achado pelo diretor 07/2026). O caminho antigo somava o
    `venda_ano_ant` dos produtos da tela, e a tela só tem o que está no snapshot de estoque ATUAL.
    O numerador saía completo (o que vende hoje está no catálogo hoje) e o denominador perdia todo
    item descontinuado nos últimos 12 meses — universos diferentes nos dois lados da divisão, com
    o crescimento inflado. Medido no BI real: 18 fornecedores erravam >10 p.p. e 6 trocavam de
    SINAL (o app dizia +27% num fornecedor que caíra 61%).

    Produto sem cadastro de revenda não tem fornecedor e fica fora dos dois lados (0,49% da venda
    do ano anterior, medido) — é o teto de precisão deste método.
    """
    out = {}
    for mapa, campo in ((venda_map, "venda_yoy"), (venda_ant_map, "venda_ant_yoy")):
        for cod, d in (mapa or {}).items():
            cf = (fornec_de_produto or {}).get(cod)
            if cf is None:
                continue
            o = out.setdefault(cf, {"venda_yoy": 0.0, "venda_ant_yoy": 0.0})
            o[campo] += _n(d.get("venda") if isinstance(d, dict) else d)
    return {c: {k: _round(v) for k, v in o.items()} for c, o in out.items()}


def _extra_fornecedor(g, ex):
    """Colunas que NÃO saem da posição de estoque: ciclo de compras + verba + lucro com verba.
    `ex` = linha do mapa `extra` (ciclo_compras ⊕ verba_por_fornecedor) daquele fornecedor.

    `lucro` (venda líq. − custo) já era calculado e só não era EXIBIDO — a coluna nova apenas o
    mostra. NÃO se recalcula como `venda × margem`: margem é `lucro ÷ venda` arredondada a 1
    casa, então o caminho de volta devolveria o mesmo número com erro de arredondamento e a aba
    passaria a divergir do Comercial (que bate centavo-a-centavo com o RCA).

    `lucro_verba` = lucro + verba negociada na MESMA janela. Sem verba no período o valor é o
    próprio lucro (não é None): fornecedor sem verba tem lucro com verba = lucro.
    """
    ex = ex or {}
    verba = _n(ex.get("verba"))
    lucro = g["lucro"]
    # crescimento pela régua completa (yoy_fornecedor) quando disponível; sem ela cai no
    # somatório dos produtos da tela — que é o caminho antigo, incompleto no ano anterior.
    yoy = {}
    if ex.get("venda_ant_yoy") is not None:
        v_at, v_an = _n(ex.get("venda_yoy")), _n(ex.get("venda_ant_yoy"))
        yoy = {
            "venda_ano_ant": _round(v_an) if v_an else None,
            "crescimento": _round((v_at - v_an) / v_an * 100, 1) if v_an > 0 else None,
            "yoy_completo": True,     # a tela avisa que a coluna ignora os filtros de recorte
        }
    return {
        **yoy,
        "n_pedidos": ex.get("n_pedidos") or 0,
        "ciclo_dias": ex.get("ciclo_dias"),
        "ultima_compra": ex.get("ultima_compra"),
        "verba": _round(verba),
        "verba_campanha": _round(_n(ex.get("verba_campanha"))),
        "lucro_verba": _round(lucro + verba),
        # margem com verba: mede o fornecedor como ele realmente remunera (é a dor do diretor)
        "margem_verba": _round((lucro + verba) / g["venda"] * 100, 1) if g["venda"] else None,
    }


# ───────────────────────── fornecedores ─────────────────────────
def curva_abc_fornecedores(produtos, params=None):
    """{codfornec: 'A'|'B'|'C'} por Pareto da venda, sobre o conjunto RECEBIDO.

    Existe para que a curva seja calculada no UNIVERSO e não no recorte da tela. Pareto sobre
    lista filtrada é matematicamente sem sentido: com um fornecedor só, o acumulado dele é 100%
    e ele cai em C — foi o que o diretor viu, a BOMBRIL virando C ao filtrar por ela e voltando
    a A com todos na tela. Mesma política que os PRODUTOS já seguem (a curva sai do conjunto
    inteiro no servidor; os filtros só recortam a lista)."""
    _a = params["abc_a"] if params else DEFAULTS["abc_a"]
    _b = params["abc_b"] if params else DEFAULTS["abc_b"]
    agg = {}
    for p in produtos:
        cf = p.get("codfornec")
        if cf is None:
            continue
        agg[cf] = agg.get(cf, 0.0) + (p.get("venda") or 0)
    linhas = [{"codfornec": k, "venda": v} for k, v in agg.items()]
    _aplicar_curva(linhas, "venda", "curva_abc", _a, _b)
    return {l["codfornec"]: l["curva_abc"] for l in linhas}


def fornecedores(produtos, params=None, extra=None, curva_map=None):
    total_valor = sum(p["valor"] or 0 for p in produtos) or 1
    total_giro = sum(p["giro_mes"] or 0 for p in produtos) or 1
    total_venda = sum(p["venda"] or 0 for p in produtos) or 1
    grupos = {}
    for p in produtos:
        cf = p["codfornec"]
        if cf is None:
            continue
        g = grupos.setdefault(cf, {
            "codfornec": cf, "fornecedor": p["fornecedor"] or f"FORN {cf}",
            "comprador": p.get("comprador"),
            "n_produtos": 0, "valor": 0.0, "giro": 0.0, "venda": 0.0, "lucro": 0.0,
            "disponivel": 0.0, "giro_dia": 0.0, "n_sem_giro": 0, "venda_ant": 0.0,
        })
        g["n_produtos"] += 1
        g["valor"] += (p["valor"] or 0)
        g["giro"] += (p["giro_mes"] or 0)
        g["venda"] += (p["venda"] or 0)
        g["venda_ant"] += (p.get("venda_ano_ant") or 0)
        g["lucro"] += (p["lucro"] or 0)
        g["disponivel"] += (p["qtdisp"] or 0)
        g["giro_dia"] += (p["giro_dia"] or 0)
        if (p["giro_dia"] or 0) <= 0 and (p["qtdisp"] or 0) > 0:
            g["n_sem_giro"] += 1

    lead = params["lead_time"] if params else DEFAULTS["lead_time"]
    saida = []
    for g in grupos.values():
        perc_giro = g["giro"] / total_giro * 100
        perc_venda = g["venda"] / total_venda * 100
        perc_est = g["valor"] / total_valor * 100
        # índice = participação na VENDA (R$) ÷ participação no ESTOQUE (R$) — "vende mais do que
        # pesa em estoque". Antes usava giro em UNIDADES, o que distorcia fornecedores de alto
        # valor/baixo volume (ex.: embalagem cara vendendo bem virava "estoque alto").
        indice = (perc_venda / perc_est) if perc_est > 0 else (999.0 if perc_venda > 0 else 0.0)
        # cobertura média do fornecedor (dias) — distingue eficiência real de desabastecimento
        cobertura = (g["disponivel"] / g["giro_dia"]) if g["giro_dia"] > 0 else None
        if g["giro"] <= 0 and g["venda"] <= 0:
            classif = "critico_sem_giro"
        elif cobertura is not None and cobertura < lead:
            classif = "ruptura"            # gira mas quase sem estoque (não é performance)
        elif indice >= 1.2:
            classif = "alta_performance"
        elif indice >= 0.8:
            classif = "equilibrado"
        else:
            classif = "estoque_alto"
        saida.append({
            **g,
            "valor": _round(g["valor"]), "giro": _round(g["giro"]),
            "venda": _round(g["venda"]), "lucro": _round(g["lucro"]),
            "margem": _round(g["lucro"] / g["venda"] * 100, 1) if g["venda"] else None,
            "cobertura": _round(cobertura, 1) if cobertura is not None else None,
            "venda_ano_ant": _round(g["venda_ant"]) if g["venda_ant"] else None,
            "crescimento": _round((g["venda"] - g["venda_ant"]) / g["venda_ant"] * 100, 1) if g["venda_ant"] > 0 else None,
            "perc_giro": _round(perc_giro, 2), "perc_venda": _round(perc_venda, 2),
            "perc_estoque": _round(perc_est, 2),
            "indice": _round(indice, 2), "classificacao": classif,
            **_extra_fornecedor(g, (extra or {}).get(g["codfornec"])),
        })
    # Curva ABC do FORNECEDOR por venda (Pareto do faturamento) — mesma leitura dos produtos.
    # `curva_map` vem do UNIVERSO (todos os fornecedores), não do recorte: Pareto sobre lista
    # filtrada dá resultado sem sentido — com um fornecedor só, o acumulado é 100% e ele vira C.
    # Sem o mapa, cai no cálculo local (é o caso de quem chama sem filtro nenhum).
    if curva_map:
        for r in saida:
            r["curva_abc"] = curva_map.get(r["codfornec"], "C")
    else:
        _a = params["abc_a"] if params else DEFAULTS["abc_a"]
        _b = params["abc_b"] if params else DEFAULTS["abc_b"]
        _aplicar_curva(saida, "venda", "curva_abc", _a, _b)
    saida.sort(key=lambda x: x["valor"], reverse=True)
    return saida


# ───────────────────────── compras × vendas por comprador ─────────────────────────
def por_comprador(produtos):
    """Agrega compras (estoque/custo) × vendas (faturamento) por comprador."""
    grupos = {}
    for p in produtos:
        cc = p.get("codcomprador")
        chave = cc if cc is not None else 0
        g = grupos.setdefault(chave, {
            "codcomprador": cc, "comprador": p.get("comprador") or "Sem comprador",
            "n_produtos": 0, "estoque": 0.0, "venda": 0.0, "lucro": 0.0,
            "n_ruptura": 0, "valor_parado": 0.0, "sugestao_valor": 0.0, "sugestao_valor_nf": 0.0,
        })
        g["n_produtos"] += 1
        g["estoque"] += (p["valor"] or 0)
        g["venda"] += (p["venda"] or 0)
        g["lucro"] += (p["lucro"] or 0)
        # ruptura = critério OFICIAL (estoque <= 0 E giro > 0); cobertura baixa é atenção, não ruptura
        if (p.get("qtdisp") or 0) <= 0 and (p.get("giro_dia") or 0) > 0:
            g["n_ruptura"] += 1
        # fonte única `eh_parado` — NÃO testar a verdade do campo: `status_parado` deixou de ser
        # booleano quando ganhou o `novo`, e o truthy somava mercadoria recém-chegada como dead
        # stock. Este valor sai no relatório "Compradores" (export e email), então a divergência
        # ia parar na mão do cliente enquanto o Cockpit dizia outro número.
        if eh_parado(p):
            g["valor_parado"] += (p["valor"] or 0)
        # fonte única (caixa fechada), nas duas réguas — ver _valor_sugerido_compra
        g["sugestao_valor"] += _valor_sugerido_compra(p)
        g["sugestao_valor_nf"] += _valor_sugerido_compra(p, "valor_sugerido_nf")
    saida = []
    for g in grupos.values():
        saida.append({
            **g,
            "estoque": _round(g["estoque"]), "venda": _round(g["venda"]), "lucro": _round(g["lucro"]),
            "margem": _round(g["lucro"] / g["venda"] * 100, 1) if g["venda"] else None,
            "giro_estoque": _round(g["venda"] / g["estoque"], 2) if g["estoque"] else None,  # venda/estoque (turn)
            "valor_parado": _round(g["valor_parado"]), "sugestao_valor": _round(g["sugestao_valor"]),
            "sugestao_valor_nf": _round(g["sugestao_valor_nf"]),
        })
    saida.sort(key=lambda x: x["venda"], reverse=True)
    return saida


def _valor_sugerido_compra(p, campo="valor_sugerido_liq"):
    """Valor da sugestão de compra de um item, IGUAL à aba Comprar→Abastecimento:
    valor_sugerido_liq (caixa fechada × custo) dos itens a comprar (sugestao_cx>0, giro>0,
    não suspensos). Já embute Lead time + Cobertura alvo (via est_alvo). Fonte única p/ o
    número não divergir entre as duas telas.
    `campo="valor_sugerido_nf"` devolve a mesma coisa na régua da NF (com IPI/ST) — a que se
    compara com o saldo do Orçamento."""
    if (p.get("sugestao_cx") or 0) > 0 and (p.get("giro_dia") or 0) > 0 and not p.get("compra_suspensa"):
        return p.get(campo) or p.get("valor_sugerido_liq") or 0.0
    return 0.0


def _sem_providencia(p):
    """Item em ruptura para o qual NADA foi feito — a definição de "sem pedido".

    ⚠️ Mercadoria em PRÉ-ENTRADA (`qt_transicao > 0`) não conta: ela já está no armazém,
    aguardando liberação. Sem pedido em aberto? Sim — porque o Winthor já baixou o pedido ao
    receber. Mas providência tomada há, e é isso que a métrica mede.

    Achado pelo diretor em 08/2026: a aba Ruptura dizia "4 itens sem pedido" na curva A e a tela
    Estoque zerado, filtrada em "Ruptura s/ pedido", mostrava 3 — porque `status_exec`
    (`construir_produtos`) já tratava a pré-entrada como estado PRÓPRIO e exclusivo, e as
    agregações de ruptura nunca foram atualizadas quando isso entrou. Duas contagens do mesmo
    conceito com critérios diferentes; esta função passa a ser a fonte única do lado Python.

    O item CONTINUA contando em `n_ruptura`: não há estoque vendável, a venda perdida é real.
    O que ele deixa de ser é risco de omissão."""
    return (p.get("qtd_ja_pedida") or 0) <= 0 and (p.get("qt_transicao") or 0) <= 0


def ruptura_por_comprador(produtos):
    """Ruptura agregada por comprador (a mais rica). Ruptura = estoque ≤ 0 e giro > 0.
    n_sem_pedido = ruptura ainda sem providência — sem pedido em aberto E sem mercadoria em
    pré-entrada (ver `_sem_providencia`);
    venda_perdida = Σ giro_mes × custo (venda potencial/mês não atendida);
    sugestao_compra_valor = Σ valor_sugerido_liq de TODOS os itens a comprar do comprador —
    exatamente o total da aba Comprar→Abastecimento (decisão do diretor 07/2026: o card e a
    coluna passam a mostrar a SUGESTÃO DE COMPRA completa, não só o custo dos itens zerados).
    Mantém `custo_reposicao` como alias para não quebrar exports/consumidores antigos."""
    grupos = {}
    for p in produtos:
        cc = p.get("codcomprador")
        g = grupos.setdefault(cc if cc is not None else 0, {
            "codcomprador": cc, "comprador": p.get("comprador") or "Sem comprador",
            "n_produtos": 0, "n_ruptura": 0, "n_sem_pedido": 0,
            "venda_perdida": 0.0, "sugestao_compra_valor": 0.0, "sugestao_compra_nf": 0.0,
        })
        g["n_produtos"] += 1
        # sugestão de compra (Abastecimento) — TODO item a comprar do comprador, não só os em ruptura
        g["sugestao_compra_valor"] += _valor_sugerido_compra(p)
        # mesma sugestão na régua da NF (c/ IPI e ST): é a que se compara com o saldo do Orçamento
        g["sugestao_compra_nf"] += _valor_sugerido_compra(p, "valor_sugerido_nf")
        if (p.get("qtdisp") or 0) <= 0 and (p.get("giro_dia") or 0) > 0:
            g["n_ruptura"] += 1
            if _sem_providencia(p):
                g["n_sem_pedido"] += 1
            g["venda_perdida"] += (p.get("venda_perdida") or 0)   # acumulada na ruptura, a preço de venda
    saida = []
    for g in grupos.values():
        sug = _round(g["sugestao_compra_valor"])
        saida.append({
            **g,
            "pct_ruptura": _round(g["n_ruptura"] / g["n_produtos"] * 100, 1) if g["n_produtos"] else 0,
            # % dos itens SEM pedido sobre o TOTAL de produtos do comprador (base da meta —
            # todo item do comprador conta, não só os em ruptura). Complementa o pct_ruptura.
            "pct_sem_pedido": _round(g["n_sem_pedido"] / g["n_produtos"] * 100, 1) if g["n_produtos"] else 0,
            "venda_perdida": _round(g["venda_perdida"]),
            "sugestao_compra_valor": sug,
            "sugestao_compra_nf": _round(g["sugestao_compra_nf"]),
            "custo_reposicao": sug,   # alias retrocompatível (export/consumidores antigos)
        })
    saida.sort(key=lambda x: x["n_ruptura"], reverse=True)
    return saida


# ───────────────────────── desempenho comercial por comprador (RCA) ─────────────────────────
def desempenho_comprador(receita_rows, devol_map, comp_map, venda_ant_map=None, custo_ant_map=None,
                         custo_dev_map=None):
    """Espelha a aba RECEITA COMPRADOR: venda líquida, lucro bruto, margem ponderada,
    positivação (clientes distintos), devolução e comparativo ano×ano (venda E lucro) por comprador.
    receita_rows: [{CODCOMPRADOR, venda, custo, qtd, clientes_pos, fornecedores}];
    devol_map: {codcomprador: valor_devolvido}; custo_dev_map: {cc: custo_da_devolução} (RCA);
    venda_ant_map/custo_ant_map: {cc: valor} do ano ant."""
    venda_ant_map = venda_ant_map or {}
    custo_ant_map = custo_ant_map or {}
    custo_dev_map = custo_dev_map or {}
    linhas = []
    for r in receita_rows:
        cc = int(_n(r.get("CODCOMPRADOR"))) if r.get("CODCOMPRADOR") not in (None, "") else None
        if cc is None:
            continue
        venda_bruta = _n(r.get("venda"))
        custo = _n(r.get("custo"))
        dev = _n(devol_map.get(cc))
        cdev = _n(custo_dev_map.get(cc))
        venda_liq = venda_bruta - dev
        # Alinhamento RCA: a devolução tira o valor de venda da receita E devolve o
        # custo da mercadoria devolvida ao lucro (senão o custo é contado em dobro).
        lucro = venda_liq - (custo - cdev)
        margem = (lucro / venda_liq) if venda_liq else None
        venda_ant = _n(venda_ant_map.get(cc))
        yoy = ((venda_bruta - venda_ant) / venda_ant) if venda_ant > 0 else None
        # lucro do ano anterior (bruto = venda_ant − custo_ant) p/ o ano×ano do lucro
        lucro_ant = venda_ant - _n(custo_ant_map.get(cc))
        yoy_lucro = ((lucro - lucro_ant) / abs(lucro_ant)) if lucro_ant > 0 else None
        linhas.append({
            "codcomprador": cc,
            "comprador": comp_map.get(cc) or f"COMPRADOR {cc}",
            "fornecedores": int(_n(r.get("fornecedores"))),
            "clientes_pos": int(_n(r.get("clientes_pos"))),
            "qtd": _round(_n(r.get("qtd"))),
            "venda_bruta": _round(venda_bruta),
            "devolucao": _round(dev),
            "venda_liquida": _round(venda_liq),
            "lucro_bruto": _round(lucro),
            "margem": _round(margem * 100, 1) if margem is not None else None,
            "venda_ano_ant": _round(venda_ant) if venda_ant else None,
            "yoy": _round(yoy * 100, 1) if yoy is not None else None,
            "lucro_ano_ant": _round(lucro_ant) if lucro_ant else None,
            "yoy_lucro": _round(yoy_lucro * 100, 1) if yoy_lucro is not None else None,
        })
    tot_v = sum(l["venda_liquida"] for l in linhas) or 0
    tot_l = sum(l["lucro_bruto"] for l in linhas) or 0
    for l in linhas:
        l["part_receita"] = _round(l["venda_liquida"] / tot_v * 100, 1) if tot_v else 0
        l["part_lucro"] = _round(l["lucro_bruto"] / tot_l * 100, 1) if tot_l else 0
        if l["lucro_bruto"] < 0:
            l["status_lucro"] = "negativo"
        elif (l["part_lucro"] or 0) >= 30:
            l["status_lucro"] = "alta"
        elif (l["part_lucro"] or 0) >= 8:
            l["status_lucro"] = "boa"
        else:
            l["status_lucro"] = "baixa"
    linhas.sort(key=lambda x: x["lucro_bruto"], reverse=True)
    for i, l in enumerate(linhas, 1):
        l["ranking"] = i
    resumo = {
        "venda_liquida": _round(tot_v), "lucro_bruto": _round(tot_l),
        "margem": _round(tot_l / tot_v * 100, 1) if tot_v else None,
        "clientes_pos": sum(l["clientes_pos"] for l in linhas),
        "devolucao": _round(sum(l["devolucao"] for l in linhas)),
        "n_compradores": len(linhas),
    }
    return {"resumo": resumo, "compradores": linhas}


# ───────────────────────── orçamento de compras (pedido real Winthor) ─────────────────────────
def _cnpj_raiz(v):
    """8 primeiros dígitos do CNPJ (a 'raiz' da empresa) — filiais compartilham a raiz."""
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d[:8] if len(d) >= 8 else ""


def mes_anterior(mes):
    """'2026-08' → '2026-07'. Aceita 'YYYY-MM'; devolve None se não for esse formato."""
    try:
        a, m = str(mes).split("-")
        a, m = int(a), int(m)
    except (ValueError, AttributeError):
        return None
    return f"{a - 1}-12" if m == 1 else f"{a}-{m - 1:02d}"


def validar_pedidos(cab, itens, limite_linhas=100000):
    """O que É pedido, e se está em aberto, decidido pelos ITENS — não pelo cabeçalho (10/2026).

    Achado do pedido 565975 ("tá garrado aí há um tempo", João Victor): o Winthor deixa no banco
    CABEÇALHO SEM ITEM — importação de XML que falhou e foi refeita (o válido era o 565977), ou
    itens apagados — e as telas dele escondem esse pedido. Conferido no Oracle (MULTPEL.PCPEDIDO):
    o cabeçalho existe com 0 linhas em PCITEM; o BI é fiel. Com VLTOTAL = 0 o `recebido` do
    Orçamento nunca virava verdade e ele ficava "atrasado" para sempre.

    A régua é a do próprio Winthor: o pendente que ele mantém em `PCEST[QTPEDIDA]` (e usa na
    sugestão de compra) é Σ(QTPEDIDA − QTENTREGUE) dos itens — bate em 744 de 747 produto×filial
    (27/10/2026). E concorda com o cabeçalho em 1.241 de 1.241 pedidos reais desde 30/04; a única
    divergência era o órfão. Nenhum campo do cabeçalho separa válido de órfão (CONFIRMADO,
    DTLIBERA, ORCAMENTO, DTENTRADAESTOQUE iguais nos dois) — por isso não é "VLTOTAL = 0".

    · pedido SEM item → fora (não é pedido: sai da lista, do comprado e do a entregar);
    · com item → leva `_itens_em_aberto` (algum item com saldo a entregar), que o
      `orcamento_winthor` usa no lugar da conta do cabeçalho. O VALOR segue o do cabeçalho
      (régua da NF, a que o Orçamento mede) — os itens só dizem se existe e se está aberto.

    ⚠️ Sem itens (Winthor fora, base sem PCITEM) ou com a lista no teto do executeQueries, que
    corta em 100 mil linhas SEM AVISAR, devolve o cabeçalho intacto (régua antiga): validar contra
    uma lista truncada tiraria pedidos de verdade do Orçamento, calado."""
    if not itens or len(itens) >= limite_linhas:
        if itens:
            print(f"[pedidos] {len(itens)} linhas de PCITEM — no teto do executeQueries; "
                  "cabeçalhos NÃO validados pelos itens.")
        return cab
    em_aberto = {}
    for r in itens:
        n = int(_n(r.get("NUMPED")))
        em_aberto[n] = em_aberto.get(n, False) or (_n(r.get("qtped")) - _n(r.get("qtentregue")) > 0)
    return [{**r, "_itens_em_aberto": em_aberto[n]} for r in cab
            if (n := int(_n(r.get("NUMPED")))) in em_aberto]


def orcamento_winthor(cab, venda_comp, comp_map, forn_map, mes, comprador="TODOS",
                      pct=0.65, hoje=None, meta_override=None, lead_padrao=10,
                      cnpj_empresa=None, venda_comp_ant=None, arrastar=False,
                      metas_comprador=None, metas_comprador_ant=None):
    """Orçamento de compras a partir do pedido de compra REAL (PCPEDIDO).

    **Modelo "por comprador"** (`metas_comprador`={nome: meta do mês}, supermercado): a meta de cada
    comprador é a que o gestor definiu, não `pct × venda`. `None` (o default, a Multpel) = a régua
    automática de sempre, idêntica. O comprado/aberto não muda nos dois modelos.
    cab: linhas do cabeçalho; venda_comp: {nome_comprador: venda_liq_30d} (p/ a meta);
    comp_map: {matricula:nome}; forn_map: {codfornec: row}; mes: 'YYYY-MM'.
    meta = pct × venda_liq (override manual opcional); realizado = Σ VLTOTAL dos pedidos do mês;
    aberto = pedidos do mês ainda não recebidos (sem DTENTRADAESTOQUE).

    **Mês anterior** (pergunta do diretor em 08/2026: *"se ele estourou o orçamento do mês
    passado, não deveria arrastar o valor para diminuir do mês atual?"*). O mês fechado é sempre
    APURADO e devolvido no resumo (`meta_ant`/`comprado_ant`/`saldo_ant`) — o número aparece na
    tela mesmo com o arraste desligado, porque o problema imediato era ele ser invisível.

    `arrastar=True` desconta o ESTOURO da meta do mês corrente. Fica desligado por default de
    propósito: a meta é `pct × venda dos últimos 30 dias`, ou seja uma régua de FLUXO (repor o
    que girou), não um budget anual. Quem estourou porque a venda subiu seria punido duas vezes.
    Quem estourou por antecipação (lote/oportunidade) tem a mercadoria no estoque e aí o desconto
    é exatamente o controle de capital que se quer — por isso é uma escolha, não um default.

    Só o estouro viaja; SOBRA não vira crédito. Creditar sobra deixaria acumular um mês fraco
    inteiro para estourar o seguinte, que é o oposto do que a régua de fluxo mede.

    `venda_comp_ant`: {comprador: venda_liq_30d} medida no FIM do mês anterior — é a base que
    valia naquele momento. Usar a venda de hoje para reconstruir a meta de ontem daria um estouro
    contra uma meta que nunca existiu. Sem ele, o bloco do mês anterior sai zerado (`meta_ant`
    None) em vez de sair errado.

    `cnpj_empresa`: CNPJ da própria empresa. Pedido cujo FORNECEDOR tem a **mesma raiz de CNPJ**
    é **transferência entre filiais**, não compra (o CD abastecendo as lojas) — fica FORA do
    orçamento (decisão do diretor 07/2026: "não deve contabilizar como compra, pois de fato é
    transferência"). Compara pela raiz (8 dígitos) p/ pegar qualquer filial da mesma empresa,
    e não pelo CODFORNEC, que muda. Os excluídos voltam em `transferencias` — sem isso o valor
    do card cai sem explicação e vira a próxima desconfiança."""
    hoje = hoje or date.today()
    todos = (not comprador or comprador == "TODOS")
    raiz_empresa = _cnpj_raiz(cnpj_empresa)
    m_ant = mes_anterior(mes)
    pedidos = []
    realizado = aberto = 0.0
    realizado_ant = 0.0
    real_ant_c = {}                 # {comprador: comprado no mês anterior}
    tr_n = 0
    tr_valor = 0.0
    for r in cab:
        nome = comp_map.get(int(_n(r.get("CODCOMPRADOR"))))
        if not todos and nome != comprador:
            continue
        dtem = _parse_dt(r.get("DTEMISSAO"))
        forn = forn_map.get(int(_n(r.get("CODFORNEC"))))
        # transferência entre filiais: fornecedor é a própria empresa → não é compra
        if raiz_empresa and _cnpj_raiz((forn or {}).get("CGC")) == raiz_empresa:
            if bool(dtem) and dtem.strftime("%Y-%m") == mes:
                tr_n += 1
                tr_valor += _n(r.get("VLTOTAL"))
            continue
        vlt = _n(r.get("VLTOTAL"))
        vle = _n(r.get("VLENTREGUE"))            # valor já entregue (DTENTRADAESTOQUE é vazio aqui)
        aberto_val = max(0.0, vlt - vle)
        # aberto = algum ITEM com saldo a entregar (`validar_pedidos`, régua do Winthor). Sem a
        # marca (itens indisponíveis) cai na conta do cabeçalho: recebido se o que falta entregar
        # é desprezível (tolera resíduo de centavos).
        if "_itens_em_aberto" in r:
            recebido = not r["_itens_em_aberto"]
        else:
            recebido = vlt > 0 and aberto_val <= max(1.0, vlt * 0.005)
        if recebido:
            aberto_val = 0.0
        mes_do_pedido = dtem.strftime("%Y-%m") if dtem else None
        no_mes = mes_do_pedido == mes
        if no_mes:
            realizado += vlt                     # comprado válido = tudo que foi pedido no mês
            aberto += aberto_val                 # comprometido aberto = ainda não entregue
        elif m_ant and mes_do_pedido == m_ant:
            # mês fechado: mesma régua do corrente (VLTOTAL, transferência já excluída acima)
            realizado_ant += vlt
            real_ant_c[nome or "Sem comprador"] = real_ant_c.get(nome or "Sem comprador", 0.0) + vlt
        # previsão de entrega (HÍBRIDO): usa a DTPREVENT do Winthor quando é previsão REAL
        # (posterior à emissão); senão = data do pedido + lead time do fornecedor (PRAZOENTREGA,
        # ou padrão). Evita marcar como atrasado pedido em que o Winthor só repetiu a emissão.
        dtprev_raw = _parse_dt(r.get("DTPREVENT"))
        lead = _n((forn or {}).get("PRAZOENTREGA"))
        lead = int(lead) if lead > 0 else int(lead_padrao)
        if dtprev_raw and dtem and dtprev_raw > dtem:
            dtprev = dtprev_raw
        elif dtem:
            dtprev = dtem + timedelta(days=lead)
        else:
            dtprev = dtprev_raw
        dias_prev = (dtprev - hoje).days if (dtprev and not recebido) else None
        if recebido:
            status_prazo = "recebido"
        elif dias_prev is None:
            status_prazo = "sem_prev"
        elif dias_prev < 0:
            status_prazo = "atrasado"
        elif dias_prev <= 7:
            status_prazo = "chega_7"
        else:
            status_prazo = "no_prazo"
        pedidos.append({
            "numped": int(_n(r.get("NUMPED"))),
            "data_pedido": dtem.isoformat() if dtem else None,
            "mes": dtem.strftime("%Y-%m") if dtem else None,
            "codfornec": int(_n(r.get("CODFORNEC"))),
            "fornecedor": (forn or {}).get("FORNECEDOR") if forn else None,
            "comprador": nome,
            "valor": _round(vlt),
            "valor_aberto": _round(aberto_val),
            "dt_previsao": dtprev.isoformat() if dtprev else None,
            "dias_para_chegar": dias_prev,
            "status_prazo": status_prazo,
            "recebido": recebido,
        })
    if meta_override is not None and _n(meta_override) > 0:
        meta_base = _n(meta_override)
    elif metas_comprador is not None:
        meta_base = (sum(_n(v) for v in metas_comprador.values()) if todos
                     else _n(metas_comprador.get(comprador)))
    elif todos:
        meta_base = sum(_n(v) for v in venda_comp.values()) * pct
    else:
        meta_base = _n(venda_comp.get(comprador)) * pct

    # ── mês anterior: apurado SEMPRE, descontado só se `arrastar` ──
    def _meta_ant(vc):
        if metas_comprador_ant is not None:
            return (sum(_n(v) for v in metas_comprador_ant.values()) if todos
                    else _n(metas_comprador_ant.get(comprador)))
        if vc is None:
            return None
        return (sum(_n(v) for v in vc.values()) if todos else _n(vc.get(comprador))) * pct

    meta_ant = _meta_ant(venda_comp_ant)
    saldo_ant = (meta_ant - realizado_ant) if meta_ant is not None else None
    # estouro é sempre ≤ 0 (sobra não vira crédito — ver docstring)
    estouro_ant = min(0.0, saldo_ant) if saldo_ant is not None else 0.0
    # piso em zero: meta negativa faria o % consumido explodir e o card mentir de outro jeito.
    # Se o estouro passar da meta do mês, o excedente NÃO se acumula para o mês seguinte —
    # arrastar em cascata transformaria a régua de fluxo num budget anual pela porta dos fundos.
    meta = max(0.0, meta_base + estouro_ant) if arrastar else meta_base
    saldo = meta - realizado
    # quebra por comprador (tabela do Orçamento): meta = venda_liq×pct de cada comprador;
    # comprado/aberto = pedidos do mês. Inclui compradores com venda mas sem pedido.
    # Só na visão "Empresa toda" (TODOS) — com filtro por comprador a quebra não faz sentido.
    agg_c = {}
    for p in (pedidos if todos else []):
        if p["mes"] != mes:
            continue
        nome_c = p["comprador"] or "Sem comprador"
        a = agg_c.setdefault(nome_c, {"comprador": nome_c, "meta": 0.0, "comprado": 0.0, "aberto": 0.0})
        a["comprado"] += _n(p["valor"])
        a["aberto"] += _n(p["valor_aberto"])
    metas_c = (metas_comprador if metas_comprador is not None
               else {n: _n(v) * pct for n, v in (venda_comp or {}).items()})
    for nome_c, v in (metas_c.items() if todos else []):
        a = agg_c.setdefault(nome_c, {"comprador": nome_c, "meta": 0.0, "comprado": 0.0, "aberto": 0.0})
        a["meta"] = _n(v)
    # o comprador que estourou o mês passado e não comprou nada neste ainda precisa aparecer,
    # senão o arraste sumiria justamente com quem ele afeta
    for nome_c in ((real_ant_c if todos else {})):
        agg_c.setdefault(nome_c, {"comprador": nome_c, "meta": 0.0, "comprado": 0.0, "aberto": 0.0})
    por_comprador = []
    for a in agg_c.values():
        if metas_comprador_ant is not None:
            m_a = _n(metas_comprador_ant.get(a["comprador"]))
        else:
            m_a = (_n((venda_comp_ant or {}).get(a["comprador"])) * pct
                   if venda_comp_ant is not None else None)
        c_a = _n(real_ant_c.get(a["comprador"]))
        s_a = (m_a - c_a) if m_a is not None else None
        a["meta_base"] = _round(a["meta"])
        a["meta_ant"] = _round(m_a) if m_a is not None else None
        a["comprado_ant"] = _round(c_a)
        a["saldo_ant"] = _round(s_a) if s_a is not None else None
        if arrastar and s_a is not None:
            a["meta"] = max(0.0, a["meta"] + min(0.0, s_a))
        a["saldo"] = _round(a["meta"] - a["comprado"])
        a["pct_consumido"] = _round(a["comprado"] / a["meta"], 4) if a["meta"] > 0 else None
        a["meta"] = _round(a["meta"]); a["comprado"] = _round(a["comprado"]); a["aberto"] = _round(a["aberto"])
        por_comprador.append(a)
    por_comprador.sort(key=lambda x: (x["meta"] or 0), reverse=True)
    abertos = [p for p in pedidos if not p["recebido"]]
    abertos.sort(key=lambda p: (p["dias_para_chegar"] if p["dias_para_chegar"] is not None else 9999))
    pedidos.sort(key=lambda p: (p["data_pedido"] or ""), reverse=True)
    resumo = {
        "mes": mes, "comprador": comprador, "pct": pct,
        "meta": _round(meta), "comprado": _round(realizado), "aberto": _round(aberto),
        "saldo": _round(saldo),
        "pct_consumido": _round(realizado / meta, 4) if meta > 0 else None,
        "n_pedidos": sum(1 for p in pedidos if p["mes"] == mes),
        "n_abertos": len(abertos),
        "n_atrasados": sum(1 for p in abertos if p["status_prazo"] == "atrasado"),
        "n_chega7": sum(1 for p in abertos if p["status_prazo"] == "chega_7"),
        "valor_aberto": _round(sum(p["valor_aberto"] for p in abertos)),
        "meta_auto": meta_override is None and metas_comprador is None,
        "modelo": "comprador" if metas_comprador is not None else "auto",
        # transferências entre filiais do mês, excluídas do orçamento (front avisa na tela)
        "transf_n": tr_n, "transf_valor": _round(tr_valor),
        # ── mês fechado: informado sempre; só entra na meta se `arrastar` (ver docstring) ──
        "mes_ant": m_ant,
        "meta_ant": _round(meta_ant) if meta_ant is not None else None,
        "comprado_ant": _round(realizado_ant),
        "saldo_ant": _round(saldo_ant) if saldo_ant is not None else None,
        "arrastar": bool(arrastar),
        "meta_base": _round(meta_base),
        "arrasto_aplicado": _round(estouro_ant) if arrastar else 0.0,
    }
    return {"resumo": resumo, "pedidos": pedidos, "abertos": abertos, "por_comprador": por_comprador}


# ───────────────────────── lead time por fornecedor (pedido → entrada) ─────────────────────────
# Faixas do histograma da aba. "0–1 dia" = pedido DIGITADO NA HORA da entrega (o pedido real
# nasceu fora do ERP — telefone/WhatsApp — e foi lançado junto com a NF). Decisão do diretor
# 07/2026: NÃO esconder esses pedidos; a aba mostra os DOIS lead times lado a lado e o
# % na hora vira o medidor do "serviço errado" caindo ao longo do tempo.
FAIXAS_LEADTIME = [("0-1", 0, 1), ("2-3", 2, 3), ("4-7", 4, 7),
                   ("8-15", 8, 15), ("16-30", 16, 30), ("31+", 31, 10**9)]
_LEAD_REAL_MIN = 2      # lead >= 2 dias = pedido digitado ANTES da entrega (lead "real")
_LEAD_MIN_PED = 5       # mínimo de pedidos reais p/ a mediana ser confiável


def leadtime_fornecedores(cab, entrada_rows, forn_map, comp_map, hoje=None,
                          min_ped=_LEAD_MIN_PED, cnpj_empresa=None, comprador=None):
    """Lead time por fornecedor: 1º recebimento (PEDIDO_ENTRADA) − emissão (PCPEDIDO).

    cab: linhas do q_pedido_cab (12m); entrada_rows: linhas do q_pedido_entrada
    (ponte NUMPED→DTENTRADA); forn_map: {codfornec: row PCFORNEC}; comp_map: {matricula: nome}.

    `comprador` (matrícula) recorta a base ANTES de agregar. Precisa ser aqui e não no cliente:
    `mediana_real` é mediana de PEDIDOS, e filtrar as linhas prontas daria mediana de medianas —
    número diferente, silenciosamente. Fornecedor sem CODCOMPRADOR no cadastro fica fora do
    recorte (não tem a quem pertencer), como já acontece nas demais telas por comprador.

    Dois lead times por fornecedor (validado com o diretor 07/2026):
    - lead_todos = MÉDIA de TODOS os pedidos recebidos (inclui digitado na hora). Média, não
      mediana: com >50% de pedidos "na hora" a mediana colapsa pra 0 e vira número binário;
      a média pondera cada pedido e a distância até o lead_real mede a distorção do processo.
    - lead_real  = MEDIANA só dos pedidos com lead >= 2d (>= min_ped pedidos, senão None
      = "sem lead confiável" e o PRAZOENTREGA manual segue valendo como fallback). Mediana
      aqui de propósito: é o número de planejamento, imune às caudas de 100+ dias.
    Transferência entre filiais (raiz de CNPJ da empresa) fica fora — não é fornecedor.
    Lead negativo (NF antes do pedido) é descartado das medianas e contado no resumo."""
    hoje = hoje or date.today()
    raiz_empresa = _cnpj_raiz(cnpj_empresa)
    comprador = int(_n(comprador)) or None
    entrada = {}
    for r in entrada_rows or []:
        numped = int(_n(r.get("NUMPED")))
        dt = _parse_dt(r.get("DTENTRADA"))
        if numped and dt:
            entrada[numped] = dt

    por_forn = {}                     # {codfornec: [lead, ...]}
    n_analisados = n_transfer = n_sem_entrada = n_negativos = 0
    faixas = {nome: 0 for nome, *_ in FAIXAS_LEADTIME}
    for r in cab:
        cod = int(_n(r.get("CODFORNEC")))
        forn = forn_map.get(cod)
        if raiz_empresa and _cnpj_raiz((forn or {}).get("CGC")) == raiz_empresa:
            n_transfer += 1
            continue
        # recorte por comprador: sai da base, não do resultado (ver docstring)
        if comprador and int(_n((forn or {}).get("CODCOMPRADOR"))) != comprador:
            continue
        emis = _parse_dt(r.get("DTEMISSAO"))
        ent = entrada.get(int(_n(r.get("NUMPED"))))
        if not emis or not ent:
            n_sem_entrada += 1        # aberto (ainda sem NF) ou fora da ponte
            continue
        lead = (ent - emis).days
        if lead < 0:
            n_negativos += 1
            continue
        n_analisados += 1
        por_forn.setdefault(cod, []).append(lead)
        for nome, lo, hi in FAIXAS_LEADTIME:
            if lo <= lead <= hi:
                faixas[nome] += 1
                break

    linhas = []
    for cod, leads in por_forn.items():
        forn = forn_map.get(cod) or {}
        reais = [l for l in leads if l >= _LEAD_REAL_MIN]
        confiavel = len(reais) >= int(min_ped)
        lead_real = _round(statistics.median(reais), 1) if confiavel else None
        prazo = _n(forn.get("PRAZOENTREGA"))
        prazo = int(prazo) if prazo > 0 else None
        codcomp = int(_n(forn.get("CODCOMPRADOR"))) or None
        na_hora = sum(1 for l in leads if l < _LEAD_REAL_MIN)
        linhas.append({
            "codfornec": cod,
            "fornecedor": forn.get("FORNECEDOR") or f"FORN {cod}",
            "codcomprador": codcomp,
            "comprador": comp_map.get(codcomp) if codcomp else None,
            "n": len(leads),
            "na_hora": na_hora,
            "pct_na_hora": _round(100.0 * na_hora / len(leads), 1),
            "lead_todos": _round(statistics.mean(leads), 1),
            "lead_real": lead_real,
            "n_reais": len(reais),
            "confiavel": confiavel,
            "prazo_manual": prazo,
            # Δ = manual − real: positivo grande = cadastro inflado (estoque de segurança
            # desnecessário / capital parado); negativo = prazo otimista (risco de ruptura).
            "delta": _round(prazo - lead_real, 1) if (prazo is not None and lead_real is not None) else None,
        })
    linhas.sort(key=lambda x: -x["n"])

    todos_leads = [l for ls in por_forn.values() for l in ls]
    reais_glob = [l for l in todos_leads if l >= _LEAD_REAL_MIN]
    resumo = {
        "n_pedidos": n_analisados,
        "n_sem_entrada": n_sem_entrada,
        "n_transfer": n_transfer,
        "n_negativos": n_negativos,
        "pct_na_hora": _round(100.0 * sum(1 for l in todos_leads if l < _LEAD_REAL_MIN)
                              / len(todos_leads), 1) if todos_leads else None,
        "media_todos": _round(statistics.mean(todos_leads), 1) if todos_leads else None,
        "mediana_real": _round(statistics.median(reais_glob), 1) if reais_glob else None,
        "n_fornec": len(linhas),
        "n_confiavel": sum(1 for l in linhas if l["confiavel"]),
        # cadastro defasado = |Δ| >= 3 dias entre o prazo manual e o lead real
        "n_defasados": sum(1 for l in linhas if l["delta"] is not None and abs(l["delta"]) >= 3),
    }
    return {"resumo": resumo,
            "faixas": [{"faixa": nome, "qtd": faixas[nome]} for nome, *_ in FAIXAS_LEADTIME],
            "fornecedores": linhas}


def _trimestre(d):
    return f"{d.year}-T{(d.month - 1) // 3 + 1}"


def leadtime_detalhe(cab, entrada_rows, codfornec, forn_map, comp_map, hoje=None,
                     min_ped=_LEAD_MIN_PED):
    """Drill da aba Lead time: TUDO que compõe o número de UM fornecedor (auditoria).

    Devolve: stats (o resumo da linha + p90/min/max/valores), pedidos (um a um, com as
    duas datas, lead, valor e se contou na mediana — inclui os ABERTOS e os negativos,
    nada escondido), trimestres (lead real + % na hora ao longo do tempo — o medidor do
    processo melhorando), faixas (histograma local) e promessa (DTPREVENT × entrada real,
    mesma regra híbrida do Orçamento: só conta previsão REAL, posterior à emissão —
    quando o Winthor repete emissão+1 é preenchimento automático, não promessa)."""
    hoje = hoje or date.today()
    codfornec = int(codfornec)
    forn = forn_map.get(codfornec) or {}
    entrada = {}
    for r in entrada_rows or []:
        numped = int(_n(r.get("NUMPED")))
        dt = _parse_dt(r.get("DTENTRADA"))
        if numped and dt:
            entrada[numped] = dt

    pedidos = []
    leads = []                      # só os válidos (>= 0), p/ stats
    tri_agg = {}                    # {tri: [leads]}
    faixas = {nome: 0 for nome, *_ in FAIXAS_LEADTIME}
    prom_aval = prom_prazo = prom_auto = 0
    atrasos_prom = []
    valor_12m = valor_aberto = 0.0
    for r in cab:
        if int(_n(r.get("CODFORNEC"))) != codfornec:
            continue
        emis = _parse_dt(r.get("DTEMISSAO"))
        if not emis:
            continue
        numped = int(_n(r.get("NUMPED")))
        ent = entrada.get(numped)
        vlt = _n(r.get("VLTOTAL"))
        vle = _n(r.get("VLENTREGUE"))
        valor_12m += vlt
        dtprev = _parse_dt(r.get("DTPREVENT"))
        # promessa de verdade = mais de 1 dia após a emissão. Mais rígido que o híbrido do
        # Orçamento (> emissão) de propósito: nesta base o Winthor preenche DTPREVENT
        # automaticamente com emissão+1 (validado 07/2026), o que não é promessa nenhuma.
        prev_real = bool(dtprev and (dtprev - emis).days > 1)
        p = {"numped": numped,
             "codfilial": str(r.get("CODFILIAL") or "").strip() or None,
             "emissao": emis.isoformat(),
             "entrada": ent.isoformat() if ent else None,
             "lead": None, "valor": _round(vlt),
             "dtprevent": dtprev.isoformat() if prev_real else None,
             "atraso_promessa": None}
        if not ent:
            aberto_val = max(0.0, vlt - vle)
            valor_aberto += aberto_val
            p["tipo"] = "aberto"
            p["dias_aberto"] = (hoje - emis).days
            p["atrasado"] = bool(prev_real and hoje > dtprev)
        else:
            lead = (ent - emis).days
            p["lead"] = lead
            if lead < 0:
                p["tipo"] = "negativo"               # NF antes do pedido — dado sujo, fora da mediana
            else:
                p["tipo"] = "real" if lead >= _LEAD_REAL_MIN else "na_hora"
                leads.append(lead)
                tri_agg.setdefault(_trimestre(emis), []).append(lead)
                for nome, lo, hi in FAIXAS_LEADTIME:
                    if lo <= lead <= hi:
                        faixas[nome] += 1
                        break
                if prev_real:
                    prom_aval += 1
                    if ent <= dtprev:
                        prom_prazo += 1
                    else:
                        atrasos_prom.append((ent - dtprev).days)
                        p["atraso_promessa"] = (ent - dtprev).days
                elif dtprev:
                    prom_auto += 1
        pedidos.append(p)
    pedidos.sort(key=lambda p: p["emissao"], reverse=True)

    reais = sorted(l for l in leads if l >= _LEAD_REAL_MIN)
    confiavel = len(reais) >= int(min_ped)
    lead_real = _round(statistics.median(reais), 1) if confiavel else None
    prazo = _n(forn.get("PRAZOENTREGA"))
    prazo = int(prazo) if prazo > 0 else None
    codcomp = int(_n(forn.get("CODCOMPRADOR"))) or None
    na_hora = sum(1 for l in leads if l < _LEAD_REAL_MIN)
    stats = {
        "codfornec": codfornec,
        "fornecedor": forn.get("FORNECEDOR") or f"FORN {codfornec}",
        "comprador": comp_map.get(codcomp) if codcomp else None,
        "n": len(leads), "na_hora": na_hora,
        "pct_na_hora": _round(100.0 * na_hora / len(leads), 1) if leads else None,
        "lead_todos": _round(statistics.mean(leads), 1) if leads else None,   # média (regra da aba)
        "lead_real": lead_real, "n_reais": len(reais), "confiavel": confiavel,
        "prazo_manual": prazo,
        "delta": _round(prazo - lead_real, 1) if (prazo is not None and lead_real is not None) else None,
        "lead_min": reais[0] if reais else None,
        "lead_max": reais[-1] if reais else None,
        "lead_p90": reais[int(len(reais) * 0.9)] if len(reais) > 3 else (reais[-1] if reais else None),
        "valor_12m": _round(valor_12m),
        "n_abertos": sum(1 for p in pedidos if p["tipo"] == "aberto"),
        "valor_aberto": _round(valor_aberto),
        "n_negativos": sum(1 for p in pedidos if p["tipo"] == "negativo"),
    }
    trimestres = []
    for tri in sorted(tri_agg):
        ls = tri_agg[tri]
        rs = [l for l in ls if l >= _LEAD_REAL_MIN]
        trimestres.append({
            "tri": tri, "n": len(ls),
            "pct_na_hora": _round(100.0 * sum(1 for l in ls if l < _LEAD_REAL_MIN) / len(ls), 1),
            "lead_real": _round(statistics.median(rs), 1) if rs else None,
        })
    promessa = {
        "n_avaliaveis": prom_aval,                   # entregues COM promessa real de data
        "n_auto": prom_auto,                         # DTPREVENT automática (emissão+1) — fora
        "pct_no_prazo": _round(100.0 * prom_prazo / prom_aval, 1) if prom_aval else None,
        "atraso_medio": _round(sum(atrasos_prom) / len(atrasos_prom), 1) if atrasos_prom else None,
    }
    return {"stats": stats, "pedidos": pedidos, "trimestres": trimestres,
            "faixas": [{"faixa": nome, "qtd": faixas[nome]} for nome, *_ in FAIXAS_LEADTIME],
            "promessa": promessa}


# ───────────────────────── verbas de fornecedor (rotina 1801) ─────────────────────────
# Nomes das contas do 1826 (o PCCONTA do dataset é escopado na 200042 e não cobre estas).
CONTAS_VERBA = {250009: "Rebaixa de custo", 250008: "Conta corrente",
                200013: "Premiações e campanhas", 200042: "Perda validade"}
_VERBA_COMPRA_MIN_ALERTA = 300000   # compra 12m acima disso sem verba nenhuma → alerta
_VERBA_IDADE_PARADA = 120           # saldo em aberto há mais que isso = "parado" (crítico)


def _verbas_prep(verbas, aplic_rows):
    """Normaliza: exclui canceladas (DTCANCEL) e estornos (DTESTORNO); calcula aplicado e
    saldo por verba. Devolve (válidas, n_cancel, aplicações_válidas, n_estornos)."""
    apl_por_verba = {}
    apl_validas = []
    n_estornos = 0
    for a in aplic_rows or []:
        if a.get("DTESTORNO"):
            n_estornos += 1
            continue
        nv = int(_n(a.get("NUMVERBA")))
        apl_por_verba[nv] = apl_por_verba.get(nv, 0.0) + _n(a.get("VLAPLIC"))
        apl_validas.append(a)
    out = []
    n_cancel = 0
    for v in verbas or []:
        if v.get("DTCANCEL"):
            n_cancel += 1
            continue
        nv = int(_n(v.get("NUMVERBA")))
        valor = _n(v.get("VALOR"))
        aplicado = apl_por_verba.get(nv, 0.0)
        out.append({**v, "_nv": nv, "_valor": valor, "_aplicado": aplicado,
                    "_saldo": valor - aplicado,
                    "_emis": _parse_dt(v.get("DTEMISSAO")),
                    "_venc": _parse_dt(v.get("DTVENC")),
                    "_forn": int(_n(v.get("CODFORNEC")))})
    return out, n_cancel, apl_validas, n_estornos


def verbas_fornecedores(verbas, aplic_rows, forn_map, comp_map, compras_map=None,
                        lead_map=None, hoje=None, cnpj_empresa=None,
                        compra_min_alerta=_VERBA_COMPRA_MIN_ALERTA, comprador=None,
                        fornec=None):
    """Visão Verbas: negociado × aplicado × saldo por fornecedor + consolidados.

    verbas/aplic_rows: linhas cruas de PCVERBA/PCAPLICVERBA (2024+); compras_map:
    {codfornec: compra_12m} (do cab de pedidos do lead time, transferências já fora);
    lead_map: {codfornec: lead_real} — fecha o TRIPÉ (compra × lead × verba).

    Regras (validadas contra o relatório 1826, BOMBRIL centavo a centavo no recorte 2024+):
    - cancelada (DTCANCEL) e estorno (DTESTORNO) ficam fora;
    - saldo a aplicar = VALOR − Σ aplicações (posição ATUAL, qualquer emissão — saldo é
      estoque, não fluxo; DTQUITACAO é campo morto nesta base, o status vem do saldo);
    - negociado/aplicado do placar = últimos 12 MESES (casa com a compra 12m do %V/C);
    - fornecedor entra no placar se tem verba 12m OU saldo em aberto (saldo antigo não some);
    - compra alta sem verba nenhuma → lista de alerta (o argumento de negociação).

    `comprador` (matrícula) e `fornec` (CODFORNEC) recortam a base ANTES de agregar, para que o
    resumo (cards), o gráfico mensal e o "por conta" falem do mesmo universo que a tabela —
    filtrar só as linhas prontas deixaria os totais no valor da empresa inteira. Fornecedor sem
    CODCOMPRADOR no cadastro fica fora do recorte por comprador.

    ⚠️ Os dois COMPÕEM (interseção): comprador X olhando o fornecedor Y vê Y só se Y for dele.
    O `fornec` nasceu em 08/2026 porque a tela filtrava fornecedor só no cliente: com a RAZZO
    selecionada, a tabela mostrava 1 fornecedor e o gráfico ao lado seguia somando a empresa
    inteira (a barra de julho dizia ~R$ 40k onde a verba da RAZZO era R$ 10.054,80) — o MESMO
    defeito que motivou o recorte por comprador vir para cá."""
    hoje = hoje or date.today()
    corte_12m = hoje - timedelta(days=365)
    raiz_empresa = _cnpj_raiz(cnpj_empresa)
    comprador = int(_n(comprador)) or None
    fornec = int(_n(fornec)) or None
    V, n_cancel, apl_validas, n_estornos = _verbas_prep(verbas, aplic_rows)
    V = [v for v in V if not (raiz_empresa
                              and _cnpj_raiz((forn_map.get(v["_forn"]) or {}).get("CGC")) == raiz_empresa)]
    # Escopo = interseção dos filtros ativos, aplicada UMA vez. `None` = sem recorte (universo
    # inteiro); conjunto vazio = recorte que não casa com nada, e aí a tela sai vazia de propósito
    # — diferente de "sem filtro", que é o que um `if escopo:` faria por engano.
    escopo = None
    if comprador:
        escopo = {cod for cod, f in (forn_map or {}).items()
                  if int(_n((f or {}).get("CODCOMPRADOR"))) == comprador}
    if fornec:
        escopo = {fornec} if escopo is None else (escopo & {fornec})
    if escopo is not None:
        V = [v for v in V if v["_forn"] in escopo]
        # as APLICAÇÕES também: elas alimentam o "Aplicado 12m" e o gráfico mensal, que ficariam
        # no valor da empresa inteira ao lado de um negociado já recortado — o pior dos mundos.
        # A ponte é NUMVERBA → CODFORNEC sobre as verbas CRUAS (inclui canceladas, como no global).
        nv_forn = {int(_n(v.get("NUMVERBA"))): int(_n(v.get("CODFORNEC"))) for v in (verbas or [])}
        apl_validas = [a for a in apl_validas
                       if nv_forn.get(int(_n(a.get("NUMVERBA")))) in escopo]
        compras_map = {cod: val for cod, val in (compras_map or {}).items() if cod in escopo}

    # por fornecedor
    agg = {}
    for v in V:
        a = agg.setdefault(v["_forn"], {"n": 0, "neg": 0.0, "apl": 0.0,
                                        "saldo": 0.0, "idade_max": None})
        if v["_emis"] and v["_emis"] >= corte_12m:
            a["n"] += 1
            a["neg"] += v["_valor"]
            a["apl"] += min(v["_aplicado"], v["_valor"]) if v["_valor"] else v["_aplicado"]
        if v["_saldo"] > 0.01:
            a["saldo"] += v["_saldo"]
            if v["_emis"]:
                idade = (hoje - v["_emis"]).days
                a["idade_max"] = max(a["idade_max"] or 0, idade)

    compras_map = compras_map or {}
    lead_map = lead_map or {}
    linhas = []
    for cod, a in agg.items():
        if a["n"] == 0 and a["saldo"] <= 0.01:
            continue
        f = forn_map.get(cod) or {}
        codcomp = int(_n(f.get("CODCOMPRADOR"))) or None
        compra = _n(compras_map.get(cod))
        linhas.append({
            "codfornec": cod,
            "fornecedor": f.get("FORNECEDOR") or f"FORN {cod}",
            "codcomprador": codcomp,
            "comprador": comp_map.get(codcomp) if codcomp else None,
            "n_verbas": a["n"],
            "negociado": _round(a["neg"]),
            "aplicado": _round(a["apl"]),
            "saldo": _round(a["saldo"]),
            "idade_saldo": a["idade_max"],
            "compra_12m": _round(compra),
            "pct_vc": _round(100.0 * a["neg"] / compra, 1) if (compra > 0 and a["neg"] > 0) else None,
            "lead_real": lead_map.get(cod),
        })
    linhas.sort(key=lambda x: -x["negociado"])

    # grandes compradores sem verba nenhuma (nem 12m, nem saldo)
    com_verba = set(agg)
    grandes = []
    for cod, compra in compras_map.items():
        if cod in com_verba or _n(compra) < compra_min_alerta:
            continue
        f = forn_map.get(cod) or {}
        codcomp = int(_n(f.get("CODCOMPRADOR"))) or None
        grandes.append({"codfornec": cod, "fornecedor": f.get("FORNECEDOR") or f"FORN {cod}",
                        "codcomprador": codcomp,
                        "comprador": comp_map.get(codcomp) if codcomp else None,
                        "compra_12m": _round(_n(compra))})
    grandes.sort(key=lambda x: -x["compra_12m"])

    # ── por conta e evolução mensal: MESMA janela dos cards (12m) ──
    # ⚠️ INVARIANTE DA PÁGINA: `negociado_12m` do card = Σ coluna Negociado da tabela
    # = Σ barras azuis do gráfico = Σ do "por conta". Um número, quatro lugares.
    # Até 08/2026 os dois últimos somavam a base inteira (2024+) e não fechavam com nada:
    # medido no BI, o "por conta" da empresa dava R$ 2.137.441 contra R$ 819.002 do card
    # (2,6×) e o gráfico dava R$ 915.676. O rodapé da aba já prometia "negociado/aplicado =
    # últimos 12 meses" — eram estes dois que não cumpriam.
    # O SALDO é exceção proposital e continua sendo POSIÇÃO (qualquer emissão): saldo é
    # estoque, não fluxo — verba velha em aberto não pode sumir por causa da janela.
    por_conta = {}
    for v in V:
        c = int(_n(v.get("CODCONTA")))
        pc = por_conta.setdefault(c, {"codconta": c, "conta": CONTAS_VERBA.get(c, f"Conta {c}"),
                                      "n": 0, "negociado": 0.0, "saldo": 0.0})
        if v["_emis"] and v["_emis"] >= corte_12m:
            pc["n"] += 1
            pc["negociado"] += v["_valor"]
        pc["saldo"] += v["_saldo"] if v["_saldo"] > 0.01 else 0.0
    contas = sorted(({**c, "negociado": _round(c["negociado"]), "saldo": _round(c["saldo"])}
                     for c in por_conta.values()
                     # conta só com verba antiga já aplicada não vira linha de zeros
                     if c["negociado"] > 0 or c["saldo"] > 0.01),
                    key=lambda x: -x["negociado"])

    # ⚠️ O eixo é de CALENDÁRIO, montado a partir do PERÍODO — não dos dados. A 1ª versão
    # listava os 14 meses QUE TIVERAM MOVIMENTO: mês sem verba não existia, e o Chart.js
    # desenhava as barras coladas como se fossem consecutivas. Na RAZZO isso virou 27 meses
    # de calendário em 14 barras (13 escondidos) — 96% dos fornecedores têm buraco, então
    # o defeito aparecia em quase todo filtro. Mês zerado é INFORMAÇÃO num gráfico de verba.
    neg_mes, apl_mes = {}, {}
    for v in V:
        if v["_emis"] and v["_emis"] >= corte_12m:
            m = v["_emis"].strftime("%Y-%m")
            neg_mes[m] = neg_mes.get(m, 0.0) + v["_valor"]
    for a in apl_validas:
        d = _parse_dt(a.get("DTAPLIC"))
        if d and d >= corte_12m:
            m = d.strftime("%Y-%m")
            apl_mes[m] = apl_mes.get(m, 0.0) + _n(a.get("VLAPLIC"))
    meses, _m = [], date(corte_12m.year, corte_12m.month, 1)
    while _m <= hoje:
        k = _m.strftime("%Y-%m")
        # ⚠️ AS DUAS PONTAS são parciais, e as duas precisam avisar:
        # · a 1ª porque a janela são 365 DIAS corridos e começa no meio do mês (medido:
        #   R$ 13.019,12 emitidos antes do dia do corte ficam de fora);
        # · a ÚLTIMA porque o mês corrente ainda está correndo — em 09/08 ela tinha 9 de 31
        #   dias e R$ 2.970 contra R$ 63.261 de julho, o que se lê como desabamento da
        #   negociação quando é só o mês pela metade.
        # Número que parece um fato sem ser comparável é o mesmo defeito das duas vezes.
        _ult = calendar.monthrange(_m.year, _m.month)[1]
        _ini = corte_12m.day if k == corte_12m.strftime("%Y-%m") else 1
        _fim = hoje.day if k == hoje.strftime("%Y-%m") else _ult
        _cob = max(0, _fim - _ini + 1)
        meses.append({
            "mes": k,
            "negociado": _round(neg_mes.get(k, 0.0)),
            "aplicado": _round(apl_mes.get(k, 0.0)),
            "dias_cobertos": _cob,
            "dias_mes": _ult,
            "parcial": _cob < _ult,
        })
        _m = date(_m.year + (_m.month == 12), (_m.month % 12) + 1, 1)

    abertas = [v for v in V if v["_saldo"] > 0.01]
    idades = [(hoje - v["_emis"]).days for v in abertas if v["_emis"]]
    neg_12m = sum(v["_valor"] for v in V if v["_emis"] and v["_emis"] >= corte_12m)
    apl_12m = sum(_n(a.get("VLAPLIC")) for a in apl_validas
                  if (_parse_dt(a.get("DTAPLIC")) or date.min) >= corte_12m)
    resumo = {
        "saldo_aberto": _round(sum(v["_saldo"] for v in abertas)),
        "n_abertas": len(abertas),
        "saldo_vencido": _round(sum(v["_saldo"] for v in abertas
                                    if v["_venc"] and v["_venc"] < hoje)),
        "idade_mediana": _round(statistics.median(idades), 0) if idades else None,
        "idade_max": max(idades) if idades else None,
        "negociado_12m": _round(neg_12m),
        "aplicado_12m": _round(apl_12m),
        "n_verbas_12m": sum(1 for v in V if v["_emis"] and v["_emis"] >= corte_12m),
        "n_cancel": n_cancel,
        "n_estornos": n_estornos,
        "n_fornec": len(linhas),
        "n_grandes_sem_verba": len(grandes),
        "compra_min_alerta": compra_min_alerta,
    }
    return {"resumo": resumo, "contas": contas, "meses": meses,
            "fornecedores": linhas, "grandes_sem_verba": grandes[:10]}


def verbas_detalhe(verbas, aplic_rows, codfornec, hoje=None):
    """Drill da aba Verbas: as verbas de UM fornecedor, uma a uma (auditoria) — número,
    campanha (REFERENCIA), conta, valor × aplicado × saldo, idade e aplicações."""
    hoje = hoje or date.today()
    codfornec = int(codfornec)
    V, _, apl_validas, _ = _verbas_prep(verbas, aplic_rows)
    apls = {}
    for a in apl_validas:
        nv = int(_n(a.get("NUMVERBA")))
        d = _parse_dt(a.get("DTAPLIC"))
        st = apls.setdefault(nv, {"n": 0, "ult": None})
        st["n"] += 1
        if d and (st["ult"] is None or d > st["ult"]):
            st["ult"] = d
    linhas = []
    tot_neg = tot_apl = tot_saldo = 0.0
    for v in V:
        if v["_forn"] != codfornec:
            continue
        saldo = v["_saldo"] if v["_saldo"] > 0.01 else 0.0
        tot_neg += v["_valor"]
        tot_apl += min(v["_aplicado"], v["_valor"]) if v["_valor"] else v["_aplicado"]
        tot_saldo += saldo
        ap = apls.get(v["_nv"], {"n": 0, "ult": None})
        c = int(_n(v.get("CODCONTA")))
        linhas.append({
            "numverba": v["_nv"],
            "emissao": v["_emis"].isoformat() if v["_emis"] else None,
            "venc": v["_venc"].isoformat() if v["_venc"] else None,
            "codconta": c, "conta": CONTAS_VERBA.get(c, f"Conta {c}"),
            "campanha": (v.get("REFERENCIA") or "").strip() or None,
            "formapgto": v.get("FORMAPGTO"),
            "valor": _round(v["_valor"]),
            "aplicado": _round(v["_aplicado"]),
            "saldo": _round(saldo),
            "idade_saldo": (hoje - v["_emis"]).days if (saldo > 0 and v["_emis"]) else None,
            "n_aplic": ap["n"],
            "ult_aplic": ap["ult"].isoformat() if ap["ult"] else None,
        })
    linhas.sort(key=lambda x: x["emissao"] or "", reverse=True)
    stats = {"codfornec": codfornec, "n_verbas": len(linhas),
             "negociado": _round(tot_neg), "aplicado": _round(tot_apl),
             "saldo": _round(tot_saldo),
             "n_abertas": sum(1 for l in linhas if l["saldo"] > 0)}
    return {"stats": stats, "verbas": linhas}


# ───────────────────────── resumos gerenciais (painel do diretor) ─────────────────────────
_FX_VALIDADE = [("0 a 15 dias", 0, 15, "URGENTE"), ("16 a 30 dias", 16, 30, "ALTO"),
                ("31 a 60 dias", 31, 60, "ATENCAO"), ("61 a 90 dias", 61, 90, "BAIXO"),
                ("Acima de 90 dias", 91, 10**9, "OK")]
_FX_COBERTURA = [("0 a 30 dias", 0, 30, "RISCO RUPTURA"), ("31 a 60 dias", 31, 60, "OK"),
                 ("61 a 90 dias", 61, 90, "ATENCAO"), ("91 a 120 dias", 91, 120, "URGENTE"),
                 ("Acima de 120 dias", 121, 10**9, "CRITICO")]


def resumo_validade(lotes, produtos_idx, hoje=None):
    """Bloco 'Itens a vencer por faixa de validade' (RELATORIO GERENCIAL do diretor).
    Consolida os lotes por (CODPROD, DTVAL) e classifica por dias até vencer.
    valor = qt consolidada × custo do produto. Devolve {faixas:[...], total:{...}}."""
    hoje = hoje or date.today()
    agg = {}
    for r in lotes:
        cod = int(_n(r.get("CODPROD")))
        dtval = _parse_dt(r.get("DTVAL"))
        if not dtval:
            continue
        agg[(cod, dtval)] = agg.get((cod, dtval), 0.0) + _n(r.get("qt"))
    faixas = []
    tot_itens = 0
    tot_valor = 0.0
    buckets = {nome: [0, 0.0] for nome, *_ in _FX_VALIDADE}
    for (cod, dtval), qt in agg.items():
        dias = (dtval - hoje).days
        custo = (produtos_idx.get(cod) or {}).get("custo_unit") or 0
        for nome, lo, hi, _status in _FX_VALIDADE:
            if lo <= dias <= hi:
                buckets[nome][0] += 1
                buckets[nome][1] += qt * custo
                break
    for nome, lo, hi, status in _FX_VALIDADE:
        n, v = buckets[nome]
        tot_itens += n
        tot_valor += v
        faixas.append({"faixa": nome, "itens": n, "valor": _round(v), "status": status})
    for f in faixas:
        f["perc"] = _round(f["itens"] / tot_itens, 4) if tot_itens else 0
    return {"faixas": faixas,
            "total": {"itens": tot_itens, "valor": _round(tot_valor)}}


def resumo_cobertura(produtos):
    """Bloco 'Cobertura de estoque por faixa de dias' (RELATORIO GERENCIAL do diretor).
    Cobertura no critério dele: giro<=0 → 9999; senão ceil(qtdisp/giro_dia); qtdisp<=0 → 0.
    valor = p['valor'] (já com piso zero). Devolve {faixas:[...], total:{...}}.

    ⚠️ Lê o `cobertura_dias` do produto — NÃO refaz a conta. O dict guarda o `giro_dia` já
    arredondado a 3 casas, e refazer `ceil(qtdisp ÷ giro_dia)` com ele empurra uma faixa acima o
    item que pousa exatamente em 30/60/90/120 dias (estoque 3 ÷ 0,0333 = 90 → ÷ 0,033 = 91). Medido
    no BI em 28/10/2026 (comprador 47): 74 itens trocavam de faixa e o 121+ dizia R$ 1.309.238,90
    aqui contra R$ 1.304.903,82 na aba Cobertura (achado do João). Mesma correção do card "Em risco"
    (`resumo_estoque_ideal`, 789 × 791)."""
    buckets = {nome: [0, 0.0] for nome, *_ in _FX_COBERTURA}
    tot_prod = 0
    tot_valor = 0.0
    for p in produtos:
        cob = p.get("cobertura_dias")
        if cob is None:   # produto montado fora do construir_produtos (teste/fixture antiga)
            giro_dia = p.get("giro_dia") or 0
            qtdisp = p.get("qtdisp") or 0
            cob = cobertura_dias_oficial(qtdisp, giro_dia)
        for nome, lo, hi, _status in _FX_COBERTURA:
            if lo <= cob <= hi:
                buckets[nome][0] += 1
                buckets[nome][1] += (p.get("valor") or 0)
                break
    faixas = []
    for nome, lo, hi, status in _FX_COBERTURA:
        n, v = buckets[nome]
        tot_prod += n
        tot_valor += v
        faixas.append({"faixa": nome, "produtos": n, "valor": _round(v), "status": status})
    for f in faixas:
        f["perc"] = _round(f["produtos"] / tot_prod, 4) if tot_prod else 0
    return {"faixas": faixas,
            "total": {"produtos": tot_prod, "valor": _round(tot_valor)}}


def resumo_ruptura(produtos):
    """Bloco 'Ruptura de produtos' (RELATORIO GERENCIAL). Critério oficial do diretor:
    estoque ≤ 0 e giro mensal > 0. % sobre o universo construído (revenda com posição).
    venda_perdida = giro_mes × custo dos itens em ruptura (o "valor" da ruptura — o antigo
    "valor de estoque" era sempre ~0, pois item em ruptura tem estoque ≤ 0)."""
    total = len(produtos)
    rup = [p for p in produtos if (p.get("qtdisp") or 0) <= 0 and (p.get("giro_dia") or 0) > 0]
    return {
        "itens": len(rup),
        "total": total,
        "perc": _round(len(rup) / total, 4) if total else 0,
        "venda_perdida": _round(sum((p.get("venda_perdida") or 0) for p in rup)),
        "valor": _round(sum(p.get("valor") or 0 for p in rup)),  # mantido p/ compat (≈0)
        "criterio": "ESTOQUE <= 0 E GIRO MENSAL > 0",
    }


def regua_estoque_ideal(params):
    """(limiar_dias, meta_pct) do 'Estoque ideal' a partir dos params (⚙ Parâmetros).

    Os dois chegam pela querystring, então clampa aqui — é a única porta:
    • limiar 0/vazio/lixo → volta ao default 45. Zero faria TODO item virar "ideal" e o painel
      passaria a dizer 100% sempre (mentira silenciosa, o pior tipo).
    • meta viaja em % (0-100) porque é assim que o campo da tela é natural; o resumo recebe
      FRAÇÃO. Fora da faixa satura em 0/1 — meta 0 é válida (nunca alerta), 100 exige tudo.
    """
    lim = int(_n((params or {}).get("ideal_dias")) or DEFAULTS["ideal_dias"])
    meta = _n((params or {}).get("ideal_meta_pct"))
    return max(1, lim), min(1.0, max(0.0, meta / 100.0))


def resumo_estoque_ideal(produtos, limiar_dias=45, meta_pct=0.90):
    """Cobertura MÍNIMA de estoque (pedido do diretor) — % de SKUs por faixa de cobertura.
    `limiar_dias` = MÍNIMO de dias para o item contar como ideal (fronteira inclusiva):
    • Em risco  = giro > 0 e cobertura < `limiar_dias` (≤44d)
    • Ideal     = giro > 0 e cobertura ≥ `limiar_dias` (45d+)
    A fronteira é inclusiva de propósito (ajuste 07/2026): o item que pousa EXATAMENTE no limiar
    atingiu a meta — contá-lo como "em risco" punia justamente quem comprou certo (28 SKUs pousavam
    exatamente em 45d, ~2× os dias vizinhos). O default 45 nasceu de coincidir com o alvo de compra
    (`cobertura_total`), mas os dois são INDEPENDENTES: desde 07/2026 o limiar é o parâmetro
    `ideal_dias` (⚙ Parâmetros) e pode ser calibrado sem mexer na sugestão de compra.
    • Sem giro  = giro ≤ 0 (reportado à parte; NÃO entra no % ideal p/ não distorcer)
    O % ideal é medido só sobre os itens QUE GIRAM (base da 'cobertura mínima'); o gatilho de
    alerta dispara quando ideal% < `meta_pct` (90%). Cobertura na regra oficial da planilha.

    ⚠️ **A cobertura vem do `cobertura_dias` do produto, não de um recálculo.** O card agora é
    clicável (leva à lista dos itens em risco), então card e lista TÊM de dar o mesmo número —
    e recalcular aqui não dava. `construir_produtos` calcula `cobertura_dias` com o `qtdisp` e o
    `giro_dia` CRUS; o dict do produto guarda os dois já ARREDONDADOS, e recalcular a partir
    deles muda o `ceil`. Medido no BI real com limiar 25: o card dizia **789 SKUs** e a lista
    (que sempre leu `cobertura_dias`, como o export e a aba Cobertura) tinha **791** —
    cód. 44398, 104 un ÷ giro 4,3333… = 24d exatos, mas ÷ 4,333 arredondado = 24,0018 → 25d.
    No limiar 45 os dois coincidiam por sorte, e foi por isso que passou despercebido.
    O recálculo fica só como fallback, para quem chama a função com produtos sintéticos
    (os testes montam `{giro_dia, qtdisp, valor}` sem `cobertura_dias`)."""
    risco = ideal = semgiro = 0
    v_risco = v_ideal = v_semgiro = 0.0
    for p in produtos:
        giro_dia = p.get("giro_dia") or 0
        valor = p.get("valor") or 0
        if giro_dia <= 0:
            semgiro += 1; v_semgiro += valor
            continue
        cob = p.get("cobertura_dias")
        if cob is None:
            cob = cobertura_dias_oficial(p.get("qtdisp") or 0, giro_dia)
        if cob < limiar_dias:          # fronteira inclusiva: cobertura == limiar já é ideal
            risco += 1; v_risco += valor
        else:
            ideal += 1; v_ideal += valor
    com_giro = risco + ideal
    total = com_giro + semgiro
    pct_ideal = (ideal / com_giro) if com_giro else None
    return {
        "limiar": limiar_dias, "meta_pct": meta_pct,
        "em_risco": {"n": risco, "valor": _round(v_risco),
                     "pct": _round(risco / com_giro, 4) if com_giro else None},
        "ideal": {"n": ideal, "valor": _round(v_ideal),
                  "pct": _round(pct_ideal, 4) if pct_ideal is not None else None},
        "sem_giro": {"n": semgiro, "valor": _round(v_semgiro),
                     "pct": _round(semgiro / total, 4) if total else None},
        "com_giro": com_giro, "total": total,
        "alerta": bool(pct_ideal is not None and pct_ideal < meta_pct),
    }


# ───────────────────────── logística / cubagem (pedido real) ─────────────────────────
# `vol_unitario` foi absorvida por `medidas_unitarias` (08/2026): peso e volume saem da MESMA
# fonte e passam pela MESMA guarda. Duas funções para o mesmo conceito foi o que deixou o
# volume com fallback pro cadastro e o peso preso na PCEMBALAGEM vazia por meses.
# ── qualidade do CADASTRO logístico (base inteira) ──
# Categorias e a ordem em que a tela as mostra. O `fn` recebe (cad, medidas, fator).
QUAL_CADASTRO = [
    ("cadastro_impossivel", "Cadastro impossível",
     lambda cad, med, fat: not med["confiavel"]),
    ("sem_cubagem", "Sem cubagem",
     lambda cad, med, fat: med["vol"] <= 0),
]


def qualidade_cadastro(prod_map, emb_map=None, forn_map=None, comp_map=None, comprador=None):
    """Produtos com problema no CADASTRO LOGÍSTICO, sobre a **base inteira**.

    ⚠️ Universo DIFERENTE do resto da aba Qualidade de propósito, e a tela escreve isso.
    As checagens antigas dependem de estoque ("sem giro c/ estoque", "estoque negativo") e por
    isso rodam sobre o snapshot, que é recortado por FILIAL. Estas não dependem: o erro está no
    produto, exista ele em qual filial for. Medido em 08/2026: 72 produtos na base inteira
    contra **21** dentro do snapshot do Atacado — ligar a checagem no snapshot faria a tela
    mostrar 21 e a planilha enviada ao cliente dizer 70, e alguém perguntaria cadê o resto.

    Substitui o `cubagem_a_corrigir.csv` gerado à mão: duas fontes da mesma lista divergem no
    primeiro cadastro que o TI corrigir.
    """
    emb_map = emb_map or {}
    forn_map = forn_map or {}
    comp_map = comp_map or {}
    comprador = int(_n(comprador)) or None
    linhas, contagem = [], {k: 0 for k, _, _ in QUAL_CADASTRO}
    for cod, cad in (prod_map or {}).items():
        f = forn_map.get(int(_n((cad or {}).get("CODFORNEC")))) or {}
        codcomp = int(_n(f.get("CODCOMPRADOR"))) or None
        if comprador and codcomp != comprador:
            continue
        qe = _n((emb_map.get(cod) or {}).get("qtunit"))
        fat = (qe if qe > 1 else _n((cad or {}).get("QTUNITCX"))) or 1
        med = medidas_unitarias(cad, fat)
        probs = [(k, lbl) for k, lbl, fn in QUAL_CADASTRO if fn(cad, med, fat)]
        if not probs:
            continue
        for k, _lbl in probs:
            contagem[k] += 1
        linhas.append({
            "codprod": cod,
            "descricao": (cad.get("DESCRICAO") or "").strip(),
            "fornecedor": f.get("FORNECEDOR"),
            "codcomprador": codcomp,
            "comprador": comp_map.get(codcomp) if codcomp else None,
            "un_por_cx": int(fat) if fat > 1 else None,
            "peso_un_kg": _round(med["bruto"], 4) or None,
            "volume_un_m3": _round(med["vol"], 6) or None,
            # é a CAIXA implicada que denuncia o cadastro — 5,3 kg por unidade parece
            # plausível; 530 kg por caixa, não.
            "caixa_kg": _round(med["bruto"] * fat, 1) if med["bruto"] > 0 else None,
            "caixa_m3": _round(med["vol"] * fat, 3) if med["vol"] > 0 else None,
            "categorias": [k for k, _ in probs],
            "problemas": " · ".join(lbl for _, lbl in probs),
        })
    linhas.sort(key=lambda x: (-(x["caixa_m3"] or 0), -(x["caixa_kg"] or 0), x["codprod"]))
    return {"resumo": {"total": len(linhas), "base": len(prod_map or {}),
                       "contagem": contagem,
                       "rotulos": {k: lbl for k, lbl, _ in QUAL_CADASTRO},
                       "max_m3_caixa": MAX_M3_CAIXA, "max_kg_caixa": MAX_KG_CAIXA},
            "produtos": linhas}


# ───────────────────────── pesquisa de preço (comparação) ─────────────────────────
def normaliza_pesquisa(preco, unidade="un", qtunitcx=None):
    """Traz o preço visto na gôndola para a MESMA régua do nosso preço de venda: R$ por UNIDADE.

    **A pergunta que a pesquisa responde** (diretor, 08/2026): o comprador vai a atacados
    CONCORRENTES ver por quanto ELES vendem o mesmo item, para saber se o NOSSO preço de venda
    está abaixo, igual ou acima do mercado. Isso é trabalho de compra porque a margem se calcula
    sobre o custo: se o custo entra alto, o preço de venda sai fora da praça.

    ⚠️ **Unidade é régua.** Quem pesquisa lê a etiqueta da CAIXA e o nosso preço é por unidade —
    comparar direto erra pelo fator inteiro. Mesma família do pedido que saía ~50x errado por
    converter quantidade sem converter preço (ver `item_master`).

    ⚠️ **Sem fator de caixa não se chuta.** Preço em `cx` sem `qtunitcx` > 1 devolve
    `comparavel=False` e valor None — a tela mostra "—". Mesma política do `medidas_confiaveis`:
    número errado que parece plausível é pior que célula vazia.

    ⚠️ **NÃO desconte imposto aqui.** Até 08/2026 esta função convertia o preço para MERCADORIA,
    porque a comparação era contra o `CUSTOFIN`. A premissa estava errada: os dois lados são
    preço de VENDA — a gôndola do concorrente e o nosso realizado — e ambos são cheios ("o nosso
    preço de venda é com imposto", diretor). Reintroduzir o desconto faria a tela dizer que
    estamos baratos justamente onde estamos caros. A coluna `com_imposto` segue gravada na
    medição (histórico não se regenera), mas não entra mais na conta.

    Retorna {preco_un, comparavel, motivo}.
    """
    p = _n(preco)
    if p <= 0:
        return {"preco_un": None, "comparavel": False, "motivo": "preco_invalido"}
    if str(unidade or "un").lower() == "cx":
        f = _n(qtunitcx)
        if f <= 1:
            return {"preco_un": None, "comparavel": False, "motivo": "sem_fator_caixa"}
        p = p / f
    return {"preco_un": _round(p, 4), "comparavel": True, "motivo": None}


def gap_pesquisa(preco_un, nosso_preco):
    """Diferença entre o preço do CONCORRENTE e o NOSSO preço de venda, na régua já normalizada.

    Positivo = o concorrente vende mais caro → o nosso preço está abaixo do mercado.
    Negativo = o concorrente vende mais barato → o NOSSO está caro, e é a linha que pede ação.
    `None` quando falta um dos lados: não se inventa comparação.

    ⚠️ A COR segue o sinal pela perspectiva de quem compra (decisão do diretor): negativo =
    VERMELHO. A convenção NÃO mudou quando a referência passou de custo para preço de venda,
    porque o sinal continua significando "o nosso está caro" — e essa continuidade é fácil de
    quebrar sem perceber ao mexer aqui (a 1ª versão saiu invertida)."""
    a, b = _n(preco_un), _n(nosso_preco)
    if a <= 0 or b <= 0:
        return {"delta": None, "delta_pct": None}
    return {"delta": _round(a - b, 4), "delta_pct": _round((a - b) / b * 100, 1)}


def casa_busca(cad, busca):
    """Mesma regra de busca da tela e do export: `codprod` OU `descricao`, case-insensitive.
    Regra única de propósito — três implementações do mesmo filtro é como as telas divergem."""
    b = (busca or "").strip().lower()
    if not b:
        return True
    return b in str((cad or {}).get("CODPROD") or "") or b in str((cad or {}).get("DESCRICAO") or "").lower()


def recorta_abertos_por_produto(res, por_pedido):
    """Aplica o recorte de PRODUTO ao bloco de pedidos em aberto do Orçamento.

    `por_pedido`: {numped: {"qt_pedida", "qt_aberta"}} — de `logistica_pedidos(busca=…)`.

    ⚠️ Recorta a lista E **recalcula** os agregados que a tela mostra ao lado dela
    (`n_abertos`, `n_atrasados`, `n_chega7`, `valor_aberto`). Os cards de atraso leem a
    CONTAGEM do resumo e o VALOR da lista no cliente: recortar só um dos dois deixaria "15
    entregas atrasadas" ao lado de uma tabela com um pedido — o mesmo defeito de dois
    universos que a aba Verbas teve duas vezes em 08/2026.

    ⚠️ Os KPIs de ORÇAMENTO (meta, comprado, saldo, consumido) ficam INTACTOS de propósito:
    são do comprador no mês, não do item. Recortá-los por produto não significaria nada.
    """
    abertos = [p for p in res["abertos"] if p["numped"] in por_pedido]
    for p in abertos:
        p["qt_produto_pedida"] = _round(por_pedido[p["numped"]]["qt_pedida"], 2)
        p["qt_produto_aberta"] = _round(por_pedido[p["numped"]]["qt_aberta"], 2)
    return _reagrega_abertos(res, abertos, filtro_produto=True)


def _reagrega_abertos(res, abertos, **marcas):
    """Troca a lista de abertos e RECALCULA os agregados que a tela mostra ao lado dela.

    ⚠️ Extraído para ser a fonte única dos dois recortes (produto e fornecedor). Duplicar a
    reagregação era garantir que um dos dois esquecesse um campo na próxima métrica — e o sintoma
    seria "15 entregas atrasadas" ao lado de uma tabela com um pedido, exatamente o defeito de
    dois universos que a aba Verbas teve duas vezes em 08/2026."""
    r = dict(res["resumo"])
    r["n_abertos"] = len(abertos)
    r["n_atrasados"] = sum(1 for p in abertos if p["status_prazo"] == "atrasado")
    r["n_chega7"] = sum(1 for p in abertos if p["status_prazo"] == "chega_7")
    r["valor_aberto"] = _round(sum(p["valor_aberto"] for p in abertos))
    r.update(marcas)
    return {**res, "resumo": r, "abertos": abertos}


def comprador_do_fornecedor(codfornec, forn_map, comp_map):
    """Nome do comprador dono do fornecedor (`PCFORNEC.CODCOMPRADOR → PCEMPR`), ou None.
    É o mesmo nome que o `orcamento_winthor` compara com o filtro da tela."""
    try:
        forn = forn_map.get(int(_n(codfornec))) if codfornec not in (None, "") else None
    except (TypeError, ValueError):
        forn = None
    cod = (forn or {}).get("CODCOMPRADOR")
    if cod in (None, ""):
        return None
    return comp_map.get(int(_n(cod)))


def manuais_do_comprador(manuais, comprador, forn_map, comp_map):
    """Pedidos da nossa plataforma do recorte da tela, com o comprador resolvido pelo FORNECEDOR.

    🩹 Até 10/2026 o pedido gravava como comprador o que estava no FILTRO na hora de lançar:
    lançado com "Empresa toda" virava `TODOS`, e o comprador dono do fornecedor, ao filtrar o
    próprio nome, não via o pedido (achado pelo João Victor). E lançado com o filtro de outro
    comprador ficava no nome errado. A régua do módulo é o comprador do FORNECEDOR, então ela vale
    aqui na leitura — o que também corrige os pedidos antigos sem UPDATE no banco.
    Fornecedor sem cadastro (digitado à mão) cai no nome gravado, se não for `TODOS`."""
    todos = (not comprador or comprador == "TODOS")
    out = []
    for pe in manuais:
        nome = comprador_do_fornecedor(pe.get("codfornec"), forn_map, comp_map)
        if not nome:
            gravado = pe.get("comprador")
            nome = gravado if gravado and gravado != "TODOS" else None
        if todos or nome == comprador:
            out.append({**pe, "comprador": nome})
    return out


def recorta_abertos_por_fornecedor(res, codfornec):
    """Aplica o recorte de FORNECEDOR ao bloco de pedidos em aberto do Orçamento.

    ⚠️ Achado pelo diretor em 08/2026: *"quando uso o filtro de fornecedor, não está filtrando os
    pedidos abaixo; apenas quando filtro produto"*. O recorte por produto existia (`?busca=`) e o
    de fornecedor nunca foi ligado — a tela mostrava GALVANOTEK no filtro e a lista trazia MINAS
    MAIS, EMVAC, BOMBRIL. Filtro que não responde em silêncio é a falha clássica do módulo.

    ⚠️ Os KPIs de ORÇAMENTO (meta, comprado, saldo, consumido) ficam INTACTOS, mesma razão do
    recorte por produto: a meta é 65% da venda do COMPRADOR no mês, não tem quebra por fornecedor.
    Recortá-los produziria um "% da meta" que não corresponde a meta nenhuma. A tela avisa."""
    try:
        cf = int(_n(codfornec))
    except (TypeError, ValueError):
        return res
    if not cf:
        return res
    abertos = [p for p in res["abertos"] if int(_n(p.get("codfornec"))) == cf]
    return _reagrega_abertos(res, abertos, filtro_fornecedor=True)


def logistica_pedidos(cab, itens, prod_map, embalagem_map, comp_map, forn_map, hoje=None,
                      capacidade_m3=60.0, baixa_ate=0.1, dias=180, busca=None):
    """Cubagem/ocupação por pedido em ABERTO (o que ainda vai chegar).
    cubagem = Σ (qtd_aberta × volume_unitário); ocupação = cubagem ÷ capacidade do veículo."""
    hoje = hoje or date.today()
    corte = hoje - timedelta(days=int(dias))
    cab_by = {}
    for r in cab:
        dtem = _parse_dt(r.get("DTEMISSAO"))
        if not dtem or dtem < corte:
            continue
        vlt, vle = _n(r.get("VLTOTAL")), _n(r.get("VLENTREGUE"))
        if max(0.0, vlt - vle) <= max(1.0, vlt * 0.005):
            continue  # já recebido
        cab_by[int(_n(r.get("NUMPED")))] = r
    ped = {}
    # {numped: {qt_pedida, qt_aberta}} do produto buscado — alimenta a coluna de quantidade
    # do Orçamento. Preenchido ANTES do corte de `oq > 0`: item já entregue dentro de um
    # pedido ainda aberto responde "eu já pedi?" mesmo não respondendo "está chegando?".
    do_produto = {}
    for r in itens:
        np_ = int(_n(r.get("NUMPED")))
        if np_ not in cab_by:
            continue
        cod = int(_n(r.get("CODPROD")))
        cad = prod_map.get(cod) or {}
        oq = _n(r.get("qtped")) - _n(r.get("qtentregue"))
        if busca and casa_busca(cad, busca):
            _d = do_produto.setdefault(np_, {"qt_pedida": 0.0, "qt_aberta": 0.0})
            _d["qt_pedida"] += _n(r.get("qtped"))
            _d["qt_aberta"] += max(0.0, oq)
        if oq <= 0:
            continue
        emb = (embalagem_map or {}).get(cod) or {}
        _cx_emb = _n(emb.get("qtunit"))
        cx = (_cx_emb if _cx_emb > 1 else _n(cad.get("QTUNITCX"))) or 1
        # peso e volume por UNIDADE, do PCPRODUT (ver medidas_unitarias): a PCEMBALAGEM tem
        # PESOBRUTO vazio em 75,6% e VOLUME em 100%, e era ela a fonte do peso aqui.
        med = medidas_unitarias(cad, cx)
        uv = med["vol"] if med["confiavel"] else 0.0
        peso_un = med["bruto"] if med["confiavel"] else 0.0
        cxs = (oq / cx if cx > 1 else oq)
        d = ped.setdefault(np_, {"cubagem": 0.0, "skus": 0, "caixas": 0.0, "unid": 0.0,
                                 "sem_vol": 0, "peso": 0.0, "sem_peso": 0})
        d["cubagem"] += oq * uv
        d["unid"] += oq
        d["caixas"] += cxs
        d["peso"] += oq * peso_un
        d["skus"] += 1
        if uv <= 0:
            d["sem_vol"] += 1
        if peso_un <= 0:
            d["sem_peso"] += 1
    out = []
    for np_, d in ped.items():
        r = cab_by[np_]
        valor_aberto = max(0.0, _n(r.get("VLTOTAL")) - _n(r.get("VLENTREGUE")))
        cub = d["cubagem"]
        ocup = (cub / capacidade_m3) if capacidade_m3 > 0 else 0.0
        if cub <= 0:
            status = "sem_cubagem"
        elif ocup <= baixa_ate:
            status = "baixa"
        elif ocup <= 0.3:
            status = "media"
        else:
            status = "ok"
        forn = forn_map.get(int(_n(r.get("CODFORNEC"))))
        dtprev = _parse_dt(r.get("DTPREVENT"))
        out.append({
            "numped": np_,
            "data_pedido": (_parse_dt(r.get("DTEMISSAO")) or date.min).isoformat(),
            "fornecedor": (forn or {}).get("FORNECEDOR") if forn else None,
            "comprador": comp_map.get(int(_n(r.get("CODCOMPRADOR")))),
            "skus": d["skus"], "caixas": _round(d["caixas"]), "unidades": _round(d["unid"]),
            "cubagem_m3": _round(cub, 3), "valor_aberto": _round(valor_aberto),
            "peso_kg": _round(d["peso"], 2),
            "valor_m3": _round(valor_aberto / cub) if cub > 0 else None,
            "ocupacao": _round(ocup, 3), "status": status,
            "sem_cubagem_itens": d["sem_vol"], "sem_peso_itens": d["sem_peso"],
            "dt_previsao": dtprev.isoformat() if dtprev else None,
        })
    out.sort(key=lambda x: x["cubagem_m3"], reverse=True)
    resumo = {
        "n_pedidos": len(out),
        "cubagem_total": _round(sum(p["cubagem_m3"] for p in out), 2),
        "valor_total": _round(sum(p["valor_aberto"] for p in out)),
        "n_baixa": sum(1 for p in out if p["status"] == "baixa"),
        "capacidade_m3": capacidade_m3, "baixa_ate": baixa_ate,
    }
    return {"resumo": resumo, "pedidos": out, "do_produto": do_produto}


# ───────────────────────── validade / FEFO ─────────────────────────
def vencidos_por_mes(rows, produtos_idx=None, venda_mes_map=None, venda_comp_map=None,
                     venda_comp_mes_map=None):
    """Perda por VALIDADE (conta 200042) por mês — espelha a planilha VENCIDOS do diretor.

    rows: saída de q_vencidos (grão = item da nota, já escopado na conta 200042).
    produtos_idx: {codprod: produto} do snapshot atual. Serve p/ marcar o item que já
    venceu e **ainda está na casa** (qtdisp > 0) = risco de vencer de novo — é o
    contraponto do validade_fefo (que olha risco futuro; aqui é perda realizada).
    venda_mes_map/venda_comp_map: venda líquida por mês ('YYYY-MM') e por comprador (cc),
    p/ o % da perda sobre a venda. Só há venda ≥2024 → meses antigos saem com pct=None.
    venda_comp_mes_map: venda líquida CRUZADA {'cc|YYYY-MM': liq}. É o denominador que faltava
    para o % responder ao filtro de comprador — sem ele a tela ou escondia a linha de % ou
    mostrava o percentual all-time do comprador ignorando o período selecionado (07/2026).
    Viaja cru para o front, que é quem sabe qual comprador e qual período estão na tela.
    """
    idx = produtos_idx or {}
    vmes = venda_mes_map or {}
    vcomp = venda_comp_map or {}

    def _pct(perda, venda):
        return _round(perda / venda * 100, 3) if venda else None
    itens = []
    for r in rows:
        dt = _parse_dt(r.get("dtsaida"))
        cod = r.get("codprod")
        cod = int(_n(cod)) if cod is not None else None
        qt, punit = _n(r.get("qt")), _n(r.get("punit"))
        p = idx.get(cod) or {}
        qtdisp = _n(p.get("qtdisp"))
        itens.append({
            "dtsaida": dt.isoformat() if dt else None,
            "mes": dt.strftime("%Y-%m") if dt else None,
            "numnota": int(_n(r.get("numnota"))),
            "codprod": cod,
            "descricao": r.get("descricao") or p.get("descricao") or "—",
            "qt": _round(qt),
            "punit": _round(punit, 6),
            "total": _round(_n(r.get("total")) or qt * punit),
            "codfornec": int(_n(r.get("codfornec"))) or None,
            "fornecedor": r.get("fornecedor") or "—",
            "codcomprador": int(_n(r.get("codcomprador"))) or None,
            "comprador": r.get("comprador") or "Sem comprador",
            "codfilial": str(r.get("codfilial") or ""),
            "curva_abc": p.get("curva_abc"),
            "qtdisp": _round(qtdisp),
            "em_estoque": qtdisp > 0,
        })
    itens.sort(key=lambda x: (x["dtsaida"] or "", x["total"]), reverse=True)

    # por mês (o pedido do diretor)
    mm = {}
    for i in itens:
        if not i["mes"]:
            continue
        g = mm.setdefault(i["mes"], {"mes": i["mes"], "itens": 0, "qt": 0.0, "valor": 0.0, "produtos": set()})
        g["itens"] += 1
        g["qt"] += i["qt"]
        g["valor"] += i["total"]
        g["produtos"].add(i["codprod"])
    meses = []
    for g in mm.values():
        venda = vmes.get(g["mes"])
        meses.append({"mes": g["mes"], "itens": g["itens"], "qt": _round(g["qt"]),
                      "valor": _round(g["valor"]), "produtos": len(g["produtos"]),
                      "venda": _round(venda) if venda is not None else None,
                      "pct": _pct(g["valor"], venda)})
    meses.sort(key=lambda x: x["mes"], reverse=True)

    # rankings (comprador / fornecedor)
    def _rank(cod_key, nome_key, venda_map=None):
        # venda_map (só p/ comprador): venda líq → % da perda sobre a venda. O numerador
        # do % conta só a perda dos meses COM venda (≥2024), p/ casar com o denominador.
        g = {}
        for i in itens:
            d = g.setdefault(i[nome_key], {"nome": i[nome_key], "cod": i.get(cod_key),
                                           "itens": 0, "qt": 0.0, "valor": 0.0, "valor_com_venda": 0.0})
            d["itens"] += 1
            d["qt"] += i["qt"]
            d["valor"] += i["total"]
            if i.get("mes") in vmes:
                d["valor_com_venda"] += i["total"]
        out = []
        for d in g.values():
            d["qt"], d["valor"] = _round(d["qt"]), _round(d["valor"])
            if venda_map is not None:
                venda = venda_map.get(d["cod"])
                d["venda"] = _round(venda) if venda is not None else None
                d["pct"] = _pct(d.pop("valor_com_venda"), venda)
            else:
                d.pop("valor_com_venda", None)
            out.append(d)
        return sorted(out, key=lambda x: -x["valor"])

    # por produto — base do painel "ainda em estoque"
    pp = {}
    for i in itens:
        d = pp.setdefault(i["codprod"], {
            "codprod": i["codprod"], "descricao": i["descricao"],
            "fornecedor": i["fornecedor"], "codfornec": i["codfornec"],
            "comprador": i["comprador"], "codcomprador": i["codcomprador"], "curva_abc": i["curva_abc"],
            "vezes": 0, "qt": 0.0, "valor": 0.0, "ultima": None,
            "qtdisp": i["qtdisp"], "em_estoque": i["em_estoque"]})
        d["vezes"] += 1
        d["qt"] += i["qt"]
        d["valor"] += i["total"]
        if (i["dtsaida"] or "") > (d["ultima"] or ""):
            d["ultima"] = i["dtsaida"]
    for d in pp.values():
        d["qt"], d["valor"] = _round(d["qt"]), _round(d["valor"])
    produtos = sorted(pp.values(), key=lambda x: -x["valor"])
    em_estoque = [p for p in produtos if p["em_estoque"]]

    pior = max(meses, key=lambda m: m["valor"]) if meses else None
    # % global: perda dos meses COM venda ÷ venda líquida total (mesmo período)
    perda_com_venda = sum(i["total"] for i in itens if i.get("mes") in vmes)
    venda_total = sum(vmes.values())
    return {
        "resumo": {
            "itens": len(itens),
            "qt": _round(sum(i["qt"] for i in itens)),
            "valor": _round(sum(i["total"] for i in itens)),
            "produtos": len(pp),
            "meses": len(meses),
            "mes_pior": pior["mes"] if pior else None,
            "mes_pior_valor": pior["valor"] if pior else 0,
            "em_estoque_n": len(em_estoque),
            "em_estoque_valor": _round(sum(p["valor"] for p in em_estoque)),
            "venda_total": _round(venda_total) if venda_total else None,
            "pct_total": _pct(perda_com_venda, venda_total),
        },
        "meses": meses,
        # denominador cruzado (comprador × mês) — o front recorta por comprador E por período
        "venda_comp_mes": venda_comp_mes_map or {},
        "itens": itens,
        "produtos": produtos,
        "em_estoque": em_estoque,
        "por_comprador": _rank("codcomprador", "comprador", venda_map=vcomp),
        "por_fornecedor": _rank("codfornec", "fornecedor"),
    }


def validade_fefo(lotes, produtos_idx, params, hoje=None):
    hoje = hoje or date.today()
    # unifica lotes do MESMO produto + validade (soma a qtd) — evita linhas repetidas do mesmo
    # item e deixa o saldo/risco correto (consumo projetado incide sobre o total, não por lote).
    agg = {}
    for r in lotes:
        cod = int(_n(r.get("CODPROD")))
        dtval = _parse_dt(r.get("DTVAL"))
        if not dtval:
            continue
        a = agg.setdefault((cod, dtval), {"qt": 0.0, "n_lotes": 0, "lote": None, "desc": None})
        a["qt"] += _n(r.get("qt"))
        a["n_lotes"] += 1
        a["lote"] = r.get("NUMLOTE") or a["lote"]
        a["desc"] = a["desc"] or r.get("DESCRICAO")   # nome vindo do próprio lote (LOOKUPVALUE)

    out = []
    for (cod, dtval), a in agg.items():
        qt = a["qt"]
        p = produtos_idx.get(cod, {})
        giro_dia = p.get("giro_dia") or 0
        custo_unit = p.get("custo_unit") or 0

        dias = (dtval - hoje).days
        consumo_proj = giro_dia * max(dias, 0)
        saldo_proj = qt - consumo_proj
        valor_risco = max(0.0, saldo_proj) * custo_unit

        if dias <= 7:
            classif = "critico"
        elif dias <= 15:
            classif = "atencao"
        else:
            classif = "planejar"
        if giro_dia <= 0:
            risco = "giro_zero"
        elif saldo_proj > 0:
            risco = "alto" if dias <= 15 else "medio"
        else:
            risco = "baixo"

        # rótulo do lote: mostra o nº quando é um só; senão indica quantos foram unificados
        numlote = (a["lote"] or "—") if a["n_lotes"] == 1 else f"{a['n_lotes']} lotes"

        out.append({
            "codprod": cod,
            "descricao": p.get("descricao") or a.get("desc") or f"PRODUTO {cod}",
            "fornecedor": p.get("fornecedor"),
            "comprador": p.get("comprador"),
            "curva_abc": p.get("curva_abc"),
            # XYZ do PRODUTO na linha do lote (pedido do diretor 19/08). Não é enfeite: a aba
            # projeta `saldo_proj`/`valor_risco` com o giro MÉDIO, e num item Z (demanda errática)
            # essa média é justamente o número menos confiável. A coluna é o qualificador da
            # própria estimativa que a tela já mostra — item X com 30 dias é administrável, item
            # Z com os mesmos 30 dias não se projeta.
            # Vem vazio para produto sem média de 3 meses (sem CV) — a tela mostra "—", igual ao
            # ABC, que já se comporta assim para lote fora do snapshot da unidade.
            "xyz": p.get("xyz"),
            "numlote": numlote,
            "n_lotes": a["n_lotes"],
            "dtval": dtval.isoformat(),
            "dias_para_vencer": dias,
            "qt": _round(qt),
            "giro_dia": _round(giro_dia, 3),
            "consumo_proj": _round(consumo_proj),
            "saldo_proj": _round(saldo_proj),
            "custo_unit": _round(custo_unit, 4),
            "valor_risco": _round(valor_risco),
            "classificacao": classif,
            "risco": risco,
        })
    out.sort(key=lambda x: (x["dias_para_vencer"], -x["valor_risco"]))
    return out


# ───────────────────────── plano de reposição (time-phased / DRP) ─────────────────────────
def plano_reposicao(p, params, hoje=None, semanas=12):
    """Grade DRP semanal de um produto: projeta o saldo semana a semana, gera pedidos
    planejados quando cruza o estoque de segurança e calcula QUANDO o pedido precisa SAIR
    (liberação = recebimento − lead time).

    Ressalva: sem dados de trânsito no BI (QTTRANSITO=0) → inbound só pelo pendente (raro).
    Demanda herda o giro escolhido (média3/forecast); no modo sazonal varia por mês na grade."""
    hoje = hoje or date.today()
    giro_dia = p.get("giro_dia") or 0
    seg = p.get("est_seguranca") or 0
    alvo = p.get("est_alvo") or 0
    custo = p.get("custo_unit") or 0
    lead = p.get("lead_efetivo") or params.get("lead_time", 10)
    lead_sem = max(1, math.ceil(lead / 7.0))
    receb_prog_total = (p.get("qttransito") or 0) + (p.get("qtpend") or 0)
    # sazonalidade: demanda da semana varia pelo mês quando há fatores; senão constante
    nivel_base_dia = p.get("nivel_base_dia")
    fatores = p.get("fatores_sazonais")
    # caixa fechada: arredonda o pedido planejado p/ múltiplo de QTUNITCX
    arred = bool(params.get("arredonda_cx")) and (p.get("qtunitcx") or 0) > 1
    qtcx = p.get("qtunitcx") or 0

    if giro_dia <= 0:
        return {"semanas": [], "liberacoes": [], "inbound_zero": receb_prog_total <= 0,
                "lead_semanas": lead_sem, "sem_giro": True}

    def _dem_sem(data_ini):
        if nivel_base_dia and fatores:
            return nivel_base_dia * (fatores.get(data_ini.month) or fatores.get(str(data_ini.month)) or 1.0) * 7.0
        return giro_dia * 7.0

    saldo = p.get("qtdisp") or 0
    grade, liberacoes = [], []
    for s in range(1, semanas + 1):
        data_ini = hoje + timedelta(days=(s - 1) * 7)
        dem_sem = _dem_sem(data_ini)
        receb_prog = receb_prog_total if s == lead_sem else 0.0
        saldo = saldo - dem_sem + receb_prog
        receb_plan = 0.0
        if saldo < seg:
            receb_plan = max(0.0, round(alvo - saldo))
            n_cx = None
            if arred and receb_plan > 0:
                receb_plan, n_cx = arredonda_caixa(receb_plan, qtcx)
            saldo += receb_plan
            sem_lib = max(0, s - lead_sem)
            liberacoes.append({
                "semana": sem_lib,
                "data": (hoje + timedelta(days=sem_lib * 7)).isoformat(),
                "qt": _round(receb_plan),
                "qt_cx": n_cx,
                "valor": _round(receb_plan * custo),
            })
        grade.append({
            "semana": s,
            "data_ini": data_ini.isoformat(),
            "demanda": _round(dem_sem),
            "receb_prog": _round(receb_prog),
            "receb_plan": _round(receb_plan),
            "saldo_proj": _round(saldo),
            "abaixo_seg": saldo < seg,
        })
    return {
        "semanas": grade,
        "liberacoes": liberacoes,
        "estoque_seguranca": _round(seg),
        "estoque_alvo": _round(alvo),
        "lead_semanas": lead_sem,
        "inbound_zero": receb_prog_total <= 0,
        "sem_giro": False,
    }


# ───────────────────────── ocupação / WMS ─────────────────────────
TIPO_WMS = {"AP": "Picking", "AE": "Pulmão"}


def rua_conferencia(rua, itens_rows, vazias_rows):
    """Lista de conferência de uma RUA, em ORDEM DE CAMINHADA (prédio → nível → apto).
    Junta as posições COM estoque e as reservadas VAZIAS (que devem ser conferidas como
    vazias) — é o que valida o endereçamento na prateleira."""
    def _pos(r, situacao, qt, dtval):
        p, n, a = int(_n(r.get("predio"))), int(_n(r.get("nivel"))), int(_n(r.get("apto")))
        cp = r.get("codprod")
        return {"_p": p, "_n": n, "_a": a,
                "endereco": "R%d·P%d·N%d·A%d" % (int(rua), p, n, a),
                "tipo": TIPO_WMS.get(r.get("tipo"), r.get("tipo") or "—"),
                "codprod": int(_n(cp)) if cp is not None else None,
                "qt": qt, "dtval": dtval, "situacao": situacao}

    out = [_pos(r, "com estoque", _round(_n(r.get("qt"))), (str(r.get("dtval")) or "")[:10] if r.get("dtval") else None)
           for r in (itens_rows or [])]
    out += [_pos(r, "VAZIA (reservada)", 0, None) for r in (vazias_rows or [])]
    out.sort(key=lambda x: (x["_p"], x["_n"], x["_a"], -(x["qt"] or 0)))
    for x in out:
        x.pop("_p"); x.pop("_n"); x.pop("_a")
    return out


def ocupacao_resumo(kpi_rows, rua_rows, tipo_rows=None, vazias_rows=None):
    """KPIs de ocupação do depósito + ocupação por RUA e por tipo (picking/pulmão).
    Denominador = posições ativas (PCENDERECO); ocupadas = posições distintas com QT>0.
    media_pos = pares (produto×posição) / produtos endereçados."""
    k = kpi_rows[0] if kpi_rows else {}
    pos = int(_n(k.get("posicoes")))          # régua WMS: não-bloqueadas, todas as ruas
    occ = int(_n(k.get("ocupadas")))          # OFICIAL: WMS SITUACAO="O"
    ce = int(_n(k.get("com_estoque")))        # secundário: com estoque físico (QT>0)
    blq = int(_n(k.get("bloqueados")))        # à parte: BLOQUEIO="S"
    prod = int(_n(k.get("produtos")))
    pares = int(_n(k.get("pares")))
    livres = max(0, pos - occ)
    ruas = []
    for r in (rua_rows or []):
        rp = int(_n(r.get("posicoes")))
        ro = int(_n(r.get("ocupadas")))
        if rp <= 0:
            continue
        rua = r.get("RUA")
        ruas.append({
            "rua": int(_n(rua)) if rua is not None else None,
            "posicoes": rp, "ocupadas": ro,
            "pct": _round(ro / rp, 4) if rp else 0,
        })
    ruas.sort(key=lambda x: (x["pct"], x["posicoes"]), reverse=True)
    tipos = []
    for r in (tipo_rows or []):
        rp = int(_n(r.get("posicoes")))
        if rp <= 0:
            continue
        ro = int(_n(r.get("ocupadas")))
        cod = r.get("TIPOENDER")
        tipos.append({
            "tipo": cod, "label": TIPO_WMS.get(cod, cod or "—"),
            "posicoes": rp, "ocupadas": ro, "pct": _round(ro / rp, 4) if rp else 0,
        })
    tipos.sort(key=lambda x: x["posicoes"], reverse=True)
    # posições ocupadas pelo WMS mas sem estoque físico ("reservado vazio") + produto alocado
    vazias = []
    for r in (vazias_rows or []):
        cp = r.get("codprod")
        vazias.append({
            "end": "R%d·P%d·N%d·A%d" % (int(_n(r.get("rua"))), int(_n(r.get("predio"))),
                                        int(_n(r.get("nivel"))), int(_n(r.get("apto")))),
            "tipo": TIPO_WMS.get(r.get("tipo"), r.get("tipo") or "—"),
            "codprod": int(_n(cp)) if cp is not None else None,
            "nprod": int(_n(r.get("nprod"))),
        })
    vazias.sort(key=lambda x: (x["codprod"] is None, x["end"]))
    vazias_com_prod = sum(1 for v in vazias if v["codprod"] is not None)
    return {
        "posicoes": pos, "ocupadas": occ, "livres": livres, "produtos": prod,
        "com_estoque": ce, "bloqueados": blq,
        "vazias": vazias, "vazias_total": len(vazias), "vazias_com_prod": vazias_com_prod,
        "pct_ocupado": _round(occ / pos, 4) if pos else 0,
        "pct_livre": _round(livres / pos, 4) if pos else 0,
        "pct_com_estoque": _round(ce / pos, 4) if pos else 0,
        "media_pos": _round(pares / prod, 2) if prod else 0,
        "ruas": ruas, "tipos": tipos,
    }
