/* 底部价格条只读取页面结果。 */
(() => {
  const bar = document.getElementById("quote-bar");
  const receipt = document.querySelector(".receipt");
  const price = document.getElementById("price");
  const label = document.getElementById("price-label");
  const destination = document.getElementById("destination");
  const barPrice = document.getElementById("quote-bar-price");
  const barLabel = document.getElementById("quote-bar-label");

  function syncPrice() {
    const hasQuote = Boolean(price.querySelector(".usd"));
    barPrice.textContent = hasQuote ? price.firstChild.textContent : "—";
    barLabel.textContent = hasQuote ? label.textContent : "选择目的地后显示运费";
  }

  let receiptVisible = false;
  function positionBar() {
    const active = document.activeElement;
    const editing = active === destination
      ? destination.getAttribute("aria-expanded") === "true"
      : active?.matches("input[type=text], input[type=number]");
    bar.toggleAttribute("data-away", receiptVisible || editing);
  }

  new MutationObserver(syncPrice).observe(price, { childList: true, subtree: true, characterData: true });
  new MutationObserver(positionBar).observe(destination, { attributes: true, attributeFilter: ["aria-expanded"] });
  new IntersectionObserver(([entry]) => {
    receiptVisible = entry.isIntersecting;
    positionBar();
  }).observe(receipt);
  document.addEventListener("focusin", positionBar);
  document.addEventListener("focusout", () => queueMicrotask(positionBar));
  bar.addEventListener("click", () => {
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
    receipt.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
  });
  bar.hidden = false;
  syncPrice();
  positionBar();
})();
