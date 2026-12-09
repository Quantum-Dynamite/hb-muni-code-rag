"""The three ways to search: by meaning, by keyword (BM25), and both combined.

Every search returns a ranked list of sections (not pieces): when several
pieces of one long section match, the section keeps its best piece's score.

    semantic(question)  meaning search over the embeddings from Step 3
    keyword(question)   BM25, the standard keyword-ranking formula
    hybrid(question)    both, merged with Reciprocal Rank Fusion (RRF)
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np
import snowballstemmer
from google.genai import types

import settings

# ---------------------------------------------------------------- Words

# Common words that say nothing about which section is relevant.
STOPWORDS = set("""
a an and are as at be been but by can could do does for from had has have how
i if in into is it its may me might must my no not of on or our shall should
so than that the their them then there these they this those to under up was
we were what when where which who will with would you your
""".split())

# Section numbers (17.46.010, 17.46), zone names (R-1, R-2A, C-2, SPA-8) and
# other hyphenated terms are kept whole. A standard word splitter would turn
# "R-1" into "r" and "1" and lose the most precise thing a professional types.
TOKEN = re.compile(r"\d+(?:\.\d+)+|[a-z0-9]+(?:-[a-z0-9]+)*")


_stemmer = snowballstemmer.stemmer("english")


def normalize(word: str) -> str:
    """Reduce a word to its stem so different forms match: "smoking",
    "smoked" and "smoke" all become "smoke"; "fences" becomes "fenc".
    Section numbers and terms with digits are left exactly as written.
    """
    if any(ch.isdigit() for ch in word):
        return word
    return _stemmer.stemWord(word)


def tokenize(text: str) -> list[str]:
    """Split text into search words.

    A hyphenated term is kept whole and also split into its parts, so
    "short-term" matches both "short-term" and "short term", and "R-1"
    matches "R-1" exactly while "R-1A" doesn't.
    """
    words = []
    for token in TOKEN.findall(text.lower()):
        parts = [token]
        if "-" in token:
            parts += token.split("-")
        for part in parts:
            if part not in STOPWORDS:
                words.append(normalize(part))
    return words


# ---------------------------------------------------------------- BM25


class BM25:
    """Keyword ranking: score a piece by how often it contains the question's
    words, with three adjustments that make it work much better than a plain
    count:

    - Rare words count more (IDF). "smoking" appears in a handful of pieces,
      so a match means a lot; "property" appears everywhere and means little.
    - Repeats help less and less (k1). The tenth "fence" adds far less than
      the first.
    - Long pieces are discounted (b), since they contain more words by chance.

    k1=1.5 and b=0.75 are the usual defaults.
    """

    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(t)) for t in texts]
        self.lengths = np.array([sum(d.values()) for d in self.docs], dtype=np.float32)
        self.avg_length = self.lengths.mean()
        doc_freq = Counter(word for d in self.docs for word in d)
        n = len(self.docs)
        self.idf = {
            word: math.log(1 + (n - df + 0.5) / (df + 0.5))
            for word, df in doc_freq.items()
        }

    def scores(self, question: str) -> np.ndarray:
        scores = np.zeros(len(self.docs), dtype=np.float32)
        length_factor = self.k1 * (1 - self.b + self.b * self.lengths / self.avg_length)
        for word in set(tokenize(question)):
            if word not in self.idf:
                continue
            tf = np.array([d.get(word, 0) for d in self.docs], dtype=np.float32)
            scores += self.idf[word] * tf * (self.k1 + 1) / (tf + length_factor)
        return scores


# ---------------------------------------------------------------- Index


@dataclass
class Result:
    section_id: str
    score: float
    chunk: dict  # the best-matching piece of the section


class Index:
    def __init__(self):
        data = np.load(settings.PROCESSED / "index.npz")
        self.vectors = data["vectors"]
        self.chunks = [json.loads(line) for line in (settings.PROCESSED / "chunks.jsonl").open()]
        ids = [str(i) for i in data["chunk_ids"]]
        if ids != [c["chunk_id"] for c in self.chunks]:
            raise SystemExit("index.npz is out of date. Run scripts/embed_chunks.py.")
        self._bm25 = None  # built on first keyword search; the live search doesn't use it
        self.first_chunk = {}
        for c in self.chunks:
            self.first_chunk.setdefault(c["section_id"], c)
        self._client = None
        self._query_cache = {}

    def _embed_query(self, question: str) -> np.ndarray:
        # Remember embeddings already made, so the same question isn't sent
        # to Google again (hybrid search and evaluations ask repeatedly).
        if question in self._query_cache:
            return self._query_cache[question]
        if self._client is None:
            self._client = settings.genai_client()
        response = self._client.models.embed_content(
            model=settings.EMBED_MODEL,
            contents=[question],
            config=types.EmbedContentConfig(
                task_type="RETRIEVAL_QUERY",
                output_dimensionality=settings.EMBED_DIM,
            ),
        )
        vector = np.array(response.embeddings[0].values, dtype=np.float32)
        vector /= np.linalg.norm(vector)
        if len(self._query_cache) >= 2000:  # keep a long-running server's memory flat
            self._query_cache.clear()
        self._query_cache[question] = vector
        return vector

    def _by_section(self, scores: np.ndarray) -> list[Result]:
        """Rank sections by their best piece, dropping pieces with no match."""
        best = {}
        for i in np.argsort(-scores):
            if scores[i] <= 0:
                break
            section_id = self.chunks[i]["section_id"]
            if section_id not in best:
                best[section_id] = Result(section_id, float(scores[i]), self.chunks[i])
        return list(best.values())

    def piece_ranks(self, question: str) -> dict[str, int]:
        """Each piece's rank by meaning (1 = closest), before grouping into
        sections. Used to pick several pieces of one long section."""
        order = np.argsort(-(self.vectors @ self._embed_query(question)))
        return {self.chunks[i]["chunk_id"]: rank for rank, i in enumerate(order, start=1)}

    def semantic(self, question: str) -> list[Result]:
        return self._by_section(self.vectors @ self._embed_query(question))

    def keyword(self, question: str) -> list[Result]:
        if self._bm25 is None:  # takes ~3 s, so the server doesn't pay for it at startup
            self._bm25 = BM25([c["text"] for c in self.chunks])
        return self._by_section(self._bm25.scores(question))

    def semantic_plus(self, question: str) -> list[Result]:
        """Meaning search, with any section named in the question put first.

        The Step 6 test set showed meaning search alone beats the hybrid on
        everyday and professional questions; its one weakness, typed section
        numbers, is covered by the named-section rule.
        """
        return self._named_sections_first(question, self.semantic(question))

    def search(self, question: str) -> list[Result]:
        """The search the answer pipeline uses (settings.SEARCH_MODE)."""
        return getattr(self, settings.SEARCH_MODE)(question)

    def hybrid(self, question: str, k: int = 60, depth: int = 50,
               keyword_weight: float = 1.0) -> list[Result]:
        """Merge both rankings with Reciprocal Rank Fusion.

        Each section scores 1 / (k + rank) in each list it appears in, and the
        scores are added. Ranks are used instead of raw scores because the two
        searches score on different scales (about 0.6-0.8 for meaning, 0-40 for
        BM25), so raw scores can't be added. A section near the top of both
        lists beats one that is first in only one. k=60 is the value from the
        original RRF paper; it keeps a single first place from dominating.
        Only the top `depth` of each list is used. keyword_weight scales the
        keyword list's votes: 1.0 treats both searches as equals, 0.5 makes
        keyword search a tiebreaker. Step 6 picks the value by measuring.
        """
        fused, chunks = {}, {}
        lists = [
            (1.0, self.semantic(question)[:depth]),
            (keyword_weight, self.keyword(question)[:depth]),
        ]
        for weight, results in lists:
            for rank, r in enumerate(results, start=1):
                fused[r.section_id] = fused.get(r.section_id, 0.0) + weight / (k + rank)
                chunks.setdefault(r.section_id, r.chunk)
        ranked = sorted(fused.items(), key=lambda item: -item[1])
        results = [Result(sid, score, chunks[sid]) for sid, score in ranked]
        return self._named_sections_first(question, results)

    def _named_sections_first(self, question: str, results: list[Result]) -> list[Result]:
        """If the question names a section ("what does 17.46.130 say"), put
        that section first. Neither search does this well on its own: meaning
        search doesn't understand section numbers, and keyword search ranks
        the many sections that cite 17.46.130 above 17.46.130 itself.
        """
        named = [sid for sid in re.findall(r"\b\d+\.\d+\.\d+\b", question)
                 if sid in self.first_chunk]
        if not named:
            return results
        top = [Result(sid, float("inf"), self.first_chunk[sid]) for sid in dict.fromkeys(named)]
        return top + [r for r in results if r.section_id not in named]
