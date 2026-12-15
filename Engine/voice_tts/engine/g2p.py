from __future__ import annotations

import gzip
import json
import pathlib
import re

import numpy as np
import onnxruntime as ort

from .constants import _CUSTOM_PHONEMES, _LETTER_NAMES


_VOWEL_PHONEMES = frozenset("aeiouæɑɔəɛɪʊʌɜᵊᵻAEIOUWQYˈˌ"[:15])
_VOICELESS_END = frozenset("ptkfθ")
_SIBILANT_END = frozenset("szʃʒʧʤ")


class EnglishG2P:
    """Strictly English (en-us) G2P backed by gold/silver lexicon + g2p.onnx."""

    _MAX_WORD = 60

    def __init__(self, g2p_en_gz_path: pathlib.Path, g2p_onnx_path: pathlib.Path, threads: int = 1):
        with gzip.open(g2p_en_gz_path, "rt", encoding="utf-8") as f:
            data = json.load(f)

        self.ins: list[str] = data["vocab"]["in"]
        self.outs: list[str] = data["vocab"]["out"]
        self.index: dict[str, int] = {c: i for i, c in enumerate(self.ins)}
        self.lexicon: dict[str, str] = data["en"]
        self.lexicon_lower: dict[str, str] = {}
        for k, v in self.lexicon.items():
            lk = k.lower()
            if lk not in self.lexicon_lower or k == lk:
                self.lexicon_lower[lk] = v

        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        self.session = ort.InferenceSession(str(g2p_onnx_path), so, providers=["CPUExecutionProvider"])

    def _lookup_exact(self, word: str) -> str | None:
        if word in _CUSTOM_PHONEMES:
            return _CUSTOM_PHONEMES[word]
        low = word.lower()
        if low in _CUSTOM_PHONEMES and not (word.isupper() and word in self.lexicon):
            return _CUSTOM_PHONEMES[low]
        if word in self.lexicon:
            return self.lexicon[word]
        if low in self.lexicon_lower:
            return self.lexicon_lower[low]
        return None

    def _plural_suffix(self, stem_ph: str) -> str:
        if not stem_ph:
            return "s"
        last = stem_ph[-1]
        if last in _SIBILANT_END:
            return stem_ph + "ᵻz"
        if last in _VOICELESS_END:
            return stem_ph + "s"
        return stem_ph + "z"

    def _ed_suffix(self, stem_ph: str) -> str:
        if not stem_ph:
            return "d"
        last = stem_ph[-1]
        if last in ("t", "d", "ɾ"):
            return stem_ph + "ᵻd"
        if last in _VOICELESS_END:
            return stem_ph + "t"
        return stem_ph + "d"

    def _lookup_with_rules(self, word: str) -> str | None:
        ph = self._lookup_exact(word)
        if ph is not None:
            return ph

        low = word.lower()

        # Possessive 's
        if low.endswith("'s") and len(low) > 2:
            stem = self._lookup_exact(word[:-2])
            if stem is not None:
                return self._plural_suffix(stem)

        # Short all-caps consonant acronyms (e.g., JWT, TLS, DNS, NPM)
        if word.isupper() and 2 <= len(word) <= 4 and word.isalpha() and not any(c in "AEIOU" for c in word):
            return " ".join(_LETTER_NAMES[c] for c in word if c in _LETTER_NAMES)

        # Inflection fallbacks before neural OOV model
        if len(low) > 3 and low.endswith("s"):
            stem = self._lookup_exact(low[:-1])
            if stem is not None:
                return self._plural_suffix(stem)
        if len(low) > 4 and low.endswith("es"):
            stem = self._lookup_exact(low[:-2])
            if stem is not None:
                return self._plural_suffix(stem)
        if len(low) > 4 and low.endswith("ed"):
            for cand in (low[:-2], low[:-1]):
                stem = self._lookup_exact(cand)
                if stem is not None:
                    return self._ed_suffix(stem)
        if len(low) > 5 and low.endswith("ing"):
            for cand in (low[:-3], low[:-3] + "e"):
                stem = self._lookup_exact(cand)
                if stem is not None:
                    return stem + "ɪŋ"
        if len(low) > 4 and low.endswith("ly"):
            stem = self._lookup_exact(low[:-2])
            if stem is not None:
                return stem + "li"

        return None

    def _model_batch(self, items: list[tuple[str, str, str]]) -> list[str]:
        """Run one batched CTC inference locked to <en-us> for OOV English words."""
        if not items:
            return []
        ix, unk = self.index, self.index["<unk>"]
        en_tok = ix["<en-us>"]
        rows = [
            [en_tok, ix.get(a, unk), ix["<s1>"]]
            + [ix.get(c, unk) for c in w.lower()[: self._MAX_WORD]]
            + [ix["<s2>"], ix.get(b, unk)]
            for a, w, b in items
        ]
        max_t = max(map(len, rows))
        chars = np.zeros((len(rows), max_t), dtype=np.int64)
        pad = np.ones((len(rows), max_t), dtype=bool)
        for i, r in enumerate(rows):
            chars[i, : len(r)] = r
            pad[i, : len(r)] = False

        best = self.session.run(None, {"chars": chars, "pad": pad})[0]
        res: list[str] = []
        for r, row in zip(best, rows):
            out, prev = [], 0
            for k in r[: 3 * len(row)]:
                if k != prev and k != 0:
                    out.append(self.outs[k])
                prev = k
            res.append("".join(out))
        return res

    @staticmethod
    def _starts_with_vowel_sound(ph: str | None) -> bool:
        if not ph:
            return False
        for ch in ph:
            if ch in ("ˈ", "ˌ", " "):
                continue
            return ch in _VOWEL_PHONEMES or ch in "AOI"
        return False

    def __call__(self, text: str) -> str:
        # Split into whitespace tokens, preserving leading/trailing punctuation
        raw_tokens = text.split()
        plan: list[tuple[str, list[tuple[str, int | str]] | None, str]] = []
        jobs: list[tuple[str, str, str]] = []
        out_ph: list[str | None] = []

        token_re = re.compile(r"^([^A-Za-z0-9']*)([A-Za-z0-9'’\-]+)([^A-Za-z0-9']*)$")

        for raw in raw_tokens:
            m = token_re.match(raw)
            if not m:
                plan.append((raw, None, ""))
                continue
            lead, core, trail = m.groups()
            subwords = [sw for sw in re.split(r"[-]+", core) if sw]
            ids: list[tuple[str, int | str]] = []
            for sw in subwords:
                sw_clean = sw.strip("'")
                if not sw_clean:
                    continue
                resolved = self._lookup_with_rules(sw_clean)
                if resolved is not None:
                    ids.append(("ph", resolved))
                else:
                    jobs.append(("#", sw_clean, "#"))
                    ids.append(("job", len(jobs) - 1))
            plan.append((lead, ids, trail))

        if jobs:
            out_ph = self._model_batch(jobs)

        # Resolve per-token phoneme strings for context-aware "the" / "a"
        resolved_tokens: list[tuple[str, list[tuple[str, str]], str]] = []
        for lead, ids, trail in plan:
            if ids is None:
                resolved_tokens.append((lead, [], ""))
                continue
            pair_list: list[tuple[str, str]] = []
            for kind, val in ids:
                if kind == "ph":
                    pair_list.append(("", str(val)))
                else:
                    pair_list.append(("", out_ph[int(val)]))
            resolved_tokens.append((lead, pair_list, trail))

        # Apply natural "the" reduction ("ðə" before consonant, "ði" before vowel)
        final_parts: list[str] = []
        for idx, (raw, (lead, pair_list, trail)) in enumerate(zip(raw_tokens, resolved_tokens)):
            if not pair_list:
                final_parts.append(lead)
                continue
            core_match = token_re.match(raw)
            word_low = core_match.group(2).lower() if core_match else ""
            if word_low == "the":
                next_ph = None
                if idx + 1 < len(resolved_tokens) and resolved_tokens[idx + 1][1]:
                    next_ph = resolved_tokens[idx + 1][1][0][1]
                the_ph = "ði" if self._starts_with_vowel_sound(next_ph) else "ðə"
                final_parts.append(f"{lead}{the_ph}{trail}")
            else:
                joined = " ".join(ph for _, ph in pair_list if ph)
                final_parts.append(f"{lead}{joined}{trail}")

        return re.sub(r"\s+", " ", " ".join(final_parts)).strip()

