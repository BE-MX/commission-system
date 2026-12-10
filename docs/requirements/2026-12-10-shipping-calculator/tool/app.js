"use strict";

const carrierNames = { fedex: "FedEx", dhl: "DHL" };
const serviceNames = { IP: "FedEx International Priority", FICP: "FedEx International Connect Plus", DHL: "DHL Express Worldwide" };
const extraNames = {
  residential: "住宅派送",
  signature: "成年人签收",
};
function billedWeight(weight) {
  return Number.isFinite(weight) && weight > 0 && weight <= 99999 ? Math.ceil(weight * 2) / 2 : null;
}

function matchRate(service, zone, weight) {
  const light = service?.packageCents[zone];
  const billed = billedWeight(weight);
  if (!light || billed == null) return null;
  const halfKilos = billed * 2;
  if (halfKilos <= light.length) {
    return { cents: light[halfKilos - 1], billed, heavy: false };
  }
  const [, rates] = service.bands.findLast(([start]) => billed >= start);
  const scale = service.bandScale ?? 10000;
  return { cents: Math.round(rates[zone] * billed / scale), billed, heavy: true };
}

function estimate({ carrier, country, weight, selected, postal }, data) {
  const [, productCode, zone] = country;
  const config = data.carriers[carrier];
  const rate = matchRate(config.services[productCode], zone, weight);
  const remoteActive = !["empty", "clear", "outside"].includes(postal.state);
  const remoteCharge = remoteQuoteCents(carrier, postal, billedWeight(weight));
  const extras = Object.keys(extraNames).filter((key)=>Object.hasOwn(config.extras,key)).map((key) => ({
    key,
    label: extraNames[key],
    active: selected[key],
    cents: selected[key] ? config.extras[key] : 0,
  }));
  extras.push({label:"偏远派送费",active:remoteActive,cents:remoteCharge});

  let message;
  if (!country[0]) message = "请选择目的地。";
  else if (!productCode) message = "该承运商的费率表未覆盖此目的地。";
  else if (!zone) message = "该目的地的出口需求附加费待确认。";
  else if (!rate) message = "请输入大于 0 且不超过 99,999 kg 的重量。";

  const subtotal = rate ? extras.reduce((sum, entry) => sum + (entry.cents ?? 0), rate.cents) : null;
  const pending = extras.some((entry) => entry.active && entry.cents === null);
  if (rate && pending) message = "偏远派送费待确认。";
  return { productCode, zone, rate, extras, subtotal, pending, message, remoteCharge };
}

