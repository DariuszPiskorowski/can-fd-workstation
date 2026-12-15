"""Deterministic decoding of CAN payloads and limit checks (the AI never computes values)."""

HEX = set("0123456789ABCDEF")


def norm_id(value):
    text = str(value).strip().upper()
    if text.startswith("0X"):
        text = text[2:]
    if not text or set(text) - HEX or int(text, 16) > 0x1FFFFFFF:
        raise ValueError(f"Zły CAN ID: {value!r}")
    return f"{int(text, 16):X}"


def parse_bytes(value):
    """Accept '22 F1 90', '22F190' or ['22', 'F1', '90']."""
    if value is None:
        return []
    if isinstance(value, list):
        parts = [str(v).strip() for v in value]
    else:
        parts = str(value).replace(",", " ").split()
        if len(parts) == 1 and len(parts[0]) > 2:
            joined = parts[0]
            if len(joined) % 2:
                raise ValueError("Nieparzysta liczba znaków hex")
            parts = [joined[i:i + 2] for i in range(0, len(joined), 2)]
    out = []
    for part in parts:
        part = part.upper()
        if part.startswith("0X"):
            part = part[2:]
        if not 1 <= len(part) <= 2 or set(part) - HEX:
            raise ValueError(f"Zły bajt: {part!r}")
        out.append(int(part, 16))
    return out


def _number(value, default=None):
    if value is None or value == "":
        return default
    return float(str(value).replace(",", "."))


def clean_rule(raw):
    """Validate a rule coming from the UI or the AI. Byte and bit numbering starts at 0."""
    name = str(raw.get("name", "")).strip()[:80]
    if not name:
        raise ValueError("Reguła bez nazwy")
    start = int(raw.get("startByte", 0))
    length = int(raw.get("length", 1))
    if not 0 <= start <= 63 or not 1 <= length <= 8 or start + length > 64:
        raise ValueError(f"{name}: zły zakres bajtów")
    endian = str(raw.get("endian", "big")).lower()
    endian = {"intel": "little", "le": "little", "motorola": "big", "be": "big"}.get(endian, endian)
    if endian not in ("little", "big"):
        raise ValueError(f"{name}: nieznana kolejność bajtów {endian!r}")
    bit_start = raw.get("bitStart")
    bit_length = raw.get("bitLength")
    if bit_length in (None, "", 0):
        bit_start = bit_length = None
    else:
        bit_start, bit_length = int(bit_start or 0), int(bit_length)
        if bit_start < 0 or bit_length < 1 or bit_start + bit_length > length * 8:
            raise ValueError(f"{name}: pole bitowe poza zakresem")
    iface = str(raw.get("interface") or "")
    if iface not in ("", "can0", "can1"):
        raise ValueError(f"{name}: nieznany interfejs {iface!r}")
    lower, upper = _number(raw.get("lower")), _number(raw.get("upper"))
    if lower is not None and upper is not None and lower > upper:
        raise ValueError(f"{name}: limit dolny większy od górnego")
    return {
        "name": name,
        "canId": norm_id(raw.get("canId", "")),
        "interface": iface,
        "match": " ".join(f"{b:02X}" for b in parse_bytes(raw.get("match"))),
        "startByte": start,
        "length": length,
        "endian": endian,
        "signed": bool(raw.get("signed", False)),
        "bitStart": bit_start,
        "bitLength": bit_length,
        "scale": _number(raw.get("scale"), 1.0),
        "offset": _number(raw.get("offset"), 0.0),
        "unit": str(raw.get("unit") or "")[:20],
        "lower": lower,
        "upper": upper,
        "source": str(raw.get("source") or "")[:200],
    }


def matches(rule, frame):
    if norm_id(frame["canId"]) != rule["canId"]:
        return False
    if rule["interface"] and rule["interface"] != frame["interface"]:
        return False
    prefix = parse_bytes(rule["match"])
    return [int(b, 16) for b in frame["data"][:len(prefix)]] == prefix


def decode(rule, data):
    """Return (raw_int, value, verdict) or None when the frame is too short."""
    end = rule["startByte"] + rule["length"]
    if len(data) < end:
        return None
    chunk = bytes(int(b, 16) for b in data[rule["startByte"]:end])
    raw = int.from_bytes(chunk, rule["endian"])
    width = rule["length"] * 8
    if rule["bitLength"]:
        raw = (raw >> rule["bitStart"]) & ((1 << rule["bitLength"]) - 1)
        width = rule["bitLength"]
    if rule["signed"] and raw & (1 << (width - 1)):
        raw -= 1 << width
    value = round(raw * rule["scale"] + rule["offset"], 6)
    if rule["lower"] is None and rule["upper"] is None:
        verdict = None
    elif (rule["lower"] is not None and value < rule["lower"]) or \
         (rule["upper"] is not None and value > rule["upper"]):
        verdict = "NOK"
    else:
        verdict = "OK"
    return raw, value, verdict
