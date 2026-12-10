"use strict";

const fedexRemoteRates = { A: [23, 0], B: [193, 4], C: [251, 5.3] };
const dhl2027Start = Date.parse("2027-01-01T00:00:00+08:00");
const ukCodes = ["GB", "GG", "JE", "IM"];

function lookupPostalCode(country, postcode) {
  const normalized = postcode.toUpperCase().replace(/[\s-]/g, "");
  if (country === "US") return /^\d{5}(\d{4})?$/.test(normalized) ? normalized.slice(0, 5) : null;
  if (country === "CA") return /^[A-Z]\d[A-Z]\d[A-Z]\d$/.test(normalized) ? normalized : null;
  if (ukCodes.includes(country)) {
    return /^(?:GIR0AA|[A-Z]{1,2}\d[\dA-Z]?\d[A-Z]{2})$/.test(normalized) ? normalized : null;
  }
  if (country === "BR") return /^\d{5}(\d{3})?$/.test(normalized) ? normalized.slice(0, 5) : null;
  if (country === "NL") return /^\d{4}([A-Z]{2})?$/.test(normalized) ? normalized.slice(0, 4) : null;
  if (country === "AR" && /^[A-Z]\d{4}[A-Z]{3}$/.test(normalized)) return normalized.slice(1, 5);
  if (["AU", "NZ", "ZA"].includes(country)) return /^\d{4}$/.test(normalized) ? normalized : null;
  if (["FR", "DE", "ES", "IT", "MX", "PR"].includes(country)) return /^\d{5}$/.test(normalized) ? normalized : null;
  return /^[A-Z0-9]{2,12}$/.test(normalized) ? normalized : null;
}

function normalizeCity(value) {
  return value.normalize("NFD").replace(/\p{M}/gu, "").toUpperCase().replace(/[^\p{L}\p{N}]/gu, "");
}

function matchingCityTiers(records, city, fedex) {
  const normalized = normalizeCity(city);
  if (!normalized) return [];
  if (!fedex) return records.some((name) => normalizeCity(name) === normalized) ? [undefined] : [];
  return records.filter(([name]) => normalizeCity(name) === normalized).map(([, tier]) => tier);
}

function matchingPostalTiers(formats, postcode, fedex) {
  if (fedex) {
    return formats.flatMap(([, entries]) => entries
      .filter(([lower, upper]) => lower <= postcode && postcode <= upper)
      .map(([, , tier]) => tier));
  }

  const matched = formats.some(([length, entries]) => {
    const key = postcode.slice(0, Number(length));
    return entries.some((range) => typeof range === "string"
      ? range === key : range[0] <= key && key <= range[1]);
  });
  return matched ? [undefined] : [];
}

function remoteStatus({carrier, country, postcode, city}) {
  const code = remotePostalData.destinations[country];
  if (!code) return {state: "outside", checkCity: false};
  const fedex = carrier === "fedex";
  const fedexCode = ukCodes.includes(code) ? "GB" : code;
  const records = fedex ? fedexPostalData[fedexCode] : remotePostalData.dhl[code];
  const checkCity = Boolean(records?.cities.length);
  const enteredPostal = postcode.trim();
  const enteredCity = checkCity ? city.trim() : "";
  if (!enteredPostal && !enteredCity) return {state: "empty", checkCity};
  let postal = enteredPostal ? lookupPostalCode(code, enteredPostal) : null;
  if (enteredPostal && !postal) return {state: "invalid", checkCity};
  if (!records) return {state: "unlisted", checkCity};

  if (postal && fedex) {
    // The workbook uses the outward code in Britain and four-digit prefixes in Portugal and Chile.
    if (fedexCode === "GB") postal = postal.slice(0, -3);
    if (["PT", "CL"].includes(code) && /^\d{7}$/.test(postal)) postal = postal.slice(0, 4);
  }
  const prefixMatch = !fedex && ["GB", "GG"].includes(code);
  const formats = Object.entries(records.postals).filter(([length]) =>
    postal && (prefixMatch ? postal.length >= Number(length) : postal.length === Number(length)));
  const tiers = new Set([
    ...matchingCityTiers(records.cities, enteredCity, fedex),
    ...matchingPostalTiers(formats, postal, fedex),
  ]);
  if (tiers.size > 1) return {state: "ambiguous", checkCity};
  if (tiers.size) return {state: "remote", tier: tiers.values().next().value, checkCity};
  if (checkCity && !enteredCity) return {state: "city-check", checkCity};
  if (Object.keys(records.postals).length && !formats.length) {
    return {state: postal ? "invalid" : "postal-check", checkCity};
  }
  return {state: "clear", checkCity};
}

function remoteQuoteCents(carrier, status, weight, date = Date.now()) {
  if (status.state !== "remote" || weight == null) return null;
  const [minimum, perKg] = carrier === "fedex"
    ? fedexRemoteRates[status.tier]
    : [date >= dhl2027Start ? 208 : 200, 4];
  return Math.round(Math.max(minimum, perKg * weight) * 25);
}
