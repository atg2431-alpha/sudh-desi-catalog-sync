"""Text normalization, Hindi/English pack-size parsing, and synonym resolution."""

from __future__ import annotations

import re
from typing import Iterable, Optional


# Canonical unit conversion table -> (canonical_unit, multiplier)
UNIT_CONVERSIONS: dict[str, tuple[str, float]] = {
    "g": ("g", 1.0),
    "gm": ("g", 1.0),
    "gms": ("g", 1.0),
    "gram": ("g", 1.0),
    "grams": ("g", 1.0),
    "kg": ("g", 1000.0),
    "kgs": ("g", 1000.0),
    "kilo": ("g", 1000.0),
    "ml": ("ml", 1.0),
    "l": ("ml", 1000.0),
    "lt": ("ml", 1000.0),
    "ltr": ("ml", 1000.0),
    "ltrs": ("ml", 1000.0),
    "liter": ("ml", 1000.0),
    "liters": ("ml", 1000.0),
    "litre": ("ml", 1000.0),
    "litres": ("ml", 1000.0),
    "pc": ("piece", 1.0),
    "pcs": ("piece", 1.0),
    "piece": ("piece", 1.0),
    "pieces": ("piece", 1.0),
    "bundle": ("bundle", 1.0),
    "bundles": ("bundle", 1.0),
    "bunch": ("bundle", 1.0),
    "punnet": ("punnet", 1.0),
    "punnets": ("punnet", 1.0),
}

# Hindi / Hinglish quantity phrases observed in child_product_name
HINDI_QUANTITIES: list[tuple[str, float, str]] = [
    (r"सा[ढ़ड]े\s*सात\s*सौ", 750.0, "g"),
    (r"ढाई\s*लीटर", 2500.0, "ml"),
    (r"डे[ढ़ड]\s*लीटर", 1500.0, "ml"),
    (r"सवा\s*लीटर", 1250.0, "ml"),
    (r"पौने\s*लीटर", 750.0, "ml"),
    (r"आधा\s*लीटर", 500.0, "ml"),
    (r"एक\s*लीटर", 1000.0, "ml"),
    (r"दो\s*लीटर", 2000.0, "ml"),
    (r"तीन\s*लीटर", 3000.0, "ml"),
    (r"पा[ंँ]च\s*लीटर", 5000.0, "ml"),
    (r"आधा\s*किलो", 500.0, "g"),
    (r"एक\s*किलो", 1000.0, "g"),
    (r"दो\s*किलो", 2000.0, "g"),
    (r"तीन\s*किलो", 3000.0, "g"),
    (r"पा[ंँ]च\s*किलो", 5000.0, "g"),
    (r"ढाई\s*सौ", 250.0, "g"),
    (r"डे[ढ़ड]\s*सौ", 150.0, "g"),
    (r"दो\s*सौ", 200.0, "g"),
    (r"तीन\s*सौ", 300.0, "g"),
    (r"चार\s*सौ", 400.0, "g"),
    (r"सौ\s*ग्राम", 100.0, "g"),
    (r"पचास\s*ग्राम", 50.0, "g"),
    (r"पच्चीस\s*ग्राम", 25.0, "g"),
    (r"बीस\s*ग्राम", 20.0, "g"),
    (r"\bपचास\b", 50.0, "g"),
    (r"\bसौ\b", 100.0, "g"),
    (r"\bपा[ंँ]च\b", 5.0, "piece"),
    (r"\bएक\b", 1.0, "piece"),
    (r"\btwo\s*fifty\s*gm?\b|\btwofifty\s*gm?\b", 250.0, "g"),
]

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]+")
_EMBEDDED_SIZE_RE = re.compile(
    r"(?:approx\s*)?(\d+(?:\.\d+)?)\s*(?:[-–to]+\s*(\d+(?:\.\d+)?)\s*)?"
    r"(kg|kgs|gm|gms|grams?|g|ml|ltrs?|liters?|litres?|l|pcs?|pieces?|bundles?|punnets?)\b",
    re.IGNORECASE,
)
_PACK_SIZE_UNIT_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*([a-zA-Z]+)\s*$"
)


def canonicalize_unit_value(
    value: Optional[float], unit_raw: Optional[str]
) -> tuple[Optional[float], str]:
    """Normalize a numeric quantity and unit string into canonical base units."""
    unit_clean = (unit_raw or "").strip().lower()
    if not unit_clean:
        return (float(value) if value is not None else None, "")

    # Handle combined strings such as unit='250gm' in Product Details row
    match = _PACK_SIZE_UNIT_RE.match(unit_clean)
    if match:
        embedded_val = float(match.group(1))
        embedded_unit = match.group(2).lower()
        if embedded_unit in UNIT_CONVERSIONS:
            base_unit, mult = UNIT_CONVERSIONS[embedded_unit]
            effective_val = embedded_val if value in (None, 1, 1.0) else float(value) * embedded_val
            return (effective_val * mult, base_unit)

    if unit_clean in UNIT_CONVERSIONS:
        base_unit, mult = UNIT_CONVERSIONS[unit_clean]
        if value is None:
            return (None, base_unit)
        return (float(value) * mult, base_unit)

    return (float(value) if value is not None else None, unit_clean)


