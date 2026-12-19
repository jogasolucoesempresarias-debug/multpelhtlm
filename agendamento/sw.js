/* Portaria sem internet (fase 5): guarda no aparelho a TELA e o DIA já carregados. Sempre tenta a rede primeiro; só usa
   o guardado quando ela falha. Os toques feitos sem rede ficam na fila do agendamento.js, não aqui.
   Guarda só o que a Portaria precisa, e apaga tudo quando a sessão termina (tablet que passa de mão em mão). */
const CACHE = 'ag-v1';
const guarda = u => u.pathname === '/agendamento/' || u.pathname === '/agendamento/api/contexto' || u.pathname === '/agendamento/api/dia'
  || u.pathname === '/api/me' || u.pathname.startsWith('/static/');
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || !guarda(u)) return;
  e.respondWith((async () => {
    try {
      const r = await fetch(e.request);
      if (r.redirected || r.status === 401 || r.status === 403) await caches.delete(CACHE);
      else if (r.ok) {
        const c = await caches.open(CACHE);
        if (u.pathname === '/agendamento/api/dia') for (const k of await c.keys()) {      // um dia por loja: o de ontem não fica
          const v = new URL(k.url); if (v.pathname === u.pathname && v.searchParams.get('local') === u.searchParams.get('local') && v.search !== u.search) await c.delete(k);
        }
        await c.put(e.request, r.clone());
      }
      return r;
    } catch (x) {
      const g = await (await caches.open(CACHE)).match(e.request);
      if (g) return g;
      throw x;
    }
  })());
});
