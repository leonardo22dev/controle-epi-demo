// Service Worker do PWA — Gestão de EPI.
// Servido na raiz (/sw.js, via rota Flask dedicada em epi/__init__.py) pra
// ter escopo "/" inteiro, não só "/static/" (onde o arquivo mora fisicamente).
//
// Estratégia deliberadamente conservadora, porque isso é um sistema de
// dados (estoque, permissões, sessão) — nunca vale a pena servir uma
// página HTML antiga do cache achando que é a atual:
//   - Assets estáticos (CSS/JS/imagens): cache primeiro, atualiza em segundo
//     plano — raramente mudam, ganha velocidade sem risco de dado errado.
//   - Navegação (páginas HTML): sempre tenta a rede primeiro; só cai pro
//     offline.html se não conseguir falar com o servidor de jeito nenhum.
//   - Qualquer requisição que não seja GET (POST de formulário, etc.) nunca
//     é interceptada — vai direto pra rede, como se o Service Worker nem
//     existisse.
const CACHE_NOME = "epi-cache-v4";
const ARQUIVOS_APP_SHELL = [
  "/static/css/style.css",
  "/static/js/app.js",
  "/static/img/logo_empresa.png",
  "/static/img/icon-192.png",
  "/static/img/icon-512.png",
  "/static/offline.html",
];

self.addEventListener("install", (evento) => {
  evento.waitUntil(
    caches.open(CACHE_NOME).then((cache) => cache.addAll(ARQUIVOS_APP_SHELL))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches
      .keys()
      .then((nomes) => Promise.all(nomes.filter((n) => n !== CACHE_NOME).map((n) => caches.delete(n))))
  );
  self.clients.claim();
});

self.addEventListener("fetch", (evento) => {
  const requisicao = evento.request;
  if (requisicao.method !== "GET") return;

  const url = new URL(requisicao.url);

  if (url.pathname.startsWith("/static/")) {
    evento.respondWith(
      caches.match(requisicao).then((cacheado) => {
        const buscaRede = fetch(requisicao)
          .then((resposta) => {
            if (resposta.ok) {
              const copia = resposta.clone();
              caches.open(CACHE_NOME).then((cache) => cache.put(requisicao, copia));
            }
            return resposta;
          })
          .catch(() => cacheado);
        return cacheado || buscaRede;
      })
    );
    return;
  }

  if (requisicao.mode === "navigate") {
    evento.respondWith(fetch(requisicao).catch(() => caches.match("/static/offline.html")));
  }
});
