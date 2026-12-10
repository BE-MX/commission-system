if (window.parent !== window) {
  // An iframe can fire load for an error document. Only signal after the calculator has initialized.
  if (document.referrer) {
    const parentOrigin = new URL(document.referrer).origin;
    window.addEventListener("load", () => {
      if (document.getElementById("price").textContent.trim()) {
        window.parent.postMessage("shipping-calculator:ready", parentOrigin);
      }
    }, { once: true });
  }
} else if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("./sw.js", { updateViaCache: "none" })
    .catch((error) => console.warn("离线缓存未启用", error));
}
