"""One matching key for heritage names across scripts and spellings.

`match_key("तलेजु भवानी मन्दिर") == match_key("Taleju Bhavānī Mandira") == match_key("Taleju Bhawani Mandir")`

A shared key only *proposes* that two names mean the same thing. It never justifies an automatic link.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

_CONSONANTS = dict(zip(
    "कखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसह",
    "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l l v sh sh s h".split()))
_VOWELS = dict(zip("अआइईउऊऋएऐओऔ", "a a i i u u ri e ai o au".split()))
_MATRAS = dict(zip("ािीुूृेैोौ", "a i i u u ri e ai o au".split()))
_MARKS = {"ं": "n", "ँ": "n", "ः": "h"}
_VIRAMA, _NUKTA = "्", "़"

# Words that say what kind of thing it is, not which one.
GENERIC = {
    "temple", "mandir", "mandira", "devalaya", "shrine", "monument", "stupa", "chaitya", "pati", "sattal",
    "the", "of", "and", "at", "in",
}


def transliterate(text: str) -> str:
    """Devanagari to plain Latin. Other characters pass through."""
    text = unicodedata.normalize("NFD", str(text))
    out, pending = [], False  # pending: a consonant still carrying its inherent "a"
    for ch in text:
        if ch in _CONSONANTS:
            if pending:
                out.append("a")
            out.append(_CONSONANTS[ch])
            pending = True
            continue
        if ch in _MATRAS:
            out.append(_MATRAS[ch])
        elif ch == _VIRAMA:
            pass
        elif ch == _NUKTA:
            continue
        else:
            if pending:
                out.append("a")
            out.append(_VOWELS.get(ch) or _MARKS.get(ch) or ch)
        pending = False
    if pending:
        out.append("a")
    return "".join(out)


def _plain(text: str) -> str:
    text = transliterate(text).casefold()
    # IAST: retroflex and palatal s are written "sh", vocalic r "ri", before diacritics are dropped.
    text = unicodedata.normalize("NFC", text).replace("ś", "sh").replace("ṣ", "sh").replace("ṛ", "ri")
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def _fold_word(word: str) -> str:
    word = word.replace("w", "v").replace("sh", "s").replace("bh", "b").replace("v", "b")
    if len(word) > 3 and word.endswith("a"):
        word = word[:-1]
    return word


_GENERIC_FOLDED = {_fold_word(w) for w in GENERIC}


def tokens(name: str) -> list:
    """Distinctive folded words of a name. Parenthesised text (dates, glosses) is set aside."""
    name = re.sub(r"\([^)]*\)", " ", str(name or "")) or str(name or "")
    words = [_fold_word(w) for w in re.findall(r"[^\W_]+", _plain(name))]
    distinct = [w for w in words if w not in _GENERIC_FOLDED]
    return distinct or words


def match_key(name: str) -> str:
    return "".join(tokens(name))


def similarity(a: str, b: str) -> float:
    ka, kb = match_key(a), match_key(b)
    if not ka or not kb:
        return 0.0
    return 1.0 if ka == kb else SequenceMatcher(None, ka, kb).ratio()


def names_in(entity: dict) -> str:
    return str(entity.get("name") or entity.get("label") or entity.get("id") or "")
