self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));

// The installed app always asks the server for current stock and prices.
// Only the home screen receives an offline page. Never store customer or staff data here.
self.addEventListener('fetch', event => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== 'GET' || req.mode !== 'navigate' ||
      url.origin !== self.location.origin || url.pathname !== '/') return;
  event.respondWith(fetch(req).catch(() => new Response(`<!doctype html>
<html lang="fa" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cartak · Offline</title><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f5f6f3;color:#252a31;font:1rem/1.65 system-ui}
main{max-width:26rem;padding:2rem}h1{color:#376e64}a{color:#305e57}
</style><main><h1>Cartak</h1><p>برای دیدن بسته‌ها و خرید کارت، به انترنت وصل شوید.</p>
<p lang="ps">د بستو لیدلو او کارت اخیستلو لپاره له انټرنېټ سره وصل شئ.</p>
<p lang="en" dir="ltr">Connect to the internet to see packages and buy a card.</p>
<a href="/">تلاش دوباره · بیا هڅه · Retry</a></main></html>`,
    {status:503, headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}})));
});
