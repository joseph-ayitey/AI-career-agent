"""Rule-based stand-ins for every AI task, used only in demo mode (LLM_PROVIDER=demo).

They read the same tagged input a real model gets (see llm/tags.py) and return output in
the same schema, so every pipeline, including the claim check, runs unchanged. They are
simple word-overlap rules: good enough to click through the app, nowhere near a real
model's judgement. Never use in production.
"""

import re
from datetime import date

from app.embeddings import strip_accents, tokens
from app.jobs.normalise import detect_contract, detect_language, detect_work_mode
from app.llm.tags import unwrap

# Words the demo writer uses in its templates. The demo checker ignores them, so a
# sentence is judged on its content words only.
TEMPLATE_WORDS = set(
    tokens(
        """experienced worked work working at as with in my and the role roles because
        experience matches what you are looking for skills include main one achievement
        proud of most relevant is was would welcome chance to discuss how could help
        applying for i am this position strengths include
        experiencia trabajo como en mi y el puesto porque coincide con lo que buscáis
        competencias incluyen principales un logro del que me siento orgulloso orgullosa
        más relevante es fue me gustaría la oportunidad de hablar cómo podría ayudar a
        presento candidatura para soy fortalezas incluyen
        experiència treball com amb el meu lloc perquè encaixa amb el que busqueu
        competències inclouen principals un èxit del qual estic orgullós orgullosa més
        rellevant és m'agradaria l'oportunitat de parlar com podria ajudar presento
        candidatura per sóc punts forts inclouen a d al"""
    )
)
GENERIC = TEMPLATE_WORDS | set(
    tokens(
        """experience years year team knowledge good strong plus essential required must
        nice have level ability skills skill work working minimum least advanced basic
        fluent native professional
        experiencia años año equipo conocimientos imprescindible requisito valorable
        nivel manejo minima mínima fluido nativo
        experiència anys any equip coneixements imprescindible requisit nivell"""
    )
)

LANG_ALIASES = {
    "english": {"english", "ingles", "angles"},
    "spanish": {"spanish", "espanol", "castellano", "espanyol", "castella"},
    "catalan": {"catalan", "catala"},
    "arabic": {"arabic", "arabe", "arab"},
    "french": {"french", "frances"},
}


# Demo mode matches by shared words, so a Spanish or Catalan job would never meet an
# English profile. This small vocabulary maps common job words to English so the demo
# behaves sensibly across languages. The real model needs no such list.
_TRANSLATE = {
    "pedidos": "orders",
    "comandes": "orders",
    "preparacion": "picking",
    "preparacio": "picking",
    "carretillero": "forklift",
    "carretilla": "forklift",
    "carretoner": "forklift",
    "carnet": "licence",
    "almacen": "warehouse",
    "magatzem": "warehouse",
    "mozo": "warehouse",
    "mosso": "warehouse",
    "equipo": "team",
    "equip": "team",
    "liderar": "lead",
    "lider": "lead",
    "encargado": "lead",
    "encarregat": "lead",
    "atencion": "customer",
    "atencio": "customer",
    "cliente": "customer",
    "clients": "customer",
    "clientes": "customer",
    "caja": "till",
    "caixa": "till",
    "cafeteria": "cafe",
    "camarero": "cafe",
    "cambrer": "cafe",
    "manipulador": "food",
    "alimentos": "food",
    "aliments": "food",
    "inventario": "stock",
    "inventari": "stock",
    "existencias": "stock",
    "voluntariado": "volunteer",
    "voluntariat": "volunteer",
    "voluntarios": "volunteer",
    "formacion": "training",
    "formacio": "training",
    "turno": "shift",
    "torn": "shift",
    "desarrollador": "developer",
    "desenvolupador": "developer",
}


def _content(text: str) -> set[str]:
    words = {t for t in tokens(text) if t not in GENERIC}
    return words | {_TRANSLATE[w] for w in words if w in _TRANSLATE}


def _fact_text(f: dict) -> str:
    return " ".join(str(f.get(k, "")) for k in ("title", "organisation", "description", "level"))


def _lang_names(text: str) -> set[str]:
    words = set(tokens(text))
    return {name for name, aliases in LANG_ALIASES.items() if words & aliases}


