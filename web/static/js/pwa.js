// Registers the service worker that makes FloorVox installable (web/sw.js, scope "/").
export function registerServiceWorker() {
  if (!("serviceWorker" in navigator)) return;
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      /* the app works without it; it is only not installable */
    });
  });
}
