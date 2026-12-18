'use strict';
/* ═══════════════════════ Módulo Agendamento — tela ═══════════════════════
   Fase 0: o esqueleto do módulo (Portaria, Agenda, Fornecedores) e a CONFIGURAÇÃO completa dos
   locais de recebimento. As contas (tempo de descarga, quantos caminhões cabem) são do servidor
   (`agendamento/core.py`); a tela só mostra — e pede a prévia ao servidor enquanto o gestor digita,
   para não existir uma segunda versão da conta aqui.
   Meta da fase: configurar uma loja em menos de 5 minutos (tudo já vem com o padrão comum). */
(function () {
  const $ = s => document.querySelector(s);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const VIEWS = ['portaria', 'agenda', 'fornecedores', 'configuracao'];
  let CTX = null;

  async function api(url, opt) {
    const r = await fetch(url, { credentials: 'same-origin', ...(opt || {}),
      headers: { 'Content-Type': 'application/json', ...((opt || {}).headers || {}) } });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.error || ('HTTP ' + r.status));
    return j;
  }
  const enviar = (url, body, method) => api(url, { method: method || 'POST', body: JSON.stringify(body || {}) });

  let timerToast = null;
  function toast(msg, erro) {
    const t = $('#ag-toast');
    t.textContent = msg; t.className = 'ag-toast on ' + (erro ? 'erro' : 'ok');
    clearTimeout(timerToast); timerToast = setTimeout(() => { t.className = 'ag-toast'; }, 3200);
  }
  const hm = min => { const h = Math.floor(min / 60), m = min % 60; return h ? `${h}h${m ? String(m).padStart(2, '0') : ''}` : `${m} min`; };

  // ───── navegação: âncora → visão; o item do menu lateral acende junto ─────
  function viewAtual() {
    const v = (location.hash || '').slice(1);
    if (VIEWS.includes(v) && (v !== 'configuracao' || CTX.papel === 'gestor')) return v;
    // gestor que ainda não configurou nada começa pela configuração: é o primeiro passo
    if (CTX.papel === 'gestor' && !CTX.locais.some(l => l.configurado)) return 'configuracao';
    return 'portaria';
  }
  function mostrar() {
    const v = viewAtual();
    VIEWS.forEach(x => { $('#v-' + x).hidden = x !== v; });
    document.querySelectorAll('.side-nav a.item[data-view]').forEach(a => {
      const on = a.dataset.view === v;
      a.classList.toggle('ativo', on);
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    ({ portaria: pintarPortaria, agenda: pintarAgenda, fornecedores: pintarFornecedores, configuracao: pintarConfig })[v]();
  }

  // ───── comum: local escolhido, gaveta, desfazer, fila sem rede ─────
  const configurados = () => CTX.locais.filter(l => l.configurado && l.ativo);
  function vazio(ic, titulo, texto, botao) {
    return `<div class="ag-panel ag-vazio"><div class="ic">${ic}</div><b>${titulo}</b><p>${texto}</p>${botao || ''}</div>`;
  }
  const irConfig = () => CTX.papel === 'gestor' && !configurados().length
    ? '<a class="btn primary" href="#configuracao">Configurar os locais de recebimento</a>' : '';
  const semLocais = () => vazio('⚙️', 'Os locais de recebimento ainda não foram configurados', CTX.papel === 'gestor'
    ? 'Antes do primeiro agendamento, diga quantas docas cada loja tem e em que horário recebe. Leva poucos minutos: tudo já vem com o padrão mais comum.'
    : 'O gestor de recebimento precisa configurar as docas e os horários de cada loja antes do primeiro agendamento.', irConfig());
  const CHAVE_LOCAL = 'ag:local';
  function localAtual() {
    const ls = configurados(); if (!ls.length) return null;
    let f = null; try { f = localStorage.getItem(CHAVE_LOCAL); } catch (e) { /* sem storage */ }
    return (ls.find(l => l.codfilial === f) || ls[0]).codfilial;
  }
  const setLocal = f => { try { localStorage.setItem(CHAVE_LOCAL, f); } catch (e) { /* nada */ } };
  const chipsLocais = (atual, attr) => configurados().length > 1
    ? `<span class="ag-chips">${configurados().map(l => `<button type="button" ${attr}="${esc(l.codfilial)}" class="${l.codfilial === atual ? 'on' : ''}">${esc(l.nome)}</button>`).join('')}</span>`
    : `<b>${esc((configurados()[0] || {}).nome || '')}</b>`;
  const TZ = { timeZone: 'America/Sao_Paulo' };
  const hora = iso => iso ? new Date(iso).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', ...TZ }) : '—';
  const dataBR = iso => { const [, m, d] = String(iso).slice(0, 10).split('-'); return `${d}/${m}`; };
  const hojeISO = () => new Date().toLocaleDateString('en-CA', TZ);
  const maisDias = (iso, n) => { const d = new Date(iso + 'T12:00:00'); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); };
  const cargaTxt = c => !c ? '' : `${c.batida ? (c.volumes || 0) + ' volumes (batida)' : (c.paletes || 0) + ' paletes'} · ${esc((CTX.tipos_carga || {})[c.tipo] || c.tipo).toLowerCase()}${c.veiculo ? ' · ' + esc(c.veiculo) : ''}`;
  const minTxt = m => m == null ? '—' : (m < 60 ? Math.round(m) + ' min' : hm(Math.round(m)));
  const uuid = () => (window.crypto && crypto.randomUUID ? crypto.randomUUID() : Date.now() + '-' + Math.random().toString(16).slice(2));

  function gaveta(html) {
    let f = $('#ag-fundo'), g = $('#ag-gaveta');
    if (!f) {
      f = document.createElement('div'); f.id = 'ag-fundo'; f.className = 'ag-fundo'; document.body.appendChild(f);
      g = document.createElement('aside'); g.id = 'ag-gaveta'; g.className = 'ag-gaveta'; document.body.appendChild(g);
      f.onclick = fecharGaveta;
    }
    g.innerHTML = '<button class="ag-fechar" aria-label="Fechar">✕</button>' + html;
    g.querySelector('.ag-fechar').onclick = fecharGaveta;
    f.hidden = g.hidden = false;
    return g;
  }
  function fecharGaveta() { const f = $('#ag-fundo'), g = $('#ag-gaveta'); if (f) f.hidden = true; if (g) { g.hidden = true; g.innerHTML = ''; } }
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && $('#ag-gaveta') && !$('#ag-gaveta').hidden) fecharGaveta(); });

  /* Fila de toques da portaria: o toque vale na hora (a tela muda já) e vai para o servidor quando
     dá. Sem rede, fica guardado no aparelho com a HORA DO TOQUE; volta a rede, sai na ordem. A
     `chave` impede que um toque reenviado seja gravado duas vezes. */
  const FILA = 'ag:fila';
  const lerFila = () => { try { return JSON.parse(localStorage.getItem(FILA) || '[]'); } catch (e) { return []; } };
  const gravarFila = f => { try { localStorage.setItem(FILA, JSON.stringify(f)); } catch (e) { /* nada */ } pintarFila(); };
  function pintarFila() { const el = $('#ag-fila-ind'); if (!el) return; const n = lerFila().length; el.hidden = !n; el.textContent = `${n} aguardando envio (sem rede)`; }
  let enviando = false, emVoo = null;     // emVoo: a chave do toque que está indo agora
  const semRede = e => /HTTP 5|Failed to fetch|NetworkError|Load failed|network/i.test(e.message || '');
  async function esvaziarFila() {
    if (enviando) return; enviando = true;
    try {
      let f = lerFila();
      while (f.length) {
        const t = f[0];
        emVoo = t.chave;
        try { await enviar(`/agendamento/api/agendamentos/${t.aid}/acao`, t); }
        catch (e) { emVoo = null; if (semRede(e)) break; toast(e.message, true); }      // recusado pelo servidor: descarta e avisa
        emVoo = null;
        f = lerFila().filter(x => x.chave !== t.chave); gravarFila(f);
      }
    } finally { enviando = false; }
  }
  window.addEventListener('online', esvaziarFila);
  setInterval(esvaziarFila, 10000);

  let undoTimer = null;
  function oferecerDesfazer(texto, desfazer) {
    let u = $('#ag-undo');
    if (!u) { u = document.createElement('div'); u.id = 'ag-undo'; u.className = 'ag-undo'; u.setAttribute('role', 'status'); document.body.appendChild(u); }
    u.innerHTML = `<span>${esc(texto)}</span><button type="button">Desfazer</button>`;
    u.hidden = false;
    u.querySelector('button').onclick = async () => { u.hidden = true; clearTimeout(undoTimer); await desfazer(); };
    clearTimeout(undoTimer); undoTimer = setTimeout(() => { u.hidden = true; }, 5000);
  }

  // ───── Portaria ─────
  const P = { dia: null, filtro: '', recusando: null, timer: null };
  const carregarDia = (f, data) => api(`/agendamento/api/dia?local=${encodeURIComponent(f)}&data=${data}`);

  async function pintarPortaria() {
    const el = $('#v-portaria');
    if (!configurados().length) { el.innerHTML = `<h1 class="ag-h">Portaria</h1>${semLocais()}`; return; }
    const f = localAtual();
    if (!P.dia || P.dia.local.codfilial !== f) el.innerHTML = '<div class="ag-vazio">Carregando…</div>';
    try { P.dia = await carregarDia(f, hojeISO()); }
    catch (e) { if (!P.dia) { el.innerHTML = vazio('⚠️', 'Sem conexão', esc(e.message)); return; } }
    desenharPortaria();
    clearInterval(P.timer);
    P.timer = setInterval(async () => {
      const foco = document.activeElement;
      if (viewAtual() !== 'portaria' || (foco && foco.classList && (foco.classList.contains('ag-placa') || foco.id === 'ag-q')) || lerFila().length) return;
      try { P.dia = await carregarDia(localAtual(), hojeISO()); desenharPortaria(); } catch (e) { /* sem rede: segue */ }
    }, 30000);
  }

  function desenharPortaria() {
    const el = $('#v-portaria'), d = P.dia, r = d.resumo;
    const q = P.filtro.trim().toUpperCase();
    const casa = a => !q || (a.fornecedor || '').toUpperCase().includes(q) || (a.placa || '').includes(q.replace(/[^A-Z0-9]/g, ''));
    const ordem = { chegou: 0, na_doca: 1, descarregado: 2, agendado: 3, nao_compareceu: 4, liberado: 5, recusado: 6 };
    const lista = d.agendamentos.filter(casa).sort((a, b) => (ordem[a.status] - ordem[b.status]) || a.inicio.localeCompare(b.inicio));
    const ativos = lista.filter(a => !['liberado', 'recusado'].includes(a.status));
    const saidos = lista.filter(a => ['liberado', 'recusado'].includes(a.status));
    const hojeTxt = new Date().toLocaleDateString('pt-BR', { weekday: 'long', day: '2-digit', month: '2-digit', ...TZ });
    el.innerHTML = `<div class="ag-barra"><div><h1 class="ag-h">Portaria</h1><div class="ag-mini">Hoje, ${esc(hojeTxt)} · ${chipsLocais(d.local.codfilial, 'data-loc')}</div></div>
        <span class="ag-esp"></span><span class="ag-fila" id="ag-fila-ind" hidden></span>
        <input class="ag-busca" id="ag-q" placeholder="placa ou fornecedor" value="${esc(P.filtro)}" autocomplete="off" inputmode="search">
        <button class="btn" id="ag-encaixe">＋ Chegou sem agendamento</button></div>
      <div class="ag-kpis">
        <div class="ag-kpi"><div class="l">No pátio</div><div class="v">${r.no_patio}</div><div class="s">esperando doca</div></div>
        <div class="ag-kpi"><div class="l">Na doca</div><div class="v">${r.na_doca}</div><div class="s">de ${d.local.docas} docas</div></div>
        <div class="ag-kpi"><div class="l">Por vir</div><div class="v">${r.aguardando}</div><div class="s">${r.nao_compareceu ? r.nao_compareceu + ' não vieram' : 'agendados'}</div></div>
        <div class="ag-kpi"><div class="l">Descarregados</div><div class="v">${r.descarregados}</div><div class="s">de ${r.total} do dia</div></div>
        <div class="ag-kpi"><div class="l">Espera média</div><div class="v">${minTxt(r.espera_media)}</div><div class="s">chegou → doca</div></div>
      </div>
      ${ativos.length ? `<div class="ag-cards">${ativos.map(cartao).join('')}</div>`
        : vazio('🚚', q ? 'Nada com esse filtro' : 'Nenhum caminhão esperado agora', q ? 'Confira a placa ou o nome.' : 'Os caminhões do dia aparecem aqui na ordem do horário.')}
      ${saidos.length ? `<details class="ag-saidos"><summary>Já saíram hoje (${saidos.length})</summary><div class="ag-cards">${saidos.map(cartao).join('')}</div></details>` : ''}`;
    pintarFila();
    const qi = $('#ag-q');
    qi.oninput = () => { P.filtro = qi.value; const pos = qi.selectionStart; desenharPortaria(); const n = $('#ag-q'); n.focus(); n.setSelectionRange(pos, pos); };
    el.querySelectorAll('[data-loc]').forEach(b => b.onclick = () => { setLocal(b.dataset.loc); P.dia = null; pintarPortaria(); });
    $('#ag-encaixe').onclick = () => abrirAgendar({ encaixe: true, data: hojeISO() });
    el.querySelectorAll('[data-acao]').forEach(b => b.onclick = () => tocar(+b.dataset.id, b.dataset.acao, b.dataset));
    el.querySelectorAll('[data-recusar]').forEach(a => a.onclick = () => { P.recusando = P.recusando === +a.dataset.recusar ? null : +a.dataset.recusar; desenharPortaria(); });
    el.querySelectorAll('[data-abrir]').forEach(a => a.onclick = () => abrirDetalhe(+a.dataset.abrir));
  }

  function cartao(a) {
    const atraso = a.status === 'agendado' && P.dia.hoje && new Date(P.dia.agora) > new Date(a.inicio)
      ? Math.round((new Date(P.dia.agora) - new Date(a.inicio)) / 60000) : null;
    let acao = '';
    if (a.proximo === 'doca') {
      acao = `<div class="ag-docas-bt">${Array.from({ length: P.dia.local.docas }, (_, i) => i + 1).map(n =>
        `<button class="ag-big ${n === a.doca ? 'sug' : ''}" data-acao="doca" data-id="${a.id}" data-doca="${n}">Doca ${n}</button>`).join('')}</div>`;
    } else if (a.proximo) {
      acao = `<button class="ag-big" data-acao="${a.proximo}" data-id="${a.id}">${esc(a.proximo_rotulo)}</button>`;
    }
    const pode = ['agendado', 'chegou', 'na_doca', 'nao_compareceu'].includes(a.status);
    const motivos = P.recusando === a.id ? `<div class="ag-motivos">${Object.entries(P.dia.motivos_recusa).map(([k, v]) =>
      `<button data-acao="recusar" data-id="${a.id}" data-motivo="${k}">${esc(v)}</button>`).join('')}</div>` : '';
    const tempos = [a.chegou_em && 'chegou ' + hora(a.chegou_em),
      a.doca_em && 'doca ' + hora(a.doca_em) + (a.espera_min != null ? ` (esperou ${minTxt(a.espera_min)})` : ''),
      a.descarregou_em && 'descarregou ' + hora(a.descarregou_em) + (a.doca_min != null ? ` (${minTxt(a.doca_min)} de doca)` : '')].filter(Boolean).join(' · ');
    return `<div class="ag-card s-${a.status}">
      <div class="ag-hora">${hora(a.inicio)}<small>até ${hora(a.fim)}</small></div>
      <div class="ag-quem"><b>${esc(a.fornecedor)}</b><span class="ag-pill s-${a.status}">${esc(a.status_rotulo)}</span>${a.origem === 'encaixe' ? '<span class="ag-pill encaixe">encaixe</span>' : ''}
        <div class="ag-det">${cargaTxt(a.carga)} · <b>Doca ${a.doca}</b>${a.placa ? ' · placa <b>' + esc(a.placa) + '</b>' : ''}${atraso && atraso > 0 ? ` · <span class="ag-ruim">${atraso} min atrasado</span>` : ''}${a.motivo_rotulo ? ' · ' + esc(a.motivo_rotulo) : ''}</div>
        ${tempos ? `<div class="ag-det">${tempos}</div>` : ''}
        ${a.status === 'agendado' || a.status === 'nao_compareceu' ? `<div class="ag-det"><input class="ag-placa" data-placa="${a.id}" placeholder="placa" maxlength="8" autocomplete="off" aria-label="Placa (opcional)"></div>` : ''}
        ${motivos}</div>
      <div class="ag-acao">${acao}
        <div class="ag-mini-acoes">${pode ? `<a data-recusar="${a.id}">${P.recusando === a.id ? 'não recusar' : 'Recusar'}</a>` : ''}<a data-abrir="${a.id}">detalhes</a></div></div>
    </div>`;
  }

  function tocar(aid, acao, ds) {
    const a = P.dia.agendamentos.find(x => x.id === aid); if (!a) return;
    const placaEl = document.querySelector(`[data-placa="${aid}"]`);
    const t = { aid, acao, chave: uuid(), quando: new Date().toISOString() };
    if (acao === 'doca') t.doca = +ds.doca;
    if (acao === 'recusar') t.motivo = ds.motivo;
    if (acao === 'chegou' && placaEl && placaEl.value.trim()) t.placa = placaEl.value.trim();
    // a tela muda JÁ (o porteiro não espera a rede); o servidor confirma depois
    const antes = { ...a };
    const PARA = { chegou: 'chegou', doca: 'na_doca', descarregou: 'descarregado', liberar: 'liberado', recusar: 'recusado' };
    const CAMPO = { chegou: 'chegou_em', doca: 'doca_em', descarregou: 'descarregou_em', liberar: 'liberado_em' };
    const ROT = { chegou: 'Chegou', na_doca: 'Na doca', descarregado: 'Descarregado', liberado: 'Liberado', recusado: 'Recusado' };
    a.status = PARA[acao]; a.status_rotulo = ROT[a.status];
    if (CAMPO[acao]) a[CAMPO[acao]] = t.quando;
    if (t.doca) a.doca = t.doca;
    if (t.placa) a.placa = t.placa.toUpperCase();
    if (t.motivo) a.motivo_rotulo = P.dia.motivos_recusa[t.motivo];
    a.proximo = { chegou: 'doca', na_doca: 'descarregou', descarregado: 'liberar' }[a.status] || null;
    a.proximo_rotulo = { doca: 'Na doca', descarregou: 'Descarregou', liberar: 'Liberar' }[a.proximo];
    P.recusando = null;
    desenharPortaria();
    gravarFila(lerFila().concat([t]));
    esvaziarFila();
    oferecerDesfazer(`${a.fornecedor}: ${a.status_rotulo.toLowerCase()}`, async () => {
      // Ainda na fila e sem ter saído: basta tirar. Já saindo (ou já gravado): espera o servidor
      // confirmar e pede o desfazer a ELE — senão a tela volta e o servidor fica com o passo.
      if (lerFila().some(x => x.chave === t.chave) && emVoo !== t.chave) {
        gravarFila(lerFila().filter(x => x.chave !== t.chave));
        Object.assign(a, antes); desenharPortaria(); toast('Desfeito'); return;
      }
      for (let i = 0; i < 50 && (emVoo === t.chave || lerFila().some(x => x.chave === t.chave)); i++) await new Promise(r => setTimeout(r, 300));
      try {
        const j = await enviar(`/agendamento/api/agendamentos/${aid}/desfazer`, {});
        Object.assign(a, j.agendamento); desenharPortaria(); toast('Desfeito');
      } catch (e) { toast(e.message, true); }
    });
  }

  async function abrirDetalhe(aid) {
    let j; try { j = await api('/agendamento/api/agendamentos/' + aid); } catch (e) { toast(e.message, true); return; }
    const a = j.agendamento;
    const quando = iso => new Date(iso).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', ...TZ });
    const g = gaveta(`<h2>${esc(a.fornecedor)}</h2>
      <div class="ag-mini">${dataBR(a.dia)} · ${hora(a.inicio)}–${hora(a.fim)} · Doca ${a.doca} · <span class="ag-pill s-${a.status}">${esc(a.status_rotulo)}</span>${a.origem === 'encaixe' ? '<span class="ag-pill encaixe">encaixe</span>' : ''}</div>
      <div class="ag-sec">Carga</div><div>${cargaTxt(a.carga)}${a.placa ? ' · placa ' + esc(a.placa) : ''}</div>
      ${a.numpeds && a.numpeds.length ? `<div class="ag-sec">Pedidos</div><div class="ag-num">${a.numpeds.map(n => 'nº ' + n).join(' · ')}</div>` : ''}
      ${a.obs ? `<div class="ag-sec">Observação</div><div>${esc(a.obs)}</div>` : ''}
      <div class="ag-sec">Tempos</div><div class="ag-mini">Chegada ${a.atraso_min == null ? '—' : (a.atraso_min > 0 ? Math.round(a.atraso_min) + ' min depois do horário' : 'no horário')} · espera ${minTxt(a.espera_min)} · doca ${minTxt(a.doca_min)} (previsto ${minTxt(a.duracao_min)})</div>
      <div class="ag-sec">Histórico</div><div class="ag-hist">${(a.eventos || []).map(e => `<div><span>${quando(e.quando)}</span>${esc(e.texto || e.tipo)}${e.usuario_nome ? ' <span>' + esc(e.usuario_nome) + '</span>' : ''}</div>`).join('')}</div>
      ${a.status === 'agendado' ? '<div class="ag-acoes"><button class="btn" id="ag-cancelar">Cancelar agendamento</button></div>' : ''}`);
    const c = g.querySelector('#ag-cancelar');
    if (c) c.onclick = async () => {
      try { await enviar(`/agendamento/api/agendamentos/${aid}/acao`, { acao: 'cancelar', chave: uuid() }); toast('Agendamento cancelado'); fecharGaveta(); P.dia = null; mostrar(); }
      catch (e) { toast(e.message, true); }
    };
  }

  // ───── Agenda (o recebimento planeja) ─────
  const A = { data: null };
  async function pintarAgenda() {
    const el = $('#v-agenda');
    if (!configurados().length) { el.innerHTML = `<h1 class="ag-h">Agenda</h1>${semLocais()}`; return; }
    const f = localAtual();
    A.data = A.data || hojeISO();
    let dia, semana;
    try { [dia, semana] = await Promise.all([carregarDia(f, A.data), api(`/agendamento/api/semana?local=${encodeURIComponent(f)}&de=${hojeISO()}`)]); }
    catch (e) { el.innerHTML = vazio('⚠️', 'Não foi possível abrir a agenda', esc(e.message)); return; }
    const t0 = dia.abre ? new Date(dia.abre).getTime() : null, t1 = dia.fecha ? new Date(dia.fecha).getTime() : null;
    const pos = ms => ((ms - t0) / (t1 - t0) * 100).toFixed(2) + '%';
    const larg = (i, f2) => (((new Date(f2) - new Date(i)) / (t1 - t0)) * 100).toFixed(2) + '%';
    const horas = [];
    if (t0) for (let t = t0; t <= t1; t += 3600000) horas.push(t);
    const agoraLinha = dia.hoje && t0 && Date.now() >= t0 && Date.now() <= t1 ? `<div class="ag-agora" style="left:${pos(Date.now())}"></div>` : '';
    const linhas = Array.from({ length: dia.local.docas }, (_, i) => i + 1).map(n => `<div class="ag-linha"><div class="nome">Doca ${n}</div>
      <div class="ag-trilho" style="background-size:${t0 ? (100 / ((t1 - t0) / 3600000)).toFixed(3) : 100}% 100%">${agoraLinha}
      ${dia.agendamentos.filter(a => a.doca === n).map(a => `<div class="ag-bloco s-${a.status} ${a.origem === 'encaixe' ? 'encaixe' : ''}" data-ag="${a.id}" role="button" tabindex="0"
        style="left:${pos(new Date(a.inicio).getTime())};width:${larg(a.inicio, a.fim)}" title="${esc(a.fornecedor)} · ${hora(a.inicio)}–${hora(a.fim)} · ${esc(a.status_rotulo)}">
        <b>${esc(a.fornecedor)}</b>${hora(a.inicio)} · ${a.carga && a.carga.batida ? a.carga.volumes + ' vol' : ((a.carga || {}).paletes || 0) + ' pal'}</div>`).join('')}</div></div>`).join('');
    const r = dia.resumo;
    el.innerHTML = `<div class="ag-barra"><div><h1 class="ag-h">Agenda</h1><div class="ag-mini">${chipsLocais(f, 'data-loc')}</div></div><span class="ag-esp"></span>
        <button class="btn sm" id="ag-ant" aria-label="Dia anterior">‹</button>
        <input type="date" id="ag-data" class="ag-busca" style="min-width:0" value="${A.data}">
        <button class="btn sm" id="ag-prox" aria-label="Próximo dia">›</button>
        <button class="btn primary" id="ag-novo">＋ Agendar</button></div>
      <div class="ag-semana">${semana.dias.map(s => { const p = s.ocupacao_pct; const cls = p == null ? '' : p > s.limite_pct ? 'lotado' : p >= s.limite_pct - 10 ? 'cheio' : '';
        return `<button type="button" data-dia="${s.data}" class="${s.data === A.data ? 'on' : ''}" ${s.aberto ? '' : 'disabled'}>
          <b>${s.dia_semana} ${dataBR(s.data)}</b><div class="ag-mini">${s.aberto ? `${s.caminhoes} caminhões · ${p}%` : 'não recebe'}</div>
          <div class="barra"><i class="${cls}" style="width:${Math.min(100, p || 0)}%"></i></div></button>`; }).join('')}</div>
      <div class="ag-duas">
        <div class="ag-panel"><h3>${esc(dia.local.nome)} · ${dia.dia_semana} ${dataBR(dia.data)}
            <span class="ag-mini">${r.total} agendados · ${r.descarregados} descarregados${r.nao_compareceu ? ` · <span class="ag-ruim">${r.nao_compareceu} não vieram</span>` : ''}${r.espera_media != null ? ' · espera média ' + minTxt(r.espera_media) : ''}</span></h3>
          ${t0 ? `<div class="ag-grade"><div class="ag-horas">${horas.map(t => `<span style="left:${pos(t)}">${new Date(t).toLocaleTimeString('pt-BR', { hour: '2-digit', ...TZ })}h</span>`).join('')}</div>${linhas}</div>`
            : '<div class="ag-vazio">Este local não recebe neste dia.</div>'}
        </div>
        <div class="ag-panel"><h3>Pedidos sem agendamento <span class="ag-mini">chegam em até 7 dias</span></h3><div class="ag-pend" id="ag-pend"><div class="ag-mini">Carregando…</div></div></div>
      </div>`;
    el.querySelectorAll('[data-loc]').forEach(b => b.onclick = () => { setLocal(b.dataset.loc); pintarAgenda(); });
    el.querySelectorAll('[data-dia]').forEach(b => b.onclick = () => { A.data = b.dataset.dia; pintarAgenda(); });
    $('#ag-data').onchange = e => { A.data = e.target.value || hojeISO(); pintarAgenda(); };
    $('#ag-ant').onclick = () => { A.data = maisDias(A.data, -1); pintarAgenda(); };
    $('#ag-prox').onclick = () => { A.data = maisDias(A.data, 1); pintarAgenda(); };
    $('#ag-novo').onclick = () => abrirAgendar({ data: A.data < hojeISO() ? hojeISO() : A.data });
    el.querySelectorAll('[data-ag]').forEach(b => { b.onclick = () => abrirDetalhe(+b.dataset.ag); b.onkeydown = e => { if (e.key === 'Enter') abrirDetalhe(+b.dataset.ag); }; });
    api(`/agendamento/api/pendentes?local=${encodeURIComponent(f)}`).then(p => {
      const box = $('#ag-pend'); if (!box) return;
      if (!p.disponivel) { box.innerHTML = '<div class="ag-mini">Pedidos do ERP indisponíveis agora.</div>'; return; }
      box.innerHTML = p.fornecedores.length ? p.fornecedores.map(g => `<div class="ag-pend-l"><div><b>${esc(g.fornecedor)}</b>
          <span class="ag-mini ${g.atrasado ? 'ag-ruim' : ''}">${g.atrasado ? 'atrasado desde' : 'previsto'} ${dataBR(g.previsao)} · ${g.pedidos.length} pedido${g.pedidos.length > 1 ? 's' : ''} · R$ ${Math.round(g.valor).toLocaleString('pt-BR')}</span></div>
          <button class="btn sm" data-pend="${g.codfornec}">Agendar</button></div>`).join('')
        : '<div class="ag-mini">Todos os pedidos dos próximos 7 dias já têm horário.</div>';
      box.querySelectorAll('[data-pend]').forEach(b => b.onclick = () => {
        const g = p.fornecedores.find(x => x.codfornec === +b.dataset.pend);
        abrirAgendar({ data: A.data < hojeISO() ? hojeISO() : A.data, forn: { codfornec: g.codfornec, fornecedor: g.fornecedor }, numpeds: g.pedidos });
      });
    }).catch(() => { const box = $('#ag-pend'); if (box) box.innerHTML = '<div class="ag-mini">Pedidos do ERP indisponíveis agora.</div>'; });
  }

  // ───── Agendar (e o encaixe: chegou sem agendamento) ─────
  function abrirAgendar(op) {
    const f = localAtual();
    const F = { forn: op.forn || null, numpeds: new Set(op.numpeds || []), carga: { tipo: 'seco', batida: false, paletes: 12, volumes: 0 },
                data: op.data, inicio: null, encaixe: !!op.encaixe };
    const agora = !!op.encaixe;   // da portaria: o caminhão já está aqui
    const g = gaveta(`<h2>${agora ? 'Chegou sem agendamento' : 'Agendar entrega'}</h2>
      <div class="ag-mini">${esc((configurados().find(l => l.codfilial === f) || {}).nome || '')}${agora ? ' · entra agora, como encaixe' : ''}</div>
      <div class="ag-sec">Fornecedor</div>
      <div class="ag-res"><input class="ag-busca" id="af-forn" style="width:100%" placeholder="nome ou código do fornecedor" autocomplete="off" value="${esc(F.forn ? F.forn.fornecedor : '')}"><div class="ag-res-lista" id="af-res" hidden></div></div>
      <div id="af-peds"></div>
      <div class="ag-sec">Carga</div>
      <div class="ag-chips" id="af-tipo">${Object.entries(CTX.tipos_carga).map(([k, v]) => `<button type="button" data-tipo="${k}" class="${k === 'seco' ? 'on' : ''}">${esc(v)}</button>`).join('')}</div>
      <div class="ag-chips" id="af-forma" style="margin-top:8px"><button type="button" data-batida="0" class="on">Paletizada</button><button type="button" data-batida="1">Batida (volume solto)</button></div>
      <div class="ag-linha-form" style="margin-top:10px">
        <div class="ag-campo" id="af-pal-box">Paletes<span class="ag-step"><button type="button" data-pal="-1" aria-label="Menos um palete">−</button><b id="af-pal">12</b><button type="button" data-pal="1" aria-label="Mais um palete">+</button></span></div>
        <label class="ag-campo" id="af-vol-box" hidden>Volumes<input id="af-vol" type="text" inputmode="numeric" autocomplete="off"></label>
        <label class="ag-campo">Placa (opcional)<input id="af-placa" maxlength="8" autocomplete="off" style="text-transform:uppercase"></label>
      </div>
      ${agora ? '' : `<div class="ag-sec">Dia</div><input type="date" id="af-data" class="ag-busca" value="${F.data}" min="${hojeISO()}">
      <div class="ag-sec">Horários que cabem <span class="ag-mini" id="af-dur"></span></div><div class="ag-janelas" id="af-jan"><span class="ag-mini">Escolha o fornecedor e a carga.</span></div>
      <label class="ag-tg" style="margin-top:10px"><input type="checkbox" id="af-encaixe"> Encaixe (pode usar a folga do dia)</label>`}
      <label class="ag-campo" style="margin-top:12px">Observação (opcional)<input id="af-obs" maxlength="300"></label>
      <div class="ag-rodape-g"><button class="btn" id="af-cancelar">Cancelar</button><button class="btn primary" id="af-salvar" disabled>${agora ? 'Registrar chegada' : 'Agendar'}</button></div>`);
    const res = g.querySelector('#af-res'), inp = g.querySelector('#af-forn');
    let timer = null, achados = [];
    inp.oninput = () => {
      clearTimeout(timer); F.forn = null; atualizar();
      timer = setTimeout(async () => {
        const q = inp.value.trim(); if (q.length < 2) { res.hidden = true; return; }
        const j = await api('/agendamento/api/fornecedores?q=' + encodeURIComponent(q)).catch(() => ({ fornecedores: [] }));
        achados = j.fornecedores;
        res.innerHTML = achados.map((x, i) => `<div data-i="${i}" class="${i ? '' : 'on'}">${esc(x.fornecedor)} <span class="ag-mini">${x.codfornec}</span></div>`).join('') || '<div class="ag-mini">Nenhum fornecedor.</div>';
        res.hidden = false;
        res.querySelectorAll('[data-i]').forEach(d => d.onclick = () => escolher(achados[+d.dataset.i]));
      }, 220);
    };
    inp.onkeydown = e => { if (e.key === 'Enter' && achados[0]) { e.preventDefault(); escolher(achados[0]); } };
    async function escolher(x) {
      F.forn = x; inp.value = x.fornecedor; res.hidden = true;
      F.numpeds = new Set(op.forn && op.forn.codfornec === x.codfornec ? op.numpeds || [] : []);
      const box = g.querySelector('#af-peds'); box.innerHTML = '<div class="ag-mini" style="margin-top:8px">Buscando pedidos em aberto…</div>';
      const j = await api(`/agendamento/api/pedidos?local=${encodeURIComponent(f)}&codfornec=${x.codfornec}`).catch(() => ({ pedidos: [], disponivel: false }));
      const peds = j.pedidos || [];
      if (!(op.forn && op.forn.codfornec === x.codfornec)) peds.filter(p => !p.agendado).forEach(p => F.numpeds.add(p.numped));
      box.innerHTML = peds.length ? `<div class="ag-sec">Pedidos em aberto deste fornecedor</div><div class="ag-peds">${peds.map(p => `<label><input type="checkbox" value="${p.numped}" ${F.numpeds.has(p.numped) ? 'checked' : ''}>
          nº ${p.numped} <span class="ag-mini">${p.previsao ? 'previsto ' + dataBR(p.previsao) : ''}${p.agendado ? ' · já tem horário' : ''} · R$ ${Math.round(p.valor).toLocaleString('pt-BR')}</span></label>`).join('')}</div>`
        : `<div class="ag-mini" style="margin-top:8px">${j.disponivel === false ? 'Pedidos do ERP indisponíveis agora: dá para agendar sem pedido.' : 'Nenhum pedido em aberto deste fornecedor neste local.'}</div>`;
      box.querySelectorAll('input[type=checkbox]').forEach(c => c.onchange = () => { if (c.checked) F.numpeds.add(+c.value); else F.numpeds.delete(+c.value); });
      atualizar();
    }
    if (F.forn) escolher(F.forn);
    g.querySelectorAll('#af-tipo [data-tipo]').forEach(b => b.onclick = () => { F.carga.tipo = b.dataset.tipo; g.querySelectorAll('#af-tipo button').forEach(x => x.classList.toggle('on', x === b)); atualizar(); });
    g.querySelectorAll('#af-forma [data-batida]').forEach(b => b.onclick = () => {
      F.carga.batida = b.dataset.batida === '1'; g.querySelectorAll('#af-forma button').forEach(x => x.classList.toggle('on', x === b));
      g.querySelector('#af-pal-box').hidden = F.carga.batida; g.querySelector('#af-vol-box').hidden = !F.carga.batida; atualizar();
    });
    g.querySelectorAll('[data-pal]').forEach(b => b.onclick = () => { F.carga.paletes = Math.max(1, Math.min(60, F.carga.paletes + +b.dataset.pal)); g.querySelector('#af-pal').textContent = F.carga.paletes; atualizar(); });
    g.querySelector('#af-vol').oninput = e => { F.carga.volumes = parseInt(e.target.value.replace(/\D/g, ''), 10) || 0; atualizar(); };
    const dt = g.querySelector('#af-data'); if (dt) dt.onchange = () => { F.data = dt.value || hojeISO(); atualizar(); };
    const enc = g.querySelector('#af-encaixe'); if (enc) enc.onchange = () => { F.encaixe = enc.checked; atualizar(); };
    g.querySelector('#af-cancelar').onclick = fecharGaveta;
    let tj = null;
    function atualizar() {
      const salvar = g.querySelector('#af-salvar');
      const cargaOk = F.carga.batida ? F.carga.volumes > 0 : F.carga.paletes > 0;
      if (agora) { salvar.disabled = !(F.forn && cargaOk); return; }
      salvar.disabled = true; F.inicio = null;
      const box = g.querySelector('#af-jan');
      if (!F.forn || !cargaOk) { box.innerHTML = '<span class="ag-mini">Escolha o fornecedor e a carga.</span>'; return; }
      clearTimeout(tj);
      tj = setTimeout(async () => {
        let j; try { j = await enviar('/agendamento/api/janelas', { local: f, data: F.data, carga: F.carga, encaixe: F.encaixe }); }
        catch (e) { box.innerHTML = `<span class="ag-mini ag-ruim">${esc(e.message)}</span>`; return; }
        g.querySelector('#af-dur').textContent = `· esta carga ocupa a doca por ${hm(j.duracao)}`;
        if (!j.janelas.length) { box.innerHTML = `<span class="ag-mini ag-ruim">${j.fechado ? 'O local não recebe neste dia.' : 'Nenhum horário livre para esta carga neste dia' + (F.encaixe ? '.' : ' (a folga do dia fica para encaixe).')} Tente outro dia.</span>`; return; }
        box.innerHTML = j.janelas.map((w, i) => `<button type="button" data-ini="${esc(w.inicio)}" class="${i ? '' : 'on'}" title="doca ${w.doca}">${w.hora}</button>`).join('');
        F.inicio = j.janelas[0].inicio; salvar.disabled = false;
        box.querySelectorAll('[data-ini]').forEach(b => b.onclick = () => { F.inicio = b.dataset.ini; box.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); });
      }, 200);
    }
    g.querySelector('#af-salvar').onclick = async () => {
      const b = g.querySelector('#af-salvar'); b.disabled = true;
      const body = { local: f, codfornec: F.forn.codfornec, carga: F.carga, placa: g.querySelector('#af-placa').value, obs: g.querySelector('#af-obs').value };
      try {
        if (agora) { await enviar('/agendamento/api/encaixe', body); toast('Chegada registrada ✓'); }
        else {
          await enviar('/agendamento/api/agendamentos', { ...body, data: F.data, inicio: F.inicio, numpeds: [...F.numpeds], encaixe: F.encaixe });
          toast(`Agendado para ${dataBR(F.data)} às ${hora(F.inicio)} ✓`); A.data = F.data;
        }
        fecharGaveta(); P.dia = null; mostrar();
      } catch (e) { toast(e.message, true); b.disabled = false; if (!agora) atualizar(); }
    };
    setTimeout(() => (F.forn ? g.querySelector('#af-placa') : inp).focus(), 30);
  }

  // ───── Fornecedores (os números de cada um; a nota de 0 a 100 vem na fase 4) ─────
  const FO = { dias: 90, local: '' };
  async function pintarFornecedores() {
    const el = $('#v-fornecedores');
    const sub = `<div class="ag-sub">Como cada fornecedor entrega: pontualidade (chegou até ${CTX.regras.tolerancia_min} min depois do horário), faltas, recusas, tempo esperando e tempo de doca contra o previsto. Do pior para o melhor.</div>`;
    if (!el.innerHTML) el.innerHTML = `<h1 class="ag-h">Fornecedores</h1>${sub}<div class="ag-vazio">Carregando…</div>`;
    let j; try { j = await api(`/agendamento/api/indicadores?dias=${FO.dias}${FO.local ? '&local=' + encodeURIComponent(FO.local) : ''}`); }
    catch (e) { el.innerHTML = `<h1 class="ag-h">Fornecedores</h1>${vazio('⚠️', 'Não foi possível carregar', esc(e.message))}`; return; }
    const r = j.resumo;
    el.innerHTML = `<div class="ag-barra"><div><h1 class="ag-h">Fornecedores</h1></div><span class="ag-esp"></span>
        <span class="ag-chips">${[['', 'Todos os locais']].concat(configurados().map(l => [l.codfilial, l.nome])).map(([k, v]) => `<button type="button" data-floc="${esc(k)}" class="${FO.local === k ? 'on' : ''}">${esc(v)}</button>`).join('')}</span>
        <span class="ag-chips">${[30, 90, 180].map(d => `<button type="button" data-fdias="${d}" class="${FO.dias === d ? 'on' : ''}">${d} dias</button>`).join('')}</span></div>
      ${sub}
      <div class="ag-kpis">
        <div class="ag-kpi"><div class="l">Agendamentos</div><div class="v">${r.total}</div><div class="s">nos últimos ${j.dias} dias</div></div>
        <div class="ag-kpi"><div class="l">Pontuais</div><div class="v">${r.pontual_pct == null ? '—' : r.pontual_pct + '%'}</div><div class="s">dos que chegaram</div></div>
        <div class="ag-kpi"><div class="l">Não compareceram</div><div class="v">${r.nao_compareceu}</div><div class="s">${r.total ? Math.round(100 * r.nao_compareceu / r.total) + '% dos agendados' : ''}</div></div>
        <div class="ag-kpi"><div class="l">Espera média</div><div class="v">${minTxt(r.espera_media)}</div><div class="s">chegou → doca</div></div>
        <div class="ag-kpi"><div class="l">Tempo de doca</div><div class="v">${minTxt(r.doca_media)}</div><div class="s">médio por caminhão</div></div>
      </div>
      ${j.fornecedores.length ? `<div class="ag-panel ag-tab-wrap"><table class="ag-tab"><thead><tr><th>Fornecedor</th><th class="r">Agendados</th><th class="r">Pontuais</th><th class="r">Faltas</th><th class="r">Recusas</th><th class="r">Espera</th><th class="r">Doca</th><th class="r" title="Tempo de doca a mais (ou a menos) que o previsto pela carga">Doca × previsto</th></tr></thead><tbody>
        ${j.fornecedores.map(x => `<tr><td><b>${esc(x.fornecedor)}</b></td><td class="r">${x.agendados}</td>
          <td class="r ${x.pontual_pct != null && x.pontual_pct < 70 ? 'ag-ruim' : ''}">${x.pontual_pct == null ? '—' : x.pontual_pct + '%'}</td>
          <td class="r ${x.faltas ? 'ag-ruim' : ''}">${x.faltas}</td><td class="r">${x.recusas}</td>
          <td class="r">${minTxt(x.espera_media)}</td><td class="r">${minTxt(x.doca_media)}</td>
          <td class="r ${x.doca_vs_previsto > 10 ? 'ag-ruim' : ''}">${x.doca_vs_previsto == null ? '—' : (x.doca_vs_previsto > 0 ? '+' : '') + Math.round(x.doca_vs_previsto) + ' min'}</td></tr>`).join('')}
      </tbody></table></div>` : vazio('🏷️', 'Sem histórico de entregas ainda', 'Os números de cada fornecedor se formam com as entregas registradas na Portaria.')}`;
    el.querySelectorAll('[data-floc]').forEach(b => b.onclick = () => { FO.local = b.dataset.floc; pintarFornecedores(); });
    el.querySelectorAll('[data-fdias]').forEach(b => b.onclick = () => { FO.dias = +b.dataset.fdias; pintarFornecedores(); });
  }

  // ───── Configuração ─────
  let R = null;            // regras em edição
  const L = {};            // locais em edição, por filial

  function pintarConfig() {
    if (!R) R = JSON.parse(JSON.stringify(CTX.regras));
    CTX.locais.forEach(l => { if (!L[l.codfilial]) L[l.codfilial] = JSON.parse(JSON.stringify(l)); });
    const d = R.descarga, tipos = CTX.tipos_carga;
    const campo = (id, rot, val, dica, attrs) => `<label class="ag-campo">${rot}<input id="${id}" type="text" inputmode="decimal" value="${esc(val)}" ${attrs || ''}>${dica ? `<small>${dica}</small>` : ''}</label>`;
    $('#v-configuracao').innerHTML = `<h1 class="ag-h">Configuração do recebimento</h1>
      <div class="ag-sub">Quantas docas, em que horário e quanto tempo leva cada descarga. É daqui que a agenda sabe quantos caminhões cabem e oferece ao fornecedor só os horários que dão certo. Tudo já vem com o padrão mais comum: mude só o que for diferente.</div>
      <div class="ag-panel">
        <h3>Regras da agenda <span class="ag-mini">valem para todos os locais</span></h3>
        <div class="ag-regras">
          <label class="ag-campo">Intervalo da agenda<select id="r-slot">${[15, 20, 30, 45, 60].map(m => `<option value="${m}" ${+R.slot_min === m ? 'selected' : ''}>${m} min</option>`).join('')}</select><small>de quanto em quanto tempo há horário para marcar</small></label>
          ${campo('r-folga', 'Folga para encaixe (%)', R.folga_pct, 'vagas guardadas para imprevisto; só o recebimento usa')}
          ${campo('r-antec', 'Antecedência mínima (horas)', R.antecedencia_h, 'para agendar, trocar ou cancelar')}
          ${campo('r-toler', 'Tolerância de atraso (min)', R.tolerancia_min, 'passou disso sem chegar: não compareceu')}
          <div class="ag-sep">Tempo de descarga</div>
          ${campo('r-base', 'Tempo fixo por caminhão (min)', d.base_min, 'encostar, abrir, conferir a nota')}
          ${Object.entries(tipos).map(([k, rot]) => campo('r-mp-' + k, `Minutos por palete (${rot.toLowerCase()})`, String(d.min_palete[k]).replace('.', ','))).join('')}
          ${campo('r-vol', 'Volumes por palete (carga batida)', d.volumes_por_palete, 'para converter volume solto em palete')}
          ${campo('r-fator', 'Carga batida demora (vezes)', String(d.fator_batida).replace('.', ','), 'descarregar volume a volume é mais lento')}
          ${campo('r-media', 'Carga média (paletes)', R.carga_media_paletes, 'só para a estimativa abaixo')}
          <div class="ag-previa" id="r-previa"></div>
        </div>
        <div class="ag-acoes"><button class="btn primary" id="r-salvar">Salvar regras</button></div>
      </div>
      <div class="ag-locais">${CTX.locais.map(l => cardLocal(L[l.codfilial])).join('')}</div>`;
    ligarRegras();
    CTX.locais.forEach(l => ligarLocal(l.codfilial));
    previaRegras();
  }

  function lerRegras() {
    const v = id => $('#' + id).value;
    return {
      slot_min: +v('r-slot'), folga_pct: v('r-folga'), antecedencia_h: v('r-antec'), tolerancia_min: v('r-toler'),
      carga_media_paletes: v('r-media'),
      descarga: { base_min: v('r-base'), volumes_por_palete: v('r-vol'), fator_batida: v('r-fator'),
        min_palete: Object.fromEntries(Object.keys(CTX.tipos_carga).map(k => [k, v('r-mp-' + k)])) },
    };
  }

  let timerPrevia = null;
  function previaRegras() {
    clearTimeout(timerPrevia);
    timerPrevia = setTimeout(async () => {
      const box = $('#r-previa'); if (!box) return;
      try {
        const j = await enviar('/agendamento/api/simular', { regras: lerRegras() });
        const n = $('#r-media').value;
        box.innerHTML = `<span class="ag-mini">Uma carga de ${esc(n)} paletes ocupa a doca por:</span>` +
          Object.entries(CTX.tipos_carga).map(([k, rot]) => `<span class="ag-chip">${rot} <b>${hm(j.duracoes[k])}</b></span>`).join('') +
          `<span class="ag-chip">Batida <b>${hm(j.duracoes.batida)}</b></span>`;
        $('#r-salvar').disabled = false;
      } catch (e) {
        box.innerHTML = `<span class="ag-mini" style="color:var(--red)">${esc(e.message)}</span>`;
        $('#r-salvar').disabled = true;
      }
    }, 250);
  }

  function ligarRegras() {
    document.querySelectorAll('#v-configuracao .ag-regras input, #r-slot').forEach(i => { i.oninput = previaRegras; i.onchange = previaRegras; });
    $('#r-salvar').onclick = async () => {
      try {
        const j = await enviar('/agendamento/api/regras', lerRegras(), 'PUT');
        CTX.regras = j.regras; R = JSON.parse(JSON.stringify(j.regras));
        j.locais.forEach(l => { const e = L[l.codfilial]; if (e) e.estimativa = l.estimativa; });
        CTX.locais = j.locais.map(l => ({ ...l, ...(L[l.codfilial] ? { docas: L[l.codfilial].docas, horarios: L[l.codfilial].horarios } : {}) }));
        toast('Regras salvas ✓');
        CTX.locais.forEach(l => pintarEstimativa(l.codfilial, l.estimativa));
      } catch (e) { toast(e.message, true); }
    };
  }

  function cardLocal(l) {
    const outros = CTX.locais.filter(x => x.codfilial !== l.codfilial);
    return `<div class="ag-panel" data-local="${esc(l.codfilial)}">
      <div class="ag-local-cab"><div><h3>${esc(l.nome)}</h3>
        <div class="ag-mini">${l.configurado ? 'Configurado' + (l.atualizado_em ? ' em ' + new Date(l.atualizado_em).toLocaleDateString('pt-BR') : '') : 'Ainda não configurado: abaixo está o padrão sugerido'}</div></div>
        <span class="ag-st ${l.configurado ? 'ok' : 'pend'}">${l.configurado ? 'Configurado' : 'A configurar'}</span></div>
      <div class="ag-docas">Docas <span class="ag-step"><button type="button" data-doca="-1" aria-label="Menos uma doca">−</button><b class="ag-ndocas">${l.docas}</b><button type="button" data-doca="1" aria-label="Mais uma doca">+</button></span>
        <span class="ag-mini">quantos caminhões descarregam ao mesmo tempo</span></div>
      <div class="ag-dias">${CTX.dias.map((nome, i) => { const h = l.horarios[String(i)]; return `<div class="ag-dia ${h ? '' : 'fechado'}" data-dia="${i}">
          <b>${nome}</b><label class="ag-tg"><input type="checkbox" class="ag-abre" ${h ? 'checked' : ''}> recebe</label>
          <span class="ag-hrs"><input type="time" class="ag-ini" value="${h ? h[0] : '06:00'}" step="900" aria-label="${nome}: abre"> às <input type="time" class="ag-fim" value="${h ? h[1] : '14:00'}" step="900" aria-label="${nome}: fecha"></span></div>`; }).join('')}</div>
      <div class="ag-est" data-est></div>
      <div class="ag-acoes">
        ${outros.length ? '<button class="btn sm" data-copiar-abrir>Copiar para outras lojas</button>' : ''}
        <button class="btn primary sm" data-salvar>${l.configurado ? 'Salvar' : 'Salvar este local'}</button></div>
      ${outros.length ? `<div class="ag-copiar" hidden>Copiar docas e horários de <b>${esc(l.nome)}</b> para:
        ${outros.map(o => `<label><input type="checkbox" value="${esc(o.codfilial)}" checked> ${esc(o.nome)}</label>`).join('')}
        <button class="btn sm primary" data-copiar>Copiar</button></div>` : ''}
    </div>`;
  }

  function lerLocal(f) {
    const box = document.querySelector(`[data-local="${f}"]`), l = L[f];
    const horarios = {};
    box.querySelectorAll('.ag-dia').forEach(d => {
      horarios[d.dataset.dia] = d.querySelector('.ag-abre').checked ? [d.querySelector('.ag-ini').value, d.querySelector('.ag-fim').value] : null;
    });
    l.horarios = horarios;
    return { docas: l.docas, horarios, ativo: true };
  }

  function pintarEstimativa(f, est, erro) {
    const box = document.querySelector(`[data-local="${f}"] [data-est]`); if (!box) return;
    if (erro) { box.innerHTML = `<span style="color:var(--red)">${esc(erro)}</span>`; return; }
    const dias = est.por_dia.filter(d => d.aberto);
    box.innerHTML = `Com isso recebe <b>≈ ${est.dia_util}</b> caminhões num dia cheio e <b>≈ ${est.semana}</b> na semana
      <span class="ag-mini">(carga média de ${esc(CTX.regras.carga_media_paletes)} paletes de seco = ${hm(est.duracao_carga_media)} de doca, já tirando a folga)</span>
      <div class="ag-mini">${dias.map(d => `${d.dia} ${d.caminhoes}`).join(' · ')}</div>`;
  }

  const timersLocal = {};
  function simularLocal(f) {
    clearTimeout(timersLocal[f]);
    timersLocal[f] = setTimeout(async () => {
      const btn = document.querySelector(`[data-local="${f}"] [data-salvar]`);
      try { const j = await enviar('/agendamento/api/simular', { local: lerLocal(f) }); pintarEstimativa(f, j.estimativa); btn.disabled = false; }
      catch (e) { pintarEstimativa(f, null, e.message); btn.disabled = true; }
    }, 200);
  }

  function ligarLocal(f) {
    const box = document.querySelector(`[data-local="${f}"]`), l = L[f];
    box.querySelectorAll('[data-doca]').forEach(b => b.onclick = () => {
      l.docas = Math.max(1, Math.min(50, l.docas + +b.dataset.doca));
      box.querySelector('.ag-ndocas').textContent = l.docas; simularLocal(f);
    });
    box.querySelectorAll('.ag-dia').forEach(d => {
      d.querySelector('.ag-abre').onchange = e => { d.classList.toggle('fechado', !e.target.checked); simularLocal(f); };
      d.querySelectorAll('input[type=time]').forEach(i => { i.onchange = () => simularLocal(f); });
    });
    box.querySelector('[data-salvar]').onclick = async () => {
      try {
        const j = await enviar(`/agendamento/api/locais/${encodeURIComponent(f)}`, lerLocal(f), 'PUT');
        Object.assign(l, { configurado: true, atualizado_em: new Date().toISOString(), estimativa: j.estimativa });
        const c = CTX.locais.find(x => x.codfilial === f); Object.assign(c, { configurado: true, docas: l.docas, horarios: l.horarios, estimativa: j.estimativa });
        toast(`${l.nome} salvo ✓`);
        box.outerHTML = cardLocal(l); ligarLocal(f); pintarEstimativa(f, j.estimativa);
      } catch (e) { toast(e.message, true); }
    };
    const ab = box.querySelector('[data-copiar-abrir]'), cp = box.querySelector('.ag-copiar');
    if (ab) ab.onclick = () => { cp.hidden = !cp.hidden; };
    const bc = box.querySelector('[data-copiar]');
    if (bc) bc.onclick = async () => {
      const para = [...cp.querySelectorAll('input:checked')].map(i => i.value);
      if (!para.length) { toast('Marque ao menos uma loja.', true); return; }
      try {
        await enviar(`/agendamento/api/locais/${encodeURIComponent(f)}`, lerLocal(f), 'PUT');   // copia o que está na tela
        const j = await enviar(`/agendamento/api/locais/${encodeURIComponent(f)}/copiar`, { para });
        toast(`Copiado para ${j.copiados} ${j.copiados === 1 ? 'loja' : 'lojas'} ✓`);
        await carregar(true);
      } catch (e) { toast(e.message, true); }
    };
    pintarEstimativa(f, l.estimativa);
  }

  /* Quem está logado, no papel DESTE módulo. O cabeçalho escreve o perfil do Comercial ("Leitura",
     "viewer"), que aqui não diz nada; ele chega por outra requisição, então o observador reaplica —
     checando antes de escrever, senão a própria escrita redispara o observador (laço). */
  function papelNaTela() {
    const rot = CTX.papel === 'gestor' ? 'Gestor de recebimento' : 'Recebimento';
    const aplicar = () => {
      const p = document.querySelector('.side-nav .papel'), u = document.getElementById('userInfo');
      if (p && p.textContent !== '● ' + rot) p.textContent = '● ' + rot;
      const linha = `${CTX.nome || ''} · ${rot}`;
      if (u && u.textContent !== linha) u.textContent = linha;
    };
    aplicar();
    const alvo = document.querySelector('.side-nav') || document.body;
    new MutationObserver(aplicar).observe(alvo, { subtree: true, childList: true, characterData: true });
    const u = document.getElementById('userInfo'); if (u) new MutationObserver(aplicar).observe(u, { childList: true, characterData: true, subtree: true });
  }

  async function carregar(recarregarConfig) {
    const primeira = !CTX;
    CTX = await api('/agendamento/api/contexto');
    if (primeira) papelNaTela();
    if (recarregarConfig) { R = null; Object.keys(L).forEach(k => delete L[k]); }
    const cfg = document.querySelector('.side-nav a.item[data-view="configuracao"]');
    if (cfg) cfg.hidden = CTX.papel !== 'gestor';
    mostrar();
  }

  window.addEventListener('hashchange', () => { if (CTX) mostrar(); });
  carregar().catch(e => {
    document.querySelector('.ag-main').innerHTML = `<div class="ag-panel ag-vazio"><div class="ic">⚠️</div><b>Não foi possível abrir o Agendamento</b><p>${esc(e.message)}</p></div>`;
  });
})();