def _years(f: dict) -> float:
    start = f.get("start_date")
    if not start:
        return 0.0
    end = f.get("end_date") or (date.today().isoformat()[:7] if f.get("current") else start)
    try:
        sy, sm = int(start[:4]), int(start[5:7] or 1) if len(start) >= 7 else 1
        ey, em = int(end[:4]), int(end[5:7] or 12) if len(end) >= 7 else 12
    except ValueError:
        return 0.0
    return max(0.0, (ey - sy) + (em - sm) / 12)


def _best_facts(text: str, facts: list[dict], limit: int = 3, min_overlap: int = 1) -> list[dict]:
    want = _content(text)
    scored = []
    for f in facts:
        overlap = len(want & _content(_fact_text(f)))
        if overlap >= min_overlap:
            scored.append((overlap, f))
    scored.sort(key=lambda x: -x[0])
    return [f for _, f in scored[:limit]]


# --- job.parse ----------------------------------------------------------------------

_CITIES = [
    "Barcelona",
    "Madrid",
    "Valencia",
    "Sevilla",
    "Bilbao",
    "Málaga",
    "Girona",
    "Tarragona",
    "Zaragoza",
    "Badalona",
    "L'Hospitalet",
    "Remote",
    "Remoto",
]


def job_parse(user: str) -> dict:
    text = user.split("<job_advert>", 1)[-1].rsplit("</job_advert>", 1)[0].strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    title = lines[0][:120] if lines else "Job"
    company = None
    for ln in lines[:15]:
        m = re.match(r"(?i)(company|empresa|employer)\s*[:\-]\s*(.+)", ln)
        if m:
            company = m.group(2).strip()
            break
    location = next((c for c in _CITIES if c.lower() in text.lower()), None)
    return {
        "title": title,
        "company": company,
        "location": location,
        "work_mode": detect_work_mode(text[:3000]),
        "contract_type": detect_contract(text[:3000]),
        "language": detect_language(text) or "en",
        "description": text,
    }


# --- match.score --------------------------------------------------------------------

_REQ_HEADER = re.compile(
    r"(?i)^(requirements|what we need|requisitos|requisits|you have|you bring|we are looking for)"
)
_ESSENTIAL = re.compile(r"(?i)essential|imprescindible|required|must|obligatori|\bminimum\b|mínim")

_MATCH_TEXT = {
    "en": {
        "met": "Your profile shows this.",
        "partial": "Related experience, but less than asked.",
        "missing": "Nothing in your verified profile shows this yet.",
        "summary_good": "Good fit: you meet most of what this job asks for.",
        "summary_mid": "Partial fit: you meet some requirements, with gaps to check.",
        "summary_low": "Weak fit: key requirements are missing from your profile.",
    },
    "es": {
        "met": "Tu perfil lo demuestra.",
        "partial": "Experiencia relacionada, pero menos de lo pedido.",
        "missing": "Nada en tu perfil verificado lo demuestra todavía.",
        "summary_good": "Buen encaje: cumples la mayoría de lo que pide la oferta.",
        "summary_mid": "Encaje parcial: cumples algunos requisitos, con carencias que revisar.",
        "summary_low": "Encaje bajo: faltan requisitos clave en tu perfil.",
    },
    "ca": {
        "met": "El teu perfil ho demostra.",
        "partial": "Experiència relacionada, però menys del que es demana.",
        "missing": "Res del teu perfil verificat ho demostra encara.",
        "summary_good": "Bon encaix: compleixes la majoria del que demana l'oferta.",
        "summary_mid": "Encaix parcial: compleixes alguns requisits, amb mancances a revisar.",
        "summary_low": "Encaix baix: falten requisits clau al teu perfil.",
    },
}


def _requirements(description: str) -> list[str]:
    lines = description.splitlines()
    reqs, in_section = [], False
    for ln in lines:
        s = ln.strip()
        if _REQ_HEADER.match(s):
            in_section = True
            continue
        if s.startswith(("-", "•", "*")):
            if in_section or len(reqs) < 8:
                reqs.append(s.lstrip("-•* ").strip())
        elif in_section and s and not s.startswith(("-", "•")) and reqs:
            in_section = False
    return reqs[:8]