def extract_size_from_text(text: str) -> tuple[Optional[float], str]:
    """Extract a canonical pack size/weight from English ranges or Hindi words."""
    if not text:
        return (None, "")

    # Check numeric/range patterns first (e.g., "950 - 1050 gm", "1 pc", "450-550 gm")
    m = _EMBEDDED_SIZE_RE.search(text)
    if m:
        low = float(m.group(1))
        high = float(m.group(2)) if m.group(2) else low
        unit_str = m.group(3).lower()
        midpoint = (low + high) / 2.0
        return canonicalize_unit_value(midpoint, unit_str)

    # Check Hindi / Hinglish quantity expressions
    lowered = text.lower()
    for pattern, val, base_unit in HINDI_QUANTITIES:
        if re.search(pattern, lowered):
            return (val, base_unit)

    return (None, "")


def _apply_synonyms(text: str, synonyms: dict[str, str]) -> str:
    """Replace whole-word regional/domain synonyms in normalized lowercase text."""
    if not synonyms:
        return text
    # Sort longest phrases first so multi-word synonyms match before single words
    for src in sorted(synonyms.keys(), key=len, reverse=True):
        target = synonyms[src].lower().strip()
        pattern = re.compile(rf"\b{re.escape(src.lower().strip())}\b")
        text = pattern.sub(target, text)
    return text


def _strip_noise_phrases(text: str, noise_tokens: Iterable[str]) -> str:
    """Remove boilerplate descriptors and embedded size/currency snippets."""
    # Remove Devanagari script inside English product titles (e.g., "(देसी गाय दूध)")
    text = _DEVANAGARI_RE.sub(" ", text)
    # Remove promotional/refund clauses inside parentheses
    text = re.sub(r"\([^)]*refund[^)]*\)", " ", text, flags=re.IGNORECASE)
    text = _EMBEDDED_SIZE_RE.sub(" ", text)

    # Sort multi-word noise tokens longest first
    sorted_noise = sorted({t.lower().strip() for t in noise_tokens if t}, key=len, reverse=True)
    for phrase in sorted_noise:
        text = re.sub(rf"\b{re.escape(phrase)}\b", " ", text, flags=re.IGNORECASE)
    return text


def normalize_name_variants(
    raw_name: str,
    noise_tokens: Iterable[str],
    synonyms: dict[str, str],
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """
    Produce (canonical_clean_name, alias_variants, deduplicated_core_tokens).

    Splitting on `/` before synonym replacement preserves multi-alias titles such as
    'Palak / Spinach - Natural' -> aliases ('spinach',).
    """
    if not raw_name:
        return ("", (), ())

    # Remove standalone trailing numbers or punctuation artifacts around slashes
    raw_parts = [p.strip() for p in raw_name.split("/") if p.strip()]
    if not raw_parts:
        raw_parts = [raw_name]

    cleaned_aliases: list[str] = []
    all_tokens: list[str] = []
    seen_tokens: set[str] = set()

    for part in raw_parts:
        part_clean = _strip_noise_phrases(part, noise_tokens)
        part_clean = re.sub(r"[^a-zA-Z0-9\s]", " ", part_clean).lower()
        part_clean = _apply_synonyms(part_clean, synonyms)
        # Re-strip noise tokens in case synonym expansion or punctuation exposed any
        part_clean = _strip_noise_phrases(part_clean, noise_tokens)
        part_clean = re.sub(r"\s+", " ", part_clean).strip()
        if not part_clean:
            continue

        # Deduplicate tokens within each alias while keeping word order
        dedup_part_tokens: list[str] = []
        for tok in part_clean.split():
            if tok not in dedup_part_tokens:
                dedup_part_tokens.append(tok)
            if tok not in seen_tokens:
                seen_tokens.add(tok)
                all_tokens.append(tok)
        alias_str = " ".join(dedup_part_tokens)
        if alias_str and alias_str not in cleaned_aliases:
            cleaned_aliases.append(alias_str)

    if not cleaned_aliases:
        fallback = re.sub(r"[^a-zA-Z0-9\s]", " ", raw_name).lower()
        fallback = re.sub(r"\s+", " ", fallback).strip()
        toks = tuple(fallback.split())
        return (fallback, (fallback,) if fallback else (), toks)

    primary = " ".join(all_tokens)
    return (primary, tuple(cleaned_aliases), tuple(all_tokens))
