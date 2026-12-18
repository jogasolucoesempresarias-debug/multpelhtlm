# Manual do módulo NEGOCIAÇÃO — JOGA Analytics

**Para quem compra e para quem aprova.** Este manual explica as quatro telas do grupo
**Negociação** (dentro de Gestão de Estoque), na ordem em que o trabalho acontece: registrar a
conversa com o fornecedor, pedir e dar o aval, cotar com vários fornecedores, fechar, conferir no
ERP e planejar o recebimento.

> O módulo é opcional: só aparece na empresa que o contratou. Quem não tem acesso ao Gestão de
> Estoque não vê o grupo.

---

## 1. Quem faz o quê

| Papel | Quem é | O que vê e faz |
|---|---|---|
| **Comprador** | quem negocia com o fornecedor | registra, edita e fecha as **suas** negociações; pede aval; monta cotações; vê o próprio orçamento e alçada |
| **Gestor de compras** | quem acompanha todos os compradores (gerente/diretor de compras; o administrador também é) | vê **tudo**; libera, pede para renegociar ou encerra; define orçamento, alçada e capacidade de recebimento |
| **Somente leitura** | quem só acompanha | vê, não altera |

Quem é gestor é marcado no cadastro do usuário ("Gestor de compras"). O comprador de cada
usuário é o código de comprador do ERP.

---

## 2. As quatro telas

| Tela | Para quê |
|---|---|
| **Painel do gestor** (o comprador vê "Meu mês") | quanto ainda dá para comprar no mês, o que precisa de decisão, entregas dos próximos 14 dias, resultado do time |
| **Negociações** | a lista de tudo o que foi conversado, com a situação de cada uma |
| **Cotações** | pedir preço a vários fornecedores por um link e comparar lado a lado |
| **Conferência com o ERP** | o que foi fechado aqui apareceu no ERP como combinado? Pedido e verba |

---

## 3. Registrar uma negociação

**Negociações → ＋ Nova negociação.**

1. **Escolha o fornecedor**: digite parte do nome ou o código e tecle **Enter**.
2. A tela traz **todos os produtos dele**, com estoque, cobertura (dias), pedido em aberto,
   sugestão de compra, último custo e preço de venda. O que está zerado ou com pouca cobertura vem
   primeiro.
3. Digite **as caixas** e o **custo unitário negociado** só nos produtos que negociou. O custo
   começa no da última compra; troque pelo novo.
   - Clique no número da **Sugestão** para usar a sugestão de compra.
   - "Fica com" mostra a cobertura depois que a compra chegar. Mais de 4 meses fica em vermelho.
4. Preencha o resto: **tipo** (pedido regular, encarte, oportunidade, campanha, cotação),
   **entrega prevista**, **onde entregar** (quando a empresa tem mais de uma loja ou depósito), até
   quando o fornecedor deve responder, a **verba** que ele prometeu (valor, para quê, vencimento),
   o que ele pede em troca e uma observação.
5. **Salvar.** A negociação fica "Em conversa".

**Teclado:** tudo se faz sem o mouse.

| Tecla | O que faz |
|---|---|
| **Enter** (em caixas ou custo) | vai para as caixas do próximo produto |
| **Tab** | caixas → custo → próximo produto |
| **Ctrl+Enter** | salva |
| **Esc** | fecha (pergunta antes se houver algo digitado) |

**Números do jeito brasileiro:** `7,70`, `1.234,56` e `60.000` são aceitos.

**A quantidade é guardada em unidades.** A caixa é só o jeito de digitar: 6 caixas de 20 = 120
unidades. É o que vai para o pedido de compra.

**Rascunho:** se fechar sem salvar, o que foi digitado fica guardado neste navegador e volta na
próxima vez.

### 3.1 O quadro "O que esta compra muda"

Ao lado dos produtos, atualizado a cada número digitado:

- **valor com impostos** e **mercadoria**;
- **contra a última compra**: economia (verde) ou quanto a mais (vermelho);
- **margem prevista**: custo negociado contra o preço de venda atual;
- **orçamento livre do comprador depois** desta compra, já descontando o que ele comprou no mês e
  as outras negociações em aberto;
- **alçada do comprador**;
- avisos: produto que **já está em outra negociação** (fechar as duas pode dobrar a compra),
  produto que fica com estoque demais, entrega pedida antes do prazo que o fornecedor costuma
  levar e **dia de recebimento cheio** (ver §8).

