async function save(setting, value) {
  const result = await EtherCS.post("/api/me/save-settings", { setting, value });
  EtherCS.toast(result.ok ? "Saved." : result.message, result.ok ? "good" : "bad");
  return result.ok;
}

document.querySelectorAll(".setting-form").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    const input = form.querySelector("input");
    EtherCS.busy(button, true);
    const ok = await save(form.dataset.setting, input.value);
    EtherCS.busy(button, false);
    if (ok && input.type === "password") location.reload();
  });
});
