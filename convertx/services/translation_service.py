from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import re
import time

from google import genai
from google.genai import types

from config import (
    GEMINI_API_KEY,
    GEMINI_MAX_RETRIES,
    GEMINI_MODEL,
    GEMINI_TIMEOUT_SECONDS,
)


LANGUAGE_NAMES: tuple[str, ...] = (
    "Auto Detect",
    "English",
    "Hindi",
    "Marathi",
    "Gujarati",
    "Bengali",
    "Tamil",
    "Telugu",
    "Kannada",
    "Malayalam",
    "Punjabi",
    "Urdu",
    "French",
    "German",
    "Spanish",
    "Portuguese",
    "Italian",
    "Russian",
    "Japanese",
    "Chinese",
    "Arabic",
)


class TranslationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class TranslationResult:
    text: str
    detected_language: str | None = None


def _unicode_language_hint(text: str) -> str:
    ranges = (
        ("\u0900", "\u097f", "Hindi"),
        ("\u0980", "\u09ff", "Bengali"),
        ("\u0a00", "\u0a7f", "Punjabi"),
        ("\u0a80", "\u0aff", "Gujarati"),
        ("\u0c80", "\u0cff", "Kannada"),
        ("\u0d00", "\u0d7f", "Malayalam"),
        ("\u0b80", "\u0cff", "Tamil or Telugu"),
        ("\u0600", "\u06ff", "Arabic or Urdu"),
        ("\u3040", "\u30ff", "Japanese"),
        ("\u4e00", "\u9fff", "Chinese"),
        ("\u0400", "\u04ff", "Russian"),
    )
    for first, last, language in ranges:
        if any(first <= character <= last for character in text):
            return language
    if re.search(r"[A-Za-z]", text):
        return "English or another Latin-script language"
    return "Unknown"


def detect_source_language(text: str) -> str:
    if not text or not text.strip():
        raise TranslationError("The document contains no text to translate.")
    return _unicode_language_hint(text.strip())


def chunk_text(text: str, max_chars: int = 4000) -> tuple[str, ...]:
    if max_chars < 200:
        raise ValueError("Translation chunks must contain at least 200 characters.")
    if not text:
        return ()

    paragraphs = re.split(r"(\n\s*\n)", text)
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if len(current) + len(paragraph) <= max_chars:
            current += paragraph
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(paragraph) <= max_chars:
            current = paragraph
            continue
        for line in paragraph.splitlines(keepends=True) or (paragraph,):
            if len(current) + len(line) <= max_chars:
                current += line
                continue
            if current:
                chunks.append(current)
                current = ""
            if len(line) <= max_chars:
                current = line
                continue
            for start in range(0, len(line), max_chars):
                part = line[start:start + max_chars]
                if part:
                    chunks.append(part)
    if current:
        chunks.append(current)
    return tuple(chunk for chunk in chunks if chunk)


class GeminiTranslationService:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: int | None = None,
        max_retries: int | None = None,
        client: object | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else GEMINI_API_KEY
        self.model = model or GEMINI_MODEL
        self.timeout_seconds = timeout_seconds or GEMINI_TIMEOUT_SECONDS
        self.max_retries = max_retries if max_retries is not None else GEMINI_MAX_RETRIES
        self._client = client

    def _get_client(self) -> object:
        if self._client is not None:
            return self._client
        if not self.api_key:
            raise TranslationError(
                "Gemini API is unavailable. Set GEMINI_API_KEY in the .env file "
                "and restart the application."
            )
        return genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(
                timeout=self.timeout_seconds * 1000
            ),
        )

    def translate_chunk(
        self,
        text: str,
        source_language: str,
        target_language: str,
    ) -> str:
        if not text or not text.strip():
            return ""
        if source_language == target_language:
            raise TranslationError("Source and target languages must be different.")

        source_instruction = (
            "Detect the source language automatically."
            if source_language == "Auto Detect"
            else f"Translate from {source_language}."
        )
        prompt = (
            f"{source_instruction} Translate the complete content into "
            f"{target_language}. Preserve paragraph breaks, line breaks, numbering, "
            "and punctuation. Do not add explanations, headings, or comments. "
            "Return only the translated text.\n\n"
            f"CONTENT:\n{text}"
        )

        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                client = self._get_client()
                response = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                )
                translated = getattr(response, "text", None)
                if not isinstance(translated, str) or not translated.strip():
                    raise TranslationError(
                        "Gemini returned an empty translation. The document was not translated."
                    )
                return translated.strip()
            except TranslationError:
                raise
            except Exception as error:
                last_error = error
                if attempt < self.max_retries:
                    time.sleep(min(2 ** (attempt - 1), 8))

        raise TranslationError(
            "Gemini translation failed after retries due to a network, "
            f"authentication, rate-limit, or API error. ({type(last_error).__name__})"
        )

    def translate_text(
        self,
        text: str,
        source_language: str,
        target_language: str,
        *,
        max_chars: int = 4000,
        progress_callback: Callable[[float, str], None] | None = None,
    ) -> TranslationResult:
        if not text or not text.strip():
            raise TranslationError("The document contains no text to translate.")
        if target_language not in LANGUAGE_NAMES:
            raise TranslationError("Choose a valid target language.")

        chunks = chunk_text(text, max_chars=max_chars)
        translated_chunks: list[str] = []
        detected = (
            detect_source_language(text)
            if source_language == "Auto Detect"
            else source_language
        )
        for index, chunk in enumerate(chunks, start=1):
            translated_chunks.append(
                self.translate_chunk(chunk, source_language, target_language)
            )
            if progress_callback is not None:
                progress_callback(
                    index / len(chunks),
                    f"Translated chunk {index} of {len(chunks)}",
                )
        separator = "\n\n"
        if text.count("\n\n") == 0:
            separator = "\n"
        return TranslationResult(
            text=separator.join(translated_chunks),
            detected_language=detected,
        )
