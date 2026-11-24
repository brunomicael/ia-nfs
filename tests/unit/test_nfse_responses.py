import json

import pytest

from modules.nfse.response_handler import (
    Authorized,
    NotAuthorized,
    Rejected,
    Unavailable,
    decode_gzip_b64,
    encode_gzip_b64,
    parse_submit_response,
)

CHAVE = "31062002112223330001815500000000000000000000000001"
XML = "<NFSe xmlns='http://www.sped.fazenda.gov.br/nfse'><infNFSe/></NFSe>"


def ok_body(**kw: object) -> str:
    base = {"chaveAcesso": CHAVE, "nfseXmlGZipB64": encode_gzip_b64(XML), "idDps": "DPS1",
            "alertas": [{"descricao": "atenção X"}, "outro"]}  # fmt: skip
    return json.dumps({**base, **kw})


def test_gzip_base64_round_trip_with_accents() -> None:
    text = "<a>ção — ñ</a>"
    assert decode_gzip_b64(encode_gzip_b64(text)) == text


def test_authorization() -> None:
    result = parse_submit_response(201, ok_body())
    assert isinstance(result, Authorized)
    assert (result.chave_acesso, result.nfse_xml, result.id_dps) == (CHAVE, XML, "DPS1")
    assert result.alertas == ["atenção X", "outro"] and result.http_status == 201
    assert isinstance(parse_submit_response(200, ok_body()), Authorized)


def test_key_capitalization_variants_are_accepted() -> None:
    body = json.dumps({"ChaveAcesso": CHAVE, "NfseXmlGZipB64": encode_gzip_b64(XML)})
    assert isinstance(parse_submit_response(200, body), Authorized)
    assert isinstance(parse_submit_response(200, body.encode()), Authorized)  # bytes too


@pytest.mark.parametrize(
    "body",
    [
        {"erro": [{"codigo": "E0123", "descricao": "CNPJ inválido", "complemento": "campo prest"}]},
        {
            "erros": [
                {"Codigo": "E0123", "Descricao": "CNPJ inválido", "Complemento": "campo prest"}
            ]
        },
        {"Erro": {"codigo": "E0123", "descricao": "CNPJ inválido", "complemento": "campo prest"}},
    ],
)
def test_rejection_shapes(body: dict[str, object]) -> None:
    result = parse_submit_response(400, json.dumps(body))
    assert isinstance(result, Rejected) and result.http_status == 400
    (error,) = result.erros
    assert (error.codigo, error.descricao, error.complemento) == (
        "E0123",
        "CNPJ inválido",
        "campo prest",
    )
    assert error.text() == "E0123: CNPJ inválido (campo prest)"


def test_multiple_errors_and_plain_string_errors() -> None:
    body = json.dumps(
        {"erros": [{"codigo": "E1", "descricao": "a"}, {"codigo": "E2", "descricao": "b"}, "texto"]}
    )
    result = parse_submit_response(422, body)
    assert isinstance(result, Rejected)
    assert [e.text() for e in result.erros] == ["E1: a", "E2: b", "texto"]


def test_errors_with_http_200_are_still_a_rejection() -> None:
    result = parse_submit_response(200, json.dumps({"erro": [{"codigo": "E9", "descricao": "x"}]}))
    assert isinstance(result, Rejected)


@pytest.mark.parametrize("body", ["", "not json", "[]", "{}", '{"foo": 1}'])
def test_a_4xx_without_parseable_errors_is_still_a_readable_rejection(body: str) -> None:
    result = parse_submit_response(400, body)
    assert isinstance(result, Rejected)
    assert "HTTP 400" in result.erros[0].descricao


@pytest.mark.parametrize("status", [401, 403])
def test_credentialing_refusal(status: int) -> None:
    result = parse_submit_response(status, "<html>denied</html>")
    assert isinstance(result, NotAuthorized) and result.http_status == status
    assert "certificado" in result.mensagem


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504])
def test_transient_statuses_are_unavailable_not_rejections(status: int) -> None:
    result = parse_submit_response(status, "boom")
    assert isinstance(result, Unavailable) and result.http_status == status


@pytest.mark.parametrize(
    "body",
    [
        "{}",
        "lixo",
        json.dumps({"chaveAcesso": CHAVE}),  # key without XML
        json.dumps({"nfseXmlGZipB64": encode_gzip_b64(XML)}),  # XML without key
        json.dumps({"chaveAcesso": CHAVE, "nfseXmlGZipB64": "!!!não-é-base64!!!"}),
    ],
)
def test_an_unexpected_2xx_is_unavailable_so_the_caller_rechecks(body: str) -> None:
    result = parse_submit_response(200, body)
    assert isinstance(result, Unavailable) and "verificada" in result.motivo
