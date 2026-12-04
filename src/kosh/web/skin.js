/* Runs before first paint: pick the look (void by default, plain on request) so nothing flashes. */
(function () {
  var skin = "void", theme = null;
  try { skin = localStorage.getItem("kosh-skin") || "void"; theme = localStorage.getItem("kosh-theme"); } catch (e) { /* private mode */ }
  if (skin === "hud") skin = "void";   // the earlier look's saved name
  var root = document.documentElement;
  root.dataset.skin = skin;
  if (skin === "void") root.dataset.theme = "dark";
  else if (theme) root.dataset.theme = theme;
})();
