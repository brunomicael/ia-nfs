# Spec Delta

## ADDED Requirements

### Requirement: Estado do escritório no health
O endpoint `/health` SHALL incluir `office` em `checks`, com `ok` quando existe exatamente um escritório e `not_configured` caso contrário, e esse valor MUST NOT, sozinho, alterar o status HTTP geral.

#### Scenario: Escritório configurado
- **WHEN** existe um escritório e banco e Redis respondem
- **THEN** `checks.office` é `ok` e a resposta é 200

#### Scenario: Escritório ausente
- **WHEN** nenhum escritório foi criado
- **THEN** `checks.office` é `not_configured` e a resposta continua 200
