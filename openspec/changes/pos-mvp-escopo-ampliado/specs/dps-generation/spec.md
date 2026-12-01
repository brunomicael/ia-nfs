# Spec Delta

## MODIFIED Requirements

### Requirement: Ambiente de homologação
A DPS SHALL ser gerada com `tpAmb=2` por padrão e com `tpAmb=1` somente quando a emissão for em produção, para cliente habilitado, conforme `nfse-production-environment`. O emitente MUST permanecer o prestador e a versão do leiaute fixada.

#### Scenario: Ambiente fixo
- **WHEN** qualquer DPS é gerada sem emissão em produção
- **THEN** `tpAmb` é `2`, `tpEmit` é `1` e `versao` é a fixada

#### Scenario: Produção habilitada
- **WHEN** o cliente está habilitado e a emissão é em produção
- **THEN** `tpAmb` é `1`

### Requirement: DPS sem assinatura e sem grupo IBS/CBS
A DPS gerada SHALL ser um XML não assinado e MUST NOT conter o grupo de IBS/CBS nem valores de CBS/IBS, exceto quando `FEATURE_DPS_IBS_CBS` estiver ligada e existir cálculo oficial, conforme `dps-ibs-cbs-groups`.

#### Scenario: Conteúdo gerado
- **WHEN** a DPS é gerada com a flag desligada
- **THEN** não há elemento de assinatura nem de IBS/CBS