def match_score(user: str) -> dict:
    lang = unwrap(user, "reply_language", "en")
    lang = lang if lang in _MATCH_TEXT else "en"
    t = _MATCH_TEXT[lang]
    facts = unwrap(user, "candidate_facts", []) or []
    job = unwrap(user, "job", {}) or {}
    reqs = _requirements(job.get("description", "")) or [job.get("title", "")]
    out, points, weight = [], 0.0, 0.0
    lang_facts = [f for f in facts if f.get("type") == "language"]
    for r in reqs:
        essential = bool(_ESSENTIAL.search(r))
        wanted_langs = _lang_names(r)
        ids, status = [], "missing"
        if wanted_langs:
            hits = [f for f in lang_facts if _lang_names(f.get("title", "")) & wanted_langs]
            if hits:
                ids, status = [f["id"] for f in hits], "met"
        else:
            hits = _best_facts(r, facts)
            if hits:
                ids, status = [f["id"] for f in hits], "met"
                m = re.search(r"(\d+)\s*\+?\s*(years|años|anys)", r.lower())
                if m:
                    roles = [f for f in hits if f.get("type") == "role"]
                    total = sum(_years(f) for f in roles)
                    if total < int(m.group(1)):
                        status = "partial"
        w = 2.0 if essential else 1.0
        weight += w
        points += w * {"met": 1.0, "partial": 0.5, "missing": 0.0}[status]
        out.append(
            {
                "requirement": r,
                "essential": essential,
                "status": status,
                "explanation": t[status],
                "fact_ids": ids,
            }
        )
    score = round(100 * points / weight) if weight else 50
    summary = (
        t["summary_good"] if score >= 70 else t["summary_mid"] if score >= 45 else t["summary_low"]
    )
    return {"score": score, "summary": summary, "requirements": out, "deal_breakers": []}


# --- document.write -----------------------------------------------------------------

_DOC_TEXT = {
    "en": {
        "s1": "Experienced {role} at {org}.",
        "s1_noorg": "Experienced {role}.",
        "skills": "Skills include {skills}.",
        "p1": "I am applying for this position because my experience as {role} at {org} matches what you are looking for.",
        "p3": "I would welcome the chance to discuss how my work as {role} could help.",
    },
    "es": {
        "s1": "Experiencia como {role} en {org}.",
        "s1_noorg": "Experiencia como {role}.",
        "skills": "Competencias principales: {skills}.",
        "p1": "Presento mi candidatura para este puesto porque mi experiencia como {role} en {org} coincide con lo que buscáis.",
        "p3": "Me gustaría tener la oportunidad de hablar de cómo mi trabajo como {role} podría ayudar.",
    },
    "ca": {
        "s1": "Experiència com a {role} a {org}.",
        "s1_noorg": "Experiència com a {role}.",
        "skills": "Competències principals: {skills}.",
        "p1": "Presento la meva candidatura per a aquest lloc perquè la meva experiència com a {role} a {org} encaixa amb el que busqueu.",
        "p3": "M'agradaria tenir l'oportunitat de parlar de com el meu treball com a {role} podria ajudar.",
    },
}


def _sent(text: str, *facts: dict) -> dict:
    return {"text": text, "fact_ids": [f["id"] for f in facts]}


