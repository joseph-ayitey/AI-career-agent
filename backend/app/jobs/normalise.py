"""Turn a listing from any source into the one Job format (spec F2)."""

import html
import re
from datetime import UTC, datetime
from html.parser import HTMLParser

from app.embeddings import strip_accents, tokens

_BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "tr", "section"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(raw: str | None) -> str:
    """HTML (possibly entity-escaped twice, as Greenhouse sends it) to plain text."""
    if not raw:
        return ""
    text = raw
    if "&lt;" in text and "<" not in text:
        text = html.unescape(text)
    parser = _TextExtractor()
    parser.feed(text)
    out = "".join(parser.parts)
    out = re.sub(r"[ \t\xa0]+", " ", out)
    out = re.sub(r"\n\s*\n\s*(\n\s*)+", "\n\n", out)
    return "\n".join(line.strip() for line in out.splitlines()).strip()


_LANG_HINTS = {
    "es": {
        "para",
        "con",
        "experiencia",
        "equipo",
        "empresa",
        "trabajo",
        "buscamos",
        "ofrecemos",
        "requisitos",
        "conocimientos",
        "nuestro",
        "puesto",
        "funciones",
        "años",
    },
    "ca": {
        "amb",
        "experiència",
        "equip",
        "empresa",
        "treball",
        "busquem",
        "oferim",
        "requisits",
        "coneixements",
        "nostre",
        "lloc",
        "funcions",
        "anys",
        "som",
    },
    "en": {
        "with",
        "experience",
        "team",
        "company",
        "work",
        "looking",
        "offer",
        "requirements",
        "knowledge",
        "our",
        "role",
        "responsibilities",
        "years",
        "you",
    },
}


def detect_language(text: str) -> str | None:
    words = set(re.findall(r"[a-zà-ÿ]+", text.lower()))
    scores = {lang: len(words & hints) for lang, hints in _LANG_HINTS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] >= 2 else None


def detect_work_mode(*texts: str | None) -> str | None:
    joined = strip_accents(" ".join(t for t in texts if t).lower())
    if re.search(r"\bhybrid\b|\bhibrid[oa]\b|\bhíbrid", joined):
        return "hybrid"
    if re.search(
        r"\bremote\b|\bremot[oa]\b|\bteletrabajo\b|\bteletreball\b|work from home", joined
    ):
        return "remote"
    if re.search(r"\bon[- ]?site\b|\bin[- ]office\b|\bpresencial\b", joined):
        return "onsite"
    return None


def detect_contract(*texts: str | None) -> str | None:
    joined = strip_accents(" ".join(t for t in texts if t).lower())
    rules = [
        ("internship", r"\bintern(ship)?\b|\bpracticas\b|\bbecari"),
        ("freelance", r"\bfreelance\b|\bcontractor\b|\bautonomo\b"),
        ("part_time", r"\bpart[- ]?time\b|\bmedia jornada\b|\bjornada parcial\b|\bparttime\b"),
        ("temporary", r"\btemporary\b|\bfixed[- ]term\b|\btemporal\b|\bcontrato por obra\b"),
        ("permanent", r"\bpermanent\b|\bfull[- ]?time\b|\bindefinid|\bfulltime\b"),
    ]
    for label, pattern in rules:
        if re.search(pattern, joined):
            return label
    return None


_COMPANY_SUFFIX = re.compile(
    r"\b(s\.?l\.?u?|s\.?a\.?|ltd|limited|inc|gmbh|llc|plc|bv|sas|co)\b\.?", re.IGNORECASE
)
_LOCATION_NOISE = re.compile(r"\b(remote|remoto|hybrid|hibrido|on-?site|office|spain|españa)\b")


def norm_company(company: str) -> str:
    return " ".join(tokens(_COMPANY_SUFFIX.sub(" ", company)))


def norm_title(title: str) -> str:
    # Order-insensitive, and level markers in brackets dropped: "Data Analyst (m/f/d)".
    cleaned = re.sub(r"\((m|f|w|d|h)(/(m|f|w|d|h))+\)", " ", title, flags=re.IGNORECASE)
    return " ".join(sorted(set(tokens(cleaned))))


def norm_city(location: str | None) -> str:
    if not location:
        return ""
    first = re.split(r"[,;/|(]", strip_accents(location.lower()))[0]
    return " ".join(_LOCATION_NOISE.sub(" ", first).split())


def dedupe_key(company: str, title: str, location: str | None) -> str:
    """Same company + similar title + same location = same job (spec F2)."""
    return f"{norm_company(company)}|{norm_title(title)}|{norm_city(location)}"[:400]


def parse_datetime(value) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):  # Lever: milliseconds since epoch
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, tz=UTC)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_NOT_FOR_APPLYING = re.compile(r"(?i)^(no-?reply|donotreply|privacy|privacidad|dpo|gdpr|rgpd)")


def apply_emails(text: str) -> list[str]:
    """Addresses in a job advert that applications can be sent to ("send your CV to ...").
    Privacy and no-reply addresses are left out."""
    found = []
    for m in _EMAIL.finditer(text or ""):
        address = m.group(0).strip(".").lower()
        if not _NOT_FOR_APPLYING.match(address) and address not in found:
            found.append(address)
    return found[:3]
