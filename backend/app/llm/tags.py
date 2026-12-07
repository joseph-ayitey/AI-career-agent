"""Structured data inside prompts.

Services put the data a prompt needs in tagged JSON blocks, e.g.
<profile_facts>[...]</profile_facts>. The model reads them easily, and the demo
provider can read them back to answer without a real model.
"""

import json
import re
from typing import Any


def wrap(tag: str, data: Any) -> str:
    return f"<{tag}>\n{json.dumps(data, ensure_ascii=False, indent=1, default=str)}\n</{tag}>"


def unwrap(text: str, tag: str, default: Any = None) -> Any:
    match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, re.DOTALL)
    if not match:
        return default
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return match.group(1)
