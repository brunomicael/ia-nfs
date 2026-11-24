"""Invoice profile matching. The AI may only point at profiles the client already has."""

import re
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class ProfileRef:
    id: uuid.UUID
    nome: str
    palavras_chave: tuple[str, ...]


@dataclass(frozen=True)
class ProfileMatch:
    profile: ProfileRef | None
    reason: str  # "llm_id" | "keywords" | "ambiguous" | "none"


def normalize(text: str) -> str:
    """Lowercase, no accents, single spaces: for keyword comparison."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", stripped)).strip()


def _score(profile: ProfileRef, haystack: str) -> int:
    padded = f" {haystack} "
    keywords = {normalize(k) for k in (*profile.palavras_chave, profile.nome)}
    return sum(1 for k in keywords if k and f" {k} " in padded)


def match_profile(
    profiles: Sequence[ProfileRef], text: str, *, llm_id: str | None, hint: str | None
) -> ProfileMatch:
    """Valid AI id first; otherwise a unique keyword match over the text and the AI hint."""
    if llm_id:
        try:
            wanted = uuid.UUID(llm_id)
        except ValueError:
            wanted = None
        for profile in profiles:
            if profile.id == wanted:
                return ProfileMatch(profile, "llm_id")

    haystack = normalize(f"{text} {hint or ''}")
    scored = sorted(((_score(p, haystack), p) for p in profiles), key=lambda x: -x[0])
    scored = [(s, p) for s, p in scored if s > 0]
    if not scored:
        return ProfileMatch(None, "none")
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return ProfileMatch(None, "ambiguous")
    return ProfileMatch(scored[0][1], "keywords")
