"use strict";
const schoolEditor = document.querySelector("[data-sw-editor]");
if (schoolEditor) {
  const token = schoolEditor.querySelector("#sw-form [name=csrf_token]");
  const sync = (list) => {
    const rows = [...list.querySelector("[data-sw-rows]").children];
    list.querySelector("[data-sw-add]").disabled = rows.length >= Number(list.dataset.limit);
    rows.forEach((row, i) => {
      row.querySelector("[data-sw-up]").disabled = i === 0;
      row.querySelector("[data-sw-down]").disabled = i === rows.length - 1;
    });
  };
  async function resolveRow(row) {
    const input = row.querySelector("[data-sw-media]");
    const kind = row.querySelector("[data-sw-kind]").value;
    const status = row.querySelector("[data-sw-media-status]");
    if (!input.value.trim() && !input.required) return true;
    try {
      const response = await fetch(kind === "photo" ? schoolEditor.dataset.photo : schoolEditor.dataset.video, {
        method: "POST", redirect: "error",
        headers: {"Content-Type": "application/json", "X-CSRFToken": token.value},
        body: JSON.stringify({organization_id: Number(schoolEditor.dataset.org), url: input.value.trim()})
      });
      const data = await response.json();
      if (!response.ok) {
        status.textContent = data.error || "Ссылка не принята.";
        return false;
      }
      input.value = data.url;
      status.textContent = "Ссылка принята. Проверьте медиа в предпросмотре.";
      return true;
    } catch {
      status.textContent = "Не удалось проверить ссылку. Обновите страницу или повторите попытку.";
      return false;
    }
  }
  schoolEditor.querySelectorAll("[data-sw-list]").forEach(sync);
  let handoff = false;
  const panelForm = schoolEditor.querySelector("#sw-form");
  let saving = false;
  panelForm.addEventListener("submit", async (event) => {
    if (handoff || event.submitter?.hasAttribute("data-sw-preview")) return;
    event.preventDefault();
    if (saving) return;
    saving = true;
    const submitter = event.submitter;
    try {
      for (const row of panelForm.querySelectorAll("[data-sw-row]")) {
        if (row.querySelector("[data-sw-media]") && !await resolveRow(row)) {
          row.closest("details").open = true;
          row.querySelector("[data-sw-media]").focus();
          return;
        }
      }
      handoff = true;
      panelForm.requestSubmit(submitter || undefined);
    } finally {
      handoff = false;
      saving = false;
    }
  });
  panelForm.addEventListener("invalid", (event) => {
    const details = event.target.closest("details");
    if (details) details.open = true;
  }, true);
  schoolEditor.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    const list = button.closest("[data-sw-list]");
    const row = button.closest("[data-sw-row]");
    if (button.hasAttribute("data-sw-add")) {
      const rows = list.querySelector("[data-sw-rows]");
      if (rows.children.length >= Number(list.dataset.limit)) return;
      rows.append(list.querySelector("template").content.cloneNode(true));
      rows.lastElementChild.querySelector("input:not([type=hidden]), select").focus();
    } else if (button.hasAttribute("data-sw-remove")) {
      row.remove();
      sync(list);
      (list.querySelector("[data-sw-add]:not(:disabled)") || list.querySelector("[data-sw-remove]")).focus();
    } else if (button.hasAttribute("data-sw-up") && row.previousElementSibling) {
      row.before(row.previousElementSibling);
    } else if (button.hasAttribute("data-sw-down") && row.nextElementSibling) {
      row.after(row.nextElementSibling);
    } else if (button.hasAttribute("data-sw-check")) {
      await resolveRow(row);
    } else if (button.dataset.swWidth) {
      schoolEditor.querySelector(".sw-frame").classList.toggle("sw-frame-desktop", button.dataset.swWidth === "desktop");
      schoolEditor.querySelectorAll("[data-sw-width]").forEach(item => item.setAttribute("aria-pressed", String(item === button)));
    }
    if (list) sync(list);
  });
}
