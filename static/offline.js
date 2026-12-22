// Comes back to the app by itself as soon as the hub answers again.
(function () {
  const status = document.getElementById("offStatus");
  const btn = document.getElementById("offRetry");
  let busy = false;
  async function check(byHand) {
    if (busy) return;
    busy = true; btn.disabled = true;
    if (byHand) status.textContent = "Trying…";
    try {
      const r = await fetch("/api/me", { cache: "no-store" });
      if (r.ok) { location.reload(); return; }
      throw new Error("not ready");
    } catch (_e) {
      status.textContent = "Still can't reach it. Trying again every 10 seconds…";
    } finally { busy = false; btn.disabled = false; }
  }
  btn.addEventListener("click", () => check(true));
  setInterval(check, 10000);
  window.addEventListener("online", () => check(false));
})();
