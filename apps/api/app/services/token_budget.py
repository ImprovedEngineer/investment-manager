"""Provider token counts with a conservative offline fallback, never a paid retry."""

import json
import math
from openai.lib._parsing._responses import type_to_text_format_param


def estimate_tokens(body, schema, instructions, policy, client, web=False):
    fallback = len(body.encode()) + len(instructions.encode()) + len(json.dumps(schema.model_json_schema()).encode()) + 4096
    counter = getattr(getattr(getattr(client, "responses", None), "input_tokens", None), "count", None)
    if counter is None:
        return fallback, "BYTE_UPPER_BOUND"
    try:
        result = counter(
            model=policy.model, input=body, instructions=instructions,
            reasoning={"effort": policy.reasoning_effort},
            text={"format": type_to_text_format_param(schema)},
            tools=[dict(type="web_search", search_context_size="medium")] if web else [],
            truncation="disabled", timeout=30,
        )
        tokens = result.input_tokens
        if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens <= 0:
            raise ValueError("Invalid token count")
        return math.ceil(tokens * 1.10) + 2048, "PROVIDER_COUNT_PLUS_MARGIN"
    except Exception:
        # No generation request has been made. Do not lower a reservation on an
        # unavailable/unsupported counting service, and never log credentials.
        return fallback, "BYTE_UPPER_BOUND"
