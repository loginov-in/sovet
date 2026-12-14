(() => {
  const root = document.documentElement;
  const picker = document.querySelector("[data-theme-picker]");
  const allowed = ["system", "light", "dark"];
  let timer;
  function syncTheme() {
    let saved;
    try { saved = localStorage.getItem("sovet-theme"); } catch (_) { return; }
    root.classList.remove("theme-transition");
    root.dataset.theme = allowed.includes(saved) ? saved : "system";
    if (picker) picker.value = root.dataset.theme;
  }
  if (picker) {
    picker.value = root.dataset.theme;
    picker.addEventListener("change", () => {
      if (!allowed.includes(picker.value)) return;
      clearTimeout(timer);
      root.classList.add("theme-transition");
      root.dataset.theme = picker.value;
      try { localStorage.setItem("sovet-theme", picker.value); } catch (_) {}
      timer = setTimeout(() => root.classList.remove("theme-transition"), 320);
    });
  }
  window.addEventListener("pageshow", event => { if (event.persisted) syncTheme(); });
  window.addEventListener("storage", event => {
    if (event.key === "sovet-theme" || event.key === null) syncTheme();
  });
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

/* Mobile board: one status at a time; all columns remain available without JS. */
(() => {
  const picker = document.getElementById("board-status");
  if (!picker) return;
  const wrapper = picker.closest(".board-status-picker");
  const board = document.querySelector(".kanban");
  const columns = [...board.querySelectorAll(".kanban-column")];
  const narrow = matchMedia("(max-width: 850px)");
  function render() {
    wrapper.hidden = !narrow.matches;
    board.classList.toggle("mobile-single-column", narrow.matches);
    for (const column of columns) {
      column.hidden = narrow.matches && column.dataset.status !== picker.value;
    }
  }
  picker.addEventListener("change", render);
  narrow.addEventListener("change", render);
  render();
})();

document.querySelectorAll("[data-event-invitation]").forEach(section => {
  const button = section.querySelector("[data-copy-invitation]");
  const invitation = section.querySelector("[data-invitation-text]");
  const status = section.querySelector("[data-copy-status]");
  button.hidden = false;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(invitation.textContent);
      status.textContent = "Приглашение скопировано.";
    } catch {
      const selection = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(invitation);
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = "Текст выделен. Скопируйте его вручную.";
    }
  });
});

(() => {
  const placeholder = document.querySelector("[data-events-loading]");
  if (!placeholder) return;

  const main = placeholder.parentElement;
  const destination = new URL(placeholder.dataset.eventsLoading, location.href);
  let showTimer;
  let resetTimer;

  function reset() {
    clearTimeout(showTimer);
    clearTimeout(resetTimer);
    placeholder.hidden = true;
    main.removeAttribute("data-loading-events");
  }

  window.addEventListener("pagehide", reset);
  window.addEventListener("pageshow", reset);

  document.addEventListener("click", event => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey ||
        event.ctrlKey || event.shiftKey || event.altKey) return;

    const link = event.target.closest("a[href]");
    if (!link || link.hasAttribute("download") ||
        (link.target && link.target !== "_self") ||
        link.href !== destination.href || link.href === location.href) return;

    reset();
    showTimer = setTimeout(() => {
      placeholder.hidden = false;
      main.setAttribute("data-loading-events", "");
    }, 180);
    resetTimer = setTimeout(reset, 15000);
  });
})();
