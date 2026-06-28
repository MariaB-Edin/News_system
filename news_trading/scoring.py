"""
scoring.py — Sentiment scoring layer.

Two implementations:
  - LexiconScorer: zero-dependency, runs anywhere, great for first lessons and
    for showing students WHY a naive bag-of-words approach is fragile.
  - FinBertScorer: the realistic choice. Lazily imports transformers/torch so
    the rest of the system runs without that heavy install.

Teaching point: always output a CONTINUOUS score in [-1, 1] plus a confidence,
not just a positive/negative label. Magnitude drives position sizing; without
it you can only ever bet a fixed amount and lose the most useful signal.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from .feeds import NewsItem


@dataclass(frozen=True)
class SentimentScore:
    label: str        # "positive" | "negative" | "neutral"
    value: float      # continuous, -1.0 (max negative) .. +1.0 (max positive)
    confidence: float # 0.0 .. 1.0


class Scorer(ABC):
    @abstractmethod
    def score(self, item: NewsItem) -> SentimentScore:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Lexicon scorer — Loughran-McDonald style. Deliberately simple.
# ---------------------------------------------------------------------------

# A tiny illustrative word list. The real Loughran-McDonald master dictionary
# (purpose-built for financial text) is freely available and far larger; swap
# it in as an exercise. General-purpose sentiment lists do badly on finance
# language — that contrast is itself a good lesson.
_POSITIVE = {
    "beats", "beat", "raises", "raise", "record", "upgrade", "upgrades",
    "growth", "above", "strong", "gains", "surges", "outperform",
}
_NEGATIVE = {
    "misses", "miss", "recall", "recalls", "defect", "slide", "slides",
    "disappoints", "disappointing", "below", "weak", "downgrade", "falls",
    "writedown", "lawsuit", "probe",
}
_UNCERTAIN = {"mixed", "uncertain", "unclear", "divided", "may", "could"}


class LexiconScorer(Scorer):
    def score(self, item: NewsItem) -> SentimentScore:
        text = f"{item.headline} {item.body}".lower()
        tokens = [t.strip(".,!?;:'\"()") for t in text.split()]

        pos = sum(t in _POSITIVE for t in tokens)
        neg = sum(t in _NEGATIVE for t in tokens)
        unc = sum(t in _UNCERTAIN for t in tokens)

        net = pos - neg
        total = pos + neg
        if total == 0:
            return SentimentScore("neutral", 0.0, 0.2)

        value = max(-1.0, min(1.0, net / total))
        # Uncertainty words shrink confidence — a small but instructive touch.
        confidence = total / (total + unc + 1)
        label = "positive" if value > 0 else "negative" if value < 0 else "neutral"
        return SentimentScore(label, value, confidence)


# ---------------------------------------------------------------------------
# FinBERT scorer — the realistic option.
# ---------------------------------------------------------------------------


class FinBertScorer(Scorer):
    """
    Uses ProsusAI/finbert (BERT fine-tuned on financial text). Heavy: pulls in
    transformers + torch and downloads model weights on first use. Lazily
    loaded so importing this module stays cheap.
    """

    _MODEL = "ProsusAI/finbert"

    def __init__(self):
        self._pipe = None  # built on first score() call

    def _ensure_loaded(self):
        if self._pipe is not None:
            return
        try:
            from transformers import pipeline  # heavy import, deferred
        except ImportError as e:  # pragma: no cover
            raise RuntimeError(
                "transformers/torch not installed. Run "
                "`pip install transformers torch`, or use LexiconScorer for "
                "dependency-free classroom runs."
            ) from e
        self._pipe = pipeline("sentiment-analysis", model=self._MODEL)

    def score(self, item: NewsItem) -> SentimentScore:
        self._ensure_loaded()
        # Headline carries most of the signal and is cheap; body can be added.
        result = self._pipe(item.headline[:512])[0]
        label = result["label"].lower()       # positive / negative / neutral
        conf = float(result["score"])
        sign = {"positive": 1.0, "negative": -1.0}.get(label, 0.0)
        # Map model confidence into a signed continuous value.
        value = sign * conf
        return SentimentScore(label, value, conf)
