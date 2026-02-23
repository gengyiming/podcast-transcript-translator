import json
import logging
import re
import time
from typing import Callable, Optional

from config import OPENAI_MODEL, ANTHROPIC_MODEL, BATCH_SIZE, MAX_RETRIES

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a professional podcast transcript translator specializing in English to Chinese translation.

Your task:
- Translate each English paragraph into natural, fluent Simplified Chinese.
- Preserve the original meaning, tone, and style.
- Keep technical terms accurate. If a term is commonly known by its English name in Chinese (e.g., "API", "Python", "AI"), keep it in English.
- Maintain the conversational, spoken style of podcasts -- do not make it overly formal.
- Each paragraph must be translated individually. Do not merge or split paragraphs.

Output format:
Respond with a JSON object containing a single key "translations" whose value is an array of objects.
Each object has:
  - "id": the paragraph index (integer, must match the input)
  - "text": the Chinese translation (string)

You MUST translate every paragraph provided. Do not skip any."""

SINGLE_SYSTEM_PROMPT = (
    "You are a professional translator. "
    "Translate the following English text into Simplified Chinese. "
    "Maintain the conversational tone. Output ONLY the translated text."
)


def create_client(provider: str = "openai"):
    """Create an API client for the specified provider."""
    import os
    if provider == "anthropic":
        from anthropic import Anthropic
        api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if api_key:
            return Anthropic(api_key=api_key)
        return Anthropic()
    else:
        from openai import OpenAI
        return OpenAI()


def _parse_json_response(content: str) -> dict:
    """Parse JSON from API response, handling markdown code fences."""
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r'^```(?:json)?\s*\n?', '', content)
        content = re.sub(r'\n?```\s*$', '', content)
    return json.loads(content)


def _call_api(client, provider: str, system: str, user_message: str,
              max_tokens: int = 4096, json_mode: bool = False) -> str:
    """Unified API call for both providers. Returns the text response."""
    if provider == "anthropic":
        response = client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user_message}],
        )
        return response.content[0].text
    else:
        kwargs = {
            "model": OPENAI_MODEL,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_message},
            ],
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        response = client.chat.completions.create(**kwargs)
        return response.choices[0].message.content


def _translate_batch_with_retry(
    client,
    provider: str,
    batch_payload: list[dict],
    previous_context: list[str],
    max_retries: int,
) -> list[dict]:
    """Translate a batch with retries. Returns list of {"id": int, "text": str}."""
    for attempt in range(max_retries):
        try:
            user_content: dict = {}
            if previous_context:
                user_content["previous_context_for_reference_only"] = previous_context
            user_content["paragraphs_to_translate"] = batch_payload

            content = _call_api(
                client, provider,
                system=SYSTEM_PROMPT,
                user_message=json.dumps(user_content, ensure_ascii=False),
                json_mode=(provider == "openai"),
            )

            parsed = _parse_json_response(content)
            translations = parsed.get("translations", [])

            if len(translations) == len(batch_payload):
                return translations
            if attempt < max_retries - 1:
                time.sleep(1 * (attempt + 1))
                continue
            return translations

        except json.JSONDecodeError as e:
            logger.warning("Batch JSON parse error (attempt %d): %s", attempt + 1, e)
            if attempt < max_retries - 1:
                time.sleep(1 * (attempt + 1))
            else:
                return []
        except Exception as e:
            logger.error("Batch translation error (attempt %d): %s", attempt + 1, e)
            if attempt < max_retries - 1:
                time.sleep(1 * (attempt + 1))
            else:
                return []

    return []


def _translate_single_fallback(client, provider: str, text: str) -> str:
    """Translate a single paragraph. Returns Chinese text or original on failure."""
    for attempt in range(2):
        try:
            if attempt > 0:
                time.sleep(1)
            result = _call_api(
                client, provider,
                system=SINGLE_SYSTEM_PROMPT,
                user_message=text,
                max_tokens=2048,
            )
            result = result.strip()
            if result:
                return result
        except Exception as e:
            logger.error("Single fallback error (attempt %d): %s", attempt + 1, e)
            time.sleep(1)
    return text


def translate_paragraphs(
    client,
    provider: str,
    paragraphs: list[dict],
    batch_size: int = BATCH_SIZE,
    max_retries: int = MAX_RETRIES,
    progress_callback: Optional[Callable[[str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
    on_batch_complete: Optional[Callable[[dict], None]] = None,
) -> dict[int, str]:
    """Translate paragraphs in batches."""
    translated: dict[int, str] = {}
    total_batches = (len(paragraphs) + batch_size - 1) // batch_size
    previous_context: list[str] = []

    for batch_start in range(0, len(paragraphs), batch_size):
        if is_cancelled and is_cancelled():
            break

        batch_num = batch_start // batch_size + 1
        batch = paragraphs[batch_start: batch_start + batch_size]

        if progress_callback:
            progress_callback(f"Translating batch {batch_num}/{total_batches}...")

        batch_payload = [{"id": p["index"], "text": p["text"]} for p in batch]
        batch_result = _translate_batch_with_retry(
            client, provider, batch_payload, previous_context, max_retries
        )

        batch_translated: dict[int, str] = {}
        for item in batch_result:
            if "id" in item and "text" in item:
                batch_translated[item["id"]] = item["text"]

        for p in batch:
            idx = p["index"]
            if idx in batch_translated:
                translated[idx] = batch_translated[idx]
            else:
                if progress_callback:
                    progress_callback(f"  Fallback: translating paragraph {idx}...")
                translated[idx] = _translate_single_fallback(client, provider, p["text"])

        if on_batch_complete:
            batch_results = {p["index"]: translated[p["index"]] for p in batch}
            on_batch_complete(batch_results)

        previous_context = [p["text"] for p in batch[-3:]]

    return translated
