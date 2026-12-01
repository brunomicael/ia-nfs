"""Readiness checklist: pure evaluation of registered data, per client and phase.

Informative only: nothing in the fiscal flows imports this module (a static test guards it), and the
result is computed on every call, never stored. Every criterion says what is missing, in Portuguese.
"""

from dataclasses import dataclass, field
from typing import Literal

NOTICE = "Prontidão de cadastro; não garante aceitação pelo órgão."

SERVICE_PGDAS = "PGDASD"
SERVICE_DAS = "DAS"
SERVICE_PARCELAMENTO = "PARCELAMENTO"

PHASES: tuple[tuple[str, str], ...] = (
    ("rtc_simples", "Prévia RTC Simples"),
    ("rtc_regime_regular", "RTC Regime Regular"),
    ("ibs_cbs_dps", "IBS/CBS na DPS"),
    ("producao", "Emissão em produção"),
    ("pgdas", "Declaração PGDAS-D"),
    ("guias", "Guias e parcelamentos"),
)


@dataclass(frozen=True)
class ProfileFacts:
    nome: str
    nbs: str | None
    c_ativ_sn: str | None
    c_class_trib: str | None


@dataclass(frozen=True)
class ClientFacts:
    regime_tributario: str
    anexo_simples: str | None
    opcao_ibs_cbs: str
    active_profiles: tuple[ProfileFacts, ...] = ()
    has_rates_for_current_month: bool = False
    credential_valid: bool = False  # active A1 not expired
    has_authorized_restricted_emission: bool = False
    procuration_usable: bool = False
    procuration_services: frozenset[str] = frozenset()  # upper-cased
    leiaute_source_confirmed: bool = False
    integra_source_confirmed: bool = False


Status = Literal["ok", "faltando"]


@dataclass(frozen=True)
class Criterion:
    codigo: str
    descricao: str
    status: Status
    motivo: str | None = None


@dataclass(frozen=True)
class PhaseReadiness:
    fase: str
    titulo: str
    criterios: tuple[Criterion, ...] = field(default_factory=tuple)

    @property
    def faltando(self) -> int:
        return sum(1 for c in self.criterios if c.status == "faltando")

    @property
    def pronto(self) -> bool:
        return self.faltando == 0


def _c(codigo: str, descricao: str, ok: bool, motivo: str) -> Criterion:
    return Criterion(codigo, descricao, "ok" if ok else "faltando", None if ok else motivo)


def _profiles_have(
    facts: ClientFacts, codigo: str, descricao: str, fields: tuple[str, ...]
) -> Criterion:
    if not facts.active_profiles:
        return _c(codigo, descricao, False, "Nenhum perfil de nota ativo cadastrado")
    missing = sorted({p.nome for p in facts.active_profiles
                      if any(not getattr(p, f) for f in fields)})  # fmt: skip
    return _c(codigo, descricao, not missing, "Perfis sem o dado: " + ", ".join(missing))


def _simples_criteria(f: ClientFacts) -> list[Criterion]:
    return [
        _c(
            "regime_simples",
            "Cliente optante do Simples Nacional",
            f.regime_tributario == "simples_nacional",
            "O regime tributário do cliente não é Simples Nacional",
        ),
        _c(
            "anexo",
            "Anexo do Simples informado",
            bool(f.anexo_simples),
            "Anexo do Simples não informado",
        ),
        _c(
            "opcao_ibs_cbs",
            "Opção de apuração de IBS/CBS informada",
            f.opcao_ibs_cbs != "nao_informado",
            "Opção de IBS/CBS não informada",
        ),
        _profiles_have(
            f,
            "perfil_codigos",
            "Perfis com NBS, cAtivSN e cClassTrib",
            ("nbs", "c_ativ_sn", "c_class_trib"),
        ),
        _c(
            "aliquotas",
            "Alíquotas efetivas da competência corrente",
            f.has_rates_for_current_month,
            "Alíquotas efetivas não cadastradas para a competência corrente",
        ),
    ]


def _regular_criteria(f: ClientFacts) -> list[Criterion]:
    return [
        _c(
            "opcao_regime_regular",
            "Opção de IBS/CBS pelo regime regular",
            f.opcao_ibs_cbs == "regime_regular",
            "A opção de IBS/CBS do cliente não é regime regular",
        ),
        _profiles_have(f, "perfil_codigos", "Perfis com NBS e cClassTrib", ("nbs", "c_class_trib")),
    ]


def evaluate(facts: ClientFacts) -> tuple[PhaseReadiness, ...]:
    """Evaluate every phase for one client."""
    simples = _simples_criteria(facts)
    regular = _regular_criteria(facts)
    base = regular if facts.opcao_ibs_cbs == "regime_regular" else simples
    leiaute = _c(
        "fonte_leiaute",
        "Fonte oficial do leiaute IBS/CBS confirmada",
        facts.leiaute_source_confirmed,
        "Fonte oficial não confirmada",
    )
    integra = _c(
        "fonte_integra",
        "Fonte oficial do Integra Contador confirmada",
        facts.integra_source_confirmed,
        "Fonte oficial não confirmada",
    )
    procuration = _c(
        "procuracao",
        "Procuração e-CAC ativa e dentro da validade",
        facts.procuration_usable,
        "Procuração ausente, pendente, revogada ou expirada",
    )

    def covers(service: str) -> Criterion:
        return _c(
            f"servico_{service.lower()}",
            f"Procuração cobre {service}",
            service in facts.procuration_services,
            f"A procuração não lista o serviço {service}",
        )

    sections: dict[str, list[Criterion]] = {
        "rtc_simples": simples,
        "rtc_regime_regular": regular,
        "ibs_cbs_dps": [*base, leiaute],
        "producao": [
            _c(
                "certificado",
                "Certificado A1 ativo e não vencido",
                facts.credential_valid,
                "Certificado A1 ausente, inativo ou vencido",
            ),
            _c(
                "emissao_restrita",
                "Ao menos uma emissão autorizada em Produção Restrita",
                facts.has_authorized_restricted_emission,
                "Nenhuma emissão autorizada em Produção Restrita",
            ),
        ],
        "pgdas": [
            _c(
                "regime_simples",
                "Cliente optante do Simples Nacional",
                facts.regime_tributario == "simples_nacional",
                "O regime tributário do cliente não é Simples Nacional",
            ),
            procuration,
            covers(SERVICE_PGDAS),
            integra,
        ],
        "guias": [procuration, covers(SERVICE_DAS), covers(SERVICE_PARCELAMENTO), integra],
    }
    return tuple(PhaseReadiness(code, title, tuple(sections[code])) for code, title in PHASES)
