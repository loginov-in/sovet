(() => {
  const menu = document.querySelector(".settings-mobile-menu");
  const small = window.matchMedia("(max-width: 760px)");
  function adapt() { if (menu) menu.open = !small.matches; }
  adapt();
  small.addEventListener("change", adapt);
  document.querySelectorAll("[data-dialog-open]").forEach(button => {
    button.addEventListener("click", () => {
      const dialog = document.getElementById(button.dataset.dialogOpen);
      if (dialog && !dialog.open) dialog.showModal();
    });
  });
  document.querySelectorAll("[data-dialog-close]").forEach(button => {
    button.addEventListener("click", () => button.closest("dialog").close());
  });
})();
