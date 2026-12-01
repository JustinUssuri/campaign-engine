// Shared lightweight i18n helper for campaign companion web pages (reads /web/campaign.json).
window.ccConfigPromise = fetch("/web/campaign.json", { cache: "no-store" })
  .then(r => (r.ok ? r.json() : {}))
  .catch(() => ({}));

window.ccConfigPromise.then(cfg => {
  const isEn = cfg && cfg.lang === "en";
  window.ccIsEn = isEn;
  if (!isEn) return;
  document.documentElement.lang = "en";
  const navLabels = {
    "/": "Gallery",
    "/web/novel.html": "Novel",
    "/maps/atlas.html": "Atlas",
    "/maps/battle.html": "Battlemap",
  };
  document.querySelectorAll(".cc-nav a").forEach(a => {
    const label = navLabels[a.getAttribute("href")];
    if (label) a.textContent = label;
  });
});
