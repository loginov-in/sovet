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
