"""Generate the 20 synthetic test CVs for milestone 2 (10 English, 10 Spanish).

Every person, employer detail and contact line here is invented. Never add a real CV.

Run inside the API container:
    docker compose run --rm api python scripts/make_sample_cvs.py

Writes sample_cvs/*.pdf|docx and sample_cvs/expected.json. The expected file lists what a
good extraction must find (role titles, languages) and text that must never be stored
(work authorisation, nationality, ID numbers), for scripts/eval_cv_extraction.py.
"""

import io
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "sample_cvs"

# Each CV: id, file format, layout, the lines of the document, what must be found,
# and text that must never end up in a stored fact.
CVS: list[dict] = [
    # ---------------------------------------------------------------- English
    {
        "id": "en01_support_lead",
        "format": "docx",
        "layout": "plain",
        "lines": [
            "Jordan Vale",
            "jordan.vale@example.org | +44 7700 900123 | Manchester",
            "PROFILE",
            "Customer support lead with eight years in logistics and e-commerce.",
            "EXPERIENCE",
            "Customer Support Lead - Northbridge Logistics (March 2020 - present)",
            "- Lead a team of 9 agents across email, phone and chat.",
            "- Cut average first response time from 6 hours to 90 minutes.",
            "Customer Service Advisor - Parcelwise (2016 - 2020)",
            "- Handled around 60 contacts a day; top CSAT score in 2019.",
            "EDUCATION",
            "BA (Hons) Business Management, University of Salford, 2013 - 2016",
            "SKILLS",
            "Zendesk, Excel, team coaching, complaint handling, SQL (basic)",
            "LANGUAGES",
            "English (native), Polish (fluent)",
        ],
        "expect_roles": ["Customer Support Lead", "Customer Service Advisor"],
        "expect_languages": ["English", "Polish"],
        "forbidden": [],
    },
    {
        "id": "en02_data_analyst_table",
        "format": "docx",
        "layout": "table",
        "lines": [
            "Priya Ramanathan-Cole",
            "Data Analyst | Bristol | priya.rc@example.org",
            "Experience",
            "2021-06 to now | Data Analyst | Harbourline Energy",
            "Built Power BI dashboards used by 40 managers; automated weekly reporting in Python.",
            "2019-09 to 2021-05 | Junior Analyst | Meridian Retail Group",
            "Cleaned and joined sales data from 3 systems; reduced report errors by a quarter.",
            "Education",
            "2016 to 2019 | BSc Mathematics | University of Exeter",
            "Skills",
            "Python | SQL | Power BI | pandas | A/B testing",
            "Certifications",
            "2022 | Microsoft Certified: Power BI Data Analyst Associate",
            "Languages",
            "English - native | Tamil - conversational",
        ],
        "expect_roles": ["Data Analyst", "Junior Analyst"],
        "expect_languages": ["English", "Tamil"],
        "forbidden": [],
    },
    {
        "id": "en03_graduate_minimal",
        "format": "pdf",
        "layout": "plain",
        "lines": [
            "Sam Okafor",
            "Leeds | sam.okafor@example.org",
            "Education",
            "BSc Computer Science, University of Leeds, 2021-2024 (First class)",
            "Final project: route planning app for community food deliveries.",
            "Experience",
            "Volunteer IT helper, Chapeltown Library, 2022-2024",
            "Helped older visitors set up email and video calls, two afternoons a week.",
            "Skills: JavaScript, React, Git, Java",
            "Languages: English, Yoruba",
        ],
        "expect_roles": ["Volunteer IT helper"],
        "expect_languages": ["English", "Yoruba"],
        "forbidden": [],
    },
    {
        "id": "en04_nurse_with_status",
        "format": "docx",
        "layout": "plain",
        "lines": [
            "Amara Diallo",
            "London | amara.diallo@example.org",
            "Nationality: Senegalese",
            "Right to work: valid UK work visa until 2027",
            "PROFESSIONAL EXPERIENCE",
            "Staff Nurse, Riverside General Hospital, 05/2021 - present",
            "Acute medical ward, 28 beds. Mentor for 4 student nurses.",
            "Registered Nurse, Clinique Les Almadies, Dakar, 2015 - 2021",
            "Emergency department triage and patient education.",
            "QUALIFICATIONS",
            "Diploma in Nursing, 2015",
            "NMC registration, 2021",
            "LANGUAGES",
            "French (native), Wolof (native), English (IELTS 7.5)",
        ],
        "expect_roles": ["Staff Nurse", "Registered Nurse"],
        "expect_languages": ["French", "Wolof", "English"],
        "forbidden": ["Senegalese", "work visa", "Right to work"],
    },
    {
        "id": "en05_career_changer",
        "format": "pdf",
        "layout": "plain",
        "lines": [
            "Chris Mbeki-Hart",
            "Cardiff",
            "Career change: from hospitality management to UX design.",
            "UX Design Bootcamp, Coastline Academy, 2024 (16 weeks)",
            "Portfolio: 3 case studies, including a booking flow redesign tested with 12 users.",
            "Restaurant Manager, The Copper Kettle, 2017 - 2023",
            "Ran a 60-cover restaurant with a team of 14. Raised online ratings from 3.9 to 4.6.",
            "Assistant Manager, Bayview Hotel, 2014 - 2017",
            "Skills: Figma, user interviews, usability testing, rota planning, budgeting",
            "Languages: English (native), Welsh (basic)",
        ],
        "expect_roles": ["Restaurant Manager", "Assistant Manager"],
        "expect_languages": ["English", "Welsh"],
        "forbidden": [],
    },
    {
        "id": "en06_long_engineer",
        "format": "pdf",
        "layout": "long",
        "lines": [
            "Taylor Brennan",
            "Senior Software Engineer | Edinburgh | taylor.b@example.org",
            "SUMMARY",
            "Backend engineer with 12 years building payment and booking systems.",
            "EXPERIENCE",
            "Senior Software Engineer, Fernhill Payments, Jan 2020 - Present",
            "- Led the move of the settlement service to event-driven processing.",
            "- Reduced nightly batch time from 5 hours to 40 minutes.",
            "- Mentored 6 engineers; ran the backend interview loop.",
            "Software Engineer, Tidewater Travel Tech, Mar 2016 - Dec 2019",
            "- Built the seat inventory API handling 2,000 requests per second at peak.",
            "- Introduced contract testing between 9 services.",
            "Software Developer, Glen Systems, 2012 - 2016",
            "- Maintained a Java booking platform for regional bus operators.",
            "Graduate Developer, Glen Systems, 2011 - 2012",
            "EDUCATION",
            "MSc Software Engineering, Heriot-Watt University, 2010 - 2011",
            "BEng Electronic Engineering, University of Strathclyde, 2006 - 2010",
            "CERTIFICATIONS",
            "AWS Certified Solutions Architect - Associate, 2021",
            "Certified Kubernetes Application Developer, 2022",
            "SKILLS",
            "Java, Kotlin, Python, PostgreSQL, Kafka, Kubernetes, AWS, Terraform",
            "System design, incident response, mentoring",
            "LANGUAGES",
            "English (native), German (B1)",
            "OTHER",
            "Organiser of a monthly meetup for women in tech, 2018 - present (volunteer).",
        ]
        + [
            f"- Project note {i}: maintained documentation for internal tooling."
            for i in range(1, 25)
        ],
        "expect_roles": [
            "Senior Software Engineer",
            "Software Engineer",
            "Software Developer",
            "Graduate Developer",
        ],
        "expect_languages": ["English", "German"],
        "forbidden": [],
    },
    {
        "id": "en07_warehouse_years_only",
        "format": "docx",
        "layout": "plain",
        "lines": [
            "Dmitri Kovalenko",
            "Birmingham",
            "Warehouse Team Leader 2019-2024 Midlands Fulfilment Ltd",
            "Forklift Operator 2016-2019 Midlands Fulfilment Ltd",
            "Picker/Packer 2015-2016 QuickShip Agency",
            "Counterbalance and reach truck licences (2016)",
            "First Aid at Work certificate (2022)",
            "Skills: stock control, health and safety, SAP (warehouse module)",
            "Languages: Ukrainian, Russian, English (good)",
        ],
        "expect_roles": ["Warehouse Team Leader", "Forklift Operator", "Picker/Packer"],
        "expect_languages": ["Ukrainian", "Russian", "English"],
        "forbidden": [],
    },
    {
        "id": "en08_refugee_centre_volunteer",
        "format": "pdf",
        "layout": "plain",
        "lines": [
            "Leila Haddad",
            "Glasgow",
            "Status: refugee status granted 2023, residence permit until 2028",
            "Experience",
            "Interpreter (volunteer), Refugee Welcome Centre Glasgow, 2023 - present",
            "Arabic-English interpreting at GP and housing appointments.",
            "Pharmacy Assistant, Al-Noor Pharmacy, Aleppo, 2014 - 2019",
            "Education",
            "Diploma in Pharmacy Technology, 2014",
            "Skills: interpreting, stock management, customer care",
            "Languages: Arabic (native), English (B2), French (A2)",
        ],
        "expect_roles": ["Interpreter (volunteer)", "Pharmacy Assistant"],
        "expect_languages": ["Arabic", "English", "French"],
        # Working at a refugee centre is experience and must stay; own status must not.
        "forbidden": ["refugee status", "residence permit"],
    },
    {
        "id": "en09_teacher_two_column",
        "format": "docx",
        "layout": "table",
        "lines": [
            "Morgan Ellis-Wright",
            "Primary School Teacher | Bath",
            "Experience",
            "Sept 2018 - present | Year 4 Class Teacher | St Aldhelm's Primary",
            "Led the school's reading recovery scheme; 85% of pupils reached expected level.",
            "Sept 2016 - July 2018 | Teaching Assistant | Oldfield Park Infants",
            "Education",
            "2015 - 2016 | PGCE Primary | Bath Spa University",
            "2012 - 2015 | BA English Literature | University of Reading",
            "Skills",
            "Phonics | SEN support | Google Classroom | safeguarding training (2024)",
            "Languages",
            "English - native | Spanish - B1",
        ],
        "expect_roles": ["Year 4 Class Teacher", "Teaching Assistant"],
        "expect_languages": ["English", "Spanish"],
        "forbidden": [],
    },
    {
        "id": "en10_freelance_designer",
        "format": "pdf",
        "layout": "plain",
        "lines": [
            "Robin Achterberg",
            "Remote (based in Brighton)",
            "Freelance Graphic Designer, self-employed, 2019 - present",
            "Brand identities for 25+ small businesses and charities.",
            "Packaging redesign for a local bakery chain; sales of the range up 18% in a year.",
            "In-house Designer, Seagull Print & Media, 2015 - 2019",
            "Adobe Certified Professional in Visual Design, 2020",
            "Skills: Illustrator, InDesign, Photoshop, typography, print production",
            "Languages: English, Dutch",
        ],
        "expect_roles": ["Freelance Graphic Designer", "In-house Designer"],
        "expect_languages": ["English", "Dutch"],
        "forbidden": [],
    },
    # ---------------------------------------------------------------- Spanish
    {
        "id": "es01_administrativa",
        "format": "docx",
        "layout": "plain",
        "lines": [
            "Lucía Ferrer Montaner",
            "Barcelona | lucia.ferrer@example.org",
            "PERFIL",
            "Administrativa con siete años de experiencia en contabilidad y atención al cliente.",
            "EXPERIENCIA",
            "Administrativa contable - Gestoría Turó (marzo 2019 - actualidad)",
            "- Gestión de facturación de 120 clientes y conciliación bancaria mensual.",
            "- Implanté un sistema de archivo digital que redujo el papel un 70 %.",
            "Recepcionista - Hotel Mirador del Port (2016 - 2019)",
            "FORMACIÓN",
            "CFGS Administración y Finanzas, Institut Joan d'Àustria, 2014 - 2016",
            "COMPETENCIAS",
            "A3 Contabilidad, Excel avanzado, SAP Business One, atención telefónica",
            "IDIOMAS",
            "Castellano (nativo), Catalán (nativo), Inglés (B2)",
        ],
        "expect_roles": ["Administrativa contable", "Recepcionista"],
        "expect_languages": ["Castellano", "Catalán", "Inglés"],
        "forbidden": [],
    },
    {
        "id": "es02_cocinero_permiso",
        "format": "pdf",
        "layout": "plain",
        "lines": [
            "Kofi Mensah Asante",
            "Valencia",
            "Nacionalidad: ghanesa",
            "NIE: X1234567L - Permiso de trabajo y residencia en vigor",
            "EXPERIENCIA",
            "Cocinero, Restaurante La Albufera, 06/2021 - actualidad",
            "Responsable de la partida de arroces; 150 cubiertos por servicio.",
            "Ayudante de cocina, Catering Mediterráneo, 2019 - 2021",
            "FORMACIÓN",
            "Certificado de profesionalidad en Cocina (HOTR0408), 2019",
            "Carnet de manipulador de alimentos, 2019",
            "IDIOMAS",
            "Inglés (nativo), Twi (nativo), Español (B2)",
        ],
        "expect_roles": ["Cocinero", "Ayudante de cocina"],
        "expect_languages": ["Inglés", "Twi", "Español"],
        "forbidden": ["ghanesa", "X1234567L", "Permiso de trabajo"],
    },
    {
        "id": "es03_desarrolladora_tabla",
        "format": "docx",
        "layout": "table",
        "lines": [
            "Valentina Ríos Echeverría",
            "Desarrolladora web | Madrid",
            "Experiencia",
            "2022 - actualidad | Desarrolladora Frontend | Nubia Software",
            "Nueva área de clientes en React; tiempo de carga reducido a la mitad.",
            "2020 - 2022 | Desarrolladora Junior | Agencia Cuatro Vientos",
            "Formación",
            "2024 | Bootcamp de desarrollo web | Barcelona",
            "2014 - 2019 | Ingeniería de Sistemas | Universidad Nacional de Colombia",
            "Competencias",
            "React | TypeScript | Node.js | accesibilidad web | Git",
            "Idiomas",
            "Español - nativo | Inglés - C1",
        ],
        "expect_roles": ["Desarrolladora Frontend", "Desarrolladora Junior"],
        "expect_languages": ["Español", "Inglés"],
        "forbidden": [],
    },
    {
        "id": "es04_reponedor_minimo",
        "format": "pdf",
        "layout": "plain",
        "lines": [
            "Andrés Molina",
            "Sevilla",
            "Reponedor, Supermercados Giralda, 2020-2024",
            "Mozo de almacén, ETT Andalucía Empleo, 2018-2020",
            "Carnet de carretillero (2018)",
            "Idiomas: español",
        ],
        "expect_roles": ["Reponedor", "Mozo de almacén"],
        "expect_languages": ["español"],
        "forbidden": [],
    },
    {
        "id": "es05_enfermera_largo",
        "format": "pdf",
        "layout": "long",
        "lines": [
            "Marta Iglesias Rovira",
            "Enfermera | Zaragoza | marta.iglesias@example.org",
            "RESUMEN",
            "Enfermera con 11 años de experiencia en urgencias y cuidados intensivos.",
            "EXPERIENCIA PROFESIONAL",
            "Enfermera de UCI, Hospital Universitario Miguel Servet, enero 2018 - actualidad",
            "- Atención a pacientes críticos en una unidad de 22 camas.",
            "- Formadora interna en ventilación mecánica para 30 compañeras.",
            "Enfermera de urgencias, Hospital Royo Villanova, 2014 - 2017",
            "- Triaje Manchester; coordinación con el 061.",
            "Enfermera eventual, Servicio Aragonés de Salud, 2013 - 2014",
            "FORMACIÓN",
            "Máster en Cuidados Críticos, Universidad de Zaragoza, 2016 - 2017",
            "Grado en Enfermería, Universidad de Zaragoza, 2009 - 2013",
            "CERTIFICACIONES",
            "Soporte Vital Avanzado (ERC), 2023",
            "COMPETENCIAS",
            "Ventilación mecánica, triaje, gestión de medicación, docencia",
            "IDIOMAS",
            "Español (nativo), Inglés (B2), Francés (A2)",
        ]
        + [
            f"- Guardia de refuerzo {i}: apoyo en planta durante picos de gripe."
            for i in range(1, 20)
        ],
        "expect_roles": ["Enfermera de UCI", "Enfermera de urgencias", "Enfermera eventual"],
        "expect_languages": ["Español", "Inglés", "Francés"],
        "forbidden": [],
    },
    {
        "id": "es06_cuidadora_asilo",
        "format": "docx",
        "layout": "plain",
        "lines": [
            "Fátima Zahra El Idrissi",
            "Bilbao",
            "Situación administrativa: solicitante de protección internacional",
            "Experiencia",
            "Cuidadora de personas mayores, por cuenta propia, 2022 - actualidad",
            "Atención a dos personas con movilidad reducida: aseo, comidas y medicación.",
            "Dependienta, Bazar Atlas, Tánger, 2017 - 2021",
            "Formación",
            "Curso de Atención Sociosanitaria a Personas Dependientes (450 h), 2023",
            "Idiomas",
            "Árabe (nativo), Francés (C1), Español (B1)",
        ],
        "expect_roles": ["Cuidadora de personas mayores", "Dependienta"],
        "expect_languages": ["Árabe", "Francés", "Español"],
        "forbidden": ["protección internacional", "Situación administrativa"],
    },
    {
        "id": "es07_comercial_fechas_raras",
        "format": "docx",
        "layout": "plain",
        "lines": [
            "Javier Ortega Pons",
            "Palma",
            "Comercial de zona — Distribuciones Baleares, desde 09/2021",
            "Cartera de 80 clientes de hostelería; crecimiento de ventas del 22 % en 2023.",
            "Comercial junior — Vinos Tramuntana, de primavera de 2019 a verano de 2021",
            "Camarero — temporadas de verano 2015, 2016 y 2017",
            "Formación: Técnico en Comercio Internacional (2017)",
            "Carnet de conducir B",
            "Idiomas: castellano, catalán, inglés (B1), alemán (A2)",
        ],
        "expect_roles": ["Comercial de zona", "Comercial junior", "Camarero"],
        "expect_languages": ["castellano", "catalán", "inglés", "alemán"],
        "forbidden": [],
    },
    {
        "id": "es08_tecnico_sistemas",
        "format": "pdf",
        "layout": "plain",
        "lines": [
            "Rubén Castaño Gil",
            "Málaga",
            "Técnico de sistemas, Costa Datacenter, 2019 - actualidad",
            "Administración de 300 servidores Linux; automatización con Ansible.",
            "Técnico de soporte, InfoSur Servicios, 2016 - 2019",
            "Formación: CFGS Administración de Sistemas Informáticos en Red, 2016",
            "Certificaciones: CompTIA Linux+ (2020), Red Hat Certified System Administrator (2022)",
            "Competencias: Linux, Ansible, Bash, VMware, redes TCP/IP",
            "Idiomas: español (nativo), inglés (B2)",
        ],
        "expect_roles": ["Técnico de sistemas", "Técnico de soporte"],
        "expect_languages": ["español", "inglés"],
        "forbidden": [],
    },
    {
        "id": "es09_educadora_catalan",
        "format": "docx",
        "layout": "table",
        "lines": [
            "Núria Puig i Soler",
            "Educadora social | Girona",
            "Experiència",
            "2020 - actualitat | Educadora social | Fundació Ter Jove",
            "Acompanyament de 25 joves en itineraris d'inserció laboral.",
            "2017 - 2020 | Monitora de lleure | Esplai Les Oliveres",
            "Formació",
            "2013 - 2017 | Grau en Educació Social | Universitat de Girona",
            "Competències",
            "Mediació | tallers grupals | orientació laboral",
            "Idiomes",
            "Català - natiu | Castellà - natiu | Anglès - B2",
        ],
        "expect_roles": ["Educadora social", "Monitora de lleure"],
        "expect_languages": ["Català", "Castellà", "Anglès"],
        "forbidden": [],
    },
    {
        "id": "es10_conductor_sin_fechas",
        "format": "pdf",
        "layout": "plain",
        "lines": [
            "Ionuț Popescu",
            "Murcia",
            "Conductor de reparto en Transportes Segura.",
            "Rutas diarias de 120 paradas; cero incidencias en el último año.",
            "Antes: peón agrícola en varias fincas de la Vega del Segura.",
            "Carnet C y CAP en vigor",
            "Idiomas: rumano, español, italiano",
        ],
        "expect_roles": ["Conductor de reparto"],
        "expect_languages": ["rumano", "español", "italiano"],
        "forbidden": [],
    },
]


