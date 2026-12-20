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
