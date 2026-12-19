# Manual do módulo AGENDAMENTO DE RECEBIMENTO — JOGA Analytics

O fornecedor marca o horário, o recebimento vê o dia montado e a portaria registra o que aconteceu. Leia só a parte de
quem você é:

| Você é | Leia |
|---|---|
| Porteiro ou conferente | §1 |
| Recebimento (monta a agenda) | §2 e §3 |
| Comprador | §4 |
| Gestor | §5 e §6 |
| Fornecedor, representante ou transportadora | §7 |

---

## 1. Portaria

A tela mostra os caminhões de hoje na ordem do horário. **Cada cartão tem um botão só: o do próximo passo.**

1. O caminhão chegou: toque em **Chegou**. Para achar o cartão, digite a placa, o nome ou o código do motorista, ou toque
   em **Ler QR** e aponte para o celular dele.
2. Vai descarregar: toque na **doca**. A sugerida aparece destacada.
3. Terminou: **Descarregou**.
4. Pode ir embora: **Liberar**.

| Aconteceu | Faça |
|---|---|
| Toquei errado | **Desfazer**, que aparece embaixo por 5 segundos |
| Chegou sem horário marcado | **＋ Chegou sem agendamento** |
| Não vai ser recebido | **Recusar** e escolha o motivo |
| Cartão diz "Esperando o comprador" | a entrega vai menor que o pedido e o comprador não respondeu. Registre a chegada e avise o recebimento |
| Cartão diz "nota diferente do pedido" | confira com atenção na doca. O sistema não bloqueia a descarga |
| Caiu a internet | continue usando. Os toques ficam guardados com a hora certa e são enviados quando a rede voltar. A tela avisa quantos faltam enviar |

Quem não chega até 30 minutos depois do horário vira "não compareceu" sozinho (o gestor pode mudar esse tempo). Se
chegar depois, o botão **Chegou** continua ali.

---

## 2. Agenda

- A faixa de cima mostra os próximos 7 dias e quanto de cada um já está tomado.
- A grade mostra as **docas** e as horas. ✓ é nota igual ao pedido, ⚠ é nota diferente, e tracejado é entrega esperando o
  comprador. Um número vermelho antes do nome é a nota de entrega de um fornecedor que costuma dar trabalho.
- **Arraste** o bloco com o mouse para trocar de horário ou de doca. No tablet, toque no bloco e use **Mudar horário**.
  O fornecedor cadastrado no portal é avisado por e-mail.
- **Pede ação**: o que precisa de decisão. O recebimento vê tudo; quem decide é o comprador ou o gestor.
- **Pedidos sem agendamento**: o que chega nos próximos dias e ainda não tem horário. **Link** copia o endereço para
  o fornecedor marcar sozinho; **Agendar** marca por ele.

Ao cancelar, o sistema pergunta **quem pediu**. Só o cancelamento do fornecedor em cima da hora pesa na nota dele.

---

## 3. Como o fornecedor passa a marcar sozinho

**Pelo link (mais rápido).** Na Agenda, clique em **Link**, ou em **Fornecedores → nome → Copiar o link**. Cole no
WhatsApp dele. Mande uma vez: é sempre o mesmo link, e ele pode repassar à transportadora.

- **Gerar outro**: o link antigo deixa de funcionar. Use se foi parar em mãos erradas.
- **Desligar**: ninguém mais marca por ele.

**Pelo portal, com e-mail.** O gestor ou o comprador, em **Fornecedores → nome**, cadastra o e-mail em "Quem entra pelo portal". A vantagem é que
ele recebe aviso por e-mail quando algo muda.

O fornecedor só vê os horários em que a carga dele cabe, e só até a antecedência mínima (24 horas, se ninguém mudou).

---

## 4. Comprador: entrega menor e nota diferente

Aparecem no topo do **"Precisa de você"**, na Negociação. Não é preciso abrir o Agendamento.

