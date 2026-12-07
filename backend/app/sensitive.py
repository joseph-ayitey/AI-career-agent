"""Keeps work authorisation, immigration status and nationality out of the profile.

The spec (F1) says these are never extracted or stored. The extraction prompt asks the
model to leave them out; this module is the code-level check behind that request, applied
to every fact before it is saved, whether it came from a CV or was typed by the candidate.

Patterns are deliberately narrow: "refugee" alone is not matched, because volunteering at
a refugee centre is real work experience. Only statements about the candidate's own status
or papers are.
"""

import re

_PATTERNS = [
    # English
    r"\bwork(ing)?[\s-]+(permit|authori[sz]ation|visa)\b",
    r"\bright[\s-]+to[\s-]+work\b",
    r"\b(authori[sz]ed|eligible|entitled)\s+to\s+work\b",
    r"\bvisa\s+(status|sponsorship|holder|required|type)\b",
    r"\b(tier\s*2|h-?1b|blue\s+card)\b",
    r"\b(residence|residency)\s+(permit|card|status)\b",
    r"\b(permanent|temporary)\s+resident\b",
    r"\b(immigration|migratory|asylum|refugee)\s+status\b",
    r"\basylum\s+(seeker|application|claim)\b",
    r"\binternational\s+protection\b",
    r"\b(nationality|citizenship)\b",
    # Spanish
    r"\bpermiso\s+de\s+(trabajo|residencia)\b",
    r"\bautorizaci[oó]n\s+(de|para)\s+(trabajo|trabajar|residencia)\b",
    r"\bsolicitante\s+de\s+(asilo|protecci[oó]n)\b",
    r"\bprotecci[oó]n\s+internacional\b",
    r"\bestatus\s+de\s+refugiad[oa]\b",
    r"\bsituaci[oó]n\s+(administrativa|migratoria|legal)\b",
    r"\b(nacionalidad|ciudadan[ií]a)\b",
    r"\btarjeta\s+(roja|de\s+residencia)\b",
    # Catalan
    r"\bperm[ií]s\s+de\s+(treball|resid[eè]ncia)\b",
    r"\bnacionalitat\b",
]
_REGEX = re.compile("|".join(_PATTERNS), re.IGNORECASE)

# Spanish foreigner ID documents: matched case-sensitively so the word "tie" is safe.
_ID_DOCS = re.compile(r"\b(NIE|TIE)\b")


def mentions_protected_status(*texts: str | None) -> bool:
    joined = " ".join(t for t in texts if t)
    return bool(_REGEX.search(joined) or _ID_DOCS.search(joined))
