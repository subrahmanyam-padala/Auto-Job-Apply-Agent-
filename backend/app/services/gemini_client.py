from collections.abc import Iterator
from contextlib import contextmanager

import httpx
from google import genai
from google.genai import types


@contextmanager
def gemini_client(api_key: str, transport: httpx.BaseTransport | None = None) -> Iterator[genai.Client]:
    with httpx.Client(timeout=12, transport=transport) as http_client:
        options = types.HttpOptions(
            timeout=12000, httpx_client=http_client, retry_options=types.HttpRetryOptions(attempts=1),
        )
        with genai.Client(api_key=api_key, http_options=options) as client:
            yield client
