# Spec Delta

## ADDED Requirements

### Requirement: Prontidão do gerador DANFSe
Com `DANFSE_URL` definida, `/health` SHALL consultar o endpoint de prontidão do gerador (`/health/ready`) e reportar `danfse` como `ok` quando ele responde 200 e `unavailable` caso contrário. Esse resultado MUST NOT, sozinho, alterar o status HTTP geral.

#### Scenario: Gerador pronto
- **WHEN** o gerador responde 200 em `/health/ready`
- **THEN** `checks.danfse` é `ok`

#### Scenario: Gerador indisponível
- **WHEN** o gerador responde 503 ou não responde
- **THEN** `checks.danfse` é `unavailable` e, com banco e Redis ativos, a resposta continua 200
