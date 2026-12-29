"""Number words <-> integers, for spoken commands ("volume forty five")."""

ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
        "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
        "seventeen", "eighteen", "nineteen"]
TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def to_words(n: int) -> str:
    if n < 20:
        return ONES[n]
    if n < 100:
        t, o = divmod(n, 10)
        return TENS[t] + ("" if o == 0 else " " + ONES[o])
    if n == 100:
        return "one hundred"
    if n < 1000:
        h, r = divmod(n, 100)
        return ONES[h] + " hundred" + ("" if r == 0 else " " + to_words(r))
    raise ValueError(n)


_WORDS = {to_words(i): i for i in range(0, 1000)}
_WORDS["a hundred"] = 100
_WORDS["hundred"] = 100


def from_words(text: str) -> int | None:
    text = text.strip()
    if text.isdigit():
        return int(text)
    return _WORDS.get(text)


def spoken_range(lo: int, hi: int) -> dict[str, int]:
    """Spoken forms for every integer in [lo, hi]."""
    out = {to_words(i): i for i in range(lo, hi + 1)}
    if lo <= 100 <= hi:
        out["a hundred"] = 100
        out["hundred"] = 100
    return out
