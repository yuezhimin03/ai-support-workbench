"""A small from-scratch BM25 retriever for the knowledge base.

Tokenisation handles mixed Chinese/English text without third-party
segmenters: ASCII words are lower-cased word tokens; runs of CJK characters
emit unigrams plus adjacent bigrams, which gives usable recall for short
support questions (e.g. "退款多久到账" shares bigrams with "退款到账时间").
"""

import math
import re
from collections import Counter

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list:
    text = (text or "").lower()
    tokens = _WORD.findall(text)
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", text)
    for run in cjk_runs:
        tokens.extend(run)  # unigrams
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))  # bigrams
    return tokens


class BM25Index:
    """In-memory BM25 (Okapi) index over a fixed document set.

    The index is rebuilt per search from the caller's tenant-scoped article
    list, so cross-tenant documents can never leak into results.
    """

    def __init__(self, documents, k1: float = 1.5, b: float = 0.75):
        # documents: iterable of dicts with at least id/title/content
        self.documents = list(documents)
        self.k1 = k1
        self.b = b
        self._tf = []
        self._len = []
        df = Counter()
        for doc in self.documents:
            # Title terms are repeated so title matches rank higher.
            tokens = tokenize(doc.get("title", "")) * 2 + tokenize(doc.get("content", ""))
            counts = Counter(tokens)
            self._tf.append(counts)
            self._len.append(sum(counts.values()) or 1)
            df.update(counts.keys())
        self._avg_len = (sum(self._len) / len(self._len)) if self._len else 1.0
        n = len(self.documents)
        self._idf = {
            term: math.log(1 + (n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def search(self, query: str, top_k: int = 3) -> list:
        """Return [{document, score}] sorted by descending BM25 score (>0)."""
        query_terms = tokenize(query)
        if not query_terms or not self.documents:
            return []
        scored = []
        for idx, doc in enumerate(self.documents):
            score = 0.0
            tf, doc_len = self._tf[idx], self._len[idx]
            for term in query_terms:
                freq = tf.get(term, 0)
                if not freq:
                    continue
                idf = self._idf.get(term, 0.0)
                denom = freq + self.k1 * (1 - self.b + self.b * doc_len / self._avg_len)
                score += idf * (freq * (self.k1 + 1)) / denom
            if score > 0:
                scored.append({"document": doc, "score": round(score, 4)})
        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:top_k]


def make_snippet(content: str, query: str, width: int = 90) -> str:
    """Short excerpt centred on the first query term found in the content."""
    content = (content or "").strip()
    if len(content) <= width:
        return content
    lowered = content.lower()
    pos = -1
    for term in tokenize(query):
        if len(term) >= 2:
            pos = lowered.find(term)
            if pos >= 0:
                break
    if pos < 0:
        return content[:width] + "…"
    start = max(0, pos - width // 3)
    end = min(len(content), start + width)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(content) else ""
    return prefix + content[start:end] + suffix
