"""Pure decision table applied after the AI extraction (no I/O)."""

from dataclasses import dataclass, field
from decimal import Decimal

from core.ai.schemas import Extraction
from modules.requests.profiles import ProfileMatch, ProfileRef

NEEDS_HUMAN = "needs_human"
AWAITING_INFO = "awaiting_info"
AWAITING_REVIEW = "awaiting_review"

INTENT_NOTES = {
    "atendimento_humano": "Cliente pediu atendimento humano",
    "fora_de_contexto": "Mensagem fora de contexto",
}


@dataclass(frozen=True)
class Decision:
    status: str
    intent: str
    review_notes: str | None
    missing_fields: list[str] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)
    profile: ProfileRef | None = None
    amount: Decimal | None = None


def amount_diverges(ai_amount: Decimal | None, parsed: set[Decimal]) -> bool:
    """AI amount not found in the text, or the AI saw none while the text has one."""
    if ai_amount is None:
        return bool(parsed)
    return ai_amount not in parsed


def decide(
    extraction: Extraction,
    *,
    parsed_amounts: set[Decimal],
    profile_match: ProfileMatch,
    threshold: float,
) -> Decision:
    intent = extraction.intent
    if intent != "emitir_nota_fiscal":
        note = INTENT_NOTES.get(intent, f"Fora do escopo do MVP: {intent}")
        return Decision(NEEDS_HUMAN, intent, note)

    if extraction.confidence < threshold:
        return Decision(
            NEEDS_HUMAN, intent, f"Confiança baixa ({extraction.confidence:.2f} < {threshold:.2f})"
        )

    ai_amount = extraction.amount_decimal
    if amount_diverges(ai_amount, parsed_amounts):
        found = ", ".join(sorted(f"{v:.2f}" for v in parsed_amounts)) or "nenhum"
        alert = f"Divergência de valor: IA={ai_amount} / texto={found}"
        return Decision(NEEDS_HUMAN, intent, alert, alerts=[alert])

    if profile_match.profile is None:
        return Decision(NEEDS_HUMAN, intent, "Serviço sem perfil cadastrado")

    if ai_amount is None:
        return Decision(
            AWAITING_INFO, intent, "Valor não informado",
            missing_fields=["amount"], profile=profile_match.profile,
        )  # fmt: skip

    return Decision(AWAITING_REVIEW, intent, None, profile=profile_match.profile, amount=ai_amount)