def document_write(user: str) -> dict:
    lang = unwrap(user, "document_language", "en")
    lang = lang if lang in _DOC_TEXT else "en"
    t = _DOC_TEXT[lang]
    facts = unwrap(user, "candidate_facts", []) or []
    job = unwrap(user, "job", {}) or {}
    job_text = f"{job.get('title', '')} {job.get('description', '')}"
    by_type: dict[str, list[dict]] = {}
    for f in facts:
        by_type.setdefault(f["type"], []).append(f)
    roles = by_type.get("role", [])
    relevant = _best_facts(job_text, roles, limit=5) or roles[:3]
    roles_sorted = [r for r in roles if r in relevant][:5]
    lead = roles_sorted[0] if roles_sorted else None
    skills = sorted(
        by_type.get("skill", []), key=lambda f: -len(_content(f["title"]) & _content(job_text))
    )

    summary = []
    if lead:
        fmt = t["s1"] if lead.get("organisation") else t["s1_noorg"]
        summary.append(
            _sent(fmt.format(role=lead["title"], org=lead.get("organisation", "")), lead)
        )
    if skills:
        summary.append(
            _sent(t["skills"].format(skills=", ".join(s["title"] for s in skills[:4])), *skills[:4])
        )

    sections = []
    for role in roles_sorted:
        bullets = []
        if role.get("description"):
            bullets.append(_sent(role["description"], role))
        for ach in [f for f in by_type.get("achievement", []) if f.get("part_of") == role["id"]][
            :3
        ]:
            bullets.append(_sent(ach["title"], ach))
        sections.append({"role_id": role["id"], "bullets": bullets})

    letter = []
    if lead:
        p1 = t["p1"].format(role=lead["title"], org=lead.get("organisation") or "")
        letter.append({"sentences": [_sent(p1, lead)]})
        examples = [f for f in by_type.get("achievement", [])][:2]
        if lead.get("description"):
            examples = [lead] + examples
        if examples:
            letter.append(
                {"sentences": [_sent(e.get("description") or e["title"], e) for e in examples[:3]]}
            )
        letter.append({"sentences": [_sent(t["p3"].format(role=lead["title"]), lead)]})

    return {
        "cv": {
            "summary": summary,
            "roles": sections,
            "education_ids": [f["id"] for f in by_type.get("education", [])],
            "certification_ids": [f["id"] for f in by_type.get("certification", [])],
            "skill_ids": [f["id"] for f in skills[:12]],
            "language_ids": [f["id"] for f in by_type.get("language", [])],
        },
        "letter": letter,
    }


# --- claim.check --------------------------------------------------------------------


def claim_check(user: str) -> dict:
    facts = unwrap(user, "facts", []) or []
    sentences = unwrap(user, "sentences", []) or []
    verdicts = []
    for item in sentences:
        text = item.get("text", "")
        want = _content(text)
        support = [f for f in facts if want & _content(_fact_text(f))]
        covered = set().union(*(_content(_fact_text(f)) for f in support)) if support else set()
        coverage = len(want & covered) / len(want) if want else 0.0
        ok = bool(support) and coverage >= 0.6
        missing = sorted(want - covered)
        verdicts.append(
            {
                "n": item.get("n"),
                "fact_ids": [f["id"] for f in support[:4]],
                "supported": ok,
                "unsupported_part": None if ok else (", ".join(missing[:5]) or text[:80]),
            }
        )
    return {"verdicts": verdicts}


# --- screening.answer ---------------------------------------------------------------

_ANS_TEXT = {
    "en": {
        "role": "My most relevant experience is my work as {role} at {org}.",
        "skills": "My main strengths include {skills}.",
        "ach": "One achievement I am proud of: {ach}.",
    },
    "es": {
        "role": "Mi experiencia más relevante es mi trabajo como {role} en {org}.",
        "skills": "Mis fortalezas principales incluyen {skills}.",
        "ach": "Un logro del que me siento orgulloso u orgullosa: {ach}.",
    },
    "ca": {
        "role": "La meva experiència més rellevant és el meu treball com a {role} a {org}.",
        "skills": "Els meus punts forts principals inclouen {skills}.",
        "ach": "Un èxit del qual estic orgullós o orgullosa: {ach}.",
    },
}


def screening_answer(user: str) -> dict:
    lang = unwrap(user, "answer_language", "en")
    lang = lang if lang in _ANS_TEXT else "en"
    t = _ANS_TEXT[lang]
    facts = unwrap(user, "candidate_facts", []) or []
    job = unwrap(user, "job", {}) or {}
    questions = unwrap(user, "questions", []) or []
    roles = [f for f in facts if f["type"] == "role"]
    lead = (
        _best_facts(job.get("description", "") + job.get("title", ""), roles, 1)
        or roles[:1]
        or [None]
    )[0]
    skills = [f for f in facts if f["type"] == "skill"][:4]
    achs = [f for f in facts if f["type"] == "achievement"]
    answers = []
    for q in questions:
        text = strip_accents(q.get("question", "").lower())
        n = q.get("n")
        if re.search(r"strength|fortalez|punts forts|skill|competenc", text) and skills:
            answers.append(
                {
                    "n": n,
                    "can_answer": True,
                    "answer": t["skills"].format(skills=", ".join(s["title"] for s in skills)),
                    "fact_ids": [s["id"] for s in skills],
                }
            )
        elif re.search(r"achiev|logro|exit|proud|orgull", text) and achs:
            answers.append(
                {
                    "n": n,
                    "can_answer": True,
                    "answer": t["ach"].format(ach=achs[0]["title"].rstrip(".")),
                    "fact_ids": [achs[0]["id"]],
                }
            )
        elif re.search(r"why|por que|per que|experience|experiencia|interes", text) and lead:
            answers.append(
                {
                    "n": n,
                    "can_answer": True,
                    "answer": t["role"].format(
                        role=lead["title"], org=lead.get("organisation") or ""
                    ),
                    "fact_ids": [lead["id"]],
                }
            )
        else:
            answers.append({"n": n, "can_answer": False, "answer": "", "fact_ids": []})
    return {"answers": answers}


