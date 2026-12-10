(() => {
  document.querySelectorAll("[data-password-toggle]").forEach(button => {
    const field = document.getElementById(button.dataset.passwordToggle);
    if (!field) return;
    button.addEventListener("click", () => {
      const shown = field.type === "password";
      field.type = shown ? "text" : "password";
      button.setAttribute("aria-pressed", String(shown));
      button.setAttribute("aria-label", shown ? "Скрыть пароль" : "Показать пароль");
    });
  });
  const forms = document.querySelectorAll("[data-identity-submit]");
  forms.forEach(form => form.addEventListener("submit", () => {
    const button = form.querySelector("button[type=submit],button:not([type])");
    if (button) { button.dataset.originalText = button.textContent; button.textContent = "Подождите…"; button.disabled = true; }
  }));
  function restore() {
    forms.forEach(form => form.querySelectorAll("button[data-original-text]").forEach(button => {
      button.disabled = false; button.textContent = button.dataset.originalText; delete button.dataset.originalText;
    }));
    try { const theme = localStorage.getItem("sovet-theme"); document.documentElement.dataset.theme = ["light","dark","system"].includes(theme) ? theme : "system"; } catch (_) {}
  }
  window.addEventListener("pageshow", restore);
  window.addEventListener("storage", event => { if(event.key === "sovet-theme") restore(); });
})();