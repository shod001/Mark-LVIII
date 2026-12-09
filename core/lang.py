"""
core/lang.py — the two languages this build speaks, and nothing else.

WHY A MODULE FOR TWO LANGUAGES
    "English and Arabic" sounds like a condition, but it is really three
    separate decisions that must agree:

        * what the model is told it may answer in (a prompt fragment),
        * what the local speech recogniser should expect (a Whisper code),
        * which local voice should speak (a Piper/system voice code).

    If those disagree the assistant answers in Arabic and then reads it aloud
    with an English voice, or transcribes Arabic as English. Keeping the three
    in one place makes the disagreement impossible to write by accident.

SCRIPT, NOT WORD LISTS
    Arabic is detected by its Unicode block, which is stable across dialects,
    punctuation and mixed English product names. A word list would work for the
    sentences its author thought of and fail on the next one.

    A sentence that is mostly Latin but contains an Arabic name stays English —
    which is the right call for "open WhatsApp and send أحمد a message": the
    instruction is English, the entity is not.
"""
from __future__ import annotations

import re

ARABIC = "ar"
ENGLISH = "en"
AUTO = "auto"

# Whole words, for the ratio that decides the sentence's language. Counting
# words rather than letters is what keeps "send Ahmed a message" English while
# "افتح WhatsApp" is Arabic: one borrowed name should not outvote the sentence.
_AR_WORD = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]+")
_EN_WORD = re.compile(r"[A-Za-z]+")

# Names shown to a person, in each language.
LANGUAGE_NAMES = {ENGLISH: "English", ARABIC: "Arabic"}

# Whisper's language codes. `None` means "detect", which is what the engine
# uses when the mode is auto.
STT_CODES = {ENGLISH: "en", ARABIC: "ar"}


def normalize_mode(mode: str) -> str:
    mode = str(mode or "").strip().lower()
    return mode if mode in (AUTO, ENGLISH, ARABIC) else AUTO


def detect(text: str) -> str:
    """'ar' when the text is predominantly Arabic, 'en' when Latin, else ''.

    The threshold is half the WORDS. That is deliberately word-based: a
    transliterated name in an English sentence ("send Ahmed a message") is one
    word out of four and does not flip the language, while a borrowed product
    name in an Arabic sentence ("افتح WhatsApp") is one of two and does.
    """
    text = str(text or "")
    ar = len(_AR_WORD.findall(text))
    en = len(_EN_WORD.findall(text))
    total = ar + en
    if not total:
        return ""
    return ARABIC if ar / total >= 0.5 else ENGLISH


def is_arabic(text: str) -> bool:
    return detect(text) == ARABIC


def instruction(mode: str = AUTO) -> str:
    """The [LANGUAGE] block injected into the system prompt.

    Written as a constraint on the MODEL, not on the user: the user may say
    anything, and a request in a third language gets a clear English answer
    rather than a broken attempt or a silent refusal.
    """
    mode = normalize_mode(mode)
    if mode == ENGLISH:
        return (
            "[LANGUAGE — THIS BUILD]\n"
            "This build speaks exactly two languages: English and Arabic.\n"
            "Answer in English. If the user speaks Arabic, you may understand "
            "it, but answer in English unless they explicitly ask you to switch.\n"
            "If the user speaks any other language, answer in English and say "
            "briefly that this build supports English and Arabic.\n"
            "Never mix English and Arabic inside one reply.\n\n"
        )
    if mode == ARABIC:
        return (
            "[LANGUAGE — THIS BUILD]\n"
            "هذه النسخة تتحدث لغتين فقط: العربية والإنجليزية.\n"
            "Answer in Arabic. If the user speaks English, you may understand "
            "it, but answer in Arabic unless they explicitly ask you to switch.\n"
            "If the user speaks any other language, answer in Arabic and say "
            "briefly that this build supports Arabic and English.\n"
            "Never mix Arabic and English inside one reply.\n\n"
        )
    return (
        "[LANGUAGE — THIS BUILD]\n"
        "This build speaks exactly two languages: English and Arabic.\n"
        "Reply in the language of the user's most recent message. If that "
        "message is in a third language, answer in English and say briefly "
        "that this build supports English and Arabic.\n"
        "Never mix English and Arabic inside one reply. Arabic must be written "
        "in Arabic script, never transliterated in Latin letters.\n\n"
    )


def stt_code(mode: str = AUTO):
    """Whisper language argument for this mode, or None to auto-detect."""
    return STT_CODES.get(normalize_mode(mode))


def greeting(mode: str = AUTO) -> str:
    """A short opening line, in the language the build is set to."""
    mode = normalize_mode(mode)
    if mode == ARABIC:
        return "أنا جاهز."
    return "Ready."


def voice_matches(voice_name: str, language: str) -> bool:
    """Whether a Piper/system voice name looks like it belongs to `language`."""
    language = str(language or "").lower()
    if not language:
        return False
    name = str(voice_name or "").lower()
    if language.startswith(ARABIC):
        return name.startswith("ar") or "arabic" in name
    if language.startswith(ENGLISH):
        return name.startswith("en") or "english" in name
    return name.startswith(language[:2])
