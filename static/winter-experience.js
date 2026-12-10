(() => {
  const dialog = document.getElementById("winter-dialog");
  let opener = null, loading = false, cleanup = null;
  function mount(root) {
    const scenes = [...root.querySelectorAll("[data-we-scene]")];
    let index = 0, pendingIndex = 0, transition = null, toastTimer = null, paused = false;
    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    const storageKey = 'sovet-winter-2027-eggs';
    const names = {vi:'Новая глава — GTA VI',brick:'Кирпичик — LEGO Batman',race:'Финишный флаг — Forza Horizon 6'};
    let found = new Set();
    try { const saved=JSON.parse(localStorage.getItem(storageKey)||'[]'); if(Array.isArray(saved)) found=new Set(saved.filter(k=>Object.hasOwn(names,k))); } catch (_) {}
    function syncCollection(){root.querySelectorAll('[data-we-collect]').forEach(card=>{const has=found.has(card.dataset.weCollect);card.querySelector('[data-we-status]').textContent=has?'Найдено':'Не найдено';card.querySelector('button').disabled=has;});root.querySelectorAll('.we-egg').forEach(b=>{b.dataset.found=String(found.has(b.dataset.weEgg));});root.querySelector('[data-we-progress]').textContent='Найдено: '+found.size+' из 3';}
    function collect(key){if(!Object.hasOwn(names,key))return;if(found.has(key))return;found.add(key);try{localStorage.setItem(storageKey,JSON.stringify([...found]));}catch(_){}syncCollection();const toast=root.querySelector('[data-we-toast]');toast.textContent=(found.size===3?'Коллекция собрана! · ':'Пасхалка найдена! · ')+names[key];toast.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>{toast.hidden=true;},3500);}
    syncCollection();
    const prev = root.querySelector("[data-we-prev]"), next = root.querySelector("[data-we-next]");
    function show(i, focus = true) {
      const target = Math.max(0, Math.min(scenes.length - 1, i));
      clearTimeout(transition);
      pendingIndex=target;
      scenes.forEach(s=>{s.classList.remove('we-leaving','we-entering');s.classList.toggle('we-back',target<index);});
      if(focus && target!==index && !paused && !reduced.matches){scenes[index].classList.add('we-leaving');transition=setTimeout(()=>render(target,focus),180);}else render(target,focus);
    }
    function render(target, focus){
      index=target;
      scenes.forEach((s,j) => { s.hidden = j !== index; });
      root.querySelectorAll(".we-dot").forEach((b,j) => b.setAttribute("aria-current",String(j===index)));
      scenes[index].classList.add('we-entering');
      prev.disabled = index === 0; next.disabled = index === scenes.length - 1;
      if(focus) { const heading=scenes[index].querySelector("h2, h1"); if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true});} (root.closest("dialog") || root).scrollTo(0,0); }
    }
    const click = event => {
      const egg=event.target.closest('[data-we-egg]');if(egg){collect(egg.dataset.weEgg);return;}
      const motion=event.target.closest('[data-we-motion]');if(motion){paused=!paused;root.classList.toggle('we-paused',paused);motion.setAttribute('aria-pressed',String(paused));motion.textContent=paused?'Продолжить анимации':'Пауза анимаций';return;}
      const go=event.target.closest("[data-we-go]");
      if(go) show(Number(go.dataset.weGo));
      if(event.target.closest("[data-we-prev]")) show(pendingIndex-1);
      if(event.target.closest("[data-we-next]")) show(pendingIndex+1);
      const gift=event.target.closest("[data-we-gift]");
      if(gift){const wish=root.querySelector("[data-we-wish]");wish.hidden=!wish.hidden;gift.setAttribute("aria-expanded",String(!wish.hidden));gift.textContent=wish.hidden?"✦ Открыть сюрприз":"✦ Сюрприз открыт";}
      if(event.target.closest("[data-we-close]") && dialog?.open){event.preventDefault();dialog.close();}
    };
    const key = e => { if(e.target.matches("input,textarea,select") || e.altKey || e.ctrlKey || e.metaKey) return; if(e.key==="ArrowRight"||e.key==="ArrowLeft"){e.preventDefault();show(pendingIndex+(e.key==="ArrowRight"?1:-1));} };
    root.addEventListener("click",click);root.addEventListener("keydown",key);
    const count=root.querySelector("[data-newyear-countdown]");
    function update(){const seconds=Math.max(0,Math.floor((Date.parse(count.dataset.target)-Date.now())/1000));[["days",Math.floor(seconds/86400)],["hours",Math.floor(seconds/3600)%24],["minutes",Math.floor(seconds/60)%60],["seconds",seconds%60]].forEach(([k,v])=>count.querySelector("[data-"+k+"]").textContent=String(v).padStart(2,"0"));if(!seconds)count.querySelector("[data-newyear-label]").textContent="С Новым 2027 годом!";}
    update(); const timer=setInterval(update,1000); show(0,false);
    return ()=>{clearInterval(timer);clearTimeout(transition);clearTimeout(toastTimer);root.removeEventListener("click",click);root.removeEventListener("keydown",key);};
  }
  const standalone=document.querySelector(".content > [data-winter-experience]");
  if(standalone) mount(standalone);
  if(!dialog || !dialog.showModal) return;
  document.addEventListener("click", async e=>{
    const a=e.target.closest("a[href]");if(!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button!==0) return;
    const url=new URL(a.href);if(url.origin!==location.origin || !/^\/workspace\/\d+\/newyear$/.test(url.pathname) || standalone || loading) return;
    e.preventDefault();loading=true;opener=a;
    try{url.searchParams.set("fragment","1");const response=await fetch(url,{headers:{"X-Requested-With":"SOVET"}});if(!response.ok||response.redirected)throw Error();const parsed=new DOMParser().parseFromString(await response.text(),"text/html");const root=parsed.querySelector("[data-winter-experience]");if(!root)throw Error();dialog.replaceChildren(document.importNode(root,true));cleanup=mount(dialog.firstElementChild);dialog.showModal();dialog.querySelector("[data-we-close]").focus();}
    catch(_){location.assign(a.href);}finally{loading=false;}
  });
  dialog.addEventListener("close",()=>{cleanup?.();cleanup=null;dialog.replaceChildren();opener?.focus();opener=null;});
})();
