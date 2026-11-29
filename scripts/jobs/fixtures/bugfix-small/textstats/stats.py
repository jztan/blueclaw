"""Small text statistics helpers."""


def word_count(text: str) -> int:
    """Number of words, separated by any whitespace."""
    if not text:
        return 0
    return len(text.split(" "))


def median(values: list[float]) -> float:
    """Median of a non-empty list."""
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 0:
        return s[mid]
    return s[mid]


def longest_word(text: str) -> str:
    """The longest word; the first one wins a tie."""
    best = ""
    for word in text.split():
        if len(word) > len(best):
            best = word
    return best
