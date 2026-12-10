# ai-golden-gate Specification

## Purpose
Impedir que um prompt ou modelo pior chegue a uso, medindo-o contra casos com resposta esperada antes da liberação.

## Requirements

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
A medição com o modelo real SHALL exigir flag e chave explícitas (`RUN_LLM_EVAL=1` e uma chave de desenvolvimento), MUST NOT rodar no CI nem por acidente, e seus resultados MUST ser registrados como medição, não como parâmetro. No CI o avaliador SHALL usar um provider de referência que repete as respostas esperadas, de modo que o gate protege o código (decisão, parsers, escalonamento) e não o modelo.

#### Scenario: Sem flag
- **WHEN** a avaliação com o modelo real é pedida sem `RUN_LLM_EVAL=1` ou sem chave
- **THEN** nada é chamado e o comando termina com código de recusa

#### Scenario: CI
- **WHEN** o CI roda o gate
- **THEN** usa o provider de referência, sem chave e sem rede
