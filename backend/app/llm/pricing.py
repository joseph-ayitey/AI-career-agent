"""Per-model token prices, loaded from a JSON file we maintain by hand.

Prices are deliberately not hardcoded: they change, and a wrong number in code is worse
than a missing one. If a model has no price, cost is logged as NULL and a warning is
emitted, so gaps are visible in the audit log rather than silently wrong.

File format (USD per million tokens); keys starting with "_" are notes and ignored:
    {"_source": "...", "some-model-id": {"input_per_mtok": 1.0, "output_per_mtok": 5.0}}
"""

import json
import logging
from decimal import Decimal
from pathlib import Path

log = logging.getLogger(__name__)


class Pricing:
    def __init__(self, table: dict[str, dict[str, float]] | None = None) -> None:
        self.table = {
            model: {k: Decimal(str(v)) for k, v in prices.items()}
            for model, prices in (table or {}).items()
            if not model.startswith("_")  # "_source" and similar notes
        }

    @classmethod
    def from_file(cls, path: str | None) -> "Pricing":
        if not path:
            return cls()
        return cls(json.loads(Path(path).read_text()))

    def cost(self, model: str, input_tokens: int, output_tokens: int) -> Decimal | None:
        prices = self.table.get(model)
        if prices is None:
            log.warning("No price configured for model %s; cost logged as NULL", model)
            return None
        million = Decimal(1_000_000)
        return (
            Decimal(input_tokens) * prices["input_per_mtok"] / million
            + Decimal(output_tokens) * prices["output_per_mtok"] / million
        ).quantize(Decimal("0.000001"))
