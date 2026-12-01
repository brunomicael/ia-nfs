# Spec Delta

## Purpose
Preencher os grupos de IBS/CBS da DPS com valores da calculadora oficial, sob aprovação do gestor, sem qualquer número vindo da IA.

## ADDED Requirements

### Requirement: Grupo preenchido só com cálculo oficial
Com `FEATURE_DPS_IBS_CBS` ligada, a DPS SHALL conter os grupos de IBS/CBS somente quando existir cálculo oficial `ok` para a versão do rascunho. Nenhum valor MUST vir da IA nem de estimativa própria.

#### Scenario: Cálculo disponível
- **WHEN** a versão do rascunho tem cálculo oficial `ok`
- **THEN** a DPS gerada traz os grupos de IBS/CBS com os valores do cálculo e é validada contra o XSD vigente

#### Scenario: Cálculo indisponível
- **WHEN** o cálculo está `erro` ou `indisponivel`
- **THEN** a DPS não é gerada com o grupo e a aprovação fica bloqueada com a explicação

### Requirement: Aprovação cobre o grupo
O snapshot de aprovação SHALL incluir o grupo de IBS/CBS e o hash do XML, e a aprovação MUST perder a validade se o rascunho ou o cálculo mudar.

#### Scenario: Valor editado após aprovar
- **WHEN** o gestor edita o valor depois de aprovar
- **THEN** o cálculo é refeito, a DPS é regenerada e a aprovação anterior deixa de valer

### Requirement: Flag desligada preserva o MVP
Com a flag desligada, a DPS MUST NOT conter IBS/CBS e a prévia continua só informativa.

#### Scenario: Flag desligada
- **WHEN** qualquer DPS é gerada com a flag desligada
- **THEN** não há elemento de IBS/CBS
