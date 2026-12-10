if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("./sw.js", { updateViaCache: "none" })
    .catch((error) => console.warn("离线缓存未启用", error));
}
