(() => {
  const role = document.getElementById("enroll-position");
  const unit = document.getElementById("enroll-unit");
  if (!role || !unit) return;

  // Without JS, the original grouped select remains a working form field.
  const groups = [...role.querySelectorAll("optgroup")].map(group => ({
    name: group.label,
    roles: [...group.querySelectorAll("option")].map(option => ({
      value: option.value, label: option.dataset.title,
    })),
  }));
  const previousRole = role.value;
  const previousGroup = previousRole
    ? groups.findIndex(group => group.roles.some(option => option.value === previousRole)) : -1;
  const placeholder = text => new Option(text, "");
  unit.replaceChildren(placeholder("Выбери министерство"),
    ...groups.map((group, index) => new Option(group.name, String(index))));
  unit.value = previousGroup >= 0 ? String(previousGroup) : "";
  unit.required = true;
  unit.disabled = false;
  document.getElementById("enroll-unit-field").hidden = false;
  document.getElementById("enroll-position-label").textContent = "Должность";

  function renderRoles(selected = "") {
    const group = unit.value === "" ? null : groups[Number(unit.value)];
    role.disabled = !group;
    role.replaceChildren(placeholder(group ? "Выбери должность" : "Сначала выбери министерство"));
    if (group) {
      for (const option of group.roles) role.add(new Option(option.label, option.value));
      if (group.roles.some(option => option.value === selected)) role.value = selected;
    }
  }

  unit.addEventListener("change", () => renderRoles());
  renderRoles(previousRole);
})();
