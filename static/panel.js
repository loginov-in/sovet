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
      root.classList.add("theme-transition");
      root.dataset.theme = picker.value;
      try { localStorage.setItem("sovet-theme", picker.value); } catch (_) {}
    });
  }
})();

(() => {
  let dragged = null;
  let pending = false;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const message = document.getElementById("board-message");
  document.querySelectorAll("[data-move-url]").forEach(card => {
    card.addEventListener("dragstart", event => {
      if (pending) { event.preventDefault(); return; }
      dragged = card; card.classList.add("is-dragging");
      event.dataTransfer.setData("text/plain", "task");
    });
    card.addEventListener("dragend", () => { card.classList.remove("is-dragging"); dragged = null; document.querySelectorAll(".drop-target").forEach(x => x.classList.remove("drop-target")); });
  });
  document.querySelectorAll(".kanban-column").forEach(column => {
    column.addEventListener("dragover", event => { if (dragged) { event.preventDefault(); column.classList.add("drop-target"); } });
    column.addEventListener("dragleave", () => column.classList.remove("drop-target"));
    column.addEventListener("drop", async event => {
      event.preventDefault(); column.classList.remove("drop-target");
      const card = dragged; dragged = null;
      if (!card || pending || card.parentElement === column) return;
      pending = true;
      card.classList.remove("is-dragging");
      card.classList.add("is-pending");
      const token = card.querySelector("[name=csrf_token]").value;
      try {
        const response = await fetch(card.dataset.moveUrl, {method:"POST", headers:{Accept:"application/json"},
          body:new URLSearchParams({csrf_token:token,status:column.dataset.status})});
        if (!response.ok || !(response.headers.get("content-type") || "").includes("application/json")) throw new Error();
        const cards = [...document.querySelectorAll(".kanban-card")];
        const before = new Map(cards.map(item => [item, item.getBoundingClientRect()]));
        column.append(card); card.querySelector("select").value = column.dataset.status;
        if (!reduced.matches && typeof card.animate === "function") {
          for (const item of cards) {
            const old = before.get(item), now = item.getBoundingClientRect();
            const x = old.left - now.left, y = old.top - now.top;
            if (Math.abs(x) + Math.abs(y) > 1) {
              item.animate([{transform: `translate(${x}px, ${y}px)`}, {transform: "translate(0,0)"}],
                           {duration: 300, easing: "cubic-bezier(.2,.8,.2,1)"});
            }
          }
        }
        message.textContent = "Статус сохранён.";
      } catch (_) { message.textContent = "Не удалось переместить поручение. Обновите страницу."; }
      finally { pending = false; card.classList.remove("is-pending", "is-dragging"); }
    });
  });
})();
