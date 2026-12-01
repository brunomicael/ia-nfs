"""Panel screens for clients, contacts and invoice profiles (gestor only)."""

import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.responses import Response

from apps.panel.common import render
from apps.panel.forms import errors_pt
from core.config import get_settings
from core.security.deps import current_user, require_gestor, verify_csrf
from database.models import User
from database.session import get_session
from modules.clients import service
from modules.clients.schemas import ClientIn, ContactIn, ProfileIn
from modules.procuration import service as procuration
from modules.procuration.schemas import ProcurationIn
from modules.readiness import service as readiness
from modules.readiness.checklist import NOTICE
from modules.sn_rates import service as sn_rates
from modules.sn_rates.schemas import ANEXOS, WITH_ISS, SnRatesIn

router = APIRouter(
    prefix="/panel/clients",
    dependencies=[Depends(current_user), Depends(verify_csrf)],
)
Gestor = Annotated[User, Depends(require_gestor)]
Db = Annotated[Session, Depends(get_session)]

CLIENT_FIELDS = (
    "cnpj",
    "razao_social",
    "nome_contato",
    "regime_tributario",
    "municipio_ibge",
    "uf",
    "inscricao_municipal",
    "anexo_simples",
    "opcao_ibs_cbs",
)
OPTIONS: dict[str, Any] = {
    "regimes": ["simples_nacional", "lucro_presumido", "lucro_real", "mei"],
    "anexos": ["", "I", "II", "III", "IV", "V"],
    "opcoes": ["nao_informado", "no_das", "regime_regular"],
}


async def _form(request: Request) -> dict[str, Any]:
    data = await request.form()
    return {k: v for k, v in data.items() if k != "csrf_token" and isinstance(v, str)}


def _redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


# ---- clients ----------------------------------------------------------------------------


@router.get("/")
def list_clients(request: Request, db: Db, user: Gestor) -> Response:
    return render(request, "clients_list.html", user=user, clients=service.list_clients(db, user))


@router.get("/new")
def new_client(request: Request, user: Gestor) -> Response:
    return render(
        request, "client_form.html", user=user, values={}, errors={}, client=None, **OPTIONS
    )


@router.post("/")
async def create_client(request: Request, db: Db, user: Gestor) -> Response:
    values = await _form(request)
    errors: dict[str, str] = {}
    try:
        client = service.create_client(db, user, ClientIn(**values))
        return _redirect(f"/panel/clients/{client.id}")
    except ValidationError as exc:
        errors = errors_pt(exc)
    except service.ConflictError as exc:
        errors = {"cnpj": str(exc)}
    return render(
        request,
        "client_form.html",
        status_code=422,
        user=user,
        values=values,
        errors=errors,
        client=None,
        **OPTIONS,
    )


