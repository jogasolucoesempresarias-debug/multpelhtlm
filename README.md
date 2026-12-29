# JOGA Analytics — Comercial + Compras (app fundido)

Sistema **JOGA** (a Multpel é a cliente) que une, num único Flask com um único login, dois módulos:
**Comercial** (dashboards, carteira RFM, vendedores, categorias, metas, cobertura) e **Compras**
(estoque, ruptura, reposição, validade, pedidos, orçamento — foco no comprador). Consome o
**Power BI** (modelo Totvs/Winthor) e alinha centavo-a-centavo com o RCA do ERP.

> ## 🧭 LEIA ISTO PRIMEIRO (orientação de contexto)
>
> - **Este README é a fonte única.** Ele **substitui** os dois READMEs antigos:
>   `Multpel HTML` (Comercial standalone) e `MultpelEstoque` (Compras standalone). O que estiver
>   naqueles dois descreve o mundo **pré-fusão** e pode enganar.
> - **O Compras deixou de ser um app à parte.** Virou o pacote `estoque/` montado como
>   **blueprint em `/estoque`** dentro deste app. Todo aquele "repo separado / servidor separado /
>   senha única / nunca juntar com o Multpel" do README antigo do estoque **está OBSOLETO** — foi
>   exatamente o que a fusão desfez (o cliente adquiriu o Compras).
> - **UMA branch, UMA imagem.** Todo o trabalho vive na **`main`**, que builda **`:latest`** e serve
>   **todas** as instâncias. O que muda entre elas é **env var**, nunca código (`DATA_SOURCE`,
>   `MODULOS`). Branch `feat/**` publica em **`:teste`** — valide lá e mergeie na `main`.
> - **🔀 Multi-fonte:** o app roda de **Power BI OU Postgres** com o mesmo código (`DATA_SOURCE`).
>   É o que permite a **DEMO** (dados sintéticos). Ver a seção **🔀 Multi-fonte**.
> - 🚫 **NÃO** edite o repo `MultpelEstoque/` (congelado).
> - 🗄️ *Histórico:* até 07/2026 existiam as branches `feat/fusao-estoque` (`:teste-fusao`) e
>   `feat/multi-fonte` (`:multi-fonte`). Foram unificadas na `main` — a produção tinha ficado presa
>   numa feature branch e uma correção precisou de cherry-pick entre as duas linhas. As tags velhas
>   seguem no GHCR só para rollback.
> - 📚 **Vai mexer no Compras especificamente?** Leia também **`docs/estoque/planilha_v3.md`** — é
>   onde estão as fórmulas do estoque decodificadas em detalhe (giro, cobertura, sugestão de compra,
>   vencidos, orçamento). Este README traz o resumo + as armadilhas; o `planilha_v3.md` traz o miolo.
>
> ### Estado atual do rollout (temporário — some quando as antigas forem desativadas)
> ### Instâncias no ar — mesma imagem `:latest`, o que muda é env
> | Domínio | Papel | Env que a diferencia | Banco |
> |---|---|---|---|
> | `painel.jogasolucoes.com.br` | **PRODUÇÃO** (Multpel) | *(sem `DATA_SOURCE`)* → Power BI | `painel_db` |
> | `demo.jogasolucoes.com.br` | demo comercial | `DATA_SOURCE=postgres` | `joga_demo` (sintético) |
>
> As stacks antigas (`analytics` / `estoque`, apps pré-fusão) foram **desativadas** em 07/2026.
> A `demo` roda **dados sintéticos** — **não toca o BI do cliente**.

---

## 🧩 Como os dois módulos convivem

- **Um login, duas áreas.** O usuário loga uma vez; conforme o que acessa, cai no Comercial, no
  Compras, ou num **portal** que deixa escolher. Um **seletor de área** fixo no topo troca entre
  eles. A **Administração** é um terceiro lugar neutro (não pertence a nenhuma área).
- **Módulo é o que a EMPRESA comprou; área é o que a PESSOA acessa.** O acesso efetivo é a
  **interseção** dos dois:
  - **`MODULOS`** (env var da stack): `comercial,compras` | `comercial` | `compras` (+ `ia`,
    opcional). Uma instância por cliente. Se `compras` não estiver aqui, o blueprint `/estoque`
    **nem é registrado**; se `ia` não estiver, o Agente não existe (nem o botão aparece).
  - **`multpel_users.areas`** (JSONB, ex.: `["comercial","compras"]`): o que cada pessoa acessa.
    **Default `["comercial"]`** — ninguém ganha Compras por acidente; o admin libera pessoa a pessoa.
- **Guardas:** o Comercial (rotas em `server.py`) é protegido por um `before_request` **deny-by-default**;
  o Compras (blueprint) tem sua própria guarda que exige `login` + a área `compras`. Módulo
  desligado → rota devolve **404** (não existe); usuário sem a área → **403**.

### Colunas de acesso em `multpel_users` (todas via `init_db.py`, idempotente)
`areas` (JSONB, default `["comercial"]`) · `area_padrao` (`portal`|`comercial`|`compras`) ·
🩹 **A rota `/` também honra o `area_padrao`, mas só para mandar a Compras** (09/2026). A fonte
única do destino é `destino_pos_login()`, e ela é consultada no login, no `/login` e no `/portal`
— a **raiz não a chamava** para quem tem a área Comercial. Como o cookie dura **12h** e é
`permanent`, fechar o navegador não derruba a sessão: ao reabrir, a aba restaura em `/`, o login
não acontece, e a pessoa caía no Comercial mesmo tendo fixado "Gestão de Estoque" no Portal — o
item de menu prometia o que este caminho desfazia, sem erro nenhum, só a tela errada todo dia.
⚠️ **Só `/estoque/`, nunca `/portal`:** o default da coluna é `'portal'`, então honrar o
`area_padrao` inteiro faria quem NUNCA fixou nada (a maioria) receber a tela de escolha no lugar
do dashboard — consertar quem escolheu incomodando quem não pediu. Gate:
`tests/test_area_padrao_raiz.py`, que trava os dois lados.
🩹 **O padrão vale só para ABRIR, não para navegar** (14/09/2026). A 1ª versão redirecionava
TODA ida a `/` — e `/` é o destino do card Comercial do Portal, do seletor de área e do
"Dashboard" do menu: quem fixou Gestão de Estoque **não entrava no Comercial por clique nenhum**.
Hoje a raiz só desvia quando não é navegação interna (`_navegacao_interna`: `Sec-Fetch-Site`
same-origin ou `Referer` do mesmo host). ⚠️ Aba **restaurada** pelo navegador pode reenviar o
referer antigo e abrir no Comercial — o custo aceito para nunca prender a pessoa numa área.
`codcomprador` (filtro **default** do Compras, não trava) · `relatorios_estoque` (JSONB — quais
relatórios de Compras o usuário recebe por email) · `tema` (`escuro`|`claro`, default `escuro`) ·
`tentativas_falhas`/`bloqueado_ate`/`bloqueios_seguidos` (bloqueio de login).

---

## ✨ Módulo Comercial (features)

- **Dashboard executivo** — KPIs do mês + série 12m + YoY recalculado RCA + Top 10 deptos/vendedores + top clientes. Filtro multi-supervisor.
- **Carteira RFM** — 8 segmentos canônicos + receita/positivação 12m + drill mensal + drill 360° por cliente. Export CSV/PDF.
  - **Carteira por PRAÇA** (09/2026, pedido do João Victor: *"segmentação por praça, respeitando os
    filtros acima"*). Segundo gráfico ao lado da rosca RFM, os dois **abaixo dos filtros** (a rosca
    desceu). Praça = **UF do cadastro** (decisão do Gabriel; a praça do Winthor, `PCPRACA`, não está
    no dataset); com uma UF filtrada desce para **cidade**. Barras horizontais (top 12 + "outras"),
    três medidas (clientes · venda 12m · receita em risco) e **clique na barra vira filtro**.
    ⚠️ **O valor é o cruzamento, não a distribuição**: sai do MESMO conjunto filtrado dos cards e da
    tabela (`_carteira_por_praca`, no laço de `_filtrar_carteira` — zero query), então clicar em
    "Perdidos" mostra ONDE estão os perdidos; UF sozinha seria a distribuição estática que todo
    mundo sabe. Gate: `tests/test_carteira_praca.py`.
  - **Coluna Margem 12m** (10/2026, sugestão do lead na apresentação). `rfm.margem` =
    **lucro 12m ÷ venda líquida 12m** (régua do Dashboard e da Curva ABC); zero query — o
    `lucro_12m` já viajava (é o M do RFM). ⚠️ A Carteira **não tem seletor de período**: "margem do
    período filtrado" é a de 12m, recortada pelos filtros da tela. Calculada em `_filtrar_carteira`
    (não no cache) para valer sem subir a chave da carteira. Venda ≤ 0 → `—`; negativa em vermelho;
    na ordenação "sem margem" fica **sempre no fim**. Viaja no CSV (`Margem12m(%)`) e no PDF.
    Sem card, por decisão. Gate: `tests/test_carteira_margem.py`.
- **Vendedores** — ranking YoY, positivação, cockpit individual.
- **Categorias** — treemap de deptos (tamanho=venda, cor=margem) + top fornecedores + drill.
- **Mix abandonado** — clientes que pararam de comprar um depto há X dias **e passaram do próprio ciclo
  nele**; drill top 5 deptos e fornecedores; export CSV/PDF.
