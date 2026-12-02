"""A second, non-LLM check: are the sentences and words simple enough for the age band?

The judge scores "age_fit" by feel. This measures it: sentence length and the
share of long words, against limits per age band. Pure Python, no API calls,
so it is fast, free and repeatable. A failure becomes an edit note for the
reviser, the same as a judge edit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .schemas import AgeBand


@dataclass(frozen=True)
class Limits:
    avg_sentence_words: float  # mean words per sentence
    max_sentence_words: int  # no single sentence longer than this
    hard_word_share: float  # share of words with 3+ syllables (names excluded)


# Tuned on 15 real first drafts (evals/requests.jsonl). Those drafts measured, at worst:
#   5-7:  avg 7.5 words/sentence, longest 20, hard words 2.6%
#   8-10: avg 8.2 words/sentence, longest 28, hard words 4.3%
# Limits sit about 1.2-2x above that, so normal drafts pass and drift (or one rambling
# sentence) gets flagged. Re-tune against stories a parent has rated; see the README.
LIMITS: dict[str, Limits] = {
    "5-7": Limits(avg_sentence_words=9, max_sentence_words=20, hard_word_share=0.05),
    "8-10": Limits(avg_sentence_words=11, max_sentence_words=24, hard_word_share=0.08),
}

HARD_SYLLABLES = 3
MIN_WORDS = 20  # below this the numbers mean nothing, so the check passes

# A sentence ends at . ! ? (plus any closing quote or markdown mark), or at a line break.
_SENTENCE_END = re.compile(r"(?<=[.!?][\"'”’)*_])\s+|(?<=[.!?])\s+|\s*\n\s*")
_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")


@dataclass
class ReadabilityReport:
    age_band: str
    sentences: int
    words: int
    avg_sentence_words: float
    longest_sentence_words: int
    hard_word_share: float
    issues: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.issues


def count_syllables(word: str) -> int:
    """Rough English syllable count: vowel groups, minus a silent final 'e'."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    count = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and not w.endswith(("le", "ee", "ie", "ye")) and count > 1:
        count -= 1
    if w.endswith(("ed",)) and not w.endswith(("ted", "ded")) and count > 1:
        count -= 1
    return max(1, count)


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


def _body(story: str) -> str:
    """Drop the title line the storyteller puts first (it has no closing punctuation)."""
    lines = story.strip().split("\n")
    if len(lines) > 1 and lines[0].strip() and lines[0].strip()[-1] not in ".!?\"'”’":
        lines = lines[1:]
    return "\n".join(lines)


def _words(sentence: str) -> list[str]:
    return _WORD.findall(sentence)


def _is_hard(word: str, sentence_start: bool) -> bool:
    # A capitalised word mid-sentence is a name ("Cinderella"), which a child hears often, so skip it.
    if word[0].isupper() and not sentence_start:
        return False
    return count_syllables(word) >= HARD_SYLLABLES


def check_readability(story: str, age_band: AgeBand | str) -> ReadabilityReport:
    limits = LIMITS[age_band]
    sentences = split_sentences(_body(story))
    word_lists = [_words(s) for s in sentences]
    word_lists = [w for w in word_lists if w]
    total = sum(len(w) for w in word_lists)

    if total < MIN_WORDS:
        return ReadabilityReport(age_band, len(word_lists), total, float(total), total, 0.0)

    avg = total / len(word_lists)
    longest = max(len(w) for w in word_lists)
    hard = [w for ws in word_lists for i, w in enumerate(ws) if _is_hard(w, i == 0)]
    share = len(hard) / total

    report = ReadabilityReport(age_band, len(word_lists), total, round(avg, 1), longest, round(share, 3))

    if avg > limits.avg_sentence_words:
        report.issues.append(
            f"Sentences average {avg:.0f} words; aim for about {limits.avg_sentence_words:.0f} or fewer "
            f"for ages {age_band}. Split long sentences."
        )
    long_ones = sorted(
        (s for s, w in zip(sentences, word_lists) if len(w) > limits.max_sentence_words),
        key=lambda s: -len(_words(s)),
    )
    for s in long_ones[:2]:
        short = s if len(s) <= 80 else s[:77] + "..."
        report.issues.append(
            f"Split this {len(_words(s))}-word sentence (limit {limits.max_sentence_words}): \"{short}\""
        )
    if share > limits.hard_word_share:
        examples = ", ".join(dict.fromkeys(w.lower() for w in hard))
        report.issues.append(
            f"{share:.0%} of words are long (3+ syllables); replace the hardest with everyday words "
            f"for ages {age_band}: {examples[:80]}"
        )
    return report
