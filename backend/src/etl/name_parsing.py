"""Brazilian-name structured parser — issue #55.

Wraps :class:`nameparser.HumanName` with two layers of post-processing
that the upstream library doesn't ship out of the box:

1. **Suffix detection** against an explicit Brazilian allow-list
   (``Filho``, ``Neto``, ``Sobrinho``, ``Junior``, ``Jr``, ``II``,
   ``III``, etc.). nameparser's default suffix list misses ``Filho`` and
   ``Neto``, so a name like ``"João Silva Filho"`` parses to
   ``first="João" middle="Silva" last="Filho"`` — wrong. We post-process:
   detect the trailing suffix word, peel it off, promote the middle to
   the surname.

2. **Case normalisation** that respects Portuguese particles
   (``de`` / ``da`` / ``do`` / ``dos`` / ``das`` / ``e``) — we delegate to
   :func:`src.etl.normalize.normalize_name` for this. So an input like
   ``"MARIA DOS SANTOS"`` produces ``surname="dos Santos"`` not
   ``"DOS SANTOS"``.

Out of scope: nameparser already handles particle re-attachment for the
surname slot itself — ``"João da Silva"`` parses to ``last="da Silva"``
correctly. We only need the suffix layer.
"""

from __future__ import annotations

from dataclasses import dataclass

from nameparser import HumanName

from src.config import get_etl_rules

# Brazilian + Latin name suffixes. Lower-case for comparison; preserved
# in their canonical capitalisation when emitted (Filho, Neto, Jr.).
# Note: ``HumanName`` already covers ``Jr / Jr. / Sr / Sr. / II / III``,
# but it doesn't know ``Filho`` / ``Neto`` / ``Sobrinho`` / ``Junior``
# (full word) — that's the gap this parser fills.
_SUFFIX_TOKENS: dict[str, str] = {
    "filho": "Filho",
    "neto": "Neto",
    "sobrinho": "Sobrinho",
    "junior": "Junior",
    "jr": "Jr.",
    "jr.": "Jr.",
    "sr": "Sr.",
    "sr.": "Sr.",
    "ii": "II",
    "iii": "III",
    "iv": "IV",
}


@dataclass(frozen=True)
class NameComponents:
    """Structured components of a parsed name. All fields default to
    empty strings rather than ``None`` so call sites can pass them
    straight to SQLAlchemy without ``or None`` plumbing — the persons
    service translates empty to NULL on persist."""

    title: str = ""
    first: str = ""
    middle: str = ""
    surname: str = ""
    suffix: str = ""

    def to_dict(self) -> dict[str, str | None]:
        """Return the components in the shape Person columns expect.

        Empty strings become ``None`` so the columns hold NULL rather
        than the empty string — keeps the index lean and lets queries
        use ``IS NOT NULL`` rather than ``!= ''``.
        """
        return {
            "title": self.title or None,
            "first_name": self.first or None,
            "middle_names": self.middle or None,
            "surname": self.surname or None,
            "suffix": self.suffix or None,
        }


def parse_brazilian_name(raw: str) -> NameComponents:
    """Parse a name into structured Brazilian-friendly components.

    ``raw`` is the free-form display name as captured upstream (e.g. a
    Receita lookup or a self-declared field). The function trusts
    nameparser's heavy lifting for first / middle / surname and adds the
    suffix layer + case normalisation on top.
    """
    if not isinstance(raw, str):
        return NameComponents()
    cleaned = " ".join(raw.split())  # collapse whitespace
    if not cleaned:
        return NameComponents()

    parsed = HumanName(cleaned)

    title = parsed.title.strip()
    first = parsed.first.strip()
    middle = parsed.middle.strip()
    last = parsed.last.strip()
    suffix = parsed.suffix.strip()

    # Suffix detection. Three placement patterns to cover:
    # 1. nameparser already populated suffix → keep, but canonicalise.
    # 2. ``last`` ends with a known suffix word AND has more than one
    #    word — peel the suffix off, leave the rest as ``last``.
    # 3. ``last`` is a single known-suffix word AND there's a ``middle``
    #    — promote middle to last, suffix becomes the peeled token.
    # 4. Single-name input ("Filho" alone) — leave it as ``first``,
    #    don't manufacture a suffix, since there's no surname to attach.
    if suffix:
        suffix = _SUFFIX_TOKENS.get(suffix.lower(), suffix)
    elif last:
        last_tokens = last.split()
        if len(last_tokens) > 1 and last_tokens[-1].lower() in _SUFFIX_TOKENS:
            # Pattern 2: "da Silva Filho" → suffix="Filho", last="da Silva"
            suffix = _SUFFIX_TOKENS[last_tokens[-1].lower()]
            last = " ".join(last_tokens[:-1])
        elif len(last_tokens) == 1 and last_tokens[0].lower() in _SUFFIX_TOKENS and middle:
            # Pattern 3: "João Silva Filho" → first=João, middle=Silva,
            # last=Filho → promote middle to last, suffix=Filho.
            suffix = _SUFFIX_TOKENS[last_tokens[0].lower()]
            last = middle
            middle = ""

    # Single-name input with a title — nameparser puts the lone name
    # into ``last`` (English convention: "Dr. Smith" is the surname).
    # In Brazilian / Latin convention "Dr. João" is title + first name,
    # so we promote the single token to ``first`` when there's no other
    # name evidence.
    if title and not first and not middle and last and len(last.split()) == 1:
        first, last = last, ""

    # Case normalisation. ``normalize_name`` handles title-casing the
    # name proper while leaving Portuguese particles lowercase. Title /
    # suffix have their own canonical forms (Dr. / Filho) so they pass
    # through unchanged.
    first = _smart_title(first)
    middle = _smart_title(middle)
    last = _smart_title(last)

    return NameComponents(
        title=title,
        first=first,
        middle=middle,
        surname=last,
        suffix=suffix,
    )


def _smart_title(text: str) -> str:
    """Title-case a name fragment, keeping Portuguese particles lowercase
    regardless of position.

    ``src.etl.normalize.normalize_name`` only treats particles as
    lowercase when ``idx > 0`` — that's correct for the canonical
    full-name (a name never starts with ``"da"``). But surname fragments
    DO start with particles (``"da Silva"``), so we need a variant that
    treats every token particle-wise.
    """
    if not text:
        return ""
    particles = set(get_etl_rules().normalize_names.lowercase_particles)
    tokens = text.split()
    out: list[str] = []
    for tok in tokens:
        lower = tok.lower()
        if lower in particles:
            out.append(lower)
        else:
            out.append(lower.capitalize())
    return " ".join(out)