- 🩹 **Régua ÚNICA do ciclo** (17/11/2026, revisão geral pedida pelo João Victor: *"59 dias sem compra
  aparece como Comprando"*). Cinco telas respondiam "esse cliente parou?" com cinco réguas e usavam
  as mesmas palavras com sentidos diferentes. Agora é **uma régua, um vocabulário**:
  `rfm.faixa_ciclo` = os MESMOS cortes da `status_regua_personalizada` (1× / 2× / 3× o ciclo) com os
  nomes **No prazo · Atenção · Atrasado · Parou** (+ **Esporádico** = 1 dia de compra, sem ciclo).
  Muda só o grão em que o ciclo é medido: Carteira/Gerencial no cliente, **Mix no cliente × depto**,
  **Radar no cliente × produto** (`_ciclos_venda_12m`, mesma `rfm.ciclo_pessoal`, só VENDA, 12 m).
  - **Radar (drill e visão por cliente):** situação pelo ciclo, não mais pela janela (perdido ≥ 2×
    janela / parou ≥ janela). Medido no BI: **mais da metade dos "Parou" com histórico estavam no
    ritmo deles** e metade dos "Comprando" comprava 1–2 vezes no ano.
    Card "Fora do ciclo" = Atenção + Atrasado + Parou. A janela segue valendo para o board, para o
    Antes → Agora e para quem não tem ciclo (**sem ciclo, vale a janela** — como a Recuperação).
  - **Mix:** entra o par parado há ≥ N dias **E** fora do próprio ciclo no depto (as duas condições da
    Recuperação) — a lista encolhe. Cards passaram a somar a **lista inteira**
    (`totais`; antes somavam só as 200 linhas da tabela e se chamavam "Receita 12m em risco").
    Lista de fornecedores do filtro = a completa (`/api/radar/fornecedores`; antes top 50 —
    fornecedor menor não aparecia).
  - **Gerencial:** "Dentro do ciclo" = **< 1× o ciclo** (`cobertura.no_ciclo`; antes `ok`+`normal`,
    até 2×). Clientes saíam "dentro do ciclo" aqui e "em risco" na Recuperação ao mesmo tempo; a
    contradição caiu quase a zero. O resíduo é porque a Recuperação mede o ciclo nos 365 dias até a
    ÚLTIMA compra e a Carteira nos 12 meses até hoje (alinhar = mudar a definição do ciclo da
    Carteira; não feito). O % cai, porque deixa de contar quem já passou do ciclo.
    Linha "em dia" segue o toggle (era fixa em 0–30 com o padrão em 60). "Base morta" →
    **"Inativo no ERP (91+)"**.
  - **Carteira / Próximo Pedido:** só o NOME exibido mudou (`rfm.STATUS_CICLO_PT`): "Normal" →
    Atenção, "Atenção" → Atrasado, "Urgente" → Parou. As chaves da API (`ok/normal/atencao/urgente`)
    ficaram — filtros, exports e testes dependem delas.
  - **Vocabulário reservado:** "perdido" = > 365 dias (Recuperação); "em risco" = Recuperação. No
    board do Radar: "Receita em risco" → **Queda de receita**, "Clientes perdidos" → **Não
    recompraram** (CSV: `QuedaReceita`, `NaoRecompraram`).
  - **Última compra = última VENDA** (`_DAX_ULTIMA_VENDA`, CODOPER 'S') no Radar e no Mix: o
    `MAX(DTSAIDA)` contava bonificação (cliente "Comprando" só por bonificação). O Postgres já filtrava 'S'.
  - Chaves de cache com versão: `radar:produto` v2, `radar:cliente` v2, `radar:board` v5,
    `mix:abandonado` v2, `mix:cliente:fornec` v2, `gerencial:cobertura` v2, `mix:ciclos:v1` (global).
  - Gate: `tests/test_regua_ciclo_harmonia.py` + `test_cobertura.py` (inclui "quem está dentro do
    ciclo nunca está em risco").
  - ⚠️ **Achado junto: o ciclo da Carteira era calculado sobre resposta CORTADA.** `datas_t1..t4`
    eram `SELECTCOLUMNS(FILTER(FATURAMENTO_VENDAS…))` — uma linha por ITEM de nota, bem acima de
    100 mil por trimestre, e o `executeQueries` devolvia **100.000 em silêncio**. Parte dos clientes
    ficava **sem nenhuma data** e o ciclo de outros saía longo demais. Agora é
    `SUMMARIZECOLUMNS(CODCLI, DTSAIDA)` só com VENDA (uma linha por cliente × dia, folgada no teto),
    como o modo Postgres e a Recuperação: muitos clientes passaram a ter ciclo (entram no Próximo
    Pedido) e o de outros encurtou. Chave `carteira:full:global:v5`. O Mix inteiro (cliente × depto
    × dia passa de 100 mil) vem em **12 blocos mensais** e bloco no teto **levanta**
    (`_ciclos_venda_12m`).
    **Regra: consulta que devolve exatamente 100.000 linhas está cortada** — agrupe por coluna antes
    de trazer (dia, não item), quebre em blocos e confira o teto.
- 🩹 **Radar — o board contava por VENDA e o drill listava por CADASTRO** (08/2026, achado pelo
  diretor). O board dizia "1 cliente perdido" e o drill abria **"Nenhum cliente"**. As duas telas
  estavam certas, cada uma na sua régua: o board filtrava `FATURAMENTO_VENDAS[CODSUPERVISOR]` (quem
  VENDEU) e o drill `PCCLIENT[CODUSUR1]` (de quem o cliente É). Medido no BI: **21,7% dos clientes**
  (1.502 de 6.922, R$ 6,0 mi em 12m) são atendidos por vendedor de outro time — não é caso isolado.
  Agora as duas pontas partem do MESMO conjunto (`_radar_frag_codcli`), coerente com Carteira,
  Categorias, Mix e Tendências, que já usavam cadastro.
  - ⚠️ **Só o caminho admin/viewer COM filtro mudou.** Sem filtro o admin segue sem restrição
    (fragmento `''`, a visão padrão da tela) e o não-admin segue no `_frag_codcli_cadastro` — que é
    trava de RBAC, não filtro de tela. Por isso ninguém tinha visto: usuário comum nunca cai no caso.
  - ⚠️ O caminho **postgres já usava cadastro** — era o Power BI que destoava. Os dois estão alinhados.
- 🩹 **Radar — "Clientes perdidos" era um SALDO, não os clientes que pararam.** A conta era
  `DISTINCTCOUNT(anterior) − DISTINCTCOUNT(recente)`: se 20 clientes param e 20 novos entram, o saldo
  dá **zero** e esconde os 20 que saíram. Medido no BI (janela 60d): dos 1.557 produtos do board,
  **1.091 (70,1%) subestimavam**, escondendo **14.193 clientes** no total — o 57889 mostrava **28**
  quando **266** pararam, e vários mostravam **zero** com mais de cem clientes parados. E a coluna é
  opção de **ordenação** do board, então o ranking saía errado.
  - A régua certa é **diferença de CONJUNTOS**: quem comprou na janela anterior e cuja ÚLTIMA compra
    do produto ficou antes da janela recente.
  - ⚠️ **Resolvido no DAX, não em Python.** Os pares produto×cliente são ~**119 mil** em 60 dias e
    ~**158 mil** em 90, e o `executeQueries` corta em **100.000 em silêncio** — trazer os pares teria
    criado um bug pior que o original. Custo medido do DAX: **1,5s**, 2.497 linhas, em paralelo.
  - ⚠️ A chave do cache do board ganhou **`v` (versão do payload)**. Sem ela, um deploy que muda a
    forma ou o significado do board segue servindo o payload velho até o TTL expirar, sem erro — foi
    o próprio teste que expôs isso. **Suba o número sempre que mudar o resultado da função.**
  - ⚠️ **Board e drill continuam com números diferentes, e é legítimo:** o board compara duas janelas
    (60 vs 60 dias) e o drill olha **12 meses**. São perguntas diferentes, e o tooltip declara.
    `CliRec`/`CliAnt` seguem expostos ("quantos compraram em cada janela"), só não formam mais o
    `clientes_perdidos`.
- **Radar — 4 cards de total no board** (10/2026, pedido do João Victor: *"um card com o total de
  receita perdida"*): **Queda de receita** · **Produtos em alta** · **Saldo do período** ·
  **Concentração da queda** (top 10). `totais` no `/api/radar/board` (`_radar_totais`), zero query:
  o payload cacheado ganhou `por_fornec` (venda anterior/recente e crescimento de TODOS os produtos,
  por fornecedor — o filtro de fornecedor recorta os quatro), chave `v`=3.
  - ⚠️ **A queda é BRUTA** — o board descarta quem cresceu. Sozinha, "R$ 150 mil em queda" num
    vendedor que cresceu no total assustaria sem motivo; por isso o saldo vai ao lado.
  - ⚠️ Soma a **lista inteira**, nunca o top 200 da tabela. E **não** há card de "clientes
    perdidos": o mesmo cliente que parou 5 produtos contaria 5 vezes.
  - O nome evita "Receita perdida" (já é a "Receita perdida acumulada" do Gerencial).
    Gate: `test_radar_board_totais_somam_lista_inteira_e_trazem_o_saldo`.
  - **Queda × Em alta são um par de abas da tabela.** Clicar em "Produtos em alta" troca a
    tabela para os produtos que CRESCERAM (`?lista=alta`, colunas receita ganha · % alta ·
    clientes antes→agora; venda anterior zero = "novo") — responde "o cliente parou ou trocou
    de item?". Os cards não mudam; CSV/PDF e o drill do produto seguem a lista ativa. A lista
    vem do mesmo payload (`alta`, chave `v`=4). Saldo e Concentração **não** são clicáveis: um é
    conta, o outro são as 10 primeiras linhas da própria tabela.
    ⚠️ Ordenar por **% de alta** traz itens de base minúscula ao topo (na demo: ~R$ 21 → ~R$ 1.170, +5.362%) —
    é a ordenação secundária; a padrão é receita ganha.
- **Tendências** — cohort retention heatmap (M+0..M+12) com filtros vendedor/supervisor em cascata.
- **Curva ABC** (09/2026, pedido do João Victor: *"uma gerente me pediu a curva ABC de produtos do
  time dela"*) — produtos do **escopo** ranqueados por venda líquida 12m, Pareto **A ≤ 80% · B ≤ 95% · C**
  (os mesmos cortes do Compras), KPIs por classe clicáveis, gráfico de Pareto (top 100), tabela
  ordenável com filtros de classe/depto/fornecedor/busca, export CSV/PDF e drawer do item (série
  mensal no escopo + quem do time vende). Motor puro em **`curva_abc.py`**; endpoints `/api/abc*`.
  - **Mora no COMERCIAL, não no Compras — e a razão é o modelo de dados, não organização.** O
    pedido original era "um filtro de time na gestão de estoque". Lá o estoque, o giro e a
    cobertura **não têm dono** (o snapshot é por filial, `_build_produtos` não tem
    `CODUSUR`/`CODSUPERVISOR` em query nenhuma): um filtro de time recortaria só a venda e deixaria
    saldo/cobertura/parado da empresa inteira ao lado — o defeito de dois universos que o módulo
    mais repete. E o universo do Compras é o **snapshot**: produto que o time vende mas está zerado
    hoje some (o bug do YoY de fornecedores de novo). Curva do time sai do **fato**.
  - **Régua de VENDA (quem vendeu)**, não de cadastro. Medido no BI real em 15/09/2026 (12m): nos
    4 times de campo grandes as duas réguas concordam em **97–99,8%** das classes e a venda difere
    < 4%; em **Lojas e Diretoria divergem 40–66%** (cliente cadastrado num time, vendido por outro).
    A tela declara a régua na 1ª linha. Se a gerente for de Lojas/Diretoria, o número dela **não
    vai bater com a Carteira**, que é por cadastro — e é por construção.
  - **A curva do time é MATERIALMENTE diferente da da empresa** — sem isso a aba seria redundante.
    Medido: entre **17% e 40% dos produtos mudam de classe** quando a curva é do time (AFONSO
    82,8% iguais · G. VITÓRIA 60,0%). E 75–82% da venda de cada time de campo já vem de produtos A
    da empresa: o mix grosso é o mesmo, a diferença está na cauda.
  - **Acesso = RBAC que já existe** (decisão do Gabriel): admin/viewer vê tudo e filtra por
    `?supervisor=`/`?vendedor=` (os mesmos helpers do Radar); supervisor vê o(s) time(s) dele;
    vendedor só ele. A querystring **não amplia** escopo de quem não é admin
    (`_radar_vendedor_filtro`/`_supervisores_filtro` devolvem `None`). Gate: `test_vendedor_fica_no_proprio_escopo_e_ignora_querystring`.
  - ⚠️ **Fonte única de "curva A" no app.** `curva_abc.classificar` replica a regra do
    `estoque/core._aplicar_curva` (fronteira inclusiva, venda ≤ 0 = C) e **não a importa** de
    propósito — o Comercial não pode depender do pacote de Compras, que é módulo opcional por
    instância. O gate `test_mesma_regua_do_compras` compara as duas em 20 amostras aleatórias.
    Pareto degenerado (1 item = 100%) cai em **C** nos dois — travado para ninguém "consertar" só
    de um lado.
  - ⚠️ **Amostra pequena AVISA, não esconde** (`AMOSTRA_MIN_PRODUTOS`=200 / `AMOSTRA_MIN_VENDA`=
    R$ 100 mil): E-COMMERCE tem 266 produtos e R$ 42 mil em 12m, GLEICIANE 51 — "curva A" de 5
    itens é ruído. A tela entrega a lista com faixa amarela e cards sem cor.
  - ⚠️ **Filtro de tela viaja no export** (`curva_abc.filtrar` no servidor reaplica classe/depto/
    fornecedor/busca) — a armadilha que o Compras já pagou. O resumo do PDF é do **escopo inteiro**
    (a classe é relativa ao todo), só a tabela sai recortada. `CODEPTO` passa por `_cod_str` nas
    duas pontas (float no BI, int no Postgres). Gate: `test_export_csv_sai_com_o_filtro_da_tela`.
  - Custo: **1 query** por escopo (produto × 12m, ~2,5 mil linhas; medido 7,3 s para todos os
    times de uma vez), cache 1h com `v` na chave. Modo BD em `provider_sql.abc_produtos`.
  - 🚧 **Fase 2 (quando o diretor liberar): comparativo com a empresa, só admin.** Mesma tela,
    colunas "classe na empresa"/"share do time" e bloco "Oportunidades" (A da empresa que o time
    vende como C ou não vende). Medido: para cada time existem **26 a 174** desses produtos — o
    maior time vende **0,2%** do produto A nº 1 da empresa (48957, R$ 229 mil). A gerente **não vê**
    a empresa (RBAC); se a lista tiver de chegar a ela, é por export/e-mail do admin. Pergunta
    aberta: régua VENDA × CADASTRO importa em Lojas/Diretoria e o comparativo herda a escolha.
  - **Período selecionável — 12 · 6 · 3 meses · mês atual** (17/09/2026, pedido do João Victor:
    *"uma janela de 12 meses muda muito a performance do produto"*). `?periodo=` em `/api/abc*`,
    tokens em `curva_abc.PERIODOS`. ⚠️ **A curva é o Pareto DA JANELA: trocar o período muda quais
    itens são A/B/C** — aqui é o desejado (é o oposto da nota do Compras, onde a janela foi travada
    de propósito); a régua da tela avisa fora do 12m. Mês atual = 1º dia até hoje, parcial, e a
    tela mostra o intervalo real ("mês atual · 01–17/09"). O piso de VENDA da amostra escala com a
    janela (`AMOSTRA_MIN_VENDA × meses/12`; mês atual vale 1) — senão todo time cai na faixa
    amarela no dia 3; o de PRODUTOS não. A **série do drawer fica sempre em 12m** (contexto — em
    "3 meses" viraria 3 barras), com a janela ativa em destaque; "quem vende" segue a janela.
    `periodo` entra na chave de cache (`v`=2) e no nome do arquivo (`curva_abc_3m_…`). Modo BD:
    `periodo_sql` ganhou `6m`/`3m`.
  - **Margem por item e por classe** (17/09/2026, pedido do João Victor). Régua do Comercial:
    **`LUCRO TOTAL ÷ VENDA LÍQUIDA`** (a mesma do Dashboard e da Categorias — NÃO a das Metas, que
    divide pelo bruto), **ponderada no período** (Σ lucro ÷ Σ venda), nunca média de margens
    mensais. Uma medida a mais na mesma query. Aparece na coluna da tabela (ordenável, negativa em
    vermelho — é informação, não erro), nos 3 cards ("carro-chefe é 80% da venda com X% de
    margem"), no CSV/PDF e na série do drawer. Item sem venda → `None`/"—".
  - **Supervisor ESTREITA o próprio escopo** (17/09/2026, o supervisor da loja *"não consegue
    filtrar time e vendedor"*). Os filtros Supervisor/Vendedor eram só admin/viewer — trava certa
    (querystring não amplia), feature faltando (não dava para ver a curva de UM RCA do time).
    `_abc_supervisores_filtro`/`_abc_vendedor_filtro`: supervisor multi-área escolhe um dos times
    dele (subconjunto de `codsupervisores`); vendedor só se o `codsupervisor` do cadastro está nas
    áreas dele; fora disso → ignorado (curva do time, não 403). O RBAC **fica sempre no filtro**
    (`CODSUPERVISOR IN {áreas} && CODUSUR = v`) — RCA que mudou de time no fato não traz venda de
    outro time. O front mostra o filtro Time só com >1 área e a lista de vendedores só dos times
    dele. Os helpers do Radar **não mudaram** (5 abas dependem da semântica atual). ⚠️ Lojas e
    Diretoria: a régua é VENDA, então "o RCA X" é o que o X **faturou** — se a loja fatura por
    código de balcão, o filtro por RCA dá quase nada. Confirmar com o cliente como a loja fatura.
  - **Filtro de CLIENTE** (21/09/2026, pedido do João Victor: *"vc vai conseguir colocar o filtro de
    cliente aqui?"*). É **escopo, não filtro de tela**: as linhas são por produto, sem dimensão de
    cliente, então a curva do cliente é o Pareto das compras DELE, recalculado no servidor como
    time/vendedor (`?codcli=` em `/api/abc*`, `_abc_cliente_filtro`). Type-ahead pelo
    `/api/_internal/clientes-busca` (o mesmo do Mix/Radar, já dentro do RBAC). Vale para todo
    papel — e o **RBAC continua no filtro** (`CODUSUR/CODSUPERVISOR && CODCLI`): o vendedor vê o
    que ELE vendeu ao cliente, nunca amplia.
    ⚠️ **Com cliente ativo o aviso de amostra pequena NÃO acende** — um cliente compra 30-80 itens,
    amarelo permanente vira ruído. Em vez de esconder, a régua declara o que a curva é (*"concentração
    do que ele compra, não Pareto estatístico"*) e os cards saem coloridos. Decisão do Gabriel.
    ⚠️ O **drawer segue o cliente** (a chave `abc:produto` levou `codcli`, `v`=3) — senão tabela do
    cliente com série da empresa. A coluna "Clientes" some (seria sempre 1). Régua VENDA × CADASTRO:
    o type-ahead lista a carteira (cadastro) e a curva mede venda — para cliente de Lojas/Diretoria
    o vendedor pode achar o cliente e ver menos do que a Carteira mostra, por construção.
    Validado na demo: BOM PRECO (5043) sai com 235 itens / R$ 23.277 contra 3.659 da empresa; drawer,
    CSV e "Limpar filtros" honram o cliente. Fase 2 (cliente × empresa: o que ele não compra)
    **não** foi pedida — "fase 1 basta".
  - 🩹 **Totais "errados": venda fora da régua do RCA e cards fora do filtro** (12/11/2026, João
    Victor: *"esses valores totais estão errados… parece não respeitar o filtro de fornecedor ou do
    time"*). Dois defeitos, medidos no BI:
    1. **A venda saía ~1% ACIMA do Dashboard em todo time** (time 17: R$ 28,71 mi × 28,44 mi; 19,
       15 e 4 idem). A curva usava `[VENDA LIQUIDA]`/`[LUCRO TOTAL]` com `FILTER(FATURAMENTO_VENDAS, …)`
       e a devolução não saía na régua do RCA — no time 19, R$ 28 mil descontados de R$ 170 mil.
       Hoje `_abc_medidas_rca` faz a conta do `expr_venda_liquida_rca` (bruta por DTSAIDA −
       devolução e avulsa por DTENT, escopo nas TRÊS tabelas), agrupando por dimensão comum
       (`PCPRODUT`, `CALENDARIO`, `PCUSUARI`) — tabela, drawer e "quem vende". Bate no centavo
       com o RCA. A margem não mudava (o erro era proporcional).
       ⚠️ **Filtro de COLUNA, não `FILTER(tabela)`**: mesmo número, **124 s × 1 s** na empresa
       inteira (armadilha nº 24). Cada predicado do `_abc_escopo_frag` é de uma coluna só.
       ⚠️ Os totais caem ~1% e itens perto dos cortes 80/95 podem trocar de classe, sem ninguém
       mexer na operação — avisar. Cache `abc:full`/`abc:produto` `v`=4.
    2. **Os cards eram sempre do escopo inteiro**; fornecedor/depto/busca só recortavam a tabela.
       Hoje cards e resumo do PDF somam o RECORTE (`resumoDe` no front, espelho de
       `curva_abc.resumo`), com a classe de cada item ainda vinda da curva do escopo. A classe
       **não** recorta o resumo (é o que os cards separam). No recorte, "Concentração" vira "Itens
       A no recorte" — "X% dos itens fazem 80% da venda" não vale para o subconjunto. O Pareto
       continua sendo a curva inteira, e a tela diz.
    ⚠️ **A mesma medida nativa segue em ~30 consultas** (Carteira, Categorias, Radar, Mix, top
    deptos…), aceita como "ranking, não soma" (comentário no `api_dashboard`). Onde virar TOTAL em
    R$ ao lado de uma tela RCA, vai divergir ~1% do mesmo jeito.
    ⚠️ Modo postgres (`provider_sql.abc_produtos`) soma só a venda bruta, sem devolução — a demo.
    Gate: `tests/test_abc_regua_rca_e_recorte.py`.
  - Gate: `tests/test_curva_abc.py` (37 testes: motor, RBAC, cache por escopo, export, amostra,
    drawer, período, margem, estreitamento do supervisor, cliente, modo postgres).
- **Metas** — réplica das 4 telas META (Venda/Rentab/Clientes/Mix): meta própria (Postgres) × realizado (2º dataset META) × projeção, drill de vendedores, editor admin.
  - ⚠️ **A `% Margem` divide pelo realizado BRUTO** (com bonificação), nunca por `venda_sb`
    (`[Realizado Sem Bonus]`). É a régua da medida oficial `[MARGEM(%)]` do dataset META
    (`[LUCRO TOTAL] ÷ [VENDA TOTAL]`, com `[VENDA TOTAL]` ≡ `[Tem Pedido]`) — conferida ao vivo nos
    9 supervisores, batendo na 4ª casa. Dividir pelo sem-bônus inflava em até **6,3 p.p.**
    (FABIANE BA 30,48% contra 24,22% do BI) e passou 4 semanas em produção porque o erro **cresce
    com o bônus do time**: em jun/2026 a bonificação era 1% da venda e a conta errada parecia certa;
    em ago/2026 é 7,5%. Regra geral pra qualquer % novo: se ele **não se reproduz com os números
    que a própria tela mostra**, ele está errado. Gate: `tests/test_margem_bonus.py`.
  - ⚠️ **Mock de metas sem `[venda_sb]` não testa nada de margem** — o `or` do fallback usa o bruto
    e o teste passa mesmo com a fórmula errada. Foi assim que o gate ficou cego. Todo fixture de
    metas leva `[venda_sb]` **diferente** de `[venda]`.
- 🧭 **Melhorias do Comercial (09/2026)** — pedido de 7 itens do cliente + alinhamentos com o João
  Victor. **Plano, decisões e todas as medições em [docs/comercial/PLANO_MELHORIAS_COMERCIAL.md](docs/comercial/PLANO_MELHORIAS_COMERCIAL.md)**
  (leia antes de mexer). Resumo do que existe:
  - 🩹 **Positivação dos vendedores (tela Vendedores + cockpit) estava errada desde o Patch L**
    (06/2026): clientes que compraram DO RCA em 12m (régua de VENDA) ÷ cadastro INTEIRO dele
    (42 mil, com 33,9 mil bloqueados) → **37 de 97 RCAs acima de 100%** (máx. 8.600%), top 1 em 22%.
    O Patch L acertou ao descartar a medida do BI (`[TAXA POSITIVACAO CLIENTE]` = clientes ÷ um
    denominador de 43 mil num mês), mas a conta nova nunca foi conferida com dado real (a fixture
    tinha 124/200, universos coincidindo). Hoje (`positivacao.py`, mês FECHADO):
    **cobertura da base** = clientes da base ativa (cadastro `CODUSUR1` + compra em 12m, SEM filtro
    de bloqueio — 965 bloqueados compraram) atendidos POR ELE ÷ base; **fora da base** em 4 tipos
    (colega · liberado pela regra comercial dos 60 dias · código fictício · RCA inativo — os dois
    últimos são cadastro a transferir); **alcance** (pode passar de 100%, informativo). Base < 5 →
    `—` (caixa/balcão). ⚠️ O número muda sem ninguém mexer na operação (JOSE JUNIOR 22% → 64%).
    Gate: `tests/test_positivacao.py`.
  - **Mix · Deptos · Marcas por cliente** (Vendedores): SKUs, departamentos e marcas distintos por
    cliente atendido no mês fechado. Correlacionam 0,87–0,94 entre si. Mesma query dos atendimentos
    (`_carregar_atendimentos_rca`, RCA × cliente × mês) — zero query extra.
  - **Curva ABC de CLIENTES na Carteira** (coluna, chips A/B/C, card de positivação por classe).
    ⚠️ Regra única: classe do **início do mês** (Pareto 80/95 dos 12 meses FECHADOS anteriores).
    Incluir o próprio mês infla a positivação ~2,5–3 p.p. (medido). Card: mês fechado + mês corrente
    até o dia N × mesmo dia do mês anterior. Medido ago/26: A 80,9% · B 56,1% · C 22,3%.
  - **Página Recuperação** (`/recuperacao`, `recuperacao.py` + `potencial.py`): carteira em risco ×
    recuperada + dinheiro na mesa. Em risco = **mais de 60 dias** sem comprar (regra comercial,
    decisão do João) **e** além do ciclo do cliente; perdido > 365 (parâmetro); 91+ = inativo no ERP
    (marca). Crédito da recuperação para **quem vendeu**, dono do cadastro ao lado. **Ponte do mês
    fecha no zero** (só a da empresa; por time são duas colunas: da sua base × por você). Venda
    perdida = **valor mensal** (venda 12m até a última compra ÷ 12). Lista de risco ordenada por
    valor × **chance de voltar** medida (61–90 d 32,5% · 91–180 d 15,2% · 181–365 d 4,6%) — NÃO
    pela `prioridade_contato` do Próximo Pedido, que explode com ciclo curto. Dinheiro na mesa =
    camada a (em risco) + camada b (positivação abaixo do p75 do universo por classe, SEM os clientes
    em risco — nada conta duas vezes). ⚠️ A antiga "Receita em risco" do Gerencial/Próximo Pedido
    (acumula meses de atraso) foi renomeada para **"Receita perdida acumulada"**. O Radar usa
    "Receita em risco" com um 3º sentido (queda de receita) e não foi mexido.
    Dado: cliente × vendedor × dia, 26 meses, em **blocos de 4 meses** (o `executeQueries` corta em
    100 mil linhas em silêncio; bloco no teto levanta erro). Base calculada 1×/h por processo.
    Gates: `test_recuperacao.py`, `test_potencial.py`, `test_recuperacao_endpoint.py`.
    - 🩹 **As contas fechavam; a LEITURA não** (05/10/2026, Gabriel: *"acredito que não está
      batendo, mas não sei explicar o porquê"*). Conferido nos prints: ponte, saldos por time e
      linha do vendedor fechavam. Cinco causas de leitura, todas corrigidas na tela:
      (1) "recuperados" tinha dois sentidos — a ponte conta só os do **risco**, a coluna "Recuperado
      da base" somava os da base **perdida** (agora abre em "X do risco + Y da perdida");
      (2) o saldo vinha de "entraram", que a tabela não mostrava (coluna nova **Entraram em risco**);
      (3) R$ de duas réguas na mesma linha — ao lado do recuperado é **venda no mês**, no saldo é
      **valor mensal** (cabeçalhos declaram);
      (4) "De outra base" era de mão única — nova coluna **Por outros** (`rec_por_outros`: cliente
      da base recuperado só por quem não é o dono), e a linha fecha:
      `da base = (por ele − de outra base) + por outros`;
      (5) a lista é **hoje** e a ponte é o **fim do mês** — as duas datas escritas.
      "Saldo" virou **"Variação do risco"** e a faixa da ponte fala em verbo ("cresceu 179
      clientes") — "+179" em vermelho era lido como ganho. Cache `recuperacao:resumo:v3`.
      Gate: `tests/test_recuperacao_leitura.py`.
    - **Gráfico de 12 meses = MOVIMENTO** (05/10/2026, João: *"rapidamente identificar se a
      empresa, time ou vendedor está perdendo mais cliente do que recuperando"*). Era linha de
      ESTOQUE em risco × barra de VENDA recuperada — duas réguas que não respondem isso, e o João
      leu "perdeu mais" num mês em que o vendedor melhorou. Hoje: barra **entraram em risco** ×
      **recuperados do risco** + linha da **variação**, alternando **Clientes | R$/mês**; o balão
      traz o saldo, o estoque no fim e a venda aos recuperados. Mesma `serie` (ponte de cada mês),
      zero query. ⚠️ A cor do R$ segue o **próprio** sinal (`clsSinal`): clientes e R$ podem
      discordar (abr/26 do Eliedson: −1 cliente e +R$ 818/mês).
    - **Período, mês em curso e saldo com a perdida** (06/11/2026, João: *"colocar tipo para puxar: mês
      atual, 3 meses, 6 meses, ano"* e *"ele recuperou 24, entraram 20, e fica +1 porque 3 estavam como
      perdidos"*). `?periodo=` em `/api/recuperacao` e nas listas: fluxos somam (`somar_pontes`,
      `somar_placares`), posição é a do fim, e 3/6 meses e Ano contam só meses fechados. Conferido no
      BI: a ponte fecha em todos. Eventos × clientes: 12 m são 5.572 recuperações de 3.549 clientes,
      então o card e a lista (`juntar_recuperados`, ×N) declaram. Sem seleção livre: mês salteado
      quebra a ponte.
      - 🩹 **O mês em curso calculava o fim no FUTURO** (dia 1º do mês seguinte): em 06/11 a tela dizia
        729 entradas e 2.948 em risco, contra 100 e 2.457. `movimentos(..., hoje)` põe o teto; o fim
        passa a ser a lista "em risco hoje". A camada de positivação do dinheiro na mesa usa o último
        mês fechado (no mês em curso dava R$ 1,23 mi contra R$ 388 mil de outubro).
      - 🔄 **Saldo = TODOS os recuperados da base − entraram.** Quem entrou em risco, virou perdido e
        voltou ficava −1 para sempre. A ponte não muda (a perdida não passa pelo estoque em risco), e o
        saldo nunca foi a variação do estoque: "viraram perdidos" fica fora dele. Efeito em out/26:
        −165 → −138, 17 de 115 vendedores mudam, 4 saem do negativo. Vale também na Evolução
        (`linha_de`), sem degrau. Chaves `recuperacao:resumo:v6`, `evolucao:…:v5`.
        Gate: `tests/test_recuperacao_periodo.py`.
    - 🔄 **SINAL INVERTIDO: "Saldo de recuperação" = recuperados do risco − entraram**
      (06/10/2026, João: *"na nossa cabeça + é bom e − é ruim… quem fez um bom trabalho fica
      negativo"*). Era entraram − recuperados (positivo = ruim), decisão dele de 29/09 que não
      sobreviveu ao uso. **Positivo/verde = recuperou mais do que perdeu**; a linha do gráfico acima
      do zero = bom. Vale na ponte, nas colunas de time/vendedor, no gráfico e na aba **Evolução**
      (`saldo`/`saldo_medio`, que era `variacao`). Mesma informação, só o sinal — mas mexe no
      significado do campo `saldo` do placar: cache `recuperacao:resumo:v4` e `evolucao:…:v2`.
      O "% da base em risco" NÃO inverteu: é estoque, menor continua melhor.
  - **Plano de ação por cliente** (CRM leve, `plano_cliente.py` + `static/plano-cliente.js`, tabela
    `cliente_plano`): 6 status de um toque nas listas (Próximo Pedido, Recuperação, ficha do cliente).
    - 🩹 **"Registrado em 13:38" eram 10:38** (05/10/2026). A mesma armadilha do `multpel_log` em
      08/2026: `criado_em` nasceu `TIMESTAMP` sem fuso e o `NOW()` roda no banco (outra stack, UTC).
      Virou `TIMESTAMPTZ` (migration guardada por tipo, em `init_db.py` e no `_PLANO_DDL`) e a tela
      recebe a hora de Brasília (`plano.hora_local`). Errava também a **data** das 21h à meia-noite —
      e é pela data que o acompanhamento separa "atual" de "anterior à compra". ⚠️ No Postgres
      local (fuso de Brasília) o defeito não aparece; o gate é o teste puro.
    - **✕ para excluir registro preenchido errado** (05/10/2026). O autor exclui o PRÓPRIO até
      **24 h** depois de registrar; admin, qualquer um. Exclusão **lógica**
      (`excluido_em`/`excluido_por`) + `plano:excluido` no `multpel_log`: some da tela e do selo, o
      rastro fica. `DELETE /api/plano/<codcli>/<id>`. Gate: `tests/test_plano_fuso_exclusao.py`.
    - **Filtro por plano nas listas da Recuperação** (06/10/2026: "o supervisor precisa saber quais
      clientes precisam ser transferidos"). `?plano=sem|com|<status do último registro>` em
      `/api/recuperacao/listas` e no CSV (`_recup_com_plano`). ⚠️ Aplicado **antes** do corte de
      300 linhas — filtrar na tela esconderia em silêncio quem está depois da 300ª. Valor
      desconhecido não filtra. CSV ganhou "Plano (último)" e "Data do plano".
      Gate: `tests/test_recuperacao_plano_filtro.py`.
  - **Tratativas** (`/tratativas`, `tratativas.py`, 26/11/2026) — o histórico do plano do cliente
    visto pelo LÍDER. A tabela `cliente_plano` já guardava tudo (só INSERT, exclusão lógica); a tela só
    mostrava cliente por cliente. A página traz ritmo semanal, conversão, tabela por pessoa (clique =
    filtra), retornos vencidos sem nada desde então, transferências sem dono, as últimas tratativas e a
    **linha do tempo do cliente** (tratativas + notas dos últimos 12 meses + troca de vendedor da
    `carteira_foto`). Escopo = o da carteira (`_carteira_no_escopo`); "comprou" = a MESMA base da
    Recuperação (`_carregar_compras_dia`).
    - ⚠️ **Conversão só das AÇÕES** (ligação, retorno, sem contato) e **sempre por faixa de dias sem
      compra**. "Pedido feito"/"prometido" são resultado e converteriam sozinhos; e quem só trata
      cliente ativo converte quase tudo — um número bruto por vendedor engana.
    - Janela de **15 dias** (com 30, o último mês ficaria sem número). O dia que vale é o em que o
      registro foi FEITO (não a `data_acao`, que aceita 60 dias para trás). Clique duplo no mesmo
      minuto conta uma vez.
    - Retorno cumprido = registro ou compra até 1 dia depois da data marcada. Transferência pendente =
      ninguém além de quem transferiu registrou nada e o cliente não comprou.
    - Gate: `tests/test_tratativas.py`. ⚠️ QA local sem Redis: cada leitura de cache espera o timeout
      (rota de minutos) — trocar `server._R` **e** `server._R_LOGIN` por fakeredis.
    - **Demo:** `_seed_demo/seed_tratativas_demo.py` gera as tratativas sintéticas (sem elas a página
      abre vazia na apresentação). ⚠️ O bootstrap só o roda em demo NOVA — na demo já no ar, rodar uma
      vez no container: `DEMO_SEED=1 python -X utf8 _seed_demo/seed_tratativas_demo.py`
      (detalhes em `_seed_demo/HANDOFF.md`). Gate: `tests/test_seed_tratativas_demo.py`.
  - **Performance Comercial** (`/performance`, `performance_comercial.py`): nota 0–10 do mês fechado,
    pesos do cliente (Rentab 35 · Cobertura 25 · Mix 20 · Receita 10 · Frequência 10) editáveis no
    Admin **por competência**. Rentab/receita/mix = % de atingimento da meta do Metas (absoluto mede
    território: BA ~+4 p.p. de margem); cobertura = da base **ajustada pela classe ABC**; frequência =
    pedidos/cliente. Ranking **por universo** (campo · lojas · telemarketing, via TIPOVEND); cobertura
    e frequência em escalas p10→0/p90→10 congeladas (`NOTA_VERSAO`). Sem meta → nota PARCIAL
    renormalizada (mín. 35% do peso). Fora: base < 5 e canais e-commerce. Gate: `test_performance_comercial.py`.
    - 🩹 **Atingimento de meta em FAIXAS do cliente** (28/09/2026, João: *"tem vendedor com 100% da
      meta de rentabilidade e nota 7,6"*). A escala provisória linear 70%→0 / 110%→10 fazia bater a
      meta valer **7,5**. Hoje, para rentabilidade, receita e mix nos três universos:
      **< 85% → 0 · 85–89,99% → rampa 6→7 · 90–99,99% → 9 · ≥ 100% → 10** (`nota_atingimento`,
      `NOTA_VERSAO` 2). É régua de META, não de dispersão: 90% e 99% valem o mesmo de propósito, e os
      degraus não oscilam sozinhos (meta cadastrada, mês fechado — ≠ Compras). ⚠️ O salto em 85%
      (0 → 6) é decisão dele: com rentabilidade pesando 35, 84,9% × 85% são ~2,1 pts na nota final.
      ⚠️ **Muda a nota de quase todos sem ninguém mexer na operação** — avisar antes de publicar.
    - ⚠️ **O % de atingimento sai TRUNCADO a 1 casa, nunca arredondado** (tela `pctAting` e IA
      `_valor_ind`): 99,96% arredondado viraria "100,0%" ao lado de nota 9. O servidor arredonda a
      6 casas antes de pontuar, senão 180.000 ÷ 200.000 cairia na rampa por resíduo de float.
    - **Nota parcial fica SEM CLASSIFICAÇÃO** (28/09/2026, João: *"vale para todos"*). Continua com
      nota (em cinza, sem cor de placar), mas sem posição e fora do "de N" (`classificavel`). Antes, a
      Ellen com só cobertura + frequência (35% do peso) estava em 7º de 46.
    - **Filtro de Time** e **cabeçalho fixo** (28/09/2026). O filtro é no cliente (o payload já traz
      o time e o RBAC já recortou); com time escolhido a posição é **dentro do time** e a geral vai
      embaixo. Aparece só com 2+ times na aba.
- 🩹 **Cliente EXCLUÍDO no Winthor seguia na carteira** (10/2026, João Victor: *"no sistema de força de
  vendas do Juliano tem 41 clientes ativos, na JOGA tem 46; tirando os 5 citados, bate certinho"*). Os
  5 foram excluídos em 26/06/2026 ("CLIENTE NAO COMPRA MAIS") com o `CODUSUR1` intacto, e nada no
  Comercial lia o `PCCLIENT[DTEXCLUSAO]`. Medido: 16.795 excluídos no cadastro, 223 na carteira de 24
  meses; no mês fechado de set/26 a base de cobertura cai de 6.828 para 6.785, e o JULIANO de 45
  (77,8%) para 40 (87,5%) — 5 clientes que nunca iam comprar punham teto na meta de 100%.
  - **A régua NÃO muda** (decisão do Gabriel): dono = cadastro. O João chegou a pedir "trazer na
    carteira de quem vendeu" e foi recusado — é o defeito de réguas misturadas do Radar.
  - **Sai pela DATA**, não de uma vez: `_finalizar_carteira` tira os excluídos da carteira de HOJE
    (mesmo lugar e mesma consequência do CONSUMIDOR FINAL — a venda segue nos totais), e as contas
    de mês passado os devolvem até o dia da exclusão (`_dono_em`; a foto de set–out/26 gravou os
    excluídos e passa pelo `_sem_excluidos_ate`). Assim a Evolução mostra a cobertura subindo quando
    o vendedor limpou a carteira, em vez de reescrever o passado.
  - **Na Recuperação o excluído vira PERDIDO na data** (`recup.marcar_excluidos` + `estado_em`): sai
    da lista de risco e, no mês da exclusão, pelo "viraram perdidos" — a ponte segue fechando no
    zero (conferido nos 14 meses no BI). ⚠️ Quem COMPROU e foi excluído no mesmo mês (4 casos) saía
    pelos recuperados **e** pelos viraram perdidos: o `virou_perdido` passou a exigir `not
    recuperado`. Também sai do "dinheiro na mesa" (`_recup_potencial`). Comprou depois da exclusão
    (2 casos em 2025, loja e e-commerce) → régua normal a partir da compra.
  - ⚠️ Consulta à parte (`_clientes_excluidos`), **não** coluna na `meta` da carteira, que já está no
    limite em que o executeQueries trunca. Erro do Power BI dentro do 200 levanta e não é cacheado.
    Demo: a base sintética não tem a coluna → nada muda lá.
  - ⚠️ **A cobertura sobe sem ninguém mexer na operação** (20 vendedores com a base alterada), uma
    vez. Chaves subidas: carteira v4, recuperação v5, ranking/vendedor v4, evolução v4, performance `:b2`.
    Gate: `tests/test_clientes_excluidos.py`.
- **Gerencial — clientes na própria tela** (10/2026, pedido do João Victor: *"temos que ir para outra
  tela para dar tratativa… trazer os clientes abaixo dessa tabela e, clicando nas linhas acima,
  filtrava automaticamente"*). No time ou no RCA, a lista sai abaixo das faixas (`/api/carteira/clientes`,
  mesmo RBAC da Carteira), filtrada pela faixa clicada, com o selo do plano de ação. Na Empresa segue
  o deep-link para a Carteira.
  - 🩹 **O 91+ ganhou teto de 365 dias** (também no deep-link). O placar só conta a base ativa
    (`cobertura.na_base`), e o link levava `dias_min=91` sem topo: a Carteira abria com clientes de
    até 24 meses, mais do que a linha clicada dizia. Gate: `tests/test_gerencial_lista_clientes.py`
    (o total da lista é o da linha, faixa a faixa).
- **Evolução da carteira** (`/evolucao`, `evolucao_carteira.py`, 10/2026, pedido do Gabriel: *"um
  histórico de performance na gestão de carteira, igual temos na gestão de estoque… quem usa a
  plataforma versus quem não usa"*). 12 meses fechados por empresa → time → vendedor: **cobertura**
  (régua única, `cobertura_por_dono` no fim de cada mês — o último mês bate com a Performance, gate),
  **% da base em risco** e **variação do risco** (placar da Recuperação), + **uso da plataforma**.
  - ⚠️ **Ao contrário do estoque, quase nada é gravado.** Venda é EVENTO: a série se recalcula para
    TRÁS a partir do fato, e mudar a régua refaz o passado sem degrau. Só o que o sistema
    SOBRESCREVE vai para foto, no job das 23h50: dono do cliente (`carteira_foto`, desde 09/2026),
    **vendedor → time** (`vendedor_foto`, novo) e **uso por pessoa** (`uso_mensal`, novo — o
    `multpel_log` é expurgado aos 12 meses; só os 12 meses intocados pelo expurgo são regravados, e
    papel/áreas do usuário congelam no mês fechado). Mês sem foto usa o dono/time ATUAL e a tela
    declara quais meses são assim.
  - **"Usa" é do TIME**, não do vendedor: em 10/2026 só 4 dos ~97 RCAs têm login. Time usa a partir
    do 1º mês (≥ `EVOL_MARCO_USO` = 08/2026, quando o log tem uso real) com ≥ N dias ativos
    (seletor, default 4) de algum usuário ligado a ele — supervisor pelas áreas, vendedor pelo time.
    **Todos os times entram** (decisão do Gabriel), com filtro Usa/Não usa e Universo.
  - **Antes × depois = média do PERÍODO** (3 meses antes do marco × do marco em diante, contagens
    somadas), nunca dia de início contra dia de fim — o relatório de performance do estoque mostrou
    um −46% fabricado pelo dia escolhido. A tela diz que é **evidência, não prova** (seleção: quem
    usa pode ser o time mais organizado).
  - **Seletor "Comparar": mês anterior (padrão) | antes × depois do uso** (04/11/2026, João: "de um
    mês para o outro, igual aos cards"). Cards e tabela passam pela MESMA `comparar()` no front, a
    partir da `serie` que já vem no payload — zero query. ⚠️ Mês a mês oscila 2–4 p.p. sem mudança na
    operação (RONALDO FEITOSA: −2,6 · +3,8 · +3,3 · −2,9) e a cobertura cai em ago–set; por isso o
    antes × depois ficou no botão em vez de sair. No período, as duas médias do card vão
    **tracejadas** nos gráficos (`mediasPlugin`) — antes o card não aparecia em ponto nenhum da linha
    e "não batia". `?comp=periodo` na URL.
  - ⚠️ **"Usa × não usa" SAIU DA TELA em 06/10/2026** (coluna, filtro, limiar, card e linhas do
    gráfico). Em produção, 10 times apareciam com exatamente "11 dias em 09/26": um único usuário
    supervisor com quase todas as áreas marcava todos como "usa", e o "não usa" sobrou só com
    DIRETORIA/BIMBO/RONILSON/Sem time — a comparação não media nada. O backend continua gravando
    o `uso_mensal` e expondo `uso`/`?uso=`; para voltar: usuário com ≥ 4 áreas conta como gestão (não
    marca time), amostra mínima de base e canais (e-commerce, diretoria, prospecção) fora do campo.
  - Sazonalidade medida (BI, régua da tela): a cobertura cai de mai–jul para ago–set TODO ano
    (2025: −2,0 p.p.; 2026: −1,4 p.p.) — antes × depois sem o mesmo período do ano anterior
    confunde estação com efeito. Próximo passo: série de 24 meses e coluna "Δ no mesmo período de 2025".
  - **Clique no vendedor** (06/10/2026): no drill do time, a linha do vendedor troca cards e
    gráficos para ele (`F.vendedor`, série já no payload — sem nova chamada).
  - 🚧 Fase 2: receita/margem e nota da Performance mês a mês (cada uma é query nova por mês).
    Gate: `tests/test_evolucao_carteira.py`.
- **Admin** — CRUD usuários, cron de email, multi-CC, segmento RFM, editor de metas. **+ acesso por área, comprador vinculado e relatórios de Compras** (ver abaixo).
- **Uso da ferramenta** (`/uso`, admin, fora de todo menu) — **filtro de Time** (10/2026, pedido do
  Gabriel). `server._uso_grupos`, time de HOJE: vendedor → time do cadastro do RCA; supervisor →
  cada time que cobre, mas com **≥ 4 áreas vira Gestão** (`USO_GESTAO_MIN_AREAS` — o supervisor de
  quase todas as áreas que tirou o "usa × não usa" da Evolução); admin/viewer → Gestão; sem a área
  Comercial → Compras; o resto → Sem time (ninguém some). Recorte no navegador, **cards recalculados
  sobre o time**. BI fora → "Time N" e aviso, a tela abre. Gate: `tests/test_uso_time.py`.

## 🤖 Agente de IA (chat do Compras) — **módulo opcional, venda adicional**

> ### Ligado por MÓDULO, como o Compras
>
> O Agente viaja na **mesma imagem** de todas as instâncias e só existe onde foi habilitado —
> exatamente o princípio de "uma branch, uma imagem; o que muda é env var". São **três estados**:
>
> | Estado | Env | O que a pessoa vê |
> |---|---|---|
> | `off` | `MODULOS=comercial,compras` | **nada** — o botão nem aparece. É a Multpel. |
> | `oferta` | `MODULOS=...,ia` sem `OPENAI_API_KEY` | cadeado + o que o Agente faria |
> | `ativo` | `MODULOS=...,ia` + `OPENAI_API_KEY` | o chat. É a demo. |
>
> ⚠️ **Por que três e não dois.** A 1ª versão decidia tudo pela presença da chave: com chave,
> chat; sem chave, oferta. Isso não serve quando a mesma imagem serve produção e demo — a
> Multpel, que já paga o painel, veria um upsell que não pediu só porque a chave dela não
> existe. Separar MÓDULO (o que a empresa contratou) de CREDENCIAL (o que está ligado) deixa a
> escolha por instância.
>
> - **`/api/ia/status` responde 200 nos três casos** e é o único que faz isso: é a sonda que a
>   tela usa no boot, e um 404 ali obrigaria o front a confundir "erro de rede" com "recurso
>   ausente" — o widget piscaria em toda falha de conexão. `/contexto` e `/chat` devolvem
>   **404** com o módulo desligado (regra do README: módulo desligado, rota não existe) e
>   **402** com o módulo ligado sem chave (existe, não contratado).
> - ⚠️ **O import do Agente é TOLERANTE A FALHA** (`try/except` no `routes.py`). Código na
>   imagem é código que pode quebrar a imagem: sem isso, um erro de import em `ia.py` derrubaria
>   o **boot do app inteiro**, levando junto o Comercial e a instância da Multpel, que nem tem o
>   recurso ligado. É o risco que a decisão de commitar introduz, e o `try` é o que o paga.
> - O módulo lê a env **direto** (`ia.modulo_ligado`), não `from server import MODULOS`: em
>   produção o container roda `python server.py`, então `server` é `__main__` e o import traria
>   uma segunda cópia do módulo (armadilha já documentada duas vezes no `routes.py`).

> ### 🛡️ As defesas do Agente (o que existe além do prompt)
>
> - **Conferência de saída** (`estoque/ia_conferencia.py`): confere cada NÚMERO CITADO na
>   resposta contra o contexto que o modelo recebeu. ⚠️ **Não bloqueia**, registra — o modelo
>   reformata legitimamente (`R$ 118.506,19` vira "R$ 118,5 mil") e um casamento ingênuo
>   derrubaria resposta boa. O resultado vai para o `multpel_log`, e é o primeiro insumo real
>   para responder *"em quantas respostas ele citou número que não estava no contexto?"*.
>   Existe porque o resto da defesa é PROSA: as regras 1/1b/1c mandam não recalcular, não somar
>   dois números do contexto e não contradizer um valor recebido — prosa orienta, não verifica.
> - **Timeout** (`IA_TIMEOUT`, `IA_MAX_RETRIES`): protege o **app inteiro**, não o chat. Os
>   defaults do SDK da OpenAI são `read=600s` × 2 retries = **30 min** de worker preso; o
>   Waitress serve com `threads=8`, então oito perguntas travadas derrubam o painel todo,
>   Comercial junto. O `read` conta o silêncio ENTRE CHUNKS, então resposta longa que segue
>   streamando não é cortada. Gate: `tests/test_ia_timeout.py`.
> - **Rastro auditável** (`estoque_ia_contexto`, expurgo em `IA_RETENCAO_CTX_DIAS`): grava o
>   PROMPT que o modelo viu, deduplicado por impressão digital. ⚠️ A ironia que originou isto: o
>   log gravava pergunta + tamanho da resposta e assumia que o contexto poderia ser reconstruído
>   depois pelo `/api/ia/contexto`. **Não pode** — é a mesma lição do `PCEST` ser POSIÇÃO: o
>   snapshot mudou, o BI atualizou, o recorte era outro. Sem a resposta e sem o contexto, "ele
>   me falou algo errado ontem" não tem investigação, só opinião.
> - **Teto diário por pessoa** (`IA_LIMITE_DIA`, fail-open se o Redis cair): num recurso vendido
>   por assinatura, um laço no navegador não pode virar fatura.
> - **Bateria de qualidade** (`tests/smoke_ia_real.py`, 17 perguntas contra a API e o BI reais).
>   NÃO é pytest — consome API paga. ⚠️ Precisa de instância em modo **dev**: em produção o
>   cookie sai `Secure` e o `requests` (ao contrário do curl) não o envia por HTTP, e o sintoma
>   é um 401 logo depois de um login 200.

> ### ✅ 09/2026 — Agente do COMERCIAL, Fase 1 (gestão, só na DEMO)
>
> Implementado em 26/09/2026. Público principal = **gestão** (diretor/viewer e supervisor). O
> vendedor também pode usar, sempre no escopo dele. Liga pelo **mesmo** `ia` no `MODULOS` (3 estados);
> na Multpel segue `off`. Detalhe completo, lições e deploy:
> **[docs/comercial/IA_COMERCIAL_CONTEUDO.md §7](docs/comercial/IA_COMERCIAL_CONTEUDO.md)**.
>
> - **Motor puro** `ia_comercial.py`: regras, glossário (as 4 positivações, 3 coberturas, 3
>   receitas em risco, réguas pendentes com o João), panorama, consultas, sugestões e índice.
>   Rotas `/api/ia/{status,contexto,chat}` no `server.py`; widget `static/comercial-ia.js`.
> - ⚠️ **O agente lê as MESMAS rotas das telas, por dentro** (`_ia_rota`): mesma função, mesmo
>   RBAC, mesmo cache, sessão copiada. Zero conta nova e zero espelho novo no `provider_sql`.
>   Essas rotas internas **não passam** pelo `_guard_comercial`. Quem guarda a porta é o
>   `/api/ia/chat` (e o `/contexto`): usuário sem a área Comercial leva **403** ali (gate em
>   teste).
> - **Consultas `vendedor`, `time` e `cliente`** por function calling, no máximo 3 por
>   pergunta, executadas com a sessão do usuário. Supervisor pedindo um vendedor de outro time
>   recebe "fora do escopo", sem dado.
> - ⚠️ **O widget só é BAIXADO** quando o `/api/me` (que o cabeçalho já chama) traz `ia` em
>   `modulos`. Na Multpel não há botão nem nenhuma requisição a `/api/ia/*`, o que foi
>   verificado em navegador headless.
> - Panorama frio: ~30 s no BI real, porque a Recuperação sozinha leva ~43 s em série. Por isso
>   as fontes são buscadas **em paralelo** e o panorama é **aquecido ao ABRIR o chat**.
> - Gate `tests/test_ia_comercial.py`. Bateria real `tests/smoke_ia_comercial_real.py
>   --fonte demo|bi` (roda no processo: sem instância e sem a armadilha do cookie `Secure`).
>
> #### (histórico) o plano de 08/2026
>
> A arquitetura já está pronta para isso — **o que muda é pouco**:
>
> | Reusa como está | Precisa de versão própria |
> |---|---|
> | `estoque/ia.py` (motor, prompt-base, 3 estados, teto, log, timeout) | os PILARES (`ia_pilares.py` é do Compras) |
> | SSE, cache de 120s com o papel na chave, oferta/402 | o GLOSSÁRIO das réguas do Comercial |
> | widget (`estoque-ia.js`), sugestões, aviso de filtro | o endpoint que monta o contexto |
> | o gate por `MODULOS` | — |
>
> **Os pilares do Comercial** seriam: carteira/RFM (8 segmentos) · vendedores (ranking, YoY,
> positivação) · metas (venda/rentab/clientes/mix × realizado × projeção) · categorias/deptos ·
> mix abandonado · tendências/cohort · cobertura de carteira · **(09/2026)** curva ABC de clientes ·
> carteira em risco × recuperada + dinheiro na mesa · Performance Comercial.
> 📌 **Handoff completo — fonte de cada pilar, glossário e como testar:
> [docs/comercial/PLANO_MELHORIAS_COMERCIAL.md §10](docs/comercial/PLANO_MELHORIAS_COMERCIAL.md);
> conteúdo aba por aba + desenho (1 agente, 3 camadas):
> [docs/comercial/IA_COMERCIAL_CONTEUDO.md](docs/comercial/IA_COMERCIAL_CONTEUDO.md).**
>
> ⚠️ **O glossário é onde mora o trabalho**, como foi no Compras. As réguas do Comercial que o
> modelo vai confundir se ninguém disser:
> - a **`% Margem` divide pelo realizado BRUTO**, nunca por `venda_sb` — o erro cresce com o
>   bônus do time e já passou 4 semanas em produção;
> - **RBAC tem DUAS réguas**: por VENDA (`aplicar_rbac_dax`, injeta `CODUSUR`/`CODSUPERVISOR` no
>   DAX) e por CADASTRO (`_carteira_no_escopo`, recorta em Python). Um agente que misture as duas
>   entrega número de fora do escopo da pessoa;
> - **devolução conta por `DTENT`**, não pela data da venda;
> - **positivação ≠ nº de pedidos** (é cliente distinto que comprou).
>
> E as duas lições do Compras que valem em qualquer módulo: **recusar demais mata a adoção tão
> rápido quanto inventar** (a 1ª versão recusou 8 de 9 perguntas reais), e **o índice tem de sair
> do que renderizou**, nunca da estrutura — senão um pilar vazio é anunciado e o agente diz que
> o painel não tem algo que ele tem.

Como testar localmente: `MODULOS=comercial,compras,ia python -X utf8 server.py` com a
`OPENAI_API_KEY` no `.env`. A bateria de qualidade (`tests/smoke_ia_real.py`) precisa de uma
instância em modo **dev** — em produção o cookie sai `Secure` e o `requests` não o envia por HTTP.


Analista que lê os números do painel e conversa. Motor em **`estoque/ia.py`** (puro), endpoints
`/estoque/api/ia/{status,contexto,chat}`, front em **`static/estoque/estoque-ia.js`**.
Modelo **`gpt-4.1-mini`** (OpenAI) — decisão de custo: o modelo NÃO calcula, só narra números
prontos, então capacidade não é o gargalo. Medido no BI real: **~US$ 0,0014 por pergunta**
(~2.800 tokens de entrada, prompt de ~1.900).

- **Contexto CONSOLIDADO, não por aba.** O módulo tem 22 abas, mas as perguntas do comprador
  atravessam quase todas ("por que o parado subiu?" mistura 3 abas). Um agente por aba diria
  "não tenho essa informação" o tempo todo, e isso ensina a pessoa a parar de perguntar.
- ⚠️ **O contexto vem do SERVIDOR, não da tela** — diferente do chat da DRE (Tabela Auditoria),
  que é o modelo desta feature. Lá dava para ler `window.dreData` porque a DRE é UMA tela; aqui
  as abas carregam sob demanda (`S.evo` só existe se a Evolução foi aberta), então montar no
  front daria um contexto que **depende de quais abas a pessoa visitou**.
- **Recorte da TELA** (decisão do Gabriel: "senão fica dupla interpretação"): o `filtrosQS()`
  viaja em toda pergunta, o agente é obrigado a declarar o recorte na 1ª frase, e quando o
  filtro muda com o chat aberto a tela **avisa** que as respostas acima são do recorte anterior.
- **Zero conta nova.** Tudo sai de `core.cockpit`/`resumo_*`/`historico.serie` — as MESMAS
  funções das abas. Recalcular aqui faria do agente a 4ª implementação de ruptura do módulo.
- ⚠️ **O glossário do prompt é o coração da feature.** Num contexto consolidado, números que a
  tela mantém em abas separadas ficam LADO A LADO — e o modelo mistura duas réguas na mesma
  frase. Estão declaradas: as 2 rupturas (real × sem-providência), as 2 réguas de valor
  (mercadoria × NF), o parado que exclui os "novos", e o sem-giro fora do % ideal.
- 🩹 **Achado no 1º ensaio com dado REAL** (e a razão de esse ensaio existir): o modelo leu o
  último ponto da série de Evolução como "o valor de hoje" e anunciou que o capital parado
  subira de R$ 181 mil para R$ 486 mil. **Os dois números estavam certos** — na época o placar
  (`core.eh_parado`) contava parado a partir de **60 dias** e a série (`parado_faixa_de`) a partir
  de **15**. Duas réguas com o mesmo rótulo, cada uma correta na sua aba. ✅ **Unificado depois**
  (ver "Capital parado: a série passou a usar a régua do Cockpit" na aba Evolução): hoje as duas
  contam 60+, e o prompt (`ia.py`, "MESMA RÉGUA, MOMENTOS DIFERENTES") proíbe ler o último ponto
  da série como o valor de agora — a diferença que sobrou é de horário, não de régua.
- ⚠️ **A série pode estar VAZIA ou quase** — em produção a foto começou em 19/08/2026 (**1 dia**)
  e todo cliente novo entra com **zero**. O agente checa a `maturidade_serie` com as MESMAS
  faixas da aba (0 = vazia, <28 enchendo, 28+ útil, 90+ tendência): abaixo de 28 dias ele é
  **proibido** de dizer que algo melhorou/piorou, e com zero ele explica *por que* não há
  histórico (estoque é saldo; o de ontem não fica guardado) em vez de parecer defeito. A
  sugestão "está melhorando?" também some — convidar para a pergunta que ele tem de recusar é
  frustração no primeiro clique.
- **PILARES** (`estoque/ia_pilares.py`) — os rankings que respondem pergunta específica. Nasceram
  do 1º teste com gente clicando: a versão só-placar **recusou 8 de 9 perguntas reais** com
  "consulte a aba do produto". Honesto e inútil — recusa demais mata a adoção tão rápido quanto
  invenção. Desenho do João Victor (*"dividir em pilares"*) + Gabriel (*"top 10 dos melhores aos
  piores"*). **14 pilares**, cobrindo 21 das 22 abas: parado · cobertura · ruptura · meta de
  ruptura · fornecedores · compradores · desempenho · validade · vencidos · ABC-XYZ · ocupação ·
  lead time · verbas · qualidade. (Fora: **Plano de reposição** — é simulação semana a semana de
  UM produto, não pergunta de panorama.)
  - **Custo zero de query nos 10 primeiros**: saem do `produtos` que o `_build_produtos()` já
    montou. Só validade, vencidos, lead time e verbas custam I/O, e **cada um degrada sozinho**.
  - ⚠️ **O ÍNDICE é derivado do texto RENDERIZADO, não da estrutura.** Eu havia chutado as chaves
    do `core.leadtime_fornecedores` (`lead_mediano` em vez de `lead_real`): o filtro descartava
    tudo, o pilar saía vazio, e o índice o anunciava assim mesmo — o agente respondia *"o painel
    não tem lead time"* sobre uma aba que existe. Hoje chave errada degrada para **"não
    anunciado"** em vez de "prometido e ausente". Gate: `test_pilar_vazio_NAO_e_anunciado_no_indice`.
  - ⚠️ **SEMPRE o CÓDIGO do produto** em toda menção a item (pedido do diretor 08/2026:
    *"sempre trazer o cod, pois assim conseguimos validar — essa semana chegou copo, pode ser que
    isso tenha implicado nessa avaliação"*). É requisito de **auditoria**, não de formatação:
    sem o código ninguém abre o item no ERP para ver o que aconteceu, e número que não se confere
    não vira decisão. O dado sempre esteve nas linhas dos pilares; faltava a obrigação de
    repeti-lo na resposta. Gates: `test_o_prompt_exige_o_CODIGO_do_produto_em_toda_mencao`,
    `test_toda_linha_de_item_dos_pilares_carrega_o_codigo` e a checagem `_EXIGE_CODIGO` da bateria.
  - ⚠️ **Recorte que os pilares não têm vira CAMINHO, não muro:** o agente pede para aplicar o
    filtro no topo do painel e refazer a pergunta — já que ele responde no recorte da tela.
- 🩹 **Orçamento: `aberto_mes` está DENTRO de `comprado_mes`** (mesmo laço sobre os pedidos do
  mês em `core.orcamento_winthor`). O agente somou os dois, concluiu "estourado" e **inverteu o
  sinal de um saldo positivo** que o contexto tinha entregue. Hoje o glossário declara a
  contenção e as regras **1b/1c** proíbem somar dois números do contexto e contradizer um valor
  recebido. Achado pelo Gabriel no navegador.
- **Bateria de qualidade real:** `tests/smoke_ia_real.py` (17 perguntas contra a API e o BI, com
  asserções nas duas regressões que já aconteceram — *recusou tendo o dado?* e *disse "estourado"
  com saldo positivo?*). **NÃO** é pytest: consome API paga. Rode contra uma instância em modo
  **dev** — em produção o cookie sai `Secure` e o `requests` não o envia por HTTP.
- **Uso registrado e limitado:** cada pergunta grava em `multpel_log` (usuário, pergunta, tamanho
  da resposta, duração) — prova de adoção e rastro para investigar resposta ruim; e há teto
  diário por pessoa (`IA_LIMITE_DIA`, default 200, fail-open se o Redis cair).
- **Sugestões de pergunta** (pedido do Gabriel: facilitar para o usuário). Uma por PILAR, para a
  pessoa descobrir a largura do agente, e **ordenadas por urgência real** — com item vencendo em
  7 dias a de validade sobe ao topo. ⚠️ **Voltam depois de CADA resposta**: apareciam só na
  abertura e sumiam na primeira pergunta, justamente quando passam a ser mais úteis. Sem isso o
  chat vira uma caixa de texto em branco depois do primeiro uso e ninguém descobre os 14 pilares.
- **A tendência é ADM-only**, mesma guarda do `/api/evolucao`: sem isso o chat entregaria por
  texto a visão que o endpoint recusa por HTTP.
- **O interruptor é a CHAVE.** Sem `OPENAI_API_KEY` a instância mostra a **oferta** no lugar do
  chat — e o widget **aparece assim mesmo**, de propósito (decisão comercial): é venda adicional,
  e recurso escondido não vende. O backend ainda recusa com **402**, então não existe caminho em
  que a instância sem contrato consuma API.
- Gate: `tests/test_ia_compras.py`. Ensaio com dado real (contexto + API): `_seed_demo/` não
  cobre isso — roda-se o script de fumaça manualmente contra o BI.

## 🤝 Módulo Negociação — **opcional, por instância** (em construção, branch `feat/negociacao`)

O comprador registra a negociação com o fornecedor e vê, antes de fechar, se ela cabe no
orçamento, no estoque e no depósito; o gestor de compras acompanha todos e libera o que passa da
alçada. **Lê** o que o Compras já calcula (orçamento, ficha do produto, lead time, verbas,
pedidos) pelas funções do `estoque/` — não muda nenhuma conta dele.

- **Módulo PRÓPRIO da tela inicial (desde 21/12/2026), como o Agendamento:** área `negociacao`
  (cartão no portal, seletor de área, caixinha no cadastro de usuário) e página `/negociacao/`
  (`negociacao/negociacao.html` + `static/negociacao/base.js`, que dá as funções de tela que antes
  vinham do `estoque.js`). Motivo: é vendido e medido **à parte** (comissão por módulo) e entra em
  cliente que não contratou a Gestão de Estoque — `MODULOS=negociacao` sozinho funciona.
  Guarda: login + área `negociacao` (`server._guard_negociacao`); o comprador vinculado e o
  "gestor de compras" no cadastro valem com a área Negociação. ⚠️ Usuário antigo que usava a
  Negociação pela área Compras precisa ganhar a área `negociacao` (na demo: rodar o seeder de novo).
  Gate: `tests/test_negociacao_modulo_proprio.py`.
- **Interruptor:** `MODULOS=...,negociacao`. Desligado: `/negociacao/*` responde **404**
  (inclusive sem login), a página `/estoque/` sai byte a byte igual ao arquivo e o navegador não
  pede nada do módulo. Gate: `tests/test_negociacao_modulo.py`.
- **Costura com o Compras:** só o botão **Cotar** do Abastecimento. Com o módulo ligado e a área
  Negociação, o servidor injeta `static/negociacao/ponte-compras.js` (antes do `estoque.js`), que
  guarda os itens da sugestão e abre `/negociacao/#neg_cotacoes` com a cotação nova preenchida.
  ⚠️ O `estoque/index.html` **não cita** o módulo — se citasse, a instância sem ele baixaria o script.
- **Fechar = pedido gerado pelo próprio módulo** (`POST /negociacao/api/negociacoes/<id>/pedido`):
  grava o pedido da plataforma (`origem='NEGOCIACAO'`, nº `N<id>`) uma vez só (trava por
  negociação), com PDF (`/negociacao/api/pedidos/<id>.pdf`), planilha do ERP (`.xlsx`, a mesma do
  Compras, chamada por dentro) e envio por e-mail (o endereço fica na ficha do fornecedor).
- **Aba Marketing (21/12/2026)** — `negociacao/marketing.py`, tabelas `neg_campanha` e `neg_oferta_preco`
  (a decisão fica FORA de `neg_item`, que é reescrito a cada edição), colunas `neg_negociacao.campanha_id`,
  `neg_item.preco_oferta` e as marcas `multpel_users.aprova_ofertas` / `trade_marketing`.
  - O trade marketing (ou o gestor) cria a **campanha** (canais, período da oferta, prazo para negociar).
  - O comprador liga a negociação à campanha e põe o **preço de oferta** por produto; o formulário mostra a
    margem na oferta × a de hoje e avisa item abaixo do custo. Ao salvar, o preço vai sozinho para a aba,
    **esperando aprovação** (`store._sincronizar_ofertas`): mesmo preço mantém a decisão; preço ou campanha
    diferente volta a esperar; produto que sai, sai da aba. Tudo vai ao histórico da negociação.
  - Quem aprova é a **direção comercial** (marca `aprova_ofertas`; admin sempre) — aprovação À PARTE do
    aval de compra. Recusar exige motivo. Contador no menu para quem aprova.
  - Papel **marketing** (`core.papel`): só a aba Marketing (`routes._so_marketing` recusa o resto por
    caminho), e os itens chegam sem custo, margem, economia, verba nem quantidade (`marketing.para_marketing`).
  - Exporta **Excel** (com custo e margem só para quem compra) e **PDF do encarte** (só preços aprovados).
  - ⚠️ Não muda preço no PDV/ERP: a aprovação é a decisão registrada.
  - Gate: `tests/test_negociacao_marketing.py`.
- **Pacote** `negociacao/` (blueprint): `core.py` puro, `store.py` (DDL das tabelas `neg_*` + a
  coluna `multpel_users.gestor_compras`), `routes.py`. Import tolerante a falha no `server.py`
  (como o Agente de IA). As tabelas só nascem onde o módulo está ligado (`init_db.py`).
- **Papel:** admin ou "Gestor de compras" = **gestor** (vê todos, libera); usuário com comprador
  vinculado = **comprador** (as dele); o resto = leitura. Lido do cadastro na hora, sem mexer no
  login.
- **Regras do desenho:** quantidade sempre em UNIDADES (caixa é só visão); histórico da negociação
  só recebe inclusão; alçada fica no COMPRADOR (código), não no login.
- **Fase 1 (registrar → aval → fechar):**
  - **Registro a partir do FORNECEDOR** (`/negociacao/api/fornecedor/<cod>`): os produtos dele com a
    ficha do Compras (`_build_produtos`), ruptura primeiro; o comprador digita caixas e custo e vê
    ao vivo valor com impostos, contra a última compra, margem, cobertura depois (ancorada no
    `cobertura_proj`, como o modal de pedido), orçamento livre, alçada, mesmo produto em outra
    negociação e entrega antes do prazo real do fornecedor. Rascunho guardado no navegador.
  - **Orçamento livre** = meta − comprado (a MESMA `core.orcamento_winthor` da aba Orçamento) −
    pedidos da plataforma ainda não sincronizados − outras negociações abertas do comprador.
    ⚠️ Os pendentes da plataforma entram aqui (na aba eles ficam à parte): sem isso, fechar uma
    negociação — que vira pedido pendente — faria o livre SUBIR.
  - **Vai sozinha para o gestor** quando passa da alçada (R$ com impostos, por negociação) ou
    estoura o orçamento; o comprador não fecha sem a liberação cobrindo o valor atual; editar para
    MAIS depois de liberado volta ao gestor, para menos não. Regras em `core.transicao` /
    `core.status_ao_salvar` — o servidor decide, a tela só espelha.
  - **Fechar = o modal de pedido do Compras** preenchido com o negociado; a negociação só fecha
    quando o pedido é LANÇADO (`opts.onLancado` no `modalPedido`, gancho inerte para as outras
    telas) e guarda o `pedido_id`.
  - **Painel do gestor (fase 1):** o que espera a decisão dele + orçamento e alçada de cada
    comprador (alçada padrão e por comprador, com "sem limite"; mudança vai ao `multpel_log`).
  - ⚠️ **Dois defeitos de tela achados no navegador, travados por teste:** `classList.remove`
    dentro de MutationObserver regrava o atributo e redispara o observador (laço que congelava a
    aba ao fechar o detalhe); `display:flex` numa classe anula o atributo `hidden`. O segundo é o
    mesmo defeito do botão do chat do Compras (`.ia-fab`), que aparece mesmo com a IA desligada —
    na `main`, fora desta branch.
  - Gate: `tests/test_negociacao_fase1.py` (regras puras + fluxo pela API com o ERP simulado).
- **Fase 2 (painel do gestor + orçamento por comprador):**
  - **`ORCAMENTO_MODELO`** por instância: `auto` (default — 65% da venda líquida de 30 dias, a
    Multpel, idêntica) ou `comprador` (supermercado — o gestor define a meta de cada comprador no
    mês). `core.orcamento_winthor(metas_comprador=…)`; `routes.metas_do_modelo` é a fonte ÚNICA
    para a aba Orçamento e para a Negociação (mesma tabela `estoque_orcamento`, mês × comprador).
    ⚠️ No modelo `comprador` a rota antiga `/estoque/api/orcamento/meta` (aberta a qualquer usuário
    do Compras, e sem tela que a chame) responde 403: senão o comprador aumentaria o próprio
    orçamento. A meta é do gestor, por `/negociacao/api/compradores/<cod>/meta` (com auditoria).
  - **`/negociacao/api/painel`** numa chamada: orçamento da equipe e por comprador (comprado +
    pedidos da plataforma · em negociação · livre; comprador sem orçamento fica fora da soma e a
    tela diz quantos), **"precisa de você"** em ordem de dinheiro (`core.precisa_de_voce`: avais,
    fornecedor sem resposta, liberada parada há 3+ dias, mesmo produto em duas negociações,
    comprador que estoura se fechar tudo) e o **resultado do período** (`core.resultado`: este
    mês · 7 dias · mês passado; economia e verba só das FECHADAS; taxa = fechadas ÷ encerradas).
    Comprador vê só o dele.
  - **Demo:** `seed_mercado_demo.py` semeia orçamento por comprador, alçadas (padrão 20 mil, um
    sênior e um novato) e 26 negociações com história; `--avancar` desloca as datas no job diário
    da demo (`server._avancar_demo`, só com o módulo ligado) para o painel "deste mês" não esvaziar.
  - Gate: `tests/test_negociacao_fase2.py`.
- **Fase 3 (cotação com link para o fornecedor):**
  - O comprador monta a cotação (produtos por busca ou pelas sugestões de compra de um fornecedor,
    quantidade em caixas → gravada em unidades, prazo até 60 dias) e escolhe os fornecedores; cada
    um recebe **um link próprio** (`/cotacao/<código>`), mostrado UMA vez com Copiar/WhatsApp.
    Comparativo lado a lado (melhor por item em verde, "tudo com um só", economia contra a última
    compra) e **"Negociar"** abre a negociação já preenchida com o preço cotado.
  - ⚠️ **A página do fornecedor é a ÚNICA porta sem login do sistema** (`negociacao/publico.py`,
    página autocontida `negociacao/cotacao.html`):
    - código de 192 bits; o banco guarda só o **hash** (link novo = código novo, o antigo morre;
      cancelar zera o hash);
    - o fornecedor vê **só** descrição e quantidade — nada de custo, estoque, preço de venda, código
      interno ou outro fornecedor (gate procura essas palavras na resposta);
    - preço só até o fim do dia do prazo, só para itens da cotação, valor válido e lista de tamanho
      razoável (`core.validar_precos`); prazo da cotação no máximo 60 dias;
    - limite por IP usando o **último** item do `X-Forwarded-For` (o que o Traefik acrescenta; o
      primeiro é inventável pelo cliente); `no-store`, `noindex`, `no-referrer` (o código vai na
      URL), `X-Frame-Options: DENY`, CSP; **não cria sessão nem grava cookie** (`server._sessao_expira`
      pula `/cotacao/`);
    - `/cotacao/` é rota neutra na guarda do Comercial e fica FORA da guarda de login do módulo.
  - O comprador pode **digitar** o preço recebido por fora (WhatsApp/telefone) — fica marcado.
  - Gate: `tests/test_negociacao_fase3.py`.
- **Fase 4 (conferência com o ERP — aba "Conferência com o ERP" + bloco "No ERP" no detalhe):**
  - O que foi **fechado aqui** × o que **aconteceu no ERP**: o pedido de compra (quantidade, preço,
    total da nota) e a **verba prometida** (lançada, a lançar, vencida sem lançar). Mais os pedidos
    do ERP dos últimos 30 dias **sem negociação registrada** (quanto da compra passa por fora).
  - Lê as MESMAS funções com cache das abas Orçamento e Verbas (`ER._pedidos_data`, `ER._verbas_raw`):
    nenhuma consulta nova ao ERP.
  - ⚠️ **O ERP não guarda o número da nossa negociação**: o vínculo é **provável** (mesmo
    fornecedor, pedido de 2 dias antes a 15 depois do fechamento, **pelo menos metade** dos produtos
    negociados; empate → o mais perto da data) e a tela diz isso. A pessoa aperta **"É este" / "Não é
    este"** (`neg_vinculo`, com histórico); a decisão dela vence o cálculo. Pedido lançado pela
    própria plataforma (número que voltou do ERP) é certeza.
  - ⚠️ **O item do pedido no Winthor não traz preço unitário**: ele sai do IPI (`VLIPI ÷ PERIPI`);
    sem IPI, o preço só se confere pelo **total da nota** e só quando o pedido tem exatamente os
    produtos negociados. Fora disso a tela diz "preço não conferível". Produto **a mais** no pedido
    não é divergência (o comprador negocia 2 itens e pede 30 no mesmo pedido).
  - **ERP fora = "conferência indisponível"**, nunca "tudo sem pedido" (falso alarme).
  - Pendências novas no "precisa de você" do painel: pedido diferente do negociado, fechada sem
    pedido (passados 15 dias), verba vencida sem lançar.
  - Demo: o seed cria, para as fechadas, pedidos e verba com números ≥ 950000 (uma de cada
    história: sem pedido, aguardando, diferente, com produtos a mais conferida pelo IPI, igual).
  - Gate: `tests/test_negociacao_fase4.py`.
- **Fase 5 (entregas × capacidade do recebimento e prazo real do fornecedor):**
  - **Prazo**: o da aba Lead time (`lead_real`, só com histórico confiável) vence o cadastro; mostra
    "costuma levar 10 dias; promete 6: atrasa 4" e sugere a data de entrega por ele (`core.prazo_fornecedor`).
  - **Capacidade por FILIAL de estoque** (o lugar onde o caminhão descarrega; a unidade "rede" tem
    mais de um), em entregas por dia, + dias da semana sem recebimento — no painel do gestor
    (`neg_config` `capacidade` e `sem_recebimento`; padrão: domingo fechado, sem limite de entregas).
    A negociação ganha **"Entregar em"** (`filial_entrega`; padrão = onde o fornecedor entregou por último).
  - **O que ocupa o dia**: pedido do ERP em aberto na previsão do Compras (`EC.previsao_entrega`),
    negociação fechada cujo pedido ainda não caiu no ERP e, à parte, negociação em aberto. **Um
    fornecedor no dia = uma entrega** (mesmo caminhão). Pedido com previsão vencida vai para
    "atrasados" (até 30 dias; mais que isso é contado à parte como provável pedido esquecido aberto).
  - Formulário: ao escolher data/filial, `/negociacao/api/entregas/checar` avisa dia cheio ou sem
    recebimento e oferece o próximo dia com vaga ("Usar"); a data sugerida pelo prazo já pula sozinha.
  - Painel: faixa dos próximos 14 dias por filial (clique abre o dia), "dia lotado" no "precisa de
    você" do gestor. Comprador vê de quem é cada entrega, mas o valor só das dele. ERP fora = indisponível.
  - Demo: capacidade 3 por filial, domingo fechado, e 4 pedidos em aberto (nº ≥ 950100) num mesmo
    dia para o painel mostrar o dia lotado.
  - Gate: `tests/test_negociacao_fase5.py`.
- **Fase 6 (acabamento):**
  - **Número brasileiro** nos campos de dinheiro e quantidade (`num()` no `negociacao.js`: "7,70",
    "1.234,56", "60.000"). ⚠️ Não voltar a `type=number`: conforme a máquina ele recusa a vírgula ou
    lê "60.000" como 60. E estilo de campo não pode depender do tipo (foi o que alargou a tabela).
  - **Teclado**: Enter anda para o próximo produto (caixas e custo), Tab caixas → custo, Ctrl+Enter
    salva, Esc fecha. Medido: fornecedor + 3 produtos + salvar em 6 s.
  - **1366 e 1024 px** sem nada vazando da página. Até 1180 px: o formulário esconde "Já pedido",
    "Últ. custo" (vai no campo de custo) e "Venda"; a lista traz a situação logo depois do fornecedor
    e esconde tipo, margem e prazo de resposta; a conferência põe o comprador na linha de baixo.
  - **Módulo desligado** (o papel da Multpel) varrido no navegador: nenhum script, grupo, texto ou
    requisição do módulo; `/negociacao/*` e `/cotacao/*` em 404. Só o arquivo estático
    `static/negociacao/negociacao.js` continua servível (código, sem dado; o repositório é público).
  - **Manual de uso** para comprador e gestor: `docs/MANUAL_NEGOCIACAO.md`.
  - Gate: `tests/test_negociacao_fase6.py`.
- **Cotação 2.0 (plano `JOGA-Negociacao/PLANO-COTACOES.md`, fase B):** a cotação da fase 3 evolui
  para a especificação de cotações com atacadistas/distribuidores (o que não se compra da indústria).
  - **Abrir**: encerramento em **data e hora** (`encerra_em`, com fuso; checado pela hora do servidor a
    cada envio), filial de entrega, prazo máximo de entrega (opcional) e, por convidado, **pedido mínimo
    obrigatório** (0 = sem mínimo) e e-mail de pedidos — gravados na ficha comercial do fornecedor
    (`neg_fornecedor`) e **copiados para a cotação** na publicação. Itens também pelo botão **"Cotar"**
    do Abastecimento (só aparece com o módulo ligado: gancho `window.ABAST_COTAR`).
  - **Proposta** (mesma tela no link e, depois, no portal): por item, embalagem de venda, **preço por
    embalagem** (o vendedor digita como vende), quantidade disponível ou "não atende"; frete por pedido
    ou "sem frete", condição de pagamento, prazo, validade. Cada envio é uma **versão** guardada em
    `neg_cotacao_envio`; vale a última enviada no prazo. O formato antigo (preço por unidade) segue aceito.
  - **Regra da embalagem** (`core.oferta_item`): quantidade arredondada **para cima** até a embalagem
    fechada (como o `ceil` da sugestão de compra), teto de sobra de 10% (`neg_config.cot_teto_sobra_pct`);
    disponível menor, prazo acima do máximo e proposta vencida tiram a oferta do item, com o motivo.
    Custo comparado = o que se paga (quantidade efetiva × preço).
  - Gate: `tests/test_negociacao_cotacao2.py` (+ fase 3 ajustada: mínimo obrigatório, encerramento com hora).
- **Apuração (fase C):** `negociacao/apuracao.py` — a melhor combinação, por **programação inteira**
  (PuLP, que traz o solver CBC; dependência no `requirements.txt`): 1º o maior número de itens atendidos,
  2º o menor custo total com frete; pedido mínimo só com mercadorias, frete uma vez por fornecedor,
  item nunca dividido. Empate → até 3 combinações para o comprador escolher. Pendência sempre com o
  motivo; item que mudou de dono pela regra do mínimo/frete aparece marcado. Sem o solver no servidor,
  o passo a passo da especificação entra como reserva e o resultado sai "aproximado".
  - Encerrou pela hora → a apuração sai sozinha quando o comprador abre a cotação; antes da hora, só
    com "Encerrar e apurar" (decisão explícita). Resultado em `neg_cotacao_apuracao`.
  - **Liberar** passa pela regra de aval da Negociação (`_avaliar`): acima da alçada ou do orçamento do
    comprador vai ao gestor ("Precisa de você"); liberada, ninguém refaz nem troca a opção.
  - Gates: `tests/test_negociacao_apuracao.py` (os testes de aceite da especificação, ao pé da letra) e
    `tests/test_negociacao_apuracao_api.py`.
- **Pedidos da cotação (fase D):** liberada a apuração, sai **um pedido por fornecedor contemplado**,
  gravado como pedido da plataforma (`estoque_pedidos`, origem `COTACAO`, `cotacao_id`; número
  `C<cotação>-<n>`). Gerar é idempotente (trava `pg_advisory_xact_lock` por cotação): liberar duas
  vezes ou dois cliques nunca duplicam. Quantidade sempre em unidades (a efetiva, já na embalagem); a
  embalagem do fornecedor vem da alternativa escolhida, que não muda depois de liberada.
  - **PDF** próprio (`negociacao/pedidos.py`, reportlab) e a **planilha do ERP** que já existia
    (`/estoque/api/pedidos/<id>.xlsx`, layout Winthor) — o app **nunca escreve no banco do ERP**.
  - **E-mail ao fornecedor** com o PDF anexo, pelo Resend (`RESEND_API_KEY`), para o e-mail de pedidos
    da cotação/ficha. Sem chave ou sem e-mail, o pedido é gerado mesmo assim e a tela mostra "e-mail não
    saiu" com o motivo; "Enviar e-mail" reenvia o **mesmo** pedido. Em teste (`PYTEST_CURRENT_TEST`)
    nunca envia, mesmo com chave no `.env`.
  - **ERP:** o pedido fica "aguardando a importação"; quando aparece um pedido parecido no ERP
    (`core.casar_pedido`), a tela sugere e o comprador confirma com "É este" — aí ganha `numped_winthor`
    e sai dos pendentes do Orçamento (não conta duas vezes).
  - Gates: `tests/test_negociacao_pedidos_cot.py` e `tests/test_negociacao_pedidos_cot_api.py`.
- **Portal do Fornecedor (fase A) — `/fornecedor/`**, pacote `portal/`, compartilhado com o
  Agendamento (ligado quando `negociacao` ou `agendamento` está no `MODULOS`; senão 404).
  - **Quem entra**: o *contato* (vendedor, representante) que o comprador cadastra na aba Cotações →
    "Fornecedores no portal", ligado a um ou mais fornecedores (`portal_contato`, `portal_vinculo`).
    Desativar ou trocar o e-mail derruba as sessões na hora.
  - **Entrar sem senha**: digita o e-mail → resposta SEMPRE igual ("se estiver cadastrado, enviamos")
    e o e-mail sai em segundo plano → link de 15 minutos, **uso único**, só o hash no banco
    (`portal_token`) → a página do link tem o botão "Entrar" (abrir não gasta o link: antivírus de
    e-mail que abre links não queima o acesso) → sessão própria de 12 h (`portal_sessao`, cookie
    `joga_fornecedor` HttpOnly/Lax, caminho `/fornecedor`, Secure em produção). **A sessão do app nunca
    é criada** (`_sessao_expira` e `_guard_comercial` pulam `/fornecedor`).
  - Freios: limite por IP (último X-Forwarded-For) e 3 links por e-mail a cada 15 min; POST com Origin
    de outro site → 403; cabeçalhos no-store/noindex/no-referrer/DENY/CSP.
  - **O vendedor vê** (`negociacao/portal_fornecedor.py`, pendurado no portal por `registrar_secao`):
    cotações abertas e encerradas dos fornecedores dele, a mesma tela de proposta do link avulso
    (`cotacao.html` com `window.COT_BASE`, mesma validação) e os pedidos recebidos com o PDF. Convite ou
    pedido de outro fornecedor responde 404. Nada de estoque, giro, preço de venda ou concorrente.
  - **Início = "o que eu faço agora?"** (`portal/portal.html`): "Para fazer" pelo prazo (cotação sem resposta, entrega a
    marcar, nota a acertar) e "Em andamento". Encerrado nunca entra no Início: fica na aba do assunto (Cotações,
    Pedidos e entregas, Ofertas), atrás de "ver anteriores". Filtro por fornecedor só para quem atende mais de um. O
    pedido de cotação se junta à entrega pelo `numped_winthor`, que ele só ganha quando o comprador confirma "É este".
  - **"Avisar pelo portal"** na cotação: e-mail aos contatos dos convidados que ainda podem responder,
    com o endereço do portal e o e-mail preenchido — **sem código de acesso**. O link avulso continua.
  - E-mail pelo envio compartilhado `envio_email.py` (Resend; sem chave não envia; teste nunca envia).
  - Gate: `tests/test_portal_fornecedor.py`.
- **Oportunidades (fase E):** o fornecedor oferece um **lote** pelo portal ("＋ Oferecer lote") e o
  comprador recebe a análise pronta na aba **Oportunidades** e no "Precisa de você".
  - A oferta fica em `neg_oportunidade`, **fora** de `neg_negociacao`, até o aceite: negociação aberta
    consome o "em negociação" do orçamento, e fornecedor nenhum pode mexer no orçamento só por oferecer.
  - **Vendedor**: fornecedor dele, loja, produto (os que ele já cotou aqui, o código exato ou um texto —
    não há busca por nome no cadastro do mercado), embalagem, quantidade, preço, frete, prazo, validade.
    Acompanha só a situação; motivo da recusa e análise são internos. Até 30 ofertas abertas por contato.
  - **Análise** (`negociacao/oportunidade.py`, conta pura): cobertura atual → com o lote (para cima, régua
    do Compras, na unidade da FILIAL da oferta), pedido em aberto como cenário separado, custo com frete
    contra a última entrada (sem ela, o custo do cadastro), margem bruta estimada e os sinais com o
    motivo. Limite de cobertura = `cobertura_total` do ⚙ Parâmetros. Sem giro = "não calculável".
  - **Aceitar** refaz a conta (alerta que a tela não mostrou → 409, olhe de novo), não aceita oferta
    vencida e cria UMA negociação do tipo Oportunidade, com a regra de aval. ⚠️ O custo do item é o da
    **mercadoria** (é o que vai na planilha do ERP); o frete vai na observação e **não** entra no valor
    que a alçada e o orçamento medem. Fechar com a oferta já vencida pede a confirmação do fornecedor.
  - Gates: `tests/test_negociacao_oportunidade.py` (o exemplo da especificação) e
    `tests/test_negociacao_oportunidade_api.py`.
- **Demo de supermercado:** `docker-compose.demo-mercado.yml` + `DEMO_PERFIL=mercado` no gerador
  (2 lojas, 4 compradores por setor, fornecedor de uma categoria só) e
  `_seed_demo/seed_mercado_demo.py` (gestor@, comprador@, comprador2@). As cotações, pedidos, ofertas e o contato do portal de exemplo saem do
  `_seed_demo/seed_cotacoes_demo.py`; `MERCADO_FORNECEDOR_EMAIL` é o e-mail de quem apresenta (entra no portal
  como fornecedor e é o único que recebe e-mail). ⚠️ Para montar a base FORA do container, defina também
  `DEMO_DB_NAME`: é ela, e não `DB_NAME`, que os geradores usam (padrão `joga_demo`, que seria sobrescrito). Sem a env o gerador sai
  idêntico (gate `tests/test_demo_mercado.py`). Imagem pelo código do commit (`sha-…`), nunca
  `:latest` nem `:teste`.

## 🚚 Módulo Agendamento de recebimento — **opcional, por instância**

O fornecedor marca o horário de entrega num link, o mercado sabe antes quem vem e com o quê, e a
portaria registra o dia. Plano completo fora do repositório (público): `JOGA-Negociacao/PLANO-AGENDAMENTO.md`.

- **Módulo PRÓPRIO da tela inicial**, não um pedaço do Compras: área nova `agendamento` em
  `multpel_users.areas`, cartão no `/portal`, item no seletor do cabeçalho, caixa no cadastro do
  Admin. Quem tem só esta área (o porteiro) entra direto no módulo e não vê estoque, orçamento nem
  negociação. Fonte única do destino de cada área: `server.HOME_AREA` + `destino_pos_login()`.
- **Interruptor:** `MODULOS=...,agendamento`. Desligado: `/agendamento/*` em **404**, a área não vale
  para ninguém (mesmo gravada no cadastro), nada no portal, no cabeçalho ou no Admin, nenhuma
  requisição. Import tolerante a falha no `server.py`, guarda de login + área (`_guard_agendamento`).
- **Menu próprio** pelo gancho `window.JOGA_MENU` do `joga-header.js` (a página declara os grupos;
  Comercial e Gestão de Estoque seguem montando o menu como antes).
- **Papéis:** gestor de recebimento (admin ou a marca `gestor_recebimento`, no Admin) configura;
  os demais operam. O Admin também ganhou a marca **"Gestor de compras"** da Negociação, que antes
  só o seed da demo preenchia. As duas só aparecem (e só são lidas/gravadas) com o módulo ligado
  (`server._flags_gestor_ligados`).
- **Fase 0 (feita):** pacote `agendamento/` (`core.py` puro, `store.py`, `routes.py`, página própria) e a
  **Configuração**: por local de recebimento (= filial de estoque) docas e horário por dia da
  semana; regras da agenda (intervalo, folga, antecedência, tolerância) e tempo de descarga
  (fixo + minutos por palete por tipo; carga batida convertida em paletes e mais lenta). A tela
  mostra a cada número mudado **quantos caminhões cabem** (`/agendamento/api/simular`, a mesma conta
  do servidor) e copia a configuração de uma loja para as outras. Portaria, Agenda e Fornecedores
  com o estado vazio verdadeiro (preenchidas na fase 1).
- **Fase 1 (feita): agenda interna + portaria.** Tabelas `ag_agendamento` e `ag_evento` (histórico só
  de inclusão). Hora sempre com fuso, calculada em Brasília com fuso FIXO −03:00 (`core.BRT`: sem
  horário de verão desde 2019, e o contêiner pode não ter a base de fusos).
  - **Agenda** (recebimento/gestor): faixa da semana com a ocupação de cada dia, grade docas × horas,
    "pedidos sem agendamento" (pedido em aberto do ERP que chega em até 7 dias, por fornecedor) e
    o formulário que só oferece **horários que cabem** (`core.janelas`: expediente, nunca no passado,
    doca livre a descarga inteira, folga do dia guardada para encaixe).
  - ⚠️ **Nunca agenda dupla:** a gravação trava o local (`pg_advisory_xact_lock`) e relê o ocupado
    antes de escolher a doca; o horário é revalidado no servidor. A segunda pessoa recebe 409.
  - **Portaria** (celular/tablet): cartões na ordem do horário, **um botão por passo** (Chegou →
    Doca n → Descarregou → Liberar), "Desfazer" em vez de "tem certeza?", recusar com motivo, caminhão
    sem agendamento (encaixe). **Sem rede**, o toque vale na tela e fica numa fila no aparelho com
    a HORA DO TOQUE; sai sozinho quando a rede volta. A `chave` de cada toque impede gravar duas
    vezes (o reenvio de um toque que já entrou não é erro).
  - Passou da tolerância sem chegar → **"não compareceu" automático** (ao abrir o dia); quem chega
    atrasado ainda entra.
  - **Demo:** `DEMO_AGENDA=1` + banco com "demo" no nome → `agendamento/demo.py` gera 45 dias de
    histórico (fornecedores pontuais, que atrasam e que faltam), os próximos 6 dias e o **dia de hoje
    coerente com a hora em que se abre a tela** (refeito no máximo a cada 30 min enquanto ninguém
    mexeu no dia). O `--avancar` diário desloca a agenda junto com o resto.
  - Gate: `tests/test_agendamento_fase1.py`.
- **Fase 2: o fornecedor marca.** Duas portas, a MESMA tela (`agendamento/entrega.html`) e as mesmas regras
  (`servico.py`): o **link do fornecedor** `/entrega/<código>` (sem login, para o WhatsApp) e o **Portal**
  `/fornecedor/entregas`. `externo.py` registra a API nas duas.
  - O código do link é **assinado** com a `SECRET_KEY` (fornecedor + versão; `ag_link` só guarda a versão): é
    sempre o mesmo, "gerar outro" ou desligar mata o anterior. ⚠️ Trocar a `SECRET_KEY` mata todos os links.
  - Três passos: pedido em aberto → o que vai (tudo marcado) → carga e horário (só os que cabem, com a antecedência
    mínima e sem usar a folga; `core.janelas_fornecedor`). O mesmo pedido não ganha dois horários.
  - **Vai menos que o pedido** → status `pendente`: segura a doca e espera o comprador (aceitar confirma; "esperar
    completar" cancela e libera). ⚠️ O porteiro não decide (`routes._pode_decidir`).
  - **Passe do motorista** `/entrega/passe/<código>`: outra assinatura, só abre a própria entrega; QR com o
    código curto, lido pela câmera na Portaria (`BarcodeDetector`; sem ele, digita-se o código).
  - O recebimento arrasta o bloco na agenda (`/mover`) e o fornecedor do portal é avisado por e-mail.
- **Fase 3: nota × confirmado, antes da doca.** `nfe.py` lê o XML (recusa DOCTYPE/ENTITY, 2 MB, só o resumo é
  guardado) e liga os itens ao cadastro: o que o ERP já ligou → EAN → código do fabricante → descrição muito
  parecida com o mesmo tamanho. Não reconheceu = "não reconhecido", nunca "produto a mais".
  - A nota vem do anexo (link, portal ou recebimento) ou do banco do cliente: o **extrator** grava
    `nfe_recebida` / `nfe_recebida_item` (contrato em `notas_erp.py`, DDL em `_seed_demo/schema.sql`), lidas a cada
    20 min pelo agendador do app, ao abrir a agenda e logo que o fornecedor marca. Só avisa, não bloqueia.
- **Fase 4: nota do fornecedor** (`core.nota_fornecedor`, conta aberta; critério sem dado sai e o peso se reparte;
  menos de 3 entregas = sem nota), **régua do mercado** (espera de quem chegou no horário, por hora do dia) e o
  **tempo de descarga medido** pela Portaria, para afinar a configuração.
  - **Com a Negociação** (import preguiçoso, nenhum depende do outro para subir): a decisão do corte e da nota
    aparece no "Precisa de você" e se resolve lá, sem a área Agendamento; a faixa de entregas usa os horários
    marcados e a capacidade das docas por dia da semana (a configuração passa a ser uma só); a nota de entrega
    aparece no registro; corte aceito aparece na conferência.
- **Fase 5:** Portaria **sem internet** (`sw.js`, servido de `/agendamento/` por causa do alcance: rede primeiro,
  guardado só se ela falhar, apagado quando a sessão termina), placa do motorista apagada depois de 180 dias e
  `docs/MANUAL_AGENDAMENTO.md`.
  - Gates: `tests/test_agendamento_fornecedor.py` e `tests/test_agendamento_negociacao.py`.
- ⚠️ **Hora com fuso:** os `_iso` dos stores (negociacao, portal, agendamento) convertem para Brasília. O banco de
  produção roda em UTC e as telas cortam o dia do texto: depois das 21h a data saía a do dia seguinte.
- **Achado de passagem:** numa instância **sem Comercial**, a raiz `/` mandava todo mundo ao
  `/estoque/`, sem olhar a área da pessoa; agora segue o `destino_pos_login()` de quem está logado.
- **Demo de mercado:** `MODULOS=compras,negociacao,agendamento`; o seed cria `recebimento@` (só o
  Agendamento), dá ao `gestor@` a área e a marca de gestor de recebimento, e configura as duas lojas
  (docas e horários diferentes).
- Gate: `tests/test_agendamento_fase0.py`.

## 📦 Módulo Compras (features)

Navegação em 2 níveis: **Visão · Comprar · Pedidos · Estoque · Análise** (23 abas) + a tela de
CAMPO da pesquisa de preço, que fica **fora** do painel (`/estoque/pesquisa`). Foco no comprador.
- **Visão** — Cockpit + Painel gerencial (5 pilares) + Meta de ruptura + **Performance** +
  **Evolução do estoque** (ADM).
- **Comprar** — Abastecimento (sugestão de compra), Estoque zerado, Plano reposição.
- **Pedidos** — Orçamento (meta × realizado × pedidos), geração de pedido de compra (PDF + planilha Winthor).
- **Estoque** — Cobertura, Parado, Validade (FEFO), Vencidos, Ruptura por comprador, Ocupação.
- **Análise** — Desempenho comercial, Compras × Vendas, Fornecedores, ABC-XYZ, Produtos, Qualidade da base.

**Aba Evolução do estoque — a única série HISTÓRICA do módulo** (08/2026, pedido do diretor:
"acompanhar de fato se estamos tendo evolução positiva ou não… é gestão comprovada"). Valor de
estoque, capital parado, cobertura e ruptura ao longo do tempo. **Restrita ao ADM** enquanto a
série não amadurece.
- ⚠️ **O histórico NÃO pode ser gerado para trás, e isso não é limitação de esforço.** `PCEST` é
  **posição**: o `QTESTGER` de ontem foi sobrescrito e não existe no BI nem no Winthor. A aba
  Vencidos consegue mostrar mês a mês desde sempre porque perda por validade é **evento datado**
  (fica no livro); saldo é **estado**. Mesmo app, mesma pergunta, respostas opostas — e é essa
  distinção que decide o que dá para reconstruir. A **cobertura** é a mais irrecuperável: depende
  de `QTVENDMES1..3`, que são janelas móveis regravadas todo mês.
- **Guarda-se o INGREDIENTE, não o resultado** (`estoque_foto_item`: qtdisp, custo, giro, datas).
  Gravar "parado = R$ X" congelaria a série na régua daquele dia, e aí **corrigir uma régua vira
  degrau no gráfico** — numa aba feita para provar gestão, degrau de definição é lido como
  resultado de operação. Com o cru, mexer em `novo_dias`/`ideal_dias`/`eh_parado` **recalcula o
  passado inteiro**. Gate: `tests/test_historico_estoque.py`.
- **A ruptura é CONTRAPESO, não enfeite.** Estoque caindo, sozinho, pode ser desabastecimento.
  Por isso `valor_estoque` é a **única métrica sem cor** na tela (`_EVO_DIRECAO`): só parado ↓,
  ruptura ↑ e % ideal ↑ têm direção inequívoca. Pintar queda de estoque de verde faria a aba um
  dia comemorar uma ruptura.
- ⚠️ **Duas convenções de faixa, e as duas espelham a tela de propósito**: as faixas de cobertura
  seguem o Painel gerencial (`resumo_cobertura`, giro≤0 cai no 121+, então Σ faixas = valor de
  estoque e o empilhado fecha com o KPI); o trio ideal/risco/sem-giro segue `resumo_estoque_ideal`
  (sem-giro à parte). Unificar faria a série discordar de uma das telas que ela reproduz.
- **Robô** (`estoque/historico.py` + job no `server.py`): **18h-22h**, minuto 40 (ver acima). Janela de 5 passagens
  para um restart no horário exato não custar o dia — e a foto **só sai depois do refresh do dia**,
  senão grava a posição de ontem com a data de hoje. `ja_fotografado` impede refazer nas passagens seguintes;
  upsert porque o Swarm pode ter réplica. **Fora do `CRON_HABILITADO`**: aquele interruptor é para
  não mandar e-mail, e perder um dia de foto é irrecuperável.
- **Grão `data × unidade × produto`** (~6k linhas/dia, ~265 MB/ano na base real da Multpel: 4.519
  produtos de revenda, 286 fornecedores). `unidade` inclui "todas" e se sobrepõe às demais de
  propósito — faixa de cobertura não é decomponível por filial (o giro soma junto com o saldo).
- **Demo**: o robô não roda lá (`ANALYTICS_HOJE` fixo ⇒ a base não envelhece). O histórico vem do
  `_seed_demo/seed_historico_demo.py` (90 dias, SEED 42), senão a aba abriria vazia na
  apresentação comercial. Trava igual à do `seed_metas_demo` (`DEMO_SEED=1` + recusa `multpel_db`).
- **Recorte: comprador · fornecedor · curva · XYZ · unidade** — os quatro primeiros são gravados
  NA FOTO, então o passado não se reclassifica quando um item muda de curva. ⚠️ A curva ABC é o
  Pareto da venda do PERÍODO, e o robô fotografa numa janela MÓVEL de **90 dias**, não no default
  "mes" (que é o ACUMULADO do mês — no dia 1º a curva sairia de um dia de venda, e a série ganharia
  dente de serra em toda virada de mês). A tela declara a janela. **Depto e Buscar produto a aba NÃO honra** e avisa
  na tela — filtro que não responde em silêncio é a falha clássica do módulo.
  ⚠️ **Recorte novo tem de entrar na condição do rollup**, senão a aba serve o agregado da
  empresa para quem pediu a curva A — sem erro, só o número errado.
  Gate: `test_qualquer_recorte_desvia_do_rollup`.
- **"Itens em ruptura" é CONTAGEM de SKUs** (disponível ≤ 0 e giro > 0), não o catálogo: o KPI
  mostra `309 de 2.877`. Medido na base real: curva A 17/366 (4,6%) × curva C 268/2.061 (13%).
- **Ruptura por CURVA + %** (08/2026, pedido do diretor). É a **ruptura REAL** — item zerado com
  giro, tenha ou não pedido em aberto ("esquece a ruptura da meta; o objetivo é medir a evolução
  da real, o que tem ou não tem de fato no estoque"). ⚠️ Portanto **não é o número do placar da
  Meta de ruptura**, que só conta o que está sem providência e é sempre menor — a tela declara
  isso, senão alguém lê 11% aqui contra a meta de 2% de lá. Sai em **%** porque a curva C tem ~6x
  mais SKUs que a A e a contagem crua a mostraria sempre no topo. Deu para atender **sem perder
  história** porque a `curva_abc` já era gravada por item desde o 1º dia. Item sem curva → **C**,
  como no placar. Gates: `test_ruptura_por_curva_sai_na_foto_do_dia` e
  `test_a_ordem_do_select_casa_com_o_agregar` (a foto viaja como tupla POSICIONAL do SQL até o
  `agregar`: coluna nova num lado só desloca todos os campos seguintes, sem erro).
- 🩹 **1ª foto em produção: os gráficos saíam EM BRANCO** (19/08, "PQ ficou em branco?"). Não
  faltava dado — o Chart.js pinta **segmentos entre pontos**, e com `pointRadius:0` uma série de
  um dia não tem o que desenhar. O eixo já vinha escalado no valor certo (R$ 7.000k), que é a
  prova de que o dado chegou; a barra do 1º gráfico aparecia porque barra se desenha **por**
  ponto, o que fez parecer que só a cobertura falhara. Junto, os 4 KPIs diziam "R$ 0,00 (0%) na
  janela" — com uma foto o delta é zero por construção, e "0%" afirma uma medição que não foi
  feita (hoje sai `—`). O sintoma só existe no **primeiro dia de cada instância nova**, por isso
  virou gate: `tests/test_evolucao_acesso.py`.
- 🩹 **Capital parado: a série passou a usar a régua do Cockpit (60+ dias)** — antes usava a do
  `parado_faixa_de` (piso **15**), e no BI real, no mesmo dia e na mesma base, a série dizia
  **R$ 433.647** onde o Cockpit dizia **R$ 181.182**, as duas com o rótulo "Capital parado".
  **Não eram conceitos diferentes:** somando só as faixas de 61 dias para cima, a régua antiga
  dava R$ 181.155 — os R$ 26,79 de resto eram o item com exatamente 60 dias (uma banda começa em
  60, a outra em 61). Era a mesma conta concordando por sorte. Item sem vender há 20 dias é
  **rotação** num distribuidor, não dead stock: a faixa 15-30 sozinha eram R$ 151.699, e
  chamá-la de capital parado fazia o KPI gritar lobo. Fonte única: **`core.status_parado_de`**,
  chamada pelo `construir_produtos` e pelo `agregar`. A **aba Estoque parado segue em 15+** de
  propósito — lá o papel é mostrar o gradiente. ⚠️ Muda o número **sem ninguém mexer na
  operação** (a série inteira cai ~50%, sem degrau, porque a foto guarda o ingrediente):
  comparar antes×depois uma vez. Gate: `test_a_serie_da_evolucao_usa_a_MESMA_regua_do_cockpit`.
- **O rollup se auto-invalida** (`_rollup_atual`): payload gravado por uma versão anterior do
  `agregar` é recusado e a leitura cai no cru. Antes, métrica nova exigia lembrar do
  `rebuild_rollup` no deploy — e esquecer **não dava erro**, servia o agregado velho em silêncio.
  ⚠️ A checagem por CHAVES só pega métrica nova; **não vê métrica que muda de significado** — foi
  o caso do parado acima (mesmas chaves, número diferente). Por isso o payload leva um selo
  **`_v` (`_ROLLUP_VERSAO`)**: suba o número sempre que mudar o resultado do `agregar`.
  O rebuild continua valendo, mas agora por **performance**, não por correção.
- **⬇ Excel da "Foto dia a dia"** (06/10/2026): `/estoque/api/evolucao.xlsx`, ADM-only, a MESMA
  série da tela (`_evolucao_serie`, fonte única) pela mesma querystring (`S.evoQS`); números puros,
  recorte no topo do arquivo. Gate: `tests/test_evolucao_export.py`. Ainda fora do catálogo de e-mail.
- **Risco a vencer até 90 dias** (10/2026, pedido do João: "o histórico seria top"). Barras por
  faixa (0-15/16-30/31-60/61-90) + coluna e Excel. É a **régua da aba Validade** —
  `max(0, qt − giro × dias) × custo` — e a série **chama o próprio `core.validade_fefo`**
  (`historico.risco_validade`), com "hoje" = o dia da foto; nada de 2ª fórmula.
  - **Grava-se o LOTE, não o risco** (`estoque_foto_lote`: data × unidade × produto × validade →
    qt; ~1.100 linhas/dia no Atacado). Giro e custo já estão na `estoque_foto_item` do mesmo dia,
    e o INNER JOIN dos dois recalcula o risco com qualquer régua e honra comprador/fornecedor/
    curva/XYZ **do dia** — um "risco = R$ X" gravado não honraria nenhum recorte. INNER e não LEFT
    porque a aba só mostra lote de produto que está no snapshot (`lotesFiltrados`).
  - ⚠️ **Tabela própria, não o payload do `estoque_foto_estado`** — que é a regra para estado
    novo. O `_com_estado` copia TODAS as chaves do payload para cada dia da série: a lista de lotes
    iria parar na resposta da API, vezes os dias da janela.
  - ⚠️ **Sem cor** (`_EVO_DIRECAO["risco_90"] = None`): lote que vence sem vender sai da janela
    (validade ≥ hoje) e lote levado para a rua 99 sai do endereçado — o risco cai justamente
    quando a perda se consuma ou muda de lugar. Medido em 10/2026: a **avaria do Atacado subiu
    perto de 40%** num período em que não houve nenhuma baixa por validade.
  - O **"90+" fica de fora**: na aba ele vai até o `horizonte_val`, aqui iria até onde o lote foi
    gravado — mesmo rótulo, dois números.
  - **Costurado na rota** (`juntar_risco_validade` no `_evolucao_serie`), como os vencidos, e não
    no `serie()`: a Nota do comprador também chama o `serie()` e não deve pagar a consulta.
  - Para o KPI não ficar mudo, o `_resumo_evolucao` passou a medir a variação do **1º ao último
    dia em que a métrica existe** (com `de` para a tela dizer "desde"), não do 1º dia da janela.
  - **Só existe a partir do deploy.** Gate: `tests/test_risco_validade_historico.py`.

**Aba Fornecedores — ciclo de compras + lucro com verba** (07/2026). Quatro colunas novas:
`Compras` (quantas vezes compramos no período), `Ciclo 12m` (de quanto em quanto tempo),
`Lucro bruto` e `Lucro c/ verba`. Cruzar **Ciclo × Lead time** é o que a aba passa a responder:
ciclo menor que o lead = pedido novo antes do anterior chegar.
- ⚠️ **Janelas diferentes de propósito.** `Compras`/`Venda`/`Lucro`/`Verba` seguem o seletor
  **Venda** do topo (é o que permite somar lucro + verba na mesma régua — somar lucro de 1 mês com
  verba de 12 meses é o erro fácil e caro aqui). O **Ciclo** é sempre **12m**: é comportamento do
  fornecedor, e em janela curta quase todo fornecedor teria 1 pedido só.
- ⚠️ **Ciclo conta DATAS distintas, não pedidos** — o mesmo fornecedor recebe vários NUMPED no
  mesmo dia (um por filial/condição) e contá-los criaria intervalos de 0 dia. `Compras` conta
  pedidos porque a pergunta é outra. <2 compras em 12m → ciclo `—` (nunca 0).
- **Verba = NEGOCIADA** (`PCVERBA.VALOR` por emissão), não aplicada: aplicado é evento de
  caixa/acerto e descolaria da competência do lucro. Hoje entra **toda** verba, inclusive
  `200013 Premiações e campanhas` (decisão do diretor: refinar depois) — mas a parcela de campanha
  viaja separada (`verba_campanha`) e a tela **avisa o valor**; o opt-out é trocar
  `core.CONTAS_VERBA_CAMPANHA` de rótulo para filtro.
- ⚠️ **`Lucro bruto` NÃO se recalcula como `venda × margem`** (foi como o pedido veio escrito).
  `margem` é `lucro ÷ venda` arredondada a 1 casa — o caminho de volta reintroduz erro e faria a
  aba divergir do Comercial, que bate centavo-a-centavo com o RCA. O `lucro` já era agregado e só
  não era exibido.
- ⚠️ **Custo zero de query, mas fora do `/api/snapshot`.** Reusa os caches do Lead time
  (`_leadtime_raw`) e das Verbas (`_verbas_raw`). Fica no **`/api/fornecedores_extra`**, buscado só
  quando a aba abre — pendurar no snapshot (que TODA tela carrega) faria a tela inicial pagar por
  duas abas que a maioria não abre. Gate: `tests/test_fornecedores_ciclo_verba.py`.
- ⚠️ **A aba Fornecedores é calculada DUAS vezes** — no front (`renderFornecedores`, para os
  filtros responderem sem round-trip) e no back (`core.fornecedores`, para o export). Coluna nova
  entra nos dois, senão o Excel/PDF diverge da tela.
- ⚠️ **Enquanto o `/api/fornecedores_extra` não chega, o crescimento sai `—`, NUNCA o cálculo
  antigo.** A 1ª versão caía no somatório local como fallback — ou seja, mostrava o número
  **bugado** (ano anterior truncado) durante a carga, e **para sempre** se o endpoint falhasse,
  sem avisar. Número errado que parece plausível é pior que célula vazia, ainda mais um que chega a
  inverter o sinal. Hoje são 3 estados explícitos: carregando → `—` + aviso; falha → `—` + aviso em
  vermelho; pronto → valor correto.
- 🩹 **Crescimento (YoY): NÃO somar `venda_ano_ant` dos produtos da tela.** Bug achado pelo diretor
  em 07/2026 e corrigido em `core.yoy_fornecedor`. A tela só tem o que está no **snapshot de
  estoque ATUAL**: o numerador saía completo (o que vende hoje está no catálogo hoje) e o
  denominador perdia **todo item que saiu de linha nos últimos 12 meses** — universos diferentes
  nos dois lados da divisão. Medido no BI real: **18 fornecedores erravam >10 p.p. e 6 trocavam de
  SINAL** (o app dizia +21,9% num fornecedor que caíra 72,8%). Agora as duas janelas são somadas
  **completas**, sobre todos os produtos vendidos. Consequência aceita: a coluna passa a ser do
  fornecedor INTEIRO e não responde aos filtros de recorte — a tela avisa quando há filtro ativo
  (mesma política do card de Orçamento). Produto sem cadastro de revenda fica fora dos dois lados
  (0,49% da venda do ano anterior) — é o teto de precisão do método.
  **Validado contra a rotina 111 do ERP** ("Resumo de Faturamento por Fornecedor"): HIPERROLL
  17,63% × 17,63% (exato, bruta e devolução no centavo), Ind. Papéis −3,38% × −3,35%,
  GALVANOTEK 7,44% × 7,26%, BOMBRIL 3,31% × 2,35% (a sobra é ST/IPI — o 111 desconsidera ST).
  ⚠️ Ao conferir com o 111, **igualar a filial**: o relatório sai com todas e a tela usa a unidade.
  Gate: `tests/test_fornecedores_ciclo_verba.py` (caso da PEGON travado nos números reais).

**Aba Fornecedores — 3 cards de total (Venda · Lucro · Margem)** (09/2026, pedido do João Victor:
*"fui fazer uma análise ali naquela tela de rentabilidade por curva ABC e não tem o total em lugar
nenhum, seja da margem, receita ou lucro… tenho que ir em outra tela da JOGA olhar"*). São os
mesmos cards do Cockpit, no topo da aba, somados sobre **o que a tabela lista** (filtros do topo +
Curva + Classe). Motor puro `fornTotais(rows, extraPronto)` no `estoque.js`; zero query.
- ⚠️ **Margem = Σlucro ÷ Σvenda** (ponderada), nunca média das margens das linhas — a régua do
  `margem_total` do Cockpit. Sem venda → `—`, não 0%.
- ⚠️ **Soma `Ff`, nunca `base`/`F`/as 300 renderizadas**: card e tabela com universos diferentes é
  o defeito do "Em risco" (789 × 791). Validado na demo: sem filtro, os três cards batem centavo a
  centavo com o Cockpit (R$ 962.237,11 · R$ 147.510,56 · 15,3%) e com a soma da tabela.
- ⚠️ **Com o filtro Curva ativo o total NÃO bate com o Cockpit, por construção** — aqui Curva é a
  ABC do *fornecedor* (Opção A), lá é a do produto. A tela declara quando o filtro está ligado;
  sem o aviso, a primeira comparação entre as duas telas vira chamado de "número errado".
- **"c/ verba"** no sub-label de Lucro e Margem segue o `/api/fornecedores_extra` com os 3 estados
  da coluna Cresc. AA: enquanto carrega ou se falhar sai `—`, nunca o bruto disfarçado.
- Só cards, sem linha de total no Excel/PDF (decisão de escopo). Gate: `tests/test_fornecedores_cards.py`
  (executa a função pura no Node + gates de código).

**Drawer 360° do FORNECEDOR** (07/2026, pedido do diretor: "venda mês a mês do fornecedor, igual
tem a do produto"). Clique na linha da aba Fornecedores → venda 12m **com o mesmo mês do ano
anterior sobreposto**, ciclo × lead, pedidos em aberto, a comprar (c/ impostos) e top produtos.
- ⚠️ **A série agrega no FATO por `CODFORNEC`** (`q_venda_fornecedor_mensal_rca`), **não** somando
  os produtos da tela — somar produtos é o bug do YoY já corrigido (item que saiu de linha some do
  histórico). Provado equivalente com o mesmo filtro: **R$ 74.636,87 nas duas agregações, R$ 0,00
  de diferença** — e agregar no fato custa **~6k linhas contra ~54k** da série por produto em 24
  meses (o `executeQueries` corta em **100.000**, armadilha que já mordeu no PCEST).
- **24 meses** de janela porque o gráfico sobrepõe o mesmo mês do ano anterior: sem isso a coluna
  `Cresc. AA` diz que caiu 20% e não diz **quando** nem se é tendência ou mês pontual.
- KPIs seguem o seletor **Venda** do topo; a **série é sempre 12m** exibidos (24m carregados) — é
  histórico, não recorte de tela (mesma política do Ciclo).
- `lead_confiavel=False` → a tela mostra `~26d (amostra fraca)`, não o número seco. Gate:
  `tests/test_fornecedor_360.py`.

**Drawer 360° do PRODUTO — Estoque por filial** (10/2026, pedido do João Victor: *"preciso saber se
alguma filial tem o produto, pois na filial atacado está zerado, aí tenho que entrar filial por
filial"*). Bloco logo abaixo dos KPIs: **disponível · giro · cobertura** de cada filial, com a da
unidade selecionada marcada. Motor puro `core.estoque_por_filial`; endpoint `/api/produto/<cod>`
(campo `por_filial`).
- ⚠️ **O giro vai junto do saldo de propósito.** Medido em 16/10/2026 no caso dele (58389): as
  lojas somavam 7 un, uns 5 dias do Atacado, e as duas ficariam zeradas — 4 un numa loja que gira
  12/mês não são sobra. Na base: dos 364 itens em ruptura no Atacado, 159 tinham saldo em outra
  filial e, na mediana, o excedente cobria 7,8 dias. Se a filial cede ou não é decisão do cliente.
- ⚠️ **Sem recorte de filial na consulta**, ao contrário de todo o resto do módulo: a pergunta é o
  que está FORA da unidade. Duas consultas POR PRODUTO, só ao abrir o drawer (posição + consumo de
  produção), cache 15 min — o corte transversal produto × filial são ~10 mil linhas e pesaria em
  toda tela que carrega o snapshot.
- ⚠️ **Mesmas réguas do card, filial a filial**: disponível = gerencial − avaria − reserva; giro
  com o consumo de produção (rotina 1122) somado; na filial industrial, consumo de 12m ÷ 12. Numa
  unidade de uma filial só a linha **repete o KPI** — conferido no BI em Atacado/A&M/AC. O giro é
  sempre a média oficial (forecast/sazonal vêm do RCA, sem grão de filial de estoque).
- ⚠️ **Filial de faturamento não entra só por ter giro** (a 8 tem QTVENDMES em 1.528 itens sem ter
  estoque). Filial com saldo entra mesmo fora de toda unidade: a 10 tinha 12 itens e não aparece em
  nenhuma tela — sai como "Filial 10".
- 🩹 De quebra, o card **Cobertura** de item em ruptura dizia **"∞"**: o servidor manda
  `cobertura=None` sem giro **e** sem estoque, e o `cob()` não distinguia. Card e linhas passam pelo
  mesmo `cobQt` (zerado com giro = `0d`).
- Fica **fora da ficha Excel/PDF**, como os lotes e os endereços: a ficha é uma linha de campos
  fixos. Gate: `tests/test_estoque_por_filial.py`.

**Para o time de vendas: relatório enxuto dos parados + total de caixas no pedido** (10/2026, pedidos
do João). Dois botões, e cada um exporta o que a SUA tela lista (`rever_compra` no bloco "Rever antes
de comprar" da Abastecimento; `parado_vendas` na aba Parado, com a mesma seleção do export "parado"):
Cód · Produto · Fornecedor · Dias s/ venda · Estoque (cx) · Sem fator (un). ⚠️ O bloco **não** é a
lista de parados: só traz a compra suspensa (ainda com giro); medido na GALVANOTEK, 24 × 38 parados
60+ — os 15 sem giro só saem pela aba Parado. De quebra, o bloco cortava em 100 linhas sem avisar
(279 na empresa) e passou a avisar. O rodapé do modal de pedido soma as **caixas** como a coluna
"Caixas" (item sem fator à parte, em un). Gate: `tests/test_export_vendas_parados.py`.

**Para o time de vendas: zerados JÁ COMPRADOS + previsão de entrega** (30/10/2026, pedido do João:
*"eles ficam perguntando nos grupos… iríamos antecipar, informando eles antes deles perguntarem"*).
Botão `zerado_vendas` na aba Estoque zerado + coluna **Previsão** na própria aba. Entra o zerado
com pedido em aberto **ou** recebido em pré-entrada; Cód · Produto · Fornecedor · Qtd (cx) ·
Previsão · Situação. Motor `core.chegadas_por_produto`, sobre os cabeçalhos e itens que o
`_pedidos_data` já carrega — **nenhuma query nova**; mesmo universo do "Já ped." (gate).
- ⚠️ **A `DTPREVENT` só vale com MAIS DE 1 DIA após a emissão** (`core.previsao_entrega`): o
  Winthor carimba emissão+1 sozinho, e esse "chega amanhã" iria do PDF para o cliente. Sem
  promessa, emissão + `PRAZOENTREGA` (ou 10 d), marcada **`≈` / estimada**. É mais rígida que o
  híbrido do `orcamento_winthor` (> emissão), que **não foi mexido** — medido em 30/10/2026, nenhum
  dos 82 pedidos em aberto tinha emissão+1 (62 com promessa real, 19 com a própria emissão), então
  hoje as duas réguas dão a mesma data.
- ⚠️ **Data vencida sai como "atrasado X d"**, nunca a data velha seca — senão a pergunta volta ao
  grupo. Item em vários pedidos: vale o que chega primeiro, com a contagem.
- Medido no Atacado em 30/10/2026: 384 zerados → **146** no relatório (128 com pedido, 18 só em
  pré-entrada), 11 estimados, **34 atrasados** (mediana 7 d, máx. 81). Gate: `tests/test_zerado_vendas.py`.
- **Agrupado por fornecedor** (04/11/2026, João: *"consegue agrupar sempre por fornecedor"*): o
  `estoque_zero` e o `zerado_vendas` saem ordenados por fornecedor → chegada mais próxima, e o PDF
  agrupa (`_PDF_GRUPO`). O cabeçalho de grupo padrão do `_gerar_pdf` soma valor em estoque, que no
  zerado é sempre R$ 0, então cada view tem o seu resumo ("N com pedido" / "N atrasados"). Com o
  grupo, a coluna Fornecedor sai da tabela e a descrição herda a largura.

**Falta na Matriz: zerado no balcão com saldo no depósito** (08/12/2026, João Victor: *"os
vendedores só conseguem vender pela filial 3, porém a logística recebe pela 3 e pela 5… não
conseguimos ver o que está em casa filial, apenas item a item"*). O Atacado soma o estoque da 3 e
da 5, então o item zerado na 3 com saldo na 5 **não aparece como zerado em tela nenhuma** — o
vendedor não tem o que vender e o painel diz que tem. Segunda lista da aba **Estoque zerado**
(botões *Zerados / negativos* × *Falta na Matriz*, padrão Queda × Em alta do Radar: os cards não
mudam, a tabela troca) + view `falta_venda` no catálogo do e-mail (para a logística). Motor
`core.falta_na_filial_venda`.
- **Regras fechadas com o João:** entra com cobertura na filial de venda **< 15 dias** (zerado
  incluso), giro > 0 e saldo no depósito; **Transferir** leva a **30 dias**, em caixa fechada,
  limitado ao saldo de lá (menos de uma caixa ou sem fator → unidades; "tudo" quando o depósito
  não basta). Env `FALTA_VENDA_GATILHO_DIAS` / `FALTA_VENDA_ALVO_DIAS`.
- ⚠️ **Pedido de compra em aberto NÃO abate** a transferência — decisão dele: esvaziar o depósito
  primeiro (estoque mais antigo). O pedido e a previsão aparecem ao lado.
- **Disponível na venda = disponível da unidade − disponível das origens** (mesma régua do card:
  gerencial − avaria − reserva). A consulta (`q_estoque_origem`) traz só as filiais de ORIGEM e só
  com saldo — poucas linhas, cache 30 min, sem pesar nas telas. Saldo negativo na origem entra na
  subtração com sinal, mas não se transfere. Conferido no BI: a subtração bate com a leitura direta
  da filial 3.
- **Giro = o da UNIDADE.** O `QTVENDMES` do PCEST da 3 já inclui o que a 7 e a 8 faturam (medido
  em 08/12/2026, produto a produto contra o RCA), que é a regra dele ("considerar a venda das três
  filiais"). ⚠️ Achado junto, **não mexido**: em alguns itens que vivem no depósito o `QTVENDMES` da
  3 sai bem acima da venda do RCA — infla o giro do card e da sugestão desses itens. Investigar.
- **Filial de venda é dado da unidade** (`"filial_venda": "3"` no Atacado de `_UNIDADES_PADRAO`),
  não código. Unidade sem a chave (A&M/AC/JID e o `UNIDADES_JSON` da demo) → a lista não aparece.
  Base de estoque "endereçado" desliga (a subtração deixa de fechar). Falha na consulta →
  botão apagado com aviso, nunca lista vazia.
- O filtro de status da aba **não** viaja no export da falta (`exportQS`). A tabela tem ordenação
  própria (`renderTable(..., sortId)`), do mais perto de zerar para o mais folgado.
- 🚧 **Fase 2 pedida:** direcionar o RECEBIMENTO (receber direto na 3 o que tem giro) — regra e
  lugar na tela a definir. Gate: `tests/test_falta_venda.py`.

🩹 **Item zerado que vendeu no mês sumia do painel** (10/2026, achado pelo João Victor: *"o item
56664 não aparece na JOGA, porém está ativo no Winthor"*). O `q_snapshot_estoque` corta quem tem
estoque zero **e** venda zero nos 3 meses fechados — certo para o catálogo morto (**1.607** itens
de revenda no Atacado), errado para o 56664: vendeu em abr–jun, nada em jul–set (provavelmente
sem estoque), 8 un em 10/10, zerado em todas as filiais. A ruptura que dura 3 meses apagava o
item da tela que mede ruptura — e os fallbacks de giro do `core` (`giro_novo_item`,
`giro_mes_corrente`) existiam para isso, mas o DAX cortava o item antes de eles rodarem.
- Volta o item do universo **fora do snapshot que vendeu no mês corrente** (RCA, filiais de venda
  — a mesma série dos fallbacks). `core.zerados_com_venda_no_mes` escolhe os códigos e uma consulta
  pequena (`q_snapshot_estoque(codprods=…)`, mesmas colunas) traz as linhas — soltar o corte do
  snapshot traria os 1.600 mortos a cada carga. O critério é o do `giro_mes_corrente`, então todo
  item que volta tem giro > 0 e entra como **ruptura**, nunca como "sem giro" de estoque zero.
  Medido em 20/10/2026: **6 itens** no Atacado.
- ⚠️ **Só o mês corrente, de propósito** (opção estreita). "Vendeu nos últimos 6 meses" traria
  **60** itens, muitos de pico pontual ou fora de linha: o 55465 vendeu 2.209 un em abril e quase
  nada depois, e o `giro_novo_item` projetaria 414/mês com sugestão de compra. O painel não
  distingue ruptura longa de item que saiu de linha — quem distingue é o `OBS2='FL'` no Winthor.
- ⚠️ **Fica de fora o zerado que só tem pedido em aberto** (19 em 20/10/2026, quase todos códigos
  novos): entraria como "sem giro" de estoque zero e inflaria o card. Ele aparece no Orçamento.
- ⚠️ **A ruptura sobe sem ninguém mexer na operação**, uma vez: placar da Meta de ruptura, nota do
  comprador e a série da Evolução (um degrau pequeno no dia do deploy — o passado não se refaz,
  porque o item não estava na foto). A meta do Orçamento (`_venda_comprador_30d`) segue no
  snapshot de sempre.
- **Item que CHEGOU e já saiu** (10/11/2026, João Victor: *"Pq os itens 70283 e 70284 não aparecem
  na JOGA? Eles chegaram dia 06/11"*). Itens novos: 1 cx e 10 un entraram em 06/11 e saíram em
  **bonificação** (SB) no dia 07/11 — estoque zero, nenhuma venda `S`, então nem o resgate acima os
  traz. `routes._chegou_e_saiu` busca pela entrada dos últimos 30 dias (`q_entradas_recentes`) e
  eles são montados junto, mas **separados da lista principal** (`routes.chegou_e_saiu`, campo
  `chegou_e_saiu` do `/api/snapshot`): só aparecem no filtro "Entrou nos últimos X dias" da
  Cobertura (MANUAL §7.9). Na lista principal virariam "estoque morto" no 121+ e "ruptura sem
  pedido" no Estoque zerado. Eram 16 no Atacado em 10/11.
- O texto do 360° dizia "item novo, menos de 3 meses de casa" para todo giro do fallback; agora
  não afirma o motivo (pode ser item novo ou que ficou sem vender).
  Gate: `tests/test_snapshot_venda_no_mes.py`.

🩹 **Cards da Cobertura fora do recorte da tela** (11/2026). Os cards de faixa e o gráfico somavam o
estoque inteiro; só a tabela e o "Por comprador" respondiam a **"Entrou nos últimos (dias)"** e a
**"Pedido em aberto"** — o card dizia um número e a tabela filtrada, outro. Hoje os cards somam o
recorte da tela e ignoram **só a faixa marcada** (eles são o seletor de faixa: se respondessem a
ela, as outras faixas zerariam). Gate: `tests/test_cobertura_cards_recorte.py`.

**Aba Verbas — a página inteira fala UMA janela** (08/2026). O rodapé da aba sempre prometeu
"negociado/aplicado = últimos 12 meses · saldo = posição atual", mas dois elementos não cumpriam.
Hoje vale a **invariante**: `KPI Negociado 12m` = Σ coluna Negociado da tabela = Σ barras azuis do
gráfico = Σ do "Por conta". Validado no BI: 819.001,73 (empresa) e 37.586,43 (RAZZO), nos quatro
lugares, diferença 0,00.
- ⚠️ **Filtro de fornecedor recorta no SERVIDOR** (`core.verbas_fornecedores(fornec=…)`), junto do
  comprador e em **interseção**. Filtrar só as linhas no cliente deixava tabela de 1 fornecedor ao
  lado de gráfico da empresa toda (a barra de julho dizia ~R$ 63k onde a verba da RAZZO era
  R$ 10.054,80). O parâmetro é **`fornec`** (não `fornec_cod`) e entra **nas duas chaves de cache**
  — servidor e cliente; sem isso o 1º fornecedor consultado é servido aos demais por 30 min.
- ⚠️ **O eixo do gráfico é de CALENDÁRIO, montado do PERÍODO — não dos dados.** Listar "os meses
  que tiveram movimento" colava barras não consecutivas: 27 meses de calendário em 14 barras, e
  **96% dos fornecedores têm buraco**. Mês zerado é informação.
- ⚠️ **Rótulo de mês por extenso (`ago/26`), nunca `26-08`** — em pt-BR aquilo se lê como *26 de
  agosto*. O app já tinha a convenção (`MES_ABREV`/`mesLbl12`); só as Verbas ficaram de fora.
- ⚠️ **As DUAS pontas são parciais** e as duas avisam com `*`: a 1ª porque a janela são 365 dias
  corridos (começa no meio do mês — R$ 13.019,12 ficam de fora), a última porque o mês corrente
  ainda corre. Não dá para mudar para meses fechados: o `Negociado 12m` tem de casar com o
  `Compra 12m` (também 365d) que forma o **% V/C**.
- **Saldo é exceção proposital**: continua **posição** (qualquer emissão), porque é estoque, não
  fluxo. Por isso o saldo de uma conta pode ser maior que o negociado dela. O **drawer** segue
  2024+ (auditoria), com a janela escrita na tela. Gate: `tests/test_verbas.py`.

**Orçamento — "Buscar produto" recorta os pedidos em aberto** (08/2026, pedido do diretor:
"saber se existe pedido para aquele item, a quantidade e quando foi feito"). O termo vai ao
servidor (`?busca=`, na chave de cache junto do comprador e do arraste) e o corte acontece em
`core.logistica_pedidos(busca=…)`, que já percorria as linhas de PCITEM — **nenhuma query nova**.
- ⚠️ **O recorte vale para a LISTA e para os AGREGADOS** (`core.recorta_abertos_por_produto`).
  Os cards de prazo leem a **contagem** do resumo e o **valor** da lista no cliente: recortar só
  um deixaria "15 entregas atrasadas" ao lado de uma tabela com um pedido.
- ⚠️ **Os KPIs de orçamento NÃO entram** — meta/comprado/saldo são do comprador no mês, não do
  item. A tela escreve isso quando há filtro ativo.
- **Duas quantidades por linha**: `pedida` responde "eu já pedi?", `a chegar` responde "está
  chegando?". Item **já entregue** dentro de pedido ainda aberto aparece com "a chegar" zerado
  em vez de sumir — sumir levaria o comprador a pedir de novo o que já recebeu.
- ⚠️ Busca por **descrição casa a FAMÍLIA** (`EMB.GALV.G65` → 5 pedidos, 28.701 un contra 24 un
  do código exato); a janela é de **180 dias**. As duas coisas estão escritas na tela.
  Gate: `tests/test_orcamento_filtro_produto.py`.

🩹 **Orçamento: "Pedidos da nossa plataforma" sumiam ao filtrar o comprador** (10/2026, achado pelo
João Victor: *"só tá aparecendo no filtro Empresa toda… sendo que são meus fornecedores"*). O pedido
gravava como comprador **o que estava no FILTRO na hora de lançar** — lançado em "Empresa toda" virava
`TODOS` e não casava com nenhum comprador; lançado com o filtro de outro, ficava no nome errado.
- A régua passa a ser a do módulo: **comprador do FORNECEDOR** (`PCFORNEC.CODCOMPRADOR`),
  `core.manuais_do_comprador`. Resolvida na **LEITURA** — os pedidos antigos se corrigem sem UPDATE
  no banco — e também no **POST** (o nome gravado passa a ser o certo).
- Fornecedor digitado sem cadastro cai no nome gravado; `TODOS` nunca é nome (só aparece em
  "Empresa toda"). Gate: `tests/test_orcamento_manuais_comprador.py`.

🩹 **Pedido válido e "em aberto" são decididos pelos ITENS, não pelo cabeçalho** (10/2026, João
Victor: *"esse pedido tá garrado aí há um tempo"* — o 565975, R$ 0,00, "atrasado" desde 24/08).
- **O Winthor deixa CABEÇALHO SEM ITEM no banco e as telas dele o escondem** — o João "não achava"
  o pedido. Conferido no Oracle (`MULTPEL.PCPEDIDO`): 565975 e 564011 existem com **0 linhas em
  PCITEM**; o BI é fiel. O 565975 foi a 1ª importação de XML que falhou (o válido é o 565977). São
  19 em 45 mil cabeçalhos desde 2007. Com `VLTOTAL = 0` o `recebido` nunca virava verdade.
- **A régua é a do próprio Winthor**: o pendente da `PCEST[QTPEDIDA]` (o que ele usa na sugestão
  de compra) é Σ(QTPEDIDA − QTENTREGUE) dos itens — **744 de 747** produto×filial batendo — e o
  "aberto pelos itens" concorda com o do cabeçalho em **1.241 de 1.241** pedidos reais desde 30/04.
  ⚠️ **Não é "valor zero"** (recusado): nenhum campo do cabeçalho separa válido de órfão
  (`CONFIRMADO`, `DTLIBERA`, `ORCAMENTO`, `DTENTRADAESTOQUE` iguais nos dois), e o 564011 tem
  R$ 24.666,90.
- `core.validar_pedidos`, chamado **uma vez** em `_pedidos_data` (os 5 chamadores do
  `orcamento_winthor` herdam): sem item → fora (lista, comprado, a entregar); com item → marca
  `_itens_em_aberto`. O **valor** segue o cabeçalho (régua da NF). Sem itens ou com a lista no
  teto do executeQueries (100 mil, corte calado) passa o cabeçalho intacto. Cache `peddata:v2`.
- Medido no BI (27/10/2026): só o 565975 sai — empresa 87 → 86 abertos, João 48 → 47; valor a
  entregar, comprado e aberto **idênticos ao centavo**. Gate: `tests/test_pedido_valido_pelos_itens.py`.
- ⚠️ Para conferir no Oracle pela consulta nativa do Power BI: **um comando, sem `;`**, com o schema
  (`MULTPEL.` ou `AMEMBALAGENS.`) — sem ele dá ORA-00942.

**Qualidade da base — 2 blocos, 2 universos, cada um declarado** (08/2026, pedido do diretor:
"a lista dos itens com erro de cadastro não dá para deixar numa aba, para consultar tudo que
está errado no sistema?"). Substitui o CSV gerado à mão: duas fontes da mesma lista divergem no
primeiro cadastro que o TI corrigir.
- **Bloco 1 (saldo)** — as 5 checagens antigas (`_QUAL_CHECKS`). Dependem de estoque, então
  rodam sobre o **snapshot**, recortado por FILIAL.
- **Bloco 2 (cadastro logístico)** — `core.qualidade_cadastro`, endpoint `/api/qualidade-cadastro`,
  sobre a **BASE INTEIRA**. Sem query nova: cadastro e embalagem já estão em cache.
- ⚠️ **É por isso que os dois números não batem, e a tela escreve os dois escopos.** Medido:
  **72** cadastros impossíveis na base contra **21** dentro do snapshot do Atacado. Ligar a
  checagem no snapshot faria a tela dizer 21 enquanto a planilha enviada ao cliente dizia 70.
- Categorias: `cadastro_impossivel` (72 — caixa implicada acima de `MAX_M3_CAIXA`/`MAX_KG_CAIXA`,
  sinal de dado do máster gravado na unidade) e `sem_cubagem` (241). Os limiares **viajam do core
  para a tela**, senão a explicação do critério mentiria ao mudar a guarda.
- ❌ **Não** virou card: "sem peso" (**0** produtos) e "sem fator de caixa" (1.744 = 38,7%, mas
  **todos** com `QTUNITCX = 1` explícito — venda em unidade é legítima, e um card com 1.744
  ensinaria a ignorar a aba). Gate: `tests/test_qualidade_cadastro.py`.

**Estoque parado — card "Novos"** (08/2026, achado pelo diretor: "os produtos novos estão caindo
como itens parados, sem venda… hoje eles vão para 121+"). Causa: em `core.parado_faixa_de`, quem
**nunca vendeu** (`DTULTSAIDA` vazia) entrava como "parado há infinito" e caía direto no 121+,
mesmo tendo chegado ontem.
- **A régua: quem nunca vendeu conta os dias a partir da ENTRADA** (`dias_sem_entrada`), não do
  infinito. Nunca vendeu + entrada dentro de `novo_dias` (⚙ Parâmetros, default **15**) → faixa
  **`novo`**; entrada mais velha → a faixa VERDADEIRA da chegada. Medido no BI: dos 272 itens em
  121+, **41 nunca venderam** e só 23 tinham entrada de fato antiga — os outros 18 estavam
  rotulados "parado 121+ dias" com chegada de 3 a 90 dias. **Total da aba intacto**: 923 itens /
  R$ 437.164,45 antes e depois, sobre os mesmos dados; **18 itens moveram, todos saindo do 121+**
  (10 para `novo`, 8 para a faixa real) e **nenhum** deles tinha venda.
- ⚠️ **NÃO basta "chegou há menos de 15 dias"** — foi a leitura literal do pedido, e ela pega **85**
  itens dos quais **75 já venderam antes** (é reposição de item normal). Pior: o cód. 57071
  (última venda há **1.249 dias**, chegado há 9, R$ 2.607) sairia do 121+ para um card chamado
  "Produtos novos", escondendo exatamente a compra que precisa aparecer. A regra exige
  **nunca ter vendido**, não só entrada recente.
- ⚠️ **São DOIS eixos e os dois mudaram**: `parado_faixa` (aba Estoque parado) e `status_parado`
  (Cockpit). Corrigir só um é a armadilha da Ruptura de novo. `status_parado` ganhou o valor
  **`novo`**, então **`status_parado` deixou de ser booleano** — quem testar a verdade do campo
  volta a somar produto recém-chegado como dead stock. Fonte única: **`core.eh_parado(p)`**
  (`ehParado` no JS), usada no capital parado, no alerta 120+, nos "maiores ofensores" e na coluna
  de valor parado da aba Fornecedores.
- Efeito no **Cockpit**: alerta "Parado 120+ dias" 278 → **260** itens (R$ 119.812 → 105.747) e
  capital parado R$ 188.435 → **174.494**. ⚠️ Isso **afrouxa o placar sem ninguém mexer na
  operação** — comparar antes×depois uma vez, senão parece ganho de gestão.
- Item que nunca vendeu e **não tem data de entrada** continua em 121+ (0 casos hoje) — lado
  conservador: na dúvida ele aparece, não some atrás de "novo". `novo_dias` tem clamp em
  `merge_params` (0 esvaziaria o card em silêncio, sem erro).
- Detalhes de tela: a faixa `novo` é a 1ª do bloco e **entra na soma** (não é bloco à parte — ela
  não acrescenta itens, TIRA do 121+ os rotulados errado); `FX_PARADO` virou `fxParado()` porque o
  rótulo carrega a janela em dias; a coluna "Dias parado" mostra **"chegou há Xd"** em vez de
  "nunca" nesses itens, e ganhou a coluna ordenável **"Chegou há"**.
  Gate: `tests/test_parado_novos.py` (18 testes, incluindo a partição das faixas).

**Estoque parado — "dias sem venda" pela última VENDA, não pela última saída** (25/11/2026, João
Victor: "esse item não tem venda, deveria estar em estoque parado"). O `PCEST[DTULTSAIDA]` é a
última SAÍDA de qualquer tipo: dois itens tinham saída na véspera com o estoque
intacto e nenhuma venda havia meses, e sumiam do Parado como "saíram ontem".
- `core.data_ultima_venda` + `routes._ultima_venda` (`q_ultima_venda_rca`: MAX(DTSAIDA) com
  CODOPER='S', filiais de venda da unidade, filtro de COLUNA). O RCA começa em 02/01/2024: saída
  dentro do histórico sem venda nele cai em `desde − 1` (121+), nunca em "nunca vendeu". Item que
  se move por **consumo de produção** segue no `DTULTSAIDA` (bobina não vende). RCA fora → régua
  antiga. Medido no BI: o Parado ganha alguns itens e outros trocam de faixa; a Nota não mudou.
- ⚠️ **A régua continua a da ÚLTIMA VENDA + caixas Novos/Recém-chegados** (`novo_dias`). Contar
  pela entrada (zerar o relógio na compra que chegou zerada) foi medido no mesmo dia — triplicava os
  Novos e tirava muito valor do capital parado — e **descartado pelo próprio João**: "o ideal era
  deixar como estava, última venda, usando o filtro de itens novos". Não reabrir.
- **Tabela × gaveta** (a tabela dizia zerado com mercadoria a liberar; a gaveta, buscada depois, já liberado). A tabela é a foto
  da carga e o `_CACHE` segurava o dado até 30 min depois do refresh. Agora o
  `pbi.get_dataset_refresh` **limpa o cache quando o refresh muda**; a tela pergunta a hora do BI a
  cada 5 min (`/estoque/api/bi-refresh`) e oferece "⟳ BI atualizou — recarregar"; e a gaveta
  atualiza a linha do item (`sincronizaLinha`). Gate: `tests/test_parado_ultima_venda.py`.

**Horário da foto: 18h-22h, minuto 40** (era 6h-12h até 08/2026). A mudança veio de **medição**,
não de preferência: o dataset Estoque atualiza **7x por dia** — 06:26 · 08:28 · 10:24 · 12:25 ·
14:24 · 16:23 · **17:44** (BRT, apurado no *refresh history* da API). Fotografando de manhã, a 1ª
passagem pegava o refresh das **06:26**, que é a posição **antes de qualquer movimento do dia** —
ou seja, o fechamento de ontem carimbado com a data de hoje. Às 18h40 a foto sai depois do
**último** refresh e passa a valer o fechamento **real** do dia.
- ⚠️ **Continua sendo JANELA (5 passagens), não disparo único.** Perder um dia é irrecuperável, então
  um deploy às 18h40 não pode custar a foto. Teto em 22h para nunca cruzar a meia-noite e gravar a
  posição de um dia na data do outro.
- ⚠️ **Muda o significado da série uma vez**: cada ponto passa de "início do dia" para "fim do dia",
  um deslocamento de ~1 dia de movimento. Feito em 20/08/2026, com **2 fotos** no banco — foi o
  momento mais barato possível para fazer isso, e depois de 90 dias de série teria custado um degrau.

**Ocupação do depósito na série** (08/2026, pedido do diretor: *"será que dá para colocar o gráfico
de ocupação ali também? Só o percentual de ocupação"*). KPI + gráfico próprio na Evolução.
- **Tabela nova `estoque_foto_estado`** (`data × unidade → payload JSONB`). ⚠️ **NÃO foi para a
  `estoque_foto_dia`**, que tem exatamente a mesma forma e está ao lado: aquela é o **rollup**, isto
  é, *cache* de `historico.agregar`, descartável e reconstruível por `rebuild_rollup`. A ocupação é
  dado **primário e irrecuperável** — a posição do WMS de ontem não existe em lugar nenhum do
  Winthor. Misturar as duas faria um `rebuild_rollup` de rotina **apagar histórico que não se
  refaz**, sem erro nenhum.
- **`payload` é JSONB e não colunas** de propósito: a lista de métricas de estado vai crescer, e com
  colunas cada uma seria uma migration. O UPSERT faz **merge** (`payload || EXCLUDED.payload`), então
  métrica nova não apaga as que já foram medidas naquele dia.
- **Só os escalares** (`posicoes`/`ocupadas`/`livres`/`bloqueados`/`pct` + picking×pulmão). Rua e
  vaga vazia são retrato de **endereço**; a série responde "o depósito está enchendo?".
- ⚠️ **Try próprio, depois do `gravar`**: a ocupação vem de outra fonte (PCENDERECO). WMS fora do ar
  não pode custar a foto do estoque, que é o dado principal.
- ⚠️ **Com recorte ativo ela NÃO viaja** (`historico._com_estado`). O grão é **posição do WMS**, que
  não se decompõe por comprador, fornecedor, curva ou XYZ — servir o número do depósito inteiro ao
  lado de um gráfico filtrado pela curva A é a falha clássica do módulo. O KPI mostra `—` e diz por quê.
- ⚠️ **Sem cor** (`_EVO_DIRECAO["ocupacao_pct"] = None`), mesma regra do valor de estoque: subir pode
  ser depósito enchendo (ruim) ou giro entrando (bom). Quem dá o sentido é a linha ao lado do valor
  e da ruptura. E o **eixo não começa em zero** — ocupação vive numa faixa estreita (hoje 84,0%) e
  forçar o zero achataria a linha; é o oposto do gráfico de valor, onde truncar exageraria.
- **Medido hoje:** Atacado **84,0%** (4.446 de 5.290 posições). ⚠️ As unidades `am`/`ac`/`jid` não
  têm endereçamento no WMS (0 posições) e saem com `—` — degradação correta, não defeito.
- **Coluna "Vencido R$" na tabela — lida do LIVRO, NÃO fotografada** (08/2026). O diretor listou
  "ocupação e vencido" como o que vale salvar, corrigindo "validade" por "vencido". ⚠️ **Seguir a
  correção ao pé da letra tiraria a única das duas que precisa ser salva.** Baixa por validade
  (conta 200042) é lançamento **datado**: fica no livro e já existe mês a mês desde sempre —
  fotografá-la criaria uma 2ª cópia do que a contabilidade tem, e no dia em que divergissem a
  errada seria a nossa. A **validade** (quanto está *a vencer*) é saldo de lote, sobrescrito, e
  ninguém consegue dizer depois quanto vencia numa data passada. Então: validade fotografada,
  vencido lido na hora. A coluna nasce com **anos** de histórico em vez dos dias de foto.
- ⚠️ **`vencido_dia` = 0,0 é MEDIÇÃO, `—` é "não medido".** Dia sem baixa perdeu zero, e isso é
  informação; as colunas de ESTADO usam `—` quando a foto daquele dia não saiu. Confundir os dois
  faria "não perdemos nada" parecer buraco de medição.
- ⚠️ **O vencido honra comprador e fornecedor, mas NÃO curva/XYZ**: essas viriam do cadastro de
  HOJE e reclassificariam baixas antigas com a régua de agora — o oposto do que a foto faz ao
  gravar a curva no dia. Com um desses ativo a coluna sai **ausente**, nunca com o número cheio.
  Gates: `test_vencido_NAO_entra_na_foto_porque_e_evento_datado`, `test_dia_sem_baixa_recebe_ZERO_e_nao_None`.
- **O merge vive em `serie()`, não em `agregar()`**: o `agregar` é PURO (recebe linhas, não toca
  banco), e é essa pureza que permite recalcular o passado. Fazê-lo ler outra tabela mataria isso.

**Consumo de PRODUÇÃO (rotina 1122) — demanda que não passa por venda** (08/2026). Investigando por
que a filial 9 (JID, a indústria) aparecia vazia no painel, descobriu-se que a rotina **1122 (Montar
Produtos)** dá baixa no componente gravando em `PCMOV` com `NUMNOTA = 0` — movimento interno. O
Winthor atualiza o `DTULTSAIDA` do item mas **não soma em `QTVENDMES1..3`**, que é de onde o módulo
tira o giro. O item consome e o painel enxerga giro zero.

Publicada a tabela **`CONSUMO_PRODUCAO`** no dataset (mesmo caminho do `TRIB_ENTRADA`): `SP` = saída
de produção (consumo do componente) · `EP` = entrada (o produto montado), por produto × mês × filial.
Validada contra o rodapé do relatório da 1122: **20 + 60 + 3 + 40 = 123**, exato, com o número de
lançamentos batendo com o número de documentos.

Isso destravou **duas** coisas:

- 🩹 **Correção do Atacado.** 50 produtos de revenda das filiais 3+5 têm consumo além da venda — o
  giro deles estava subestimado e a **cobertura inflada ~3x** (o 67146 dizia 128 dias e eram 49; o
  67569 dizia 37 e eram 18). O consumo **SOMA** à venda (`core._giro_mensal`). Efeito medido: 35
  itens mudaram, 20 ganharam sugestão maior, +R$ 10.710 no valor sugerido (0,56%), e dois itens
  saíram de "sem giro" (cobertura 9999 → 100 e 300 dias).
- 🆕 **Indústria (filial 9).** A matéria-prima não vende, se transforma: aqui o consumo **SUBSTITUI**
  a venda como fonte de giro (`giro_industria_map`). A unidade JID saiu de **R$ 0,00 / 29 SKUs** para
  **R$ 341.815 / 67 SKUs**, com cobertura real e sugestão de compra funcionando.

- ⚠️ **As janelas TÊM de estar alinhadas.** O consumo que soma à venda usa os **mesmos 3 meses
  fechados** do `QTVENDMES1/2/3` (`core._meses_anteriores(hoje, 3)`). A 1ª medição deu 38,7% de
  consumo sobre venda porque a janela pegava agosto parcial contra 3 meses de venda — alinhada, o
  número é outro. Somar 4 meses de consumo com 3 de venda infla o giro **sem erro nenhum**.
- ⚠️ **A indústria usa 12 meses, não 3.** Quatro itens não consumiram nos últimos 3 meses mas
  consumiram 2.465, 2.600, 2.273 e 1.878 kg no ano — com média de 3 meses teriam giro ZERO e o
  painel os chamaria de estoque morto. E o erro vai para os dois lados: o 58562 projeta 1.749 kg/ano
  em janela de 3 contra 8.280 reais (−79%); o 58565 projeta 30.168 contra 25.663 (+18%). Só 30 dos
  43 itens consumiram nos últimos 12 meses e 7 consumiram em 2 meses ou menos — demanda errática.
- ⚠️ **O universo da indústria é o CONSUMO, não o `REVENDA='N'`.** Admitir todo `REVENDA='N'` traria
  **+1.612 itens e +R$ 5,9 mi** ao Atacado (capital parado 5,9x, sem-giro 45x). Admitir só quem
  consome traz **43 itens, todos da filial 9**, e o Atacado ganha **R$ 423** — 0,007%. É a diferença
  entre uma feature e uma regressão.
- ⚠️ **`FILIAIS_INDUSTRIA` é env EXPLÍCITA (default `9`), não derivada do dado.** A filial 3 (Matriz)
  também tem movimento de produção — 42.747 lançamentos `SP` no Oracle. Derivar "quem tem SP é
  indústria" arrastaria os itens dela para o Atacado sem ninguém decidir.
- ⚠️ **Nada de clamp na cobertura.** As tintas consomem 0,1–3,7 kg/ano e têm cobertura de 31 mil a
  612 mil dias — é verdade, não defeito, e o módulo já tem a categoria "excesso". Um teto em 9999
  colidiria com o 9999 que significa "sem giro", e **já existem 5 itens acima de 9999 hoje** (max
  28.290) que passariam a mentir.
- **Degradação:** sem a tabela publicada (ou em modo BD), `consumo_map`/`giro_industria_map` saem
  vazios e o giro volta a ser só venda — **idêntico ao de antes**. Gate: `tests/test_consumo_producao.py`.
- **Validação:** fingerprint das 5 unidades × todos os resumos × 9.432 produtos, antes e depois.
  Provado reprodutível (duas rodadas sem mudança = 0 diferenças). Resultado: AM/AC byte a byte
  iguais, Atacado só nos 35 itens com consumo (**nenhum mudou sem ter**), e valor de estoque,
  capital parado, venda, lucro e universo intactos nas cinco.

🩹 **Filtro de Departamento não funcionava na tela** (08/2026, achado pelo diretor no 1º clique).
`PCPRODUT[CODEPTO]` vem do Power BI como **float**, e os dois lados formatavam diferente:

```
Python  str(7.0)     ->  "7.0"    (virava o value da <option>)
JS      String(7.0)  ->  "7"      (era o que o filtered() comparava)
```

O JavaScript derruba o `.0` de um inteiro, o Python mantém — `"7" !== "7.0"` e **nenhum produto
casava**. Selecionar qualquer departamento esvaziava a lista **nas 22 abas**, enquanto o Excel saía
com os 152 itens (o `_aplicar_filtros_cliente` comparava com a régua do Python e acertava). Tela
vazia ao lado de export cheio. Fonte única: **`core.cod_str`**, usada nas DUAS pontas — normalizar só
um lado troca o lado que quebra.
- Consertou junto a **ordenação** (`sorted()` de string punha o depto `2` depois do `18`) e o
  **nome** do departamento, que agora vem do dataset RCA (`FATURAMENTO_DEVOLUCAO`), a mesma fonte
  que o Comercial já usa — reusar evita duas listas de departamento divergindo.
- ⚠️ O `CODEPTO` vem **int no RCA** e **float no Estoque**; os dois lados passam pelo `cod_str`,
  senão a chave seria `"7"` de um lado e `"7.0"` do outro e o join não casaria.

🩹 **Orçamento: o filtro de FORNECEDOR não recortava os pedidos em aberto** (08/2026, achado pelo
diretor: *"quando uso o filtro de fornecedor, não está filtrando os pedidos abaixo; apenas quando
filtro produto"*). O recorte por produto existia (`?busca=`, 08/2026) e o de fornecedor **nunca foi
ligado** — o `fornec` não saía da querystring do front. A tela mostrava GALVANOTEK no filtro e a
lista trazia MINAS MAIS, EMVAC e BOMBRIL.
- `core.recorta_abertos_por_fornecedor`, e a reagregação dos cards extraída para
  **`_reagrega_abertos`**, usada pelos DOIS recortes. Duplicá-la era garantir que um dos dois
  esquecesse um campo na próxima métrica — e o sintoma seria "15 entregas atrasadas" ao lado de uma
  tabela com um pedido, o defeito de dois universos que a aba Verbas teve duas vezes.
- ⚠️ O recorte de fornecedor fica **FORA do `try` do peso/cubagem**: ele não depende daquele bloco,
  e uma falha lá não pode devolver a lista inteira para quem filtrou um fornecedor.
- ⚠️ O `fornec` entra na **chave de cache do front** junto com a busca — sem isso o 1º fornecedor
  consultado seria servido aos demais (mesmo defeito da aba Verbas).
- Os **KPIs de orçamento ficam intactos**, mesma política do recorte por produto: a meta é 65% da
  venda do COMPRADOR no mês, não tem quebra por fornecedor. Medido: 65 → 5 abertos no fornecedor
  113, zero pedidos de outro fornecedor, resumo batendo com a lista.
  Gates: `tests/test_orcamento_filtro_produto.py`.

**Watchlist "Em desaceleração" — o aviso ANTES do capital parado** (08/2026). Card no Cockpit
(drill para Análise → Produtos), painel dos maiores ofensores, e métrica na série da Evolução.
Nasceu de um pedido para **derrubar o piso do capital parado de 60 para 20 dias** — e a medição
é que mostrou por que isso seria caro:

| | SKUs | valor | % do estoque |
|---|---:|---:|---:|
| capital parado hoje (60+ dias) | 420 | R$ 179.395 | 2,9% |
| se o piso caísse para 20 dias | 833 | R$ 365.920 | 6,0% |

- ⚠️ **A faixa 20-59 dias é 100% curva C.** Não é aproximação: o item de **curva A** que está há
  mais tempo sem vender está há **14 dias**, e o de **curva B**, há **16** — nenhum dos dois
  alcança 20. E **392 dos 413** itens da faixa **têm giro**: eles vendem, só não venderam nas
  últimas semanas. Baixar o piso **dobraria o KPI** com rotação normal de curva C, num placar cuja
  função é apontar dead stock. Item que não vende há 3 semanas num distribuidor é o ciclo dele.
- **A saída foi uma lista à parte, não uma régua nova.** Três condições
  (`core.em_desaceleracao`): parou de vender há **20-59 dias** · cobertura **> 90 dias** ·
  valor **≥ R$ 200**. Hoje: **146 SKUs / R$ 128.368**, também 100% curva C.
- ⚠️ **É DISJUNTA do capital parado por construção**, não por coincidência de parâmetro: a 1ª
  linha de `em_desaceleracao` é `if eh_parado(p): return False`. Sem ela, subir `desacel_ate`
  acima de 60 faria os dois cards contarem o mesmo item, e "parado + desacelerando" poderia
  passar do valor de estoque. Gate: `test_disjuncao_resiste_a_parametro_que_invade_a_faixa_do_parado`.
- ⚠️ **90 dias de cobertura é PISO, não preferência.** A cobertura **mediana** de um item de curva
  C **que está vendendo normal** é de **84 dias** nesta base (p25 40 · p75 195 · p90 463) — ter 3
  meses de estoque é o comportamento normal do item C. Em 90 o filtro ainda separa (deixa passar
  61% da janela); em 45 deixaria passar 82% e a condição viraria enfeite. **Descer daqui exige
  refazer a medição**, não é ajuste de gosto. O corte foi negociado de 120 → 90 com o diretor: a
  diferença são 27 SKUs e R$ 11.119 (+9% do valor), e "3 meses" é regra que a pessoa lembra.
- ⚠️ **O piso de R$ 200 é PISO DE VALOR, e não um "top 50"** — a alternativa que estava na mesa.
  Lista de tamanho fixo **nunca melhora**: mostraria 50 itens hoje e 50 depois do problema
  resolvido pela metade. Como a métrica entra na Evolução, que existe para provar gestão, número
  constante por construção é pior que não ter métrica. O piso corta 41% das linhas levando só
  6,8% do dinheiro. Gate: `test_a_lista_ENCOLHE_quando_o_problema_diminui`.
- **Na Evolução ela nasce com o histórico inteiro**, não com um ponto: a régua sai de `dias sem
  venda` + `cobertura_dias` + `valor`, os três já gravados na foto desde o 1º dia. É o segundo
  pagamento da decisão de guardar o **ingrediente** em vez do resultado. No gráfico ela é a linha
  **tracejada no mesmo eixo do parado** (grandezas parecidas: R$ 128k × R$ 179k) — eixo próprio a
  faria parecer maior que o parado, e a leitura da aba é qual dos dois alimenta o outro.
  `_ROLLUP_VERSAO` subiu para **3**.
- ⚠️ **Item com giro 0 e venda recente ENTRA** de propósito: `_giro_mensal` arredonda para inteiro,
  então quem vendeu 1 unidade em 3 meses tem giro 0 e cobertura 9999. Item que vendeu há 30 dias e
  cuja média trimestral zerou é exatamente o alvo. São 14 itens; eles também aparecem no "sem giro"
  do Cockpit, e essa sobreposição entre LENTES é aceita — a proibida é com o capital parado.
- **4 parâmetros** em ⚙ Parâmetros (`desacel_de`/`_ate`/`_cob`/`_valor_min`), com clamp em
  `merge_params` — nenhum valor de entrada erra alto, todos apenas esvaziariam o card, e card
  vazio se lê como "não há problema". Eles viajam no `serverQS()` **e** no `exportQS()`: o card sai
  do backend e o filtro do export é refeito lá com os mesmos params, senão mexer no painel moveria
  a tela e não moveria o Excel.
- 🩹 **De quebra, o campo que provavelmente originou o pedido:** ⚙ Parâmetros tinha
  **"Parado: dias parados (≥)" = 60**, que parece o botão da régua mas é só **filtro de listagem**
  da aba Estoque parado (`core.py`, "não desloca faixa"). Quem o mudasse para 20 não veria nada
  acontecer. Relabelado para **"Parado: mín. dias p/ listar"** com o escopo no `title`.
- Gate: `tests/test_desaceleracao.py` (25 testes). ⚠️ O 1º deles trava que **o capital parado não
  se mexe** — se ele cair, a decisão inteira foi revertida sem querer.

**Meta de ruptura — uma meta por curva** (07/2026). Era A (2%) × B+C (5%); virou **A / B / C**
(2% / 5% / 10%), editáveis em ⚙ Parâmetros. ⚠️ Separar **afrouxa o placar sem ninguém mexer na
operação**: os itens C que estouravam o teto do bloco passam a ter orçamento próprio. Comparar
antes×depois uma vez, senão parece ganho operacional.

**Meta de ruptura — média do PERÍODO** (24/11/2026, João Victor: *"a meta do comprador é em cima
da compra, não em cima da meta real … trazer o registro diário da ruptura e colocar a média do
período no card"*). O placar mostrava só o retrato de agora; agora cada card e cada célula
comprador × curva mostram a **média do mês** (seletor: mês atual | mês fechado anterior) em
destaque e o **agora** embaixo. **É a média que decide dentro/acima da meta.**
- Conta: `historico.agregar_meta` sobre a `estoque_foto_item` (`/estoque/api/meta-ruptura/media`,
  aberta a quem tem a área Compras, cache 10 min). **Média simples dos % diários** (cada dia
  fotografado pesa igual); dia sem foto não entra. Comprador = o **da foto daquele dia**.
- Saiu **com histórico retroativo**: curva, comprador, `qtd_ja_pedida` e `qt_transicao` já
  estavam no grão do item desde o 1º dia. A pré-entrada dos dias antes de 10/11/2026 foi gravada
  com a regra antiga (sem o piso de metade da entrada) — outubro sai um pouco mais baixo.
- **Registro diário** na Foto dia a dia: colunas **S/ ped. A/B/C** (`ruptura_curva[c].sem_prov` /
  `pct_sem_prov`, mesmo denominador da ruptura real) + Excel. `_ROLLUP_VERSAO` → **7** (subchave
  nova dentro de chave existente: a checagem por chaves não pega).
- Regra única do lado da foto: `historico._sem_prov_cru` (chama `core._sem_providencia`). É a
  **4ª** leitura do conceito, ao lado de `ruptura_por_comprador`, `agrupa()` e `metaAgrega()` —
  mexeu numa, mexa em todas. Gate `test_media_e_foto_contam_igual`.
- Comprador **sem nenhuma média** no período sai **"Sem foto no período"** (neutro) e fica fora do
  "N de M" — verde ali aprovaria quem ninguém mediu. Sem foto nenhuma no período, o placar volta
  a julgar pelo número de agora e diz isso na tela.
- ⚠️ **A Nota do comprador (aba Performance) NÃO mudou**: o indicador Ruptura segue na ruptura
  REAL (decisão do diretor 08/2026). O pedido foi só o placar. Gate: `tests/test_meta_ruptura_media.py`.

**Aba Performance — a Metodologia de Performance do diretor** (09/2026, documento
`METODOLOGIA PERFORMANCE.docx` de 30/08). Nota de 0 a 10 por comprador a partir de **5 indicadores
com pesos fixos** — Ruptura 25% · Cobertura A+B 20% · Margem×Meta 20% · Estoque Parado 20% ·
Compras×Meta 15% — com ranking, prioridade automática e evolução histórica. Escalas e pesos em
**`estoque/nota.py`** (módulo PURO, como `rfm.py`/`cobertura.py`); o endpoint só monta os
indicadores a partir do que o módulo já calcula: **nenhuma query nova**.

- **A nota NUNCA é gravada** — é recalculada do ingrediente, como toda a aba Evolução. O documento
  pede o contrário (item 7: "salvar a nota por data/período"), e o contrário é que está certo aqui:
  gravar congelaria a régua do dia, e numa tela que avalia PESSOAS um degrau de definição é lido
  como mudança de desempenho. A prova saiu de graça: quando a régua oficial mudou em 01/09, a série
  de 46 dias se refez inteira sem buraco (limiar 45 → 59,0%; limiar 25 → 75,9% no mesmo comprador).
- ⚠️ **A meta de margem é a ÚNICA peça que não se recalcula** — é decisão, não medição. Vive em
  `estoque_meta_margem` **por comprador × COMPETÊNCIA** (espelha `multpel_metas`), e a competência
  não é detalhe: com um valor único, subir a meta de alguém em novembro **derrubaria a nota de
  setembro** e ninguém saberia dizer se ele piorou ou se a régua mudou. Mesmo princípio do
  `meta_ant` do Orçamento. Cadastro em **Admin → Metas de margem**, com auditoria em `multpel_log`.
- ⚠️ **A meta é do COMPRADOR, não do usuário.** Foi a proposta inicial pendurá-la na coluna do
  usuário (ao lado de "Comprador vinculado") e ela quebra em quatro pontos: comprador sem login
  fica sem meta (um dos códigos é conta de consumo, não pessoa; outro só aparece na janela de 90d),
  dois usuários no mesmo comprador dão duas metas, e apagar o usuário apagaria a nota histórica
  dele em silêncio. A lista do Admin sai do `/api/_internal/compradores-map`, então ninguém fica
  inalcançável.
- **Indicador faltando não impede a nota: ela sai PARCIAL e RENORMALIZADA** (decisão do usuário,
  08/09/2026 — *"traz a nota mesmo sem a margem; quando inserir, recalcula"*). A 1ª versão recusava
  emitir nota incompleta; a decisão reverteu isso, e a implementação divide pelo **peso
  efetivamente medido**.
  - ⚠️ **A renormalização é o que torna a decisão utilizável.** Sem dividir, quem não tem meta
    perderia 20 p.p. de peso e teria teto de 8,0 — ficaria atrás por um cadastro, não pelo
    trabalho. Com a divisão a nota fica na escala 0-10: medido em 08/09, o maior comprador sai **7,94** sobre
    80% do peso e vai para **8,15** quando a meta entra.
  - ⚠️ **O que a renormalização NÃO resolve, e a tela declara:** a nota MUDA no dia em que a meta
    é cadastrada, para cima ou para baixo, e a variação é indistinguível de desempenho para quem
    olha. Por isso `parcial` viaja na resposta e cada linha parcial leva o selo com o peso medido
    e o indicador que falta. **Nota parcial sem o selo é o defeito**, não a nota parcial.
  - ⚠️ Um ranking que mistura completa e parcial compara réguas diferentes. É aceito enquanto
    declarado: um comprador de 1 SKU entra hoje com **60%** do peso (sem meta *nem* item A+B) ao lado de
    quem tem 80%. Sem indicador NENHUM medido não há o que renormalizar e a nota sai `None`.
- 🩹 **O 48,6% de "estoque parado" do documento não era estoque parado.** Nenhuma régua do módulo o
  reproduzia (o máximo é 36,7%), e a resposta veio do diretor: era **"cobertura de estoque acima de
  90 dias"**, que o Painel gerencial classifica como parado — medido em **48,8%** para o mesmo
  comprador em 07/09. Ele corrigiu para *"a aba parado msm, sem contar os produtos até 20 dias /
  novos"*. ⚠️ **A troca de régua vale 3 pontos** no maior comprador (nota 3 → 6) sem ninguém mexer na
  operação — comparar antes×depois uma vez, senão parece ganho de gestão.
- ⚠️ **O parado é CONTAGEM DE SKUs, não valor**, e é isso que faz o indicador existir. Também
  **não pode ser A+B**: a curva A+B tem **zero** itens parados hoje, então o indicador seria
  constante zero para sempre.
- 🩹 **Por que não é por VALOR** (08/09/2026, pergunta do diretor: *"aqui não deveria ser por
  valor? quantidade de itens não é o mais importante e sim o valor que está parado"*). Ele está
  certo sobre o que importa em gestão, e a **ordem entre os compradores é a mesma nas duas
  réguas** — não é que o valor esteja errado. O que o impede de pontuar, medido nas 47 fotos:
  - **a escala do documento não serve**: por valor ninguém passa de 8,5% (contra faixas que só
    começam a punir em 20%), então os três tirariam **10** e 20% do peso viraria constante;
  - **a amplitude é 7x menor** — 3,0 p.p. entre o melhor e o pior por valor, contra 21,5 por SKU.
    Qualquer escala por valor teria faixas estreitas;
  - **e o valor está concentrado**: um comprador tem **35 itens parados com UM valendo 42%** do
    valor (top 3 = 58,9%, top 10 = 80,3%). Por valor, a nota dele mediria aquele item, não a
    gestão — e de fato o número dele andou de **5,5% para 8,6%** entre duas medições do mesmo dia,
    passando de "o melhor" para "empatado com o pior". Por SKU os 35 itens pesam igual.
  **A saída:** o R$ parado viaja para a TELA, ao lado do %, e não entra no cálculo
  (`parado_valor`/`parado_pct_valor`). Ele passa a ver o número que quer sem a nota ficar refém de
  um item. Se um dia o valor tiver de pontuar, a versão honesta é dividir o peso (10% SKU + 10%
  valor, com escala própria para cada) — não reaproveitar as faixas do documento.
  Gate: `test_o_valor_parado_viaja_mas_NAO_pontua`.
- ⚠️ **`n_parado_aba` é a TERCEIRA lente sobre o mesmo item no `agregar`**, ao lado do
  `valor_parado` (régua do Cockpit, 60+, em R$) e do `valor_desacel` (watchlist). Ela é bloco
  INDEPENDENTE, fora da cadeia `if/elif` das outras duas — nasceu no meio dela e o `elif` da
  watchlist passou a pendurar-se no `if` novo, zerando a desaceleração sem erro nenhum (pego pelo
  `test_a_serie_recalcula_o_passado_com_o_parametro_novo`). `_ROLLUP_VERSAO` → **6**.
- 🩹 **A escala de Compras virou ASSIMÉTRICA — o estouro dói ~1,4x mais que a falta** (09/2026,
  pedido do João Victor: *"punir mais o estouro que a falta de compra"*). `NOTA_VERSAO` → **3**.
  - **A escala simétrica estava mal calibrada e ninguém tinha medido.** Em 60 comprador-meses
    (jan/2025–ago/2026), **53% caíam no piso (nota 4)** — 15% do peso da nota era quase constante,
    o mesmo defeito que fez o "parado por valor" ser recusado. A distribuição real de atingimento
    é p25 **69%** · mediana **89%** · p75 **111%**, larga demais para bandas de ±5 p.p.
  - **A assimetria vem da FASE, não do gosto.** Perguntado se o 65% do Orçamento é meta de
    reposição ou de enxugamento, o diretor respondeu *"nesse momento é calibrar o estoque"*. Sob
    calibração a meta é **teto, não alvo**: ficar abaixo não desfaz a política, estourar desfaz.
    ⚠️ Se a empresa voltar a repor, isto tem de voltar a ser simétrico.
  - ⚠️ **Por que ~1,4x e não 2x** (a leitura literal de "punir mais"): a reposição pura medida em
    abr–ago/2026 é **80,6% da venda** contra uma meta de 65%, então o comprador só passa a
    **crescer** estoque a partir de **80,6 ÷ 65 = 124%** da meta. Abaixo disso, mesmo estourando,
    ele ainda desestoca — punir 122% como sobrecompra grave puniria quem comprou menos do que
    vendeu. A banda que contém 124% já custa 4 pontos; o castigo pesado começa depois dela.
    **Se o 65% mudar, o 124% muda junto** — remedir antes de mexer nas faixas.
  - ⚠️ **Nenhum degrau passa de 2 pontos, e isso é requisito.** O denominador é a venda dos
    últimos 30 dias, que se mexe sozinha **7,3% ao mês** na mediana (medido em 6 fechamentos; o
    comprador 47 viu a meta cair **19,1%** de jul para ago). Com penhasco, a nota de uma pessoa
    vira por causa da venda dos outros.
  - ❌ **O que foi recusado, e por quê.** A 1ª versão do pedido era `<90 → 5 · 90-100 → 10 ·
    100-105 → 9 · 105-110 → 7 · >110 → 0`, medindo o **mês corrente** em vez do fechado. Caiu na
    medição, não na opinião: (a) fazia **0% valer 5 e 111% valer 0** — quem não comprou nada
    ganhava de quem estourou 1 p.p.; (b) tinha um degrau de **7 pontos em 0,1 p.p.**; (c) produzia
    **3 notas distintas em 60 casos**, com 53% empatados em 5; (d) no mês corrente a nota
    **oscila de 0 a 10 dentro do mesmo mês** (um comprador trocaria de nota 11 vezes em 31 dias) e
    o dia 9 acerta a nota do fechamento em só **53%** dos casos — o mês só vira sinal no **dia 28**,
    quando faltam dois para fechar.
  - ❌ **E o 65% NÃO subiu para 80%.** A hipótese era *"a meta deveria ser 80% para a ruptura ser
    zero"*. Reposição e ruptura são perguntas diferentes — uma é *quanto* em R$, a outra é *quais
    itens* — e o teste direto inverte a hipótese: quem mais compra não tem menos ruptura
    (Ronilson atinge 96% e ruptura 13,0%; João atinge 86% e ruptura **7,1%**, a menor). Os dois
    convivem na mesma pessoa: o João tem 7,1% de ruptura **e** R$ 164 mil parados há 60+ dias — o
    dinheiro já está no armazém, nos itens errados. Tamanho: destravar TODA a ruptura custa
    **R$ 292 mil uma vez**; subir a meta para 80% liberaria **R$ 989 mil por mês**.
    Gates: `tests/test_nota_escalas.py`.
- **Compras segue TODAS as curvas** (o documento diz "A+B") e a tela declara. Restringir criaria um
  segundo "comprado no mês" divergente da aba Orçamento — o defeito de dois universos que a aba
  Verbas já teve duas vezes — e tiraria da nota justamente o comportamento que o indicador de
  parado pune, já que **100% do estoque parado é curva C**.
- 🩹 **A nota tem JANELAS PRÓPRIAS, imunes ao seletor "Venda" do topo** (08/09/2026). Duas coisas
  faziam a nota de uma pessoa mudar por causa de um filtro que qualquer um deixa ligado na tela —
  medido no BI real, o mesmo comprador no mesmo dia:
  - a **margem realizada** seguia o seletor (mês 17,1% · 30d 16,5% · 90d 16,3% · 12m 15,9%); com
    meta de 17% isso é **nota 9 no "mês" e 7 no "12m"**. E somava períodos diferentes: a meta de
    margem é MENSAL. Agora usa `PERIODO_MARGEM_NOTA = "mes"`, a mesma competência da meta;
  - a **curva ABC** é o Pareto da venda do período, então o seletor mudava QUAIS itens são A+B e
    com eles a Cobertura (65,0% / 59,2% / 54,6% → **notas 9, 7 e 6**). Agora a nota monta os
    produtos com `historico.PERIODO_CURVA` (90d) — a **mesma janela da foto diária**, o que de
    quebra alinha a MATRIZ com o GRÁFICO do drill: antes as duas metades da tela respondiam com
    curvas diferentes. ⚠️ O override é **só da nota** (`_build_produtos(venda_periodo=…)`); as
    demais abas seguem respeitando o seletor.
  Verificado: a nota final é idêntica nos cinco valores do seletor. Gates:
  `test_a_margem_da_nota_NAO_segue_o_seletor_de_venda_do_topo` e
  `test_a_curva_ABC_da_nota_tem_janela_FIXA_e_nao_a_do_seletor`.
- **O mês EM CURSO aparece ao lado do de Compras, como informação, e não entra na nota.** O
  diretor perguntou por que a nota olha o mês anterior — *"no mês atual quem está melhor sou eu"*.
  A medição respondeu: no dia 8 de 30 o mês corrente **não tem sinal**. Cru dá 44,5% / 35,2% /
  2,0% e pró-rata dá 166,7% / 132,1% / 7,5% — **nota 4 para os três nos dois casos** (no pró-rata,
  dois por sobrecompra). Compra é aos trancos, então dividir pelos dias decorridos amplifica o
  ruído em vez de corrigi-lo. Decisão dele depois de ver os números: *"blz, vamos fazer assim e
  avaliar"*. Gate: `test_o_mes_em_curso_viaja_como_INFORMACAO_e_nao_entra_na_nota`.
- 🩹 **A meta de margem é lida na competência de HOJE, não na do mês fechado** (08/09/2026,
  reportado pelo diretor: *"atualizei a meta, mas não veio para cá ainda, tem 1h já"* — e não
  viria nunca). A 1ª versão lia a do mês fechado, errado duas vezes: **descasava** a margem
  realizada (que vem do seletor "Venda", default mês corrente) da meta do mês anterior; e o painel
  do Admin grava na competência **corrente**, então a meta caía em `2026-09` e a nota procurava em
  `2026-08` — com a busca `(ano*100+mes) <= competência`, ela simplesmente não existia para a nota.
  Nenhum erro, só `— —` na coluna, para sempre. ⚠️ **São DUAS competências de propósito** e a tela
  declara as duas: meta+realizado andam no mês corrente, compras apura o fechado.
  Gate: `test_a_meta_de_margem_e_lida_na_competencia_de_HOJE_e_nao_no_mes_fechado`.
- ⚠️ **O `S.nota` fica em cache no front até a querystring mudar.** A meta é editada em OUTRA tela
  (o Admin), então cadastrar e voltar para a aba servia o payload velho — sem erro, só o número de
  antes. O aviso de meta pendente traz um **"recarregue aqui"** que zera o cache sem F5.
- ⚠️ **Compras mede o mês FECHADO, nunca o corrente.** No dia 7, o mês em curso dava 42,6% da meta
  no maior comprador: nota 4 por "subcompra" com 23 dias de mês pela frente. Agosto fechado dá 128,1%.
- 🩹 **E a meta desse mês fechado é ancorada no FECHAMENTO dele, não em `hoje`** (`_fim_do_mes`).
  A meta do Orçamento é 65% da venda líquida dos **últimos 30 dias**, e `_venda_comprador_30d`
  mede essa janela a partir do `hoje` que recebe — então, com o relógio, o realizado de AGOSTO
  passava a ser comparado com uma meta de setembro que anda todo dia. Flagrado ao virar
  **07 → 08/09/2026**: duas notas de Compras subiram de 9 para 10 da noite para o dia, sem
  ninguém comprar nada (128,1% → 124,3% num comprador; 93,2% → 91,7% noutro). Numa avaliação de pessoa a
  nota de um mês fechado tem de ser a mesma em qualquer dia em que se olhe para ela. Mesmo
  princípio do `meta_ant` do Orçamento. Gate: `test_a_meta_do_mes_fechado_e_ancorada_no_FECHAMENTO`.
- ⚠️ **A ruptura é a REAL** (item zerado com giro, tenha ou não pedido), não a da Meta de ruptura —
  7,1% contra 4,2% para o mesmo comprador, nota 9 contra 10.
- ⚠️ **O join do Orçamento volta por NOME**: o `por_comprador` do `core` não carrega o
  `codcomprador`. Nome que não casa deixa o indicador em `None` (o comprador vira "meta pendente")
  em vez de receber, calado, o orçamento de outra pessoa. Renomear alguém no `PCEMPR` quebra o join.
- ⚠️ **Rótulo `Performance`, chave interna `nota`.** `data-view="nota"`, `#v-nota`, `NAV`,
  `estoque/nota.py` e `/api/nota` seguem com o nome antigo de propósito: renomear a chave
  quebraria a aba salva no `localStorage` de quem já usou (`savePrefs` guarda o `view`).
- **Visível a todo mundo com a área `compras`** — como a aba Desempenho comercial já é. ⚠️ **NÃO
  copiar o gate ADM-only da Evolução**, que fica no endpoint vizinho: o sintoma seria a aba não
  abrir para os compradores, sem mensagem. Gate: `tests/test_nota_acesso.py`.
- **A prioridade (item 8) é um `min()`, não a IA** — o Agente é módulo opcional e está desligado na
  Multpel; prioridade que só existe com IA ligada não é prioridade.
- O painel **Admin → Metas de margem** nasce **recolhido** (o Admin é sobre usuários; cadastrar
  meta é episódico), mas o cabeçalho fechado mostra *"N de M sem meta"* — recolhido não pode virar
  escondido. ⚠️ O carregamento **não** é gateado pelo estado recolhido: o resumo do cabeçalho e a
  linha somente-leitura do cadastro de usuário leem o mesmo `_metasVigentes`.
- 🚧 **Fora do catálogo de export e de e-mail** por ora, como a Evolução (`relatorios.py` só admite
  tela em formato de tabela). A faixa de cor da nota (≥8 verde · 6–7,9 amarelo · <6 vermelho) não
  está no documento — é nossa, e vive em `nota.py` para ser calibrada.
- 🚧 **Sem seletor de competência por ora, e isso é decisão medida.** Os 5 indicadores SÃO
  reconstruíveis por mês (os 3 de estoque saem da foto; margem e compras são evento datado), mas
  a foto em produção começa em **~19/08/2026**: competência anterior a setembro sairia com meia
  medição, e — com a renormalização acima — apareceria na mesma escala 0-10 parecendo comparável.
  Um "6,8 de maio" que só mede margem e compras é pior que não ter maio. Quando entrar, o seletor
  lista **só as competências com foto** (de `estoque_foto_log`), usa a **média dos dias
  fotografados** do mês e declara a cobertura ("23 de 30 dias").
  ⚠️ Ele também força uma decisão pendente: **a aba hoje mistura três janelas** — estoque do
  snapshot AO VIVO, margem do seletor "Venda" do topo (default: mês corrente) e compras do mês
  fechado. Com um mês de dados isso passa despercebido; com histórico, vira o defeito de dois
  números certos que não conversam.
- Gates: `tests/test_nota_escalas.py` (inclui o exemplo do documento reproduzindo **7,50** linha a
  linha e a nota parcial renormalizada), `test_nota_indicadores.py` (as réguas + a âncora do mês
  fechado), `test_meta_margem.py` (competência + auditoria), `test_nota_acesso.py`.
  `NOTA_VERSAO` está em **2** — subiu quando a nota parcial passou a ser emitida.

**Pesquisa de preço — TRÊS preços, três perguntas** (09/2026). A tela de campo compara o que o
concorrente vende com o que nós vendemos. O diretor cobrou a coluna que faltava: *"eu tinha te
pedido para vc trazer o preço de custo ali também... vc pode ter substituído e ter tirado o preço
de vendas"*. Ele tem razão — em 08/2026 a referência **trocou** de custo para preço de venda em
vez de virarem duas colunas.

| coluna | pergunta | fonte |
|---|---|---|
| `Custo últ. entrada` | por quanto **entrou** | `PCEST[CUSTOULTENT]` — ⚠️ **não** o `CUSTOFIN`, que é o financeiro |
| `Nosso preço` | por quanto **sai** | realizado líquido dos últimos **30 dias** |
| `Pesquisado` | por quanto o concorrente **vende** | medição de campo |

- ⚠️ **O custo entra na PLANILHA e no CAMPO, mas NÃO no PDF por default.** O mesmo PDF é o
  relatório que o diretor lê **e** o documento que vai ao FORNECEDOR — e custo de aquisição é a
  única coisa que não se manda a quem negocia conosco (foi o defeito de 08/2026). Por isso é
  **opt-in**: checkbox "custo no PDF" → `?custo=1`. Esquecer de tirar uma coluna é fácil;
  esquecer de marcá-la só custa um clique.
- ⚠️ **A janela encurtou para 30 dias**, a pedido do diretor (*"a média do último mês, melhor que
  a média dos últimos 3 meses"*). **Só a Pesquisa** — a **venda perdida** segue em 90 dias,
  casada com a janela do giro. É o parâmetro `dias` do `_preco_venda_map`; unificar os dois
  quebraria um deles em silêncio.
- ⚠️ **`_preco_venda_map` deriva de `_vendas_liquidas`, não de query própria.** Até 09/2026 eram
  duas fórmulas para o mesmo número: no cód. 42253, **na mesma gaveta e na mesma janela**, o card
  dizia "Preço médio R$ 1,84/un" e a linha da Pesquisa logo abaixo dizia "+75% do nosso preço",
  que implica R$ 1,65. Os dois errados, de formas diferentes. Hoje é uma fórmula só (R$ 2,40).
  E o **modo postgres já estava certo** — ele sempre usou a mesma fonte; quem destoava era o DAX.
  Mesmo padrão do Radar: quando os dois modos discordam, desconfie do Power BI.
- 🚧 **Preço de TABELA não dá para entregar hoje.** O diretor pediu (*"Preço de tabela revenda ES
  R$ 2,82"*). Conferido em 09/2026: `PCPRODUT[PVENDA]` vem **nulo**, `PCPRODFILIAL` não tem
  `PVENDA`, e o `VLTABELA` do fato dá R$ 2,47 no 42253 — nenhum é o número dele. O preço de tabela
  por região mora no **`PCTABPR`, que não está publicado** no dataset. É o caminho do
  `TRIB_ENTRADA`/`CONSUMO_PRODUCAO`: pedir a publicação ao TI. Até lá a régua honesta é o
  realizado, e a tela diz qual é.

### Metodologia de dados do Compras (v3) — o essencial

Consome no dataset **Estoque**: **PCPEDIDO/PCITEM** (pedido real), **PCEMBALAGEM** (caixa/cubagem),
**PCEMPR** (comprador). Vencidos usa +4: **PCLANC/PCCONTA** (conta 200042) e **PCNFSAID/PCMOV**.
Doc completa das fórmulas em **`docs/estoque/planilha_v3.md`**.

- **Estoque (Disponível/QTDISP)** = gerencial líquido `QTESTGER − avaria(QTBLOQUEADA) − reserva(QTRESERV)`, filiais 3+5. Endereçado (`PCESTENDERECO`, RUA≠99) só na validade/FEFO.
- **Última entrada × última saída** (`PCEST[DTULTENT]`/`[DTULTSAIDA]`) viajam no produto e aparecem
  no drawer 360°. Pedido do diretor 07/2026: só com a saída dá pra ver que o item não gira, mas não
  se é **estoque velho parado** ou **compra recente errada** — a entrada separa os dois. Ex. real:
  cód 69174, entrada há 243d, saída há 15d, cobertura 753d → estoque velho, não compra ruim.
- **Giro** = média 3 meses (`QTVENDMES1..3`/3), toggle p/ forecast (RCA). **Custo** = `CUSTOFIN`. **Comprador** = `PCFORNEC.CODCOMPRADOR → PCEMPR.NOME`.
- **Sugestão de compra** desconta o **pedido REAL em aberto** (PCPEDIDO/PCITEM, últimos 180d) e sai **em caixas** (`QTUNIT`/PCEMBALAGEM); sem fator de caixa → em unidades (pendências em `estoque/itens_sem_fator_caixa.csv`).
- **Peso e cubagem: fonte única `core.medidas_unitarias`, e a fonte é o `PCPRODUT`.** Os três
  valores (`VOLUME`, `PESOBRUTO`, `PESOLIQ`) são **por UNIDADE**; a caixa é `× fator`, e o total
  do pedido é `quantidade em UNIDADES × unitário`. Validado contra o **rodapé do 211** no pedido
  565848 (fornec. 9406, 22 itens): líquido **14.482,02**, bruto **14.497,64**, volume **23,50 m³**
  — os três exatos. O PDF traz os três, iguais ao ERP, e por isso deixou de dizer "estimado".
  ⚠️ **Fator de caixa**: `PCEMBALAGEM[QTUNIT]` **só quando > 1**, senão `PCPRODUT[QTUNITCX]`
  (`core.py`, `caixa = qtunit_emb if qtunit_emb > 1 else qtunitcx`). Os dois **divergem em 152
  produtos** e 120 têm `QTUNIT = 1` — usar `emb or cad` derruba esses 120 para fator 1.
  Qual dos dois está certo nos 152 **não está resolvido**: `QTFATORCONVERSAO` é campo morto
  (zerado) e `QTPEDIDA/QTDIGITADA` acerta só 36% dos casos conhecidos.
- **Guarda de plausibilidade** (`MAX_M3_CAIXA`=1,5 · `MAX_KG_CAIXA`=50): caixa implicada
  impossível → `medidas_confiaveis=False`, a tela mostra `—` e diz **quantos itens ficaram de
  fora**. São cadastros em que o dado do **máster** foi gravado no registro da **unidade**
  (66919: 5,3 kg e 0,09879 m³ na unidade ⇒ 530 kg/caixa). **70 produtos** listados em
  `cubagem_a_corrigir.csv` (fora do repo — o repo é público). ⚠️ Os limiares são calibração,
  não fato: 33 itens estão 5× acima deles (indiscutíveis), 15 a menos de 1,5×.
- **Orçamento** = meta `65% da venda líq. 30d` por comprador × realizado do Winthor. **Transferência entre filiais NÃO é compra**: pedido cujo fornecedor tem a **mesma raiz de CNPJ** (8 díg., contra `MULTPEL_EMPRESA`) fica fora do orçamento.
  - **Mês fechado** (08/2026, pergunta do diretor "quando vira o mês o orçamento zera; quem
    estourou não deveria arrastar?"): o mês anterior passa a ser **apurado e exibido sempre**
    (`meta_ant`/`comprado_ant`/`saldo_ant`) — era ele ser invisível o problema. **Descontar** o
    estouro da meta é **opt-in** (`?arrastar=1`, checkbox na tela): a meta é 65% da venda dos
    ÚLTIMOS 30 DIAS, régua de **fluxo**, não budget anual — ligado por default puniria duas vezes
    quem estourou porque a venda subiu. ⚠️ **Sobra NÃO vira crédito** e o arraste **não cascateia**
    (estouro maior que a meta zera o mês e morre ali). A base da meta do mês passado é a venda de
    30d medida **naquele fechamento**, não a de hoje — reconstruir com a venda atual produziria
    estouro contra uma meta que nunca existiu; sem ela o bloco sai vazio, não errado.
    Gate: `tests/test_orcamento_mes_anterior.py` (antes disso o Orçamento não tinha teste nenhum).
- **Duas réguas de valor (IPI/ST).** O Orçamento mede o realizado por `PCPEDIDO[VLTOTAL]`, que é a
  **NF cheia** (mercadoria + IPI + ST). Então a sugestão de compra sai nas duas: `valor_sugerido_liq`
  (mercadoria — é ela que vira **preço na planilha do Winthor**) e **`valor_sugerido_nf`** (o que
  consome a meta). As alíquotas saem da **tributação de ENTRADA do ERP** (`TRIB_ENTRADA`, rotina
  212) por `produto × filial × UF de origem × tipo de fornecedor`, com cascata
  `isento_cadastro → trib_entrada → cadastro → histórico → 0`. A **fonte** e a **confiança**
  (`trib_firme`) viajam até a tela. Detalhe em **🧾 Tributação do pedido**.
- **Comprador vinculado** ao usuário no Admin é **filtro inicial**, não trava — ele pode ver os outros.
- **Lista de compradores** ≠ folha inteira: deriva da base (`compradores_reais()` — fornecedor com produto de revenda → `CODCOMPRADOR`). Usar `PCEMPR` cru traz vendedores/financeiro.

**Armadilhas de dados (landmines — não repita):**
- ⚠️ **Medida FILTRADA no numerador × `SUM` CRU no denominador — o defeito que mais se repete
  aqui.** `FATURAMENTO_VENDAS` registra TUDO que sai do armazém: `CODOPER="S"` é venda, `"ST"` é
  **transferência entre filiais** e `"SB"` é **bonificação** (sai com `VLVENDA = 0,00`). A medida
  `[VENDA BRUTA]` conta só `"S"`; `SUM(QT)` contava tudo. Todo preço médio (venda ÷ qtd) saía
  diluído. Fonte única: **`queries.QT_VENDA`**.
  - Achado pelo diretor em 09/2026 na Pesquisa de preço (*"nosso preço está errado... exemplo
    limpol, esponja"*). A esponja **58511** saía a **R$ 2,07** contra R$ 4,74 reais — **56% do
    denominador dela era transferência** — e o relatório anunciava que estávamos **189% abaixo**
    do concorrente quando estávamos **26%**. Uma tela que inventa competitividade.
  - ⚠️ **O sintoma NÃO é uniforme**, e é por isso que passou: item sem transferência saía certo
    (o 57433 batia no centavo). Conferir um punhado de produtos não prova nada aqui. Medido:
    **157 de 2.478** produtos erravam, 22 deles com ≥25% e o pior a 90%. No agregado da base o
    erro é de só 9,9% — **olhar o total esconde o defeito**.
  - ⚠️ **A devolução tem a MESMA armadilha, do outro lado.** `[TOTAL DEVOLUCAO]` exclui a
    devolução de transferência (`CODATIV=37 && CODDEVOL<>9`) e a quantidade não excluía: o app
    subtraía **371.096** unidades onde a real são **53.120** — 7x. Fonte única: **`QT_DEVOL`**.
    A **avulsa** fica de fora de propósito — a medida dela é `SUM` puro, então a quantidade crua
    já está pareada; "consertar" por simetria criaria o defeito espelhado.
  - ⚠️ **Já tinha mordido, e o conserto foi na ponta errada.** No top vendedores do drawer 360° a
    transferência aparece como `CODUSUR 999` com R$ 0,00 e a lista ordena por quantidade — ela
    seria o "top vendedor" do item. A saída na época foi excluir o 999 no `_vendedores_tecnicos()`.
    Saneamento por **código de vendedor** segurando um problema de **natureza de operação**: o
    veneno seguiu chegando ao preço por mais um ano. Se o defeito reaparece noutra tela, conserte
    na origem.
  - **O invariante que teria pego tudo isso no 1º dia:** o 42253 saía a **R$ 1,65** com
    `CUSTOULTENT` de **R$ 1,87** — a tela dizia que vendíamos abaixo do custo. Ninguém viu porque
    as duas colunas nunca tinham ficado lado a lado. Hoje elas ficam, e o gate trava.
    Gate: `tests/test_regua_codoper.py`.
- ⚠️ **NÃO tire peso nem cubagem da `PCEMBALAGEM`.** Ela parece a fonte certa (é a tabela de
  embalagens) e está publicada com todas as colunas, mas **`PESOBRUTO` vem vazio em 75,6%** dos
  produtos de revenda e **`VOLUME` em 100%** — 13 linhas preenchidas em 191.804. Foi ela a fonte
  do peso até 08/2026: o PDF dizia **6.758 kg** onde o ERP dizia **14.497,64** (−53%), porque o
  item mais pesado do pedido (49447, 350 caixas, metade do valor) simplesmente **contava zero**.
  Ninguém percebeu porque o total *parecia* completo. Segundo defeito da mesma fonte: `qtunit` e
  `pesobruto` vinham de **dois `MAX()` INDEPENDENTES** de uma tabela com uma linha por embalagem,
  então o fator de uma linha casava com o peso de outra (cód. 46661: fator 24 × peso do pacote
  de 12). Gate: `tests/test_peso_cubagem.py`.
- ⚠️ **O rótulo da unidade sai do TEXTO da embalagem; o FATOR, não.** `FD/8X192/UN` imprime
  **FD** (`core._rotulo_master`), mas o número segue o `QTUNITCX` — os dois divergem em cadastros
  reais (cód. 57474: texto diz `CX/0100/UN`, fator real 10). Antes saía "CX" em tudo que tivesse
  fator, e o comprador **confere o PDF contra o 211 linha a linha**.
- ⚠️ **Coluna nova de cadastro tem de entrar TAMBÉM no `estoque/provider_sql.py`** e no
  `_seed_demo/` (schema + gerador). Chave que o `core` lê e o provider não devolve **zera a tela
  em silêncio** no modo BD. E coluna nova referenciada direto no SQL **derruba o módulo inteiro**
  nas bases sintéticas já criadas (`column does not exist`) — por isso `pesoliq` é lido via
  `to_jsonb(pcprodut) ->> 'pesoliq'`, que devolve NULL em vez de estourar.
- ⚠️ **Vencidos: join por `NUMTRANSVENDA`, NUNCA por `NUMNOTA`.** `NUMNOTA` repete ao longo dos anos e infla o resultado ~3,5× (o `SELECT DISTINCT` **não** corrige).
- ⚠️ **ABC-XYZ: as `<option>` do `#f-xyz` precisam de `value` explícito (`X`/`Y`/`Z`).** Sem ele o filtro casa nada e devolve **zero produtos em silêncio**.
- ⚠️ **Pedido de compra: o preço converte JUNTO com a quantidade** (o Winthor faz `B×C` literal). Converter só a qtd colocaria o pedido no ERP com valor ~50× menor. Fonte única `core.item_master` (PDF + planilha).
  Por isso o campo **"Caixas"** do modal de pedido (07/2026, pedido do diretor — o comprador raciocina
  em caixa) é só uma **view**: ele escreve `qtd = caixas × QTUNITCX` e **a unidade continua a única
  fonte de verdade** no modelo e no payload. **Nada em caixa sai para o backend** — se sair, cai
  exatamente nesta armadilha. Item sem fator de caixa mostra "—" e só aceita unidade.
- **"Deseja sair sem salvar?"** no modal de pedido (10/2026 — compradores clicavam fora e perdiam o
  pedido editado). Clique no fundo, Esc e F5/fechar aba passam por `fecharModalAcidental`; só
  pergunta se o CONTEÚDO mudou desde a abertura (`_modalSujo`, assinatura de itens + cabeçalho —
  ordenar não conta). Cancelar e Lançar fecham direto. Esc fecha só o modal, não o drawer atrás.
  Gate: `tests/test_modal_sair_sem_salvar.py`.
- ⚠️ **Cobertura ideal:** fronteira **inclusiva** (`core.resumo_estoque_ideal`) — o item que pousa
  exatamente no limiar já é "ideal". Desde 07/2026 o limiar e a meta são **parâmetros**
  (`ideal_dias`=45 / `ideal_meta_pct`=90, ⚙ Parâmetros → "Estoque ideal") para o diretor calibrar
  antes de fixar o número. **Continuam desligados do "Cobertura alvo"** de propósito: um é o alvo de
  COMPRA, o outro é só a RÉGUA DE MEDIÇÃO do Painel gerencial — mexer num não mexe no outro.
  Clamp da querystring em `core.regua_estoque_ideal` (limiar 0 faria tudo virar "ideal" em silêncio).
  Gate: `tests/test_estoque_ideal.py` (16 testes, incluindo "sem params sai igual ao de antes").
  ⚠️ Os parâmetros são **por navegador** (`localStorage`): enquanto o valor não for fechado, o
  painel pode significar coisas diferentes para cada pessoa. Ao definir, promover a default do servidor.
  - **O card "Em risco" é um DRILL** (08/2026, pedido do diretor: "clicar aqui e já trazer os itens
    que estão abaixo dessa cobertura"). Leva à aba **Análise → Produtos** com o filtro
    `Cobertura ≤ limiar−1` — que é o `cob_max`, filtro que **já existia e já viajava no
    `exportQS()`**, então o Excel/PDF da lista sai com o mesmo recorte sem código novo. Convenção
    do clique: `kpiGo()` emite `data-view`/`data-filt` igual ao `alertCard`, e o `wireAlerts`
    passou a casar `[data-view][data-filt]` — um fio só para os dois, em vez de dois que saem de
    sincronia. O `goView` **zera o `cobMax`** quando ele não vem no filtro, senão o próximo drill
    herdaria o recorte do anterior.
  - ⚠️ **O resumo lê o `cobertura_dias` do produto — NÃO recalcule `ceil(qtdisp ÷ giro_dia)` aqui.**
    O `construir_produtos` calcula com os valores **crus**; o dict guarda `qtdisp`/`giro_dia` já
    **arredondados**, e refazer a conta a partir deles muda o `ceil`. Medido no BI real com limiar
    25: o card dizia **789 SKUs** e a lista (que sempre leu `cobertura_dias`, como o export e a aba
    Cobertura) tinha **791** — cód. 44398, 104 un ÷ giro cru 4,3333… = 24d exatos, mas ÷ 4,333 =
    24,0018 → 25d. No limiar 45 os dois coincidiam **por sorte**, e foi por isso que passou
    despercebido até o card virar clicável. Conferido depois do fix em 7 limiares (10→90), SKUs e
    valor iguais nos dois lados, e o fechamento ideal+risco+sem giro = universo.
    🩹 **O mesmo recálculo estava no `core.resumo_cobertura`** (tabela "Cobertura de estoque" e
    bloco "Estoque parado" do mesmo painel) e foi corrigido em 10/2026, achado pelo João: o 121+
    dizia R$ 1.309.238,90 no Painel e R$ 1.304.903,82 na aba Cobertura. Medido no BI (comprador
    47): **74 itens** subiam uma faixa no Painel — os que pousam exatamente em 30/60/90/120 dias,
    comuns porque giro e estoque são inteiros pequenos (3 un ÷ 1/mês = 90d → ÷ 0,033 = 91d). Hoje
    lê o `cobertura_dias`. Os números do Painel mudam uma vez e passam a bater com a aba.
    Gate: `test_painel_gerencial_usa_a_cobertura_do_produto`.
  - Só o "Em risco" é clicável. "Cobertura ideal" exigiria um filtro `cobertura ≥ X` que não
    existe, e "Sem giro" tem universo próprio: o painel conta **346** (todo item com giro 0) e o
    filtro `status_abast='sem_giro'` conta **303** (só com estoque) — ligar sem resolver isso daria
    card e lista com números diferentes, que é exatamente o que este drill veio consertar.
- ⚠️ **Mercadoria em PRÉ-ENTRADA conta no estoque projetado** (`core.qt_em_transicao`). Na
  pré-entrada o Winthor baixa o `PCITEM[QTENTREGUE]` (o item sai de "já pedido") e joga a
  quantidade em `QTESTGER` **e** `QTBLOQUEADA` (disponível = 0) — some das duas contas e o app
  sugeria **comprar de novo o que já está no armazém**. Medido: 130 linhas, **R$ 198.683**.
  Entra no **projetado**, nunca no `qtdisp`: a mercadoria não é vendável, então segue contando
  como ruptura e fora do valor de estoque. Status próprio `aguardando_liberacao`.
  ⚠️ É **heurística** (bloqueio com entrada ≤7d): o Winthor usa o MESMO `QTBLOQUEADA` p/ avaria
  e pré-entrada e o `MOTIVOBLOQESTOQUE` vem vazio. Validada contra 2ª fonte (`PEDIDO_ENTRADA`):
  21/21 nos ≤3d, 2/122 no bloqueio >30d. **Desde 10/11/2026, só conta bloqueio ≥ metade da última
  entrada** (`FRACAO_MIN_ENTRADA`): a sobra de avaria depois da liberação da NF virava "a liberar"
  (46459: 73 de 360). O Explorador separa as colunas **Avaria** (`qt_avaria`) e **A liberar**
  (`qt_transicao`) e ganhou o filtro "Só aguardando liberação" (`a_liberar`, também no export).
  **Trocar por `PCMOVPREENT`** (107.566 linhas no Oracle)
  quando publicada — só o corpo da função muda. `PCNFENT.CONFERIDO` é campo morto ('N' em 2.287,
  nulo em 26, nenhum 'S').
  - 🩹 **AVARIA aparecendo como pré-entrada** (08/2026, achado pelo diretor — "na teoria o que é
    avaria não deveria aparecer aí"). **Não era mudança de rotina no ERP: eram dois furos do
    cálculo**, os dois resolvidos com a posição **por filial** (`q_bloqueio_filial` →
    `core.qt_em_transicao(linhas=…)`):
    1. o snapshot agrega `SUM(QTBLOQUEADA)` com `MAX(DTULTENT)` — **cruza o bloqueio de uma
       filial com a data de outra**. No Atacado (3+5), uma entrada recente na Matriz carimbava
       como "chegando" uma avaria velha do Depósito. Nenhum limiar de dias conserta isso;
    2. `DTULTENT` é a última entrada de **qualquer natureza**. Agora `QTULTENT` é **teto**: 200 un
       bloqueadas com entrada de 12 un = 12 em pré-entrada, 188 avaria. É **cap, não filtro** —
       descartar a linha traria de volta o BO original.
    A query é **separada do snapshot de propósito** (colunas novas no coração do módulo
    arriscariam todas as telas) e **degrada** para o modo agregado se falhar. Sintoma na tela que
    denunciava tudo: a coluna **Avaria** e o **"+N" de já-pedido** mostravam o MESMO número.
    Gate: `tests/test_pre_entrada.py`. Pista ainda não explorada: no WMS a **RUA 99** é o endereço
    de avaria (o app já a exclui do endereçado) — bloqueio ali é avaria por definição.
- ⚠️ **"Sem pedido" ≠ "sem pedido em aberto"** (`core._sem_providencia` / `semProvidencia` no JS).
  Item em **pré-entrada** não conta: já está no armazém e o Winthor baixou o pedido ao receber.
  Achado pelo diretor em 08/2026 — a aba Ruptura dizia **4** na curva A e o drill (Estoque zerado
  → "Ruptura s/ pedido") mostrava **3**, porque `status_exec` já tratava pré-entrada como estado
  exclusivo e as agregações de ruptura nunca foram atualizadas. ⚠️ São **três** implementações do
  mesmo conceito: `core.ruptura_por_comprador` (export), `agrupa()` (tela) e `metaAgrega()`
  (placar da Meta de ruptura) — mexeu numa, mexa nas três. O item **continua em `n_ruptura`**:
  falta estoque de fato, a venda perdida é real; o que ele deixa de ser é risco de omissão.
  ⚠️ Isso **afrouxa o placar da meta** sem ninguém mexer na operação — comparar antes×depois uma
  vez, senão parece ganho operacional. Gate: `tests/test_pre_entrada.py`.
- ⚠️ **Todo lugar que mostra "quanto vou gastar" fala a régua da NF** (c/ impostos): card do
  fornecedor, Cockpit ("A comprar"), Estoque zerado ("Custo de reposição"), Ruptura por comprador,
  drawer 360°, aba Fornecedores e o relatório de Reposição. A **única exceção proposital** é a
  coluna `Valor sug.` do Abastecimento, que segue em **mercadoria** — é o preço que vai na planilha
  de importação. Fonte única no front: `valReporNF()` (estoque.js); no back: `_valor_sugerido_compra`.
- ⚠️ **Filtro de tela tem de viajar no `exportQS()`.** `margem`, `cob_max` e `sem_ped` existiam só
  no front: a tela mostrava 116 itens e o PDF saía com o universo inteiro. Ao criar filtro novo,
  espelhe em `_aplicar_filtros_cliente` (e no `_margem_bucket`, que replica o `margemBucket` do JS).
  Gate: `tests/test_export_filtros_reposicao.py`.
- ⚠️ **A planilha de importação leva o preço LÍQUIDO — nunca com IPI.** O Winthor calcula o imposto
  sozinho na importação (foi assim que 132,05/caixa virou NF de R$ 44.982,01). Mandar preço com
  imposto faria o ERP aplicar **IPI sobre IPI**: pedido ~15% inflado e custo de entrada errado.
  Gate: `test_planilha_winthor_leva_preco_LIQUIDO_sem_imposto`.
- ⚠️ **Valor da sugestão usa o custo arredondado a 4 casas** (`_round(custofin, 4)`), o mesmo que
  vira preço no documento. Somar o `custofin` cru fazia a tela divergir do PDF em centavos
  (R$ 39.536,38 × R$ 39.536,28 num pedido de 49 itens) — e quem bate com o ERP é o PDF.

### 🧾 Tributação do pedido (IPI/ST) — por que existe e onde NÃO mexer

**O problema (07/2026, achado pelo diretor):** o comprador olhava a sugestão (R$ 39.536,38 no card
da GALVANOTEK), gerava o pedido, e o Winthor registrava **R$ 44.982,01**. Não era erro de conta —
o JOGA mostrava **mercadoria** e o ERP mostra a **NF**. Como o Orçamento lê `VLTOTAL` (NF cheia),
ele planejava numa régua e consumia a meta em outra.

**A fonte é a tributação de ENTRADA do próprio ERP** (rotina 212), publicada no dataset como
**`TRIB_ENTRADA`** (join `PCTRIBENTPROD × PCTRIBFIGURA`, filiais 3/5 + revenda, ~36k linhas).
Chave: **produto × filial × UF de origem × tipo de fornecedor** → figura → `PERIPI`/`PERCST`.

| # | Degrau da cascata | Cobertura | Acerto |
|---|---|---|---|
| 1 | `isento_cadastro` — `PCPRODUT[PERCIPI]` = 0 | 41% | 97% |
| 2 | **`trib_entrada`** — a figura do ERP | **54%** | **100%** |
| 3 | `cadastro` — item sem figura p/ aquela UF | 5% | 20% ⚠️ |
| 4 | `pedido_real` / `perfil_fornecedor` — histórico | resto | — |
| 5 | `sem_dado` → zero (nunca inventa imposto) | — | — |

**Total: 94,6% das linhas / 96,9% do valor** (medido nos pedidos reais pós-virada; era **53%**
com o histórico como primária). Os degraus 3-5 saem com **`trib_firme=False`** → a tela marca
com `≈` e o **% fica editável no pedido**: é ali que mora todo o erro residual.

- ⚠️ **`PCPRODUT[PERCIPI]` é o IPI de VENDA** (rotina 271), não o de compra — por isso ele diverge
  (dizia 6,75% num item que o ERP cobrou 10%). Serve só para os dois papéis em que é bom: dizer
  quem é **isento** (alíquota 0) e cobrir item sem figura.
- ⚠️ **Não volte a usar o histórico de `PCITEM[PERIPI]` como primária.** Ele parecia bom em janela
  de 30d (82%), mas isso mede o passado: quando o **redutor de 35% do IPI caiu (21/07/2026** —
  `9,75 = 15 × 0,65`), o histórico seguiu prevendo a alíquota velha por semanas e o acerto para o
  próximo pedido caiu a **53%**. Cadastro fiscal muda **antes** do histórico; é por isso que a
  figura ganha. Reprovadas também: `PCEST[PERCIPIULTENT]` (66%), pedido anterior (55%),
  `PCTRIBUTNCM`/`PCIMPORTTRIBUT`/`PCTABTRIBENT`/`PCEXCECAOIPI` (**vazias**), `PCTRIBUTCOMPRA`
  (não existe nesta base), `PCFIGURATRIBIPI` (só CST), `PCTRIBUT`/`PCNCM` (só ICMS).
- **ST sai como fator efetivo sobre a mercadoria** (`VLST ÷ preço`), não como `PERCST`: no
  fornecedor 113 o efetivo é **20,71%** contra `PERCST` 20,05% — a diferença é a majoração da base
  (MVA), que o fator já embute. Evita reconstruir MVA/base reduzida/crédito de ICMS.
- `PCITEM[VLIPI]`/`[VLST]` são **UNITÁRIOS** e `PCITEM[PTABELA]` vem **vazio** nesta base — por isso
  o preço se deriva de `VLIPI ÷ (PERIPI/100)`. Validado no 211 do pedido 565684:
  `Σ QTPEDIDA×VLIPI = 5.445,73`, o IPI impresso.
- **Custo zero de query:** as colunas entraram na `q_pedido_itens` que o já-pedido **já carregava**.
- **No fallback histórico, a alíquota do par é a MODA** da janela (não a do último pedido): ela
  oscila entre pedidos da mesma semana. Medido em 1.487 linhas: moda 86,4% × 85,7%. Empate → o maior.
- **`TRIB_ENTRADA` é publicada sob demanda** (como a `PEDIDO_ENTRADA`). Instância sem ela degrada
  para cadastro/histórico — tudo marcado como estimativa. Para publicar, ver `q_trib_entrada()`.
- **Backtest temporal** (mapa até D-60 prevendo 301 pedidos que ele nunca viu): desvio agregado
  **0,02%**, erro mediano por pedido **0,00%**, p90 2,32%, 96% dos pedidos < 5%. A régua antiga
  errava **8,05%**.

### O que a FUSÃO mudou no Compras (vs. o README antigo standalone)
- **Sem login próprio.** A senha única `ESTOQUE_SENHA` foi **removida** — usa a autenticação/sessão/RBAC do app principal.
- **Sem repo/servidor/banco separados.** Virou o pacote `estoque/` (blueprint `/estoque`); `store.py` aponta pro banco do app; `store.init()` saiu do import e foi pro `init_db.py`.
- **Rotas prefixadas** com `/estoque` (`/estoque/api/...`, `/estoque/static/...`) — resolve as colisões de `/`, `/health`, `/login`, `/static`.
- **Ganhou email** (não tinha): 16 relatórios, escolhidos por usuário no Admin (ver Fase Email).
- **Dado da cliente virou ENV** (08/2026): o emitente do pedido sai de `EMPRESA_*` (`EMPRESA_RAZAO`,
  `EMPRESA_CNPJ`, …), com o default apontando para a Multpel — produção não precisa de env, e a
  **demo define os seus** no compose. O logo (`CLIENTE_LOGO`) cai para "sem logo" quando a
  instância declara `EMPRESA_RAZAO`: quem troca a empresa do pedido não quer a marca da outra.
  `NOMES_FILIAL` perdeu a marca no rótulo (`"Multpel Matriz"` → `"Matriz"`) — aquela linha aparece
  no topo de toda tela, inclusive na apresentação. `ADMIN_EMAIL` idem, pela tela de login.
- 🗑️ **Removidos os mascaradores de demo** `COMPRADOR_DEMO` (Compras) e `TIME_DEMO` (Comercial):
  existiam de quando a apresentação rodava sobre a base REAL. Hoje a demo tem base própria
  (`joga_demo`, sintética) — não há nome real a esconder, e um flag global desses só volta como
  risco de alguém esquecê-lo ligado em produção.

---

## 🔀 Multi-fonte (produtização) — o app roda de Power BI **OU** Postgres

O app foi **produtizado** pra atender vários clientes Winthor com o **mesmo código, sem forkar**. Dois
eixos de config por instância (env vars), **não** dois caminhos de código:

| Env | Valores | O que faz |
|---|---|---|
| **`DATA_SOURCE`** | `powerbi` (default) \| `postgres` | de onde vêm os dados analíticos |
| **`MEDIDAS`** | `cliente` (default) \| `joga` | usa as medidas do BI do cliente ou a reconstrução própria |

- **`powerbi`+`cliente` (default) = a Multpel de hoje.** Sai **byte a byte igual** — validado
  **centavo-a-centavo** contra o BI real (código antes×depois idêntico nos KPIs do Dashboard). Todo
  caminho novo fica atrás de `if CONFIG['data_source']=='postgres'` e **nunca roda no default**.
- **`postgres` = lê de um Postgres analítico.** A **demo** aponta pro `joga_demo` (sintético); um
  cliente "só banco" apontaria pro Winthor dele. Providers em **`provider_sql.py`** (Comercial) e
  **`estoque/provider_sql.py`** (Compras) devolvem as **MESMAS formas** que o caminho DAX → a
  matemática pura (`rfm.py`/`cohort.py`/`metas.py`/`estoque/core.py`) roda **intacta**.
- **`joga`** (eixo independente): quando o BI do cliente **não tem** as medidas RCA, o `medidas_dax.py`
  as reconstrói (post-processor no `execute_dax`).

**🛡️ Rede de segurança (NÃO REMOVA):** em modo `postgres`, `server.execute_dax` e
`estoque.pbi._execute` **levantam RuntimeError**. Qualquer endpoint ainda não branchado falha alto e
**degrada pra vazio** (via try/except) em vez de **vazar dado REAL do cliente** numa demo. Foi assim
que se enumerou (via sweep HTTP) 10 endpoints que faltavam — todos corrigidos.

**Env do modo Postgres:**
```env
DATA_SOURCE=postgres
ANALYTICS_DB_NAME=joga_demo   # banco analítico (ANALYTICS_DB_* faz fallback pra DB_*)
# ANALYTICS_HOJE=2026-07-24   # opcional: fixa o "hoje"; senão ancora no max(dtsaida)
```
> **Ancoragem de data:** em modo BD o "hoje" é o **`max(dtsaida)`** do banco (ou `ANALYTICS_HOJE`) — a
> demo **não envelhece** sem regenerar. O default powerbi usa `TODAY()` normal.

**Gates:** `tests/test_provider_*.py` (Dashboard, Comercial, Metas, Mix, Radar, Estoque, RBAC) +
`test_medida_compat.py`. Baseline **968 passam / 5 falham** (3 são fixture de data do
Comercial: radar/mix/cohort).
⚠️ Até 19/08/2026 o baseline dizia "5 falham", contando 2 do `test_provider_estoque` como
*"dependem de um `joga_demo` local com venda no mês corrente"*. **Nunca foi ambiente:** elas
falhavam porque o módulo perguntava pelo mês do CALENDÁRIO a um banco cujo dado terminava antes.
Ancorado o `_hoje()` no dado, passaram — ver a armadilha nº 17.

---

## 🛠 Stack

| Camada | Tecnologia |
|---|---|
| Backend | Flask 3.0 + Waitress (WSGI prod) |
| Frontend | HTML + Vanilla JS + Chart.js + CSS (tema claro/escuro por CSS vars) |
| Cache | Redis 7-alpine |
| Database | PostgreSQL (auth + log + metas + orçamento/pedidos/planos do estoque) |
| Fonte de dados | Power BI (executeQueries + DAX: RCA + META + Estoque) **OU** Postgres analítico (`joga_demo`) — ver 🔀 Multi-fonte |
| Auth Power BI | Service Principal Azure AD |
| Email | Resend API · Cron: APScheduler in-process |
| Deploy | Docker Swarm + Traefik (TLS Let's Encrypt) · GHCR · GitHub Actions |

---

## 📁 Estrutura (o que a fusão acrescentou está marcado 🆕)

```
Multpel HTML/                       ← repo multpelhtlm (branch feat/fusao-estoque)
├── server.py                       # Backend Comercial + registro do blueprint + auth/acesso/tema/segurança (~7,8k linhas)
├── rfm.py · cohort.py · metas.py   # Módulos puros do Comercial (matemática)
├── positivacao.py · recuperacao.py · potencial.py · performance_comercial.py  # 🆕 09/2026 (ver docs/comercial/)
├── curva_abc.py                    # 🆕 Curva ABC por time (Pareto 80/95, filtros, amostra) — puro
├── cobertura.py                    # Motor de cobertura (Gerencial)
├── init_db.py                      # Migrations Postgres (idempotente) — inclui as tabelas estoque_* 🆕
├── estoque/                        # 🆕 MÓDULO COMPRAS (ex-MultpelEstoque), blueprint /estoque
│   ├── __init__.py                 #   exporta bp
│   ├── routes.py                   #   ex-app.py (sem Flask()/CORS/login próprio)
│   ├── core.py queries.py pbi.py store.py   # regra/DAX/PBI/Postgres (quase intactos)
│   ├── relatorios.py               #   🆕 catálogo único dos relatórios (Admin + email)
│   ├── ia.py                       #   🆕 Agente de IA: contexto consolidado + prompt (puro)
│   ├── ia_pilares.py               #   🆕 Agente de IA: os 14 rankings por tema (puro)
│   ├── ia_conferencia.py           #   🆕 Agente de IA: confere número CITADO × contexto (puro)
│   ├── emails.py                   #   🆕 gera anexos PDF+XLSX p/ o email de Compras
│   ├── pesquisa.html               #   🆕 tela de CAMPO (mobile, autocontida) — NÃO é aba
│   └── index.html                  #   SPA do módulo (23 abas)
├── portal.html                     # 🆕 tela de escolha de área (+ Administração como faixa)
├── index/carteira/vendedores/…html # Páginas do Comercial
├── abc.html                        # 🆕 aba Curva ABC (molde do Radar: filtros → KPIs → Pareto → tabela → drawer)
├── admin.html                      # CRUD + acesso por área + comprador + relatórios de Compras
├── login.html · trocar-senha.html
├── static/
│   ├── tema.css                    # 🆕 paleta única (escuro + [data-tema="claro"])
│   ├── joga-header.js              # cabeçalho único: menu LATERAL (Comercial e Gestão de Estoque, 12/2026), seletor de área, tema
│   ├── chart-tema.js               # 🆕 Chart.js lê a cor do tema (carrega DEPOIS do tema.css!)
│   ├── joga-mark.svg / -claro.svg  # 🆕 marca troca com o tema (hexágono creme ↔ preto)
│   ├── joga-loader.svg / -claro.svg
│   ├── drill-cliente.* · fetch-resiliente.js · tooltips.*
│   └── estoque/ (estoque.css, estoque.js, estoque-ia.js, logos)   # assets do Compras
├── docker-compose.prod.yml         # produção (Comercial antigo)
├── docker-compose.teste.yml        # 🆕 stack de validação (painel)
├── docs/DEPLOY_TESTE.md            # 🆕 runbook do painel + migração de dados
├── docs/estoque/                   # 🆕 metodologia do Compras (planilha_v3.md etc.)
├── provider_sql.py                 # 🆕 modo DATA_SOURCE=postgres do Comercial (lê do joga_demo)
├── medidas_dax.py                  # 🆕 reconstrução das medidas RCA (MEDIDAS=joga)
├── estoque/provider_sql.py         # 🆕 modo postgres do Compras
├── docker-compose.demo.yml         # 🆕 stack da instância DEMO (Portainer)
├── _seed_demo/                     # 🆕 base sintética reprodutível (joga_demo) + bootstrap + seeder
│   └── avancar_demo.py             # 🆕 alimentador diário: desloca as datas da demo até hoje
└── tests/                          # pytest (968 passam; 5 falham — pré-existentes, não é regressão)
```

---

## 🔧 Setup local (dev)

```bash
cp .env.example .env        # preencher (ver variáveis abaixo)
docker compose -f docker-compose.dev.yml up -d redis
python -X utf8 init_db.py   # cria/migra schema + admin default (ADMIN_EMAIL / ADMIN_SENHA)
python -X utf8 server.py    # http://localhost:5000
pytest -q                   # 968 passam, 5 falham (pré-existentes — ver armadilha nº 7)
```

Variáveis novas da fusão no `.env` (além das do Power BI/DB/Redis/Resend):
```env
SECRET_KEY=<hex>            # OBRIGATÓRIA se FLASK_ENV=production (o app NÃO sobe sem ela)
MODULOS=comercial,compras   # o que esta instância serve (+ `ia` p/ ligar o Agente)
POWERBI_DATASET_ID_ESTOQUE=32fb60e1-...   # dataset do Compras (default embutido)
POWERBI_DATASET_ID_RCA=f2fbf288-...        # RCA (mesmo do Comercial)
CLIENTE_LOGO=               # opcional: logo do cliente no PDF de pedido (fallback = JOGA)
# ── Agente de IA (Compras) ── ⚠️ o interruptor é o `ia` no MODULOS acima, NÃO a chave.
# Sem `ia` no MODULOS o Agente não existe (nem o botão aparece); com `ia` e SEM chave, mostra a
# oferta; com os dois, o chat. Ver a seção 🤖 Agente de IA.
OPENAI_API_KEY=             # separa `oferta` de `ativo` — não liga nem desliga o módulo
IA_MODELO=gpt-4.1-mini      # opcional
IA_MAX_TOKENS=800           # opcional
IA_TIMEOUT=60               # opcional — silêncio máx. entre chunks (protege o app, não o chat)
IA_MAX_RETRIES=1            # opcional — pior caso = IA_TIMEOUT × (1 + retries)
IA_LIMITE_DIA=200           # opcional — teto de perguntas por pessoa/dia
IA_RETENCAO_CTX_DIAS=90     # opcional — expurgo do prompt guardado p/ auditoria
```

> ⚠️ **O baseline só é reproduzível com o banco de teste LIMPO.** A suíte roda contra um Postgres
> REAL e cria usuários com e-mail fixo (`admin-test@multpel.com.br`, `*@teste.local`…). Quando uma
> execução é interrompida — Ctrl+C, timeout, dois `pytest` ao mesmo tempo — o teardown não roda e
> o resíduo quebra a rodada SEGUINTE com `UniqueViolation`, em testes que não têm defeito nenhum.
> O sintoma que denuncia: **as falhas mudam de lugar a cada execução**. Medido em 21/08/2026: a
> mesma árvore deu 6 falhas + 4 erros, depois 5 + 6, e só depois de limpar voltou aos 3 conhecidos.
> Antes de investigar uma falha nova, limpe:
> ```sql
> DELETE FROM multpel_log WHERE usuario_id IN (SELECT id FROM multpel_users WHERE email ~* '(test|teste|smoke)');
> DELETE FROM multpel_users WHERE email ~* '(test|teste|smoke)';
> ```

> **Rodar em modo DEMO/Postgres localmente** (sem BI): monte o `joga_demo` (`_seed_demo/setup_db.py` →
> `gerar*.py`), suba com `DATA_SOURCE=postgres ANALYTICS_DB_NAME=joga_demo`. Passo a passo completo
> (auth de demo, seeder, checklist de fumaça no navegador) em **`_seed_demo/FUMACA_DEMO.md`**.

---

## 🚀 Deploy

Fluxo: `git push` na branch → GitHub Action builda e publica no GHCR → redeploy no servidor.
**A `main` publica em `:latest`**, que é a imagem de TODAS as instâncias (produção e demo).

```bash
# 1) redeploy da stack de validação (painel)
docker service update \
  --image ghcr.io/jogasolucoesempresarias-debug/multpelhtlm:latest \
  --with-registry-auth --force painel-teste_painel-app

# 2) migration — OBRIGATÓRIA (o login quebra sem as colunas novas, ex.: tema)
#    ⚠️ E tabela NOVA falha CALADA: sem ela a foto do estoque sai, mas o estado do dia
#    (ocupação/qualidade/validade/pedidos/avaria) não grava — cada métrica tem seu próprio
#    try e só aparece como uma linha "(estado/<chave>)" no log. Um dia perdido não volta.
docker exec $(docker ps -q -f name=painel-teste_painel-app) python -X utf8 init_db.py

# 3) conferir
curl -s https://painel.jogasolucoes.com.br/health   # informa os módulos ativos
```

Runbook completo (criar a stack, popular com dados reais, migrar o `estoque_db`) em
**`docs/DEPLOY_TESTE.md`**. Quando for promover à produção de vez, é um **cutover**: congelar o
uso, dump final dos dados, apontar os usuários — não é só "copiar uma vez".

### Instância DEMO (`demo.jogasolucoes.com.br`) — sintética, auto-contida

> #### 🔄 A base da demo ANDA SOZINHA (08/2026)
>
> Ela era uma fotografia com `DATA_FIM` cravada e **não envelhecia**: medido em 21/08, terminava
> em **24/07** — quase um mês atrás, com o Orçamento falando de um mês que já passou. Duas
> mudanças resolvem:
>
> 1. **Janela deslizante.** `perfil.DATA_FIM = date.today()` e `DATA_INICIO` a 940 dias dele —
>    o volume fica constante em vez de crescer a cada regeração. `DEMO_DATA_FIM` fixa a data
>    quando for preciso reproduzir uma geração antiga. Os 3 meses do giro (`QTVENDMES1..3`)
>    saem de `perfil.meses_giro()`; estavam **cravados em abr/mai/jun de 2026**, e com a janela
>    andando passariam a somar meses fora do período — giro zero em massa.
> 2. **Alimentador diário** (`_seed_demo/avancar_demo.py`, job `demo_avancar` às 4h05):
>    **desloca as datas** até hoje em vez de regerar. Regerar leva ~4 min e muda todos os
>    números — o que faz a demo mudar debaixo de quem a está apresentando. Deslocar leva
>    segundos e preserva tudo.
>    - ⚠️ **Três travas**, porque o script reescreve TODAS as datas do banco: só em
>      `DATA_SOURCE=postgres`, só com `DEMO_AUTO_AVANCAR=true`, e o script **recusa banco sem
>      "demo" no nome** (mesma política do `seed_metas_demo`).
>    - `calendario` é **reconstruído**, não deslocado: `data` é PK e o UPDATE colidiria.
>    - Faz `VACUUM` (UPDATE diário em 1,1M linhas incha rápido) e limpa o Redis no fim.
>
> #### 📊 A base foi CALIBRADA nas proporções da Multpel real
> A demo estava mansa demais para demonstrar — e uma base sem dor não vende a ferramenta.
>
> | | antes | agora | Multpel real |
> |---|---|---|---|
> | capital parado | 0,1% | **3,1%** | 2,9% |
> | itens sem giro | 0 | **462** | 293 |
> | cobertura ideal | 26,4% | **72,6%** | 59,7% |
> | ruptura | 4,1% | **11,2%** | 10,7% |
> | orçamento consumido | 0% | **86,8%** | 84,4% |
> | cadastro impossível | 3.795 de 3.800 | **127** | 72 de 4.519 |
>
> Os botões estão em `_seed_demo/perfil.py` (`ESTOQUE_MIX`, `COBERTURA_FAIXAS`, `COMPRAS_*`,
> `VOLUME_UN_M3`, `PESO_UN_KG`). Quatro achados que valem a leitura:
> - ⚠️ **Zerar `QTVENDMES` no PCEST não cria "sem giro".** O app tem um fallback que recalcula o
>   giro pela série mensal do RCA quando o cadastro vem zerado (é o que salva item novo), e como
>   o fato continuava vendendo, a demo mostrava **zero** itens sem giro com 2.103 linhas zeradas.
>   O produto precisa **parar de vender** no fato — `gerar_fato._CORTE` dá uma data de corte a
>   cada item de dead stock.
> - ⚠️ **`volume` e `peso` são POR UNIDADE.** Estavam em 0,2–5 m³ e 0,2–8 kg *por unidade* — uma
>   unidade com o volume de uma geladeira. Vezes o fator de caixa, **3.795 de 3.800** cadastros
>   estouravam a guarda de plausibilidade e a aba Qualidade dizia que a base inteira estava errada.
> - ⚠️ **Descrição de produto é parte da demo.** Era `PRODUTO 43015 BOMBRIL`; hoje sai
>   `VELA UNILEVER 24UN`, com a embalagem coerente com o tipo do item (não existe "SACOLA 2L").
>   Não muda nenhuma conta — muda se a demo é levada a sério.
> - ⚠️ **O nome do departamento da demo vem do SEED, não de uma lista temática** (09/2026, achado
>   pelo Gabriel na Curva ABC: azeite, óleo de soja e vinagre saíam em "Automotivo"). O seed
>   (`gerar.gen_deptos`) nomeia os códigos em ordem crescente com `DEPTO_NOMES` e usa esse nome para
>   escolher o vocabulário das descrições — mas não grava o nome, e o `deptos_map_sintetico` rotulava
>   por posição com outra lista. Hoje ele espelha `DEPTO_NOMES` (gate
>   `test_nomes_de_depto_da_demo_espelham_o_seed`); a chave de cache subiu para `deptos_map:v2`.
>   Vale para Categorias, Mix, Radar e ABC — mesma função.
> - ⚠️ **Coluna nova precisa de `ALTER TABLE` no `schema.sql`.** O `CREATE TABLE IF NOT EXISTS`
>   não toca tabela existente, então a demo já criada nunca recebia a coluna e o gerador quebrava
>   no COPY. Foi o caso do `pcprodut.pesoliq`.
>
> 🩹 **`_mes_atual()` não estava ancorado** — usava `date.today()` e escapou da correção de
> 08/2026 (armadilha nº 17). O Orçamento da demo procurava pedidos de agosto numa base que
> parava em julho: "meta 0, comprado 0, nenhum comprador comprou". Em modo Power BI o `_hoje()`
> devolve `date.today()`, então o cliente real não muda.


A **mesma imagem**, subida como outra stack só com env diferente (`DATA_SOURCE=postgres`). Pra
apresentações, sem depender do BI do cliente. **Não precisa de git/imagem separados** — um código,
muitas instâncias; as env vars são o interruptor.

- **`docker-compose.demo.yml`** (cola no Portainer, stack nome livre ex. `demo`): traz o **próprio
  Postgres + Redis + volume** e um serviço **`demo-seed`** que, no **1º deploy, monta a base sintética
  sozinho** (`_seed_demo/bootstrap_demo.sh`: schema → gera ~1,17M linhas → `init_db` → metas → libera
  admin → limpa o cache). **Idempotente** (redeploys pulam; ~3–4 min só no 1º boot).
- **Imagem `:latest`** — a mesma da produção. A demo não tem imagem própria: o que a torna demo é o `DATA_SOURCE=postgres`.
- **SEM `POWERBI_*` de propósito** (a demo não tem como tocar o BI do cliente). `CRON_HABILITADO=false`
  (sem emails). `SECRET_KEY` e senha do Postgres **exclusivas** da demo. **1 banco** `joga_demo` serve
  analytics **e** auth (as tabelas não colidem).
- **Login:** o `ADMIN_EMAIL` / `ADMIN_SENHA` definidos na stack. Acompanhar os logs do `demo-seed` até
  **`[bootstrap] DEMO PRONTA`** (durante o seed, o login falha — é o passo `init_db` que cria as tabelas de auth).
- **Usuários por perfil (09/2026, Agente de IA do Comercial):** `diretor@` (viewer: vê a empresa,
  sem `/admin`), `supervisor@` e `vendedor@jogasolucoes.com.br`, com a senha `DEMO_USUARIOS_SENHA`
  da stack. Quem cria é o `_seed_demo/seed_usuarios_demo.py` (travas: `DEMO_SEED=1`, recusa
  `multpel_db`, recusa banco sem "demo"). Ele roda no bootstrap e **também no redeploy de uma
  demo já populada**. O time e o RCA são escolhidos por medição: o time com mais vendedores e,
  nele, a maior carteira.
- ⚠️ **Metas na virada do mês:** a base anda sozinha, mas o `seed_metas_demo` só semeava o mês
  do bootstrap. No mês seguinte a demo ficava "sem meta", com Metas vazias e a Performance
  parcial para todos. Agora o job diário `demo_avancar` roda `seed_usuarios_demo.py --so-metas`:
  meta = realizado do mês anterior × fator de 0,90 a 1,30 por vendedor (tem quem bate e quem não
  bate). Só semeia mês **sem nenhuma** meta, nunca sobrescreve a do Admin.
- Base reprodutível (SEED=42) em `_seed_demo/`; runbook local (fumaça no navegador) em
  **`_seed_demo/FUMACA_DEMO.md`**; seeder de metas com **trava** (`DEMO_SEED=1` + recusa `multpel_db`).

> ### ⛔ ARMADILHA DO PORTAINER: editar env pela stack REVERTE A IMAGEM
>
> **Aconteceu em 21/08/2026 na PRODUÇÃO** e custou uma investigação inteira. O sintoma foi a
> página `/uso` devolvendo 404 depois de meses funcionando — e a demo funcionando normal.
>
> **O mecanismo.** O Swarm **fixa o digest** da imagem no momento em que ela é puxada:
> 1. alguém roda `docker service update --image ...:latest --force` → o **serviço** passa a
>    rodar a imagem nova;
> 2. isso muda o SERVIÇO, **não a stack** — o arquivo da stack segue com o digest antigo;
> 3. alguém edita um env no Portainer e clica em atualizar → a stack é reaplicada → **o serviço
>    volta para a imagem antiga**.
>
> A produção não deixou de avançar: ela **andou para trás**. Ficou com uma imagem de ~2 semanas
> antes, e junto com a `/uso` voltaram o "Painel gerencial abrindo pela metade" e a coluna
> "Valor NF" cortada no modal de pedido — defeitos que o diretor já tinha reportado como
> corrigidos.
>
> **Como diagnosticar em 30 segundos.** Rotas com o mesmo decorator devolvem códigos diferentes
> quando a versão é velha — 404 é "a rota não existe no código que está rodando", 401 é "existe
> e me barrou":
> ```bash
> curl -s -o /dev/null -w "%{http_code}
" https://painel.jogasolucoes.com.br/admin   # 401 = ok
> curl -s -o /dev/null -w "%{http_code}
" https://painel.jogasolucoes.com.br/uso     # 404 = velho
> ```
> Sondando rotas de datas conhecidas dá para **datar a imagem no ar** sem acessar o servidor.
>
> **A regra:** depois de QUALQUER edição de env pelo Portainer, rode o `service update --image
> ... --force` em seguida, para trazer a imagem de volta ao `:latest` de verdade.

⚠️ **Deploy antes do build terminar** → serviços em erro de *pull* de `:latest`. Espere o
GitHub Actions ficar verde e dê **Update/Re-pull** na stack.

---

## 🖌 Visual novo — **opcional, por instância** (`VISUAL=novo`)

Dois ambientes. **Entrada** (login, trocar senha, escolha de módulo): tinta, papel e a faixa âmbar da marca. **Telas de trabalho**:
as cores do `tema.css` (fundo azulado, cartão branco, azul) com faixa, valor e ícone coloridos, porque ali a cor avisa (vermelho é
ruptura, laranja é crítico). A letra é a Archivo nos dois. **Só muda cor, letra, espaço e ícone**:
filtros, cliques, menu que recolhe e troca de tema continuam sendo os das páginas.

- **Sem a env** (Multpel) `visual.py` não registra nada e as páginas saem byte a byte iguais. Voltar atrás = apagar a env.
- **Com a env**, cada página HTML recebe `static/visual/novo.css` e `novo.js` no fim do `<head>`. Página nova já nasce vestida:
  use as classes que existem (`.panel`, `.kpi`, `.tbl-wrap`…) e as variáveis do `tema.css`, sem cor cravada.
- **Gráficos:** `novo.js` troca as cores antigas do Chart.js pela paleta nova (claro e escuro, conferida para daltonismo).
  Cor nova cravada numa página precisa entrar no mapa `PAPEIS`.
- **Páginas do fornecedor** têm CSP que recusa folha externa: recebem `externo.css` embutido, sem afrouxar a política.
- Teste: `tests/test_visual_novo.py`.

## 🎨 Tema (claro/escuro)

- Toda a cor vive em **`static/tema.css`** (`:root` = escuro; `:root[data-tema="claro"]` = claro,
  validado em contraste WCAG AA). As páginas apontam pras variáveis; nenhuma cor cravada de CSS.
- Fundos "vidro"/tints usam **triplas RGB** (`rgba(var(--accent-rgb), .15)`) pra o alpha ser
  preservado entre temas. Texto sobre o accent usa **`--sobre-accent`** (não `--bg`).
- **Botão ☀️/🌙** no cabeçalho (`joga-header.js`). **Padrão escuro** (opt-in). Persiste em
  `localStorage` (aplica sem piscar, via script inline no `<head>`) **e** no banco (coluna `tema`,
  segue a pessoa entre máquinas; no load, o banco vence).
- **Gráficos:** `chart-tema.js` alimenta `Chart.defaults` da cor do tema **e** repinta gráficos já
  renderizados na troca ao vivo. ⚠️ **Ele TEM de carregar depois do `tema.css` e do anti-piscada** —
  senão lê o fallback escuro e a grade sai escura no claro (foi um bug real).

---

## 🔒 Segurança do login

- **Bloqueio progressivo por conta** (Postgres: `tentativas_falhas`/`bloqueado_ate`/`bloqueios_seguidos`):
  5 erros → 15min, escalona (1h, 4h), zera no acerto. **+ limite por IP** (Redis, fail-open). Botão
  "desbloquear" no Admin. Limiares em `multpel_config`.
- **`SECRET_KEY` obrigatória em produção** — sem ela o app **aborta o boot** (antes subia com chave
  pública e cookie de admin forjável).
- Cookie `HttpOnly`+`SameSite=Lax`+expiração; `Secure` só em produção. Enumeração por tempo mitigada.
  Rastro de login com IP em `multpel_log`.

---

## 📧 Email de Compras

- **17 relatórios** (todos com PDF+XLSX já prontos via `_export_data`/`_gerar_pdf`). Catálogo único
  em **`estoque/relatorios.py`** (Admin e cron leem do mesmo lugar).
- Admin marca por usuário quais recebe; reusa horário/frequência do cron. ⚠️ O recorte por comprador
  vai na **query string** do contexto simulado (`estoque/emails.py`) — o estoque lê filtro de
  `request.args`, não da sessão (diferente do Comercial).
- ⚠️ **O parâmetro é `comprador_cod`, não `comprador`.** Até 07/2026 o email mandava `comprador`,
  que ninguém lê no export: o comprador vinculado recebia relatório **rotulado com o nome dele e
  com os dados da empresa toda** (inclusive o desempenho dos colegas). Todas as views recortam por
  `comprador_cod` — via `_aplicar_filtros_cliente` ou filtro próprio (vencidos/leadtime/verbas/
  **desempenho**). Exceções legítimas: `conferencia` e `vazias` (grão é endereço, não tem
  comprador). Gate: `tests/test_email_comprador.py`.

---

## 🔒 RBAC do Comercial (inalterado pela fusão)

Duas réguas: por **VENDA** (`aplicar_rbac_dax()` injeta `CODUSUR`/`CODSUPERVISOR IN {...}` no DAX —
Dashboard/Vendedores/agregados) e por **CADASTRO** (`_carteira_no_escopo()` recorta em Python por
`PCCLIENT.CODUSUR1` — Carteira/Categorias/Mix/Tendências, com números totais). Metas rodam no dataset
META por `CODUSUR` (`_metas_escopo_codusur()`). Supervisor pode ter várias áreas (`codsupervisores`).

## 📐 Alinhamento RCA
```
Receita Líquida = VENDA BRUTA(DTSAIDA) − TOTAL DEVOLUCAO(DTENT) − TOTAL DEVOLUCAO AVULSA(DTENT)
Lucro Total     = Receita Líquida − (CUSTO TOTAL − CUSTO DEVOLUCAO − CUSTO DEVOLUCAO AVULSA)
```
Devolução por **DTENT** (dia que entrou no estoque). Validado: Sup AFONSO ES-SUL Abr/26 bate centavo.

---

## 🗂 Endpoints (o que a fusão acrescentou)

- **Acesso/tema:** `GET /api/me` (devolve `areas`, `modulos`, `tema`, `codcomprador`) ·
  `PUT /api/me/area-padrao` · `PUT /api/me/tema` · `GET /portal`
- **Compras (blueprint):** tudo sob `/estoque/...` — `/estoque/`, `/estoque/api/snapshot`,
  `/estoque/api/filtros`, `/estoque/api/orcamento`, `/estoque/api/export/<view>.{csv,xlsx,pdf}`,
  `/estoque/api/pedidos`, `/estoque/api/fornecedores_extra` (ciclo + verba, lazy), etc.
- **Melhorias do Comercial (09/2026):** `GET /api/carteira/positivacao-abc` (card por classe; mesmos
  filtros da tabela; `?classe=` também filtra `/api/carteira/clientes`) · `GET /recuperacao` ·
  `GET /api/recuperacao?mes=&supervisor=&vendedor=` · `GET /api/recuperacao/listas[?tipo=risco|recuperados]`
  · `GET /api/recuperacao/listas/csv` · `GET|PUT /api/admin/config/recuperacao` (inativo/perdido) ·
  `GET /performance` · `GET /api/performance` · `GET|PUT /api/admin/performance/pesos`.
- **Curva ABC (Comercial):** `GET /abc` · `GET /api/abc` (curva do escopo + resumo + régua +
  `periodo` + `amostra_ok`) · `GET /api/abc/{csv,pdf}` (honra `classe`/`codepto`/`codfornec`/`busca`
  da tela) · `GET /api/abc/produto/<codprod>` (série mensal 12m + vendedores na janela). Todos
  aceitam `?periodo=12m|6m|3m|mes_atual`. Escopo: `?supervisor=`/`?vendedor=` para admin/viewer
  (empresa) e para supervisor (só dentro das áreas dele); `?codcli=` para todo papel (restringe,
  somado ao RBAC).
- **Performance:** `GET /estoque/api/nota` (ranking + matriz dos 5 indicadores + a régua
  serializada) · `GET /estoque/api/nota/serie?comprador_cod=` (só os 3 indicadores que saem da
  foto) · `GET|PUT /api/admin/metas-margem` (no app principal, `@admin_required`).
- **Agente de IA (Compras):** `GET /estoque/api/ia/status` (os 3 estados; **200 sempre**, é a
  sonda do boot) · `GET /estoque/api/ia/contexto` (contexto + sugestões — é aqui que se AUDITA o
  que o modelo recebeu) · `POST /estoque/api/ia/chat` (SSE).
  ⚠️ Os dois últimos: **404** com o módulo desligado (não existe) e **402** com o módulo ligado
  sem chave (existe, não contratado). São "nãos" diferentes de propósito.
- **Admin:** `POST /api/admin/users/<id>/desbloquear` · `GET /api/_internal/compradores-map` ·
  `GET /api/_internal/relatorios-estoque` · `POST /api/admin/enviar-relatorio/<id>?tipo=compras`
- (Os endpoints do Comercial — dashboard, carteira, vendedores, categorias, mix, tendências, metas —
  seguem iguais; ver seções acima.)

---

## ⚠️ Armadilhas para quem for editar (leia antes de mexer)

1. **`init_db.py` é OBRIGATÓRIO** após qualquer deploy que mexa no schema — o `SELECT` do login inclui
   as colunas novas; sem a migration, o login quebra. É idempotente (`ADD COLUMN IF NOT EXISTS`).
2. **`SECRET_KEY` em produção** — sem ela o app não inicia (proposital). 1º lugar a checar se o
   serviço fica reiniciando.
3. **`chart-tema.js` depois do `tema.css`** no `<head>` (senão gráficos com grade escura no claro).
4. **URLs do `estoque.js` são absolutas com `/estoque/...`** — nunca `/api/...` (cairia no Comercial → 404).
5. **Checagem de API usa `'/api/' in path`, não `startswith`** — por causa de `/estoque/api/...`.
6. **Não editar `MultpelEstoque/`** (repo congelado) nem publicar em `:latest` sem intenção.
7. **Falhas pré-existentes — nenhuma é regressão** (medido em 08/12/2026 numa máquina Windows:
   rodada cheia **1.517 passam / 10 falham / 3 erros**). Numa worktree limpa do HEAD falham as
   mesmas **8**: **3 por fixture de data** (radar/mix/cohort); o
   `test_endpoints_gerencial.py::test_supervisor_ve_apenas_suas_areas`, cuja fixture tem venda em
   2025-11-05 e saiu da janela de 365 dias; o
   `test_estoque_por_filial.py::test_item_em_RUPTURA_tem_cobertura_zero_e_nao_infinita`, que lê o
   "∞" do Node na codificação do console do Windows (ambiente, não código); e **3 que precisam do
   pacote `openai`** (`test_ia_comercial::test_chat_com_consulta_e_teto_de_3` e os 2 do
   `test_ia_timeout.py`) — o `.venv` local não o tem instalado. As outras 5 falhas/erros da rodada
   cheia **passam isoladas** (acoplamento entre testes, ver abaixo).
   Medição anterior (06/11/2026): 1.407 passam / 4 falham.
   ⚠️ **Antes de acusar um teste de novo, rode-o ISOLADO e depois com `git stash`.** Em 09/2026 o
   `test_carteira_export_nome::test_pdf_quatro_filtros_concatenam` falhou numa rodada cheia,
   passou isolado nas duas árvores e **sumiu na rodada seguinte, sem nenhuma mudança** — é o
   acoplamento entre testes que esta seção já descreve, não defeito. Falha que muda de lugar é
   sintoma de ambiente; falha que fica é regressão.
   O baseline antigo (09/2026) era **968 passam / 5 falham**. As 2 do `test_provider_estoque` que constavam aqui
   como dependência de ambiente eram, na verdade, o bug de ancoragem de data (armadilha nº 17).
8. **Verificação visual de tema não confia em captura** das telas de dados (Power BI muda o conteúdo
   entre capturas) — comparar cor computada (`getComputedStyle`), não pixels.
9. **Base nova ganha `areas=["comercial"]` por default** — libere `compras` no Admin (ou via UPDATE),
   pessoa a pessoa.

### Cuidados da multi-fonte (produtização)
10. **Toda mudança nova fica atrás de `if CONFIG['data_source']=='postgres'`** — **nunca** altere o
    caminho DAX no default. A Multpel (`powerbi+cliente`) tem que sair **idêntica**; a prova é o
    baseline de pytest (roda o caminho powerbi mockado) + a amostra **centavo-a-centavo** no BI real.
11. **A rede de segurança (`execute_dax`/`_execute` levantam em postgres) NÃO se remove** — é o que
    impede **vazar dado real** por um endpoint esquecido. E **"Fase X completa" só depois de um SWEEP
    HTTP de TODOS os endpoints em modo BD** (não só das telas principais): foi assim que se achou 10
    endpoints comerciais sem branch. Ver gate `test_comercial_endpoints_sweep_modo_postgres`.
12. **Segredo: NUNCA commitar `.env` nem colar o `POWERBI_CLIENT_SECRET`.** Se exposto → rotacionar no
    Azure AD. `.dockerignore` já exclui `.env` da imagem. **A demo NÃO leva credencial Power BI** (de propósito).
13. **`seed_metas_demo.py` escreve no auth DB** — trava: exige `DEMO_SEED=1` e **recusa `multpel_db`**
    (produção). Não semear meta sintética na produção por acidente.
14. **`.sh` sempre em LF** (`.gitattributes`) — bash no Linux quebra com CRLF (quebraria o `bootstrap_demo.sh` da demo).
15. **Depois de patchar dado da demo ao vivo, `_R.flushall()`** — o Redis cacheia entre restarts (ex.:
    ranking com `tipovend` antigo). O `bootstrap_demo.sh` já faz isso ao fim do seed.
16. **Risco de contrato em Compras é loader→core**, não frontend: o SQL do provider tem que devolver
    as MESMAS chaves que o `core.py` lê (as que o `clean_rows` encurta: `PCEST[QTBLOQUEADA]→qtbloq`,
    `QTVENDMES1→giro_m1`). Chave errada → `core` lê `None` e a tela **zera em silêncio**.

### Cuidados da foto diária (aba Evolução)
17. **Em modo BD o "hoje" é ANCORADO NO DADO**, não no calendário (`_hoje()`). O Compras usava
    `date.today()` puro e, na demo de 18/08/2026, o fato terminava em 24/07 enquanto o relógio dizia
    18/08: TODA janela caía 25 dias à frente — venda do mês = R$ 0, meta do orçamento = 0,
    `dias_sem_venda` inflado (mais itens virando "parado") e o catálogo INTEIRO carimbado como curva
    C, porque a venda da janela era zero. Parecia ambiente; era o código perguntando pelo mês errado.
18. **Só se fotografa ESTADO, nunca EVENTO.** Estado é posição sobrescrita (saldo, ocupação do WMS,
    cadastro, pedido em aberto): some para sempre e só existe se alguém guardar. Evento é fato datado
    (baixa por validade, lançamento, venda, verba): fica no livro e se recalcula a qualquer momento.
    O par **validade × vencido** é o exemplo inteiro — mesma pergunta, respostas opostas. Fotografar
    evento cria uma 2ª cópia do que a contabilidade já tem, e no dia em que divergirem a errada é a
    nossa. Métrica de estado nova entra em **`historico._ESTADO_DO_DIA`** e mais nada (a tabela é
    `payload JSONB` com merge no upsert — sem migration).
19. **`estoque_foto_dia` é CACHE; `estoque_foto_estado` é dado PRIMÁRIO.** As duas têm a mesma forma
    e ficam lado a lado, e é justamente por isso que confundir é fácil. A primeira é rollup de
    `agregar` e o `rebuild_rollup` a joga fora de rotina; a segunda guarda o que não se refaz (a
    ocupação de ontem não existe no Winthor). Gravar estado no rollup faria um rebuild comum
    **apagar histórico irrecuperável, sem erro nenhum**.
20. **A foto viaja como TUPLA POSICIONAL** do `_SQL_CRU` até o `agregar`. Coluna nova entra em **três**
    lugares — o SELECT, o desempacotamento do `agregar` e o builder do `gravar_rollup` — senão todos
    os campos seguintes deslocam (valor vira giro) sem levantar erro. E suba o **`_ROLLUP_VERSAO`**:
    a checagem por chaves pega métrica NOVA, mas **não vê métrica que muda de significado**.
    Gate: `test_a_ordem_do_select_casa_com_o_agregar`.
21. **Percentual: copie a chave, não refaça a conta.** A foto guarda o `pct_ocupado` verbatim do
    `ocupacao_resumo` porque recalcular `ocupadas/posicoes*100` dava **84,0%** onde a aba Ocupação
    mostra **84,1%** (fração arredondada a 4 casas + `Intl` half-expand × `toFixed`). Mesmo dado,
    duas telas do mesmo painel discordando — é o defeito do card "Em risco" (789 SKUs no card × 791
    na lista) repetido. Regra: se o número já existe calculado em algum lugar, leia de lá.
22. **A foto sai 18h-22h porque o BI atualiza 7x/dia** (06:26 · 08:28 · 10:24 · 12:25 · 14:24 ·
    16:23 · **17:44** BRT). De manhã ela pegava o refresh das 06:26 — a posição ANTES de qualquer
    movimento, ou seja, o fechamento de ontem com a data de hoje. **Não devolva para a manhã** sem
    remedir o refresh history. A janela de 5 passagens não é redundância inútil: perder um dia é
    irrecuperável, e um deploy no minuto exato custaria a foto.
23. **Estado com grão de ITEM não vai no payload do estado** — vai em tabela própria, como os
    lotes (`estoque_foto_lote`). A regra 18 vale para ESCALAR por dia × unidade: o `_com_estado`
    despeja o payload inteiro em cada dia da série, e uma lista de 1.100 lotes no payload viraria
    megabytes na API da Evolução sem erro nenhum. Tabela própria também é dado PRIMÁRIO: o
    `rebuild_rollup` nunca a toca.

### Power BI do cliente: limite por consulta e atualização (medido em 06/11/2026)
24. **O dataset RCA tem teto de memória POR CONSULTA (~1,33 GB).** Em 06/11 o relatório do próprio
    cliente (VENDA RCA, jan–jul) parou com "Recursos Excedidos" (1.346 MB usados × 1.331 MB de
    limite). Pela API o erro volta como **HTTP 400** com `Resource Governance: This query uses more
    memory than the configured limit` — não é o corte calado de 15 MB (esse vem em
    `results[0].error` com HTTP 200). O `run_dax` levanta sem retry; loader com `try/except` degrada
    para vazio, ou seja, **a tela zera em silêncio** em vez de avisar.
    O que estoura é o **filtro de TABELA repetido por mês**: `ADDCOLUMNS(GENERATESERIES(1,7,1),
    CALCULATE([VENDA LIQUIDA], FILTER(FATURAMENTO_VENDAS, ... MONTH(...)=[Value])))` passou do teto
    em 8 s. A mesma pergunta com filtro de COLUNA (`SUMMARIZECOLUMNS(CALENDARIO[MES],
    FILTER(ALL(CALENDARIO[DATA]), ...))`) roda em 1 s e bate no centavo com o relatório do
    cliente. As `expr_venda_liquida_rca`/`expr_lucro_rca` usam `FILTER(FATURAMENTO_VENDAS,
    ...)` e estão folgadas para **um** período (1,5 s); **não as repita mês a mês dentro de uma
    consulta só** — quebre em uma consulta por mês ou agrupe por coluna. A medida mais cara do
    modelo é `[TICKET MEDIO]` (AVERAGEX linha a linha): 11,7 s sozinha em jan–jul, 17,9 s por RCA.
    A tabela de vendas cresce todo mês: o teto fica mais perto.
25. **A atualização das 06:00 BRT do dataset RCA falha às vezes, e não é defeito do app.** O RCA
    atualiza às 06:00, 12:00 e 15:00 BRT. A das 06:00 é a pesada (60–72 min contra ~25 das outras) e
    falhou em **3 de 7 dias** (31/10, 02/11 e 05/11/2026) com `ORA-01013: o usuário solicitou o
    cancelamento da operação atual` — a sessão Oracle é cancelada do lado do banco/gateway. Nesses
    dias o Comercial mostra até ~12:30 o dado das 15:00 da véspera. O dataset de Estoque não teve
    falha no mesmo período (24 de 24, ~14 min). **Dado velho de manhã: olhe o refresh history antes
    de suspeitar do app** (`GET .../datasets/<id>/refreshes?$top=1000`, campo
    `serviceExceptionJson`; a API só guarda as últimas ~20 do RCA). A correção é do lado do cliente:
    tempo-limite do gateway/perfil Oracle, horário que não bata com rotina noturna do Winthor, ou
    atualização incremental.

---

## 📜 Histórico

Pré-fusão (Comercial): Ondas A–N (auth, RFM, dashboards, drill, RCA alignment, supervisor multi-área,
módulo Metas). Detalhe em `_PROGRESSO.md` (não versionado) e no histórico git.

**Fusão Comercial + Compras** (branch `feat/fusao-estoque`): blueprint `/estoque`; modelo de acesso
por área; portal + seletor + cabeçalho único; Admin com acesso/comprador/relatórios; email de Compras
(16 relatórios); segurança do login (bloqueio + SECRET_KEY + cookie); modularidade (`MODULOS`); tema
claro/escuro (paleta única, WCAG, toggle+persistência, marca que troca). Verificado por navegador
(Playwright) + `pytest`.

**Produtização multi-fonte** (branch `feat/multi-fonte`): app roda de Power BI **ou** Postgres com o
mesmo código (`DATA_SOURCE`/`MEDIDAS`), providers `provider_sql.py`/`estoque/provider_sql.py`
espelhando o DAX (Comercial + Compras + drills + exports), reconstrução das medidas RCA
(`medidas_dax.py`), rede de segurança contra vazamento, base sintética `joga_demo` + stack DEMO
auto-contida. Zero regressão na Multpel **provada centavo-a-centavo** no BI real (antes×depois idêntico);
2 sweeps HTTP (100% dos endpoints branchados); baseline 293 testes.

**Carteira por praça** (09/2026): gráfico UF→cidade ao lado da rosca RFM, do mesmo conjunto filtrado; rosca desceu para baixo dos filtros.

**Curva ABC por time** (09/2026): aba nova no Comercial — o pedido era "filtro de time no Estoque" e a
medição no BI mostrou por que não (estoque sem dono, snapshot ≠ fato) e por que sim (17–40% dos produtos
mudam de classe por time). Fase 1 = curva do escopo com RBAC existente; fase 2 (comparativo com a
empresa, admin) aguarda o diretor. Motor `curva_abc.py`, 21 testes.
**Curva ABC: período + margem + filtro do supervisor** (17/09/2026): seletor 12/6/3 meses/mês atual
(a curva é da janela), margem lucro÷venda líquida por item e por classe, e o supervisor passa a
estreitar o próprio escopo (time/RCA dele). 30 testes.

**Foto diária virou medição de verdade** (08/2026, `4a5e09e` + `841e8e9`): o horário saiu de 6h-12h
para **18h-22h** (o BI atualiza 7x/dia e a última é 17:44 — de manhã a foto gravava o fechamento de
ontem com a data de hoje); nasceu a watchlist **"Em desaceleração"** como alternativa a derrubar o
piso do capital parado de 60 para 20 dias (a faixa 20-59 é 100% curva C); e a foto passou a guardar
**estado do dia** — ocupação do WMS, qualidade de cadastro, risco de vencimento, pedidos em aberto
e avaria — em `estoque_foto_estado`, separada do rollup de propósito. `n_rup_sem_prov` e a coluna
"Vencido R$" entraram **com histórico** (a primeira porque os ingredientes já estavam gravados; a
segunda porque vem do livro, não da foto). `_ROLLUP_VERSAO` → 4.

---

## 📄 Licença / Suporte
Privado. Uso interno Multpel + parceiros JOGA autorizados.
Logs: `docker service logs painel-teste_painel-app --tail 200` · Health: `/health` (lista módulos).
