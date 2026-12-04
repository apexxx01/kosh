/* Runs before first paint: pick the skin (HUD by default, calm on request) so nothing flashes. */
(function () {
  var skin = "hud", theme = null;
  try { skin = localStorage.getItem("kosh-skin") || "hud"; theme = localStorage.getItem("kosh-theme"); } catch (e) { /* private mode */ }
  var root = document.documentElement;
  root.dataset.skin = skin;
  if (skin === "hud") root.dataset.theme = "dark";
  else if (theme) root.dataset.theme = theme;
})();
