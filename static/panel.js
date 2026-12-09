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

(() => {
  let dragged = null;
  const message = document.getElementById("board-message");
  document.querySelectorAll("[data-move-url]").forEach(card => {
    card.addEventListener("dragstart", event => { dragged = card; event.dataTransfer.setData("text/plain", "task"); });
    card.addEventListener("dragend", () => { dragged = null; document.querySelectorAll(".drop-target").forEach(x => x.classList.remove("drop-target")); });
  });
  document.querySelectorAll(".kanban-column").forEach(column => {
    column.addEventListener("dragover", event => { if (dragged) { event.preventDefault(); column.classList.add("drop-target"); } });
    column.addEventListener("dragleave", () => column.classList.remove("drop-target"));
    column.addEventListener("drop", async event => {
      event.preventDefault(); column.classList.remove("drop-target");
      const card = dragged; dragged = null;
      if (!card) return;
      const token = card.querySelector("[name=csrf_token]").value;
      try {
        const response = await fetch(card.dataset.moveUrl, {method:"POST", headers:{Accept:"application/json"},
          body:new URLSearchParams({csrf_token:token,status:column.dataset.status})});
        if (!response.ok || !(response.headers.get("content-type") || "").includes("application/json")) throw new Error();
        column.append(card); card.querySelector("select").value = column.dataset.status;
        message.textContent = "Статус сохранён.";
      } catch (_) { message.textContent = "Не удалось переместить поручение. Обновите страницу."; }
    });
  });
})();
