const initiativeShare = document.querySelector("[data-idea-share]");
if (initiativeShare && navigator.clipboard) {
  const button = initiativeShare.querySelector("[data-copy-idea-link]");
  const link = initiativeShare.querySelector("[data-public-idea-link]");
  const feedback = initiativeShare.querySelector("[data-idea-copy-status]");
  const menu = initiativeShare.querySelector("details");
  button.hidden = false;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(link.href);
      feedback.textContent = "Ссылка скопирована.";
    } catch {
      menu.open = true;
      link.focus();
      feedback.textContent = "Откройте форму и скопируйте адрес вручную.";
    }
  });
}

const decisionDialog = document.getElementById("initiative-decision-dialog");
if (decisionDialog && typeof decisionDialog.showModal === "function") {
  const decisionContent = document.querySelector("[data-decision-content]");
  const openDecision = document.querySelector("[data-open-decision]");
  decisionDialog.append(decisionContent);
  openDecision.hidden = false;
  openDecision.addEventListener("click", () => decisionDialog.showModal());
  decisionDialog.addEventListener("close", () => openDecision.focus());
}
