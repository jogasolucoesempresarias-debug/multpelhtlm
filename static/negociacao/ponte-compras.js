'use strict';
/* Ponte do botão "Cotar" do Abastecimento (Gestão de Estoque) para o módulo Negociação.
   Entra na página do Compras só quando a Negociação está ligada E a pessoa tem a área dela
   (`estoque/routes.index`). O estoque.js mostra o botão só se esta função existir.
   Leva os itens da sugestão (em unidades) e abre a cotação nova na página da Negociação. */
window.ABAST_COTAR = gr => {
  const itens = (gr.itens || []).filter(it => (+it.qtd || 0) > 0)
    .map(it => ({ codprod: it.codprod, descricao: it.descricao, qtunitcx: it.qtunitcx, qt_un: +it.qtd }));
  try { sessionStorage.setItem('joga:neg:cotar', JSON.stringify({ itens, em: Date.now() })); } catch (e) { /* segue sem os itens */ }
  location.href = '/negociacao/#neg_cotacoes';
};
