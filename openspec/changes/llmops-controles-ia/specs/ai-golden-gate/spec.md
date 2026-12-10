# Spec Delta

## Purpose
Impedir que um prompt ou modelo pior chegue a uso, medindo-o contra casos com resposta esperada antes da liberação.

## ADDED Requirements

### Requirement: Golden set com resposta esperada por campo
O repositório MUST ter um conjunto de casos em `tests/golden/`, derivado de `tests/fixtures/messages/cases.json`, com a resposta esperada por campo (intenção, valor, perfil, campos faltantes).

#### Scenario: Avaliação
- **WHEN** o avaliador roda sobre o conjunto
- **THEN** reporta acurácia por campo, custo médio por nota e taxa de escalonamento

### Requirement: Gate no CI
O fluxo de CI MUST falhar quando a acurácia ficar abaixo do mínimo configurado ou o custo por nota acima do limite configurado; o CI MUST NOT chamar serviço externo real.

#### Scenario: Caso propositalmente ruim
- **WHEN** o avaliador recebe um provider que erra de propósito
- **THEN** o gate falha com a causa explicada

#### Scenario: Prompt equivalente
- **WHEN** o provider fake devolve as respostas esperadas
- **THEN** o gate passa

### Requirement: Avaliação com modelo real fora do CI
A medição com o modelo real SHALL continuar em `tests/manual/` com flag explícita, e seus resultados MUST ser registrados como medição, não como parâmetro.

#### Scenario: Sem flag
- **WHEN** o CI roda
- **THEN** a avaliação manual é ignorada