### 3.2 Prazo do fornecedor

No topo do formulário: **"costuma levar 10 dias (6 pedidos); promete 6: atrasa 4"**. O número vem
do histórico real de pedidos e entradas, não do cadastro. Sem histórico suficiente, vale o prazo do
cadastro. A data de entrega já vem sugerida por esse prazo.

---

## 4. Aval do gestor: alçada e orçamento

A negociação **vai sozinha para o gestor** quando:

- passa da **alçada do comprador** (o valor máximo que ele fecha sozinho por negociação); ou
- **estoura o orçamento do mês** dele, contando o que já comprou e as outras negociações em aberto.

Abaixo disso, o comprador fecha sozinho. O botão de salvar avisa: "Salvar e enviar ao gestor". O
comprador também pode pedir aval mesmo dentro da alçada ("Salvar e pedir aval").

**O gestor decide** no Painel ("Precisa de você") ou no detalhe da negociação:

| Ação | O que acontece |
|---|---|
| **Liberar** | o comprador pode fechar. Vale para o valor liberado: se ele aumentar a compra depois, volta para o gestor |
| **Pedir para renegociar** | volta para o comprador com a orientação escrita na conversa (obrigatória) |
| **Não fechou** | encerra, com o motivo |

Tudo fica na **conversa** da negociação, com quem fez e quando.

---

## 5. Situações de uma negociação

| Situação | Quer dizer |
|---|---|
| **Em conversa** | registrada, ainda negociando |
| **Esperando fornecedor** | a bola está com o fornecedor |
| **Esperando gestor** | precisa do aval |
| **Liberada pelo gestor** | pode fechar |
| **Fechada** | virou compra |
| **Não fechou** | encerrada sem compra, com o motivo (preço, prazo, volume, pagamento…) |

"Resposta até" em vermelho = o fornecedor não respondeu no prazo combinado.

---

## 6. Fechar negócio

No detalhe: **Fechar negócio** abre o **pedido de compra já preenchido** com os produtos,
quantidades e custos negociados. Confira e lance como qualquer pedido da plataforma. "Fechar sem
gerar pedido" existe para quando o pedido foi feito direto no ERP.

---

## 7. Cotações

**Cotações → ＋ Nova cotação.**

1. Escolha os **produtos** e as quantidades.
2. Escolha os **fornecedores** e o prazo de resposta.
3. **Criar.** Cada fornecedor recebe um **link próprio**: copie e mande por WhatsApp ou e-mail.
4. O fornecedor abre o link no celular, **sem login**, vê só os produtos desta cotação e digita os
   preços. Pode corrigir até o prazo.
5. Os preços caem na tela, **lado a lado**, com o melhor preço de cada produto destacado, o total de
   cada fornecedor e quanto daria comprando cada item pelo melhor preço.
6. **Negociar com ele** (o fornecedor) ou **Negociar** (um item) abre o registro de negociação já
   preenchido.

Recebeu um preço por telefone ou WhatsApp? Use **Digitar preços** no fornecedor: fica marcado como
digitado por você. **Cancelar link** desliga o link na hora; **Novo link** gera outro. O link para
de funcionar sozinho no prazo da cotação.

---

## 8. Entregas e capacidade de recebimento

O Painel mostra os **próximos 14 dias de cada loja/depósito**: quantas entregas estão previstas
em cada dia contra quantas o lugar consegue receber.

- Conta como entrega: **pedido em aberto no ERP** (na data prevista), **negociação fechada cujo
  pedido ainda não apareceu no ERP** e, à parte, **negociação em andamento** com data marcada.
- **Vários pedidos do mesmo fornecedor no mesmo dia = uma entrega** (vem no mesmo caminhão).
- Cores: verde com vaga · amarelo no limite · vermelho acima da capacidade · apagado = não recebe.
- **Clique num dia** para ver quem entrega. O comprador vê o nome de todos, mas o valor só das
  compras dele.
- **Pedidos atrasados** (previsão vencida há até 30 dias) não têm dia: podem chegar a qualquer hora.
  Os vencidos há mais tempo aparecem à parte: quase sempre é pedido que ficou aberto no ERP e
  precisa ser conferido.

**No formulário**, ao escolher a data e o lugar, a tela avisa se o dia está **cheio** ou se o lugar
**não recebe** naquele dia, e oferece o **próximo dia com vaga** (botão **Usar**). Se o fornecedor
já entrega naquele dia, não ocupa vaga nova.

