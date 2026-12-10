/* Run synchronously before stylesheets and the first paint. */
(() => {
  const root = document.documentElement;
  let theme = "system";
  try {
    const saved = localStorage.getItem("sovet-theme");
    if (["system", "light", "dark"].includes(saved)) theme = saved;
  } catch (_) {}
  root.dataset.theme = theme;
})();
