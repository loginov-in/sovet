(() => {
  const block = document.querySelector("[data-newyear-countdown]");
  if (!block) return;
  const target = Date.parse(block.dataset.target);
  function update(){
    const remaining = Math.max(0, Math.floor((target-Date.now())/1000));
    const values = [Math.floor(remaining/86400),Math.floor(remaining/3600)%24,Math.floor(remaining/60)%60,remaining%60];
    ["days","hours","minutes","seconds"].forEach((key,i)=>{block.querySelector("[data-"+key+"]").textContent=String(values[i]).padStart(2,"0");});
    if (remaining===0) document.querySelector("[data-newyear-label]").textContent="С Новым 2027 годом!";
  }
  update();const timer=setInterval(update,1000);
  window.addEventListener("pagehide",event=>{if(!event.persisted)clearInterval(timer);});
})();