# Spec Delta

## ADDED Requirements

### Requirement: Sequência de numeração da DPS
O banco SHALL manter, por escritório e cliente, a série e o último número de DPS alocado, com unicidade de (cliente, série), e o rascunho MUST guardar a série e o número da DPS do seu pedido.

#### Scenario: Primeira alocação
- **WHEN** um cliente sem sequência gera sua primeira DPS
- **THEN** é criada a sequência e o número alocado é 1

#### Scenario: Sequência duplicada
- **WHEN** se tenta criar uma segunda sequência para o mesmo cliente e série
- **THEN** o banco rejeita a inserção
