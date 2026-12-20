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
    const submitted = input.value.trim();
    if (!submitted && !input.required) return true;
    try {
      const response = await fetch(kind === "photo" ? schoolEditor.dataset.photo : schoolEditor.dataset.video, {
        method: "POST", redirect: "error",
        headers: {"Content-Type": "application/json", "X-CSRFToken": token.value},
        body: JSON.stringify({organization_id: Number(schoolEditor.dataset.org), url: submitted})
      });
      const data = await response.json();
      if (input.value.trim() !== submitted || row.querySelector("[data-sw-kind]").value !== kind) return false;
      if (!response.ok) {
        status.textContent = data.error || "Ссылка не принята.";
        return false;
      }
      status.textContent = "Ссылка принята. Проверьте медиа в предпросмотре.";
      return true;
    } catch {
      if (input.value.trim() === submitted) status.textContent = "Не удалось проверить ссылку. Обновите страницу или повторите попытку.";
      return false;
    }
  }
  let uploading = 0;
  function setUploadState(change) {
    uploading += change;
    schoolEditor.querySelectorAll('[type="submit"][form="sw-form"]').forEach((button) => {
      button.disabled = uploading > 0;
    });
  }
  async function uploadRow(row, picker) {
    const file = picker.files[0];
    if (!file) return;
    const status = row.querySelector("[data-sw-media-status]");
    const selector = row.querySelector("[data-sw-kind]");
    const input = row.querySelector("[data-sw-media]");
    const video = /\.(mp4|webm)$/i.test(file.name) || /^video\//.test(file.type);
    const kind = video ? "video" : "photo";
    const limit = video ? 25 : 8;
    if (video && selector.type === "hidden") {
      status.textContent = "Для карточки участника выберите фотографию.";
      picker.value = "";
      return;
    }
    if (!file.size || file.size > limit * 1024 * 1024) {
      status.textContent = `Файл пустой или больше ${limit} МБ.`;
      picker.value = "";
      return;
    }
    setUploadState(1);
    picker.disabled = true;
    selector.disabled = true;
    input.readOnly = true;
    status.textContent = "Загружаю файл…";
    try {
      const data = new FormData();
      data.append("organization_id", schoolEditor.dataset.org);
      data.append("file", file);
      const res = await fetch(video ? schoolEditor.dataset.uploadVideo : schoolEditor.dataset.uploadPhoto, {
        method: "POST", redirect: "error", headers: {"X-CSRFToken": token.value}, body: data
      });
      if (res.status === 413) {
        status.textContent = "Файл больше допустимого размера.";
        return;
      }
      const json = await res.json();
      if (!res.ok) {
        status.textContent = json.error || "Не удалось загрузить файл.";
        return;
      }
      selector.value = json.kind;
      input.value = json.url;
      status.textContent = "Файл загружен. Сохраните черновик, чтобы прикрепить его к странице.";
    } catch {
      status.textContent = "Не удалось загрузить файл. Проверьте подключение и попробуйте ещё раз.";
    } finally {
      setUploadState(-1);
      selector.disabled = false;
      picker.disabled = false;
      picker.value = "";
      input.readOnly = false;
    }
  }
  schoolEditor.querySelectorAll("[data-sw-list]").forEach(sync);
  const panelForm = schoolEditor.querySelector("#sw-form");
  panelForm.addEventListener("submit", (event) => {
    if (uploading > 0) event.preventDefault();
  });
  panelForm.addEventListener("change", (event) => {
    if (event.target.matches("[data-sw-file]")) {
      uploadRow(event.target.closest("[data-sw-row]"), event.target);
      return;
    }
    if (event.target.matches("[data-sw-media], [data-sw-kind]")) {
      const row = event.target.closest("[data-sw-row]");
      if (row.querySelector("[data-sw-media]").value.trim()) resolveRow(row);
      else row.querySelector("[data-sw-media-status]").textContent = "";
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
    if (row?.querySelector("[data-sw-file]:disabled")) return;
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
