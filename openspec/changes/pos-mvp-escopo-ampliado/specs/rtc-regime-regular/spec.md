# Spec Delta

## Purpose
Calcular CBS e IBS de clientes do regime regular pela Calculadora RTC oficial, como prévia para o gestor, sem inventar valores.

## ADDED Requirements

### Requirement: Cálculo pelo regime regular
Com `FEATURE_RTC_REGIME_REGULAR` ligada, o sistema SHALL calcular a prévia de CBS/IBS pela Calculadora RTC – Regime Regular para clientes com `opcao_ibs_cbs = regime_regular`, a partir de DPS válida, e MUST registrar o resultado em `tax_calculations` com a versão da calculadora e da base.

#### Scenario: Cliente do regime regular
- **WHEN** a DPS de um cliente com `regime_regular` fica válida
- **THEN** a prévia é calculada pela calculadora do regime regular e vinculada à versão do rascunho

#### Scenario: Flag desligada
- **WHEN** a flag está desligada
- **THEN** a prévia fica `indisponivel` com o motivo "calculadora do regime regular não habilitada", como no MVP

### Requirement: Falha não bloqueia
Erro ou indisponibilidade da calculadora do regime regular SHALL registrar `erro` ou `indisponivel` e MUST NOT impedir que a solicitação siga para revisão.

#### Scenario: Calculadora fora do ar
- **WHEN** o container não responde dentro do tempo limite
- **THEN** a solicitação chega à fila com "prévia indisponível"

### Requirement: Calculadora oficial fixada e sem modificação
O container SHALL ser construído do código oficial fixado em tag, sem modificá-lo, e uma regressão com casos gravados MUST detectar mudança de resultado ao atualizar a versão.

#### Scenario: Atualização de versão
- **WHEN** a versão fixada muda
- **THEN** a suíte de regressão do regime regular é executada e diferenças são apontadas
