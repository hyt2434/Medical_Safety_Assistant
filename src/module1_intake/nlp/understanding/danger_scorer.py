"""G9.5.1: how much a message reads like an emergency, for wordings that no rule of danger_signs lists. No model server is needed.

A small linear model (softmax over the gate's categories and "none") on words, word pairs and letter groups. Its weights, in
danger_weights.json, were fitted on synthetic sentences only (docs: G9.5.1 report); they hold no patient data. What it may do:

  - at FIRES or above it adds an emergency, under the existing category and its existing message;
  - from ASKS on, it makes the optional second look of the language model happen. When that model cannot be reached, a score of
    ALONE or above adds the emergency by itself, and a lower one puts the short 115 line beside the answer;
  - it never lowers or removes what the rules found, and stays silent where the rules read a sign as denied, past, a story or a question.

CLINICAL REVIEW: PENDING, like the rules. A score is no probability of an illness and is never shown."""
import json
import math
import re
from functools import lru_cache
from pathlib import Path

from .danger_signs import signs_text

FIRES, ALONE, ASKS = 0.80, 0.60, 0.30
_WEIGHTS = Path(__file__).with_name('danger_weights.json')


def features(value):
    """Features of a ``signs_text``. The fitting script uses this same function."""
    words = ['^', *re.findall(r'[a-z_]+|\d+|[?]', re.sub(r'\d+', lambda m: '9' if int(m.group()[:6]) >= 10 else '5' if int(m.group()) >= 5 else '1', value.lower())), '$']
    found = set(words[1:-1])
    for gap in (1, 2, 3):
        found |= {f'{a}{"+" if gap == 1 else "~"}{b}' for a, b in zip(words, words[gap:])}
    found |= {'+'.join(t) for t in zip(words, words[1:], words[2:])}
    for word in words[1:-1]:
        if len(word) > 3:
            marked = f'<{word}>'
            found |= {marked[i:i + 4] for i in range(len(marked) - 3)}
    return found


@lru_cache(maxsize=1)
def _model():
    if not _WEIGHTS.exists():  # The rules go on without it.
        return ['none'], [0.0], 0.0, {}
    data = json.loads(_WEIGHTS.read_text(encoding='utf-8'))
    return data['classes'], data['bias'], data['scale'], data['weights']


@lru_cache(maxsize=64)
def score(text):
    """(category, share of the emergency categories together), or (None, 0.0) for a message with nothing the model knows."""
    classes, bias, scale, weights = _model()
    known = [weights[f] for f in features(signs_text(text)) if f in weights]
    if not known:
        return None, 0.0
    size = scale / math.sqrt(len(known))
    sums = [b + size * sum(row[i] for row in known) for i, b in enumerate(bias)]
    top = max(sums)
    shares = [math.exp(s - top) for s in sums]
    total = sum(shares)
    best = max((i for i, c in enumerate(classes) if c != 'none'), key=lambda i: shares[i])
    return classes[best], 1 - shares[classes.index('none')] / total
