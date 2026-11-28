const ITERATIONS = 100000;
const hex = (bytes: ArrayBuffer | Uint8Array) => [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
export function validPassword(value: unknown): value is string {
  return typeof value === "string" && value.length >= 8 && value.length <= 64;
}
export async function hashPassword(password: string, salt = hex(crypto.getRandomValues(new Uint8Array(16)))) {
  if (!validPassword(password)) throw new Error("密码请设置为8至64位，英文区分大小写");
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", iterations: ITERATIONS, salt: new TextEncoder().encode(salt) }, key, 256);
  return `pbkdf2-sha256$${ITERATIONS}$${salt}$${hex(bits)}`;
}
export async function verifyPassword(password: unknown, stored: string | undefined) {
  if (!validPassword(password) || !stored || !/^pbkdf2-sha256\$100000\$[0-9a-f]{32}\$[0-9a-f]{64}$/.test(stored)) return false;
  const actual = await hashPassword(password, stored.split("$")[2]);
  let diff = 0;
  for (let i = 0; i < actual.length; i++) diff |= actual.charCodeAt(i) ^ stored.charCodeAt(i);
  return diff === 0;
}
