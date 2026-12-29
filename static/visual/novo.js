'use strict';
/* Visual novo (só com VISUAL=novo). O CSS resolve quase tudo; aqui fica o que ele não alcança:
 *   1. cor escrita à mão dentro das páginas (em style="..." e nos gráficos, que são canvas);
 *   2. os emojis do menu e da tela inicial, que viram ícones de traço.
 *
 * Nada aqui escuta clique, muda texto ou chama a API. As páginas não sabem que este arquivo existe,
 * e é por isso que ele pode sair sem deixar rastro.
 */
(function () {
  const raiz = document.documentElement;
  const claro = () => raiz.dataset.tema === 'claro';

  // cor antiga → [nome da variável no novo.css, valor no escuro, valor no claro]
  // cada valor só pode estar num papel: #1e293b é a GRADE do escuro, por isso a letra do claro é #1f2a3c
  const PAPEIS = {
    azul:     ['--g-azul',     '#38bdf8', '#1a92d4', ['#0369a1', '#3b82f6']],
    indigo:   ['--g-indigo',   '#818cf8', '#6a6ff2', ['#5457e5', '#2dd4bf']],
    verde:    ['--g-verde',    '#34d399', '#0fa775', ['#22c55e', '#047857', '#03694c']],
    lima:     ['--g-lima',     '#a3d635', '#86bc1e', ['#a3e635']],
    vinho:    ['--g-vinho',    '#a02a40', '#7f1d2d', ['#7f1d1d']],
    laranja:  ['--g-laranja',  '#f97f3a', '#e8640f', ['#fb923c', '#f97316', '#c2410c', '#ad3a08']],
    amarelo:  ['--g-amarelo',  '#f9d04e', '#dba800', ['#fbbf24', '#eab308', '#f59e0b', '#b45309', '#934307']],
    vermelho: ['--g-vermelho', '#f4607a', '#dc2f4f', ['#f87171', '#ef4444', '#dc2626', '#bd1a1a']],
    roxo:     ['--g-roxo',     '#c084fc', '#a855f0', ['#a78bfa', '#f472b6', '#7c3aed', '#9333ea']],
    cinza:    ['--gray',       '#64748b', '#8492a6', ['#475569']],
    fraco:    ['--text-dim',   '#94a3b8', '#1f2a3c', ['#8ea3c0', '#cbd5e1']],
    fio:      ['--border',     '#1e293b', '#d5dce6', []],
    texto:    ['--text',       '#e2e8f0', '#0f172a', ['#e6edf7']],
    fundo:    ['--surface2',   '#1a2235', '#eef1f6', ['#111827', '#0a0e17']],
  };
  const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const POR_RGB = new Map();
  Object.values(PAPEIS).forEach(p => {
    p[3].forEach(h => POR_RGB.set(rgb(h).join(), p));
    [p[1], p[2]].forEach(h => { const k = rgb(h).join(); if (!POR_RGB.has(k)) POR_RGB.set(k, p); });   // as novas também: é o que repinta ao trocar de tema
  });

  const HEX = /#([0-9a-f]{6})([0-9a-f]{2})?\b/i;
  const FUN = /rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+([\d.]+))?\s*\)/i;
  function ler(cor) {
    let m = HEX.exec(cor);
    if (m && m[0].length === cor.length) return { k: rgb('#' + m[1]).join(), a: m[2] ? parseInt(m[2], 16) / 255 : 1 };
    m = FUN.exec(cor);
    if (m && m[0].length === cor.length) return { k: [m[1], m[2], m[3]].map(Number).join(), a: m[4] === undefined ? 1 : +m[4] };
    return null;
  }

  // ── canvas: devolve a cor do tema atual ──
  const memo = { claro: new Map(), escuro: new Map() };
  function cor(c) {
    if (typeof c !== 'string') return c;
    const m = memo[claro() ? 'claro' : 'escuro'];
    if (m.has(c)) return m.get(c);
    const l = ler(c.trim()), p = l && POR_RGB.get(l.k);
    let r = c;
    if (p) { const h = p[claro() ? 2 : 1]; r = l.a >= 1 ? h : `rgba(${rgb(h).join(', ')}, ${+l.a.toFixed(3)})`; }
    if (m.size < 2000) m.set(c, r);
    return r;
  }

  // ── gráficos (Chart.js) ──
  const CAMPO_COR = /color$/i;
  function valor(v, conv) {
    if (Array.isArray(v)) return v.map(x => valor(x, conv));
    if (typeof v === 'function') {
      if (v.__joga) return v;
      const f = function () { return valor(v.apply(this, arguments), conv); };
      f.__joga = true;
      return f;
    }
    return conv(v);
  }
  function pintar(o, fundo) {
    if (!o || typeof o !== 'object' || fundo > 6) return;
    Object.keys(o).forEach(k => {
      const v = o[k];
      if (v == null || k === 'data' || k.charAt(0) === '$' || k.charAt(0) === '_') return;
      if (CAMPO_COR.test(k) && k !== 'usePointStyle') { const n = valor(v, cor); if (n !== v) o[k] = n; }
      else if (k === 'borderRadius' && typeof v === 'number' && v > 2) o[k] = 2;
      else if (typeof v === 'object' && Object.getPrototypeOf(v) === Object.prototype) pintar(v, fundo + 1);
    });
  }
  function pintarGrafico(ch) {
    try {
      const c = ch.config;
      (c.data && c.data.datasets || []).forEach(d => pintar(d, 0));
      const bruto = c._config && c._config.options;
      if (bruto) pintar(bruto, 0);
    } catch (e) { /* gráfico fora do padrão fica com a cor que veio */ }
  }
  if (window.Chart && Chart.register) {
    Chart.register({ id: 'jogaVisual', beforeInit: pintarGrafico, beforeUpdate: pintarGrafico });
    // o que a página desenha direto no canvas (linha de meta, texto de anotação)
    ['fillStyle', 'strokeStyle'].forEach(p => {
      const d = Object.getOwnPropertyDescriptor(CanvasRenderingContext2D.prototype, p);
      if (d && d.set) Object.defineProperty(CanvasRenderingContext2D.prototype, p, { ...d, set(v) { d.set.call(this, cor(v)); } });
    });
  }

  // O chart-tema.js já leu as cores antes desta folha entrar; lê de novo com as do visual novo.
  if (window.aplicarTemaChart) window.aplicarTemaChart();

  // ── cor escrita em style="..." → variável do tema (assim a troca de tema funciona sozinha) ──
  const HEX_G = new RegExp(HEX.source, 'gi'), FUN_G = new RegExp(FUN.source, 'gi');
  // letra usa o tom de texto (mais claro no escuro, mais fundo no claro); o resto usa o do gráfico, para o
  // quadradinho da legenda bater com a barra
  const LETRA = { '--g-azul': '--accent', '--g-indigo': '--accent2', '--g-verde': '--green', '--g-laranja': '--orange', '--g-amarelo': '--yellow', '--g-vermelho': '--red', '--g-roxo': '--purple', '--gray': '--text-mute' };
  const variavel = letra => t => {
    const l = ler(t), p = l && POR_RGB.get(l.k);
    if (!p) return t;
    const v = letra && LETRA[p[0]] || p[0];
    return l.a >= 1 ? `var(${v})` : `color-mix(in srgb, var(${v}) ${Math.round(l.a * 100)}%, transparent)`;
  };
  function limparEstilo(el) {
    const s = el.getAttribute('style');
    if (!s || (s.indexOf('#') < 0 && s.indexOf('rgb') < 0)) return;
    const n = s.split(';').map(d => { const f = variavel(/^\s*color\s*:/i.test(d)); return d.replace(HEX_G, f).replace(FUN_G, f); }).join(';');
    if (n !== s) el.setAttribute('style', n);
  }

  // ── ícones de traço ──
  const D = {
    barras: 'M4 20V10M10 20V4M16 20v-7M21 20H3', alvo: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z',
    pessoas: 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20c.4-4 3-6 6.500-6s6.100 2 6.500 6M16 4.500a3.500 3.500 0 0 1 0 6.500M18 14.500c2 .800 3.200 2.700 3.500 5.500',
    cracha: 'M5 7h14v13H5zM9 7V4h6v3M12 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM8.500 17.500c.600-1.300 1.800-2 3.500-2s2.900.700 3.500 2',
    taca: 'M8 4h8v6a4 4 0 0 1-8 0zM8 6H4c0 3 1.500 5 4 5M16 6h4c0 3-1.500 5-4 5M12 14v4M8 20h8',
    pastas: 'M3 6h6l2 2h10v11H3z', abc: 'M3 18 7 6l4 12M4.500 14h5M15 6v12h3a3 3 0 0 0 0-6h-3 2.500a3 3 0 0 0 0-6z',
    mix: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z', radar: 'M12 12 19 5M12 3a9 9 0 1 0 9 9M12 8a4 4 0 1 0 4 4',
    linha: 'M3 17 9 11l4 4 8-9M15 6h6v6', bussola: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM15.500 8.500l-2 5-5 2 2-5z',
    volta: 'M4 12a8 8 0 0 1 14-5l2 2M20 4v5h-5M20 12a8 8 0 0 1-14 5l-2-2M4 20v-5h5', nota: 'M5 3h10l4 4v14H5zM9 11h6M9 15h6',
    calendario: 'M4 6h16v14H4zM4 10h16M8 3v5M16 3v5', ajuste: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 4.500v5M9 14.500v5',
    painel: 'M4 14a8 8 0 0 1 16 0M12 14l4-4M4 18h16', carrinho: 'M3 4h3l2.500 11h9L20 8H7M9.500 19.500h.010M16.500 19.500h.010',
    vazio: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM6 18 18 6', dinheiro: 'M3 6h18v12H3zM12 9.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5zM6 9v6M18 9v6',
    caixa: 'M4 8l8-4 8 4v9l-8 4-8-4zM4 8l8 4 8-4M12 12v9', parado: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM10 9v6M14 9v6',
    ampulheta: 'M7 3h10M7 21h10M8 3c0 5 8 5 8 9s-8 4-8 9M16 3c0 5-8 5-8 9s8 4 8 9', lixo: 'M5 7h14M9 7V4h6v3M7 7l1 13h8l1-13M10.500 11v5M13.500 11v5',
    proibido: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12h8', galpao: 'M3 20V9l9-5 9 5v11M7 20v-8h10v8M7 16h10',
    balanca: 'M12 4v16M7 20h10M5 7h14M5 7l-2.500 6h5zM19 7l-2.500 6h5z', fabrica: 'M3 20V10l6 4v-4l6 4V5h5v15zM7 17h2M12 17h2',
    relogio: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3.500 2', etiqueta: 'M3 12V4h8l10 10-8 7zM7.500 8.500h.010',
    frasco: 'M10 3v6l-5 10h14L14 9V3M8 3h8M7.500 15h9', conversa: 'M4 5h16v11H10l-5 4v-4H4z', lista: 'M6 3h9l4 4v14H6zM9 12h7M9 16h7',
    confere: 'M4 4h16v16H4zM8 12l3 3 5-6', megafone: 'M4 10v4h3l9 5V5l-9 5zM19.500 9.500v5', caminhao: 'M3 6h11v10H3zM14 10h4l3 3v3h-7M7 19a1.800 1.800 0 1 0 0-3.600A1.800 1.800 0 0 0 7 19zM17 19a1.800 1.800 0 1 0 0-3.600 1.800 1.800 0 0 0 0 3.600z',
    lampada: 'M9 18h6M10 21h4M12 3a6 6 0 0 0-3.500 10.900c.700.600 1 1.300 1 2.100h5c0-.800.300-1.500 1-2.100A6 6 0 0 0 12 3z',
    sol: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2.500v2M12 19.500v2M2.500 12h2M19.500 12h2M5.300 5.300l1.400 1.400M17.300 17.300l1.400 1.400M18.700 5.300l-1.400 1.400M6.700 17.300l-1.400 1.400',
    lua: 'M20 14.500A8.500 8.500 0 0 1 9.500 4a8.500 8.500 0 1 0 10.500 10.500z',
    porta: 'M6 21V3h12v18M3 21h18M14.500 12h.010', engrenagem: 'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM12 3v3M12 18v3M3 12h3M18 12h3M5.600 5.600l2.100 2.100M16.300 16.300l2.100 2.100M18.400 5.600l-2.100 2.100M7.700 16.300l-2.100 2.100',
  };
  // pela figura que a página já usa: assim item novo no menu ganha ícone sem mexer aqui
  const POR_EMOJI = {
    '📊': 'barras', '🎯': 'alvo', '👥': 'pessoas', '👔': 'cracha', '🏆': 'taca', '🗂': 'pastas', '🔠': 'abc', '🧩': 'mix', '📡': 'radar', '📈': 'linha',
    '🧭': 'bussola', '♻': 'volta', '📝': 'nota', '📅': 'calendario', '⚙': 'ajuste', '🎛': 'painel', '🛒': 'carrinho', '⭕': 'vazio', '🗓': 'calendario',
    '💰': 'dinheiro', '💵': 'dinheiro', '📦': 'caixa', '💤': 'parado', '⏳': 'ampulheta', '🗑': 'lixo', '🚫': 'proibido', '🏬': 'galpao', '🏪': 'galpao', '⚖': 'balanca',
    '🏭': 'fabrica', '⏱': 'relogio', '🏷': 'etiqueta', '🧪': 'frasco', '🤝': 'conversa', '📋': 'lista', '🔎': 'confere', '📣': 'megafone', '📢': 'megafone',
    '🚚': 'caminhao', '🚛': 'caminhao', '🚪': 'porta', '🛂': 'porta', '🧾': 'lista', '💡': 'lampada', '☀': 'sol', '🌙': 'lua',
  };
  // cor do ícone no menu lateral; na escolha de módulo ele fica em tinta (o CSS só pinta dentro do .side-nav)
  const TOM = {
    barras: 'azul', alvo: 'vermelho', pessoas: 'indigo', cracha: 'agua', taca: 'amarelo', pastas: 'laranja', abc: 'azul', mix: 'roxo', radar: 'agua', linha: 'verde',
    bussola: 'laranja', volta: 'verde', nota: 'azul', calendario: 'indigo', ajuste: 'cinza', painel: 'azul', carrinho: 'verde', vazio: 'vermelho', dinheiro: 'amarelo',
    caixa: 'laranja', parado: 'roxo', ampulheta: 'amarelo', lixo: 'cinza', proibido: 'vermelho', galpao: 'agua', balanca: 'indigo', fabrica: 'azul', relogio: 'laranja',
    etiqueta: 'rosa', frasco: 'agua', conversa: 'azul', lista: 'indigo', confere: 'verde', megafone: 'rosa', caminhao: 'azul', lampada: 'amarelo', porta: 'laranja', engrenagem: 'cinza',
  };
  function icone(el) {
    if (el.firstElementChild) return;
    const nome = POR_EMOJI[el.textContent.trim().replace(/\ufe0f/g, '')];
    if (nome) el.innerHTML = `<svg class="ic-traco t-${TOM[nome] || 'cinza'}" viewBox="0 0 24 24" aria-hidden="true"><path d="${D[nome]}"/></svg>`;
  }

  const SEL_COR = '[style*="#"],[style*="rgb"]', SEL_IC = '.side-nav .ic, .card > .ico, .ferramenta > .ico, .tema-btn';
  function tratar(no) {
    if (no.nodeType === 3 && no.parentElement && no.parentElement.matches(SEL_IC)) { icone(no.parentElement); return; }
    if (no.nodeType !== 1) return;
    if (no.matches(SEL_COR)) limparEstilo(no);
    if (no.matches(SEL_IC)) icone(no);
    no.querySelectorAll(SEL_COR).forEach(limparEstilo);
    no.querySelectorAll(SEL_IC).forEach(icone);
  }
  // Roda antes de a tela ser pintada, então ninguém vê a cor antiga piscar.
  new MutationObserver(ms => ms.forEach(m => {
    if (m.type === 'attributes') limparEstilo(m.target);
    else m.addedNodes.forEach(tratar);
  })).observe(raiz, { childList: true, subtree: true, attributes: true, attributeFilter: ['style'] });
  if (document.body) tratar(document.body);
})();
