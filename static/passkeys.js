(() => {
  const decode = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "=")), c => c.charCodeAt(0));
  const encode = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  async function run(form) {
    const status = form.querySelector("[data-passkey-status]");
    const button = form.querySelector("button[type=submit], [data-passkey-login]");
    if (!window.isSecureContext || !window.PublicKeyCredential || !navigator.credentials) {
      status.textContent = "Ключи доступа недоступны в этом браузере или по этому адресу."; return;
    }
    const register = form.dataset.passkey === "register";
    const field = register ? form.elements.password : document.getElementById("login");
    if (!field.value.trim()) { field.reportValidity(); return; }
    const token = form.elements.csrf_token.value;
    async function post(url, data) {
      const result = await fetch(url, {method:"POST", headers:{"Content-Type":"application/json","X-CSRFToken":token}, body:JSON.stringify(data)});
      if (!result.ok) throw Error("request");
      return result.json();
    }
    button.disabled = true;
    try {
      status.textContent = "Подтвердите действие на устройстве.";
      const options = await post(form.dataset.options, register ? {password:field.value} : {login:field.value});
      options.challenge = decode(options.challenge);
      if (register) options.user.id = decode(options.user.id);
      for (const list of ["excludeCredentials","allowCredentials"]) {
        if (options[list]) options[list].forEach(c => c.id = decode(c.id));
      }
      const credential = register ? await navigator.credentials.create({publicKey:options}) : await navigator.credentials.get({publicKey:options});
      const response = credential.response;
      const body = {id:credential.id, rawId:encode(credential.rawId), type:credential.type,
        response:{clientDataJSON:encode(response.clientDataJSON)}, clientExtensionResults:credential.getClientExtensionResults()};
      if (register) body.response.attestationObject = encode(response.attestationObject);
      else {
        body.response.authenticatorData = encode(response.authenticatorData);
        body.response.signature = encode(response.signature);
        body.response.userHandle = response.userHandle ? encode(response.userHandle) : null;
      }
      const result = await post(form.dataset.verify, body);
      if (register) location.reload(); else location.assign(result.redirect);
    } catch (_) { status.textContent = "Не удалось выполнить действие. Проверьте пароль, адрес сайта или повторите попытку."; }
    finally { button.disabled = false; if (register) field.value = ""; }
  }
  document.querySelectorAll("form[data-passkey]").forEach(form => {
    form.addEventListener("submit", e => { e.preventDefault(); run(form); });
    const button = form.querySelector("[data-passkey-login]");
    if (button) button.addEventListener("click", () => run(form));
  });
})();
