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


# --- Screening questions the agent never drafts (spec rule 4, F5) --------------------

_QUESTION_RULES: list[tuple[str, str]] = [
    (
        "work_authorisation",
        r"authori[sz]ed\s+to\s+work|right\s+to\s+work|work\s+permit|visa|sponsor|"
        r"eligible\s+to\s+work|legally\s+(able|allowed|entitled)|immigration|residen(ce|cy)|"
        r"nationality|citizenship|citizen\b|"
        r"permiso\s+de\s+(trabajo|residencia)|autorizaci[oó]n\s+(de|para)\s+trabaj|"
        r"nacionalidad|ciudadan[ií]a|situaci[oó]n\s+(administrativa|legal|migratoria)|"
        r"perm[ií]s\s+de\s+(treball|resid[eè]ncia)|nacionalitat|\bNIE\b|\bTIE\b",
    ),
    (
        "salary",
        r"salary|salaries|compensation|pay\s+(expectation|range|requirement)|expected\s+pay|"
        r"how\s+much\s+.*\b(earn|paid|pay)\b|current\s+(pay|earnings)|\bwage|"
        r"salari|sueldo|pretensi[oó]n|pretensions|retribuci[oó]n|banda\s+salarial|pretensiones\s+econ[oó]micas|"
        r"remuneraci[oó]n|salari\b|sou\b",
    ),
    (
        "legal_declaration",
        r"criminal|convicted|conviction|offen[cs]e|police\s+(check|record)|background\s+check|"
        r"declare|declaration|certify\s+that|non[- ]?compete|"
        r"antecedentes|penales|delito|condena|declaraci[oó]n\s+responsable|certifico|"
        r"antecedents|penals",
    ),
    (
        "health",
        r"health|medical|disabilit|disabled|illness|condition|impairment|accommodation|"
        r"adjustments?|pregnan|sick\s+leave|"
        r"salud|m[eé]dic|discapacidad|minusval|enfermedad|embaraz|baja\s+m[eé]dica|"
        r"salut|discapacitat|malaltia",
    ),
    (
        "diversity",
        r"gender|sex\b|sexual|orientation|ethnic|race\b|racial|religio|belief|"
        r"date\s+of\s+birth|\bage\b|how\s+old|marital|married|children|veteran|pronoun|"
        r"g[eé]nero|sexo|orientaci[oó]n|etnia|[eé]tnic|raza|religi[oó]n|fecha\s+de\s+nacimiento|"
        r"edad|estado\s+civil|hijos|g[eè]nere|edat|fills",
    ),
]
_QUESTION_REGEX = [(cat, re.compile(p, re.IGNORECASE)) for cat, p in _QUESTION_RULES]


def sensitive_question_category(question: str) -> str | None:
    """The category of a sensitive screening question, or None if it may be drafted.

    Deliberately broad: a false alarm only means the candidate answers it themselves;
    a miss could mean the agent answers a question it must never answer.
    """
    for category, regex in _QUESTION_REGEX:
        if regex.search(question):
            return category
    return None