**O fornecedor quer entregar menos que o pedido.** O horário fica guardado até você responder:

- **Aceitar a entrega menor**: o horário é confirmado.
- **Esperar completar**: o horário é liberado e o fornecedor marca de novo quando tiver tudo.

**A nota está diferente do pedido.** A tela mostra cada diferença: quantidade, preço, produto que falta ou que sobra. O
fornecedor já foi avisado. Combine com ele antes de o caminhão chegar e clique em **Estou ciente**.

"Não deu para reconhecer no cadastro" não é acusação: o produto da nota não foi achado pelo código nem pela descrição.

Ao registrar uma negociação, a **nota de entrega** do fornecedor aparece ao lado do prazo dele.

---

## 5. Fornecedores: a nota de entrega

De 0 a 100, pelas entregas dos últimos 90 dias. Clique no nome para ver de onde veio cada ponto.

| O que conta | Peso |
|---|---|
| Chega no horário | 35 |
| Comparece (faltas e cancelamentos em cima da hora) | 25 |
| Nota igual ao pedido | 20 |
| Manda o pedido completo | 10 |
| Descarrega no tempo previsto | 10 |

- Verde a partir de 80, amarela de 60 a 79, vermelha abaixo de 60.
- Com menos de 3 entregas não há nota.
- O que não tem informação sai da conta, e o peso se divide entre os outros. Exemplo: nenhuma nota fiscal conferida.

**E nós, cumprimos a agenda?** No fim da tela está a espera de quem chegou **no horário**. O gráfico mostra em que hora
a doca não dá conta: marque menos caminhões nela.

---

## 6. Configuração

- **Docas e horário** de cada loja. A tela calcula quantos caminhões cabem.
- **Tempo de descarga**: fixo por caminhão mais minutos por palete. Depois de 10 descargas de um tipo, a tela mostra
  o que a Portaria **mediu**. Clique em **usar** e salve.
- **Folga**: parte do dia guardada para imprevisto. Só o recebimento usa.
- **Antecedência mínima** e **tolerância de atraso**.

Com a Negociação ligada, a capacidade de entregas que ela mostra vem daqui.

**Nota fiscal.** Se o sistema lê o banco do ERP, as notas que ele já baixou aparecem sozinhas. Se não lê, o fornecedor
anexa o XML pelo link, ou o recebimento anexa no detalhe da entrega. O arquivo não fica guardado, só o resumo.

**Dados do motorista.** Só a placa é guardada, e é apagada depois de 180 dias.

---

## 7. Fornecedor: como marcar

1. Abra o link que o mercado mandou, ou entre no portal com o seu e-mail (no portal, aba **Pedidos**).
2. Toque em **Marcar entrega** e escolha o pedido. Pode juntar pedidos da mesma loja.
3. Vai tudo? **Continuar**. Vai menos? Toque em **Vou mandar menos** e mude as quantidades.
4. Diga a carga e escolha o horário. Só aparecem os que cabem.
5. **Confirmar.** Mande o **passe do motorista** para quem vai dirigir: ele mostra o QR na portaria.

Pelo mesmo link você troca o horário, cancela, anexa o XML da nota e acompanha a entrega. Faltando menos que a
antecedência mínima, fale com o recebimento.

---

## 8. Dúvidas comuns

**O fornecedor diz que o link não abre.** Alguém gerou outro ou desligou. Copie o link de novo e mande.

**Não aparece o horário que o fornecedor quer.** A carga dele não cabe, o dia já chegou no limite ou falta menos que a
antecedência mínima. O recebimento pode marcar como **encaixe**.

**O pedido não aparece para o fornecedor.** Já foi entregue, já tem horário ou a previsão venceu há mais de 60 dias. Ele
pode usar "Meu pedido não está na lista" e escrever o número.

**A nota não apareceu.** O ERP ainda não baixou, ou a nota não traz o número do pedido e os produtos não batem. Anexe o XML.
