(() => {
  for (const dialog of document.querySelectorAll("[data-position-dialog]")) {
    const form = dialog.querySelector("[data-position-form]");
    const search = dialog.querySelector("[data-position-search]");
    const rows = [...dialog.querySelectorAll("[data-position-person]")];
    const count = dialog.querySelector("[data-position-count]");
    const empty = dialog.querySelector("[data-position-empty]");
    const unsaved = dialog.querySelector("[data-position-unsaved]");
    const confirmPanel = dialog.querySelector("[data-position-confirm]");
    const snapshot = () => JSON.stringify([form.elements.name.value, ...rows.filter(row => row.querySelector("input").checked).map(row => row.querySelector("input").value)]);
    const initial = snapshot();
    const dirty = () => snapshot() !== initial;
    function refresh() {
      const query = search.value.trim().toLocaleLowerCase();
      let visible = 0, selected = 0;
      for (const row of rows) {
        row.hidden = !row.dataset.search.toLocaleLowerCase().includes(query);
        if (!row.hidden) visible++;
        if (row.querySelector("input").checked) selected++;
      }
      count.textContent = selected + " назначено";
      empty.hidden = visible !== 0;
      unsaved.hidden = !dirty();
    }
    function close() {
      if (!dirty() || window.confirm("Закрыть без сохранения изменений?")) dialog.close();
    }
    form.addEventListener("input", refresh);
    form.addEventListener("change", refresh);
    search.addEventListener("input", refresh);
    dialog.querySelectorAll("[data-position-close]").forEach(button => button.addEventListener("click", close));
    dialog.addEventListener("cancel", event => { event.preventDefault(); close(); });
    dialog.addEventListener("close", () => { form.reset(); search.value = ""; confirmPanel.hidden = true; refresh(); });
    dialog.querySelector("[data-position-delete]").addEventListener("click", () => { confirmPanel.hidden = false; confirmPanel.querySelector("button").focus(); });
    dialog.querySelector("[data-position-cancel-delete]").addEventListener("click", () => { confirmPanel.hidden = true; dialog.querySelector("[data-position-delete]").focus(); });
    refresh();
  }
})();
