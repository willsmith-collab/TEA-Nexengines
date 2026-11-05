"""One free-text answer rule for the PACT Life Pass (the app's lpApi mirrors it via min_chars): trim the ends, collapse repeated
whitespace, count every character — letters, numbers, symbols, emoji, any language."""

MIN_ANSWER_CHARS = 5


def answer_len(text: str | None) -> int:
    return len(" ".join((text or "").split()))
