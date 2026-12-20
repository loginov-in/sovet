"use strict";
const schoolEditor = document.querySelector("[data-sw-editor]");
if (schoolEditor) {
  const panelForm = schoolEditor.querySelector("#sw-form");
  const tabs = [...panelForm.querySelectorAll("[data-sw-tab]")];
  const sections = [...panelForm.querySelectorAll("[data-sw-section]")];
  const tabsRegion = panelForm.querySelector("[data-sw-tabs]");
  const token = panelForm.querySelector("[name=csrf_token]");
  const storageKey = `sovet:school-editor:section:${schoolEditor.dataset.org}`;
  const markDirty = () => { schoolEditor.querySelector("[data-sw-dirty]").hidden = false; };

  function activate(key, focus = false) {
    const selected = tabs.find(tab => tab.dataset.swTab === key) || tabs[0];
    for (const tab of tabs) {
      tab.setAttribute("aria-selected", String(tab === selected));
      tab.tabIndex = tab === selected ? 0 : -1;
    }
    for (const section of sections) section.hidden = section.dataset.swSection !== selected.dataset.swTab;
    try { sessionStorage.setItem(storageKey, selected.dataset.swTab); } catch { /* Storage is optional. */ }
    if (focus) selected.focus();
  }
  if (tabs.length) {
    for (const section of sections) {
      section.setAttribute("role", "tabpanel");
      section.setAttribute("aria-labelledby", `sw-tab-${section.dataset.swSection}`);
      section.tabIndex = 0;
    }
    tabsRegion.hidden = false;
    let key;
    try { key = sessionStorage.getItem(storageKey); } catch { /* Storage is optional. */ }
    activate(key);
    tabsRegion.addEventListener("keydown", (event) => {
      const position = tabs.indexOf(event.target);
      if (position < 0) return;
      const targets = {
        ArrowLeft: (position - 1 + tabs.length) % tabs.length,
        ArrowRight: (position + 1) % tabs.length,
        Home: 0, End: tabs.length - 1
      };
      if (!Object.hasOwn(targets, event.key)) return;
      event.preventDefault();
      activate(tabs[targets[event.key]].dataset.swTab, true);
    });
  }

  const isUpload = (url) => /^\/website\/school\/[a-z0-9-]+\/media\/[a-f0-9]{32}\.(webp|mp4|webm)$/.test(url);
  function selectSource(row, mode) {
    row.querySelectorAll("[data-sw-source-mode]").forEach(button => {
      button.setAttribute("aria-pressed", String(button.dataset.swSourceMode === mode));
    });
    row.querySelectorAll("[data-sw-source-pane]").forEach(pane => { pane.hidden = pane.dataset.swSourcePane !== mode; });
  }
  function describeRow(row) {
    const buttonAction = row.querySelector("[data-sw-button-action]");
    if (buttonAction) {
      const join = buttonAction.value === "join";
      row.querySelector("[data-sw-button-link]").hidden = join;
      row.querySelector("[data-sw-button-join]").hidden = !join;
      row.querySelector("[name='buttons.url']").required = !join;
    }
    const section = row.dataset.section;
    const kind = row.querySelector("[data-sw-kind]")?.value;
    const url = row.querySelector("[data-sw-media]")?.value.trim() || "";
    const type = section === "media" ? (kind === "video" ? "Видео" : "Фото") : row.dataset.label;
    const field = row.querySelector('[name$=".label"], [name$=".title"], [name$=".name"], [name$=".alt"]');
    const title = field?.value.trim() || (url ? (isUpload(url) ? "Загруженный файл" : "По ссылке") : type);
    row.querySelector("[data-sw-card-chip]").textContent = type;
    row.querySelector("[data-sw-card-title]").textContent = title;
    const alt = row.querySelector("[data-sw-photo-description]");
    if (alt) alt.hidden = kind !== "photo";
    const attached = row.querySelector("[data-sw-file-attached]");
    if (attached) attached.hidden = !isUpload(url);
  }
  function setupRow(row) {
    if (row.querySelector("[data-sw-media]")) {
      const url = row.querySelector("[data-sw-media]").value.trim();
      row.querySelector("[data-sw-source-controls]").hidden = false;
      selectSource(row, url && !isUpload(url) ? "link" : "file");
    }
    describeRow(row);
  }
  const sync = (list) => {
    const rows = [...list.querySelector("[data-sw-rows]").children];
    const full = rows.length >= Number(list.dataset.limit);
    list.querySelector("[data-sw-add]").disabled = full;
    list.querySelector("[data-sw-limit]").hidden = !full;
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
    const limitBytes = Number(video ? schoolEditor.dataset.uploadVideoLimit : schoolEditor.dataset.uploadPhotoLimit);
    if (video && selector.type === "hidden") {
      status.textContent = "Для карточки участника выберите фотографию.";
      picker.value = "";
      return;
    }
    if (!file.size || file.size > limitBytes) {
      status.textContent = `Файл пустой или больше ${limitBytes / (1024 * 1024)} МБ.`;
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
      describeRow(row);
      markDirty();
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
  schoolEditor.querySelectorAll("[data-sw-row]").forEach(setupRow);
  schoolEditor.querySelectorAll("[data-sw-list]").forEach(sync);
  panelForm.addEventListener("submit", (event) => {
    if (uploading > 0) event.preventDefault();
  });
  panelForm.addEventListener("input", (event) => {
    if (event.target.matches("[data-sw-file]")) return;
    markDirty();
    const row = event.target.closest("[data-sw-row]");
    if (row) describeRow(row);
  });
  panelForm.addEventListener("change", (event) => {
    if (event.target.matches("[data-sw-file]")) {
      uploadRow(event.target.closest("[data-sw-row]"), event.target);
      return;
    }
    if (event.target.matches("[data-sw-media], [data-sw-kind]")) {
      const row = event.target.closest("[data-sw-row]");
      describeRow(row);
      if (row.querySelector("[data-sw-media]").value.trim()) resolveRow(row);
      else row.querySelector("[data-sw-media-status]").textContent = "";
    }
  });
  let validationTarget = false;
  panelForm.addEventListener("invalid", (event) => {
    if (validationTarget) return;
    validationTarget = true;
    setTimeout(() => { validationTarget = false; }, 0);
    const section = event.target.closest("[data-sw-section]");
    if (section) activate(section.dataset.swSection);
    const row = event.target.closest("[data-sw-row]");
    if (row) {
      row.open = true;
      if (event.target.matches("[data-sw-media]")) selectSource(row, "link");
    }
  }, true);
  schoolEditor.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    const list = button.closest("[data-sw-list]");
    const row = button.closest("[data-sw-row]");
    if (row?.querySelector("[data-sw-file]:disabled")) return;
    if (button.dataset.swTab) {
      activate(button.dataset.swTab);
    } else if (button.dataset.swSourceMode) {
      selectSource(row, button.dataset.swSourceMode);
    } else if (button.hasAttribute("data-sw-add")) {
      const rows = list.querySelector("[data-sw-rows]");
      if (rows.children.length >= Number(list.dataset.limit)) return;
      rows.append(list.querySelector("template").content.cloneNode(true));
      const card = rows.lastElementChild;
      setupRow(card);
      card.open = true;
      const first = [...card.querySelectorAll('input:not([type=hidden]), select')].find(input => !input.closest("[hidden]"));
      (first || card.querySelector("summary")).focus();
      markDirty();
    } else if (button.hasAttribute("data-sw-remove")) {
      row.remove();
      sync(list);
      markDirty();
      (list.querySelector("[data-sw-add]:not(:disabled)") || list.querySelector("[data-sw-remove]")).focus();
    } else if (button.hasAttribute("data-sw-up") && row.previousElementSibling) {
      row.before(row.previousElementSibling);
      row.querySelector("summary").focus();
      markDirty();
    } else if (button.hasAttribute("data-sw-down") && row.nextElementSibling) {
      row.after(row.nextElementSibling);
      row.querySelector("summary").focus();
      markDirty();
    } else if (button.hasAttribute("data-sw-check")) {
      await resolveRow(row);
    } else if (button.dataset.swWidth) {
      schoolEditor.querySelector(".sw-frame").classList.toggle("sw-frame-desktop", button.dataset.swWidth === "desktop");
      schoolEditor.querySelectorAll("[data-sw-width]").forEach(item => item.setAttribute("aria-pressed", String(item === button)));
    }
    if (list) sync(list);
  });
  // The frame still cannot run scripts or submit forms. Bind only these
  // inert preview controls from the trusted parent document.
  const previewFrame = schoolEditor.querySelector(".sw-frame");
  function bindPreviewSheets() {
    const doc = previewFrame.contentDocument;
    if (!doc || doc.documentElement.dataset.sheetPreviewBound) return;
    doc.documentElement.dataset.sheetPreviewBound = "true";
    doc.addEventListener("click", (event) => {
      const target = event.target.closest("[data-sheet-open], [data-sheet-close]");
      if (!target) return;
      if (target.hasAttribute("data-sheet-close")) target.closest("dialog")?.close();
      else doc.getElementById(target.dataset.sheetOpen)?.showModal();
    });
  }
  previewFrame.addEventListener("load", bindPreviewSheets);
  bindPreviewSheets();

}
