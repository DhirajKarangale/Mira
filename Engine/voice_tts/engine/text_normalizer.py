from __future__ import annotations

import re

from .constants import (
    _CURRENCY_NAMES,
    _DEVANAGARI_DIGITS,
    _ONES,
    _ORDINAL_IRREGULAR,
    _TENS,
)


def _int_to_words(n: int) -> str:
    if n < 0:
        return "minus " + _int_to_words(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        q, r = divmod(n, 10)
        return _TENS[q] if r == 0 else f"{_TENS[q]} {_ONES[r]}"
    if n < 1000:
        q, r = divmod(n, 100)
        return f"{_ONES[q]} hundred" if r == 0 else f"{_ONES[q]} hundred {_int_to_words(r)}"
    for div, label in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        if n >= div:
            q, r = divmod(n, div)
            return f"{_int_to_words(q)} {label}" if r == 0 else f"{_int_to_words(q)} {label} {_int_to_words(r)}"
    return " ".join(_ONES[int(d)] for d in str(n))


def _digits_to_words(digits: str) -> str:
    return " ".join(_ONES[int(d)] for d in digits if d.isdigit())


def _decimal_to_words(num_str: str) -> str:
    clean = num_str.replace(",", "")
    if "." not in clean:
        try:
            n = int(clean)
            if len(clean) >= 13 or (len(clean) > 1 and clean.startswith("0")):
                return _digits_to_words(clean)
            return _int_to_words(n)
        except ValueError:
            return clean
    whole, frac = clean.split(".", 1)
    whole_w = _int_to_words(int(whole)) if whole else "zero"
    frac_w = _digits_to_words(frac)
    return f"{whole_w} point {frac_w}" if frac_w else whole_w


def _year_to_words(year: int) -> str:
    if 2000 <= year <= 2009:
        r = year - 2000
        return "two thousand" if r == 0 else f"two thousand {_ONES[r]}"
    hi, lo = divmod(year, 100)
    if lo == 0:
        return f"{_int_to_words(hi)} hundred"
    if lo < 10:
        return f"{_int_to_words(hi)} oh {_ONES[lo]}"
    return f"{_int_to_words(hi)} {_int_to_words(lo)}"


def _to_ordinal(n: int) -> str:
    words = _int_to_words(n).split()
    if not words:
        return str(n)
    last = words[-1]
    if last in _ORDINAL_IRREGULAR:
        words[-1] = _ORDINAL_IRREGULAR[last]
    elif last.endswith("y"):
        words[-1] = last[:-1] + "ieth"
    else:
        words[-1] = last + "th"
    return " ".join(words)


def _expand_time(m: re.Match[str]) -> str:
    hour = int(m.group(1))
    minute = int(m.group(2))
    ampm = (m.group(3) or "").replace(".", "").upper()
    if hour > 23 or minute > 59:
        return m.group(0)
    h_word = _int_to_words(hour)
    if minute == 0:
        base = f"{h_word} {ampm[0]} {ampm[1]}" if ampm else f"{h_word} o'clock"
    elif minute < 10:
        base = f"{h_word} oh {_ONES[minute]}" + (f" {ampm[0]} {ampm[1]}" if ampm else "")
    else:
        base = f"{h_word} {_int_to_words(minute)}" + (f" {ampm[0]} {ampm[1]}" if ampm else "")
    return base


def _expand_currency(m: re.Match[str]) -> str:
    sym = m.group(1)
    amount_str = m.group(2).replace(",", "")
    sing, plur, fsing, fplur = _CURRENCY_NAMES[sym]
    if "." in amount_str:
        whole_s, frac_s = amount_str.split(".", 1)
        whole = int(whole_s or "0")
        if len(frac_s) == 2 and frac_s.isdigit() and int(frac_s) > 0:
            cents = int(frac_s)
            w_unit = sing if whole == 1 else plur
            f_unit = fsing if cents == 1 else fplur
            return f"{_int_to_words(whole)} {w_unit} and {_int_to_words(cents)} {f_unit}"
        return f"{_decimal_to_words(amount_str)} {plur}"
    whole = int(amount_str)
    unit = sing if whole == 1 else plur
    return f"{_int_to_words(whole)} {unit}"


def normalize_english_text(text: str) -> str:
    """Strictly English normalization for clean pronunciation and cache keys."""
    if not text:
        return ""

    # Convert Devanagari digits to ASCII so numbers are ALWAYS spoken in English
    text = text.translate(_DEVANAGARI_DIGITS)
    text = text.replace("«", '"').replace("»", '"').replace("“", '"').replace("”", '"')
    text = text.replace("‘", "'").replace("’", "'")
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)
    text = re.sub(r"[–—]", ", ", text)

    # Emails & common abbreviations
    text = re.sub(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+)\.([A-Za-z]{2,})\b", r"\1 at \2 dot \3", text)
    text = re.sub(r"\be\.g\.\s*", "for example, ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bi\.e\.\s*", "that is, ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bDr\.\s*", "Doctor ", text)
    text = re.sub(r"\bMr\.\s*", "Mister ", text)
    text = re.sub(r"\bMrs\.\s*", "Missus ", text)
    text = re.sub(r"\bProf\.\s*", "Professor ", text)
    text = re.sub(r"\bvs\.?\s+", "versus ", text, flags=re.IGNORECASE)
    text = re.sub(r"\betc\.?\b", "et cetera", text, flags=re.IGNORECASE)

    # Versions like v1.3 or v2.0.1
    text = re.sub(
        r"\bv(\d+\.\d+(?:\.\d+)?)\b",
        lambda m: "version " + " point ".join(_int_to_words(int(p)) for p in m.group(1).split(".")),
        text,
        flags=re.IGNORECASE,
    )

    # Times: 9:30 AM, 14:05, 8:00
    text = re.sub(r"\b(\d{1,2}):(\d{2})\s*([AaPp]\.?[Mm]\.?)?\b", _expand_time, text)

    # Currencies: $1,250.50, ₹500, €20, £15
    text = re.sub(r"([$₹€£])\s*(\d[\d,]*(?:\.\d+)?)", _expand_currency, text)

    # Percentages
    text = re.sub(
        r"(\d[\d,]*(?:\.\d+)?)\s*%",
        lambda m: f"{_decimal_to_words(m.group(1))} percent",
        text,
    )

    # Degrees & common units
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*C\b", lambda m: f"{_decimal_to_words(m.group(1))} degrees Celsius", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*F\b", lambda m: f"{_decimal_to_words(m.group(1))} degrees Fahrenheit", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°", lambda m: f"{_decimal_to_words(m.group(1))} degrees", text)
    unit_patterns = (
        (r"(\d+(?:\.\d+)?)\s*kHz\b", "kilohertz"),
        (r"(\d+(?:\.\d+)?)\s*Hz\b", "hertz"),
        (r"(\d+(?:\.\d+)?)\s*ms\b", "milliseconds"),
        (r"(\d+(?:\.\d+)?)\s*TB\b", "terabytes"),
        (r"(\d+(?:\.\d+)?)\s*GB\b", "gigabytes"),
        (r"(\d+(?:\.\d+)?)\s*MB\b", "megabytes"),
        (r"(\d+(?:\.\d+)?)\s*KB\b", "kilobytes"),
        (r"(\d+(?:\.\d+)?)\s*km\b", "kilometers"),
        (r"(\d+(?:\.\d+)?)\s*kg\b", "kilograms"),
        (r"(\d+(?:\.\d+)?)\s*cm\b", "centimeters"),
        (r"(\d+(?:\.\d+)?)\s*mm\b", "millimeters"),
        (r"(\d+(?:\.\d+)?)\s*MiB\b", "megabytes"),
        (r"(\d+(?:\.\d+)?)\s*KiB\b", "kilobytes"),
    )
    for pat, unit in unit_patterns:
        text = re.sub(pat, lambda m, u=unit: f"{_decimal_to_words(m.group(1))} {u}", text)

    # Ordinals: 1st, 2nd, 3rd, 21st
    text = re.sub(
        r"\b(\d+)(?:st|nd|rd|th)\b",
        lambda m: _to_ordinal(int(m.group(1))),
        text,
        flags=re.IGNORECASE,
    )

    # Strip commas inside numbers: 1,250,000 -> 1250000
    text = re.sub(r"(?<=\d),(?=\d)", "", text)

    # Expand 4-digit years (1900-2099)
    text = re.sub(
        r"\b(19\d{2}|20\d{2})\b",
        lambda m: _year_to_words(int(m.group(1))),
        text,
    )

    # Expand remaining decimals & integers in English
    text = re.sub(r"\b\d+\.\d+\b", lambda m: _decimal_to_words(m.group(0)), text)
    text = re.sub(r"\b\d+\b", lambda m: _decimal_to_words(m.group(0)), text)

    # Common symbols
    text = text.replace("&", " and ").replace("+", " plus ").replace("=", " equals ").replace("@", " at ")
    text = text.replace("_", " ").replace("/", " ")

    # Strictly English: drop non-ASCII script letters (e.g. Devanagari words) while keeping ASCII punctuation
    text = re.sub(r"[^\x20-\x7E]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text

