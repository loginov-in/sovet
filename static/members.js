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