**O gestor configura**, no final do bloco de entregas: quantas entregas por dia cada lugar recebe
(vazio = sem limite) e os dias da semana sem recebimento.

---

## 9. Conferência com o ERP

O ERP não sabe o número da negociação. Por isso a tela **procura** o pedido e a verba que
correspondem a cada negociação fechada e diz se a ligação é certa ou **provável**.

**Pedido provável:** mesmo fornecedor, emitido de 2 dias antes a 15 dias depois do fechamento, com
pelo menos metade dos produtos negociados. Se não for esse, clique **"Não é este"**; a tela procura
outro. Se for, **"É este"**. Pedido lançado pela própria plataforma é ligado com certeza.

O que a tela aponta:

| Na tabela | No detalhe da negociação | Quer dizer |
|---|---|---|
| **Confirmado / Provável** | Pedido confirmado / provável | apareceu como negociado |
| **Diferente** | Pedido diferente do negociado | quantidade ou preço acima, produto que faltou, ou nota acima do total negociado, com o valor em R$ |
| **Aguardando** | Aguardando o pedido no ERP | fechada há até 15 dias, pedido ainda não lançado |
| **Sem pedido** | Sem pedido no ERP | fechada há mais de 15 dias e nada no ERP |
| Verba: **Lançada / A lançar / Vencida** | Verba lançada / a lançar / vencida e não lançada | a verba prometida apareceu no ERP, ainda está no prazo, ou venceu sem ser lançada |

Notas:

- **Produto a mais no pedido não é erro**: é normal negociar alguns itens e pedir outros no mesmo
  pedido. A tela só informa.
- O ERP não guarda o preço unitário no item do pedido. O preço é conferido pelo IPI do item ou,
  sem IPI, pelo total da nota quando o pedido tem exatamente os produtos negociados. Fora disso a
  tela diz "preço não conferível".
- **Pedidos do ERP sem negociação registrada** (últimos 30 dias): mostra quanto da compra ainda passa
  por fora do registro.

Os problemas também aparecem no **"Precisa de você"** do Painel.

---

## 10. Painel do gestor

De cima para baixo:

1. **Quanto ainda dá para comprar este mês**: orçamento, comprado, em negociação e livre (a
   barra fica vermelha no que passa do orçamento).
2. **Precisa de você**, do maior valor para o menor: aval pendente, comprador que vai estourar o
   orçamento, fornecedor que não respondeu, liberada e não fechada há dias, mesmo produto em duas
   negociações, pedido diferente do negociado, fechada sem pedido, verba vencida, dia de
   recebimento lotado. Clique para abrir.
3. **Por comprador**: orçamento e situação de cada um.
4. **Entregas previstas** (§8).
5. **O que o time negociou** no período: registradas, fechadas, economia contra a última compra,
   verba conquistada, por que não fecharam e o resultado de cada comprador.
6. **Compradores: orçamento do mês e alçada**: o gestor ajusta aqui. Há uma alçada padrão para
   quem não tem a sua e a opção "sem limite". Toda mudança fica registrada.

**Orçamento do mês**, conforme a empresa:

- **automático**: 65% da venda dos últimos 30 dias de cada comprador;
- **definido pelo gestor**: o valor que o gestor lança para cada comprador ("Copiar orçamento do
  mês passado" preenche quem ainda não tem).

A aba **Orçamento** do Gestão de Estoque mostra o mesmo número.

---

## 11. Dúvidas comuns

**A negociação foi para o gestor e eu não pedi.** Passou da sua alçada ou do seu orçamento do mês.
O quadro "O que esta compra muda" diz qual dos dois.

**Fechei, mas a Conferência diz "Sem pedido no ERP".** O pedido não foi lançado ou foi lançado
para outro fornecedor. Se foi lançado e a tela não achou, abra a negociação: se aparecer outro pedido,
confirme com "É este".

**A tela achou o pedido errado.** Clique "Não é este". Ela não volta a sugerir aquele pedido.

**O fornecedor diz que o link não abre.** O prazo da cotação passou ou o link foi revogado. Gere um
link novo na cotação.

**O dia aparece cheio, mas sei que cabe.** A capacidade é a que o gestor configurou. O aviso não
impede salvar: é para decidir sabendo.

**"Conferência indisponível" / "Indisponível agora".** O ERP não respondeu. A tela não mostra
nada em vez de mostrar errado. Tente em alguns minutos.
