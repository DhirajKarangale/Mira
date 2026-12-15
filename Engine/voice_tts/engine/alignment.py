from __future__ import annotations

from dataclasses import dataclass
import unicodedata

import numpy as np


@dataclass
class _Token:
    text: str
    phonemes: str
    whitespace: bool = True


def _text_words(text: str) -> list[str]:
    def bare(w: str) -> str:
        while w and unicodedata.category(w[0])[0] == "P":
            w = w[1:]
        while w and unicodedata.category(w[-1])[0] == "P":
            w = w[:-1]
        return w

    return [b for b in map(bare, text.split()) if any(c.isalnum() for c in b)]


def _pair_tokens(text: str, phonemes: str) -> tuple[list[_Token], bool]:
    parts = phonemes.split(" ")
    spoken = [i for i, p in enumerate(parts) if any(c.isalpha() for c in p)]
    words = _text_words(text)
    tokens = [_Token("", p) for p in parts]
    paired = len(spoken) == len(words)
    if paired:
        for i, w in zip(spoken, words):
            tokens[i].text = w
    if tokens:
        tokens[-1].whitespace = False
    return tokens, paired


def _word_times(tokens: list[_Token], durations: np.ndarray) -> list[tuple[str, float, float]]:
    if len(durations) < 3:
        return []
    words = []
    left = right = 2 * max(0, int(durations[0]) - 3)
    i = 1
    for t in tokens:
        if i >= len(durations) - 1:
            break
        if not t.phonemes:
            if t.whitespace:
                i += 1
                left = right + int(durations[i])
                right = left + int(durations[i])
                i += 1
            continue
        j = i + len(t.phonemes)
        if j >= len(durations):
            break
        start = left / 80.0
        space = int(durations[j]) if t.whitespace else 0
        left = right + 2 * int(durations[i:j].sum()) + space
        right = left + space
        if any(c.isalnum() for c in t.text):
            words.append((t.text, start, left / 80.0))
        i = j + (1 if t.whitespace else 0)
    return words


def _spread(words: list[str], start: float, end: float) -> list[tuple[str, float, float]]:
    total = sum(len(w) for w in words) or 1
    out, t = [], start
    for w in words:
        d = (end - start) * len(w) / total
        out.append((w, t, t + d))
        t += d
    return out

