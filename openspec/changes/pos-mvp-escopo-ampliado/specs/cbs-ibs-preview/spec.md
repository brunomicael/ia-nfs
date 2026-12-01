# Spec Delta

## MODIFIED Requirements

### Requirement: A prévia nunca altera a DPS
O resultado da prévia MUST NOT alterar a DPS, o rascunho, a aprovação, os valores nem o estado da solicitação enquanto `FEATURE_DPS_IBS_CBS` estiver desligada. Com a flag ligada, somente o fluxo de `dps-ibs-cbs-groups` SHALL usar o cálculo oficial para preencher a DPS, sempre sob nova aprovação do gestor.

#### Scenario: DPS idêntica após a prévia
- **WHEN** uma prévia é calculada para uma versão do rascunho
- **THEN** o XML da DPS e o seu hash são idênticos aos de antes do cálculo, e o snapshot de aprovação continua válido
