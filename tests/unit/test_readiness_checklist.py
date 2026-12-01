"""Readiness checklist per phase: complete, partial and empty clients."""

from modules.readiness.checklist import ClientFacts, PhaseReadiness, ProfileFacts, evaluate

FULL_PROFILE = ProfileFacts("Pintura", "1.0101.00", "07", "000001")


def phase(facts: ClientFacts, code: str) -> PhaseReadiness:
    return next(p for p in evaluate(facts) if p.fase == code)


def complete() -> ClientFacts:
    return ClientFacts(
        regime_tributario="simples_nacional", anexo_simples="III", opcao_ibs_cbs="no_das",
        active_profiles=(FULL_PROFILE,), has_rates_for_current_month=True, credential_valid=True,
        has_authorized_restricted_emission=True, procuration_usable=True,
        procuration_services=frozenset({"PGDASD", "DAS", "PARCELAMENTO"}),
        leiaute_source_confirmed=True, integra_source_confirmed=True,
    )  # fmt: skip


def test_complete_client_is_ready_in_every_phase_but_regular() -> None:
    result = {p.fase: p for p in evaluate(complete())}
    assert [f for f, p in result.items() if not p.pronto] == ["rtc_regime_regular"]


def test_simples_preview_complete_and_missing_rates() -> None:
    assert phase(complete(), "rtc_simples").pronto
    missing = phase(
        ClientFacts("simples_nacional", "III", "no_das", (FULL_PROFILE,)), "rtc_simples"
    )
    crit = {c.codigo: c for c in missing.criterios}
    assert crit["aliquotas"].status == "faltando"
    assert "competência corrente" in (crit["aliquotas"].motivo or "")


def test_empty_client_misses_everything() -> None:
    empty = ClientFacts("lucro_presumido", None, "nao_informado")
    result = evaluate(empty)
    assert all(p.faltando > 0 for p in result)
    assert [c.status for c in phase(empty, "rtc_simples").criterios].count("faltando") == 5


def test_profiles_with_missing_codes_are_named() -> None:
    f = ClientFacts("simples_nacional", "III", "no_das",
                    (FULL_PROFILE, ProfileFacts("Reforma", None, "07", None)))  # fmt: skip
    crit = next(c for c in phase(f, "rtc_simples").criterios if c.codigo == "perfil_codigos")
    assert crit.status == "faltando" and "Reforma" in (crit.motivo or "")
    assert "Pintura" not in (crit.motivo or "")


def test_no_active_profile() -> None:
    f = ClientFacts("simples_nacional", "III", "no_das")
    crit = next(c for c in phase(f, "rtc_simples").criterios if c.codigo == "perfil_codigos")
    assert crit.status == "faltando" and "Nenhum perfil" in (crit.motivo or "")


def test_regime_regular_phase_and_dps_group_follow_the_option() -> None:
    f = ClientFacts("lucro_presumido", None, "regime_regular", (FULL_PROFILE,),
                    leiaute_source_confirmed=True)  # fmt: skip
    assert phase(f, "rtc_regime_regular").pronto
    assert phase(f, "ibs_cbs_dps").pronto  # regular base + confirmed source, no Simples criteria


def test_source_gate_on_dps_group() -> None:
    f = ClientFacts(**{**complete().__dict__, "leiaute_source_confirmed": False})
    crit = next(c for c in phase(f, "ibs_cbs_dps").criterios if c.codigo == "fonte_leiaute")
    assert crit.status == "faltando" and "não confirmada" in (crit.motivo or "")


def test_declaration_and_guides_need_procuration_and_service() -> None:
    f = ClientFacts(**{**complete().__dict__, "procuration_usable": False})
    assert not phase(f, "pgdas").pronto and not phase(f, "guias").pronto
    g = ClientFacts(**{**complete().__dict__, "procuration_services": frozenset({"PGDASD"})})
    assert phase(g, "pgdas").pronto
    crit = {c.codigo: c for c in phase(g, "guias").criterios}
    assert crit["servico_das"].status == "faltando"
    assert crit["servico_parcelamento"].status == "faltando"


def test_production_needs_certificate_and_restricted_emission() -> None:
    f = ClientFacts(**{**complete().__dict__, "credential_valid": False,
                       "has_authorized_restricted_emission": False})  # fmt: skip
    assert phase(f, "producao").faltando == 2
