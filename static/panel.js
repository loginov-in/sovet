(() => {
  const root = document.documentElement;
  const picker = document.querySelector("[data-theme-picker]");
  const allowed = ["system", "light", "dark"];
  let theme = "system";
  try { const saved = localStorage.getItem("sovet-theme"); if (allowed.includes(saved)) theme = saved; } catch (_) {}
  root.dataset.theme = theme;
  if (picker) {
    picker.value = theme;
    picker.addEventListener("change", () => {
      if (!allowed.includes(picker.value)) return;
      root.dataset.theme = picker.value;
      try { localStorage.setItem("sovet-theme", picker.value); } catch (_) {}
    });
  }
})();
