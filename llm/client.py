from __future__ import annotations
import json
import re
import logging

import requests

log = logging.getLogger(__name__)


class LLMClient:
    def __init__(self, host: str, port: int, model: str):
        self.url = f"http://{host}:{port}/v1/chat/completions"
        self.model = model

    def chat(self, system: str, user: str, temperature: float = 0.2) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "stream": False,
            "think": False,
        }
        log.debug("Sending request to LLM at %s", self.url)
        resp = requests.post(self.url, json=payload, timeout=300)
        if not resp.ok:
            try:
                body = resp.json()
                msg = body.get("error", {}).get("message") or str(body)
            except Exception:
                msg = resp.text[:300]
            raise RuntimeError(f"LLM {resp.status_code}: {msg}")
        return resp.json()["choices"][0]["message"]["content"]

    def chat_json(self, system: str, user: str, temperature: float = 0.2) -> dict:
        raw = self.chat(system, user, temperature)

        # Direct parse
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass

        # Strip markdown code fences
        match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
        if match:
            return json.loads(match.group(1))

        # Last resort: find any JSON object in the output
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            return json.loads(match.group(0))

        raise ValueError(f"No valid JSON in LLM response: {raw[:300]}")

    def health_check(self) -> bool:
        try:
            resp = requests.get(
                f"{self.url.rsplit('/v1', 1)[0]}/v1/models",
                timeout=5,
            )
            return resp.status_code == 200
        except Exception:
            return False