if (typeof document !== "undefined") {
  const get = (id) => document.getElementById(id);
  const form = get("shipment");
  const countryInput = get("destination");
  const weightInput = get("weight");
  const postcode = get("postcode");
  const postalCity = get("postal-city");
  const extraFields = form.querySelector(".extras");
  const countriesByCarrier = {
    fedex: shippingRates.destinations,
    dhl: shippingRates.carriers.dhl.destinations,
  };
  for (const countries of Object.values(countriesByCarrier)) {
    countries.sort(([a], [b]) => a.localeCompare(b, "zh-CN"));
  }
  let activeCarrier = form.elements.carrier.value;
  const currentCountries = () => countriesByCarrier[activeCarrier];
  const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
  const format = (cents) => dollars.format(cents / 100);
  const weightLabel = (weight) => weight.toFixed(1);

  const countryMenu = get("country-menu");
  const countryOptions = get("country-options");
  const countryStatus = get("country-status");
  const noDestination = ["", null, null];
  let country = noDestination;
  let matches = [];
  let activeOption = -1;
  countryInput.value = country[0];

  function showCountries(query) {
    const search = query.trim();
    const matching = currentCountries().filter(([name]) => name.includes(search));
    matches = [...matching.filter(([name]) => name.startsWith(search)), ...matching.filter(([name]) => !name.startsWith(search))];
    countryOptions.replaceChildren(...matches.map(([name, , zone], index) => {
      const option = document.createElement("li");
      option.id = `country-option-${index}`;
      option.dataset.index = index;
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", "false");
      const title = document.createElement("span");
      title.textContent = name;
      option.append(title);
      if (!zone && form.elements.carrier.value === "fedex") {
        const status = document.createElement("small");
        status.textContent = "待补价";
        option.append(status);
      }
      return option;
    }));
    activeOption = -1;
    countryInput.removeAttribute("aria-activedescendant");
    countryStatus.textContent = matches.length ? "" : "没有匹配的国家或地区";
    countryStatus.hidden = matches.length > 0;
    countryMenu.hidden = false;
    countryInput.setAttribute("aria-expanded", "true");
    countryOptions.scrollTop = 0;
  }

  function closeCountries() {
    countryMenu.hidden = true;
    countryInput.setAttribute("aria-expanded", "false");
    countryInput.removeAttribute("aria-activedescendant");
  }

  function chooseCountry(destination) {
    if (country[0] !== destination[0]) {
      postcode.value = "";
      postalCity.value = "";
    }
    country = destination;
    countryInput.value = country[0];
    closeCountries();
    update();
  }

  function startSearch() {
    if (!countryMenu.hidden) return;
    countryInput.select();
    showCountries("");
  }

  function breakdown(rows) {
    get("breakdown").replaceChildren(...rows.map(([name, value]) => {
      const row = document.createElement("div");
      const dt = document.createElement("dt");
      const dd = document.createElement("dd");
      dt.textContent = name;
      dd.textContent = value;
      row.append(dt, dd);
      return row;
    }));
  }

  function showPostalStatus(carrier, postal, remoteCharge) {
    get("postal-box").hidden = postal.state === "outside";
    get("postal-city-field").hidden = !postal.checkCity;
    postcode.setAttribute("aria-invalid", String(postal.state === "invalid"));
    const source = get("postal-source");
    source.hidden = postal.state === "empty" || postal.state === "outside";
    source.href = carrier === "fedex"
      ? "https://www.fedex.com/zh-cn/customer-support/faq/invoices-and-payments/fuel-and-other-surcharges/out-of-delivery-pick-up-area-surcharge.html"
      : "https://mydhlplus.dhl.com/cn/zh/ship/surcharges.html";
    const status = get("postal-result");
    status.dataset.state = postal.state;
    const messages = {
      empty: "留空时按无偏远费估算。",
      invalid: "请输入该目的地的完整、有效邮编。",
      unlisted: "承运商清单无该目的地记录，请以官方地址报价确认。",
      ambiguous: "清单匹配到多个派送档位，请以承运商报价确认。",
      "city-check": "邮编未命中。该目的地也有按城镇列出的偏远地址，请补充城镇。",
      "postal-check": "城镇未命中。该目的地也有按邮编列出的偏远地址，请补充邮编。",
      clear: "偏远派送清单未命中。",
    };
    const tierLabel = postal.tier ? `（${postal.tier} 档）` : "";
    status.textContent = postal.state === "remote"
      ? `偏远派送${tierLabel}，${remoteCharge == null ? "请填写计费重量。" : "加收 " + format(remoteCharge) + "。"}`
      : messages[postal.state] || "";
  }

  function update() {
    const carrier = form.elements.carrier.value;
    if (carrier !== activeCarrier) {
      activeCarrier = carrier;
      country = currentCountries().find(([name]) => name === country[0]) || [country[0], null, null];
      closeCountries();
    }
    const selected = Object.fromEntries(Object.keys(extraNames).map((name) => [name, form.elements[name].checked]));
    const weight = weightInput.valueAsNumber;
    const postal = remoteStatus({carrier,country:country[0],postcode:postcode.value,city:postalCity.value});
    const quote = estimate({ carrier, country, weight, selected, postal }, shippingRates);
    const { productCode, zone, rate, extras, subtotal, pending, message } = quote;

    get("destination-hint").textContent = carrier === "fedex" && country[0] === "波多黎各"
      ? "此价格对应源表所列 8 个站点。" : "";
    get("weight-hint").textContent = rate?.heavy
      ? (carrier === "dhl" ? "每 0.5 kg 向上计费。此重量按公斤单价计算。" : "每 0.5 kg 向上计费。重货费率适用于广东、福建以外起运。")
      : "每 0.5 kg 向上计费。";
    weightInput.setAttribute("aria-invalid", String(weightInput.validity.badInput || (weightInput.value !== "" && billedWeight(weight) == null)));

    const configuredExtras = shippingRates.carriers[carrier].extras;
    extraFields.hidden = carrier === "dhl";
    for (const key of Object.keys(extraNames)) {
      const control = form.elements[key];
      control.disabled = !Object.hasOwn(configuredExtras, key);
      control.closest("label").hidden = control.disabled;
      const standard = configuredExtras[key];
      get(key + "-rate").textContent = standard == null ? "" : "+ " + format(standard);
    }
    showPostalStatus(carrier,postal,quote.remoteCharge);

    const serviceTitle = productCode ? serviceNames[productCode] : carrierNames[carrier];
    const [zoneCode, surchargeGroup] = (zone || "").split(" ");
    const displayZone = surchargeGroup ? `${zoneCode} 区（${surchargeGroup}）` : zoneCode ? `${zoneCode} 区` : null;
    get("service").textContent = [serviceTitle, productCode ? displayZone : null].filter(Boolean).join(" · ");
    get("price-label").textContent = rate && pending ? "已知费用小计" : "预估总价";
    const price = get("price");
    price.textContent = subtotal == null ? "—" : format(subtotal);
    if (subtotal != null) {
      const unit = document.createElement("span");
      unit.className = "usd";
      unit.textContent = "USD";
      price.append(unit);
    }
    get("quote-context").textContent = country[0] ? (rate
      ? country[0] + " · 按 " + weightLabel(rate.billed) + " kg 计费"
      : country[0] + " · " + (billedWeight(weight) == null ? "重量待填" : weightLabel(billedWeight(weight)) + " kg")) : "";

    breakdown([
      ["运费（含燃油及需求附加费）", rate ? format(rate.cents) : "待匹配"],
      ...extras.map(({ label, active, cents }) => [label, active ? cents === null ? "待确认" : format(cents) : label === "偏远派送费" ? "$0.00" : "未选"]),
    ]);
    get("notice").textContent = message || "";
    get("notice").hidden = !message;
  }

  countryInput.addEventListener("focus", startSearch);
  countryInput.addEventListener("click", startSearch);
  countryInput.addEventListener("input", () => showCountries(countryInput.value));
  countryInput.addEventListener("blur", () => {
    const query = countryInput.value.trim();
    const exact = currentCountries().find(([name]) => name === query);
    chooseCountry(query ? exact || country : noDestination);
  });
  countryOptions.addEventListener("mousedown", (event) => {
    if (event.target.closest("[role=option]")) event.preventDefault();
  });
  countryOptions.addEventListener("click", (event) => {
    const option = event.target.closest("[role=option]");
    if (option) chooseCountry(matches[Number(option.dataset.index)]);
  });
  countryInput.addEventListener("keydown", (event) => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === "Escape" && !countryMenu.hidden) {
      event.preventDefault();
      chooseCountry(country);
    } else if (event.key === "Enter" && !countryMenu.hidden) {
      event.preventDefault();
      const exact = matches.find(([name]) => name === countryInput.value.trim());
      const destination = matches[activeOption] || exact || (matches.length === 1 ? matches[0] : null);
      if (destination) chooseCountry(destination);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (countryMenu.hidden) startSearch();
      if (!matches.length) return;
      countryOptions.children[activeOption]?.setAttribute("aria-selected", "false");
      const direction = event.key === "ArrowDown" ? 1 : -1;
      activeOption = activeOption < 0 && direction < 0 ? matches.length - 1 : (activeOption + direction + matches.length) % matches.length;
      const option = countryOptions.children[activeOption];
      option.setAttribute("aria-selected", "true");
      countryInput.setAttribute("aria-activedescendant", option.id);
      option.scrollIntoView({block: "nearest"});
    }
  });
  weightInput.addEventListener("blur", () => {
    const weight = billedWeight(weightInput.valueAsNumber);
    if (weight != null) weightInput.value = weightLabel(weight);
  });
  form.addEventListener("submit", (event) => event.preventDefault());
  form.addEventListener("input", (event) => {
    if (event.target !== countryInput) update();
  });
  update();
}
