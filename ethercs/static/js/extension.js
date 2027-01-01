// Talks to the EtherCS extension: directly in Chrome, through the extension's page script in Firefox.
// Resolves with the extension's answer, or null if it is not there.
function askExtension(message) {
  const id = document.querySelector('meta[name="extension-id"]').content;

  return new Promise((resolve) => {
    if (window.chrome?.runtime?.sendMessage) {
      chrome.runtime.sendMessage(id, message, (response) => {
        resolve(chrome.runtime.lastError ? null : response ?? null);
      });
      return;
    }

    const requestId = crypto.randomUUID();
    const done = (response) => {
      window.removeEventListener("message", listen);
      resolve(response);
    };
    const listen = (event) => {
      if (event.source === window && event.data?.from === "ethercs-extension" && event.data.id === requestId) {
        done(event.data.response);
      }
    };
    window.addEventListener("message", listen);
    window.postMessage({ to: "ethercs-extension", id: requestId, message }, window.location.origin);
    setTimeout(() => done(null), 1500);
  });
}
