from app.jobs.adapters.adzuna import AdzunaAdapter
from app.jobs.adapters.ashby import AshbyAdapter
from app.jobs.adapters.base import Adapter, PoliteClient, RawJob, SourceError
from app.jobs.adapters.demo import DemoAdapter
from app.jobs.adapters.greenhouse import GreenhouseAdapter
from app.jobs.adapters.lever import LeverAdapter

# InfoJobs is not here yet: the spec asks to check its current access terms first.
ADAPTERS: dict[str, Adapter] = {
    a.kind: a
    for a in (GreenhouseAdapter(), LeverAdapter(), AshbyAdapter(), AdzunaAdapter(), DemoAdapter())
}

__all__ = ["ADAPTERS", "Adapter", "PoliteClient", "RawJob", "SourceError"]
