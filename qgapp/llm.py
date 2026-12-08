"""Thin client for the local FreeLLMAPI hub (OpenAI-compatible, http://localhost:3001/v1)."""
from __future__ import annotations

import base64
import io
import json
import logging
import re
import time
from pathlib import Path

from openai import APIConnectionError, APIStatusError, APITimeoutError, AuthenticationError, OpenAI
from PIL import Image

log = logging.getLogger(__name__)
THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)


class LLMError(Exception):
    pass


def image_bytes(path: Path | str, max_side: int = 1600) -> bytes:
    """Load any image file as PNG bytes, downscaled so the longest side is <= max_side."""
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        return buf.getvalue()


def data_url(b: bytes) -> str:
    mime = "image/png" if b[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(b).decode('ascii')}"


def parse_json(text: str):
    """Pull the first JSON object/array out of a model reply (handles ``` fences, chatter, trailing commas)."""
    t = THINK_RE.sub("", text).strip()
    starts = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON found in reply")
    start = min(starts)
    end = t.rfind("}" if t[start] == "{" else "]")
    if end <= start:
        raise ValueError("unterminated JSON in reply")
    s = t[start:end + 1]
    for candidate in (s, re.sub(r",\s*([}\]])", r"\1", s)):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise ValueError("reply is not valid JSON")


class LLM:
    def __init__(self, base_url: str, api_key: str = "", model: str = "auto",
                 vision_model: str = "auto", timeout: float = 150):
        self.base_url = base_url
        self.model = model or "auto"
        self.vision_model = vision_model or "auto"
        self.failures = 0   # calls that gave up (callers may carry on without them)
        self.client = OpenAI(base_url=base_url, api_key=api_key or "no-key",
                             timeout=timeout, max_retries=0)

    def check(self) -> tuple[str, str]:
        """Returns (state, message); state is 'ok', 'busy' (reachable but slow) or 'error'."""
        try:
            # a 1-token chat: /v1/models can answer even when chat would be refused
            self.client.chat.completions.create(model=self.model, max_tokens=1,
                                                messages=[{"role": "user", "content": "hi"}])
            return "ok", "Connected"
        except AuthenticationError:
            return "error", ("The hub rejected the API key. Paste the unified key "
                             "from the hub dashboard → Keys into Settings.")
        except APITimeoutError:  # must come before APIConnectionError (it is a subclass)
            return "busy", ("Hub is reachable but slow to answer. Its providers may be rate-limited; "
                            "generation will still try.")
        except APIConnectionError:
            return "error", f"Cannot reach {self.base_url}. Is the hub's Docker container running?"
        except APIStatusError as e:
            if e.status_code in (429, 502, 503, 504):
                return "busy", f"Hub is up, but its models are busy right now ({e.status_code}). Try again shortly."
            return "error", f"Hub answered {e.status_code}: {e.message}"
        except Exception as e:  # noqa: BLE001
            return "error", f"Hub check failed: {e}"

    def chat(self, system: str, user: str, images: list[bytes] | tuple = (),
             temperature: float = 0.4, retries: int = 3) -> str:
        if images:
            content: object = [{"type": "text", "text": user}] + [
                {"type": "image_url", "image_url": {"url": data_url(b)}} for b in images]
        else:
            content = user
        messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
        model = self.vision_model if images else self.model
        last: Exception | None = None
        for attempt in range(retries):
            try:
                r = self.client.chat.completions.create(model=model, messages=messages,
                                                        temperature=temperature)
                text = THINK_RE.sub("", r.choices[0].message.content or "").strip()
                if text:
                    return text
                last = LLMError("empty reply")
            except AuthenticationError as e:
                self.failures += 1
                raise LLMError("The hub rejected the API key. Set the hub's unified key in Settings.") from e
            except APIStatusError as e:
                if e.status_code == 422:
                    raise LLMError(f"Hub refused the request: {e.message} "
                                   "(for pictures, enable a vision model in the hub).") from e
                last = e
            except APIConnectionError as e:
                last = e
            log.warning("LLM attempt %s failed: %s", attempt + 1, last)
            time.sleep(2 * (attempt + 1))
        self.failures += 1
        raise LLMError(f"LLM call failed after {retries} attempts: {last}")

    def chat_json(self, system: str, user: str, images: list[bytes] | tuple = (),
                  temperature: float = 0.4, retries: int = 2):
        last: Exception | None = None
        for _ in range(retries):
            text = self.chat(system, user, images, temperature)
            try:
                return parse_json(text)
            except ValueError as e:
                last = e
                log.warning("Bad JSON from model: %s … %s", e, text[:300])
                user += "\n\nIMPORTANT: reply with valid JSON only — no explanation, no code fences."
        self.failures += 1
        raise LLMError(f"The model did not return valid JSON ({last}). Try again.")
