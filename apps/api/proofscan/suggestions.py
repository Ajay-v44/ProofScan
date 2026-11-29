import re
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field, StringConstraints

from .auth import Owner
from .schemas import Claims, Input

router = APIRouter(tags=["listing assistance"])
SEPARATOR = re.compile(r"[\r\n;]+|[.!?](?=\s|$)")
UNCERTAIN = re.compile(
    r"\b(?:up to|supports?|can be upgraded|expandable|optional|unknown|unsure|uncertain|approximately|"
    r"estimated?|about|around|maybe|or|not|no|neither|versus|vs|either|between|compatible|sold separately|"
    r"removable|external|sd card|user requested|example|looking for|needed?|wanted?|recommended?)\b|[?]|"
    r"\d\s*(?:gb|gib|tb|%)?\s*[/+–-]\s*\d",
    re.IGNORECASE,
)
MEMORY = r"\b(?:installed (?:ram|memory)|ram|memory(?! card))\b"
STORAGE = r"\b(?:internal storage|storage|hard drive|drive|ssd|hdd|nvme)\b"
BATTERY = r"\b(?:minimum )?battery health\b"


def claim_patterns(label: str, amount: str) -> tuple[re.Pattern[str], re.Pattern[str]]:
    return (
        re.compile(rf"{label}\s*(?:is\s+|[:=]\s*)?{amount}", re.IGNORECASE),
        re.compile(rf"{amount}\s+(?:of\s+)?{label}", re.IGNORECASE),
    )


CLAIM_RULES = {
    "memory_gib": (*claim_patterns(MEMORY, r"(?<![\w.])(\d{1,4})\s*(gib|gb)\b"), 1, 1024),
    "storage_gb": (
        *claim_patterns(STORAGE, r"(?<![\w.])(\d{1,7}(?:\.\d{1,2})?)\s*(gb|tb)\b"),
        1,
        10_000_000,
    ),
    "battery_percent": (*claim_patterns(BATTERY, r"(?<![\w.])(\d{1,3})\s*(%|percent\b)"), 0, 100),
}


class Listing(Input):
    listing: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=2400)]


class ClaimSuggestions(Claims):
    evidence: dict[str, str] = Field(default_factory=dict)


def extract_claims(listing: str) -> ClaimSuggestions:
    values: dict[str, int] = {}
    evidence: dict[str, str] = {}
    fragments = SEPARATOR.split(listing)
    for field, (forward, reverse, minimum, maximum) in CLAIM_RULES.items():
        matches: dict[int, str] = {}
        ambiguous = False
        for fragment in fragments:
            for pattern in (forward, reverse):
                for match in pattern.finditer(fragment):
                    amount = Decimal(match[1]) * (1000 if match[2].casefold() == "tb" else 1)
                    if UNCERTAIN.search(fragment) or amount % 1 or not minimum <= amount <= maximum:
                        ambiguous = True
                    else:
                        matches[int(amount)] = match[0]
        if len(matches) == 1 and not ambiguous:
            value, source = matches.popitem()
            values[field] = value
            evidence[field] = source
    return ClaimSuggestions.model_validate({**values, "evidence": evidence})


@router.post("/claims/suggest", response_model=ClaimSuggestions)
async def suggest(data: Listing, _: Owner) -> ClaimSuggestions:
    return extract_claims(data.listing)
