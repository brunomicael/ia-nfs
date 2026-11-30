# health-monitoring Specification

## Purpose
Permitir que a infraestrutura e o desenvolvedor verifiquem rapidamente se a API e suas dependências estão operacionais.

## Requirements

### Requirement: Endpoint de saúde
O sistema SHALL expor `GET /health` sem autenticação, retornando JSON com o status geral e o status individual de cada dependência (`database`, `redis`, `danfse`, `rtc_simples`).

#### Scenario: Todas as dependências ativas disponíveis
- **WHEN** PostgreSQL e Redis respondem
- **THEN** `/health` retorna HTTP 200 com status geral `ok`

#### Scenario: Banco indisponível
- **WHEN** o PostgreSQL não responde
- **THEN** `/health` retorna HTTP 503 com `database` indicando falha e sem expor credenciais ou detalhes internos de conexão

### Requirement: Dependências ainda não implantadas
O sistema SHALL reportar `danfse` e `rtc_simples` como `not_configured` enquanto suas URLs não estiverem definidas, e esse estado MUST NOT tornar o status geral indisponível.

#### Scenario: DANFSe e RTC não configurados
- **WHEN** `DANFSE_URL` e `RTC_SIMPLES_URL` não estão definidas
- **THEN** `/health` retorna 200 e lista ambos como `not_configured`

### Requirement: Estado do escritório no health
O endpoint `/health` SHALL incluir `office` em `checks`, com `ok` quando existe exatamente um escritório e `not_configured` caso contrário, e esse valor MUST NOT, sozinho, alterar o status HTTP geral.

#### Scenario: Escritório configurado
- **WHEN** existe um escritório e banco e Redis respondem
- **THEN** `checks.office` é `ok` e a resposta é 200

#### Scenario: Escritório ausente
- **WHEN** nenhum escritório foi criado
- **THEN** `checks.office` é `not_configured` e a resposta continua 200

### Requirement: Prontidão do gerador DANFSe
Com `DANFSE_URL` definida, `/health` SHALL consultar o endpoint de prontidão do gerador (`/health/ready`) e reportar `danfse` como `ok` quando ele responde 200 e `unavailable` caso contrário. Esse resultado MUST NOT, sozinho, alterar o status HTTP geral.

#### Scenario: Gerador pronto
- **WHEN** o gerador responde 200 em `/health/ready`
- **THEN** `checks.danfse` é `ok`

#### Scenario: Gerador indisponível
- **WHEN** o gerador responde 503 ou não responde
- **THEN** `checks.danfse` é `unavailable` e, com banco e Redis ativos, a resposta continua 200

### Requirement: Prontidão da Calculadora RTC
Com `RTC_SIMPLES_URL` definida, `/health` SHALL consultar o endpoint de versão da calculadora e reportar `rtc_simples` como `ok` quando ele responde 200 e `unavailable` caso contrário. Esse resultado MUST NOT, sozinho, alterar o status HTTP geral.

#### Scenario: Calculadora pronta
- **WHEN** a calculadora responde 200 em `/api/versao`
- **THEN** `checks.rtc_simples` é `ok`

#### Scenario: Calculadora indisponível
- **WHEN** a calculadora não responde
- **THEN** `checks.rtc_simples` é `unavailable` e, com banco e Redis ativos, a resposta continua 200
