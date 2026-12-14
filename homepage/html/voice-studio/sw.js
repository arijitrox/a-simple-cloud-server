// Voice Studio is no longer an offline app. This stub replaces the
// old worker so any browser that still has it drops its cache and unregisters.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith('voice-studio-')).map((k) => caches.delete(k))))
      .then(() => self.registration.unregister())
  );
});
