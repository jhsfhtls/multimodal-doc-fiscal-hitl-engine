"""Brazilian NF-e 44-digit access key parser and Modulo-11 check-digit verifier."""

from __future__ import annotations

from dataclasses import dataclass

_VALID_UF_CODES: frozenset[str] = frozenset(
    {
        "11",
        "12",
        "13",
        "14",
        "15",
        "16",
        "17",
        "21",
        "22",
        "23",
        "24",
        "25",
        "26",
        "27",
        "28",
        "29",
        "31",
        "32",
        "33",
        "35",
        "41",
        "42",
        "43",
        "50",
        "51",
        "52",
        "53",
    }
)


@dataclass(frozen=True, slots=True)
class ParsedAccessKey:
    """Structured components decoded from a 44-digit NF-e access key."""

    uf_code: str
    yymm: str
    issuer_cnpj: str
    model: str
    series: str
    invoice_number: str
    check_digit: str


def compute_nfe_mod11_check_digit(first_43: str) -> str:
    """Compute Modulo-11 check digit over the first 43 digits (weights 2..9 right-to-left)."""
    if len(first_43) != 43 or not first_43.isdigit():
        raise ValueError("Expected exactly 43 numeric digits to compute NF-e Mod-11 check digit.")

    total = 0
    weight = 2
    for ch in reversed(first_43):
        total += int(ch) * weight
        weight = 2 if weight == 9 else weight + 1

    remainder = total % 11
    dv = 0 if remainder in (0, 1) else 11 - remainder
    return str(dv)


def validate_nfe_access_key(key: str) -> tuple[bool, ParsedAccessKey | None]:
    """Validate a 44-digit NF-e access key (structure, UF, month, and Mod-11 check digit)."""
    digits = "".join(ch for ch in key if ch.isdigit())
    if len(digits) != 44 or len(digits) != len(key.replace(" ", "")):
        return False, None

    uf_code = digits[0:2]
    yymm = digits[2:6]
    month = int(digits[4:6])
    if uf_code not in _VALID_UF_CODES or not (1 <= month <= 12):
        return False, None

    expected_dv = compute_nfe_mod11_check_digit(digits[:43])
    if digits[43] != expected_dv:
        return False, None

    parsed = ParsedAccessKey(
        uf_code=uf_code,
        yymm=yymm,
        issuer_cnpj=digits[6:20],
        model=digits[20:22],
        series=digits[22:25],
        invoice_number=digits[25:34],
        check_digit=digits[43],
    )
    return True, parsed
