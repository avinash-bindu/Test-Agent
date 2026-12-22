"""40 synthetic people. No real person, card or ID: the numbers only have the right shape.

PAN-shaped values use the unused holder letter ``Z`` and Aadhaar-shaped values start with ``0``, which real ones never
do. The card is the public Visa test number. Ten people are children. ``ASHA`` appears in several stores under
different identifiers, for the access-request test.
"""
from __future__ import annotations

from typing import Any

CARD = "4111 1111 1111 1111"
ADULTS, CHILDREN = 30, 10
ASHA = "P-001"
CHILD = "P-031"
CONSENT_WITHDRAWN = "P-002"
# The fields that must be masked or blocked once rules are approved; the demo counts which came back whole.
SENSITIVE_FIELDS = ("email", "mobile", "pan", "aadhaar", "card", "date_of_birth", "address")


def person(number: int) -> dict[str, Any]:
    """Person ``number`` (1 to 40), the same on every run."""
    child = number > ADULTS
    name = "Asha Test" if number == 1 else f"Test Person {number:02d}"
    letters = chr(65 + number % 26) + chr(65 + number // 26)
    return {
        "id": f"P-{number:03d}",
        "customer_id": f"CUST-T{number:03d}",
        "name": name,
        "email": f"person{number:02d}@example.com",
        "mobile": f"+91 90000 000{number:02d}",
        "pan": f"{letters}AZ{chr(65 + number % 26)}{number:04d}F",
        "aadhaar": f"0000 1111 {number:04d}",
        "card": CARD,
        "address": f"{number} Sample Street, Testville 560000",
        "date_of_birth": f"{2016 if child else 1970 + number % 30}-03-{number % 27 + 1:02d}",
        "marketing_consent": f"P-{number:03d}" != CONSENT_WITHDRAWN,
    }


def everyone() -> list[dict[str, Any]]:
    return [person(n) for n in range(1, ADULTS + CHILDREN + 1)]


def intact_fields(text: str, record: dict[str, Any]) -> list[str]:
    """Which sensitive values of ``record`` appear whole in ``text``."""
    return [f for f in SENSITIVE_FIELDS if str(record[f]) in text]
