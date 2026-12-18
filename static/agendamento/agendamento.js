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

  // ───── Portaria, Agenda, Fornecedores (fase 0: o estado vazio verdadeiro) ─────
  const configurados = () => CTX.locais.filter(l => l.configurado && l.ativo);
  function vazio(ic, titulo, texto, botao) {
    return `<div class="ag-panel ag-vazio"><div class="ic">${ic}</div><b>${titulo}</b><p>${texto}</p>${botao || ''}</div>`;
  }
  const irConfig = () => CTX.papel === 'gestor' && !configurados().length
    ? '<a class="btn primary" href="#configuracao">Configurar os locais de recebimento</a>' : '';

  function pintarPortaria() {
    const hoje = new Date().toLocaleDateString('pt-BR', { weekday: 'long', day: '2-digit', month: '2-digit' });
    $('#v-portaria').innerHTML = `<h1 class="ag-h">Portaria</h1>
      <div class="ag-sub">Hoje, ${esc(hoje)}. Cada caminhão aparece aqui na ordem do horário, com um botão só: o do próximo passo.</div>
      ${configurados().length
        ? vazio('🚚', 'Nenhum caminhão agendado para hoje', 'Quando os fornecedores começarem a agendar, os caminhões do dia aparecem aqui: chegou → na doca → descarregou → liberado.')
        : vazio('⚙️', 'Os locais de recebimento ainda não foram configurados', CTX.papel === 'gestor'
            ? 'Antes do primeiro agendamento, diga quantas docas cada loja tem e em que horário recebe. Leva poucos minutos: tudo já vem com o padrão mais comum.'
            : 'O gestor de recebimento precisa configurar as docas e os horários de cada loja antes do primeiro agendamento.', irConfig())}`;
  }

  function pintarAgenda() {
    $('#v-agenda').innerHTML = `<h1 class="ag-h">Agenda</h1>
      <div class="ag-sub">O dia e a semana de cada loja, doca por doca, e os pedidos em aberto que ainda não têm horário marcado.</div>
      ${vazio('🗓️', 'Nenhum agendamento ainda', configurados().length
        ? `Capacidade configurada: ${configurados().map(l => `<b>${esc(l.nome)}</b> ≈ ${l.estimativa.dia_util} caminhões por dia`).join(' · ')}. Os agendamentos aparecem aqui assim que forem marcados.`
        : 'Configure os locais de recebimento para abrir a agenda.', irConfig())}`;
  }

  function pintarFornecedores() {
    $('#v-fornecedores').innerHTML = `<h1 class="ag-h">Fornecedores</h1>
      <div class="ag-sub">A nota de entrega de cada fornecedor: pontualidade, faltas, nota diferente do pedido e tempo de doca. É a mesma nota que o comprador vê na hora de negociar.</div>
      ${vazio('🏷️', 'Sem histórico de entregas ainda', 'A nota de cada fornecedor se forma com as entregas registradas na Portaria. Quanto mais entregas, mais justa a nota.')}`;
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
