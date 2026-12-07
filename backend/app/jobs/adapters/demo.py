"""Invented listings for demo mode and tests. Every company ends in "(demo)"."""

from datetime import UTC, datetime, timedelta

from app.jobs.adapters.base import PoliteClient, RawJob

_D = [
    # id, title, company, location, mode, contract, lang, days_ago, description
    (
        "w1",
        "Warehouse Shift Supervisor",
        "Northport Logistics (demo)",
        "Barcelona",
        "onsite",
        "permanent",
        "en",
        3,
        "We are looking for a shift supervisor for our Zona Franca warehouse.\n\n"
        "Requirements:\n- At least 2 years leading a warehouse team (essential)\n"
        "- Forklift licence (essential)\n- Experience with stock management systems\n"
        "- Spanish at B2 or higher (essential); English is a plus\n\n"
        "You will plan shifts, train new starters and keep picking accuracy high.",
    ),
    (
        "w2",
        "Responsable de turno de almacén",
        "Logística Mediterránea (demo)",
        "L'Hospitalet de Llobregat",
        "onsite",
        "permanent",
        "es",
        5,
        "Buscamos responsable de turno para nuestro centro logístico.\n\nRequisitos:\n"
        "- Experiencia mínima de 2 años coordinando equipos en almacén (imprescindible)\n"
        "- Carnet de carretillero (imprescindible)\n- Manejo de sistemas de gestión de stock\n"
        "- Español fluido\n\nOfrecemos contrato indefinido y formación continua.",
    ),
    (
        "w3",
        "Junior Frontend Developer (React)",
        "Brightloop Studio (demo)",
        "Barcelona",
        "hybrid",
        "permanent",
        "en",
        2,
        "Join our product team building web apps for small businesses.\n\nWhat we need:\n"
        "- JavaScript and React (essential)\n- HTML and CSS\n- A portfolio or bootcamp project\n"
        "- English at B2 for team meetings (essential)\n\nNice to have: TypeScript, testing.\n"
        "Hybrid: 2 days a week in our Poblenou office.",
    ),
    (
        "w4",
        "Desarrollador/a web junior",
        "Codisur Digital (demo)",
        "Remoto (España)",
        "remote",
        "permanent",
        "es",
        8,
        "Buscamos perfil junior para mantener webs de clientes.\n\nRequisitos:\n"
        "- JavaScript (imprescindible)\n- React o similar\n- Ganas de aprender\n"
        "- Español nativo o C1 (imprescindible)\n\nTrabajo 100% remoto desde España.",
    ),
    (
        "w5",
        "Customer Service Agent, Arabic and Spanish",
        "Atlas Travel Group (demo)",
        "Barcelona",
        "hybrid",
        "permanent",
        "en",
        4,
        "Help our customers by phone, chat and email.\n\nRequirements:\n"
        "- Native Arabic (essential)\n- Spanish at C1 (essential)\n- English at B2\n"
        "- Customer service experience\n\nTraining provided. Hybrid after the first month.",
    ),
    (
        "w6",
        "Operations Coordinator",
        "Greenbox Deliveries (demo)",
        "Madrid",
        "onsite",
        "permanent",
        "en",
        6,
        "Coordinate our last-mile delivery operations in Madrid.\n\nRequirements:\n"
        "- 3+ years in logistics operations (essential)\n- Team leadership\n"
        "- Advanced Excel\n- Driving licence (essential)\n- Spanish C1",
    ),
    (
        "w7",
        "Encargado/a de cafetería",
        "Cafés del Born (demo)",
        "Barcelona",
        "onsite",
        "permanent",
        "es",
        10,
        "Buscamos encargado/a para cafetería de especialidad.\n\nRequisitos:\n"
        "- Experiencia en atención al cliente y caja\n- Experiencia liderando equipos pequeños\n"
        "- Carnet de manipulador de alimentos (imprescindible)\n- Español y catalán valorables\n\n"
        "Envía tu CV y carta a feina@cafesdelborn.example",
    ),
    (
        "w8",
        "Data Analyst",
        "Finlytics (demo)",
        "Barcelona",
        "hybrid",
        "permanent",
        "en",
        7,
        "We need a data analyst for our finance team.\n\nRequirements:\n"
        "- Degree in statistics, economics or similar (essential)\n- SQL and Python (essential)\n"
        "- 3 years of experience in analytics (essential)\n- Power BI or Tableau",
    ),
    (
        "w9",
        "Stock Controller (part-time)",
        "Urban Market Foods (demo)",
        "Badalona",
        "onsite",
        "part_time",
        "en",
        12,
        "Part-time stock controller, mornings.\n\nRequirements:\n- Stock management experience\n"
        "- Forklift licence is a plus\n- Basic Spanish",
    ),
    (
        "w10",
        "Frontend Developer (Senior)",
        "Scaleway Labs (demo)",
        "Remote (EU)",
        "remote",
        "permanent",
        "en",
        1,
        "Senior role for an experienced engineer.\n\nRequirements:\n"
        "- 6+ years of professional frontend development (essential)\n- React and TypeScript\n"
        "- Experience leading technical design",
    ),
    (
        "w11",
        "Mozo/a de almacén (temporal)",
        "Logística Mediterránea (demo)",
        "Barcelona",
        "onsite",
        "temporary",
        "es",
        9,
        "Contrato temporal de 3 meses para campaña de Navidad.\n\nRequisitos:\n"
        "- Experiencia en preparación de pedidos\n- Carnet de carretillero valorable\n\n"
        "Candidaturas por correo a rrhh@logisticamediterranea.example",
    ),
    (
        "w12",
        "Volunteer Coordinator",
        "Barri Obert Association (demo)",
        "Barcelona",
        "hybrid",
        "temporary",
        "en",
        15,
        "Coordinate our volunteers and community activities.\n\nRequirements:\n"
        "- Experience coordinating people or volunteers\n- Spanish and English\n"
        "- Arabic is a plus",
    ),
    (
        "old1",
        "Warehouse Operative",
        "Old Listing Co (demo)",
        "Barcelona",
        "onsite",
        "permanent",
        "en",
        120,
        "This listing is old and should be hidden as stale.\n\nRequirements:\n- Picking and packing",
    ),
]


class DemoAdapter:
    """Invented jobs so discovery and matching can be tried with no network or keys."""

    kind = "demo"
    terms = "Invented data, no outside service."
    min_interval = timedelta(seconds=0)
    request_delay_seconds = 0.0

    def fetch(self, config: dict, http: PoliteClient) -> list[RawJob]:
        now = datetime.now(UTC)
        jobs = []
        for ext, title, company, location, mode, contract, lang, days, text in _D:
            jobs.append(
                RawJob(
                    external_id=ext,
                    title=title,
                    company=company,
                    description=text,
                    url=f"https://example.org/demo-jobs/{ext}",
                    apply_url=f"https://example.org/demo-jobs/{ext}/apply",
                    location=location,
                    country="ES",
                    work_mode=mode,
                    contract_type=contract,
                    language=lang,
                    posted_at=now - timedelta(days=days),
                )
            )
        return jobs
