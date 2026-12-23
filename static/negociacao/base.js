'use strict';
/* ═══════════════════════ Módulo Negociação — base da página própria ═══════════════════════
   A Negociação é módulo PRÓPRIO desde 21/12/2026 (página /negociacao/, área `negociacao`): é vendida
   e medida à parte e entra em cliente que não contratou a Gestão de Estoque. Até então ela vivia
   dentro da tela do Compras e usava as funções do estoque.js; este arquivo dá a ela as mesmas
   funções (com o mesmo nome e o mesmo jeito), sem carregar o Compras:
     $, esc, money, int, dec, toast, getJSON, closeDrawer, S (aba e unidade) e render().
   O negociacao.js vem depois e se pendura em `window.VIEWS_EXTRA` (quem desenha cada aba). */

const $ = s => document.querySelector(s);
const esc = s => (s == null ? '' : String(s)).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const _moneyF = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
const money = v => v == null ? '—' : _moneyF.format(v);
const int = v => v == null ? '—' : new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 }).format(v);
const dec = (v, d = 1) => v == null ? '—' : new Intl.NumberFormat('pt-BR', { maximumFractionDigits: d }).format(v);
function toast(msg, err) { const t = document.createElement('div'); t.className = 'toast' + (err ? '' : ' ok'); t.textContent = msg; document.body.appendChild(t); setTimeout(() => t.remove(), 3500); }
async function getJSON(u) {
  const r = await fetch(u);
  if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || ('HTTP ' + r.status)); }
  return r.json();
}
function closeDrawer() { $('#overlay').classList.remove('on'); $('#drawer').classList.remove('on'); }

const NEG_VIEWS = ['neg_painel', 'neg_lista', 'neg_cotacoes', 'neg_ofertas', 'neg_conferencia', 'neg_marketing'];
let NEG_SO_MARKETING = false;   // trade marketing: só a aba Marketing (o servidor recusa o resto)
const S = { view: 'neg_lista', unidade: '' };
try { S.unidade = localStorage.getItem('joga:neg:unidade') || ''; } catch (e) { /* navegador sem armazenamento */ }

/* Aba ↔ âncora da URL: o menu lateral são âncoras (#neg_lista…), e o código pode trocar de aba
   mudando `S.view` e chamando render(), como fazia na tela do Compras. */
let _pintando = false;
function render() {
  if (NEG_SO_MARKETING) S.view = 'neg_marketing';
  if (!NEG_VIEWS.includes(S.view) || !document.getElementById('v-' + S.view)) S.view = 'neg_lista';
  if (('#' + S.view) !== location.hash) { _pintando = true; history.replaceState(null, '', '#' + S.view); _pintando = false; }
  document.querySelectorAll('.view').forEach(v => v.classList.toggle('active', v.id === 'v-' + S.view));
  document.querySelectorAll('.side-nav a.item[data-view]').forEach(a => {
    const on = a.dataset.view === S.view;
    a.classList.toggle('ativo', on);
    if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  const f = window.VIEWS_EXTRA && window.VIEWS_EXTRA[S.view];
  if (f) f();
}

window.addEventListener('hashchange', () => {
  if (_pintando) return;
  const v = (location.hash || '').slice(1);
  if (NEG_VIEWS.includes(v) && v !== S.view) { closeDrawer(); S.view = v; render(); }
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeDrawer(); });
document.getElementById('overlay').addEventListener('click', closeDrawer);

/* Contador do item "Campanhas e ofertas" no menu: quantos preços esperam quem aprova. A aba Marketing
   chama de novo sempre que redesenha a lista (depois de aprovar ou recusar), senão o menu ficava com o
   número da hora em que a página abriu. 0 tira o contador. */
function negContador(n) {
  const a = document.querySelector('.side-nav a.item[data-view="neg_marketing"]');
  if (!a) return;
  let b = a.querySelector('.neg-badge');
  if (!(n > 0)) { if (b) b.remove(); return; }
  if (!b) { a.insertAdjacentHTML('beforeend', ' <span class="neg-badge" title="Preços esperando a sua aprovação"></span>'); b = a.querySelector('.neg-badge'); }
  b.textContent = n;
}

/* Unidade (loja, rede…): o seletor só aparece quando há mais de uma. Trocar redesenha a aba. */
async function negBoot() {
  let ctx = null;
  try { ctx = await getJSON('/negociacao/api/contexto'); } catch (e) { toast('Não foi possível abrir a Negociação: ' + e.message, true); }
  if (ctx) {
    const us = ctx.unidades || [];
    if (!us.some(u => u.id === S.unidade)) S.unidade = ctx.unidade_padrao || (us[0] || {}).id || '';
    if (us.length > 1) {
      const sel = $('#f-unidade');
      sel.innerHTML = us.map(u => `<option value="${esc(u.id)}"${u.id === S.unidade ? ' selected' : ''}>${esc(u.nome)}</option>`).join('');
      sel.onchange = () => { S.unidade = sel.value; try { localStorage.setItem('joga:neg:unidade', S.unidade); } catch (e) { /* idem */ } render(); };
      const box = $('#neg-unidade'), barra = document.querySelector('.top-bar');
      if (barra) barra.appendChild(box);   // no topo, ao lado do título (como o seletor do Compras)
      box.hidden = false;
    }
    // o Painel é do gestor: o item do menu só aparece para ele
    if (ctx.papel === 'gestor') {
      document.querySelectorAll('.side-nav a.item[data-view="neg_painel"]').forEach(a => { a.hidden = false; a.style.display = ''; });
    }
    // trade marketing: o menu é só a aba Marketing
    if (ctx.papel === 'marketing') {
      NEG_SO_MARKETING = true;
      document.querySelectorAll('.side-nav a.item[data-view]').forEach(a => { if (a.dataset.view !== 'neg_marketing') a.hidden = true; });
      // título de grupo sem nenhum item visível não fica órfão no menu
      document.querySelectorAll('.side-nav .grupo').forEach(t => {
        let vis = false;
        for (let el = t.nextElementSibling; el && !el.classList.contains('grupo'); el = el.nextElementSibling) if (el.matches('a.item') && !el.hidden) vis = true;
        t.style.display = vis ? '' : 'none';
      });
      $('#neg-unidade').hidden = true;
    }
    // quem aprova ofertas vê quantos preços esperam por ele, no próprio item do menu
    negContador(ctx.ofertas_aguardando);
  }
  const pedida = (location.hash || '').slice(1);
  S.view = NEG_VIEWS.includes(pedida) && (pedida !== 'neg_painel' || (ctx && ctx.papel === 'gestor'))
    ? pedida : (ctx && ctx.papel === 'gestor' ? 'neg_painel' : 'neg_lista');
  render();
  document.dispatchEvent(new CustomEvent('neg:pronto', { detail: ctx }));
}
