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
