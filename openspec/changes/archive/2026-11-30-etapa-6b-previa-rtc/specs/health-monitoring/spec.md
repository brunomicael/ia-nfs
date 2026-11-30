# Spec Delta

## ADDED Requirements

### Requirement: Prontidão da Calculadora RTC
Com `RTC_SIMPLES_URL` definida, `/health` SHALL consultar o endpoint de versão da calculadora e reportar `rtc_simples` como `ok` quando ele responde 200 e `unavailable` caso contrário. Esse resultado MUST NOT, sozinho, alterar o status HTTP geral.

#### Scenario: Calculadora pronta
- **WHEN** a calculadora responde 200 em `/api/versao`
- **THEN** `checks.rtc_simples` é `ok`

#### Scenario: Calculadora indisponível
- **WHEN** a calculadora não responde
- **THEN** `checks.rtc_simples` é `unavailable` e, com banco e Redis ativos, a resposta continua 200
