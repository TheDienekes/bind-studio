"""Search the joined model from either end.

    "what is my left stick's trigger bound to?"   physical -> function
    "what do I press to deploy hardpoints?"       function -> physical

Both are the same lookup over the same joined rows, so one matcher does it.
"""

from __future__ import annotations

import re


def _haystack(chain, config) -> str:
    physical = chain.physical
    parts = []
    if physical:
        role = config.role_for(physical.device_id)
        parts += [
            role,
            physical.input_type,
            str(physical.input_id),
            physical.short(role),
            config.label_for(physical),
            physical.mode,
        ]
    parts += [
        chain.target.label(),
        chain.target.input_type,
        chain.target_label(),
        chain.elite_key(),
    ]
    parts += [b.function for b in chain.bindings]
    parts += [b.describe() for b in chain.bindings]
    # Case is preserved here on purpose: _split_words needs the CamelCase in
    # DeployHardpointToggle to turn it into "deploy hardpoint toggle".
    return " ".join(p for p in parts if p)


def _split_words(text: str) -> list:
    """CamelCase and snake_case into words, so 'deploy hardpoints' finds
    DeployHardpointToggle."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return [w for w in re.split(r"[^A-Za-z0-9]+", spaced) if w]


def _expanded(chain, config) -> str:
    base = _haystack(chain, config)
    words = " ".join(_split_words(base))
    return f"{base} {words}".lower()


#: Words that carry no signal in a question like
#: "what do I press to deploy hardpoints?"
_STOPWORDS = {
    "what", "whats", "is", "my", "the", "a", "to", "do", "i", "press", "for",
    "bound", "binding", "on", "of", "does", "which", "and", "stick", "with",
}


def _matches(term: str, text: str) -> bool:
    if term in text:
        return True
    # "hardpoints" should still find DeployHardpointToggle.
    if term.endswith("s") and term[:-1] in text:
        return True
    if term.endswith("es") and term[:-2] in text:
        return True
    return False


def search(model, query: str, limit: int = 0) -> list:
    """Return chains matching every meaningful term in ``query``."""
    raw_terms = [t.strip("?.,'\"").lower() for t in query.split() if t]
    terms = [t for t in raw_terms if t and t not in _STOPWORDS]
    if not terms:
        terms = [t for t in raw_terms if t]
    if not terms:
        return []

    scored = []
    for chain in model.chains:
        text = _expanded(chain, model.config)
        if not all(_matches(term, text) for term in terms):
            continue
        # Prefer rows that actually reach a game function, and exact-ish hits.
        score = 0
        if chain.bindings:
            score -= 10
        for term in terms:
            for binding in chain.bindings:
                if term == binding.function.lower():
                    score -= 5
        scored.append((score, chain))

    scored.sort(key=lambda pair: (pair[0], pair[1].target.input_type,
                                  pair[1].target.input_id))
    chains = [chain for _, chain in scored]
    return chains[:limit] if limit else chains


def format_results(chains, config) -> str:
    if not chains:
        return "No match."
    lines = []
    for chain in chains:
        physical = chain.physical
        left = config.describe(physical) if physical else "(nothing)"
        lines.append(
            f"{left:<34} ->  {chain.target_label():<16} ->  {chain.function_text()}"
        )
    return "\n".join(lines)
