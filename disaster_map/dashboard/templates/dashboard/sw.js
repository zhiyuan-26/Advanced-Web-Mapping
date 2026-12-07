{% load static %}
// Service worker for the Community Safety & Hazard Dashboard.
// Rendered as a Django template by dashboard.views.service_worker and served at /sw.js,
// so its scope is the whole site. The static tag keeps the file names right after collectstatic.

const CACHE_VERSION = 'v2';
const STATIC_CACHE = `static-${CACHE_VERSION}`;
const RUNTIME_CACHE = `runtime-${CACHE_VERSION}`;
const TILE_CACHE = `tiles-${CACHE_VERSION}`;
const MAX_TILES = 300;

const OFFLINE_URL = '{% url "offline" %}';

// Files saved when the service worker installs (the app shell)
const PRECACHE_URLS = [
    '/',
    OFFLINE_URL,
    '{% static "css/base.css" %}',
    '{% static "css/map.css" %}',
    '{% static "css/dashboard.css" %}',
    '{% static "js/map.js" %}',
    '{% static "js/pwa.js" %}',
    '{% static "manifest.json" %}',
    '{% static "icons/icon-192.png" %}',
    '{% static "icons/icon-512.png" %}',
];

// -------------
// Lifecycle
// -------------
self.addEventListener('install', (event) => {
    event.waitUntil(precacheAppShell());
    self.skipWaiting();  // activate straight away instead of waiting for old tabs to close
});

self.addEventListener('activate', (event) => {
    event.waitUntil(deleteOldCaches());
    self.clients.claim();  // start controlling already-open pages
});

async function precacheAppShell() {
    const cache = await caches.open(STATIC_CACHE);
    // cache: 'reload' skips the browser's HTTP cache so we never precache a stale file
    const requests = PRECACHE_URLS.map(url => new Request(url, { cache: 'reload' }));
    await cache.addAll(requests);
}

async function deleteOldCaches() {
    const keep = [STATIC_CACHE, RUNTIME_CACHE, TILE_CACHE];
    const names = await caches.keys();
    for (const name of names) {
        if (!keep.includes(name)) {
            await caches.delete(name);
        }
    }
}

// -------------
// Routing
// -------------
self.addEventListener('fetch', (event) => {
    const request = event.request;

    // Reports, upvotes and alert searches are POSTs: always send them to the network
    // Only handle normal web requests: skip browser extensions (chrome-extension://),
    // data: URLs, and non-GET requests such as POST upvotes and reports
    if (request.method !== 'GET' || !request.url.startsWith('http')) {
        return; // let the browser handle it normally
    }

    const url = new URL(request.url);
    const sameOrigin = url.origin === self.location.origin;

    // Never cache the admin site
    if (sameOrigin && url.pathname.startsWith('/admin/')) {
        return;
    }

    if (request.mode === 'navigate') {
        event.respondWith(pageNetworkFirst(request));
    } else if (url.hostname.endsWith('tile.openstreetmap.org')) {
        event.respondWith(tileCacheFirst(request));
    } else if (sameOrigin && url.pathname.startsWith('/api/')) {
        event.respondWith(apiNetworkFirst(request));
    } else {
        // Our static files and the CDN libraries (Bootstrap, Leaflet, leaflet.heat)
        event.respondWith(staticCacheFirst(request));
    }
});

// Pages: try the network, fall back to the cached dashboard, then the offline page
async function pageNetworkFirst(request) {
    try {
        const response = await fetch(request);
        if (response.ok && new URL(request.url).pathname === '/') {
            const cache = await caches.open(STATIC_CACHE);
            cache.put('/', response.clone());
        }
        return response;
    } catch (error) {
        const cached = await caches.match(request, { ignoreSearch: true });
        return cached || caches.match(OFFLINE_URL);
    }
}

// API data: fresh data when online, the last copy we saw when offline
async function apiNetworkFirst(request) {
    try {
        const response = await fetch(request);
        if (response.ok) {
            const cache = await caches.open(RUNTIME_CACHE);
            cache.put(request, response.clone());
        }
        return response;
    } catch (error) {
        const cached = await caches.match(request);
        if (cached) {
            return cached;
        }
        return new Response(JSON.stringify({ error: 'You are offline' }), {
            status: 503,
            headers: { 'Content-Type': 'application/json' },
        });
    }
}

// Map tiles: they rarely change, so use the cached one if we have it
async function tileCacheFirst(request) {
    const cached = await caches.match(request);
    if (cached) {
        return cached;
    }
    try {
        const response = await fetch(request);
        if (response.ok || response.type === 'opaque') {
            const cache = await caches.open(TILE_CACHE);
            await cache.put(request, response.clone());
            trimCache(TILE_CACHE, MAX_TILES);
        }
        return response;
    } catch (error) {
        return new Response('', { status: 503 });
    }
}

// CSS, JS, icons and CDN libraries: cached copy first, network if missing
async function staticCacheFirst(request) {
    const cached = await caches.match(request);
    if (cached) {
        return cached;
    }
    try {
        const response = await fetch(request);
        if (response.ok || response.type === 'opaque') {
            const cache = await caches.open(RUNTIME_CACHE);
            // Caching is best-effort: a failure here shouldn't break the request
            cache.put(request, response.clone()).catch(() => {});
        }
        return response;
    } catch (error) {
        return new Response('', { status: 503 });
    }
}

// Delete the oldest entries so the tile cache doesn't grow forever
async function trimCache(cacheName, maxItems) {
    const cache = await caches.open(cacheName);
    const keys = await cache.keys();
    for (let i = 0; i < keys.length - maxItems; i++) {
        await cache.delete(keys[i]);
    }
}