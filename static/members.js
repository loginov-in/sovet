(() => {
  const search=document.getElementById("team-search"), role=document.getElementById("team-role");
  const rows=[...document.querySelectorAll("[data-team-member]")];
  function filter(){
    const query=search.value.trim().toLocaleLowerCase();
    let count=0;
    for(const row of rows){
      row.hidden=!(row.dataset.search.toLocaleLowerCase().includes(query)&&(!role.value||row.dataset.role===role.value));
      if(!row.hidden) count++;
    }
    document.getElementById("team-no-results").hidden=count!==0;
  }
  if(search&&role){search.addEventListener("input",filter);role.addEventListener("change",filter);}
  const copy=document.querySelector("[data-copy-invite]");
  if(copy)copy.addEventListener("click",async()=>{
    const code=document.querySelector(".invite-code"), status=document.querySelector("[data-copy-status]");
    try{await navigator.clipboard.writeText(code.textContent.trim());status.textContent="Код скопирован.";}
    catch(_){const selection=window.getSelection();const range=document.createRange();range.selectNodeContents(code);selection.removeAllRanges();selection.addRange(range);status.textContent="Код выделен. Скопируйте его вручную.";}
  });
})();
(() => {
  const code = document.getElementById("invite-code-form");
  const link = document.getElementById("invite-link-form");
  if (code && link) {
    for (const radio of document.querySelectorAll("[name=invite-mode]")) {
      radio.addEventListener("change", () => {
        if (!radio.checked) return;
        code.hidden = radio.value !== "code";
        link.hidden = radio.value !== "link";
      });
    }
  }
  const review = document.getElementById("enrollment-review");
  if (review) {
    const all = review.querySelector("[data-enrollment-all]");
    const boxes = [...review.querySelectorAll("[name=request_ids]")];
    const sync = () => {
      const count = boxes.filter(box => box.checked).length;
      all.checked = count === boxes.length;
      all.indeterminate = count > 0 && !all.checked;
      review.querySelectorAll("button[type=submit]").forEach(button => button.disabled = count === 0);
    };
    all.addEventListener("change", () => { boxes.forEach(box => box.checked = all.checked); sync(); });
    boxes.forEach(box => box.addEventListener("change", sync));
    sync();
  }
})();