@router.get("/{client_id}")
def client_detail(request: Request, client_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    return _detail(request, db, user, client_id)


def _detail(
    request: Request,
    db: Session,
    user: User,
    client_id: uuid.UUID,
    status: int = 200,
    contact_values: dict[str, Any] | None = None,
    contact_errors: dict[str, str] | None = None,
    rates_values: dict[str, Any] | None = None,
    rates_error: str | None = None,
    proc_values: dict[str, Any] | None = None,
    proc_errors: dict[str, str] | None = None,
) -> Response:
    today = date.today()
    proc_row = procuration.find_procuration(db, user.tenant_id, client_id)
    return render(
        request,
        "client_detail.html",
        status_code=status,
        user=user,
        client=service.get_client(db, user, client_id),
        contacts=service.list_contacts(db, user, client_id),
        profiles=service.list_profiles(db, user, client_id),
        contact_values=contact_values or {},
        contact_errors=contact_errors or {},
        sn_rates=sn_rates.list_rates(db, user, client_id),
        anexos=ANEXOS,
        with_iss=WITH_ISS,
        rates_values=rates_values or {},
        rates_error=rates_error,
        proc=procuration.to_out(proc_row, today, get_settings().procuration_stale_days)
        if proc_row
        else None,
        proc_values=proc_values or {},
        proc_errors=proc_errors or {},
        readiness=readiness.client_readiness(db, user, client_id, today)[1],
        readiness_notice=NOTICE,
    )


@router.get("/{client_id}/edit")
def edit_client(request: Request, client_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    client = service.get_client(db, user, client_id)
    values = {f: getattr(client, f) or "" for f in CLIENT_FIELDS}
    return render(
        request, "client_form.html", user=user, values=values, errors={}, client=client, **OPTIONS
    )


@router.post("/{client_id}/edit")
async def update_client(request: Request, client_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    values = await _form(request)
    client = service.get_client(db, user, client_id)
    try:
        service.update_client(db, user, client_id, ClientIn(**values))
        return _redirect(f"/panel/clients/{client_id}")
    except ValidationError as exc:
        errors = errors_pt(exc)
    except service.ConflictError as exc:
        errors = {"cnpj": str(exc)}
    return render(
        request,
        "client_form.html",
        status_code=422,
        user=user,
        values=values,
        errors=errors,
        client=client,
        **OPTIONS,
    )


@router.post("/{client_id}/deactivate")
def deactivate_client(client_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    service.deactivate_client(db, user, client_id)
    return _redirect(f"/panel/clients/{client_id}")


# ---- Simples Nacional effective rates (CBS/IBS preview input) ---------------------------


def _rates_in(values: dict[str, Any]) -> SnRatesIn:
    anexos: dict[str, Any] = {}
    for anexo in ANEXOS:
        entry: dict[str, Any] = {
            "p_cbs": values.get(f"anexo_{anexo}_p_cbs"),
            "p_ibs": values.get(f"anexo_{anexo}_p_ibs"),
        }
        if anexo in WITH_ISS:
            entry["sem_redistribuicao_iss"] = {
                "p_cbs": values.get(f"anexo_{anexo}_sem_p_cbs"),
                "p_ibs": values.get(f"anexo_{anexo}_sem_p_ibs"),
            }
        anexos[anexo] = entry
    fator_r = {"sim": True, "nao": False}.get(values.get("fator_r", ""))
    return SnRatesIn.model_validate(
        {
            "competencia": values.get("competencia", ""),
            "fator_r": fator_r,
            "impedimento_sublimite": "impedimento_sublimite" in values,
            "anexos": anexos,
        }
    )


def _rates_error(exc: ValidationError) -> str:
    first = exc.errors()[0]
    message = str(first["msg"]).removeprefix("Value error, ")
    return message if first["type"] == "value_error" else f"Valor inválido: {message}"


@router.post("/{client_id}/sn-rates")
async def save_sn_rates(request: Request, client_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    values = await _form(request)
    try:
        sn_rates.upsert_rates(db, user, client_id, _rates_in(values))
        return _redirect(f"/panel/clients/{client_id}#aliquotas-sn")
    except ValidationError as exc:
        return _detail(request, db, user, client_id, 422, rates_values=values,
                       rates_error=_rates_error(exc))  # fmt: skip


def _proc_in(values: dict[str, Any]) -> ProcurationIn:
    return ProcurationIn(
        servicos=values.get("servicos", ""),
        validade=values.get("validade") or None,
        situacao=values.get("situacao") or "pendente",
        verificada_em=values.get("verificada_em") or None,
        forma_verificacao=values.get("forma_verificacao") or "manual",
        observacao=values.get("observacao") or None,
    )


@router.post("/{client_id}/procuration")
async def save_procuration(
    request: Request, client_id: uuid.UUID, db: Db, user: Gestor
) -> Response:
    values = await _form(request)
    try:
        procuration.put_procuration(db, user, client_id, _proc_in(values))
        return _redirect(f"/panel/clients/{client_id}#procuracao")
    except ValidationError as exc:
        return _detail(request, db, user, client_id, 422, proc_values=values,
                       proc_errors=errors_pt(exc))  # fmt: skip


@router.post("/{client_id}/procuration/delete")
def remove_procuration(client_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    procuration.delete_procuration(db, user, client_id)
    return _redirect(f"/panel/clients/{client_id}#procuracao")


@router.post("/{client_id}/sn-rates/{rates_id}/delete")
def remove_sn_rates(client_id: uuid.UUID, rates_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    sn_rates.delete_rates(db, user, client_id, rates_id)
    return _redirect(f"/panel/clients/{client_id}#aliquotas-sn")


# ---- contacts ---------------------------------------------------------------------------


@router.post("/{client_id}/contacts")
async def add_contact(request: Request, client_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    values = await _form(request)
    try:
        service.create_contact(
            db,
            user,
            client_id,
            ContactIn(
                telefone=values.get("telefone", ""),
                nome=values.get("nome") or None,
                autorizado_a_solicitar="autorizado_a_solicitar" in values,
            ),
        )
        return _redirect(f"/panel/clients/{client_id}")
    except ValidationError as exc:
        errors = errors_pt(exc)
    except service.ConflictError as exc:
        errors = {"telefone": str(exc)}
    return _detail(request, db, user, client_id, 422, values, errors)


@router.post("/{client_id}/contacts/{contact_id}/delete")
def remove_contact(client_id: uuid.UUID, contact_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    service.delete_contact(db, user, client_id, contact_id)
    return _redirect(f"/panel/clients/{client_id}")


@router.post("/{client_id}/contacts/{contact_id}/toggle")
def toggle_contact(client_id: uuid.UUID, contact_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    c = service.get_contact(db, user, client_id, contact_id)
    service.update_contact(
        db,
        user,
        client_id,
        contact_id,
        ContactIn(
            telefone=c.telefone_e164,
            nome=c.nome,
            autorizado_a_solicitar=not c.autorizado_a_solicitar,
        ),
    )
    return _redirect(f"/panel/clients/{client_id}")


# ---- invoice profiles --------------------------------------------------------------------

PROFILE_FIELDS = (
    "nome",
    "palavras_chave",
    "cod_servico_nacional",
    "cod_tributacao_municipal",
    "nbs",
    "descricao_padrao",
    "aliquota_iss",
    "c_ativ_sn",
    "c_class_trib",
)


def _profile_in(values: dict[str, Any], tomador: dict[str, Any] | None) -> ProfileIn:
    return ProfileIn(
        nome=values.get("nome", ""),
        palavras_chave=[k for k in values.get("palavras_chave", "").split(",")],
        cod_servico_nacional=values.get("cod_servico_nacional", ""),
        cod_tributacao_municipal=values.get("cod_tributacao_municipal") or None,
        nbs=values.get("nbs") or None,
        descricao_padrao=values.get("descricao_padrao", ""),
        aliquota_iss=values.get("aliquota_iss", "").replace(",", "."),
        retencao_iss="retencao_iss" in values,
        ativo="ativo" in values,
        tomador_padrao=tomador,  # not editable in the form; preserved as is
        c_ativ_sn=values.get("c_ativ_sn") or None,
        c_class_trib=values.get("c_class_trib") or None,
    )


@router.get("/{client_id}/profiles/new")
def new_profile(request: Request, client_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    client = service.get_client(db, user, client_id)
    values = {"ativo": "on"}
    return render(
        request,
        "profile_form.html",
        user=user,
        client=client,
        values=values,
        errors={},
        profile=None,
    )


@router.post("/{client_id}/profiles")
async def create_profile(request: Request, client_id: uuid.UUID, db: Db, user: Gestor) -> Response:
    values = await _form(request)
    client = service.get_client(db, user, client_id)
    try:
        service.create_profile(db, user, client_id, _profile_in(values, None))
        return _redirect(f"/panel/clients/{client_id}")
    except ValidationError as exc:
        errors = errors_pt(exc)
    return render(
        request,
        "profile_form.html",
        status_code=422,
        user=user,
        client=client,
        values=values,
        errors=errors,
        profile=None,
    )


@router.get("/{client_id}/profiles/{profile_id}/edit")
def edit_profile(
    request: Request, client_id: uuid.UUID, profile_id: uuid.UUID, db: Db, user: Gestor
) -> Response:
    client = service.get_client(db, user, client_id)
    p = service.get_profile(db, user, client_id, profile_id)
    values: dict[str, Any] = {f: getattr(p, f) or "" for f in PROFILE_FIELDS}
    values["palavras_chave"] = ", ".join(p.palavras_chave)
    values["aliquota_iss"] = str(p.aliquota_iss)
    if p.retencao_iss:
        values["retencao_iss"] = "on"
    if p.ativo:
        values["ativo"] = "on"
    return render(
        request, "profile_form.html", user=user, client=client, values=values, errors={}, profile=p
    )


@router.post("/{client_id}/profiles/{profile_id}/edit")
async def update_profile(
    request: Request, client_id: uuid.UUID, profile_id: uuid.UUID, db: Db, user: Gestor
) -> Response:
    values = await _form(request)
    client = service.get_client(db, user, client_id)
    p = service.get_profile(db, user, client_id, profile_id)
    try:
        service.update_profile(
            db, user, client_id, profile_id, _profile_in(values, p.tomador_padrao)
        )
        return _redirect(f"/panel/clients/{client_id}")
    except ValidationError as exc:
        errors = errors_pt(exc)
    return render(
        request,
        "profile_form.html",
        status_code=422,
        user=user,
        client=client,
        values=values,
        errors=errors,
        profile=p,
    )


@router.post("/{client_id}/profiles/{profile_id}/deactivate")
def deactivate_profile(
    client_id: uuid.UUID, profile_id: uuid.UUID, db: Db, user: Gestor
) -> Response:
    service.deactivate_profile(db, user, client_id, profile_id)
    return _redirect(f"/panel/clients/{client_id}")