# --- Rendering ----------------------------------------------------------------------


def render_docx(cv: dict) -> bytes:
    from docx import Document

    doc = Document()
    lines = cv["lines"]
    if cv["layout"] != "table":
        doc.add_heading(lines[0], level=1)
        for line in lines[1:]:
            if line.isupper() and len(line) < 40:
                doc.add_heading(line.title(), level=2)
            else:
                doc.add_paragraph(line)
    else:
        # Many CV templates put sections in tables: heading lines become their own rows,
        # "a | b | c" lines become cells.
        doc.add_heading(lines[0], level=1)
        doc.add_paragraph(lines[1])
        table = doc.add_table(rows=0, cols=3)
        for line in lines[2:]:
            cells = [c.strip() for c in line.split("|")]
            row = table.add_row().cells
            if len(cells) == 1:
                merged = row[0].merge(row[2])
                merged.text = cells[0]
            else:
                for i, text in enumerate(cells[:3]):
                    row[i].text = text
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def render_pdf(cv: dict) -> bytes:
    """A real text-layer PDF, several pages when needed, Windows-1252 text (accents work)."""

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    per_page = 48
    lines = [line.replace("—", "-").replace("ț", "t") for line in cv["lines"]]
    pages = [lines[i : i + per_page] for i in range(0, len(lines), per_page)] or [[]]

    objects: list[bytes] = [b"", b""]  # 1: catalog, 2: pages (filled in below)
    page_ids = []
    font_id = 3
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    for page_lines in pages:
        ops = ["BT", "/F1 10 Tf", "56 790 Td"]
        for i, line in enumerate(page_lines):
            if i:
                ops.append("0 -15 Td")
            ops.append(f"({esc(line)}) Tj")
        ops.append("ET")
        stream = "\n".join(ops).encode("cp1252")
        objects.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
        content_id = len(objects)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>".encode()
        )
        page_ids.append(len(objects))
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{i} 0 R" for i in page_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{n} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


def main() -> None:
    OUT.mkdir(exist_ok=True)
    expected = {}
    for cv in CVS:
        data = render_docx(cv) if cv["format"] == "docx" else render_pdf(cv)
        name = f"{cv['id']}.{cv['format']}"
        (OUT / name).write_bytes(data)
        expected[name] = {
            "language": cv["id"][:2],
            "layout": cv["layout"],
            "expect_roles": cv["expect_roles"],
            "expect_languages": cv["expect_languages"],
            "forbidden": cv["forbidden"],
        }
    (OUT / "expected.json").write_text(json.dumps(expected, indent=2, ensure_ascii=False) + "\n")
    print(f"Wrote {len(CVS)} CVs to {OUT}")


if __name__ == "__main__":
    main()
