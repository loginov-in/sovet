"use strict";
const filters = document.querySelector("[data-school-filters]");
const posts = [...document.querySelectorAll("[data-school-news] article[data-category]")];
if (filters && posts.length) {
  filters.hidden = false;
  filters.addEventListener("click", (event) => {
    const selected = event.target.closest("button[data-school-filter]");
    if (!selected) return;
    for (const button of filters.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(button === selected));
    }
    const category = selected.dataset.schoolFilter;
    for (const post of posts) post.hidden = category !== "all" && post.dataset.category !== category;
    document.querySelector("[data-school-empty]").hidden = posts.some(post => !post.hidden);
  });
}

const team = document.querySelector("[data-school-team]");
const teamTrack = team?.querySelector("[data-school-team-track]");
const teamControls = team?.querySelector("[data-school-team-controls]");
if (teamTrack && teamControls) {
  const cards = [...teamTrack.querySelectorAll("[data-school-member]")];
  const prev = teamControls.querySelector("[data-school-team-prev]");
  const next = teamControls.querySelector("[data-school-team-next]");
  const position = teamControls.querySelector("[data-school-team-position]");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const maxScroll = () => Math.max(0, teamTrack.scrollWidth - teamTrack.clientWidth);
  const epsilon = 3;
  let refreshFrame = 0;

  function refresh() {
    const max = maxScroll();
    const overflow = max > epsilon;
    teamControls.hidden = !overflow;
    teamTrack.toggleAttribute("data-controlled", overflow);
    if (!overflow) return;
    prev.setAttribute("aria-disabled", String(teamTrack.scrollLeft <= epsilon));
    next.setAttribute("aria-disabled", String(teamTrack.scrollLeft >= max - epsilon));
    const bounds = teamTrack.getBoundingClientRect();
    const cardBounds = cards.map(card => card.getBoundingClientRect());
    const fullyVisible = cardBounds.flatMap((card, i) =>
      card.left >= bounds.left - epsilon && card.right <= bounds.right + epsilon ? [i + 1] : []);
    let label;
    if (fullyVisible.length > 1) {
      label = `${fullyVisible[0]}–${fullyVisible.at(-1)} из ${cards.length}`;
    } else {
      const widths = cardBounds.map(card => Math.min(card.right, bounds.right) - Math.max(card.left, bounds.left));
      const best = widths.indexOf(Math.max(...widths));
      label = `${best + 1} из ${cards.length}`;
    }
    if (position.textContent !== label) position.textContent = label;
  }

  function step(direction) {
    const current = teamTrack.scrollLeft;
    const max = maxScroll();
    const start = teamTrack.getBoundingClientRect().left;
    const offsets = cards.map(card => Math.max(0, Math.min(max, card.getBoundingClientRect().left - start + current)));
    const target = direction > 0 ? offsets.find(offset => offset > current + epsilon)
                                 : offsets.findLast(offset => offset < current - epsilon);
    teamTrack.scrollTo({left: target ?? (direction > 0 ? max : 0), behavior: reducedMotion.matches ? "instant" : "smooth"});
  }

  prev.addEventListener("click", () => {
    if (prev.getAttribute("aria-disabled") !== "true") step(-1);
  });
  next.addEventListener("click", () => {
    if (next.getAttribute("aria-disabled") !== "true") step(1);
  });
  teamTrack.addEventListener("scroll", () => {
    if (refreshFrame) return;
    refreshFrame = requestAnimationFrame(() => { refreshFrame = 0; refresh(); });
  }, {passive: true});
  teamTrack.addEventListener("keydown", (event) => {
    if (event.target !== teamTrack || teamControls.hidden || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") step(event.key === "ArrowRight" ? 1 : -1);
    else if (event.key === "Home" || event.key === "End")
      teamTrack.scrollTo({left: event.key === "End" ? maxScroll() : 0, behavior: reducedMotion.matches ? "instant" : "smooth"});
    else return;
    event.preventDefault();
  });
  new ResizeObserver(refresh).observe(teamTrack);
  refresh();
}

const closeSheet = (dialog) => dialog?.close();
document.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-sheet-open], [data-sheet-close]");
  if (!trigger) return;
  if (trigger.hasAttribute("data-sheet-close")) {
    closeSheet(trigger.closest("dialog"));
    return;
  }
  const dialog = document.getElementById(trigger.dataset.sheetOpen);
  if (!dialog?.showModal) return;
  event.preventDefault();
  if (!dialog.open) dialog.showModal();
});

document.querySelectorAll("[data-school-ajax]").forEach((form) => {
  const isIdea = form.dataset.schoolAjax === "idea";
  const sheet = isIdea ? document.getElementById("idea-sheet") : form.closest("dialog");
  const button = form.querySelector("button[type=submit]");
  const error = form.querySelector("[data-sheet-error]");
  if (!sheet?.showModal) return; // Keep the standard HTML form for older browsers.
  let sending = false;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (sending) return;
    sending = true;
    error.hidden = true;
    form.setAttribute("aria-busy", "true");
    button.setAttribute("aria-disabled", "true");
    const label = button.textContent;
    button.textContent = "Отправляем…";
    try {
      const response = await fetch(form.action, {
        method: "POST", credentials: "same-origin", headers: {Accept: "application/json"},
        body: new URLSearchParams(new FormData(form)), redirect: "error",
      });
      const payload = response.headers.get("Content-Type")?.includes("application/json")
        ? await response.json() : null;
      if (!response.ok || payload?.ok !== true) {
        const message = response.status === 404
          ? "Приём закрыт или форма изменилась. Обнови страницу."
          : payload?.message || payload?.error || "Не удалось отправить. Попробуй ещё раз.";
        throw new Error(message);
      }
      form.reset();
      if (isIdea) {
        sheet.showModal();
      } else {
        sheet.querySelector("[data-sheet-inputs]").hidden = true;
        const result = sheet.querySelector("[data-sheet-result]");
        result.hidden = false;
        sheet.setAttribute("aria-labelledby", result.querySelector("h2").id);
      }
      sheet.querySelector("[data-sheet-result] h2").focus();
    } catch (err) {
      error.textContent = err instanceof TypeError ? "Нет связи с сервером. Попробуй ещё раз." : err.message;
      error.hidden = false;
    } finally {
      form.removeAttribute("aria-busy");
      button.removeAttribute("aria-disabled");
      button.textContent = label;
      sending = false;
    }
  });
  if (!isIdea) {
    // Keep focus and validation messages in the modal until its request completes.
    sheet.addEventListener("cancel", (event) => { if (sending) event.preventDefault(); });
    sheet.addEventListener("click", (event) => {
      if (sending && event.target.closest("[data-sheet-close]")) event.stopPropagation();
    });
  }
});
