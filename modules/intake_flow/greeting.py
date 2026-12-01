"""Deterministic greeting detection: a closed list, no AI (design decision 3).

Only a message that *is* a greeting opens the menu. Anything with other content ("Bom dia, preciso
de uma nota...") is not a greeting and goes to the normal analysis.
"""

from modules.requests.profiles import normalize

GREETINGS = frozenset(
    {"oi", "ola", "bom dia", "boa tarde", "boa noite", "menu", "ajuda", "opcoes", "inicio"}
)


def is_greeting(text: str | None) -> bool:
    return bool(text) and normalize(text or "") in GREETINGS
