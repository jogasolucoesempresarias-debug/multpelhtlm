'use strict';
/* ═══════════════════════ Módulo Negociação — tela ═══════════════════════
   Arquivo PRÓPRIO, injetado pelo servidor na página do Compras só quando o módulo está ligado
   (`estoque/routes.index`). Carrega ANTES do estoque.js porque precisa:
     1. pôr o grupo "Negociação", as abas e as seções no DOM — o estoque.js liga o clique das abas
        e o joga-header monta o menu lateral lendo essas abas no boot;
     2. deixar `window.NAV_EXTRA` (o grupo) e `window.VIEWS_EXTRA` (quem desenha cada aba), que o
        estoque.js consulta.
   As funções de desenho só rodam depois, quando o estoque.js já definiu `$`, `esc`, `getJSON`.
   Na instância sem o módulo (a Multpel) este arquivo nem é pedido. */
(function () {
  const ABAS = [
    ['neg_painel', 'Painel do gestor'],
    ['neg_lista', 'Negociações'],
    ['neg_cotacoes', 'Cotações'],
  ];

  function montarDom() {
    const grupos = document.getElementById('navgroups');
    const tabs = document.getElementById('tabs');
    const ancora = document.getElementById('v-cockpit');
    if (!grupos || !tabs || !ancora) return false;
    const g = document.createElement('div');
    g.className = 'navgroup';
    g.dataset.group = 'negociacao';
    g.textContent = 'Negociação';
    grupos.appendChild(g);
    ABAS.forEach(([view, rotulo]) => {
      const t = document.createElement('div');
      t.className = 'tab';
      t.dataset.view = view;
      t.dataset.group = 'negociacao';
      t.textContent = rotulo;
      tabs.appendChild(t);
      const s = document.createElement('section');
      s.className = 'view neg-view';
      s.id = 'v-' + view;
      ancora.parentNode.appendChild(s);
    });
    return true;
  }

  if (!montarDom()) return;   // página sem a estrutura esperada: não quebra o painel
  window.NAV_EXTRA = { negociacao: ABAS.map(a => a[0]) };

  const NEG = window.NEG = { ctx: null };

  async function contexto() {
    if (NEG.ctx) return NEG.ctx;
    const r = await getJSON('/negociacao/api/contexto');
    NEG.ctx = r;
    return r;
  }

  const PAPEL = { gestor: 'Gestor de compras', comprador: 'Comprador', leitura: 'Somente leitura' };

  /* Rodapé do menu: o cabeçalho escreve o papel GERAL do login (um gestor de compras costuma ser
     "viewer", e apareceria "Leitura"). Onde a Negociação existe, o papel que importa é o dela.
     O cabeçalho escreve depois do /api/me, numa ordem que não controlamos — por isso observa. */
  function papelNoRodape(rotulo) {
    const alvo = () => document.querySelector('.side-nav .papel');
    const aplica = () => { const el = alvo(); if (el && el.textContent !== '● ' + rotulo) el.textContent = '● ' + rotulo; };
    aplica();
    const el = alvo();
    if (el) new MutationObserver(aplica).observe(el, { childList: true, characterData: true, subtree: true });
  }
  document.addEventListener('DOMContentLoaded', () => {
    contexto().then(c => { if (c && PAPEL[c.papel] && c.papel !== 'leitura') papelNoRodape(PAPEL[c.papel]); })
              .catch(() => {});   // sem contexto o rodapé fica como o cabeçalho escreveu
  });

  // Fase 0: a estrutura está no ar; o conteúdo de cada aba entra nas próximas fases.
  function emBreve(view, titulo, texto) {
    return async function () {
      const el = $('#v-' + view);
      el.innerHTML = '<div class="empty">Carregando…</div>';
      try {
        const c = await contexto();
        el.innerHTML = `<div class="panel neg-breve">
          <h3>${esc(titulo)} <span class="neg-papel">${esc(PAPEL[c.papel] || c.papel)}</span></h3>
          <p class="muted">${esc(texto)}</p></div>`;
      } catch (e) {
        el.innerHTML = `<div class="empty">Não foi possível abrir a Negociação (${esc(e.message)}).</div>`;
      }
    };
  }

  window.VIEWS_EXTRA = {
    neg_painel: emBreve('neg_painel', 'Painel do gestor',
      'Quanto ainda dá para comprar no mês, o que está em negociação e o que precisa da sua decisão.'),
    neg_lista: emBreve('neg_lista', 'Negociações',
      'Registro da negociação a partir do fornecedor, com orçamento, cobertura e prazo à vista.'),
    neg_cotacoes: emBreve('neg_cotacoes', 'Cotações',
      'Cotação com link para o fornecedor responder pelo celular.'),
  };
})();
