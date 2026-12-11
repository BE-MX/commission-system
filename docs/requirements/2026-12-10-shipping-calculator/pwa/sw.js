/* 首次联网打开后缓存同一版本的页面与费率。构建器根据文件内容更新版本。 */
const scope = self.registration.scope;
const cachePrefix = `shipping-calculator:${scope}:`;
const cacheName = cachePrefix + "__RELEASE__";
const files = __PRECACHE_FILES__;
const indexUrl = new URL("index.html", scope).href;
const resources = new Set(files.map((file) => new URL(file, scope).href));

self.addEventListener("install", (event) => {
  const requests = [...resources].map((url) => new Request(url, { cache: "reload" }));
  event.waitUntil(caches.open(cacheName).then((cache) => cache.addAll(requests)));
});
self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys
      .filter((key) => key.startsWith(cachePrefix) && key !== cacheName)
      .map((key) => caches.delete(key))))
    .then(() => self.clients.claim()));
});

async function respond(request) {
  const url = new URL(request.url);
  const assetUrl = url.origin + url.pathname;
  const cache = await caches.open(cacheName);
  const key = request.mode === "navigate" && assetUrl === scope ? indexUrl : assetUrl;
  if (resources.has(key)) {
    const cached = await cache.match(key);
    if (cached) return cached;
  }
  try {
    return await fetch(request);
  } catch (error) {
    if (request.mode === "navigate") {
      const entry = await cache.match(indexUrl);
      if (entry) return entry;
    }
    throw error;
  }
}

self.addEventListener("fetch", (event) => {
  if (event.request.method === "GET" && event.request.url.startsWith(scope)) {
    event.respondWith(respond(event.request));
  }
});
