'use strict';
/* ═══════════════════════ Módulo Negociação — tela ═══════════════════════
   Página PRÓPRIA do módulo (/negociacao/, área `negociacao`) desde 21/12/2026: a Negociação é
   vendida e medida à parte e funciona sem a Gestão de Estoque contratada. Até então vivia dentro
   da tela do Compras; as funções de tela que vinham do estoque.js (`$`, `esc`, `getJSON`, `money`,
   `int`, `dec`, `toast`, a gaveta, `S` e `render()`) agora vêm do `base.js`, com o mesmo jeito.
   Este arquivo cria as seções das abas e deixa `window.VIEWS_EXTRA` (quem desenha cada aba).
   O "Cotar" do Abastecimento (no Compras) chega aqui pelo `ponte-compras.js`.

   ⚠️ Regras que a tela respeita (o servidor decide, a tela só mostra):
   - quantidade gravada é sempre em UNIDADES; caixa é só a forma de digitar;
   - a conta do valor (mercadoria, com impostos, economia, margem) espelha `negociacao/core.valores`;
     o número que vale é o que o servidor grava;
   - "precisa do gestor" vem do servidor (alçada + orçamento); a tela antecipa com a mesma regra. */
(function () {
  const ABAS = [
    ['neg_painel', 'Painel do gestor'],
    ['neg_lista', 'Negociações'],
    ['neg_cotacoes', 'Cotações'],
    ['neg_ofertas', 'Oportunidades'],
    ['neg_conferencia', 'Conferência com o ERP'],
    ['neg_marketing', 'Marketing'],
  ];

  function montarDom() {
    const main = document.getElementById('neg-main');
    if (!main) return false;
    ABAS.forEach(([view]) => {
      const s = document.createElement('section');
      s.className = 'view neg-view';
      s.id = 'v-' + view;
      main.appendChild(s);
    });
    return true;
  }

  if (!montarDom()) return;   // página sem a estrutura esperada: não quebra nada

  const NEG = window.NEG = { ctx: null, lista: [], filtro: { sit: 'andamento', comp: '', q: '' } };
  const ABERTOS = ['conversa', 'fornecedor', 'gestor', 'liberada'];
  const PAPEL = { gestor: 'Gestor de compras', comprador: 'Comprador', leitura: 'Somente leitura', marketing: 'Trade marketing' };
  const LOADER = '<div class="loader"><div class="spinner"></div></div>';

  // ───────────────────────── utilidades ─────────────────────────
  const R0 = v => v == null ? '—' : 'R$ ' + int(v);
  const hojeISO = () => new Date().toISOString().slice(0, 10);
  const maisDias = (n, base) => { const d = base ? new Date(base + 'T12:00') : new Date(); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); };
  const dataBR = s => { if (!s) return '—'; const [a, m, d] = String(s).slice(0, 10).split('-'); return `${d}/${m}/${a.slice(2)}`; };
  const horaBR = s => { if (!s) return ''; const d = new Date(s); return d.toLocaleDateString('pt-BR') + ' ' + d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }); };
  const horaCurta = s => new Date(s).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Sao_Paulo' });
  const encerraTxt = k => k.encerra_em ? `${dataBR(k.encerra_em)} às ${horaCurta(k.encerra_em)}` : dataBR(k.prazo);
  const qs = o => Object.entries(o).filter(([, v]) => v != null && v !== '').map(([k, v]) => k + '=' + encodeURIComponent(v)).join('&');
  const unidade = () => S.unidade || '';
  /* Número digitado do jeito brasileiro: "7,70", "1.234,56" e "60.000" (milhar) — o campo
     type=number do navegador recusa a vírgula ou lê "60.000" como 60 conforme a máquina. */
  const num = v => {
    let t = String(v == null ? '' : v).replace(/[R$\s]/g, '');
    if (!t) return 0;
    if (t.includes(',')) t = t.replace(/\./g, '').replace(',', '.');
    else if (/^\d{1,3}(\.\d{3})+$/.test(t)) t = t.replace(/\./g, '');
    const x = parseFloat(t);
    return isFinite(x) ? x : 0;
  };
  const numIn = v => v === '' || v == null || !(+v) ? '' : String(Math.round(+v * 10000) / 10000).replace('.', ',');

  async function enviar(url, body, method) {
    const r = await fetch(url, { method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.error || ('HTTP ' + r.status));
    return j;
  }

  async function contexto() {
    if (NEG.ctx) return NEG.ctx;
    NEG.ctx = await getJSON('/negociacao/api/contexto');
    return NEG.ctx;
  }

  function badge(status) {
    const rot = (NEG.ctx && NEG.ctx.status && NEG.ctx.status[status]) || status;
    return `<span class="neg-st s-${esc(status)}">${esc(rot)}</span>`;
  }

  /* Espelho de `negociacao/core.valores` (o servidor recalcula e grava o dele). */
  function valores(itens) {
    let merc = 0, nf = 0, ref = 0, custoRef = 0, venda = 0, custoVenda = 0;
    itens.forEach(it => {
      const q = +it.qt_un || 0, c = +it.custo_un || 0, l = q * c;
      merc += l; nf += l * (1 + ((+it.perc_ipi || 0) + (+it.perc_st || 0)) / 100);
      if ((+it.custo_ref || 0) > 0) { ref += q * it.custo_ref; custoRef += l; }
      if ((+it.preco_venda || 0) > 0) { venda += q * it.preco_venda; custoVenda += l; }
    });
    const econ = ref - custoRef;
    return { merc, nf, economia: ref > 0 ? econ : null, economia_pct: ref > 0 ? 100 * econ / ref : null,
      margem: venda > 0 ? 100 * (venda - custoVenda) / venda : null };
  }

  function variacaoCusto(econPct) {           // economia 5% = custo 5% abaixo da última compra
    if (econPct == null) return '<span class="muted">—</span>';
    const v = -econPct;
    if (Math.abs(v) < 0.05) return '<span class="muted">igual</span>';
    return `<span class="${v < 0 ? 'neg-bom' : 'neg-ruim'}">${v > 0 ? '+' : '−'}${dec(Math.abs(v), 1)}%</span>`;
  }

  // ───────────────────────── rodapé do menu: o papel daqui ─────────────────────────
  /* O cabeçalho escreve o papel GERAL do login (um gestor de compras costuma ser "viewer", e
     apareceria "Leitura"). Onde a Negociação existe, o papel que importa é o dela. O cabeçalho
     escreve depois do /api/me, numa ordem que não controlamos — por isso observa. */
  function papelNoRodape(rotulo) {
    const alvo = () => document.querySelector('.side-nav .papel');
    const aplica = () => { const el = alvo(); if (el && el.textContent !== '● ' + rotulo) el.textContent = '● ' + rotulo; };
    aplica();
    const el = alvo();
    if (el) new MutationObserver(aplica).observe(el, { childList: true, characterData: true, subtree: true });
  }
  document.addEventListener('DOMContentLoaded', () => {
    contexto().then(c => { if (c && PAPEL[c.papel] && c.papel !== 'leitura') papelNoRodape(PAPEL[c.papel]); })
      .catch(() => {});
    // o detalhe da negociação alarga a gaveta e devolve a largura ao fechar
    const dr = document.getElementById('drawer');
    // ⚠️ Só remove se a classe ESTÁ lá: `classList.remove` regrava o atributo mesmo sem mudar nada,
    // o que dispara este mesmo observador — um laço que congelava a aba ao fechar o detalhe.
    if (dr) new MutationObserver(() => { if (!dr.classList.contains('on') && dr.classList.contains('neg-larga')) dr.classList.remove('neg-larga'); })
      .observe(dr, { attributes: true, attributeFilter: ['class'] });
  });

  // ═════════════════════════ LISTA ═════════════════════════
  async function carregarLista() {
    const j = await getJSON('/negociacao/api/negociacoes');
    NEG.lista = j.negociacoes || [];
    return NEG.lista;
  }

  const SITUACOES = [
    ['andamento', 'Em andamento'], ['gestor', 'Esperando gestor'], ['fornecedor', 'Esperando fornecedor'],
    ['liberada', 'Liberadas'], ['fechada', 'Fechadas'], ['perdida', 'Não fecharam'], ['todas', 'Todas'],
  ];

  function filtrada() {
    const f = NEG.filtro, q = (f.q || '').toLowerCase();
    return NEG.lista.filter(n =>
      (f.sit === 'todas' || (f.sit === 'andamento' ? ABERTOS.includes(n.status) : n.status === f.sit)) &&
      (!f.comp || n.comprador === f.comp) &&
      (!q || [n.fornecedor, n.comprador, n.primeiro, String(n.id)].some(t => (t || '').toLowerCase().includes(q))));
  }

  async function renderLista() {
    const el = $('#v-neg_lista');
    if (!NEG.lista.length) el.innerHTML = LOADER;
    try {
      const [c] = await Promise.all([contexto(), carregarLista()]);
      pintarLista(c);
    } catch (e) {
      el.innerHTML = `<div class="empty">Não foi possível abrir as negociações (${esc(e.message)}).</div>`;
    }
  }

  function pintarLista(c) {
    const el = $('#v-neg_lista'), L = NEG.lista;
    const soma = arr => arr.reduce((s, n) => s + (+n.valor_nf || 0), 0);
    const ab = L.filter(n => ABERTOS.includes(n.status)), ges = L.filter(n => n.status === 'gestor');
    const fe = L.filter(n => n.status === 'fechada'), pe = L.filter(n => n.status === 'perdida');
    const econ = fe.reduce((s, n) => s + (+n.economia || 0), 0);
    const comps = [...new Set(L.map(n => n.comprador).filter(Boolean))].sort();
    const F = NEG.filtro, linhas = filtrada();
    const podeRegistrar = c.papel !== 'leitura';
    el.innerHTML = `
      <div class="neg-topo">
        <div><h2 class="neg-h">Negociações</h2>
          <div class="muted">Toda conversa com fornecedor fica registrada, mesmo a que não vira pedido.${c.papel === 'comprador' ? ' Você vê as suas.' : ''}</div></div>
        ${podeRegistrar ? '<button class="btn primary" id="neg-nova">＋ Nova negociação</button>' : ''}
      </div>
      <div class="kpi-grid">
        ${kpi('Em andamento', ab.length, R0(soma(ab)) + ' com impostos', 'andamento')}
        ${kpi('Esperando gestor', ges.length, ges.length ? R0(soma(ges)) : 'nada parado', 'gestor', ges.length ? 'var(--orange)' : null)}
        ${kpi('Fechadas (60 dias)', fe.length, R0(soma(fe)) + (econ > 0 ? ' · economia ' + R0(econ) : ''), 'fechada')}
        ${kpi('Não fecharam (60 dias)', pe.length, 'veja o motivo de cada uma', 'perdida')}
      </div>
      <div class="neg-filtros">
        <div class="chips neg-chips">${SITUACOES.map(([k, r]) => `<span class="chip ${F.sit === k ? 'on' : ''}" data-sit="${k}">${r}</span>`).join('')}</div>
        ${c.papel !== 'comprador' && comps.length > 1 ? `<select id="neg-fcomp" class="fb-control"><option value="">Todos os compradores</option>${comps.map(n => `<option ${F.comp === n ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>` : ''}
        <input type="text" id="neg-fq" class="search" placeholder="fornecedor, produto ou nº…" value="${esc(F.q)}">
      </div>
      ${linhas.length ? `<div class="tbl-wrap"><table class="neg-tabela neg-lista-t"><thead><tr>
        <th>Fornecedor</th><th>Situação</th><th>Comprador</th><th>Tipo</th><th class="r">Valor c/ impostos</th>
        <th class="r" title="Custo negociado contra o custo da última compra, nos itens que têm essa referência">Contra a última</th>
        <th class="r">Margem</th><th>Entrega</th><th>Resposta até</th></tr></thead><tbody>
        ${linhas.map(n => {
          const vencida = ABERTOS.includes(n.status) && n.prazo_resposta && n.prazo_resposta.slice(0, 10) < hojeISO();
          return `<tr class="neg-linha" data-id="${n.id}" tabindex="0">
            <td><b>${esc(n.fornecedor)}</b><div class="neg-sub">${esc(n.primeiro || '')}${n.n_itens > 1 ? ` e mais ${n.n_itens - 1}` : ''}</div></td>
            <td>${badge(n.status)}</td>
            <td>${esc(n.comprador || '—')}</td><td>${esc(n.tipo_rotulo || '')}</td>
            <td class="r num">${R0(n.valor_nf)}</td><td class="r num">${variacaoCusto(n.economia_pct)}</td>
            <td class="r num">${n.margem == null ? '—' : dec(n.margem, 1) + '%'}</td>
            <td>${dataBR(n.entrega_prevista)}</td>
            <td class="${vencida ? 'neg-ruim' : ''}">${ABERTOS.includes(n.status) ? dataBR(n.prazo_resposta) : '—'}</td></tr>`;
        }).join('')}</tbody></table></div>`
        : `<div class="empty">${L.length ? 'Nenhuma negociação neste filtro.' : (podeRegistrar ? 'Nenhuma negociação ainda. Comece por <b>＋ Nova negociação</b>.' : 'Nenhuma negociação registrada.')}</div>`}`;
    const nova = $('#neg-nova'); if (nova) nova.onclick = () => abrirForm();
    el.querySelectorAll('[data-sit]').forEach(x => x.onclick = () => { NEG.filtro.sit = x.dataset.sit; pintarLista(c); });
    el.querySelectorAll('.kpi-go[data-ir]').forEach(x => x.onclick = () => { NEG.filtro.sit = x.dataset.ir; pintarLista(c); });
    const fc = $('#neg-fcomp'); if (fc) fc.onchange = () => { NEG.filtro.comp = fc.value; pintarLista(c); };
    const fq = $('#neg-fq');
    fq.oninput = () => { NEG.filtro.q = fq.value; const pos = fq.selectionStart; pintarLista(c); const n = $('#neg-fq'); n.focus(); n.setSelectionRange(pos, pos); };
    el.querySelectorAll('.neg-linha').forEach(tr => {
      tr.onclick = () => abrirDetalhe(+tr.dataset.id);
      tr.onkeydown = e => { if (e.key === 'Enter') abrirDetalhe(+tr.dataset.id); };
    });
  }

  function kpi(rotulo, valor, sub, ir, cor) {
    return `<div class="card kpi kpi-go" data-ir="${ir}"><div class="k-label">${esc(rotulo)}</div>
      <div class="k-value" ${cor ? `style="color:${cor}"` : ''}>${int(valor)}</div><div class="k-sub">${sub}</div></div>`;
  }

  // ═════════════════════════ DETALHE (gaveta lateral) ═════════════════════════
  const ROTULO_ACAO = {
    aguardar_fornecedor: 'Esperando fornecedor', retomar: 'Retomar conversa', pedir_aval: 'Pedir aval do gestor',
    liberar: 'Liberar', renegociar: 'Pedir para renegociar', fechar: 'Fechar negócio', nao_fechou: 'Não fechou',
  };

  async function abrirDetalhe(id) {
    const ov = $('#overlay'), dr = $('#drawer');
    dr.classList.add('neg-larga'); ov.classList.add('on'); dr.classList.add('on'); dr.innerHTML = LOADER;
    try {
      const [c, j] = await Promise.all([contexto(), getJSON('/negociacao/api/negociacoes/' + id)]);
      pintarDetalhe(c, j);
    } catch (e) {
      dr.innerHTML = `<span class="d-close">×</span><div class="empty">${esc(e.message)}</div>`;
      dr.querySelector('.d-close').onclick = closeDrawer;
    }
  }

  function pintarDetalhe(c, j) {
    const dr = $('#drawer'), n = j.negociacao, aberta = ABERTOS.includes(n.status);
    const v = { merc: n.valor_merc, nf: n.valor_nf };
    const alertas = [];
    if (j.precisa_aval) alertas.push(`<div class="neg-alerta a-gestor"><b>Precisa do gestor:</b> ${j.motivos.map(m => `${esc(m.texto)} em ${R0(m.valor)}`).join('; ')}.</div>`);
    if (n.status === 'liberada' && n.valor_liberado != null) alertas.push(`<div class="neg-alerta a-ok">Liberada pelo gestor até <b>${R0(n.valor_liberado)}</b> com impostos. Aumentar o valor volta para o gestor.</div>`);
    (j.conflitos.produto || []).forEach(x => alertas.push(`<div class="neg-alerta a-ruim"><b>Mesmo produto em outra negociação:</b> ${esc(x.fornecedor)}, com ${esc(x.comprador || '—')} (${R0(x.valor_nf)}). Fechar as duas pode dobrar a compra.</div>`));
    if ((j.conflitos.categoria || []).length) alertas.push(`<div class="neg-alerta">Na mesma categoria também estão em negociação: ${j.conflitos.categoria.map(x => `${esc(x.fornecedor)} (${esc(x.comprador || '—')})`).join(', ')}.</div>`);
    if (aberta && n.prazo_resposta && n.prazo_resposta.slice(0, 10) < hojeISO()) alertas.push(`<div class="neg-alerta a-ruim">O prazo de resposta venceu em ${dataBR(n.prazo_resposta)}.</div>`);
    if (aberta && j.oferta && j.oferta.vencida) alertas.push(`<div class="neg-alerta a-ruim"><b>A oferta do fornecedor venceu em ${dataBR(j.oferta.validade)}.</b> Confirme com ele se mantém antes de fechar.</div>`);
    const o = j.orcamento, a = j.alcada;
    const acoes = (j.acoes || []).filter(x => x !== 'comentar');
    dr.innerHTML = `<span class="d-close">×</span>
      <h2>${esc(n.fornecedor)}</h2>
      <div class="d-cod">Nº ${n.id} · ${esc(n.comprador || '—')} · ${esc(n.tipo_rotulo || '')} · registrada em ${horaBR(n.criado_em)}</div>
      <div style="margin:-6px 0 14px">${badge(n.status)}${n.status === 'perdida' && n.motivo_perda ? ` <span class="muted">${esc((c.motivos_perda || {})[n.motivo_perda] || '')}</span>` : ''}</div>
      ${alertas.join('')}
      <div class="d-kpis neg-kpis4">
        <div class="d-kpi"><div class="l">Valor com impostos</div><div class="v">${R0(v.nf)}</div></div>
        <div class="d-kpi"><div class="l">Mercadoria</div><div class="v">${R0(v.merc)}</div></div>
        <div class="d-kpi"><div class="l">Contra a última compra</div><div class="v">${variacaoCusto(n.economia_pct)}</div>${n.economia != null && Math.abs(n.economia) >= 0.5 ? `<div class="muted neg-mini">${n.economia > 0 ? 'economia' : 'a mais'} de ${R0(Math.abs(n.economia))}</div>` : ''}</div>
        <div class="d-kpi"><div class="l">Margem prevista</div><div class="v">${n.margem == null ? '—' : dec(n.margem, 1) + '%'}</div></div>
      </div>
      ${j.campanha ? `<div class="neg-alerta a-ok">📣 Na campanha <b>${esc(j.campanha.nome)}</b> (oferta de ${dataBR(j.campanha.inicio)} a ${dataBR(j.campanha.fim)}). O preço de oferta de cada produto vai para a aba Marketing e é aprovado pela direção comercial.</div>` : ''}
      <div class="d-sec">Produtos</div>
      <div class="tbl-wrap neg-itens-det"><table><thead><tr><th>Produto</th><th class="r">Caixas</th><th class="r">Unidades</th><th class="r">Custo un.</th><th class="r">Última</th><th class="r">Venda</th>${j.campanha ? '<th class="r">Oferta</th>' : ''}</tr></thead><tbody>
        ${n.itens.map(it => { const cx = (+it.qtunitcx || 0) > 1 ? it.qt_un / it.qtunitcx : null, of = (j.ofertas || {})[it.codprod]; return `<tr>
          <td><span class="muted">${it.codprod}</span> ${esc(it.descricao || '')}</td>
          <td class="r num">${cx == null ? '—' : dec(cx, 1)}</td><td class="r num">${int(it.qt_un)}</td>
          <td class="r num">${money(it.custo_un)}</td><td class="r num muted">${it.custo_ref ? money(it.custo_ref) : '—'}</td>
          <td class="r num">${it.preco_venda ? money(it.preco_venda) : '—'}</td>
          ${j.campanha ? `<td class="r num">${it.preco_oferta ? `<b>${money(it.preco_oferta)}</b>${of ? `<div><span class="neg-st ${SIT_MK[of.situacao] || ''}" title="${esc(of.motivo || '')}">${esc(of.situacao_rotulo)}</span></div>` : ''}` : '<span class="muted">—</span>'}</td>` : ''}</tr>`; }).join('')}
      </tbody></table></div>
      <div class="neg-det-grid">
        <div><span class="muted">Entrega prevista</span><b>${dataBR(n.entrega_prevista)}${n.filial_entrega && NEG.ctx && NEG.ctx.nomes_filial ? ' · ' + esc(NEG.ctx.nomes_filial[n.filial_entrega] || 'filial ' + n.filial_entrega) : ''}</b></div>
        <div><span class="muted">Resposta do fornecedor até</span><b>${dataBR(n.prazo_resposta)}</b></div>
        <div><span class="muted">Verba do fornecedor</span><b>${n.verba_valor ? R0(n.verba_valor) + (n.verba_motivo ? ' · ' + esc(n.verba_motivo) : '') + (n.verba_vencimento ? ' · vence ' + dataBR(n.verba_vencimento) : '') : '—'}</b></div>
        <div><span class="muted">O fornecedor pede</span><b>${esc(n.contrapartida || '—')}</b></div>
        ${n.obs ? `<div style="grid-column:1/-1"><span class="muted">Observação</span><b>${esc(n.obs)}</b></div>` : ''}
      </div>
      ${aberta && (o || a) ? `<div class="d-sec">Orçamento de ${esc(n.comprador || '')} no mês</div>
        <div class="neg-orc-linha">${o && o.livre != null ? `
          <span>Orçamento <b>${R0(o.meta)}</b></span><span>Comprado <b>${R0(o.comprado + (o.pendentes || 0))}</b></span>
          <span>Outras negociações <b>${R0(o.em_negociacao)}</b></span>
          <span>Livre depois desta <b class="${a && a.livre_depois < 0 ? 'neg-ruim' : 'neg-bom'}">${R0(a ? a.livre_depois : null)}</b></span>`
          : '<span class="muted">Sem orçamento definido para este comprador no mês.</span>'}
          <span>Alçada <b>${a && a.sem_limite ? 'sem limite' : (a && a.alcada ? R0(a.alcada) : 'não definida')}</b></span></div>` : ''}
      ${acoes.length || j.pode_editar ? `<div class="neg-acoes">
        ${acoes.map(x => `<button class="btn ${x === (acoes.includes('liberar') ? 'liberar' : 'fechar') ? 'primary' : ''}" data-acao="${x}">${ROTULO_ACAO[x] || x}</button>`).join('')}
        ${j.pode_editar ? '<button class="btn" data-acao="editar">Editar</button>' : ''}
      </div>
      <div id="neg-perda" class="neg-perda" hidden><select id="neg-motivo"><option value="">Por que não fechou?</option>${Object.entries(c.motivos_perda || {}).map(([k, r]) => `<option value="${k}">${esc(r)}</option>`).join('')}</select><button class="btn" id="neg-perda-ok">Confirmar</button></div>
      ${acoes.includes('fechar') ? '<div class="neg-mini muted" style="margin-top:6px">"Fechar negócio" abre o pedido de compra já preenchido. <a href="#" id="neg-fechar-sem">Fechar sem gerar pedido</a></div>' : ''}` : ''}
      ${n.status === 'fechada' ? '<div class="d-sec">No ERP</div><div id="neg-erp">' + LOADER + '</div>' : ''}
      <div class="d-sec">Conversa</div>
      <ul class="neg-hist">${(n.eventos || []).map(e => `<li><div class="neg-hist-q">${esc(e.usuario_nome || '—')} · ${horaBR(e.quando)}${e.para_status && e.para_status !== e.de_status ? ' · ' + badge(e.para_status) : ''}</div>${esc(e.texto || '')}</li>`).join('')}</ul>
      ${(j.acoes || []).includes('comentar') ? `<div class="neg-coment"><input type="text" id="neg-texto" maxlength="1000" placeholder="${c.papel === 'gestor' ? 'Orientar o comprador…' : 'Escrever na conversa…'}"><button class="btn" id="neg-coment-ok">Enviar</button></div>` : ''}`;
    dr.querySelector('.d-close').onclick = closeDrawer;
    const texto = () => ($('#neg-texto') ? $('#neg-texto').value.trim() : '');
    const agir = async (acao, extra) => {
      try { await enviar(`/negociacao/api/negociacoes/${n.id}/acao`, { acao, texto: texto(), ...(extra || {}) }); }
      catch (e) { toast(e.message, true); return false; }
      toast('Feito ✓'); NEG.lista = []; await abrirDetalhe(n.id); if (S.view === 'neg_lista') renderLista(); if (S.view === 'neg_painel') renderPainel();
      return true;
    };
    // oferta vencida: pergunta ANTES de abrir o pedido (o servidor também recusa sem a confirmação)
    const ofertaOk = () => {
      if (!j.oferta || !j.oferta.vencida) return true;
      n.confirmo_vencida = confirm(`A oferta venceu em ${dataBR(j.oferta.validade)}. O fornecedor confirmou que mantém as condições?`);
      return n.confirmo_vencida;
    };
    dr.querySelectorAll('[data-acao]').forEach(b => b.onclick = () => {
      const a = b.dataset.acao;
      if (a === 'editar') { closeDrawer(); abrirForm(n); return; }
      if (a === 'nao_fechou') { $('#neg-perda').hidden = false; $('#neg-motivo').focus(); return; }
      if (a === 'renegociar' && !texto()) { toast('Escreva a orientação para o comprador na conversa.', true); $('#neg-texto').focus(); return; }
      if (a === 'fechar') { if (ofertaOk()) fecharComPedido(n); return; }
      agir(a);
    });
    const po = $('#neg-perda-ok'); if (po) po.onclick = () => { const m = $('#neg-motivo').value; if (!m) { toast('Escolha o motivo.', true); return; } agir('nao_fechou', { motivo_perda: m }); };
    const fs = $('#neg-fechar-sem'); if (fs) fs.onclick = e => { e.preventDefault(); if (ofertaOk() && confirm('Fechar sem gerar o pedido de compra aqui?')) agir('fechar', { confirmo_vencida: !!n.confirmo_vencida }); };
    const co = $('#neg-coment-ok'); if (co) co.onclick = () => { if (!texto()) return; agir('comentar'); };
    const ti = $('#neg-texto'); if (ti) ti.onkeydown = e => { if (e.key === 'Enter' && texto()) agir('comentar'); };
    if (n.status === 'fechada') pintarErp(n);
  }

  // ───── bloco "No ERP" do detalhe (fase 4) ─────
  const SIT_PED = { confirmado: ['Pedido confirmado', 's-fechada'], provavel: ['Pedido provável', 's-conversa'],
    divergente: ['Pedido diferente do negociado', 's-gestor'], aguardando: ['Aguardando o pedido no ERP', 's-fornecedor'],
    sem_pedido: ['Sem pedido no ERP', 's-perdida'] };
  // na tabela da Conferência o cabeçalho já diz "Pedido no ERP" / "Verba": rótulo curto (cabe em 1024 px)
  const CURTO_PED = { confirmado: 'Confirmado', provavel: 'Provável', divergente: 'Diferente', aguardando: 'Aguardando', sem_pedido: 'Sem pedido' };
  const CURTO_VERBA = { lancada: 'Lançada', a_lancar: 'A lançar', vencida: 'Vencida' };
  const SIT_VERBA = { lancada: ['Verba lançada', 's-fechada'], a_lancar: ['Verba a lançar', 's-fornecedor'], vencida: ['Verba vencida e não lançada', 's-gestor'] };

  async function pintarErp(n) {
    const box = $('#neg-erp'); if (!box) return;
    let j;
    try { j = await getJSON(`/negociacao/api/negociacoes/${n.id}/conferencia?${qs({ unidade: unidade() })}`); }
    catch (e) { box.innerHTML = `<div class="muted neg-mini">${esc(e.message)}</div>`; return; }
    if (!j.disponivel) { box.innerHTML = '<div class="muted neg-mini">Conferência indisponível agora (base do ERP fora). Tente mais tarde.</div>'; return; }
    const p = j.pedido, v = j.verba, [rp, cp] = SIT_PED[p.situacao] || [p.situacao, ''];
    const botoes = (tipo, ref, estado) => j.pode_mexer && ref ? `<div class="neg-link-b" style="margin-top:6px">
      ${estado !== 'confirmado' ? `<button class="btn sm primary" data-vinc="${tipo}" data-ref="${ref}" data-est="confirmado">É este</button>` : ''}
      <button class="btn sm" data-vinc="${tipo}" data-ref="${ref}" data-est="recusado">Não é este</button></div>` : '';
    box.innerHTML = `<div class="neg-erp">
      <div><span class="neg-st ${cp}">${esc(rp)}</span>
        ${p.numped ? ` <b>nº ${p.numped}</b> <span class="muted">· ${dataBR(p.data)} · ${R0(p.valor)} com impostos${p.estado === 'provavel' ? ' · achado pelo sistema (mesmo fornecedor, produtos em comum, data perto do fechamento): confira' : ''}</span>` : ''}
        ${p.situacao === 'aguardando' ? '<div class="muted neg-mini">O pedido costuma cair até 15 dias depois de fechar.</div>' : ''}
        ${(p.divergencias || []).length ? `<ul class="neg-dif">${p.divergencias.map(d => `<li>${d.descricao ? '<b>' + esc(d.descricao) + '</b>: ' : ''}${esc(d.texto)}${d.valor > 0 ? ` <span class="neg-ruim">(${R0(d.valor)})</span>` : ''}</li>`).join('')}</ul>` : ''}
        ${p.outros_produtos ? `<div class="muted neg-mini">O pedido tem mais ${p.outros_produtos} produto(s) que não estavam nesta negociação (normal: não entram na conferência).</div>` : ''}
        ${(j.cortes || []).length ? `<ul class="neg-dif">${j.cortes.map(x => `<li><b>${esc(x.descricao)}</b>: entrega menor aceita por ${esc(x.por || '—')} em ${dataBR(x.dia)} (${int(x.qt_vai)} de ${int(x.qt_aberta)} un)</li>`).join('')}</ul>` : ''}
        ${p.numped && !p.preco_conferido ? '<div class="muted neg-mini">Preço não conferível: o item do pedido no ERP não traz o preço unitário e o pedido não tem exatamente os produtos negociados.</div>' : ''}
        ${p.numped && p.estado !== 'confirmado' ? botoes('pedido', p.numped, p.estado) : (p.numped ? botoes('pedido', p.numped, 'confirmado') : '')}
      </div>
      ${v.estado ? `<div style="margin-top:10px"><span class="neg-st ${(SIT_VERBA[v.estado] || [])[1] || ''}">${esc((SIT_VERBA[v.estado] || [v.estado])[0])}</span>
        <span class="muted">· prometida ${R0(n.verba_valor)}${v.numverba ? ` · verba nº ${v.numverba} de ${R0(v.valor)} em ${dataBR(v.data)}${v.provavel ? ' (provável)' : ''}` : (v.vencimento ? ' · vencimento ' + dataBR(v.vencimento) : '')}</span>
        ${v.numverba ? botoes('verba', v.numverba, v.provavel ? 'provavel' : 'confirmado') : ''}</div>` : ''}
    </div>`;
    box.querySelectorAll('[data-vinc]').forEach(b => b.onclick = async () => {
      try { await enviar(`/negociacao/api/negociacoes/${n.id}/vinculo`, { tipo: b.dataset.vinc, ref: +b.dataset.ref, estado: b.dataset.est }); toast('Anotado ✓'); abrirDetalhe(n.id); }
      catch (e) { toast(e.message, true); }
    });
  }

  /* Fechar = gerar o pedido de compra com o que foi negociado (quantidade, custo, IPI e ST), aqui
     mesmo: o módulo não depende da tela do Compras. O pedido é o mesmo de sempre — conta como
     pendente no orçamento, sai em PDF e na planilha de importação do ERP, e a Conferência o liga
     ao pedido do ERP. Confirmar primeiro; voltar sem confirmar deixa a negociação como estava. */
  function fecharComPedido(n) {
    const dr = $('#drawer'), v = valores(n.itens);
    const cx = it => { const f = +it.qtunitcx || 0; return f > 1 && (+it.qt_un) % f === 0 ? ` <span class="muted">(${int(it.qt_un / f)} cx)</span>` : ''; };
    dr.innerHTML = `<span class="d-close">×</span>
      <h2>Fechar negócio e gerar o pedido</h2>
      <div class="d-cod">${esc(n.fornecedor)} · negociação nº ${n.id}</div>
      <div class="tbl-wrap"><table class="neg-tab-res"><thead><tr><th>Produto</th><th class="r">Qtd (un)</th><th class="r">Custo un.</th><th class="r">Total</th></tr></thead><tbody>
        ${n.itens.map(it => `<tr><td>${esc(it.descricao || it.codprod)} <span class="muted">· ${it.codprod}</span></td>
          <td class="r num">${int(it.qt_un)}${cx(it)}</td><td class="r num">${money(+it.custo_un)}</td><td class="r num">${money(it.qt_un * it.custo_un)}</td></tr>`).join('')}
      </tbody></table></div>
      <p style="margin:14px 0">Mercadoria <b>${money(v.merc)}</b> · com impostos <b>${money(v.nf)}</b></p>
      <p class="muted" style="margin-bottom:16px">O pedido nº N${n.id} fica registrado na plataforma. Depois você baixa o PDF e a planilha do ERP, ou manda ao fornecedor por e-mail.</p>
      <div class="neg-acoes"><button class="btn primary" id="fp-ok">Fechar e gerar o pedido</button> <button class="btn" id="fp-volta">Voltar</button></div>`;
    dr.querySelector('.d-close').onclick = closeDrawer;
    $('#fp-volta').onclick = () => abrirDetalhe(n.id);
    $('#fp-ok').onclick = async () => {
      $('#fp-ok').disabled = true;
      try {
        const r = await enviar(`/negociacao/api/negociacoes/${n.id}/pedido`, { confirmo_vencida: !!n.confirmo_vencida });
        toast('Negócio fechado e pedido gerado ✓');
        NEG.lista = []; if (S.view === 'neg_lista') renderLista(); if (S.view === 'neg_painel') renderPainel();
        pedidoGerado(n, r);
      } catch (e) { $('#fp-ok').disabled = false; toast(e.message, true); }
    };
  }

  function pedidoGerado(n, r) {
    const dr = $('#drawer'), pid = r.pedido_id;
    dr.innerHTML = `<span class="d-close">×</span>
      <h2>Pedido nº N${n.id} gerado ✓</h2>
      <div class="d-cod">${esc(n.fornecedor)} · negociação nº ${n.id}</div>
      <div class="neg-acoes" style="margin:12px 0 20px">
        <a class="btn" href="/negociacao/api/pedidos/${pid}.pdf" target="_blank" rel="noopener">PDF do pedido</a>
        <a class="btn" href="/negociacao/api/pedidos/${pid}.xlsx" title="Planilha de importação do pedido no ERP">Planilha do ERP</a>
      </div>
      <label class="muted" for="fp-email">Mandar ao fornecedor (o e-mail fica guardado na ficha dele)</label>
      <div style="display:flex;gap:8px;margin-top:6px"><input type="text" id="fp-email" class="fb-control" style="flex:1" placeholder="pedidos@fornecedor.com.br" value="${esc(r.email_pedidos || '')}">
        <button class="btn primary" id="fp-enviar">Enviar</button></div>
      <div class="neg-acoes" style="margin-top:22px"><button class="btn" id="fp-ver">Ver a negociação</button></div>`;
    dr.querySelector('.d-close').onclick = closeDrawer;
    $('#fp-ver').onclick = () => abrirDetalhe(n.id);
    $('#fp-enviar').onclick = async () => {
      const b = $('#fp-enviar'); b.disabled = true;
      try { await enviar(`/negociacao/api/pedidos/${pid}/enviar`, { email: $('#fp-email').value.trim() }); toast('Pedido enviado ao fornecedor ✓'); }
      catch (e) { toast(e.message, true); }
      b.disabled = false;
    };
  }

  // ═════════════════════════ REGISTRAR / EDITAR (tela cheia) ═════════════════════════
  const RASCUNHO = 'joga:neg:rascunho';
  let F = null;   // estado do formulário

  function novoEstado(neg) {
    return {
      id: neg ? neg.id : null, codfornec: neg ? neg.codfornec : null, fornecedor: neg ? neg.fornecedor : '',
      codcomprador: neg ? neg.codcomprador : null, tipo: neg ? neg.tipo : 'regular',
      entrega: neg ? (neg.entrega_prevista || '').slice(0, 10) : '', filial: neg ? neg.filial_entrega || '' : '', dia: null, prazo: neg && neg.id ? (neg.prazo_resposta || '').slice(0, 10) : maisDias(2),
      verba: neg && neg.verba_valor ? neg.verba_valor : '', verbaMotivo: neg ? neg.verba_motivo || '' : '',
      verbaVenc: neg ? (neg.verba_vencimento || '').slice(0, 10) : '', contra: neg ? neg.contrapartida || '' : '', obs: neg ? neg.obs || '' : '',
      q: (neg && neg.itens || []).reduce((m, it) => (m[it.codprod] = { qt: +it.qt_un, custo: +it.custo_un, oferta: +it.preco_oferta || 0 }, m), {}),
      campanha: neg && neg.campanha_id ? neg.campanha_id : '',
      filtro: '', soSug: false, sujo: false, dados: null, orc: null, carregando: false,
      editItens: neg ? neg.itens : null,
    };
  }

  function salvarRascunho() {
    if (!F || F.id || !F.codfornec) return;
    try { localStorage.setItem(RASCUNHO, JSON.stringify({ ...F, dados: null, orc: null, quando: Date.now() })); } catch (e) { /* sem espaço: segue */ }
  }
  const limparRascunho = () => { try { localStorage.removeItem(RASCUNHO); } catch (e) { /* nada */ } };

  async function abrirForm(neg) {
    const c = await contexto();
    if (c.papel === 'leitura') { toast('Seu acesso é de leitura.', true); return; }
    F = novoEstado(neg);
    if (!neg) {
      let r = null; try { r = JSON.parse(localStorage.getItem(RASCUNHO) || 'null'); } catch (e) { r = null; }
      if (r && r.codfornec && confirm(`Você tem uma negociação não salva com ${r.fornecedor}. Continuar de onde parou?`)) {
        F = { ...novoEstado(), ...r, dados: null, orc: null, sujo: true };
      } else if (r) limparRascunho();
    }
    let tela = $('#neg-tela');
    if (!tela) { tela = document.createElement('div'); tela.id = 'neg-tela'; tela.className = 'neg-tela'; document.body.appendChild(tela); }
    tela.hidden = false; document.documentElement.classList.add('neg-tela-aberta');
    pintarForm(c);
    if (F.codfornec) carregarFornecedor(c);
    else setTimeout(() => { const i = $('#nf-forn'); if (i) i.focus(); }, 30);
  }

  function fecharForm(forcar) {
    if (!forcar && F && F.sujo && !confirm('Sair sem salvar? O rascunho fica guardado neste navegador.')) return;
    const t = $('#neg-tela'); if (t) { t.hidden = true; t.innerHTML = ''; }
    document.documentElement.classList.remove('neg-tela-aberta');
    F = null;
  }

  // Esc fecha a tela de registro ANTES do handler da base (que fecharia a gaveta de trás)
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && F && !$('#neg-tela').hidden) { e.stopImmediatePropagation(); fecharForm(); }
    // Ctrl+Enter salva de qualquer campo (o botão principal decide se vai ao gestor)
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && F && F.dados && !$('#neg-tela').hidden) {
      const b = $('#nf-salvar'); if (b && !b.disabled) { e.preventDefault(); e.stopImmediatePropagation(); b.click(); }
    }
  }, true);

  async function carregarFornecedor(c) {
    F.carregando = true; pintarCorpo(c);
    try {
      const j = await getJSON(`/negociacao/api/fornecedor/${F.codfornec}?${qs({ unidade: unidade() })}`);
      F.dados = j; F.fornecedor = j.fornecedor.fornecedor;
      if (!F.codcomprador) F.codcomprador = c.papel === 'comprador' ? c.codcomprador : j.fornecedor.codcomprador;
      if (!F.filial) F.filial = j.filial_sugerida || ((c.filiais || [])[0] || {}).codfilial || '';
      if (!F.entrega) {
        F.entrega = maisDias((j.prazo && j.prazo.dias) || 7);
        F.entregaSugerida = true;              // a data veio do prazo real: se o dia estiver cheio, já vai para o livre
      }
      // ao editar: item que saiu da lista do fornecedor (fora de linha) continua na negociação
      (F.editItens || []).forEach(it => {
        if (!j.itens.some(p => p.codprod === it.codprod)) j.itens.unshift({ codprod: it.codprod, descricao: it.descricao, qtunitcx: it.qtunitcx, caixa: it.qtunitcx, custo_ult_ent: it.custo_ref, preco_venda: it.preco_venda, perc_ipi: it.perc_ipi, perc_st: it.perc_st, fora_da_lista: true });
      });
      if (!NEG.lista.length) await carregarLista().catch(() => []);
      await carregarOrcamento();
    } catch (e) { toast('Não foi possível carregar o fornecedor: ' + e.message, true); }
    F.carregando = false; pintarCorpo(c);
  }

  async function carregarOrcamento() {
    if (!F || !F.codcomprador) return;
    try { F.orc = await getJSON('/negociacao/api/orcamento?' + qs({ codcomprador: F.codcomprador, excluir: F.id, unidade: unidade() })); }
    catch (e) { F.orc = null; }
  }

  function itensDoForm() {
    if (!F.dados) return [];
    return F.dados.itens.filter(p => F.q[p.codprod] && F.q[p.codprod].qt > 0).map(p => ({
      codprod: p.codprod, descricao: p.descricao, qt_un: F.q[p.codprod].qt, custo_un: F.q[p.codprod].custo,
      custo_ref: p.custo_ult_ent || p.custo_unit || null, preco_venda: p.preco_venda || null,
      qtunitcx: fator(p) > 1 ? fator(p) : null, perc_ipi: p.perc_ipi || 0, perc_st: p.perc_st || 0,
      preco_oferta: F.campanha ? (F.q[p.codprod].oferta || null) : null,
    }));
  }
  const fator = p => +(p.caixa || p.qtunitcx || 0) || 0;

  function pintarForm(c) {
    const t = $('#neg-tela');
    t.innerHTML = `<div class="neg-tela-topo">
        <div><h2 class="neg-h">${F.id ? 'Editar negociação nº ' + F.id : 'Nova negociação'}</h2>
          <div class="muted">${F.id ? esc(F.fornecedor) : 'Comece pelo fornecedor: os produtos dele vêm com estoque, cobertura e último custo.'}</div></div>
        <button class="btn" id="nf-fechar" title="Esc">✕ Fechar</button></div>
      <div id="nf-corpo"></div>`;
    $('#nf-fechar').onclick = () => fecharForm();
    pintarCorpo(c);
  }

  function pintarCorpo(c) {
    const corpo = $('#nf-corpo'); if (!corpo) return;
    if (!F.codfornec) {
      corpo.innerHTML = `<div class="neg-busca-forn"><label class="neg-lbl">Fornecedor</label>
        <input type="text" id="nf-forn" class="search" placeholder="nome ou código do fornecedor…" autocomplete="off">
        <div id="nf-forn-res" class="neg-sugestoes"></div></div>`;
      ligarBuscaFornecedor(c);
      return;
    }
    if (F.carregando || !F.dados) { corpo.innerHTML = LOADER; return; }
    const d = F.dados, lead = d.lead;
    const donoForn = d.fornecedor.comprador;
    const avisoDono = c.papel === 'comprador' && d.fornecedor.codcomprador && d.fornecedor.codcomprador !== c.codcomprador
      ? `<div class="neg-alerta">Este fornecedor é da carteira de <b>${esc(donoForn)}</b>. A negociação fica com você.</div>` : '';
    corpo.innerHTML = `<div class="neg-form">
      <div class="neg-form-esq">
        ${avisoDono}
        <div class="neg-forn-linha">
          <div><span class="neg-lbl">Fornecedor</span><b>${esc(d.fornecedor.fornecedor)}</b>${F.id ? '' : ' <a href="#" id="nf-trocar" class="neg-mini">trocar</a>'}</div>
          <div><span class="neg-lbl">Comprador</span>${c.papel === 'gestor' ? `<select id="nf-comp" class="fb-control"></select>` : `<b>${esc(c.comprador_nome || '—')}</b>`}</div>
          <div><span class="neg-lbl">Prazo de entrega</span><b class="${d.prazo && d.prazo.atraso ? 'neg-ruim' : ''}">${esc(d.prazo ? d.prazo.texto : '—')}</b></div>
          ${d.entrega ? `<div title="${esc((d.entrega.conta || []).map(c => c.rotulo + ': ' + c.detalhe).join('\n'))}"><span class="neg-lbl">Nota de entrega</span><b class="${d.entrega.faixa === 'ruim' ? 'neg-ruim' : d.entrega.faixa === 'boa' ? 'neg-bom' : ''}">${d.entrega.nota == null ? 'poucas entregas' : d.entrega.nota + ' de 100'}${d.entrega.faltas ? ` · faltou ${d.entrega.faltas} de ${d.entrega.entregas}` : ''}</b></div>` : ''}
        </div>
        <div class="neg-campos">
          <div><span class="neg-lbl">Tipo</span><div class="chips">${Object.entries(c.tipos).map(([k, r]) => `<span class="chip ${F.tipo === k ? 'on' : ''}" data-tipo="${k}">${esc(r)}</span>`).join('')}</div></div>
          <label><span class="neg-lbl">Entrega prevista</span><input type="date" id="nf-entrega" value="${esc(F.entrega)}"></label>
          ${(c.filiais || []).length > 1 ? `<label><span class="neg-lbl">Entregar em</span><select id="nf-filial" class="fb-control">${c.filiais.map(f => `<option value="${esc(f.codfilial)}" ${String(F.filial) === String(f.codfilial) ? 'selected' : ''}>${esc(f.nome)}</option>`).join('')}</select></label>` : ''}
          <label><span class="neg-lbl">Resposta do fornecedor até</span><input type="date" id="nf-prazo" value="${esc(F.prazo)}"></label>
          ${(c.campanhas || []).length || F.campanha ? `<label title="Encarte, Instagram, e-commerce… O preço de oferta de cada produto vai para a aba Marketing"><span class="neg-lbl">Campanha de marketing</span><select id="nf-camp" class="fb-control"><option value="">Nenhuma</option>${(c.campanhas || []).map(k => `<option value="${k.id}" ${+F.campanha === k.id ? 'selected' : ''}>${esc(k.nome)} · ${dataBR(k.inicio)} a ${dataBR(k.fim)}</option>`).join('')}${F.campanha && !(c.campanhas || []).some(k => k.id === +F.campanha) ? `<option value="${F.campanha}" selected>Campanha nº ${F.campanha} (encerrada)</option>` : ''}</select></label>` : ''}
        </div>
        <div class="neg-itens-barra">
          <input type="text" id="nf-filtro" class="search" placeholder="filtrar produtos do fornecedor…" value="${esc(F.filtro)}">
          <label class="neg-toggle"><input type="checkbox" id="nf-sosug" ${F.soSug ? 'checked' : ''}> só com sugestão de compra</label>
          <span class="muted" id="nf-contagem"></span>
        </div>
        <div class="tbl-wrap neg-itens"><table><thead><tr>
          <th>Produto</th><th class="r" title="Disponível hoje">Estoque</th><th class="r" title="Dias de estoque com o disponível + o que já foi pedido">Cobertura</th>
          <th class="r">Já pedido</th><th class="r" title="Sugestão de compra do Compras — clique para usar">Sugestão</th>
          <th class="r">Últ. custo</th><th class="r">Venda</th><th class="r neg-col-in">Caixas</th><th class="r neg-col-in">Custo un.</th>
          ${F.campanha ? '<th class="r neg-col-in" title="Preço de venda na oferta (de → por). Vai para a aba Marketing">Preço oferta</th>' : ''}
          <th class="r" title="Cobertura depois de chegar esta compra">Fica com</th></tr></thead>
          <tbody id="nf-linhas"></tbody></table></div>
        <div class="neg-campos neg-campos3">
          <label><span class="neg-lbl">Verba do fornecedor (R$)</span><input type="text" inputmode="decimal" id="nf-verba" value="${esc(typeof F.verba === 'number' ? numIn(F.verba) : F.verba)}"></label>
          <label><span class="neg-lbl">Para quê</span><input type="text" id="nf-verba-mot" maxlength="200" placeholder="encarte, rebaixa, ponta de gôndola…" value="${esc(F.verbaMotivo)}"></label>
          <label><span class="neg-lbl">Vencimento da verba</span><input type="date" id="nf-verba-venc" value="${esc(F.verbaVenc)}"></label>
        </div>
        <label class="neg-campo-l"><span class="neg-lbl">O que o fornecedor pede em troca</span><input type="text" id="nf-contra" maxlength="500" placeholder="volume mínimo, outro item, prazo de pagamento…" value="${esc(F.contra)}"></label>
        <label class="neg-campo-l"><span class="neg-lbl">Observação</span><input type="text" id="nf-obs" maxlength="1000" value="${esc(F.obs)}"></label>
      </div>
      <aside class="neg-form-dir" id="nf-muda"></aside>
    </div>
    <div class="neg-rodape">
      <span class="muted neg-mini neg-atalhos">Enter: próximo produto · Ctrl+Enter: salvar · Esc: fechar</span>
      <button class="btn" id="nf-cancelar">Cancelar</button>
      ${c.papel === 'comprador' ? '<button class="btn" id="nf-salvar-aval">Salvar e pedir aval</button>' : ''}
      <button class="btn primary" id="nf-salvar">Salvar</button>
    </div>`;
    // comprador (gestor escolhe; padrão = o do fornecedor)
    const sel = $('#nf-comp');
    if (sel) {
      getJSON('/negociacao/api/compradores').then(j => {
        sel.innerHTML = (j.compradores || []).map(x => `<option value="${x.codcomprador}" ${x.codcomprador === F.codcomprador ? 'selected' : ''}>${esc(x.comprador)}</option>`).join('');
      }).catch(() => { sel.innerHTML = `<option value="${F.codcomprador || ''}">${esc(donoForn || '—')}</option>`; });
      sel.onchange = async () => { F.codcomprador = +sel.value; F.sujo = true; await carregarOrcamento(); pintarMuda(c); };
    }
    const tr = $('#nf-trocar'); if (tr) tr.onclick = e => { e.preventDefault(); F = { ...novoEstado(), sujo: false }; pintarForm(c); setTimeout(() => $('#nf-forn') && $('#nf-forn').focus(), 30); };
    corpo.querySelectorAll('[data-tipo]').forEach(x => x.onclick = () => { F.tipo = x.dataset.tipo; F.sujo = true; corpo.querySelectorAll('[data-tipo]').forEach(y => y.classList.toggle('on', y === x)); salvarRascunho(); });
    const liga = (id, k, cb) => { const el = $('#' + id); el.oninput = () => { F[k] = el.value; F.sujo = true; salvarRascunho(); if (cb) cb(); }; };
    liga('nf-entrega', 'entrega', () => { F.entregaSugerida = false; F.entregaAntes = null; checarDia(c); }); liga('nf-prazo', 'prazo'); liga('nf-verba', 'verba');
    const sf = $('#nf-filial'); if (sf) sf.onchange = () => { F.filial = sf.value; F.sujo = true; salvarRascunho(); checarDia(c); };
    const sc = $('#nf-camp'); if (sc) sc.onchange = () => { F.campanha = sc.value ? +sc.value : ''; F.sujo = true; salvarRascunho(); pintarCorpo(c); };
    checarDia(c);
    liga('nf-verba-mot', 'verbaMotivo'); liga('nf-verba-venc', 'verbaVenc'); liga('nf-contra', 'contra'); liga('nf-obs', 'obs');
    $('#nf-filtro').oninput = e => { F.filtro = e.target.value; pintarLinhas(c); };
    $('#nf-sosug').onchange = e => { F.soSug = e.target.checked; pintarLinhas(c); };
    $('#nf-cancelar').onclick = () => fecharForm();
    $('#nf-salvar').onclick = () => salvar(c, false);
    const sa = $('#nf-salvar-aval'); if (sa) sa.onclick = () => salvar(c, true);
    pintarLinhas(c);
    pintarMuda(c);
    const primeiro = corpo.querySelector('.nf-cx'); if (primeiro && !F.id) primeiro.focus();
  }

  /* O dia escolhido cabe no recebimento da filial? O servidor conta (mesma agenda do painel).
     A data que o sistema sugeriu pelo prazo pula sozinha para o próximo dia com vaga; a que a pessoa
     digitou, não — só avisa. */
  let timerDia = null;
  function checarDia(c) {
    clearTimeout(timerDia);
    timerDia = setTimeout(async () => {
      if (!F || !F.entrega || !F.filial) { if (F) { F.dia = null; pintarMuda(c); } return; }
      const pedido = F.entrega + '|' + F.filial;
      let j;
      try { j = await getJSON('/negociacao/api/entregas/checar?' + qs({ filial: F.filial, data: F.entrega, codfornec: F.codfornec, excluir: F.id, unidade: unidade() })); }
      catch (e) { return; }
      if (!F || F.entrega + '|' + F.filial !== pedido) return;          // a pessoa já mudou a data
      const r = j.disponivel ? j.resultado : null;
      if (r && !r.ok && r.proximo_livre && F.entregaSugerida) {
        F.entregaAntes = { data: F.entrega, motivo: r.motivo };
        F.entrega = r.proximo_livre; F.entregaSugerida = false;
        const inp = $('#nf-entrega'); if (inp) inp.value = F.entrega;
        return checarDia(c);
      }
      F.dia = r ? { ...r, filial: j.filial } : null;
      pintarMuda(c);
    }, 250);
  }

  function alertaDia(c) {
    const r = F.dia, ant = F.entregaAntes;
    const antes = ant && ant.data !== F.entrega ? `<div class="neg-alerta a-ok">Pelo prazo do fornecedor a entrega cairia em ${dataBR(ant.data)}, mas ${ant.motivo === 'lotado' ? 'o dia está cheio' : 'a loja não recebe nesse dia'}: sugerido ${dataBR(F.entrega)}.</div>` : '';
    if (!r) return antes;
    const usar = r.proximo_livre ? ` Próximo dia com vaga: <b>${r.proximo_dia_semana} ${dataBR(r.proximo_livre)}</b> <button class="btn sm" id="nf-usar-dia">Usar</button>` : '';
    if (r.motivo === 'sem_recebimento') return antes + `<div class="neg-alerta a-ruim"><b>${esc(r.filial)} não recebe ${r.dia_semana === 'sáb' || r.dia_semana === 'dom' ? 'no ' + r.dia_semana : 'na ' + r.dia_semana}.</b>${usar}</div>`;
    if (r.motivo === 'lotado') return antes + `<div class="neg-alerta a-ruim"><b>Dia cheio em ${esc(r.filial)}:</b> ${r.entregas} entregas já previstas para ${r.dia_semana} ${dataBR(F.entrega)}, capacidade ${r.capacidade} por dia.${usar}</div>`;
    if (r.ja_vem) return antes + `<div class="neg-alerta a-ok">Este fornecedor já entrega em ${esc(r.filial)} nesse dia: vem no mesmo caminhão.</div>`;
    return antes + (r.capacidade ? `<div class="muted neg-mini">${esc(r.filial)}: ${r.entregas} de ${r.capacidade} entregas previstas para ${r.dia_semana} ${dataBR(F.entrega)}.</div>` : '');
  }

  function ligarBuscaFornecedor(c) {
    const inp = $('#nf-forn'), res = $('#nf-forn-res');
    let timer = null, ultimo = '';
    const escolher = f => { F.codfornec = f.codfornec; F.fornecedor = f.fornecedor; F.sujo = true; carregarFornecedor(c); };
    inp.oninput = () => {
      clearTimeout(timer);
      const q = inp.value.trim();
      if (q.length < 2) { res.innerHTML = ''; return; }
      timer = setTimeout(async () => {
        ultimo = q;
        const j = await getJSON('/negociacao/api/fornecedores?' + qs({ q })).catch(() => ({ fornecedores: [] }));
        if (ultimo !== q) return;
        const L = j.fornecedores || [];
        res.innerHTML = L.length ? L.map((f, i) => `<div class="neg-sug ${i === 0 ? 'on' : ''}" data-i="${i}"><b>${esc(f.fornecedor)}</b> <span class="muted">· ${f.codfornec}${f.comprador ? ' · ' + esc(f.comprador) : ''}</span></div>`).join('')
          : '<div class="muted neg-sug">Nenhum fornecedor encontrado.</div>';
        res.querySelectorAll('[data-i]').forEach(x => x.onclick = () => escolher(L[+x.dataset.i]));
        inp.onkeydown = e => {
          const itens = [...res.querySelectorAll('[data-i]')]; if (!itens.length) return;
          let i = itens.findIndex(x => x.classList.contains('on'));
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); i = (i + (e.key === 'ArrowDown' ? 1 : itens.length - 1)) % itens.length; itens.forEach((x, k) => x.classList.toggle('on', k === i)); }
          if (e.key === 'Enter' && i >= 0) { e.preventDefault(); escolher(L[+itens[i].dataset.i]); }
        };
      }, 220);
    };
  }

  function coberturaDepois(p, qt) {
    if ((+p.giro_dia || 0) <= 0) return null;
    // ancorada no `cobertura_proj` do servidor (disponível + já pedido + a liberar), como o modal
    // de pedido: refazer o absoluto a partir de valores arredondados muda o resultado (ver estoque.js)
    const base = p.cobertura_proj == null ? 0 : +p.cobertura_proj;
    return base + (qt || 0) / p.giro_dia;
  }

  function pintarLinhas(c) {
    const tb = $('#nf-linhas'); if (!tb) return;
    const q = (F.filtro || '').toLowerCase();
    const lista = F.dados.itens.filter(p => (F.q[p.codprod] && F.q[p.codprod].qt > 0) ||
      ((!F.soSug || (p.sugestao_compra || 0) > 0) && (!q || String(p.codprod).includes(q) || (p.descricao || '').toLowerCase().includes(q))));
    tb.innerHTML = lista.map(p => {
      const fx = fator(p), x = F.q[p.codprod] || {}, emCx = fx > 1;
      const cx = x.qt ? (emCx ? x.qt / fx : x.qt) : '';
      const zerado = (p.qtdisp || 0) <= 0 && (p.giro_dia || 0) > 0;
      const cobAgora = (p.giro_dia || 0) > 0 ? (p.cobertura_proj == null ? 0 : p.cobertura_proj) : null;
      const sugCx = emCx ? (p.sugestao_cx || (p.sugestao_compra ? Math.ceil(p.sugestao_compra / fx) : 0)) : (p.sugestao_compra || 0);
      return `<tr class="${x.qt > 0 ? 'neg-sel' : ''}" data-cod="${p.codprod}">
        <td><span class="muted">${p.codprod}</span> ${esc(p.descricao || '')}${p.curva_abc ? ` <span class="neg-curva">${esc(p.curva_abc)}</span>` : ''}${zerado ? ' <span class="neg-tag t-ruim">zerado</span>' : ''}${p.fora_da_lista ? ' <span class="neg-tag">fora da lista</span>' : ''}
          <div class="neg-sub">${emCx ? 'caixa com ' + int(fx) : 'vendido por unidade'}${p.previsao_entrega ? ' · chega ' + dataBR(p.previsao_entrega) : ''}</div></td>
        <td class="r num">${p.qtdisp == null ? '—' : (emCx ? dec(p.qtdisp / fx, 0) + ' cx' : int(p.qtdisp))}</td>
        <td class="r num ${cobAgora != null && cobAgora < 15 ? 'neg-ruim' : ''}">${cobAgora == null ? '<span class="muted">sem giro</span>' : dec(cobAgora, 0) + 'd'}</td>
        <td class="r num">${(p.qtd_ja_pedida || 0) > 0 ? (emCx ? dec(p.qtd_ja_pedida / fx, 0) + ' cx' : int(p.qtd_ja_pedida)) : '—'}</td>
        <td class="r num">${sugCx > 0 ? `<a href="#" class="nf-usa" data-cod="${p.codprod}" data-cx="${sugCx}" title="Usar a sugestão">${int(sugCx)}${emCx ? ' cx' : ''}</a>` : '—'}</td>
        <td class="r num">${p.custo_ult_ent || p.custo_unit ? money(p.custo_ult_ent || p.custo_unit) : '—'}</td>
        <td class="r num">${p.preco_venda ? money(p.preco_venda) : '—'}</td>
        <td class="r neg-col-in"><input type="text" inputmode="decimal" autocomplete="off" class="nf-cx" data-cod="${p.codprod}" value="${cx === '' ? '' : numIn(cx)}" placeholder="${emCx ? 'cx' : 'un'}"></td>
        <td class="r neg-col-in"><input type="text" inputmode="decimal" autocomplete="off" class="nf-custo" data-cod="${p.codprod}" value="${numIn(x.custo)}" placeholder="${p.custo_ult_ent || p.custo_unit ? (+(p.custo_ult_ent || p.custo_unit)).toFixed(2).replace('.', ',') : ''}"></td>
        ${F.campanha ? `<td class="r neg-col-in"><input type="text" inputmode="decimal" autocomplete="off" class="nf-oferta" data-cod="${p.codprod}" value="${numIn(x.oferta)}" placeholder="${p.preco_venda ? 'de ' + (+p.preco_venda).toFixed(2).replace('.', ',') : 'R$'}"></td>` : ''}
        <td class="r num nf-depois" data-cod="${p.codprod}">${depoisTxt(p, x.qt)}</td></tr>`;
    }).join('') || `<tr><td colspan="${F.campanha ? 11 : 10}" class="empty">Nenhum produto com este filtro.</td></tr>`;
    tb.querySelectorAll('.nf-cx').forEach(inp => {
      inp.oninput = () => mudaQt(c, +inp.dataset.cod, inp.value);
      inp.onkeydown = proximaLinha(tb, inp);
    });
    tb.querySelectorAll('.nf-custo').forEach(inp => {
      inp.oninput = () => {
        const cod = +inp.dataset.cod; F.q[cod] = F.q[cod] || { qt: 0, custo: 0 }; F.q[cod].custo = num(inp.value); F.sujo = true; salvarRascunho(); pintarMuda(c);
      };
      inp.onkeydown = proximaLinha(tb, inp);
    });
    tb.querySelectorAll('.nf-oferta').forEach(inp => {
      inp.oninput = () => {
        const cod = +inp.dataset.cod; F.q[cod] = F.q[cod] || { qt: 0, custo: 0 }; F.q[cod].oferta = num(inp.value); F.sujo = true; salvarRascunho(); pintarMuda(c);
      };
      inp.onkeydown = proximaLinha(tb, inp);
    });
    tb.querySelectorAll('.nf-usa').forEach(a => a.onclick = e => {
      e.preventDefault(); const inp = tb.querySelector(`.nf-cx[data-cod="${a.dataset.cod}"]`); inp.value = a.dataset.cx; mudaQt(c, +a.dataset.cod, a.dataset.cx); inp.focus();
    });
    contagem();
  }

  // Enter (em caixas ou custo) → caixas do próximo produto. O Tab segue a ordem natural (caixas → custo → próximo).
  const proximaLinha = (tb, inp) => e => {
    if (e.key !== 'Enter' || e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    const tr = inp.closest('tr'); let nx = tr && tr.nextElementSibling;
    while (nx && !nx.querySelector('.nf-cx')) nx = nx.nextElementSibling;
    if (nx) { const alvo = nx.querySelector('.nf-cx'); alvo.focus(); alvo.select(); }
  };

  function depoisTxt(p, qt) {
    if (!(qt > 0)) return '<span class="muted">—</span>';
    const d = coberturaDepois(p, qt);
    if (d == null) return '<span class="muted" title="Item sem giro: não dá para medir em dias">sem giro</span>';
    return `<span class="${d > 120 ? 'neg-ruim' : ''}" title="${d > 120 ? 'Mais de 4 meses de estoque' : ''}">${dec(d, 0)}d</span>`;
  }

  function mudaQt(c, cod, valor) {
    const p = F.dados.itens.find(x => x.codprod === cod); if (!p) return;
    const fx = fator(p), n = Math.max(0, num(valor));
    F.q[cod] = F.q[cod] || { qt: 0, custo: 0 };
    F.q[cod].qt = fx > 1 ? n * fx : n;            // gravado SEMPRE em unidades
    if (n > 0 && !F.q[cod].custo) {             // custo começa no da última compra (o comprador ajusta)
      F.q[cod].custo = +(p.custo_ult_ent || p.custo_unit || 0);
      const ci = document.querySelector(`.nf-custo[data-cod="${cod}"]`); if (ci && F.q[cod].custo) ci.value = numIn(F.q[cod].custo);
    }
    F.sujo = true; salvarRascunho();
    const tr = document.querySelector(`#nf-linhas tr[data-cod="${cod}"]`);
    if (tr) { tr.classList.toggle('neg-sel', F.q[cod].qt > 0); tr.querySelector('.nf-depois').innerHTML = depoisTxt(p, F.q[cod].qt); }
    contagem(); pintarMuda(c);
  }

  function contagem() {
    const el = $('#nf-contagem'); if (!el || !F.dados) return;
    const n = itensDoForm().length;
    el.textContent = n ? `${n} ${n === 1 ? 'produto' : 'produtos'} na negociação` : `${F.dados.itens.length} produtos do fornecedor`;
  }

  function motivosLocais(nf) {
    const o = F.orc && F.orc.orcamento, out = [];
    const alc = F.orc && F.orc.alcada, sem = F.orc && F.orc.sem_limite;
    if (!sem && alc != null && nf > alc + 0.01) out.push(`passa da alçada (${R0(alc)}) em ${R0(nf - alc)}`);
    if (o && o.livre != null && o.livre - nf < -0.01) out.push(`estoura o orçamento do mês em ${R0(nf - o.livre)}`);
    return out;
  }

  function pintarMuda(c) {
    const el = $('#nf-muda'); if (!el || !F.dados) return;
    const itens = itensDoForm(), v = valores(itens), o = F.orc && F.orc.orcamento;
    const motivos = motivosLocais(v.nf);
    // mesmo produto em outra negociação aberta (canibalização)
    const meus = new Set(itens.map(i => i.codprod));
    const confl = NEG.lista.filter(n => ABERTOS.includes(n.status) && n.id !== F.id && (n.codprods || []).some(cp => meus.has(cp)));
    // entrega antes do prazo que o fornecedor costuma levar
    const lead = F.dados.prazo && F.dados.prazo.fonte === 'historico' ? F.dados.prazo.dias : null;
    const diasAte = F.entrega ? Math.round((new Date(F.entrega + 'T12:00') - new Date(hojeISO() + 'T12:00')) / 864e5) : null;
    const excesso = itens.map(i => [i, F.dados.itens.find(p => p.codprod === i.codprod)]).filter(([i, p]) => p && (coberturaDepois(p, i.qt_un) || 0) > 120);
    const livreDepois = o && o.livre != null ? o.livre - v.nf : null;
    const alc = F.orc ? F.orc.alcada : null;
    el.innerHTML = `<h3 class="neg-h3">O que esta compra muda</h3>
      ${itens.length ? '' : '<div class="muted neg-mini">Digite as caixas nos produtos negociados. Os números aparecem aqui.</div>'}
      <dl class="neg-muda">
        <dt>Valor com impostos</dt><dd>${R0(v.nf)}</dd>
        <dt>Mercadoria</dt><dd class="neg-dd-menor">${R0(v.merc)}</dd>
        <dt>Contra a última compra</dt><dd>${v.economia == null ? '—' : (Math.abs(v.economia) < 0.5 ? '<span class="muted">igual à última compra</span>' : v.economia > 0 ? `<span class="neg-bom">economia de ${R0(v.economia)}</span>` : `<span class="neg-ruim">${R0(-v.economia)} a mais</span>`)}</dd>
        <dt>Margem prevista</dt><dd>${v.margem == null ? '—' : dec(v.margem, 1) + '%'}</dd>
        <dt>Orçamento livre de ${esc((o && o.comprador) || 'comprador')} depois</dt>
        <dd>${o && o.livre != null ? `<span class="${livreDepois < 0 ? 'neg-ruim' : ''}">${R0(livreDepois)}</span><div class="neg-mini muted">de ${R0(o.meta)} no mês · comprado ${R0(o.comprado + (o.pendentes || 0))} · outras negociações ${R0(o.em_negociacao)}</div>` : '<span class="muted neg-mini">sem orçamento definido no mês</span>'}</dd>
        <dt>Alçada do comprador</dt><dd class="neg-dd-menor">${F.orc && F.orc.sem_limite ? 'sem limite' : (alc != null ? R0(alc) + ' por negociação' : 'não definida')}</dd>
      </dl>
      ${motivos.length ? `<div class="neg-alerta a-gestor"><b>Vai para o gestor:</b> ${motivos.map(esc).join('; ')}.${c.papel === 'gestor' ? ' Você é o gestor: fica liberada para fechar.' : ''}</div>`
        : (itens.length ? `<div class="neg-alerta a-ok">${c.papel === 'gestor' ? 'Dentro do orçamento e da alçada do comprador.' : 'Dentro da sua alçada e do orçamento: você fecha sozinho.'}</div>` : '')}
      ${confl.map(n => `<div class="neg-alerta a-ruim"><b>Produto já em negociação</b> com ${esc(n.fornecedor)} (${esc(n.comprador || '—')}, ${R0(n.valor_nf)}). Fechar as duas pode dobrar a compra.</div>`).join('')}
      ${excesso.length ? `<div class="neg-alerta">${excesso.length === 1 ? '1 produto fica' : excesso.length + ' produtos ficam'} com mais de 4 meses de estoque: ${excesso.slice(0, 3).map(([i]) => esc((i.descricao || '').split(' ').slice(0, 3).join(' '))).join(', ')}${excesso.length > 3 ? '…' : ''}.</div>` : ''}
      ${lead && diasAte != null && diasAte < lead ? `<div class="neg-alerta">A entrega pedida é em ${diasAte} dias, mas este fornecedor costuma levar ${dec(lead, 0)}.</div>` : ''}
      ${alertaDia(c)}
      ${painelOferta(c, itens)}`;
    const ud = $('#nf-usar-dia');
    if (ud) ud.onclick = () => { F.entrega = F.dia.proximo_livre; F.entregaAntes = null; F.sujo = true; $('#nf-entrega').value = F.entrega; salvarRascunho(); checarDia(c); };
    const bs = $('#nf-salvar'); if (bs) bs.textContent = motivos.length && c.papel !== 'gestor' ? 'Salvar e enviar ao gestor' : 'Salvar';
    const ba = $('#nf-salvar-aval'); if (ba) ba.hidden = !!motivos.length;
  }

  /* A oferta no painel do formulário: margem na oferta (ponderada, como a margem da negociação) contra a
     margem com o preço de hoje, e o aviso de item vendido abaixo do custo. */
  function painelOferta(c, itens) {
    if (!F.campanha) return '';
    const k = (c.campanhas || []).find(x => x.id === +F.campanha);
    const com = itens.filter(i => (+i.preco_oferta || 0) > 0);
    const prazoPassou = k && k.prazo_negociacao && k.prazo_negociacao.slice(0, 10) < hojeISO();
    if (!com.length) return `<h3 class="neg-h3" style="margin-top:16px">Oferta${k ? ': ' + esc(k.nome) : ''}</h3>
      ${prazoPassou ? `<div class="neg-alerta a-ruim">O prazo para negociar esta campanha acabou em ${dataBR(k.prazo_negociacao)}.</div>` : ''}
      <div class="muted neg-mini">Informe o preço de oferta nos produtos que entram na campanha. Os que ficarem em branco não vão para a aba Marketing.</div>`;
    let rec = 0, cus = 0, recN = 0, cusN = 0;
    com.forEach(i => { rec += i.qt_un * i.preco_oferta; cus += i.qt_un * i.custo_un; if (i.preco_venda > 0) { recN += i.qt_un * i.preco_venda; cusN += i.qt_un * i.custo_un; } });
    const mOf = rec > 0 ? 100 * (rec - cus) / rec : null, mNo = recN > 0 ? 100 * (recN - cusN) / recN : null;
    const abaixo = com.filter(i => i.preco_oferta < i.custo_un);
    return `<h3 class="neg-h3" style="margin-top:16px">Oferta${k ? ': ' + esc(k.nome) : ''}</h3>
      ${prazoPassou ? `<div class="neg-alerta a-ruim">O prazo para negociar esta campanha acabou em ${dataBR(k.prazo_negociacao)}.</div>` : ''}
      <dl class="neg-muda">
        <dt>Produtos na oferta</dt><dd>${com.length}</dd>
        <dt>Margem na oferta</dt><dd class="${mOf != null && mOf < 0 ? 'neg-ruim' : ''}">${mOf == null ? '—' : dec(mOf, 1) + '%'}</dd>
        <dt>Margem com o preço de hoje</dt><dd class="neg-dd-menor">${mNo == null ? '—' : dec(mNo, 1) + '%'}</dd>
      </dl>
      ${abaixo.length ? `<div class="neg-alerta a-ruim"><b>Abaixo do custo:</b> ${abaixo.slice(0, 3).map(i => esc((i.descricao || '').split(' ').slice(0, 3).join(' '))).join(', ')}${abaixo.length > 3 ? '…' : ''}.</div>` : ''}
      <div class="muted neg-mini">Ao salvar, os preços vão para a aba Marketing esperando a aprovação da direção comercial.</div>`;
  }

  async function salvar(c, pedirAval) {
    const itens = itensDoForm();
    if (!itens.length) { toast('Digite as caixas de ao menos um produto.', true); return; }
    const semCusto = itens.find(i => !(i.custo_un > 0));
    if (semCusto) { toast('Falta o custo de ' + (semCusto.descricao || semCusto.codprod) + '.', true); return; }
    const body = {
      unidade: unidade(), codfornec: F.codfornec, codcomprador: F.codcomprador, tipo: F.tipo,
      entrega_prevista: F.entrega || null, filial_entrega: F.filial || null, prazo_resposta: F.prazo || null, contrapartida: F.contra, obs: F.obs,
      verba_valor: num(F.verba) || null, verba_motivo: F.verbaMotivo, verba_vencimento: F.verbaVenc || null,
      campanha_id: F.campanha || null, itens, pedir_aval: !!pedirAval,
    };
    const botoes = document.querySelectorAll('.neg-rodape .btn'); botoes.forEach(b => b.disabled = true);
    try {
      const r = F.id ? await enviar('/negociacao/api/negociacoes/' + F.id, body, 'PUT') : await enviar('/negociacao/api/negociacoes', body);
      limparRascunho();
      const id = r.id;
      fecharForm(true);
      toast(r.status === 'gestor' ? 'Salva e enviada ao gestor ✓' : 'Negociação salva ✓');
      NEG.filtro.sit = 'andamento'; NEG.lista = [];
      if (S.view !== 'neg_lista') { S.view = 'neg_lista'; render(); } else renderLista();
      abrirDetalhe(id);
    } catch (e) {
      toast(e.message, true);
      botoes.forEach(b => b.disabled = false);
    }
  }

  // ═════════════════════════ PAINEL ═════════════════════════
  const PERIODOS = [['mes', 'Este mês'], ['7d', 'Últimos 7 dias'], ['mes_ant', 'Mês passado']];
  NEG.periodo = 'mes';

  async function renderPainel() {
    const el = $('#v-neg_painel');
    if (!el.dataset.pronto) el.innerHTML = LOADER;
    try {
      const [c, p] = await Promise.all([contexto(),
        getJSON('/negociacao/api/painel?' + qs({ periodo: NEG.periodo, unidade: unidade() })), carregarLista()]);
      el.dataset.pronto = '1';
      pintarPainel(c, p, el);
    } catch (e) {
      el.innerHTML = `<div class="empty">Não foi possível abrir o painel (${esc(e.message)}).</div>`;
    }
  }

  /* Barra do orçamento: comprado (inclui os pedidos da plataforma ainda não sincronizados) ·
     em negociação · livre. Passou do orçamento, o excesso aparece em vermelho no fim. */
  function barraOrc(o, fina) {
    if (!o || o.livre == null || !(o.meta > 0)) return `<div class="neg-barra ${fina ? 'fina' : ''} vazia" title="Sem orçamento definido"></div>`;
    const comp = (o.comprado || 0) + (o.pendentes || 0), neg = o.em_negociacao || 0;
    const base = Math.max(o.meta, comp + neg), dentro = Math.max(0, Math.min(neg, o.meta - comp));
    const fora = comp + neg - Math.max(o.meta, comp);
    const w = v => (100 * v / base).toFixed(2) + '%';
    return `<div class="neg-barra ${fina ? 'fina' : ''}" role="img" aria-label="Comprado ${R0(comp)}, em negociação ${R0(neg)}, orçamento ${R0(o.meta)}">
      <i class="b-comp" style="width:${w(Math.min(comp, base))}"></i><i class="b-neg" style="width:${w(dentro)}"></i>${fora > 0 ? `<i class="b-fora" style="width:${w(fora)}"></i>` : ''}</div>`;
  }

  function livreTxt(o) {
    if (!o || o.livre == null) return '<span class="muted">sem orçamento</span>';
    return o.livre < 0 ? `<span class="neg-ruim">estoura ${R0(-o.livre)}</span>` : `<b class="num">${R0(o.livre)}</b> <span class="muted">livres</span>`;
  }

  function pintarPainel(c, p, el) {
    const gestor = p.papel === 'gestor', comprador = p.papel === 'comprador';
    const t = p.total, r = p.resultado, eu = comprador ? (p.compradores[0] || {}) : null;
    const orcTopo = comprador ? (eu.orcamento || null) : t;
    const modelo = p.modelo_orcamento === 'comprador' ? 'orçamento definido pelo gestor' : '65% da venda líquida dos últimos 30 dias';
    el.innerHTML = `
      <div class="neg-topo">
        <div><h2 class="neg-h">${gestor ? 'Painel do gestor' : comprador ? 'Meu mês' : 'Painel'}</h2>
          <div class="muted">${gestor ? 'Quanto ainda dá para comprar, o que precisa da sua decisão e o que o time negociou.' : comprador ? 'Quanto você ainda pode comprar, o que está parado e o que você negociou.' : 'Visão de leitura do time de compras.'}</div></div>
        ${comprador ? '<button class="btn primary" id="neg-nova2">＋ Nova negociação</button>' : ''}
      </div>
      <div class="panel neg-orc-topo">
        <div class="neg-orc-cab">
          <div><div class="neg-lbl">Quanto ainda dá para comprar este mês</div>
            <div class="neg-grande ${orcTopo && orcTopo.livre < 0 ? 'neg-ruim' : ''}">${orcTopo && orcTopo.livre != null ? R0(Math.abs(orcTopo.livre)) : '—'}</div>
            <div class="muted">${orcTopo && orcTopo.livre != null ? (orcTopo.livre < 0 ? 'acima do orçamento se fechar tudo o que está em negociação' : `livres, de ${R0(orcTopo.meta)} de orçamento · ${modelo}`) : (p.orcamento_disponivel ? 'sem orçamento definido no mês' : 'orçamento indisponível agora (base do ERP fora)')}</div></div>
          ${comprador ? `<div class="neg-alc-box"><div class="neg-lbl">Sua alçada</div><b>${eu.sem_limite ? 'sem limite' : (eu.alcada_efetiva ? R0(eu.alcada_efetiva) : 'não definida')}</b><div class="muted neg-mini">por negociação</div></div>` : ''}
        </div>
        ${barraOrc(orcTopo)}
        ${orcTopo && orcTopo.livre != null ? `<div class="neg-leg"><span class="l-comp">Comprado <b class="num">${R0((orcTopo.comprado || 0) + (orcTopo.pendentes || 0))}</b></span>
          <span class="l-neg">Em negociação <b class="num">${R0(orcTopo.em_negociacao)}</b></span>
          <span class="l-livre">Livre <b class="num">${R0(Math.max(0, orcTopo.livre))}</b></span>
          ${!comprador && t.sem_orcamento ? `<span class="muted">${t.sem_orcamento} ${t.sem_orcamento === 1 ? 'comprador' : 'compradores'} sem orçamento no mês (fora da soma)</span>` : ''}</div>` : ''}
      </div>
      <div class="neg-duas">
        <div class="panel"><h3>${gestor ? 'Precisa de você' : 'Precisa de atenção'} <span class="muted">${p.precisa.length || ''}</span></h3>
          ${p.precisa.length ? `<div class="neg-precisa">${p.precisa.map((x, i) => `<div class="neg-pr t-${x.tipo}" data-i="${i}" tabindex="0">
              <div><b>${esc(x.titulo)}</b><div class="neg-sub">${esc(x.texto)}</div></div><b class="num">${x.tipo === 'dia_lotado' || x.valor == null ? '' : R0(x.valor)}</b></div>`).join('')}</div>`
            : '<div class="muted neg-mini">Nada parado: nenhuma decisão pendente.</div>'}</div>
        ${comprador ? listaCurta('Liberadas para fechar', NEG.lista.filter(n => n.status === 'liberada'), 'Nenhuma liberada esperando você.')
          : `<div class="panel"><h3>Por comprador</h3>${p.compradores.map(x => `<div class="neg-comp-l">
              <div><b>${esc(x.comprador)}</b><div class="neg-sub">${int(x.n_abertas)} em andamento${x.n_gestor ? ` · <span class="neg-ruim">${x.n_gestor} esperando você</span>` : ''}</div></div>
              ${barraOrc(x.orcamento, true)}<div class="r">${livreTxt(x.orcamento)}</div></div>`).join('')}</div>`}
      </div>
      <div class="panel" id="neg-entregas">${LOADER}</div>
      <div class="panel"><h3>O que ${comprador ? 'você negociou' : 'o time negociou'} <span class="chips neg-chips">${PERIODOS.map(([k, rr]) => `<span class="chip ${NEG.periodo === k ? 'on' : ''}" data-per="${k}">${rr}</span>`).join('')}</span></h3>
        <div class="kpi-grid">
          ${kpiSimples('Negociações registradas', int(r.registradas.n), null, R0(r.registradas.valor) + ' com impostos')}
          ${kpiSimples('Fechadas', int(r.fechadas.n), null, R0(r.fechadas.valor) + (r.taxa_fechamento != null ? ` · ${dec(r.taxa_fechamento, 0)}% das encerradas` : ''))}
          ${kpiSimples('Economia contra a última compra', R0(r.fechadas.economia), r.fechadas.economia > 0 ? 'var(--green)' : null, 'só das fechadas')}
          ${kpiSimples('Verba conquistada', R0(r.fechadas.verba), null, 'prometida nas fechadas')}
        </div>
        <div class="neg-duas neg-duas-in">
          <div><div class="d-sec">Por que não fecharam (${int(r.perdidas.n)})</div>
            ${r.perdidas.por_motivo.length ? r.perdidas.por_motivo.map(m => { const mx = Math.max(...r.perdidas.por_motivo.map(z => z.valor)) || 1; return `<div class="neg-mot">
              <span>${esc(m.rotulo)}</span><span class="neg-mot-b"><i style="width:${(100 * m.valor / mx).toFixed(1)}%"></i></span><span class="num">${int(m.n)} · ${R0(m.valor)}</span></div>`; }).join('')
              : '<div class="muted neg-mini">Nenhuma negociação perdida no período.</div>'}</div>
          ${comprador ? '' : `<div><div class="d-sec">Por comprador</div>${r.por_comprador.length ? `<table class="neg-tab-res"><thead><tr><th>Comprador</th><th class="r">Registradas</th><th class="r">Fechadas</th><th class="r">Valor fechado</th><th class="r">Economia</th><th class="r" title="Mediana de dias entre registrar e fechar">Dias até fechar</th></tr></thead><tbody>
            ${r.por_comprador.map(x => `<tr><td>${esc(x.comprador)}</td><td class="r num">${int(x.registradas)}</td><td class="r num">${int(x.fechadas)}</td><td class="r num">${R0(x.valor_fechado)}</td><td class="r num">${R0(x.economia)}</td><td class="r num">${x.dias_ate_fechar == null ? '—' : int(x.dias_ate_fechar)}</td></tr>`).join('')}</tbody></table>` : '<div class="muted neg-mini">Nada registrado no período.</div>'}</div>`}
        </div>
      </div>
      ${gestor ? compradoresEditaveis(p) : ''}`;
    // ligações
    const nv = $('#neg-nova2'); if (nv) nv.onclick = () => abrirForm();
    el.querySelectorAll('[data-per]').forEach(x => x.onclick = () => { NEG.periodo = x.dataset.per; renderPainel(); });
    el.querySelectorAll('.neg-pr').forEach(x => {
      const it = p.precisa[+x.dataset.i];
      const ir = () => {
        if (it.tipo === 'cotacao_aval') { abrirCotacao(it.cotacao_id); }
        else if (it.tipo === 'oferta') { abrirOferta(it.oferta_id); }
        else if (it.tipo === 'entrega') { abrirEntrega(it.entrega_id); }
        else if (it.tipo === 'dia_lotado') { NEG.diaSel = { filial: it.filial, data: it.data }; pintarEntregas(c, gestor); const pe = $('#neg-entregas'); if (pe) pe.scrollIntoView({ behavior: 'smooth' }); }
        else if (it.tipo === 'orcamento') { NEG.filtro = { sit: 'andamento', comp: (p.compradores.find(c2 => c2.codcomprador === it.codcomprador) || {}).comprador || '', q: '' }; S.view = 'neg_lista'; render(); }
        else abrirDetalhe(it.id);
      };
      x.onclick = ir; x.onkeydown = e => { if (e.key === 'Enter') ir(); };
    });
    ligarCurtas(el);
    if (gestor) ligarCompradores(p);
    pintarEntregas(c, gestor);
  }

  // ───── entregas dos próximos 14 dias × capacidade do recebimento (fase 5) ─────
  const ORIGEM = { pedido: 'pedido', fechada: 'fechada, sem pedido no ERP', negociacao: 'em negociação' };
  async function pintarEntregas(c, gestor) {
    const box = $('#neg-entregas'); if (!box) return;
    let j;
    try { j = NEG.entregas || await getJSON('/negociacao/api/entregas?' + qs({ unidade: unidade() })); }
    catch (e) { box.innerHTML = `<h3>Entregas previstas</h3><div class="muted neg-mini">${esc(e.message)}</div>`; return; }
    NEG.entregas = j; setTimeout(() => { NEG.entregas = null; }, 60000);
    if (!j.disponivel) { box.innerHTML = '<h3>Entregas previstas</h3><div class="muted neg-mini">Indisponível agora: sem os pedidos em aberto do ERP a agenda mentiria.</div>'; return; }
    const sel = NEG.diaSel && j.filiais.some(f => f.codfilial === NEG.diaSel.filial) ? NEG.diaSel : null;
    const cor = d => d.sem_recebimento ? 'e-fechado' : d.lotado ? 'e-lotado' : d.cheio ? 'e-cheio' : d.entregas ? 'e-ok' : 'e-vazio';
    const linhas = j.filiais.map(f => `<div class="neg-ent-l"><div class="neg-ent-nome"><b>${esc(f.nome)}</b><div class="neg-sub">${f.capacidade ? (f.do_agendamento ? 'até ' : '') + f.capacidade + ' entregas/dia' : 'sem limite definido'}</div></div>
      <div class="neg-ent-dias">${f.dias.map(d => `<button class="neg-ent-d ${cor(d)} ${sel && sel.filial === f.codfilial && sel.data === d.data ? 'sel' : ''}" data-f="${esc(f.codfilial)}" data-d="${d.data}"
          title="${d.dia_semana} ${dataBR(d.data)}: ${d.sem_recebimento ? 'não recebe' : d.entregas + ' entregas' + (f.capacidade ? ', capacidade ' + f.capacidade : '') + (d.em_negociacao ? ' (' + d.em_negociacao + ' em negociação)' : '')}">
          <span class="neg-ent-ds">${d.dia_semana}</span><span class="neg-ent-dd">${d.data.slice(8, 10)}</span><b>${d.sem_recebimento ? '–' : d.entregas}</b></button>`).join('')}</div></div>`).join('');
    let det = '';
    if (sel) {
      const f = j.filiais.find(x => x.codfilial === sel.filial), d = f && f.dias.find(x => x.data === sel.data);
      if (d) det = `<div class="neg-ent-det"><div class="d-sec">${esc(f.nome)} · ${d.dia_semana} ${dataBR(d.data)} · ${d.entregas} ${d.entregas === 1 ? 'entrega' : 'entregas'}${f.capacidade ? ', capacidade ' + f.capacidade : ''}${d.lotado ? ' · acima da capacidade' : ''}</div>
        ${d.lista.length ? `<table class="neg-tab-res"><tbody>${d.lista.map(e => `<tr ${['pedido', 'agendado'].includes(e.origem) ? '' : `class="neg-linha" data-id="${e.ref}" tabindex="0"`}><td>${esc(e.fornecedor || '—')}</td>
          <td class="muted">${e.origem === 'agendado' ? 'horário marcado: ' + esc(e.hora) : e.origem === 'pedido' ? 'pedido nº ' + e.ref + (e.estimada ? ' · data estimada pelo prazo' : '') : 'negociação nº ' + e.ref + ' · ' + ORIGEM[e.origem]}</td>
          <td class="r num">${e.valor != null ? R0(e.valor) : ''}</td></tr>`).join('')}</tbody></table>` : '<div class="muted neg-mini">Nenhuma entrega prevista.</div>'}</div>`;
    }
    const at = j.atrasados;
    box.innerHTML = `<h3>Entregas previstas nos próximos 14 dias <span class="muted neg-mini">${j.filiais.some(f => f.do_agendamento) ? 'horários marcados + ' : ''}pedidos em aberto no ERP + fechadas sem pedido + em negociação · um fornecedor no dia = 1 entrega</span></h3>
      <div class="neg-ent">${linhas}</div>
      <div class="neg-leg neg-ent-leg"><span><i class="e-ok"></i>com vaga</span><span><i class="e-cheio"></i>no limite</span><span><i class="e-lotado"></i>acima da capacidade</span><span><i class="e-fechado"></i>não recebe</span>
        ${at.n ? `<span class="neg-ruim">${at.n} ${at.n === 1 ? 'pedido atrasado' : 'pedidos atrasados'} até 30 dias (sem dia: pode chegar a qualquer hora)</span>` : ''}
        ${at.esquecidos ? `<span class="muted" title="Previsão vencida há mais de 30 dias: quase sempre pedido que ficou aberto no ERP sem ter sido cancelado">${at.esquecidos} em aberto no ERP há mais de 30 dias da previsão: conferir se ainda valem</span>` : ''}</div>
      ${det}
      ${!gestor ? '' : j.filiais.every(f => f.do_agendamento) ? '<div class="muted neg-mini" style="margin-top:10px">Quantas entregas cabem e os dias de recebimento vêm do Agendamento (docas e horários de cada loja).</div>' : capacidadeEditavel(c, j)}`;
    box.querySelectorAll('.neg-ent-d').forEach(b => b.onclick = () => {
      NEG.diaSel = sel && sel.filial === b.dataset.f && sel.data === b.dataset.d ? null : { filial: b.dataset.f, data: b.dataset.d };
      pintarEntregas(c, gestor);
    });
    box.querySelectorAll('.neg-ent-det .neg-linha').forEach(tr => tr.onclick = () => abrirDetalhe(+tr.dataset.id));
    const ok = $('#neg-cap-ok');
    if (ok) ok.onclick = async () => {
      const cap = {}; box.querySelectorAll('.neg-cap').forEach(i => { cap[i.dataset.f] = i.value || 0; });
      const sem = [...box.querySelectorAll('.neg-sem-rec.on')].map(x => +x.dataset.d);
      try { await enviar('/negociacao/api/config', { capacidade: cap, sem_recebimento: sem }, 'PUT'); NEG.ctx = null; NEG.entregas = null; toast('Recebimento salvo ✓'); renderPainel(); }
      catch (e) { toast(e.message, true); }
    };
    box.querySelectorAll('.neg-sem-rec').forEach(x => x.onclick = () => x.classList.toggle('on'));
  }

  function capacidadeEditavel(c, j) {
    const sem = new Set(j.sem_recebimento || []);
    return `<div class="neg-padrao neg-cap-box"><span>Recebimento:</span>
      ${j.filiais.map(f => `<label class="neg-cap-l">${esc(f.nome)} <input type="number" min="0" max="999" step="1" class="neg-cap" data-f="${esc(f.codfilial)}" value="${f.capacidade || ''}" placeholder="sem limite"> por dia</label>`).join('')}
      <span class="muted">não recebe:</span><span class="chips">${(c.dias_semana || []).map((d, i) => `<span class="chip neg-sem-rec ${sem.has(i) ? 'on' : ''}" data-d="${i}">${d}</span>`).join('')}</span>
      <button class="btn sm" id="neg-cap-ok">Salvar</button></div>`;
  }

  function compradoresEditaveis(p) {
    const porComp = p.modelo_orcamento === 'comprador';
    return `<div class="panel" id="neg-comps"><h3>Compradores: orçamento do mês e alçada
        ${porComp ? '<button class="btn sm" id="neg-copiar" title="Para quem ainda não tem orçamento neste mês">Copiar orçamento do mês passado</button>' : ''}</h3>
      <div class="neg-padrao"><span>Alçada padrão (quem não tem a sua):</span>
        <input type="text" inputmode="decimal" id="neg-padrao" value="${p.alcada_padrao ? int(p.alcada_padrao) : ''}" placeholder="sem alçada padrão">
        <button class="btn sm" id="neg-padrao-ok">Salvar</button>
        <span class="muted neg-mini">Passou da alçada ou do orçamento, a negociação vem para você antes de fechar.${porComp ? '' : ' O orçamento desta empresa é automático: 65% da venda dos últimos 30 dias.'}</span></div>
      <div class="tbl-wrap"><table><thead><tr><th>Comprador</th><th class="r">Orçamento do mês</th><th class="r">Comprado</th>
        <th class="r">Em negociação</th><th class="r">Livre</th><th class="r">Alçada por negociação</th><th>Sem limite</th><th></th></tr></thead><tbody>
        ${p.compradores.map(x => { const o = x.orcamento || {}; return `<tr data-cod="${x.codcomprador}">
          <td><b>${esc(x.comprador)}</b></td>
          <td class="r">${porComp ? `<input type="text" inputmode="decimal" class="neg-meta" value="${o.meta ? int(o.meta) : ''}" placeholder="sem orçamento">` : `<span class="num">${o.meta ? R0(o.meta) : '—'}</span>`}</td>
          <td class="r num">${o.meta ? R0((o.comprado || 0) + (o.pendentes || 0)) : '—'}</td>
          <td class="r num">${R0(o.em_negociacao || 0)}</td>
          <td class="r num ${o.livre != null && o.livre < 0 ? 'neg-ruim' : ''}">${o.livre == null ? '—' : R0(o.livre)}</td>
          <td class="r"><input type="text" inputmode="decimal" class="neg-alc" value="${x.alcada ? int(x.alcada) : ''}" placeholder="${p.alcada_padrao ? 'padrão ' + int(p.alcada_padrao) : 'não definida'}"></td>
          <td><input type="checkbox" class="neg-sem" ${x.sem_limite ? 'checked' : ''}></td>
          <td><button class="btn sm neg-alc-ok">Salvar</button></td></tr>`; }).join('')}
      </tbody></table></div></div>${enderecosEditaveis()}`;
  }

  // endereço de cada loja: é o "Entregar em" do pedido que o fornecedor recebe
  function enderecosEditaveis() {
    const c = NEG.ctx || {}, nomes = Object.entries(c.nomes_filial || {}), end = c.enderecos || {};
    return nomes.length ? `<div class="panel" id="neg-ends"><h3>Endereço de entrega de cada loja</h3>
      <div class="muted neg-mini" style="margin-bottom:8px">Vai no pedido que o fornecedor recebe. Em branco, sai o endereço da empresa.</div>
      ${nomes.map(([f, n]) => `<label class="neg-end"><span>${esc(n)}</span><input type="text" class="search" maxlength="200" data-end="${esc(f)}" value="${esc(end[f] || '')}" placeholder="rua, número, bairro, cidade, CEP"></label>`).join('')}
      <button class="btn sm" id="neg-ends-ok">Salvar</button></div>` : '';
  }

  function ligarCompradores(p) {
    const box = $('#neg-comps'); if (!box) return;
    const be = $('#neg-ends-ok'); if (be) be.onclick = async () => {
      const e = {}; document.querySelectorAll('#neg-ends [data-end]').forEach(i => { e[i.dataset.end] = i.value; });
      try { await enviar('/negociacao/api/config', { enderecos: e }, 'PUT'); NEG.ctx = null; toast('Endereços salvos ✓'); renderPainel(); } catch (x) { toast(x.message, true); }
    };
    $('#neg-padrao-ok').onclick = async () => {
      try { await enviar('/negociacao/api/config', { alcada_padrao: num($('#neg-padrao').value) || null }, 'PUT'); NEG.ctx = null; toast('Alçada padrão salva ✓'); renderPainel(); }
      catch (e) { toast(e.message, true); }
    };
    const cp = $('#neg-copiar');
    if (cp) cp.onclick = async () => {
      try { const j = await enviar('/negociacao/api/metas/copiar', {}); toast(j.copiadas ? `Orçamento copiado para ${j.copiadas} ${j.copiadas === 1 ? 'comprador' : 'compradores'} ✓` : 'Todos já têm orçamento neste mês.'); renderPainel(); }
      catch (e) { toast(e.message, true); }
    };
    box.querySelectorAll('tr[data-cod]').forEach(tr => {
      tr.querySelector('.neg-alc-ok').onclick = async () => {
        try {
          const cod = tr.dataset.cod, meta = tr.querySelector('.neg-meta');
          await enviar('/negociacao/api/compradores/' + cod, { alcada: num(tr.querySelector('.neg-alc').value) || null, sem_limite: tr.querySelector('.neg-sem').checked }, 'PUT');
          if (meta) await enviar(`/negociacao/api/compradores/${cod}/meta`, { meta: num(meta.value) }, 'PUT');
          NEG.ctx = null; toast('Salvo ✓'); renderPainel();
        } catch (e) { toast(e.message, true); }
      };
    });
  }

  function listaCurta(titulo, arr, vazio) {
    return `<div class="panel"><h3>${esc(titulo)} <span class="muted">${arr.length || ''}</span></h3>
      ${arr.length ? `<div class="neg-curta">${arr.map(n => `<div class="neg-curta-l" data-id="${n.id}" tabindex="0">
        <div><b>${esc(n.fornecedor)}</b><div class="neg-sub">${esc(n.comprador || '—')} · ${esc(n.primeiro || '')}${n.n_itens > 1 ? ` e mais ${n.n_itens - 1}` : ''}</div></div>
        <div class="r"><b class="num">${R0(n.valor_nf)}</b><div class="neg-sub">${badge(n.status)}</div></div></div>`).join('')}</div>`
        : `<div class="muted neg-mini">${esc(vazio)}</div>`}</div>`;
  }

  function ligarCurtas(el) {
    el.querySelectorAll('.neg-curta-l').forEach(x => {
      x.onclick = () => abrirDetalhe(+x.dataset.id);
      x.onkeydown = e => { if (e.key === 'Enter') abrirDetalhe(+x.dataset.id); };
    });
  }
  const kpiSimples = (r, v, cor, sub) => `<div class="card kpi"><div class="k-label">${esc(r)}</div><div class="k-value" ${cor ? `style="color:${cor}"` : ''}>${v}</div>${sub ? `<div class="k-sub">${sub}</div>` : ''}</div>`;

  // ═════════════════════════ COTAÇÕES ═════════════════════════
  async function renderCotacoes() {
    const el = $('#v-neg_cotacoes');
    if (!el.dataset.pronto) el.innerHTML = LOADER;
    try {
      const [c, j] = await Promise.all([contexto(), getJSON('/negociacao/api/cotacoes')]);
      el.dataset.pronto = '1';
      const L = j.cotacoes || [];
      el.innerHTML = `<div class="neg-topo"><div><h2 class="neg-h">Cotações</h2>
          <div class="muted">Mande um link para cada fornecedor: ele responde pelo celular e os preços caem aqui, lado a lado.</div></div>
          ${c.papel !== 'leitura' ? '<button class="btn primary" id="cot-nova">＋ Nova cotação</button>' : ''}</div>
        ${L.length ? `<div class="tbl-wrap"><table class="neg-tabela"><thead><tr><th>Cotação</th><th>Comprador</th><th>Resposta até</th>
          <th class="r">Produtos</th><th class="r">Responderam</th><th>Situação</th></tr></thead><tbody>
          ${L.map(x => `<tr class="neg-linha" data-cot="${x.id}" tabindex="0"><td><b>${esc(x.titulo)}</b><div class="neg-sub">criada em ${dataBR(x.criado_em)}</div></td>
            <td>${esc(x.comprador || '—')}</td><td class="${x.vencida ? 'neg-ruim' : ''}">${dataBR(x.prazo)}</td>
            <td class="r num">${int(x.n_itens)}</td><td class="r num">${int(x.n_resp)} de ${int(x.n_forn)}</td>
            <td>${situCot(x)}</td></tr>`).join('')}
          </tbody></table></div>` : `<div class="empty">Nenhuma cotação ainda.${c.papel !== 'leitura' ? ' Comece por <b>＋ Nova cotação</b>.' : ''}</div>`}
        <div class="panel" id="portal-contatos" style="margin-top:16px"><div class="muted neg-mini">Carregando os fornecedores no portal…</div></div>`;
      const nv = $('#cot-nova'); if (nv) nv.onclick = () => novaCotacao(c);
      pintarContatos(c);
      el.querySelectorAll('[data-cot]').forEach(tr => { tr.onclick = () => abrirCotacao(+tr.dataset.cot); tr.onkeydown = e => { if (e.key === 'Enter') abrirCotacao(+tr.dataset.cot); }; });
    } catch (e) { el.innerHTML = `<div class="empty">Não foi possível abrir as cotações (${esc(e.message)}).</div>`; }
  }

  // ═════════════ ENTREGA MARCADA que pede decisão (só com o Agendamento ligado): 1 clique, daqui mesmo ═════════════
  async function abrirEntrega(id) {
    telaCot(LOADER);
    const volta = () => { fecharCot(); renderPainel(); };
    let e;
    try { e = (await getJSON('/negociacao/api/entregas/' + id)).entrega; }
    catch (x) { telaCot(`<div class="empty">${esc(x.message)}</div><div class="neg-rodape"><button class="btn" id="en-fechar">Fechar</button></div>`); $('#en-fechar').onclick = volta; return; }
    const corte = e.corte_status === 'pendente', nota = e.nota === 'diferente' && !e.ciente;
    telaCot(`<div class="neg-tela-topo"><div><h2 class="neg-h">${esc(e.fornecedor)} ${corte ? 'quer entregar menos que o pedido' : 'mandou nota diferente do pedido'}</h2>
        <div class="muted">Entrega marcada para ${dataBR(e.dia)} às ${horaCurta(e.inicio)}, ${esc(e.local)}${e.pedidos.length ? ' · pedido ' + e.pedidos.join(', ') : ''}${e.obs ? ' · “' + esc(e.obs) + '”' : ''}</div></div>
        <button class="btn" id="en-fechar">✕ Fechar</button></div>
      ${corte ? `<div class="panel"><h3>O que vai a menos</h3><div class="tbl-wrap"><table class="neg-tabela"><thead><tr><th>Produto</th><th class="r">Pedido</th><th class="r">Vai</th><th class="r">Falta</th></tr></thead><tbody>
        ${e.cortes.map(i => `<tr><td>${esc(i.descricao)}</td><td class="r num">${int(i.qt_aberta)}</td><td class="r num">${int(i.qt_vai)}</td><td class="r num neg-ruim">${int(i.falta)}</td></tr>`).join('')}</tbody></table></div>
        <div class="muted neg-mini" style="margin-top:8px">${e.itens - e.cortes.length} de ${e.itens} produtos vão inteiros.</div></div>` : ''}
      ${nota ? `<div class="panel"><h3>Diferenças ${e.impacto ? `<span class="muted">${R0(e.impacto)}</span>` : ''}</h3><ul class="neg-dif">${e.divergencias.map(d => `<li><b>${esc(d.descricao || '')}</b>: ${esc(d.texto)}${d.valor ? ` <span class="neg-ruim">(${R0(d.valor)})</span>` : ''}</li>`).join('')}</ul>
        <div class="muted neg-mini">O fornecedor e o recebimento já foram avisados. A descarga não é bloqueada: combine com o fornecedor antes de o caminhão chegar.</div></div>` : ''}
      ${corte || nota ? '' : '<div class="empty">Já resolvida.</div>'}
      <div class="neg-rodape">${corte ? `${e.pode_esperar ? '<button class="btn" data-en="completar" title="Libera o horário; o fornecedor marca de novo quando tiver tudo">Esperar completar</button>' : ''}<button class="btn primary" data-en="aceitar">Aceitar a entrega menor</button>` : nota ? '<button class="btn primary" data-en="ciente">Estou ciente</button>' : ''}</div>`);
    $('#en-fechar').onclick = volta;
    document.querySelectorAll('[data-en]').forEach(b => b.onclick = async () => {
      document.querySelectorAll('[data-en]').forEach(x => { x.disabled = true; });
      try { await enviar(`/negociacao/api/entregas/${id}/${b.dataset.en}`, {}); toast({ aceitar: 'Aceita: horário confirmado ✓', completar: 'O fornecedor vai marcar de novo ✓', ciente: 'Anotado ✓' }[b.dataset.en]); volta(); }
      catch (x) { toast(x.message, true); abrirEntrega(id); }
    });
  }

  // ═════════════════════════ OPORTUNIDADES (o lote que o fornecedor oferece pelo portal) ═════════════════════════
  const SIT_OF = { nova: 's-gestor', aceita: 's-fechada', recusada: 's-perdida', retirada: '', vencida: 's-perdida' };
  async function renderOfertas() {
    const el = $('#v-neg_ofertas');
    if (!el.dataset.pronto) el.innerHTML = LOADER;
    try {
      const [, j] = await Promise.all([contexto(), getJSON('/negociacao/api/oportunidades')]);
      el.dataset.pronto = '1';
      const L = j.ofertas || [];
      el.innerHTML = `<div class="neg-topo"><div><h2 class="neg-h">Oportunidades</h2>
          <div class="muted">Lotes que os fornecedores ofereceram pelo portal. Abra para ver quanto tempo de estoque o lote dá, o custo com frete e a margem, e decida.</div></div></div>
        ${L.length ? `<div class="tbl-wrap"><table class="neg-tabela"><thead><tr><th>Oferta</th><th>Situação</th><th>Fornecedor</th><th>Entrega em</th>
          <th class="r">Unidades</th><th class="r">Custo un. com frete</th><th class="r">Total</th><th>Vale até</th></tr></thead><tbody>
          ${L.map(o => `<tr class="neg-linha" data-of="${o.id}" tabindex="0"><td><b>${esc(o.descricao)}</b><div class="neg-sub">${o.codprod ? 'código ' + o.codprod : 'sem produto ligado'} · ${dataBR(o.criado_em)}${o.contato ? ' · ' + esc(o.contato) : ''}</div></td>
            <td><span class="neg-st ${SIT_OF[o.situacao] || ''}">${esc(o.situacao_rotulo)}</span></td><td>${esc(o.fornecedor)}<div class="neg-sub">${esc(o.comprador || 'sem comprador')}</div></td><td>${esc(o.filial_nome)}</td>
            <td class="r num">${int(o.qt_un)}</td><td class="r num">${money(o.custo_un)}</td><td class="r num">${R0(o.total)}</td>
            <td>${dataBR(o.validade)}</td></tr>`).join('')}
          </tbody></table></div>` : `<div class="empty">Nenhuma oferta ainda. O fornecedor oferece em <b>${esc(location.host)}/fornecedor</b>; cadastre quem entra na aba Cotações, em "Fornecedores no portal".</div>`}`;
      el.querySelectorAll('[data-of]').forEach(tr => { const ir = () => abrirOferta(+tr.dataset.of); tr.onclick = ir; tr.onkeydown = e => { if (e.key === 'Enter') ir(); }; });
    } catch (e) { el.innerHTML = `<div class="empty">Não foi possível abrir as oportunidades (${esc(e.message)}).</div>`; }
  }

  async function abrirOferta(id) {
    telaCot(LOADER);
    let j;
    const volta = () => { fecharCot(); if (S.view === 'neg_painel') renderPainel(); else if (S.view === 'neg_ofertas') renderOfertas(); };
    try { j = await getJSON('/negociacao/api/oportunidades/' + id); }
    catch (e) { telaCot(`<div class="empty">${esc(e.message)}</div><div class="neg-rodape"><button class="btn" id="of-fechar">Fechar</button></div>`); $('#of-fechar').onclick = volta; return; }
    const o = j.oferta, a = j.analise;
    const dias = v => v == null ? 'não calculável' : int(v) + (v === 1 ? ' dia' : ' dias');
    const NIVEL = { ruim: 'a-ruim', bom: 'a-ok', atencao: '' };
    const cor = { ruim: 'var(--red)', bom: 'var(--green)' };
    const tem = c => a && (a.sinais || []).some(s => s.codigo === c);
    telaCot(`<div class="neg-tela-topo"><div><h2 class="neg-h">${esc(o.descricao)}</h2>
        <div class="muted">Oferta nº ${o.id} de ${esc(o.fornecedor)}${o.contato ? ' (' + esc(o.contato) + ')' : ''} · enviada em ${horaBR(o.criado_em)} · comprador ${esc(o.comprador || 'não definido')}</div>
        <div style="margin-top:6px"><span class="neg-st ${SIT_OF[o.situacao] || ''}">${esc(o.situacao_rotulo)}</span>${o.motivo_recusa ? ` <span class="muted">${esc(o.motivo_recusa)}</span>` : ''}${o.decidido_nome && o.situacao !== 'nova' ? ` <span class="muted neg-mini">por ${esc(o.decidido_nome)} em ${horaBR(o.decidido_em)}</span>` : ''}</div></div>
        <button class="btn" id="of-fechar">✕ Fechar</button></div>
      ${a && !a.sem_analise ? `<div class="kpi-grid">
        ${kpiSimples('Cobertura', `${dias(a.cobertura_atual)}${a.cobertura_com != null ? ' → ' + dias(a.cobertura_com) : ''}`, tem('excesso') ? cor.ruim : null,
          `${esc(a.unidade_nome || '')}: ${int(a.disponivel)} un, giro de ${dec(a.giro_dia, 1)} por dia${a.cobertura_com_aberto != null ? ` · com os ${int(a.pedido_aberto)} já pedidos: ${dias(a.cobertura_com_aberto)}` : ''}`)}
        ${kpiSimples('Custo por unidade, com frete', money(a.custo_un), tem('custo_acima') ? cor.ruim : tem('custo_abaixo') ? cor.bom : null,
          a.custo_ref ? `${a.custo_ref_fonte === 'cadastro' ? 'custo do cadastro' : 'última entrada'} ${money(a.custo_ref)}${a.custo_ref_data ? ' em ' + dataBR(a.custo_ref_data) : ''}` : 'sem custo anterior para comparar')}
        ${kpiSimples('Margem estimada', a.margem_pct == null ? '—' : dec(a.margem_pct, 1) + '%', tem('margem_negativa') ? cor.ruim : null,
          a.preco_venda ? `venda média ${money(a.preco_venda)} (${esc(a.venda_periodo)}) · antes de tributos e despesas` : 'sem venda recente')}
        ${kpiSimples('Total do lote', R0(a.total), null, `${int(a.qt_un)} un · mercadoria ${R0(a.mercadorias)} · ${a.frete ? 'frete ' + R0(a.frete) : 'sem frete'}`)}
      </div>` : ''}
      ${a ? (a.sinais || []).map(s => `<div class="neg-alerta ${NIVEL[s.nivel] || ''}">${esc(s.texto)}</div>`).join('') : '<div class="neg-alerta">Análise não guardada.</div>'}
      ${j.pode_decidir && !o.codprod ? `<div class="panel"><h3>Qual é o produto no cadastro?</h3><div class="neg-busca-l"><input type="text" id="of-prod" class="search" placeholder="buscar produto por nome ou código…" autocomplete="off"><div id="of-prod-res" class="neg-sugestoes"></div></div></div>` : ''}
      <div class="panel"><h3>O que o fornecedor ofereceu</h3><div class="neg-det-grid">
        <div><span class="muted">Lote</span><b>${int(o.qt_emb)} ${+o.emb_qt > 1 ? '× ' + int(o.emb_qt) + ' = ' + int(o.qt_un) + ' unidades' : 'unidades'}</b></div>
        <div><span class="muted">Preço</span><b>${money(o.preco_emb)}${+o.emb_qt > 1 ? ' por embalagem (' + money(o.preco_un) + ' a unidade)' : ' por unidade'}</b></div>
        <div><span class="muted">Frete</span><b>${o.sem_frete ? 'sem frete' : money(o.frete)}</b></div>
        <div><span class="muted">Pagamento</span><b>${esc(o.condicao_pgto || 'não informado')}</b></div>
        <div><span class="muted">Entrega</span><b>${o.prazo_dias != null ? int(o.prazo_dias) + ' dias · ' : ''}${esc(o.filial_nome)}</b></div>
        <div><span class="muted">Vale até</span><b>${dataBR(o.validade)}</b></div>
        ${o.obs ? `<div style="grid-column:1/-1"><span class="muted">Recado</span><b>${esc(o.obs)}</b></div>` : ''}</div></div>
      ${j.pode_decidir ? `<div id="of-recusa" class="neg-perda" hidden><input type="text" id="of-motivo" maxlength="300" class="search" placeholder="Por que não interessa? (fica só aqui dentro)"><button class="btn" id="of-recusa-ok">Confirmar recusa</button></div>` : ''}
      <div class="neg-rodape">${j.pode_decidir ? `<button class="btn" id="of-recusar">Recusar</button>${j.pode_aceitar ? '<button class="btn primary" id="of-aceitar">Aceitar e negociar</button>' : ''}` : ''}
        ${o.negociacao_id ? '<button class="btn primary" id="of-neg">Abrir a negociação</button>' : ''}</div>`);
    $('#of-fechar').onclick = volta;
    const abrirNeg = nid => { fecharCot(); NEG.lista = []; S.view = 'neg_lista'; render(); abrirDetalhe(nid); };
    const on = $('#of-neg'); if (on) on.onclick = () => abrirNeg(o.negociacao_id);
    const pr = $('#of-prod'); if (pr) typeahead(pr, $('#of-prod-res'), async q => (await getJSON('/negociacao/api/produtos/busca?' + qs({ q }))).produtos || [],
      x => `<b>${esc(x.descricao)}</b> <span class="muted">· ${x.codprod}</span>`, async x => {
      try { await enviar(`/negociacao/api/oportunidades/${id}/produto`, { codprod: x.codprod }, 'PUT'); abrirOferta(id); } catch (e) { toast(e.message, true); }
    });
    const rc = $('#of-recusar'); if (rc) rc.onclick = () => { $('#of-recusa').hidden = false; $('#of-motivo').focus(); };
    const ro = $('#of-recusa-ok'); if (ro) ro.onclick = async () => {
      try { await enviar(`/negociacao/api/oportunidades/${id}/recusar`, { motivo: $('#of-motivo').value.trim() }); toast('Oferta recusada ✓'); volta(); } catch (e) { toast(e.message, true); }
    };
    const ac = $('#of-aceitar'); if (ac) ac.onclick = async () => {
      ac.disabled = true;
      try {
        const r = await enviar(`/negociacao/api/oportunidades/${id}/aceitar`, { vistos: (a.sinais || []).map(s => s.codigo) });
        toast(r.status === 'gestor' ? 'Virou negociação e foi ao gestor ✓' : 'Virou negociação ✓'); abrirNeg(r.negociacao_id);
      } catch (e) { toast(e.message, true); abrirOferta(id); }        // dados mudaram ou já respondida: mostra como está agora
    };
  }

  // ── Portal do Fornecedor: quem do fornecedor entra (fase A) ──
  async function pintarContatos(c) {
    const el = $('#portal-contatos'); if (!el) return;
    let L = [];
    try { L = (await getJSON('/negociacao/api/portal/contatos')).contatos || []; }
    catch (e) { el.innerHTML = `<div class="muted neg-mini">Portal indisponível (${esc(e.message)}).</div>`; return; }
    const pode = c.papel !== 'leitura';
    el.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px"><div><h3 style="margin:0">Fornecedores no portal <span class="muted">${L.filter(x => x.ativo).length || ''}</span></h3>
        <div class="muted neg-mini">Quem do fornecedor entra em <b>${esc(location.host)}/fornecedor</b> com o próprio e-mail (sem senha) para responder as cotações e baixar os pedidos. Um representante pode atender vários fornecedores.</div></div>
        ${pode ? '<button class="btn sm primary" id="pc-novo">＋ Contato</button>' : ''}</div>
      ${L.length ? `<div class="tbl-wrap" style="margin-top:10px"><table class="neg-tabela"><thead><tr><th>Contato</th><th>Fornecedores</th><th>Último acesso</th><th>Situação</th></tr></thead><tbody>
        ${L.map(x => `<tr class="${pode ? 'neg-linha' : ''}" data-pc="${x.id}" tabindex="0"><td><b>${esc(x.nome || x.email)}</b><div class="neg-sub">${esc(x.email)}${x.telefone ? ' · ' + esc(x.telefone) : ''}</div></td>
          <td class="neg-mini">${x.fornecedores.map(f => esc(f.fornecedor || f.codfornec)).join(' · ')}</td>
          <td class="neg-mini">${x.ultimo_acesso ? dataBR(x.ultimo_acesso) + ' ' + horaCurta(x.ultimo_acesso) : '<span class="muted">nunca entrou</span>'}</td>
          <td>${x.ativo ? '<span class="neg-st s-fechada">ativo</span>' : '<span class="neg-st">desativado</span>'}</td></tr>`).join('')}</tbody></table></div>`
        : '<div class="muted neg-mini" style="margin-top:10px">Ninguém cadastrado ainda. Enquanto isso, o link avulso de cada cotação continua funcionando.</div>'}`;
    const nb = $('#pc-novo'); if (nb) nb.onclick = () => editarContato(c, null);
    if (pode) el.querySelectorAll('[data-pc]').forEach(tr => { const ir = () => editarContato(c, L.find(x => x.id === +tr.dataset.pc)); tr.onclick = ir; tr.onkeydown = e => { if (e.key === 'Enter') ir(); }; });
  }

  function editarContato(c, ct) {
    const F = new Map((ct ? ct.fornecedores : []).map(f => [f.codfornec, f]));
    telaCot(`<div class="neg-tela-topo"><div><h2 class="neg-h">${ct ? 'Contato no portal' : 'Novo contato no portal'}</h2>
        <div class="muted">Só entra quem estiver aqui e ativo. Ele vê apenas as cotações e os pedidos dos fornecedores marcados — nunca estoque, preço de venda ou oferta de outro fornecedor.</div></div>
        <button class="btn" id="pc-fechar">✕ Fechar</button></div>
      <div class="neg-cot-form"><div class="neg-campos">
        <label><span class="neg-lbl">E-mail (é com ele que entra)</span><input type="email" id="pc-email" maxlength="200" value="${esc(ct ? ct.email : '')}" placeholder="vendedor@distribuidor.com.br"></label>
        <label><span class="neg-lbl">Nome</span><input type="text" id="pc-nome" maxlength="120" value="${esc(ct && ct.nome || '')}"></label>
        <label><span class="neg-lbl">Telefone (opcional)</span><input type="text" id="pc-tel" maxlength="40" value="${esc(ct && ct.telefone || '')}"></label>
        ${ct ? `<label><span class="neg-lbl">Situação</span><select id="pc-ativo" class="fb-control"><option value="1" ${ct.ativo ? 'selected' : ''}>ativo</option><option value="0" ${ct.ativo ? '' : 'selected'}>desativado (sai na hora)</option></select></label>` : ''}
      </div>
      <div class="panel"><h3>Fornecedores que ele atende</h3>
        <div class="neg-busca-l"><input type="text" id="pc-forn" class="search" placeholder="buscar fornecedor…" autocomplete="off"><div id="pc-forn-res" class="neg-sugestoes"></div></div>
        <div id="pc-forns" class="neg-chips-forn"></div></div></div>
      <div class="neg-rodape"><button class="btn" id="pc-cancelar">Cancelar</button><button class="btn primary" id="pc-salvar">Salvar</button></div>`);
    const pintar = () => {
      $('#pc-forns').innerHTML = F.size ? [...F.values()].map(f => `<span class="neg-chip-f">${esc(f.fornecedor || f.codfornec)} <a href="#" data-tira="${f.codfornec}" title="Tirar">✕</a></span>`).join('') : '<span class="muted neg-mini">Nenhum ainda.</span>';
      $('#pc-forns').querySelectorAll('[data-tira]').forEach(a => a.onclick = e => { e.preventDefault(); F.delete(+a.dataset.tira); pintar(); });
    };
    pintar();
    typeahead($('#pc-forn'), $('#pc-forn-res'), async q => (await getJSON('/negociacao/api/fornecedores?' + qs({ q }))).fornecedores || [],
      x => `<b>${esc(x.fornecedor)}</b> <span class="muted">${x.codfornec}</span>`, x => { F.set(x.codfornec, x); pintar(); });
    const volta = () => { fecharCot(); renderCotacoes(); };
    $('#pc-fechar').onclick = $('#pc-cancelar').onclick = volta;
    $('#pc-salvar').onclick = async () => {
      const corpo = { email: $('#pc-email').value.trim(), nome: $('#pc-nome').value.trim(), telefone: $('#pc-tel').value.trim(),
                      ativo: $('#pc-ativo') ? $('#pc-ativo').value === '1' : true, fornecedores: [...F.keys()].map(k => ({ codfornec: k })) };
      try { await enviar('/negociacao/api/portal/contatos' + (ct ? '/' + ct.id : ''), corpo, ct ? 'PUT' : 'POST'); toast('Contato salvo ✓'); volta(); }
      catch (e) { toast(e.message, true); }
    };
    if (!ct) $('#pc-email').focus();
  }

  // tela cheia própria das cotações (a de negociação tem o seu estado em F)
  function telaCot(html) {
    let t = $('#neg-cot');
    if (!t) { t = document.createElement('div'); t.id = 'neg-cot'; t.className = 'neg-tela'; document.body.appendChild(t); }
    t.hidden = false; t.innerHTML = html; document.documentElement.classList.add('neg-tela-aberta');
    return t;
  }
  function fecharCot() { const t = $('#neg-cot'); if (t) { t.hidden = true; t.innerHTML = ''; } document.documentElement.classList.remove('neg-tela-aberta'); }
  document.addEventListener('keydown', e => { const t = $('#neg-cot'); if (e.key === 'Escape' && t && !t.hidden && !($('#neg-tela') && !$('#neg-tela').hidden)) { e.stopImmediatePropagation(); fecharCot(); } }, true);

  function typeahead(inp, box, buscar, rotulo, escolher) {
    let timer = null, L = [];
    inp.oninput = () => {
      clearTimeout(timer); const q = inp.value.trim();
      if (q.length < 2) { box.innerHTML = ''; return; }
      timer = setTimeout(async () => {
        L = await buscar(q).catch(() => []);
        box.innerHTML = L.length ? L.map((x, i) => `<div class="neg-sug ${i === 0 ? 'on' : ''}" data-i="${i}">${rotulo(x)}</div>`).join('') : '<div class="neg-sug muted">Nada encontrado.</div>';
        box.querySelectorAll('[data-i]').forEach(d => d.onclick = () => { escolher(L[+d.dataset.i]); inp.value = ''; box.innerHTML = ''; inp.focus(); });
      }, 220);
    };
    inp.onkeydown = e => {
      const it = [...box.querySelectorAll('[data-i]')]; if (!it.length) return;
      let i = it.findIndex(x => x.classList.contains('on'));
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); i = (i + (e.key === 'ArrowDown' ? 1 : it.length - 1)) % it.length; it.forEach((x, k) => x.classList.toggle('on', k === i)); }
      if (e.key === 'Enter' && i >= 0) { e.preventDefault(); escolher(L[+it[i].dataset.i]); inp.value = ''; box.innerHTML = ''; }
    };
  }

  function novaCotacao(c, preset) {
    const C = { itens: new Map(), forns: new Map() };
    ((preset && preset.itens) || []).forEach(it => {
      const fx = +it.qtunitcx > 1 ? +it.qtunitcx : 0;
      C.itens.set(it.codprod, { codprod: it.codprod, descricao: it.descricao, qtunitcx: it.qtunitcx, cx: fx ? Math.ceil((+it.qt_un || 0) / fx) : (+it.qt_un || 0) });
    });
    const horaPadrao = '17:00';
    const t = telaCot(`<div class="neg-tela-topo"><div><h2 class="neg-h">Nova cotação</h2>
        <div class="muted">Escolha os produtos e os atacadistas/distribuidores. Cada um recebe um link próprio, vê só os produtos e as quantidades, e informa preço, embalagem, quantidade disponível, frete e condições. No encerramento, o sistema apura a melhor combinação.</div></div>
        <button class="btn" id="cot-fechar">✕ Fechar</button></div>
      <div class="neg-cot-form">
        <div class="neg-campos">
          <label><span class="neg-lbl">Nome da cotação</span><input type="text" id="cot-titulo" maxlength="120" value="Cotação de ${dataBR(hojeISO())}"></label>
          <label><span class="neg-lbl">Encerra em</span><span class="neg-dh"><input type="date" id="cot-prazo" value="${maisDias(2)}" min="${hojeISO()}"><input type="time" id="cot-hora" value="${horaPadrao}" step="900"></span></label>
          ${(c.filiais || []).length ? `<label><span class="neg-lbl">Entregar em</span><select id="cot-filial" class="fb-control">${c.filiais.map(f => `<option value="${esc(f.codfilial)}">${esc(f.nome)}</option>`).join('')}</select></label>` : ''}
          <label><span class="neg-lbl">Prazo máximo de entrega (dias, opcional)</span><input type="text" inputmode="numeric" id="cot-pmax" maxlength="3" placeholder="sem limite"></label>
          <label class="neg-campo-l"><span class="neg-lbl">Recado para o fornecedor (opcional)</span><input type="text" id="cot-obs" maxlength="500" placeholder="ex.: preço com entrega no CD"></label>
        </div>
        <div class="neg-duas">
          <div class="panel"><h3>Produtos <span class="muted" id="cot-nitens"></span></h3>
            <div class="neg-busca-l"><input type="text" id="cot-prod" class="search" placeholder="buscar produto por nome ou código…" autocomplete="off"><div id="cot-prod-res" class="neg-sugestoes"></div></div>
            <div class="neg-busca-l"><input type="text" id="cot-sugforn" class="search" placeholder="ou puxar as sugestões de compra de um fornecedor…" autocomplete="off"><div id="cot-sugforn-res" class="neg-sugestoes"></div></div>
            <div id="cot-itens"></div></div>
          <div class="panel"><h3>Fornecedores que vão cotar <span class="muted" id="cot-nforn"></span></h3>
            <div class="muted neg-mini" style="margin-bottom:8px">O pedido mínimo (em mercadorias, sem frete; 0 se não houver) é obrigatório: a apuração não manda pedido abaixo dele. Fica gravado na ficha do fornecedor para as próximas.</div>
            <div class="neg-busca-l"><input type="text" id="cot-forn" class="search" placeholder="buscar fornecedor…" autocomplete="off"><div id="cot-forn-res" class="neg-sugestoes"></div></div>
            <div id="cot-forns" class="neg-chips-forn"></div></div>
        </div>
      </div>
      <div class="neg-rodape"><button class="btn" id="cot-cancelar">Cancelar</button><button class="btn primary" id="cot-criar">Criar e gerar os links</button></div>`);
    const pintar = () => {
      $('#cot-itens').innerHTML = C.itens.size ? `<table class="neg-cot-itens"><thead><tr><th>Produto</th><th class="r">Caixas</th><th class="r">Unidades</th><th></th></tr></thead><tbody>
        ${[...C.itens.values()].map(it => { const fx = +it.qtunitcx > 1 ? +it.qtunitcx : 0; return `<tr data-cod="${it.codprod}"><td><span class="muted">${it.codprod}</span> ${esc(it.descricao)}<div class="neg-sub">${fx ? 'caixa com ' + int(fx) : 'por unidade'}</div></td>
          <td class="r"><input type="text" inputmode="decimal" autocomplete="off" class="cot-cx" value="${numIn(it.cx)}" placeholder="${fx ? 'cx' : 'un'}"></td><td class="r num">${int((it.cx || 0) * (fx || 1))}</td>
          <td><a href="#" class="cot-tira" title="Tirar">✕</a></td></tr>`; }).join('')}</tbody></table>` : '<div class="muted neg-mini">Nenhum produto ainda.</div>';
      $('#cot-nitens').textContent = C.itens.size || '';
      $('#cot-forns').innerHTML = C.forns.size ? `<table class="neg-cot-itens"><thead><tr><th>Fornecedor</th><th class="r">Pedido mínimo (R$)</th><th>E-mail de pedidos</th><th></th></tr></thead><tbody>
        ${[...C.forns.values()].map(f => `<tr data-cf="${f.codfornec}"><td><b>${esc(f.fornecedor)}</b></td>
          <td class="r"><input type="text" inputmode="decimal" class="cot-min ${f.minimo == null || f.minimo === '' ? 'neg-falta' : ''}" value="${f.minimo == null ? '' : numIn(f.minimo) || '0'}" placeholder="obrigatório"></td>
          <td><input type="text" class="cot-email" value="${esc(f.email || '')}" placeholder="opcional (vai no pedido)"></td>
          <td><a href="#" data-tira="${f.codfornec}" title="Tirar">✕</a></td></tr>`).join('')}</tbody></table>` : '<div class="muted neg-mini">Nenhum fornecedor ainda.</div>';
      t.querySelectorAll('.cot-min').forEach(inp => inp.oninput = () => { const f = C.forns.get(+inp.closest('tr').dataset.cf); f.minimo = inp.value.trim() === '' ? null : num(inp.value); inp.classList.toggle('neg-falta', f.minimo == null); });
      t.querySelectorAll('.cot-email').forEach(inp => inp.oninput = () => { C.forns.get(+inp.closest('tr').dataset.cf).email = inp.value.trim(); });
      $('#cot-nforn').textContent = C.forns.size || '';
      t.querySelectorAll('.cot-cx').forEach(inp => inp.oninput = () => { const it = C.itens.get(+inp.closest('tr').dataset.cod); it.cx = num(inp.value); const fx = +it.qtunitcx > 1 ? +it.qtunitcx : 1; inp.closest('tr').children[2].textContent = int(it.cx * fx); });
      t.querySelectorAll('.cot-tira').forEach(a => a.onclick = e => { e.preventDefault(); C.itens.delete(+a.closest('tr').dataset.cod); pintar(); });
      t.querySelectorAll('[data-tira]').forEach(a => a.onclick = e => { e.preventDefault(); C.forns.delete(+a.dataset.tira); pintar(); });
    };
    typeahead($('#cot-prod'), $('#cot-prod-res'), async q => (await getJSON('/negociacao/api/produtos/busca?' + qs({ q }))).produtos || [],
      x => `<b>${esc(x.descricao)}</b> <span class="muted">· ${x.codprod}</span>`,
      x => { if (!C.itens.has(x.codprod)) C.itens.set(x.codprod, { codprod: x.codprod, descricao: x.descricao, qtunitcx: x.qtunitcx, cx: 0 }); pintar(); });
    typeahead($('#cot-sugforn'), $('#cot-sugforn-res'), async q => (await getJSON('/negociacao/api/fornecedores?' + qs({ q }))).fornecedores || [],
      x => `<b>${esc(x.fornecedor)}</b> <span class="muted">· sugestões de compra</span>`,
      async x => {
        try {
          const j = await getJSON(`/negociacao/api/fornecedor/${x.codfornec}?${qs({ unidade: unidade() })}`);
          const sug = j.itens.filter(p => (p.sugestao_compra || 0) > 0);
          sug.forEach(p => { if (!C.itens.has(p.codprod)) C.itens.set(p.codprod, { codprod: p.codprod, descricao: p.descricao, qtunitcx: fator(p), cx: fator(p) > 1 ? (p.sugestao_cx || Math.ceil(p.sugestao_compra / fator(p))) : p.sugestao_compra }); });
          toast(sug.length ? `${sug.length} produtos com sugestão de compra adicionados` : 'Este fornecedor não tem sugestão de compra agora.', !sug.length);
          pintar();
        } catch (e) { toast(e.message, true); }
      });
    typeahead($('#cot-forn'), $('#cot-forn-res'), async q => (await getJSON('/negociacao/api/fornecedores?' + qs({ q }))).fornecedores || [],
      x => `<b>${esc(x.fornecedor)}</b> <span class="muted">· ${x.codfornec}</span>`,
      async x => {
        C.forns.set(x.codfornec, { ...x, minimo: null, email: '' }); pintar();
        try {   // a ficha comercial do fornecedor preenche o mínimo e o e-mail (o comprador corrige)
          const j = await getJSON('/negociacao/api/fornecedores/fichas?cods=' + x.codfornec);
          const fi = j.fichas[String(x.codfornec)];
          if (fi && C.forns.has(x.codfornec)) { Object.assign(C.forns.get(x.codfornec), { minimo: fi.pedido_minimo, email: fi.email_pedidos || '' }); pintar(); }
        } catch (e) { /* sem ficha: o comprador digita */ }
      });
    pintar();
    $('#cot-fechar').onclick = $('#cot-cancelar').onclick = () => { if (!C.itens.size || confirm('Sair sem criar a cotação?')) fecharCot(); };
    $('#cot-criar').onclick = async () => {
      const itens = [...C.itens.values()].filter(it => it.cx > 0).map(it => ({ codprod: it.codprod, qt_un: it.cx * (+it.qtunitcx > 1 ? +it.qtunitcx : 1) }));
      if (!itens.length) { toast('Digite as caixas de ao menos um produto.', true); return; }
      if (!C.forns.size) { toast('Escolha ao menos um fornecedor.', true); return; }
      const semMin = [...C.forns.values()].filter(f => f.minimo == null || f.minimo === '' || Number.isNaN(f.minimo));
      if (semMin.length) { toast('Defina o pedido mínimo (0 se não houver): ' + semMin.map(f => f.fornecedor).join(', '), true); const i = t.querySelector('.cot-min.neg-falta'); if (i) i.focus(); return; }
      const b = $('#cot-criar'); b.disabled = true;
      try {
        const encerra = `${$('#cot-prazo').value}T${$('#cot-hora').value || horaPadrao}`;
        const fl = $('#cot-filial');
        const r = await enviar('/negociacao/api/cotacoes', { titulo: $('#cot-titulo').value, encerra_em: encerra, obs: $('#cot-obs').value,
          codfilial: fl ? fl.value : null, prazo_max_dias: $('#cot-pmax').value || null,
          unidade: unidade(), itens, fornecedores: [...C.forns.values()].map(f => ({ codfornec: f.codfornec, pedido_minimo: f.minimo, email_pedidos: f.email || null })) });
        $('#v-neg_cotacoes').dataset.pronto = '';
        mostrarLinks(r.links, $('#cot-titulo').value, r.encerra_em, () => abrirCotacao(r.id));
      } catch (e) { toast(e.message, true); b.disabled = false; }
    };
  }

  /* Os links aparecem UMA vez: o banco guarda só o hash do código. Depois, só gerando um novo. */
  function mostrarLinks(links, titulo, prazo, depois) {
    const ate = String(prazo || '').length > 10 ? `${dataBR(prazo)} às ${horaCurta(prazo)}` : dataBR(prazo);
    const msg = l => `Olá! Segue a cotação "${titulo}". Envie sua proposta até ${ate} por este link: ${l.url}`;
    openModal(`<h3>Links da cotação</h3>
      <div class="neg-alerta">Envie agora. Por segurança, o link não fica visível depois — se precisar, gere um novo (o antigo para de funcionar).</div>
      ${links.map((l, i) => `<div class="neg-link-l"><div><b>${esc(l.fornecedor)}</b><div class="neg-sub neg-url">${esc(l.url)}</div></div>
        <div class="neg-link-b"><button class="btn sm" data-copia="${i}">Copiar</button><a class="btn sm" target="_blank" rel="noopener noreferrer" href="https://wa.me/?text=${encodeURIComponent(msg(l))}">WhatsApp</a></div></div>`).join('')}
      <div class="m-acts"><button class="btn primary" id="m-ok">Pronto</button></div>`, true);
    document.querySelectorAll('[data-copia]').forEach(b => b.onclick = async () => {
      const l = links[+b.dataset.copia];
      try { await navigator.clipboard.writeText(msg(l)); toast('Copiado ✓'); } catch (e) { prompt('Copie o texto:', msg(l)); }
    });
    $('#m-ok').onclick = () => { closeModal(); if (depois) depois(); };
  }

  // situação da cotação na lista: aberta → encerrada/apurada → esperando o gestor → pedidos liberados
  const situCot = x => x.apuracao_status === 'liberada' ? '<span class="neg-st s-fechada">Pedidos liberados</span>'
    : x.apuracao_status === 'aguardando_gestor' ? '<span class="neg-st s-gestor">Esperando o gestor</span>'
    : x.apuracao_status === 'apurada' ? '<span class="neg-st s-liberada">Apurada</span>'
    : x.status === 'encerrada' || x.vencida ? '<span class="neg-st s-fornecedor">Encerrada, a apurar</span>' : '<span class="neg-st s-conversa">Aberta</span>';

  /* Mapa de vencedores (fase C): o resultado da apuração, com o motivo de cada decisão do sistema. */
  function mapaHTML(j) {
    const A = j.apuracao, alts = A.resultado.alternativas || [], idx = Math.min(A.escolhida || 0, alts.length - 1), alt = alts[idx] || {};
    const ST = { apurada: ['Apurada', 's-liberada'], aguardando_gestor: ['Esperando o gestor', 's-gestor'], liberada: ['Pedidos liberados', 's-fechada'] };
    const [rot, cls] = ST[A.status] || [A.status, ''];
    const n = A.resultado.itens_total;
    const forns = (alt.fornecedores || []).map(f => `<div class="neg-mapa-f">
        <div class="neg-mapa-fc"><b>${esc(f.fornecedor)}</b><span class="num"><b>${R0(f.total)}</b></span></div>
        <div class="neg-sub">${f.itens.length} ${f.itens.length === 1 ? 'item' : 'itens'} · mercadorias ${R0(f.mercadorias)} · ${f.frete ? 'frete ' + R0(f.frete) : (f.frete_informado ? 'sem frete' : '<span class="neg-ruim">frete não informado</span>')}
          · mínimo ${f.pedido_minimo ? R0(f.pedido_minimo) + ' (passou ' + R0(f.acima_do_minimo) + ')' : 'nenhum'}${f.prazo_dias != null ? ' · entrega em ' + f.prazo_dias + ' dias' : ''}${f.condicao_pgto ? ' · ' + esc(f.condicao_pgto) : ''}</div>
        <table class="neg-mapa-it">${f.itens.map(i => `<tr><td>${esc(i.descricao || i.codprod)}</td>
          <td class="r num">${i.emb_qt > 1 ? int(i.embalagens) + ' × ' + int(i.emb_qt) + ' = ' : ''}${int(i.qt_efetiva)} un</td><td class="r num">${R0(i.custo)}</td></tr>`).join('')}</table></div>`).join('');
    const lib = A.status === 'liberada' ? `<div class="neg-alerta a-ok">Liberados por ${esc(A.liberado_nome || '—')} em ${dataBR(A.liberado_em)} às ${horaCurta(A.liberado_em)}.</div>` : '';
    const esperando = A.status === 'aguardando_gestor' ? `<div class="neg-alerta a-gestor"><b>Esperando o gestor:</b> ${esc((A.motivos_aval || []).map(m => m.texto).join('; '))}.</div>` : '';
    const vai = A.status === 'apurada' && A.vai_ao_gestor ? `<div class="neg-alerta a-gestor"><b>Vai para o gestor ao liberar:</b> ${esc(A.motivos.map(m => m.texto).join('; '))}.</div>` : '';
    const botao = A.pode_liberar ? (A.status === 'aguardando_gestor' ? 'Liberar os pedidos (aval do gestor)' : A.vai_ao_gestor ? 'Enviar ao gestor' : 'Liberar os pedidos') : '';
    return `<div class="panel neg-mapa"><h3>Resultado da apuração <span class="neg-st ${cls}">${esc(rot)}</span>
        ${A.metodo === 'aproximado' ? '<span class="neg-st s-gestor" title="O otimizador não estava disponível no servidor: usado o passo a passo da especificação">apuração aproximada</span>' : ''}
        <span class="muted neg-mini">apurada em ${dataBR(A.apurado_em)} às ${horaCurta(A.apurado_em)}</span></h3>
      <div class="kpi-grid">
        ${kpiSimples('Itens atendidos', `${int(alt.atendidos || 0)} de ${int(n)}`, (alt.atendidos || 0) < n ? 'var(--orange)' : null, (alt.pendencias || []).length ? (alt.pendencias.length + ' pendente' + (alt.pendencias.length > 1 ? 's' : '')) : 'nenhuma pendência')}
        ${kpiSimples('Mercadorias', R0(alt.mercadorias || 0))}
        ${kpiSimples('Frete', R0(alt.frete || 0), null, (alt.fornecedores || []).length + ' pedido' + ((alt.fornecedores || []).length === 1 ? '' : 's'))}
        ${kpiSimples('Total com frete', R0(alt.total || 0))}
      </div>
      ${alts.length > 1 ? `<div class="neg-alerta"><b>Empate:</b> ${alts.length} combinações atendem os mesmos ${int(alt.atendidos)} itens pelo mesmo custo. Escolha uma:
        <span class="chips neg-chips">${alts.map((a, i) => `<span class="chip ${i === idx ? 'on' : ''}" data-alt="${i}">Opção ${i + 1}: ${(a.fornecedores || []).map(f => esc(f.fornecedor)).join(' + ')}</span>`).join('')}</span></div>` : ''}
      <div class="neg-mapa-g">${forns || '<div class="muted neg-mini">Nenhum fornecedor recebe pedido nesta apuração.</div>'}</div>
      ${(alt.redistribuidos || []).length ? `<div class="d-sec">Itens que mudaram de fornecedor pela regra do mínimo ou do frete</div><ul class="neg-dif">${alt.redistribuidos.map(r => `<li><b>${esc(r.descricao || '')}</b>: ${esc(r.texto)}</li>`).join('')}</ul>` : ''}
      ${(alt.pendencias || []).length ? `<div class="d-sec">Pendências (não viram pedido)</div><ul class="neg-dif">${alt.pendencias.map(p => `<li><b>${esc(p.descricao || p.codprod)}</b>: ${esc(p.motivo)}</li>`).join('')}</ul>` : ''}
      ${lib}${esperando}${vai}
      ${A.status === 'liberada' ? pedidosHTML(j) : ''}
      <div class="neg-link-b" style="margin-top:12px;justify-content:flex-end">
        ${A.pode_mexer ? '<button class="btn sm" id="apu-refazer" title="Recalcula com as propostas e preços atuais">Apurar de novo</button>' : ''}
        ${botao ? `<button class="btn primary" id="apu-liberar">${botao}</button>` : ''}</div>
    </div>`;
  }

  /* Pedidos gerados pela cotação liberada (fase D): e-mail ao fornecedor, PDF, planilha de importação
     do ERP (a mesma do Gestão de Estoque) e a volta do ERP — quando o pedido importado aparece lá, o
     comprador confirma e ele sai dos pendentes do Orçamento. */
  function pedidosHTML(j) {
    const P = j.pedidos || [];
    if (!P.length) return '<div class="muted neg-mini" style="margin-top:10px">Nenhum pedido gerado.</div>';
    const mail = pe => pe.email_status === 'enviado' ? `<span class="neg-st s-fechada" title="${esc(pe.email_para || '')}">e-mail enviado ${dataBR(pe.email_enviado_em)} ${horaCurta(pe.email_enviado_em)}</span>`
      : pe.email_status === 'falhou' ? `<span class="neg-st s-gestor" title="${esc(pe.email_info || '')}">e-mail não saiu</span><div class="neg-sub">${esc(pe.email_info || '')}</div>`
      : '<span class="neg-st">e-mail não enviado</span>';
    const erp = pe => !pe.no_erp ? '<span class="muted neg-mini">aguardando a importação no ERP</span>'
      : pe.no_erp.estado === 'confirmado' ? `<span class="neg-st s-fechada">no ERP: nº ${pe.no_erp.numped}</span>`
      : `<span class="neg-st s-conversa">provável no ERP: nº ${pe.no_erp.numped}</span> <button class="btn sm" data-erp-ok="${pe.id}" data-numped="${pe.no_erp.numped}">É este</button>`;
    return `<div class="d-sec" style="margin-top:14px">Pedidos gerados</div>
      <div class="tbl-wrap"><table class="neg-tab-res"><thead><tr><th>Pedido</th><th>Fornecedor</th><th class="r">Total</th><th>E-mail</th><th>ERP</th><th></th></tr></thead><tbody>
      ${P.map(pe => `<tr><td><b>${esc(pe.n_pedido)}</b><div class="neg-sub">${pe.n_itens} ${pe.n_itens === 1 ? 'item' : 'itens'}</div></td><td>${esc(pe.fornecedor)}</td>
        <td class="r num">${R0(pe.valor_nf)}</td><td>${mail(pe)}</td><td>${erp(pe)}</td>
        <td class="r" style="white-space:nowrap"><a class="btn sm" target="_blank" rel="noopener" href="/negociacao/api/cotacoes/${j.cotacao.id}/pedidos/${pe.id}.pdf">PDF</a>
          <a class="btn sm" href="/negociacao/api/pedidos/${pe.id}.xlsx" title="Planilha de importação do pedido no ERP">Planilha do ERP</a>
          ${j.pode_mexer ? `<button class="btn sm" data-reenviar="${pe.id}">${pe.email_status === 'enviado' ? 'Reenviar' : 'Enviar'} e-mail</button>` : ''}</td></tr>`).join('')}
      </tbody></table></div>
      <div class="muted neg-mini" style="margin-top:6px">Importe a planilha no ERP. Quando o pedido aparecer lá, confirme com "É este": ele deixa de contar como pendente no Orçamento.</div>`;
  }

  async function abrirCotacao(id) {
    const c = await contexto();
    telaCot(LOADER);
    let j;
    try { j = await getJSON('/negociacao/api/cotacoes/' + id); }
    catch (e) { telaCot(`<div class="empty">${esc(e.message)}</div><div class="neg-rodape"><button class="btn" onclick="this.closest('.neg-tela').hidden=true">Fechar</button></div>`); return; }
    const k = j.cotacao, m = j.comparativo, F2 = j.fornecedores, mexe = j.pode_mexer && j.aberta;
    const colF = m.fornecedores;
    const situ = f => f.revogado_em ? '<span class="neg-st s-perdida">link cancelado</span>' : f.respondido_em ? `<span class="neg-st s-fechada">respondeu ${dataBR(f.respondido_em)}</span>` : f.aberto_em ? '<span class="neg-st s-fornecedor">abriu, sem resposta</span>' : '<span class="neg-st">não abriu</span>';
    const t = telaCot(`<div class="neg-tela-topo"><div><h2 class="neg-h">${esc(k.titulo)}</h2>
        <div class="muted">${esc(k.comprador || '—')} · ${j.aberta ? 'encerra em ' + encerraTxt(k) : (k.encerrada_em && k.encerra_em && new Date(k.encerrada_em) < new Date(k.encerra_em)
          ? `encerrada em ${dataBR(k.encerrada_em)} às ${horaCurta(k.encerrada_em)}, antes da hora marcada (${encerraTxt(k)})` : 'encerrou em ' + encerraTxt(k))}${k.filial_nome ? ' · entrega em ' + esc(k.filial_nome) : ''}${k.prazo_max_dias != null ? ' · entrega em até ' + k.prazo_max_dias + ' dias' : ''}${k.obs ? ' · ' + esc(k.obs) : ''}</div></div>
        <div style="display:flex;gap:8px">${mexe ? '<button class="btn" id="cot-encerrar" title="Encerra antes da hora e apura">Encerrar e apurar</button>' : ''}<button class="btn" id="cot-fechar">✕ Fechar</button></div></div>
      ${j.apuracao ? mapaHTML(j) : ''}
      <div class="kpi-grid">
        ${kpiSimples('Pelo melhor preço de cada item', m.melhor_total ? R0(m.melhor_total) : '—', null, 'sem frete e sem a regra do mínimo')}
        ${kpiSimples(m.tudo_com ? 'Tudo com ' + m.tudo_com.fornecedor : 'Tudo com um só', m.tudo_com ? R0(m.tudo_com.total) : '—', null, m.tudo_com ? '' : 'ninguém cotou todos os itens ainda')}
        ${kpiSimples('Contra a última compra', m.economia == null ? '—' : (m.economia >= 0 ? 'economia de ' + R0(m.economia) : R0(-m.economia) + ' a mais'), m.economia > 0 ? 'var(--green)' : null)}
        ${kpiSimples('Responderam', `${int(m.n_respondidos)} de ${int(F2.length)}`)}
      </div>
      <div class="panel"><h3>Preços por unidade <span class="muted neg-mini">riscado = não concorre (passe o mouse ou toque para ver o motivo) · sobra pela embalagem até ${int(j.teto_sobra_pct)}%</span></h3><div class="tbl-wrap"><table class="neg-cot-mat"><thead><tr><th>Produto</th><th class="r">Unidades</th><th class="r">Última compra</th>
        ${colF.map(f => `<th class="r">${esc(f.fornecedor)}</th>`).join('')}<th></th></tr></thead><tbody>
        ${m.itens.map(l => `<tr><td><span class="muted">${l.codprod}</span> ${esc(l.descricao || '')}</td><td class="r num">${int(l.qt_un)}</td><td class="r num muted">${l.custo_ref ? money(l.custo_ref) : '—'}</td>
          ${colF.map(f => { const v = l.ofertas[f.id], d = (l.detalhe || {})[f.id] || {};
            if (d.motivo === 'não atende') return '<td class="r neg-mini muted">não atende</td>';
            if (!v) return '<td class="r num"><span class="muted">—</span></td>';
            const extra = d.elegivel ? (d.emb_qt > 1 ? `<div class="neg-sub">${int(d.embalagens)} × ${int(d.emb_qt)} = ${int(d.qt_efetiva)} un${d.sobra_pct ? ' (+' + dec(d.sobra_pct, 0) + '%)' : ''}</div>` : '') : `<div class="neg-sub neg-ruim">${esc(d.motivo || '')}</div>`;
            return `<td class="r num ${d.elegivel && f.id === l.melhor_forn ? 'neg-melhor' : ''} ${d.elegivel ? '' : 'neg-fora'}" title="${esc(d.elegivel ? money(d.custo) + ' por ' + int(d.qt_efetiva) + ' un' : d.motivo || '')}">${money(v)}${extra}</td>`; }).join('')}
          <td class="r">${l.melhor_forn && c.papel !== 'leitura' ? `<button class="btn sm" data-neg-item="${l.item_id}">Negociar</button>` : ''}</td></tr>`).join('')}
        <tr class="neg-cot-tot"><td colspan="3"><b>Total</b> <span class="muted">(só os itens que concorrem, sem frete)</span></td>${colF.map(f => `<td class="r num"><b>${f.total ? R0(f.total) : '—'}</b><div class="neg-sub">${f.n_cotados} de ${m.itens.length}${f.pedido_minimo ? ' · mín. ' + R0(f.pedido_minimo) : ''}</div></td>`).join('')}<td></td></tr>
      </tbody></table></div></div>
      <div class="panel"><h3 style="display:flex;justify-content:space-between;align-items:center;gap:10px">Fornecedores
        ${mexe && Object.keys(j.portal || {}).length ? '<button class="btn sm" id="cot-avisar" title="Manda um e-mail aos contatos do portal dos fornecedores que ainda podem responder">Avisar pelo portal</button>' : ''}</h3>
        ${F2.map(f => { const pf = colF.find(x => x.id === f.id) || {}; return `<div class="neg-cot-f" data-fid="${f.id}">
          <div><b>${esc(f.fornecedor)}</b> ${situ(f)}${f.versao > 1 ? ` <span class="muted neg-mini">versão ${f.versao}</span>` : ''}${(j.portal || {})[f.codfornec] ? ` <span class="neg-tag" title="contatos ativos no Portal do Fornecedor">${j.portal[f.codfornec]} no portal</span>` : ''}<div class="neg-sub">${[
            f.pedido_minimo != null ? 'mínimo ' + (f.pedido_minimo ? R0(f.pedido_minimo) : 'nenhum') : 'sem pedido mínimo definido',
            f.respondido_em ? (f.sem_frete ? 'sem frete' : f.frete != null ? 'frete ' + R0(f.frete) : 'frete não informado') : '',
            f.condicao_pgto ? esc(f.condicao_pgto) : '', f.prazo_dias != null ? 'entrega em ' + f.prazo_dias + ' dias' : '',
            f.validade ? 'válida até ' + dataBR(f.validade) : '', f.obs ? esc(f.obs) : '', f.origem === 'comprador' ? 'preço digitado pelo comprador' : ''].filter(Boolean).join(' · ')}</div></div>
          <div class="neg-link-b">${pf.n_cotados && c.papel !== 'leitura' ? '<button class="btn sm primary" data-neg-forn>Negociar com ele</button>' : ''}
            ${mexe ? `<button class="btn sm" data-digitar>Digitar preços</button><button class="btn sm" data-link>Novo link</button>${f.revogado_em ? '' : '<button class="btn sm" data-revogar>Cancelar link</button>'}` : ''}</div>
          <div class="neg-digitar" hidden></div></div>`; }).join('')}
        ${mexe ? '<div class="neg-busca-l" style="margin-top:12px"><input type="text" id="cot-addf" class="search" placeholder="adicionar fornecedor…" autocomplete="off"><div id="cot-addf-res" class="neg-sugestoes"></div></div>' : ''}
      </div>
      <div class="neg-rodape"><button class="btn" id="cot-fechar2">Fechar</button></div>`);
    const recarregar = () => { $('#v-neg_cotacoes').dataset.pronto = ''; abrirCotacao(id); };
    $('#cot-fechar').onclick = $('#cot-fechar2').onclick = () => { fecharCot(); renderCotacoes(); };
    const en = $('#cot-encerrar'); if (en) en.onclick = async () => {
      if (!confirm('Encerrar agora e apurar? Os links param de aceitar proposta (quem ainda não respondeu fica de fora).')) return;
      try { await enviar(`/negociacao/api/cotacoes/${id}/apurar`, { encerrar: true }); recarregar(); } catch (e) { toast(e.message, true); }
    };
    const av = $('#cot-avisar'); if (av) av.onclick = async () => {
      av.disabled = true;
      try {
        const r = await enviar(`/negociacao/api/cotacoes/${id}/avisar-portal`, {});
        const sem = r.sem_contato && r.sem_contato.length ? ` Sem contato no portal: ${r.sem_contato.join(', ')} (mande o link).` : '';
        toast(r.enviados ? `Aviso enviado a ${r.enviados} contato(s).${sem}` : `Nenhum e-mail saiu${r.motivo ? ': ' + r.motivo : ''}.${sem}`, !r.enviados);
      } catch (e) { toast(e.message, true); }
      av.disabled = false;
    };
    const rf = $('#apu-refazer'); if (rf) rf.onclick = async () => { try { await enviar(`/negociacao/api/cotacoes/${id}/apurar`, {}); toast('Apurada de novo ✓'); recarregar(); } catch (e) { toast(e.message, true); } };
    t.querySelectorAll('[data-alt]').forEach(ch => ch.onclick = async () => { try { await enviar(`/negociacao/api/cotacoes/${id}/escolher`, { alternativa: +ch.dataset.alt }); recarregar(); } catch (e) { toast(e.message, true); } });
    t.querySelectorAll('[data-reenviar]').forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { await enviar(`/negociacao/api/cotacoes/${id}/pedidos/${b.dataset.reenviar}/reenviar`, {}); toast('E-mail enviado ✓'); recarregar(); }
      catch (e) { toast(e.message, true); b.disabled = false; }
    });
    t.querySelectorAll('[data-erp-ok]').forEach(b => b.onclick = async () => {
      try { await enviar(`/negociacao/api/cotacoes/${id}/pedidos/${b.dataset.erpOk}/erp`, { numped: +b.dataset.numped }); toast('Ligado ao pedido do ERP ✓'); recarregar(); }
      catch (e) { toast(e.message, true); }
    });
    const lb = $('#apu-liberar'); if (lb) lb.onclick = async () => {
      lb.disabled = true;
      try {
        const r = await enviar(`/negociacao/api/cotacoes/${id}/liberar`, {});
        const falhas = (r.emails || []).filter(x => !x.enviado);
        toast(r.status === 'aguardando_gestor' ? 'Enviada ao gestor: passa da alçada ou do orçamento'
          : falhas.length ? `Pedidos gerados. ${falhas.length} e-mail(s) não saíram: veja abaixo.` : 'Pedidos gerados e enviados ✓', r.status === 'aguardando_gestor' || !!falhas.length);
        recarregar();
      } catch (e) { toast(e.message, true); lb.disabled = false; }
    };
    const itemPorId = new Map(m.itens.map(l => [l.item_id, l]));
    const negociar = (forn, linhas) => {
      fecharCot();
      abrirForm({ codfornec: forn.codfornec, fornecedor: forn.fornecedor, tipo: 'cotacao',
        itens: linhas.map(l => ({ codprod: l.codprod, descricao: l.descricao, qt_un: l.qt_un, custo_un: l.ofertas[forn.id], qtunitcx: l.qtunitcx, custo_ref: l.custo_ref })) });
    };
    t.querySelectorAll('[data-neg-item]').forEach(b => b.onclick = () => { const l = itemPorId.get(+b.dataset.negItem); const f = colF.find(x => x.id === l.melhor_forn); negociar(f, [l]); });
    t.querySelectorAll('.neg-cot-f').forEach(box => {
      const fid = +box.dataset.fid, f = colF.find(x => x.id === fid), fr = F2.find(x => x.id === fid);
      const nf = box.querySelector('[data-neg-forn]'); if (nf) nf.onclick = () => negociar(f, m.itens.filter(l => l.ofertas[fid]));
      const lk = box.querySelector('[data-link]'); if (lk) lk.onclick = async () => {
        if (!confirm('Gerar um link novo? O link anterior deste fornecedor para de funcionar.')) return;
        try { const r = await enviar(`/negociacao/api/cotacoes/${id}/fornecedores/${fid}/link`, {}); mostrarLinks([{ fornecedor: fr.fornecedor, url: r.url }], k.titulo, k.prazo, recarregar); } catch (e) { toast(e.message, true); }
      };
      const rv = box.querySelector('[data-revogar]'); if (rv) rv.onclick = async () => {
        if (!confirm('Cancelar o link deste fornecedor? Ele não consegue mais responder.')) return;
        try { await enviar(`/negociacao/api/cotacoes/${id}/fornecedores/${fid}/revogar`, {}); recarregar(); } catch (e) { toast(e.message, true); }
      };
      const dg = box.querySelector('[data-digitar]'); if (dg) dg.onclick = () => {
        const d = box.querySelector('.neg-digitar'); d.hidden = !d.hidden;
        d.innerHTML = `<div class="neg-mini muted">Preço por unidade recebido por WhatsApp ou telefone (vazio = não cotou):</div>
          ${m.itens.map(l => `<label class="neg-dig-l"><span>${esc(l.descricao || l.codprod)}</span><input type="text" inputmode="decimal" data-item="${l.item_id}" value="${l.ofertas[fid] ? String(l.ofertas[fid]).replace('.', ',') : ''}"></label>`).join('')}
          <button class="btn sm primary" data-salvar>Salvar preços</button>`;
        d.querySelector('[data-salvar]').onclick = async () => {
          const precos = [...d.querySelectorAll('[data-item]')].map(i => ({ item_id: +i.dataset.item, preco_un: i.value.trim() || null }));
          try { await enviar(`/negociacao/api/cotacoes/${id}/fornecedores/${fid}/precos`, { precos }); toast('Preços salvos ✓'); recarregar(); } catch (e) { toast(e.message, true); }
        };
      };
    });
    const ad = $('#cot-addf');
    if (ad) typeahead(ad, $('#cot-addf-res'), async q => (await getJSON('/negociacao/api/fornecedores?' + qs({ q }))).fornecedores || [],
      x => `<b>${esc(x.fornecedor)}</b> <span class="muted">· ${x.codfornec}</span>`,
      async x => { try { const r = await enviar(`/negociacao/api/cotacoes/${id}/fornecedores`, { codfornec: x.codfornec }); mostrarLinks([{ fornecedor: x.fornecedor, url: r.url }], k.titulo, k.prazo, recarregar); } catch (e) { toast(e.message, true); } });
  }

  // ═════════════════════════ CONFERÊNCIA COM O ERP (fase 4) ═════════════════════════
  async function renderConferencia() {
    const el = $('#v-neg_conferencia');
    if (!el.dataset.pronto) el.innerHTML = LOADER;
    try {
      const [c, j] = await Promise.all([contexto(), getJSON('/negociacao/api/conferencia?' + qs({ unidade: unidade() }))]);
      el.dataset.pronto = '1';
      if (!j.disponivel) { el.innerHTML = '<div class="empty">Conferência indisponível agora: a base do ERP não respondeu. Tente mais tarde.</div>'; return; }
      const r = j.resumo, sn = j.sem_negociacao;
      el.innerHTML = `<div class="neg-topo"><div><h2 class="neg-h">Conferência com o ERP</h2>
          <div class="muted">O que foi fechado aqui apareceu no ERP como combinado? Pedido e verba das negociações fechadas nos últimos ${j.dias} dias.</div></div></div>
        <div class="kpi-grid">
          ${kpiSimples('Fechadas', int(r.fechadas), null, `${int(r.conferidas)} com o pedido conferido`)}
          ${kpiSimples('Pedido diferente do negociado', int(r.divergentes), r.divergentes ? 'var(--orange)' : null, r.impacto ? R0(r.impacto) + ' a mais' : 'sem diferença em R$')}
          ${kpiSimples('Fechadas sem pedido', int(r.sem_pedido), r.sem_pedido ? 'var(--red)' : null, `${int(r.aguardando)} ainda no prazo`)}
          ${kpiSimples('Verba prometida e não lançada', R0(r.verba_vencida), r.verba_vencida ? 'var(--red)' : null, 'já venceu · ' + R0(r.verba_lancada) + ' lançadas')}
        </div>
        <div class="panel"><h3>Negociações fechadas</h3>${j.negociacoes.length ? `<div class="tbl-wrap"><table class="neg-tabela neg-conf-t"><thead><tr>
          <th>Negociação</th><th>Comprador</th><th class="r">Valor</th><th>Pedido no ERP</th><th>Diferenças</th><th>Verba</th></tr></thead><tbody>
          ${j.negociacoes.map(l => { const p = l.pedido, [rl, cp] = SIT_PED[p.situacao] || [p.situacao, ''], rp = CURTO_PED[p.situacao] || rl, vv = l.verba;
            return `<tr class="neg-linha" data-id="${l.id}" tabindex="0"><td><b>${esc(l.fornecedor)}</b><div class="neg-sub">nº ${l.id} · fechada em ${dataBR(l.fechado_em)}<span class="neg-so-estreito"> · ${esc(l.comprador || '—')}</span></div></td>
              <td>${esc(l.comprador || '—')}</td><td class="r num">${R0(l.valor_nf)}</td>
              <td><span class="neg-st ${cp}" title="${esc(rl)}">${esc(rp)}</span>${p.numped ? `<div class="neg-sub">nº ${p.numped} · ${dataBR(p.data)}</div>` : ''}</td>
              <td class="neg-mini">${(p.divergencias || []).map(d => esc(d.texto)).slice(0, 2).join('<br>') || (p.numped && !p.preco_conferido ? '<span class="muted">preço não conferível</span>' : '<span class="muted">—</span>')}</td>
              <td>${vv.estado ? `<span class="neg-st ${(SIT_VERBA[vv.estado] || [])[1] || ''}" title="${esc((SIT_VERBA[vv.estado] || [vv.estado])[0])}">${esc(CURTO_VERBA[vv.estado] || vv.estado)}</span><div class="neg-sub">${R0(l.verba_valor)}</div>` : '<span class="muted">sem verba</span>'}</td></tr>`; }).join('')}
          </tbody></table></div>` : '<div class="muted neg-mini">Nenhuma negociação fechada no período.</div>'}</div>
        <div class="panel"><h3>Pedidos do ERP sem negociação registrada <span class="muted">últimos 30 dias</span></h3>
          <div class="muted neg-mini" style="margin-bottom:8px">${int(sn.n)} pedidos, ${R0(sn.valor)} com impostos, emitidos no ERP sem uma negociação fechada aqui. É a medida de quanto da compra ainda passa por fora do registro.</div>
          ${sn.maiores.length ? `<table class="neg-tab-res"><thead><tr><th>Pedido</th><th>Fornecedor</th><th>Comprador</th><th>Emissão</th><th class="r">Valor</th></tr></thead><tbody>
            ${sn.maiores.map(p => `<tr><td>nº ${p.numped}</td><td>${esc(p.fornecedor)}</td><td>${esc(p.comprador || '—')}</td><td>${dataBR(p.data)}</td><td class="r num">${R0(p.valor)}</td></tr>`).join('')}</tbody></table>` : ''}
        </div>`;
      el.querySelectorAll('.neg-linha').forEach(tr => { tr.onclick = () => abrirDetalhe(+tr.dataset.id); tr.onkeydown = e => { if (e.key === 'Enter') abrirDetalhe(+tr.dataset.id); }; });
    } catch (e) { el.innerHTML = `<div class="empty">Não foi possível abrir a conferência (${esc(e.message)}).</div>`; }
  }

  // ═════════════════════════ MARKETING: campanhas e o preço de oferta ═════════════════════════
  /* O trade (ou o gestor) cria a campanha; o comprador liga a negociação a ela e põe o preço de oferta
     por produto; quem aprova ofertas (direção comercial) aprova item a item. Aqui: a lista de campanhas
     (linha que expande) com os itens, a aprovação e a exportação. O trade marketing não recebe custo,
     margem nem verba — o servidor já tira; a tela só não desenha as colunas. */
  const SIT_MK = { aguardando: 's-gestor', aprovada: 's-liberada', confirmada: 's-fechada', recusada: 's-perdida', nao_fechou: 's-perdida' };
  const MK = { filtro: 'andamento', aberta: null, sel: new Set() };
  const pctBR = v => v == null ? '—' : dec(v, 1) + '%';
  const descBR = v => v == null ? '—' : v < 0 ? `<span class="neg-ruim" title="O preço de oferta está acima do preço de hoje">${dec(-v, 1)}% acima</span>` : dec(v, 1) + '%';

  async function renderMarketing() {
    const el = $('#v-neg_marketing');
    if (!el.dataset.pronto) el.innerHTML = LOADER;
    try {
      const j = await getJSON('/negociacao/api/campanhas');
      el.dataset.pronto = '1';
      const hoje = hojeISO();
      const L = (j.campanhas || []).filter(k => MK.filtro === 'todas' || (MK.filtro === 'andamento' ? k.fim.slice(0, 10) >= hoje : k.fim.slice(0, 10) < hoje));
      const esperando = (j.campanhas || []).reduce((s, k) => s + (+k.n_aguardando || 0), 0);
      if (j.aprova_ofertas) negContador(esperando);       // o menu acompanha o aviso (mesma conta)
      const canais = j.canais || {};
      el.innerHTML = `<div class="neg-topo"><div><h2 class="neg-h">Marketing</h2>
          <div class="muted">Encartes, redes sociais, e-commerce e jornal: o preço de oferta que o comprador negociou com o fornecedor, aprovado pela direção comercial.</div></div>
          ${j.pode_campanha ? '<button class="btn primary" id="mk-nova">＋ Nova campanha</button>' : ''}</div>
        ${j.aprova_ofertas && esperando ? `<div class="neg-alerta a-gestor"><b>${int(esperando)} ${esperando === 1 ? 'preço espera' : 'preços esperam'} a sua aprovação.</b> Abra a campanha para aprovar ou recusar.</div>` : ''}
        <div class="chips" style="margin:4px 0 12px;max-width:none">${[['andamento', 'Em andamento'], ['encerradas', 'Encerradas'], ['todas', 'Todas']].map(([k, r]) => `<span class="chip ${MK.filtro === k ? 'on' : ''}" data-mkf="${k}">${r}</span>`).join('')}</div>
        ${L.length ? `<div class="tbl-wrap"><table class="neg-tabela mk-tab"><thead><tr><th>Campanha</th><th>Oferta</th><th>Negociar até</th>
          <th class="r">Itens</th><th class="r">Esperando</th><th class="r">Aprovados</th><th></th></tr></thead><tbody>
          ${L.map(k => `<tr class="neg-linha ${MK.aberta === k.id ? 'mk-on' : ''}" data-mk="${k.id}" tabindex="0">
              <td><b>${esc(k.nome)}</b><div class="mk-canais">${(k.canais || []).map(c2 => `<span class="neg-tag">${esc(canais[c2] || c2)}</span>`).join(' ')}</div></td>
              <td>${dataBR(k.inicio)} a ${dataBR(k.fim)}</td>
              <td class="${k.prazo_negociacao && k.prazo_negociacao.slice(0, 10) < hoje && k.inicio.slice(0, 10) > hoje ? 'neg-ruim' : ''}" title="${k.prazo_negociacao && k.prazo_negociacao.slice(0, 10) < hoje && k.inicio.slice(0, 10) > hoje ? 'O prazo para negociar acabou e a oferta ainda não começou' : ''}">${k.prazo_negociacao ? dataBR(k.prazo_negociacao) : '—'}</td>
              <td class="r num">${int(k.n_itens)}</td>
              <td class="r num ${+k.n_aguardando ? 'neg-ruim' : ''}">${int(k.n_aguardando)}</td>
              <td class="r num">${int(k.n_aprovados)}${+k.n_confirmados ? `<div class="neg-sub">${int(k.n_confirmados)} confirmados</div>` : ''}</td>
              <td class="r">${MK.aberta === k.id ? '▴' : '▾'}</td></tr>
            ${MK.aberta === k.id ? `<tr class="mk-det"><td colspan="7"><div id="mk-det">${LOADER}</div></td></tr>` : ''}`).join('')}
          </tbody></table></div>`
          : `<div class="empty">${MK.filtro === 'andamento' ? 'Nenhuma campanha em andamento.' : 'Nenhuma campanha aqui.'}${j.pode_campanha ? ' Comece por <b>＋ Nova campanha</b>.' : ''}</div>`}`;
      el.querySelectorAll('[data-mkf]').forEach(x => x.onclick = () => { MK.filtro = x.dataset.mkf; renderMarketing(); });
      const nv = $('#mk-nova'); if (nv) nv.onclick = () => formCampanha(j, null);
      el.querySelectorAll('[data-mk]').forEach(tr => {
        const abre = () => { const id = +tr.dataset.mk; MK.aberta = MK.aberta === id ? null : id; MK.sel.clear(); renderMarketing(); };
        tr.onclick = abre; tr.onkeydown = e => { if (e.key === 'Enter') abre(); };
      });
      if (MK.aberta && L.some(k => k.id === MK.aberta)) pintarCampanha(j, MK.aberta);
    } catch (e) { el.innerHTML = `<div class="empty">Não foi possível abrir as campanhas (${esc(e.message)}).</div>`; }
  }

  async function pintarCampanha(lista, cid) {
    const box = $('#mk-det'); if (!box) return;
    let j;
    try { j = await getJSON('/negociacao/api/campanhas/' + cid); } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const k = j.campanha, I = j.itens || [], custo = j.ve_custo, aprova = j.aprova_ofertas;
    const decidivel = x => aprova && x.situacao !== 'nao_fechou';
    box.innerHTML = `<div class="mk-det-topo">
        <div class="muted">${(k.canais || []).map(c2 => esc((lista.canais || {})[c2] || c2)).join(' · ')} · oferta de ${dataBR(k.inicio)} a ${dataBR(k.fim)}${k.prazo_negociacao ? ' · negociar até ' + dataBR(k.prazo_negociacao) : ''}${k.obs ? ' · ' + esc(k.obs) : ''}</div>
        <div class="neg-acoes" style="margin:0">
          <a class="btn sm" href="/negociacao/api/campanhas/${cid}.xlsx">Excel</a>
          <a class="btn sm" href="/negociacao/api/campanhas/${cid}.pdf" target="_blank" rel="noopener" title="A lista do encarte: só os preços aprovados">PDF do encarte</a>
          ${lista.pode_campanha ? '<button class="btn sm" id="mk-editar">Editar campanha</button>' : ''}
        </div></div>
      ${I.length ? `${aprova ? `<div class="mk-lote" id="mk-lote" hidden><span id="mk-nsel"></span> <button class="btn sm primary" id="mk-aprova-sel">Aprovar selecionados</button> <button class="btn sm" id="mk-recusa-sel">Recusar selecionados</button></div>` : ''}
        <div class="tbl-wrap"><table class="neg-tab-res mk-itens"><thead><tr>${aprova ? '<th class="mk-ck"><input type="checkbox" id="mk-todos" title="Selecionar os que esperam aprovação"></th>' : ''}
          <th class="mk-prod">Produto</th><th class="r">De</th><th class="r">Por</th><th class="r">Desconto</th>
          ${custo ? '<th class="r" title="Margem na oferta: (preço de oferta − custo negociado) ÷ preço de oferta">Margem oferta</th><th class="r" title="Margem com o preço de venda de hoje">Margem hoje</th><th class="r" title="Custo negociado contra o da última compra, por unidade">Economia un.</th>' : ''}
          <th class="mk-sit">Situação</th>${aprova ? '<th class="mk-dec"></th>' : ''}</tr></thead><tbody>
          ${I.map((x, i) => `<tr data-i="${i}">
            ${aprova ? `<td class="mk-ck">${decidivel(x) ? `<input type="checkbox" class="mk-sel" data-i="${i}" ${MK.sel.has(x.negociacao_id + ':' + x.codprod) ? 'checked' : ''}>` : ''}</td>` : ''}
            <td>${custo ? `<a href="#" class="mk-neg" data-neg="${x.negociacao_id}">${esc(x.descricao || '')}</a>` : `<b>${esc(x.descricao || '')}</b>`}<div class="neg-sub">${x.codprod} · ${esc(x.fornecedor || '')}${custo ? ' · ' + esc(x.comprador || '—') + ' · negociação nº ' + x.negociacao_id : ''}</div></td>
            <td class="r num">${x.preco_de ? money(x.preco_de) : '—'}</td>
            <td class="r num"><b>${money(x.preco_por)}</b></td>
            <td class="r num">${descBR(x.desconto_pct)}</td>
            ${custo ? `<td class="r num ${x.margem_oferta != null && x.margem_oferta < 0 ? 'neg-ruim' : ''}">${pctBR(x.margem_oferta)}</td><td class="r num muted">${pctBR(x.margem_normal)}</td>
              <td class="r num ${x.economia_un > 0 ? 'neg-bom' : x.economia_un < 0 ? 'neg-ruim' : ''}">${x.economia_un == null ? '—' : money(x.economia_un)}</td>` : ''}
            <td><span class="neg-st ${SIT_MK[x.situacao] || ''}">${esc(x.situacao_rotulo)}</span>${x.motivo ? `<div class="neg-sub">${esc(x.motivo)}</div>` : ''}${x.decidido_nome && x.situacao !== 'aguardando' ? `<div class="neg-sub">${esc(x.decidido_nome)}</div>` : ''}</td>
            ${aprova ? `<td class="r mk-dec">${decidivel(x) ? `${x.status !== 'aprovada' ? `<button class="btn sm" data-dec="1" data-i="${i}" title="Aprovar o preço">✓</button>` : ''}${x.status !== 'recusada' ? ` <button class="btn sm" data-dec="0" data-i="${i}" title="Recusar o preço">✕</button>` : ''}` : ''}</td>` : ''}
          </tr>`).join('')}</tbody></table></div>`
        : `<div class="empty">Nenhum produto nesta campanha ainda. O comprador liga a negociação à campanha e informa o preço de oferta de cada produto.</div>`}`;
    const ed = $('#mk-editar'); if (ed) ed.onclick = () => formCampanha(lista, k);
    box.querySelectorAll('.mk-neg').forEach(a => a.onclick = e => { e.preventDefault(); abrirDetalhe(+a.dataset.neg); });
    const decidir = async (itens, aprovar) => {
      let motivo = '';
      if (!aprovar) { motivo = (prompt('Por que o preço foi recusado? (o comprador vê no histórico da negociação)') || '').trim(); if (!motivo) return; }
      try {
        const r = await enviar(`/negociacao/api/campanhas/${cid}/decidir`, { aprovar, motivo, itens: itens.map(x => ({ negociacao_id: x.negociacao_id, codprod: x.codprod })) });
        toast(`${r.decididos} ${r.decididos === 1 ? 'preço' : 'preços'} ${aprovar ? 'aprovado' : 'recusado'}${r.decididos === 1 ? '' : 's'} ✓`);
        MK.sel.clear(); NEG.ctx = null; renderMarketing();
      } catch (e) { toast(e.message, true); }
    };
    box.querySelectorAll('[data-dec]').forEach(b => b.onclick = e => { e.stopPropagation(); decidir([I[+b.dataset.i]], b.dataset.dec === '1'); });
    const lote = () => {
      const l = $('#mk-lote'); if (!l) return;
      l.hidden = !MK.sel.size; $('#mk-nsel').textContent = `${MK.sel.size} ${MK.sel.size === 1 ? 'selecionado' : 'selecionados'}`;
    };
    const sels = () => I.filter(x => MK.sel.has(x.negociacao_id + ':' + x.codprod));
    box.querySelectorAll('.mk-sel').forEach(cb => cb.onchange = () => { const x = I[+cb.dataset.i], ch = x.negociacao_id + ':' + x.codprod; if (cb.checked) MK.sel.add(ch); else MK.sel.delete(ch); lote(); });
    const td = $('#mk-todos'); if (td) td.onchange = () => {
      I.forEach(x => { if (decidivel(x) && x.status === 'aguardando') { const ch = x.negociacao_id + ':' + x.codprod; if (td.checked) MK.sel.add(ch); else MK.sel.delete(ch); } });
      box.querySelectorAll('.mk-sel').forEach(cb => { const x = I[+cb.dataset.i]; cb.checked = MK.sel.has(x.negociacao_id + ':' + x.codprod); }); lote();
    };
    const as = $('#mk-aprova-sel'); if (as) as.onclick = () => decidir(sels(), true);
    const rs = $('#mk-recusa-sel'); if (rs) rs.onclick = () => decidir(sels(), false);
    lote();
  }

  function formCampanha(lista, k) {
    const dr = $('#drawer'), canais = lista.canais || {};
    const sel = new Set(k ? k.canais || [] : ['encarte']);
    $('#overlay').classList.add('on'); dr.classList.add('on');
    dr.innerHTML = `<span class="d-close">×</span>
      <h2>${k ? 'Editar campanha' : 'Nova campanha'}</h2>
      <div class="d-cod">O comprador liga a negociação a ela e informa o preço de oferta de cada produto.</div>
      <div class="mk-form">
        <label><span class="neg-lbl">Nome</span><input type="text" id="mk-nome" maxlength="120" placeholder="Encarte de janeiro, Semana do churrasco…" value="${esc(k ? k.nome : '')}"></label>
        <div><span class="neg-lbl">Onde a oferta aparece</span><div class="chips" style="max-width:none">${Object.entries(canais).map(([c2, r]) => `<span class="chip ${sel.has(c2) ? 'on' : ''}" data-canal="${c2}">${esc(r)}</span>`).join('')}</div></div>
        <div class="mk-datas">
          <label><span class="neg-lbl">Oferta de</span><input type="date" id="mk-ini" value="${k ? k.inicio.slice(0, 10) : ''}"></label>
          <label><span class="neg-lbl">até</span><input type="date" id="mk-fim" value="${k ? k.fim.slice(0, 10) : ''}"></label>
          <label><span class="neg-lbl">Negociar até</span><input type="date" id="mk-prazo" value="${k && k.prazo_negociacao ? k.prazo_negociacao.slice(0, 10) : ''}"></label>
        </div>
        <label><span class="neg-lbl">Observação</span><input type="text" id="mk-obs" maxlength="500" placeholder="lojas, tema, mecânica…" value="${esc(k && k.obs ? k.obs : '')}"></label>
      </div>
      <div class="neg-acoes"><button class="btn primary" id="mk-salvar">Salvar</button><button class="btn" id="mk-voltar">Cancelar</button>
        ${k ? '<button class="btn" id="mk-excluir" style="margin-left:auto">Excluir campanha</button>' : ''}</div>`;
    dr.querySelector('.d-close').onclick = closeDrawer; $('#mk-voltar').onclick = closeDrawer;
    dr.querySelectorAll('[data-canal]').forEach(x => x.onclick = () => { const c2 = x.dataset.canal; if (sel.has(c2)) sel.delete(c2); else sel.add(c2); x.classList.toggle('on', sel.has(c2)); });
    $('#mk-salvar').onclick = async () => {
      const body = { nome: $('#mk-nome').value.trim(), canais: [...sel], inicio: $('#mk-ini').value, fim: $('#mk-fim').value,
        prazo_negociacao: $('#mk-prazo').value || null, obs: $('#mk-obs').value.trim() };
      try {
        const r = await enviar('/negociacao/api/campanhas' + (k ? '/' + k.id : ''), body, k ? 'PUT' : 'POST');
        toast(k ? 'Campanha alterada ✓' : 'Campanha criada ✓'); closeDrawer(); NEG.ctx = null; MK.aberta = r.id; renderMarketing();
      } catch (e) { toast(e.message, true); }
    };
    const ex = $('#mk-excluir'); if (ex) ex.onclick = async () => {
      if (!confirm('Excluir a campanha? Os preços de oferta dela saem da aba Marketing (o histórico das negociações fica).')) return;
      try { await enviar('/negociacao/api/campanhas/' + k.id, {}, 'DELETE'); toast('Campanha excluída ✓'); closeDrawer(); NEG.ctx = null; MK.aberta = null; renderMarketing(); }
      catch (e) { toast(e.message, true); }
    };
    setTimeout(() => $('#mk-nome').focus(), 30);
  }

  /* "Cotar" no Abastecimento da Gestão de Estoque: o `ponte-compras.js` guarda os itens da sugestão
     (em unidades, a mesma sugestão CEILADA do "Gerar pedido") e abre esta página; aqui a cotação
     nova já nasce com eles. Vale só por alguns minutos (um F5 depois não reabre). */
  document.addEventListener('neg:pronto', async () => {
    let p = null;
    try { p = JSON.parse(sessionStorage.getItem('joga:neg:cotar') || 'null'); sessionStorage.removeItem('joga:neg:cotar'); } catch (e) { p = null; }
    if (!p || !(Date.now() - (p.em || 0) < 5 * 60 * 1000) || !(p.itens || []).length) return;
    const c = await contexto();
    if (c.papel === 'leitura') { toast('Seu acesso é de leitura.', true); return; }
    novaCotacao(c, { itens: p.itens });
  });

  window.VIEWS_EXTRA = { neg_painel: renderPainel, neg_lista: renderLista, neg_cotacoes: renderCotacoes, neg_ofertas: renderOfertas, neg_conferencia: renderConferencia, neg_marketing: renderMarketing };
  negBoot();
})();
