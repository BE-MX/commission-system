"""Opaque Crockford Base32 QR code generator and offline check-digit validator.

Format: <PREFIX>-<8 BASE32 CHARS>-<1 CHECK CHAR>
Prefixes:
  U = unit label (1:1 finished piece)
  L = lot label (1:N gram batch, e.g. 1g flat-tip)
  S = SKU product card (for inbound label printing)
  P = place / shelf location
  D = delivery box (outbound document gate pass)
  O = order pick code
"""

import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CHAR_TO_VAL = {ch: idx for idx, ch in enumerate(ALPHABET)}
_NORMALIZE_MAP = str.maketrans({"O": "0", "I": "1", "L": "1"})

VALID_PREFIXES = {"U", "L", "S", "P", "D", "O"}
_PREFIX_WEIGHT = {"U": 1, "L": 2, "S": 3, "P": 4, "D": 5, "O": 6}


def compute_check_char(prefix: str, body: str) -> str:
    if prefix not in _PREFIX_WEIGHT:
        raise ValueError(f"不支持的二维码前缀：{prefix}")
    if len(body) != 8 or any(ch not in _CHAR_TO_VAL for ch in body):
        raise ValueError("二维码主体必须为 8 位 Crockford Base32 字符")
    total = _PREFIX_WEIGHT[prefix] * 17
    for idx, ch in enumerate(body, start=1):
        total += _CHAR_TO_VAL[ch] * (idx * 3 + 1)
    return ALPHABET[total % 32]


def generate_code(prefix: str) -> str:
    if prefix not in VALID_PREFIXES:
        raise ValueError(f"不支持的二维码前缀：{prefix}")
    body = "".join(secrets.choice(ALPHABET) for _ in range(8))
    check = compute_check_char(prefix, body)
    return f"{prefix}-{body}-{check}"


def normalize_code(raw: str) -> str:
    text = (raw or "").strip().upper()
    parts = text.split("-")
    if len(parts) == 3 and len(parts[0]) == 1 and len(parts[1]) == 8 and len(parts[2]) == 1:
        prefix = parts[0]
        body = parts[1].translate(_NORMALIZE_MAP)
        check = parts[2].translate(_NORMALIZE_MAP)
        return f"{prefix}-{body}-{check}"
    return text


def parse_and_validate_code(raw: str) -> tuple[str, str]:
    """Return (prefix, normalized_code). Raises ValueError on malformed or bad check digit."""
    code = normalize_code(raw)
    parts = code.split("-")
    if len(parts) != 3:
        raise ValueError("二维码格式不正确，请重新扫描")
    prefix, body, check = parts
    if prefix not in VALID_PREFIXES or len(body) != 8 or len(check) != 1:
        raise ValueError("二维码格式不正确，请重新扫描")
    if any(ch not in _CHAR_TO_VAL for ch in body) or check not in _CHAR_TO_VAL:
        raise ValueError("二维码包含非法字符，请重新扫描")
    expected = compute_check_char(prefix, body)
    if check != expected:
        raise ValueError("二维码校验失败，请重新扫描或检查标签是否破损")
    return prefix, code
