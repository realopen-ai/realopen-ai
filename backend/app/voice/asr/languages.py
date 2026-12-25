"""Languages that Qwen3-ASR recognizes, by the code the interface sends."""

from typing import Optional

LANGUAGES = {
    "ar": "Arabic",
    "yue": "Cantonese",
    "zh": "Chinese",
    "cs": "Czech",
    "da": "Danish",
    "nl": "Dutch",
    "en": "English",
    "fil": "Filipino",
    "fi": "Finnish",
    "fr": "French",
    "de": "German",
    "el": "Greek",
    "hi": "Hindi",
    "hu": "Hungarian",
    "id": "Indonesian",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "mk": "Macedonian",
    "ms": "Malay",
    "fa": "Persian",
    "pl": "Polish",
    "pt": "Portuguese",
    "ro": "Romanian",
    "ru": "Russian",
    "es": "Spanish",
    "sv": "Swedish",
    "th": "Thai",
    "tr": "Turkish",
    "vi": "Vietnamese",
}


def spoken_language(code: object, default: Optional[str]) -> Optional[str]:
    """Name of the chosen language, or None to let the model detect it.

    Without a known choice, the language of profiles.yml applies.
    """
    if code == "auto":
        return None
    return LANGUAGES.get(code, default) if isinstance(code, str) else default