# --- email.classify and email.reply -------------------------------------------------

_EMAIL_RULES = [
    (
        "rejection",
        r"not to move forward|not move forward|unfortunately|regret|no seguir|"
        r"lamentablemente|no continuar|no hem seleccionat|no avançar",
    ),
    (
        "interview_invite",
        r"interview|entrevista|video call|videollamada|schedule a call|"
        r"times that suit",
    ),
    (
        "information_request",
        r"could you (tell|send|share)|please send|references|referencias|"
        r"podr[ií]as (enviar|indicar)|necesitamos que|ens podries",
    ),
    (
        "acknowledgement",
        r"received your application|thank you for applying|thanks for applying|"
        r"hemos recibido|gracias por (tu|su) candidatura|hem rebut",
    ),
    (
        "recruiter_outreach",
        r"recruiter|caught my eye|open to a chat|your profile|tu perfil|"
        r"el teu perfil",
    ),
]


def email_classify(user: str) -> dict:
    email = unwrap(user, "email", {}) or {}
    tracked = unwrap(user, "tracked_applications", []) or []
    text = strip_accents(f"{email.get('subject', '')} {email.get('body', '')}".lower())
    category = "other"
    for name, pattern in _EMAIL_RULES:
        if re.search(pattern, text):
            category = name
            break
    sender = strip_accents(f"{email.get('from', '')} {email.get('subject', '')}".lower())
    app_id = None
    for t in tracked:
        name = strip_accents(t["company"].lower()).split(" (")[0]
        if name and name in sender:
            app_id = t["id"]
            break
    return {"category": category, "application_id": app_id, "company": None}


_REPLIES = {
    "en": {
        "interview_invite": "Hello,\n\nThank you for the invitation. I would be glad to attend the "
        "interview. I am available on [your available days and times].\n\nKind regards,\n[your name]",
        "information_request": "Hello,\n\nThank you for your message. [Answer their question here, "
        "using your profile.] I am happy to provide anything else you need.\n\nKind regards,\n[your name]",
    },
    "es": {
        "interview_invite": "Hola:\n\nGracias por la invitación. Estaré encantado/a de hacer la "
        "entrevista. Tengo disponibilidad [tus días y horas disponibles].\n\nUn saludo,\n[tu nombre]",
        "information_request": "Hola:\n\nGracias por tu mensaje. [Responde aquí a su pregunta, "
        "con datos de tu perfil.] Quedo a tu disposición para lo que necesites.\n\nUn saludo,\n[tu nombre]",
    },
    "ca": {
        "interview_invite": "Hola,\n\nGràcies per la invitació. Estaré encantat/da de fer "
        "l'entrevista. Tinc disponibilitat [els teus dies i hores disponibles].\n\nSalutacions,\n[el teu nom]",
        "information_request": "Hola,\n\nGràcies pel teu missatge. [Respon aquí la seva pregunta, "
        "amb dades del teu perfil.] Resto a la teva disposició.\n\nSalutacions,\n[el teu nom]",
    },
}


def email_reply(user: str) -> dict:
    email = unwrap(user, "email", {}) or {}
    category = unwrap(user, "category", "interview_invite")
    lang = detect_language(f"{email.get('subject', '')} {email.get('body', '')}") or "en"
    templates = _REPLIES.get(lang, _REPLIES["en"])
    return {"reply": templates.get(category, templates["information_request"])}


RESPONDERS = {
    "job.parse": job_parse,
    "match.score": match_score,
    "document.write": document_write,
    "claim.check": claim_check,
    "screening.answer": screening_answer,
    "email.classify": email_classify,
    "email.reply": email_reply,
}
