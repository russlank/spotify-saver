"""Text helpers for loose, script-insensitive matching of track metadata.

Spotify and YouTube Music often disagree on how names are written: one uses
Cyrillic ("Пелагея"), the other Latin ("Pelageya"); one writes "ё", the other
"е"; one adds "(Remastered)" or "(Из к/ф ...)" to the title. These helpers fold
such differences away so that names can be compared fuzzily.
"""

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Iterable, List

_CYRILLIC_TO_LATIN = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    # Ukrainian / Belarusian
    "і": "i", "ї": "yi", "є": "ye", "ґ": "g", "ў": "u",
}
_TRANSLIT_TABLE = str.maketrans(_CYRILLIC_TO_LATIN)

# Words that YouTube uploads add to titles but that are not part of the song name.
_NOISE_WORDS = {
    "official", "video", "audio", "lyrics", "lyric", "hd", "hq", "mv",
    "visualizer", "clip", "клип",
}

# "(feat. X)", "[Remastered 2011]", "(Из к/ф "Т-34")", ...
_BRACKETED = re.compile(r"\s*[\(\[\{][^\)\]\}]*[\)\]\}]")
# "Song - Remastered 2011", "Song - Live at ..."
_DASH_SUFFIX = re.compile(r"\s+[-–—]\s+.*$")
# "Song feat. X", "Song ft. X"
_FEAT_SUFFIX = re.compile(r"\s+(feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)


def fold(text: str) -> str:
    """Lowercase, transliterate Cyrillic to Latin and strip diacritics/punctuation."""
    if not text:
        return ""
    text = text.lower().translate(_TRANSLIT_TABLE)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(w for w in text.split() if w not in _NOISE_WORDS)


def strip_extras(title: str) -> str:
    """Remove bracketed parts, "- suffix" parts and "feat." credits from a title."""
    if not title:
        return ""
    cleaned = _BRACKETED.sub("", title)
    cleaned = _FEAT_SUFFIX.sub("", cleaned)
    cleaned = _DASH_SUFFIX.sub("", cleaned)
    cleaned = cleaned.strip()
    return cleaned or title.strip()


def similarity(a: str, b: str) -> float:
    """Similarity (0-1) between two already folded strings."""
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def title_variants(title: str, remove: Iterable[str] = ()) -> List[str]:
    """Folded variants of a title: full, without extras, and without given names.

    ``remove`` holds names (e.g. artists) to cut out, for video titles written
    as "Artist - Song".
    """
    variants = {fold(title), fold(strip_extras(title))}
    for name in remove:
        folded_name = fold(name)
        if not folded_name:
            continue
        for v in list(variants):
            if folded_name in v:
                variants.add(" ".join(v.replace(folded_name, " ").split()))
    # Titles like "Artist - Song": the part after the dash is the song.
    for sep in (" - ", " – ", " — "):
        if sep in title:
            variants.add(fold(strip_extras(title.split(sep, 1)[1])))
    return [v for v in variants if v]


def best_title_similarity(yt_title: str, sp_title: str, artists: Iterable[str] = ()) -> float:
    """Best similarity between any variant of the YouTube and Spotify titles."""
    artists = list(artists)
    yt_variants = title_variants(yt_title, artists)
    sp_variants = title_variants(sp_title)
    return max(
        (similarity(y, s) for y in yt_variants for s in sp_variants),
        default=0.0,
    )


def names_match(a: str, b: str, threshold: float = 0.8) -> bool:
    """Whether two names (e.g. artists) are the same, allowing small spelling differences."""
    fa, fb = fold(a), fold(b)
    if not fa or not fb:
        return False
    return fa == fb or similarity(fa, fb) >= threshold


def search_title(title: str) -> str:
    """Title cleaned up for use in a search query."""
    return strip_extras(title)
