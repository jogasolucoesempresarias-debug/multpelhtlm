'use strict';
/* Cabeçalho único do JOGA Analytics.

   Antes cada página trazia o próprio cabeçalho escrito à mão. Com 12 arquivos, eles
   divergiram: o Admin usava outra classe e não tinha `.brand` (o que deixou a página sem o
   seletor de área e sem caminho de volta), e 3 páginas simplesmente não tinham link de Admin.
   Aqui existe UMA definição do menu, então essa classe de bug deixa de ser possível.

   Dois modos, porque as áreas são legitimamente diferentes:
     • DONO    (Comercial e Administração) — renderiza a barra inteira.
     • ENXERTO (Compras) — a barra do módulo tem controles funcionais (Unidade, Comprador),
       então não é substituída: recebe só o seletor de área e o bloco de conta.

   O esqueleto é montado de forma SÍNCRONA, antes de qualquer script de página rodar. Os
   scripts das páginas escrevem em #userInfo dentro de try/catch com handler vazio — se o
   elemento não existisse no momento certo, o TypeError seria engolido e a inicialização da
   página morreria em silêncio. Só o que depende do usuário é preenchido depois do /api/me. */
(function () {
  const AREAS = {
    comercial: { rotulo: 'Comercial', href: '/', dica: 'Vendas, carteira e metas' },
    compras: { rotulo: 'Gestão de Estoque', href: '/estoque/', dica: 'Reposição, ruptura, validade e pedidos' },
    negociacao: { rotulo: 'Negociação', href: '/negociacao/', dica: 'Negociações, cotações e ofertas de fornecedores' },
    agendamento: { rotulo: 'Agendamento', href: '/agendamento/', dica: 'Agenda de recebimento e portaria' },
  };
  const ROTULO_ADMIN = 'Administração';

  // Menu lateral do COMERCIAL — fonte única, em grupos (mesmo desenho da plataforma da Sollis,
  // 12/2026). `exceto` esconde o item de certos perfis; `soAdmin` nasce oculto e só aparece depois
  // do /api/me confirmar admin. `comercial: false` = item administrativo, que não some quando a
  // pessoa não tem a área Comercial.
  // ⚠️ A página oculta de adoção NÃO entra aqui (gate do test_uso).
  const GRUPOS = [
    { nome: 'Vendas', itens: [
      { href: '/', rotulo: 'Dashboard', ic: '📊' },
      { href: '/metas', rotulo: 'Metas', ic: '🎯' },
      { href: '/carteira', rotulo: 'Carteira', ic: '👥' },
      { href: '/vendedores', rotulo: 'Vendedores', ic: '👔', exceto: ['vendedor'] },
      { href: '/performance', rotulo: 'Performance', ic: '🏆' },
    ] },
    { nome: 'Análises', itens: [
      { href: '/categorias', rotulo: 'Categorias', ic: '🗂️' },
      { href: '/abc', rotulo: 'Curva ABC', ic: '🔠' },
      { href: '/mix', rotulo: 'Mix', ic: '🧩' },
      { href: '/radar', rotulo: 'Radar', ic: '📡' },
      { href: '/tendencias', rotulo: 'Tendências', ic: '📈' },
    ] },
    { nome: 'Gestão da carteira', itens: [
      { href: '/gerencial', rotulo: 'Gerencial', ic: '🧭' },
      { href: '/recuperacao', rotulo: 'Recuperação', ic: '♻️' },
      { href: '/tratativas', rotulo: 'Tratativas', ic: '📝' },
      { href: '/evolucao', rotulo: 'Evolução', ic: '📅' },
    ] },
  ];
  const GRUPO_ADMIN = { nome: 'Administração', soAdmin: true, itens: [
    { href: '/admin', rotulo: 'Usuários e acessos', ic: '⚙️', comercial: false },
  ] };
  // Gestão de Estoque: os grupos e as abas saem da PRÓPRIA página (#navgroups/#tabs do
  // estoque/index.html), que segue sendo a fonte — aqui só o ícone de cada aba.
  const IC_ESTOQUE = {
    cockpit: '🎛️', gerencial: '🧭', meta_ruptura: '🎯', nota: '🏆', evolucao: '📅',
    reposicao: '🛒', estoque_zero: '⭕', plano: '🗓️', orcamento: '💰',
    ruptura: '📦', parado: '💤', validade: '⏳', vencidos: '🗑️', ruptura_comprador: '🚫', ocupacao: '🏬',
    desempenho: '📈', comprasvendas: '⚖️', fornecedores: '🏭', leadtime: '⏱️', verbas: '💵',
    abcxyz: '🔠', produtos: '🏷️', qualidade: '🧪',
    // módulo Negociação (só aparece onde ele está ligado)
    neg_painel: '📊', neg_lista: '🤝', neg_cotacoes: '📋', neg_ofertas: '🏷️', neg_conferencia: '🔎',
  };
  const CHAVE_RECOLHIDA = 'joga:nav:recolhida';

  const emCompras = () => location.pathname.startsWith('/estoque');
  const emAdmin = () => location.pathname === '/admin' || location.pathname.startsWith('/admin/');

  function localAtual() {
    if (emCompras()) return 'compras';
    if (location.pathname.startsWith('/agendamento')) return 'agendamento';
    if (location.pathname.startsWith('/negociacao')) return 'negociacao';
    if (emAdmin()) return 'admin';
    return 'comercial';
  }

  const CSS = `
  /* O link de Admin nasce com o atributo [hidden] e só é revelado para admin. Sem esta regra
     ele apareceria para TODO MUNDO: [hidden] do navegador é 'display:none', mas a página
     define '.btn-sm { display:inline-block }' — estilo de autor vence o do agente, com a mesma
     especificidade. Falha silenciosa clássica: nenhum erro, só UI de administração exposta. */
  [data-joga-header] [hidden], .side-nav [hidden] { display: none !important; }

  /* ── Menu lateral (mesmo desenho da Tabela Auditoria e da Sollis) ──
     z-index 45: acima das barras fixas das telas (≤ 40) e ABAIXO de todo fundo de modal/gaveta
     (50 no Admin, 60–70 no Estoque, 800+ no Comercial) — o menu não pode ficar por cima deles. */
  :root { --nav-w: 228px; }
  html.nav-recolhida { --nav-w: 60px; }
  html.com-nav { background: var(--bg, #0a0e17); }
  body.tem-sidebar { margin-left: var(--nav-w); transition: margin-left .18s ease; }
  .side-nav { position: fixed; top: 0; left: 0; bottom: 0; width: var(--nav-w); box-sizing: border-box;
    background: var(--surface, #111827); border-right: 1px solid var(--border, #1e293b);
    padding: 14px 12px 12px; display: flex; flex-direction: column; gap: 2px;
    overflow-y: auto; overflow-x: hidden; z-index: 45; transition: width .18s ease;
    font-family: 'DM Sans', -apple-system, 'Segoe UI', Roboto, sans-serif; }
  .side-nav::-webkit-scrollbar { width: 6px; }
  .side-nav::-webkit-scrollbar-thumb { background: var(--border, #1e293b); border-radius: 3px; }
  .side-nav .topo { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 2px 2px 12px; }
  .side-nav .marca { display: flex; align-items: center; gap: 10px; text-decoration: none; color: var(--text, #e2e8f0); min-width: 0; }
  .side-nav .marca img { width: 34px; height: 34px; display: block; flex-shrink: 0; }
  .side-nav .marca .texto { display: flex; flex-direction: column; line-height: 1.1; white-space: nowrap; }
  .side-nav .marca .texto b { font-size: 15px; font-weight: 700; letter-spacing: .3px; }
  .side-nav .marca .texto small { font-size: 9.5px; color: var(--text-dim, #94a3b8); letter-spacing: 2px; text-transform: uppercase; }
  .side-nav .recolher { flex-shrink: 0; width: 26px; height: 26px; border-radius: 7px; cursor: pointer;
    background: transparent; border: 1px solid var(--border, #1e293b); color: var(--text-dim, #94a3b8);
    font-size: 13px; line-height: 1; display: grid; place-items: center; padding: 0; }
  .side-nav .recolher:hover { border-color: var(--accent, #38bdf8); color: var(--accent, #38bdf8); }
  .side-nav .grupo { font-size: 9.5px; text-transform: uppercase; letter-spacing: 1px; color: var(--text-mute, #64748b);
    padding: 12px 9px 4px; white-space: nowrap; font-weight: 600; }
  .side-nav .grupo-sep { display: none; height: 1px; background: var(--border, #1e293b); margin: 8px 6px; }
  .side-nav a.item { display: flex; align-items: center; gap: 10px; padding: 7px 9px; border-radius: 8px;
    color: var(--text-dim, #94a3b8); font-size: 13.5px; font-weight: 500; text-decoration: none;
    white-space: nowrap; transition: background .15s, color .15s; }
  .side-nav a.item .ic { width: 20px; text-align: center; font-size: 14px; flex-shrink: 0; }
  .side-nav a.item:hover { background: var(--surface2, #1a2235); color: var(--text, #e2e8f0); }
  .side-nav a.item.ativo { background: rgba(var(--accent-rgb, 56,189,248), .12); color: var(--accent, #38bdf8);
    box-shadow: inset 2px 0 0 var(--accent, #38bdf8); }
  .side-nav .espaco { flex: 1; min-height: 12px; }
  .side-nav .rodape { border-top: 1px solid var(--border, #1e293b); padding-top: 10px; display: flex; flex-direction: column; gap: 6px; }
  .side-nav .rodape .papel { font-size: 9.5px; text-transform: uppercase; letter-spacing: .6px; color: var(--accent, #38bdf8);
    font-weight: 600; white-space: nowrap; }
  .side-nav .rodape .quem { font-size: 12.5px; color: var(--text-dim, #94a3b8); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .side-nav .rodape .linha { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .side-nav .rodape a.sair { font-size: 12px; color: var(--text-mute, #64748b); text-decoration: none; padding: 4px 0; white-space: nowrap; }
  .side-nav .rodape a.sair:hover { color: var(--red, #f87171); }
  .side-nav .tema-btn { padding: 3px 9px; font-size: .85rem; background: transparent; }
  /* Recolhida: some o texto, não a navegação — o title de cada item vira a dica. */
  html.nav-recolhida .side-nav { padding: 14px 8px 12px; }
  html.nav-recolhida .side-nav .topo { flex-direction: column; gap: 10px; }
  html.nav-recolhida .side-nav .marca .texto, html.nav-recolhida .side-nav .grupo,
  html.nav-recolhida .side-nav a.item .rotulo, html.nav-recolhida .side-nav .rodape .quem,
  html.nav-recolhida .side-nav .rodape .papel { display: none; }
  html.nav-recolhida .side-nav a.item { justify-content: center; padding: 8px 4px; }
  html.nav-recolhida .side-nav .grupo-sep:not([hidden]) { display: block; }
  html.nav-recolhida .side-nav .rodape { align-items: center; }
  html.nav-recolhida .side-nav .rodape .linha { flex-direction: column; }
  /* Tela estreita: sempre a faixa de ícones, e o botão de recolher sai (não há o que abrir). */
  @media (max-width: 900px) {
    :root, html.nav-recolhida { --nav-w: 56px; }
    .side-nav { padding: 12px 6px; }
    .side-nav .topo { flex-direction: column; }
    .side-nav .recolher, .side-nav .marca .texto, .side-nav .grupo, .side-nav a.item .rotulo,
    .side-nav .rodape .quem, .side-nav .rodape .papel { display: none; }
    .side-nav .grupo-sep:not([hidden]) { display: block; }
    .side-nav a.item { justify-content: center; padding: 8px 4px; }
    .side-nav .rodape { align-items: center; }
    .side-nav .rodape .linha { flex-direction: column; }
  }
  @media print { .side-nav { display: none !important; } body.tem-sidebar { margin-left: 0 !important; } }
  /* Gestão de Estoque: as duas fileiras de abas viram o menu lateral, e a marca mora nele. */
  html.nav-estoque #navgroups, html.nav-estoque #tabs { display: none !important; }
  html.nav-estoque .topbar .brand .mark { display: none; }

  .area-sw { position: relative; margin-left: 14px; }
  .area-sw__btn {
    display: flex; align-items: center; gap: 7px; cursor: pointer;
    padding: 7px 12px; border-radius: 8px; font-size: .82rem; font-weight: 600;
    background: var(--surface2, #1a2235); border: 1px solid var(--border, #1e293b);
    color: var(--text, #e2e8f0); font-family: inherit; line-height: 1;
  }
  .area-sw__btn:hover { border-color: var(--accent, #38bdf8); color: var(--accent, #38bdf8); }
  .area-sw__btn svg { width: 10px; height: 10px; opacity: .7; }
  .area-sw__menu {
    position: absolute; top: calc(100% + 6px); left: 0; z-index: 900; min-width: 216px;
    background: var(--surface, #111827); border: 1px solid var(--border, #1e293b);
    border-radius: 10px; padding: 6px; box-shadow: 0 10px 30px rgba(0,0,0,.45);
  }
  .area-sw__menu--dir { left: auto; right: 0; }
  .area-sw__menu[hidden] { display: none; }
  .area-sw__item {
    display: block; padding: 9px 11px; border-radius: 7px; text-decoration: none;
    color: var(--text, #e2e8f0); font-size: .82rem;
  }
  .area-sw__item:hover { background: var(--surface2, #1a2235); }
  .area-sw__item small { display: block; color: var(--text-dim, #94a3b8); font-size: .7rem; margin-top: 2px; }
  .area-sw__item.on { color: var(--accent, #38bdf8); }
  .area-sw__sep { height: 1px; background: var(--border, #1e293b); margin: 5px 4px; }

  /* Bloco de conta injetado no Compras, cuja barra própria não tem Admin nem Sair. */
  .area-conta { display: flex; align-items: center; gap: 8px; margin-left: auto; }
  .area-conta__nome {
    font-size: .72rem; color: var(--text-dim, #94a3b8);
    font-family: 'JetBrains Mono', monospace; white-space: nowrap;
  }
  .area-conta a {
    padding: 6px 11px; border-radius: 7px; font-size: .78rem; text-decoration: none;
    background: var(--surface2, #1a2235); border: 1px solid var(--border, #1e293b);
    color: var(--text, #e2e8f0); white-space: nowrap;
  }
  .area-conta a:hover { border-color: var(--accent, #38bdf8); color: var(--accent, #38bdf8); }

  .tema-btn {
    cursor: pointer; line-height: 1; font-size: .95rem;
    padding: 6px 10px; border-radius: 7px;
    background: var(--surface2, #1a2235); border: 1px solid var(--border, #1e293b);
  }
  .tema-btn:hover { border-color: var(--accent, #38bdf8); }
  `;

  function injetarCSS() {
    if (document.getElementById('joga-header-css')) return;
    const st = document.createElement('style');
    st.id = 'joga-header-css';
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  // ── Esqueleto (síncrono) ────────────────────────────────────────────────────────────────
  // Renderiza a barra completa nas páginas "donas". Os itens que dependem do usuário nascem
  // ocultos e são revelados depois do /api/me — nunca o contrário, para um erro de rede não
  // acabar exibindo link de administração para quem não é admin.
  // Item do menu da tela atual: o próprio caminho ou uma subpágina dele (/vendedor/11 → Vendedores).
  const SUBPAGINAS = { '/vendedores': ['/vendedor/'] };
  function hrefAtivo(aqui) {
    const limpa = s => (s.length > 1 ? s.replace(/\/+$/, '') : s);
    const a = limpa(aqui);
    let melhor = null;
    GRUPOS.concat([GRUPO_ADMIN]).forEach(g => g.itens.forEach(({ href }) => {
      const h = limpa(href);
      const casa = h === a || (h !== '/' && a.startsWith(h + '/')) || (SUBPAGINAS[h] || []).some(p => a.startsWith(p));
      if (casa && (!melhor || h.length > melhor.length)) melhor = h;
    }));
    return melhor;
  }

  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  function lerRecolhida() {
    try { return localStorage.getItem(CHAVE_RECOLHIDA) === '1'; } catch (e) { return false; }
  }

  function alternarMenu() {
    const rec = !document.documentElement.classList.contains('nav-recolhida');
    document.documentElement.classList.toggle('nav-recolhida', rec);
    try { localStorage.setItem(CHAVE_RECOLHIDA, rec ? '1' : '0'); } catch (e) { /* modo privado */ }
    const b = document.querySelector('.side-nav .recolher');
    if (b) { b.textContent = rec ? '»' : '«'; b.title = rec ? 'Mostrar menu' : 'Recolher menu'; }
    // Gráficos e tabelas largas recalculam a largura no resize da janela.
    window.dispatchEvent(new Event('resize'));
    setTimeout(() => window.dispatchEvent(new Event('resize')), 220);
  }

  const htmlItem = (i, ativo) => {
    const on = i.href === ativo && !i.view;
    const attrs = [
      `href="${i.href}"`, `class="item${on ? ' ativo' : ''}"`, `title="${esc(i.rotulo)}"`,
      on ? 'aria-current="page"' : '',
      i.view ? `data-view="${esc(i.view)}"` : '',
      i.comercial === false || i.view ? '' : `data-menu="${i.href}"`,
      i.exceto ? `data-exceto="${i.exceto.join(',')}"` : '',
      i.oculto ? 'hidden' : '',
    ].filter(Boolean).join(' ');
    return `<a ${attrs}><span class="ic">${i.ic || '•'}</span><span class="rotulo">${esc(i.rotulo)}</span></a>`;
  };
  const htmlGrupo = (g, ativo) => {
    const adm = g.soAdmin ? ' data-so-admin hidden' : '';
    return `<div class="grupo"${adm}>${esc(g.nome)}</div><div class="grupo-sep"${adm}></div>` +
      g.itens.map(i => (g.soAdmin ? htmlItem(i, ativo).replace('<a ', '<a data-so-admin hidden ') : htmlItem(i, ativo))).join('');
  };

  // Grupos da Gestão de Estoque, lidos das abas da página: rótulo, grupo e se a aba está oculta
  // (a Evolução nasce `hidden` e só o estoque.js a revela para o admin).
  function gruposEstoque() {
    return [...document.querySelectorAll('#navgroups .navgroup')].map(ng => ({
      nome: ng.textContent.trim(),
      itens: [...document.querySelectorAll(`#tabs .tab[data-group="${ng.dataset.group}"]`)].map(t => ({
        href: '/estoque/', view: t.dataset.view, rotulo: t.textContent.trim(),
        ic: IC_ESTOQUE[t.dataset.view], oculto: t.hidden,
      })),
    }));
  }

  // O estoque.js troca de aba pelo clique na `.tab` (é lá que cada visão limpa os filtros dela):
  // o item do menu só aciona a aba. E acompanha a aba ativa — os drills dos cards (goView) também
  // trocam de aba, e o menu tem de acender junto.
  function ligarMenuEstoque(nav) {
    nav.addEventListener('click', e => {
      const a = e.target.closest('a.item[data-view]');
      if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;
      e.preventDefault();
      const tab = document.querySelector(`#tabs .tab[data-view="${a.dataset.view}"]`);
      if (tab) tab.click();
    });
    const sincronizar = () => {
      document.querySelectorAll('#tabs .tab').forEach(t => {
        const a = nav.querySelector(`a.item[data-view="${t.dataset.view}"]`);
        if (!a) return;
        const on = t.classList.contains('active');
        a.classList.toggle('ativo', on);
        if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
        a.hidden = t.hidden;
      });
      limparGrupos();
    };
    const tabs = document.getElementById('tabs');
    if (tabs) new MutationObserver(sincronizar).observe(tabs, { subtree: true, attributes: true, attributeFilter: ['class', 'hidden'] });
    sincronizar();
  }

  // Menu lateral: nasce junto com o esqueleto (síncrono), para a página não pular de lugar.
  function montarMenuLateral() {
    if (document.querySelector('.side-nav')) return;
    const estoque = emCompras();
    if (estoque && !document.getElementById('tabs')) return;   // tela do módulo sem abas (ex.: campo)
    const rec = lerRecolhida();
    document.documentElement.classList.add('com-nav');
    document.documentElement.classList.toggle('nav-recolhida', rec);
    document.documentElement.classList.toggle('nav-estoque', estoque);
    const ativo = hrefAtivo(location.pathname);
    // Módulo com menu PRÓPRIO (ex.: Agendamento): a página declara `window.JOGA_MENU` antes de
    // carregar este arquivo. Sem ela, nada muda para o Comercial e a Gestão de Estoque.
    const proprio = !estoque && window.JOGA_MENU;
    const grupos = (proprio ? proprio.grupos : estoque ? gruposEstoque() : GRUPOS).concat([GRUPO_ADMIN]);

    const nav = document.createElement('aside');
    nav.className = 'side-nav';
    nav.setAttribute('aria-label', 'Menu');
    nav.innerHTML = `
      <div class="topo">
        <a class="marca" href="${proprio ? proprio.home : estoque ? '/estoque/' : '/'}" title="Início">
          <img src="/static/joga-mark.svg" alt="JOGA">
          <span class="texto"><b>JOGA</b><small>${proprio ? esc(proprio.nome) : estoque ? 'Estoque' : 'Analytics'}</small></span>
        </a>
        <button type="button" class="recolher" title="${rec ? 'Mostrar menu' : 'Recolher menu'}">${rec ? '»' : '«'}</button>
      </div>
      ${grupos.map(g => htmlGrupo(g, ativo)).join('')}
      <div class="espaco"></div>
      <div class="rodape">
        <span class="papel"></span>
        <span class="quem"></span>
        <div class="linha"><span class="tema-slot"></span><a class="sair" href="/logout" title="Sair">Sair ⎋</a></div>
      </div>`;
    nav.querySelector('.recolher').addEventListener('click', alternarMenu);
    document.body.insertBefore(nav, document.body.firstChild);
    document.body.classList.add('tem-sidebar');
    if (estoque) ligarMenuEstoque(nav);
  }

  // Grupo cujo conteúdo todo ficou oculto (perfil sem acesso) não deixa título órfão.
  function limparGrupos() {
    document.querySelectorAll('.side-nav .grupo').forEach(t => {
      const itens = [];
      for (let el = t.nextElementSibling; el && !el.classList.contains('grupo'); el = el.nextElementSibling) {
        if (el.matches('a.item')) itens.push(el);
      }
      const vazio = !itens.some(a => !a.hidden && a.style.display !== 'none');
      t.style.display = vazio ? 'none' : '';
      const sep = t.nextElementSibling;
      if (sep && sep.classList.contains('grupo-sep')) sep.style.display = vazio ? 'none' : '';
    });
  }

  function montarEsqueleto() {
    const barra = document.querySelector('.top-bar[data-joga-header], .topbar[data-joga-header]');
    if (!barra) return null;

    const titulo = barra.getAttribute('data-titulo') || 'JOGA Analytics';
    // A marca e a navegação moram no menu lateral; a barra do topo fica com o título da tela e a
    // linha de informação (#userInfo, que as páginas preenchem).
    barra.innerHTML = `
      <div class="brand">
        <div>
          <h1>${esc(titulo)}</h1>
          <div class="meta" id="userInfo"></div>
        </div>
      </div>`;
    return barra;
  }

  // ── Seletor de área ─────────────────────────────────────────────────────────────────────
  function inserirNaBarra(el) {
    const barra = document.querySelector('.top-bar, .topbar');
    if (!barra) return false;
    const marca = barra.querySelector('.brand');
    if (marca) marca.insertAdjacentElement('afterend', el);
    else if (barra.firstElementChild) barra.firstElementChild.insertAdjacentElement('afterend', el);
    else barra.appendChild(el);
    return true;
  }

  function montarSeletor(efetivas, ehAdmin) {
    if (document.querySelector('.area-sw')) return;
    const atual = localAtual();

    const wrap = document.createElement('div');
    wrap.className = 'area-sw';

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'area-sw__btn';
    btn.setAttribute('aria-haspopup', 'true');
    btn.setAttribute('aria-expanded', 'false');
    const rotulo = atual === 'admin' ? ROTULO_ADMIN : (AREAS[atual] || {}).rotulo || 'Área';
    btn.innerHTML = `${rotulo}
      <svg viewBox="0 0 10 6" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M1 1l4 4 4-4"/></svg>`;

    const itemAdmin = ehAdmin
      ? `<a class="area-sw__item${atual === 'admin' ? ' on' : ''}" href="/admin">
           ${ROTULO_ADMIN}<small>Usuários, acessos e relatórios</small></a>` : '';

    const menu = document.createElement('div');
    menu.className = 'area-sw__menu';
    menu.hidden = true;
    menu.innerHTML =
      efetivas.map(a => `<a class="area-sw__item${a === atual ? ' on' : ''}" href="${AREAS[a].href}">
           ${AREAS[a].rotulo}<small>${AREAS[a].dica}</small></a>`).join('') +
      `<div class="area-sw__sep"></div>${itemAdmin}` +
      `<a class="area-sw__item" href="/portal">Portal de entrada<small>Escolher e fixar a área padrão</small></a>`;

    const fechar = () => { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); };
    btn.addEventListener('click', e => {
      e.stopPropagation();
      menu.hidden = !menu.hidden;
      btn.setAttribute('aria-expanded', String(!menu.hidden));
      // Botão encostado na borda direita (ex.: /admin): o menu abre para a esquerda em vez de
      // vazar da tela e criar barra de rolagem horizontal.
      if (!menu.hidden) {
        menu.classList.remove('area-sw__menu--dir');
        if (menu.getBoundingClientRect().right > document.documentElement.clientWidth - 8) {
          menu.classList.add('area-sw__menu--dir');
        }
      }
    });
    document.addEventListener('click', fechar);
    document.addEventListener('keydown', e => { if (e.key === 'Escape') fechar(); });
    menu.addEventListener('click', e => e.stopPropagation());

    wrap.appendChild(btn);
    wrap.appendChild(menu);
    inserirNaBarra(wrap);
  }

  // ── Bloco de conta (só no Compras) ──────────────────────────────────────────────────────
  function montarConta(me) {
    if (!emCompras()) return;               // as demais páginas já têm o delas
    if (document.querySelector('.side-nav')) return;   // nome, tema, Admin e Sair já estão no menu lateral
    const bar = document.querySelector('.topbar');
    if (!bar || document.querySelector('.area-conta')) return;

    const box = document.createElement('div');
    box.className = 'area-conta';
    const admin = me.role === 'admin'
      ? '<a href="/admin" title="Administração de usuários">Admin</a>' : '';
    box.innerHTML =
      `<span class="area-conta__nome">${me.nome || ''}${me.role ? ' · ' + me.role : ''}</span>
       ${admin}<a href="/logout">Sair</a>`;
    bar.appendChild(box);
  }

  // ── Troca de tema ───────────────────────────────────────────────────────────────────────
  // O anti-piscada no <head> já aplicou o tema salvo antes da 1ª pintura. Aqui só montamos o
  // botão e reconciliamos com o banco (a escolha pode ter sido feita em outra máquina).
  function temaAtual() {
    return document.documentElement.dataset.tema === 'claro' ? 'claro' : 'escuro';
  }

  // A marca e o loader têm o hexágono claro (some no branco). No tema claro, trocamos pela
  // versão de hexágono escuro (kit de marca da JOGA). O laranja é o mesmo nos dois.
  function trocarArteDaMarca(claro) {
    document.querySelectorAll('img[src*="joga-mark"]').forEach(img => {
      img.src = claro ? '/static/joga-mark-claro.svg' : '/static/joga-mark.svg';
    });
    document.querySelectorAll('img[src*="joga-loader"]').forEach(img => {
      img.src = claro ? '/static/joga-loader-claro.svg' : '/static/joga-loader.svg';
    });
  }

  function aplicarTema(t) {
    if (t === 'claro') document.documentElement.dataset.tema = 'claro';
    else document.documentElement.removeAttribute('data-tema');   // ausência = escuro (default)
    try { localStorage.setItem('joga:tema', t); } catch (e) { /* modo privado: sem persistência local */ }
    if (window.aplicarTemaChart) window.aplicarTemaChart();       // gráficos futuros já saem no tom certo
    trocarArteDaMarca(t === 'claro');
    const b = document.querySelector('.tema-btn');
    if (b) b.textContent = t === 'claro' ? '🌙' : '☀️';           // mostra o que o clique VAI fazer
  }

  function montarToggleTema() {
    if (document.querySelector('.tema-btn')) return;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'tema-btn';
    btn.title = 'Alternar tema claro/escuro';
    btn.textContent = temaAtual() === 'claro' ? '🌙' : '☀️';
    btn.addEventListener('click', () => {
      const novo = temaAtual() === 'claro' ? 'escuro' : 'claro';
      aplicarTema(novo);
      // Persiste no banco para seguir a pessoa; falha de rede não desfaz a troca local.
      fetch('/api/me/tema', {
        method: 'PUT', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ tema: novo }),
      }).catch(() => {});
    });
    // Encaixa junto dos controles de conta: no rodapé do menu lateral, ou no bloco de conta do Compras.
    const slot = document.querySelector('.side-nav .tema-slot');
    const conta = document.querySelector('.area-conta');
    if (slot) slot.appendChild(btn);
    else if (conta) conta.insertBefore(btn, conta.firstChild);
    else (document.querySelector('.top-bar, .topbar') || document.body).appendChild(btn);
  }

  // ── Ajustes dependentes do usuário ──────────────────────────────────────────────────────
  function aplicarPerfil(me) {
    const el = document.getElementById('userInfo');
    if (el && !el.textContent.trim()) {
      el.textContent = `${me.nome || ''} · ${me.role || ''}` +
        (me.codusur ? ' · RCA ' + me.codusur : '');
    }

    // Admin: revelado só para admin (nasce hidden — falha de rede não expõe).
    if (me.role === 'admin') document.querySelectorAll('[data-so-admin]').forEach(l => { l.hidden = false; });

    // Itens vetados para certos perfis (ex.: vendedor não vê "Vendedores").
    document.querySelectorAll('[data-exceto]').forEach(a => {
      if (a.getAttribute('data-exceto').split(',').includes(me.role)) a.style.display = 'none';
    });

    // Comercial indisponível (módulo não contratado ou usuário sem a área): os links somem.
    const temModulo = !(me.modulos || []).length || (me.modulos || []).includes('comercial');
    const temArea = (me.areas || []).includes('comercial');
    if (!temModulo || !temArea) {
      document.querySelectorAll('[data-menu]').forEach(a => { a.style.display = 'none'; });
    }

    // Rodapé do menu lateral: quem está logado.
    const PAPEL = { admin: 'Administrador', supervisor: 'Supervisor', vendedor: 'Vendedor', gerente: 'Gerente', viewer: 'Leitura' };
    const papel = document.querySelector('.side-nav .papel');
    const quem = document.querySelector('.side-nav .quem');
    if (papel) papel.textContent = '● ' + (PAPEL[me.role] || me.role || '');
    if (quem) { quem.textContent = me.nome || me.email || ''; quem.title = quem.textContent; }
    limparGrupos();
  }

  /* Agente de IA do COMERCIAL (09/2026). O script só é BAIXADO quando as três condições valem:
     a instância tem `ia` no MODULOS, a pessoa tem a área Comercial e a tela é do Comercial.
     Na Multpel (sem `ia` no MODULOS) nada acontece — nem o arquivo, nem requisição a /api/ia/*.
     A decisão sai do /api/me que este cabeçalho JÁ faz: zero requisição a mais para quem não tem.
     O Compras (/estoque) tem o chat dele. ⚠️ Não citar a página oculta de adoção aqui: o gate do
     test_uso procura o caminho dela neste arquivo (é o que prova que ela não está em menu). */
  function carregarAgenteIA(me) {
    if (localAtual() !== 'comercial') return;
    if ((me.modulos || []).indexOf('ia') === -1) return;
    if ((me.areas || []).indexOf('comercial') === -1) return;
    if (document.getElementById('cia-js')) return;
    const s = document.createElement('script');
    s.id = 'cia-js'; s.src = '/static/comercial-ia.js'; s.defer = true;
    document.head.appendChild(s);
  }

  function iniciar() {
    // Esqueleto AGORA, de forma síncrona. A tag <script> deste arquivo fica logo depois do
    // placeholder, então quando isto roda o elemento já existe — e qualquer script inline
    // mais abaixo na página encontra #userInfo pronto. Esperar DOMContentLoaded não serviria:
    // script inline no fim do <body> executa ANTES de scripts deferidos.
    injetarCSS();
    montarEsqueleto();
    // Menu lateral em toda tela com o cabeçalho (Comercial, Administração) e na Gestão de Estoque.
    if (document.querySelector('[data-joga-header]') || emCompras()) montarMenuLateral();
    // O anti-piscada já definiu data-tema; aplica a arte da marca no tom certo desde o load
    // (senão a página que abre no claro mostraria a marca creme por um instante).
    trocarArteDaMarca(temaAtual() === 'claro');

    fetch('/api/me', { credentials: 'same-origin' })
      .then(r => (r.ok ? r.json() : null))
      .then(me => {
        if (!me || !me.ok) return;
        aplicarPerfil(me);
        montarConta(me);
        montarToggleTema();
        // Reconcilia com o banco: se a pessoa trocou o tema em outra máquina, o banco vence.
        // (Pode haver 1 flip visível aqui — só quando os dois discordam; depois fica alinhado.)
        if (me.tema && me.tema !== temaAtual()) aplicarTema(me.tema);
        carregarAgenteIA(me);
        const efetivas = (me.areas || []).filter(a => AREAS[a]);
        // Com 1 área não há troca a fazer — exceto no Admin, onde o seletor é a única saída.
        if (efetivas.length < 2 && !emAdmin()) return;
        montarSeletor(efetivas, me.role === 'admin');
      })
      .catch(() => { /* cabeçalho é acessório: falha não pode derrubar a página */ });
  }

  iniciar();
})();
