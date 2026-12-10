/* Run synchronously before stylesheets and the first paint. */
(() => {
  const root = document.documentElement;
  let theme = "system";
  try {
    const saved = localStorage.getItem("sovet-theme");
    if (["system", "light", "dark"].includes(saved)) theme = saved;
  } catch (_) {}
  root.dataset.theme = theme;
  const now = new Date();
  const winter = now.getMonth() === 11 || (now.getMonth() === 0 && now.getDate() <= 8);
  root.classList.toggle("identity-winter", winter);
})();
