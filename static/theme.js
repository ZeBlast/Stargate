// Runs before the page draws, so the chosen theme shows without a flash.
// "system" (the default) follows the device's light or dark setting.
(function () {
  var t = "system";
  try { t = localStorage.getItem("fh.theme") || "system"; } catch (e) {}
  if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t);
})();
