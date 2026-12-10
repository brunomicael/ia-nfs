# ai-cost-tracking Specification

## Purpose
Medir em dinheiro o gasto de IA por chamada, solicitação, tarefa e tenant, com a versão do prompt e o modelo exatos de cada chamada.

## Requirements

### Requirement: Versão de prompt e modelo em cada chamada
Toda chamada à IA registrada MUST guardar a versão do prompt e o identificador do modelo efetivamente usado.

#### Scenario: Chamada registrada
- **WHEN** o sistema chama a IA para uma solicitação
- **THEN** a linha de `llm_calls` traz `prompt_version` e `model_id`, e chamadas antigas sem esses valores continuam legíveis

### Requirement: Preços versionados em arquivo
O custo MUST ser calculado a partir de `config/pricing.yaml`, com preço de entrada e de saída por milhão de tokens, por modelo e data de vigência; o sistema MUST usar o preço vigente na data da chamada.

#### Scenario: Valor conhecido
- **WHEN** uma chamada tem 1.000 tokens de entrada e 500 de saída e o modelo tem preços conhecidos no arquivo
- **THEN** o custo calculado é exatamente o esperado, em `Decimal`

#### Scenario: Modelo sem preço
- **WHEN** a chamada usa um modelo ausente do arquivo
- **THEN** o custo fica "desconhecido" e é sinalizado no relatório, sem falhar a solicitação

### Requirement: Relatório de custo
O sistema SHALL agregar custo por solicitação, por tipo de tarefa e por tenant, com custo médio por nota, p95 de latência e percentual de escalonamentos ao modelo de fallback.

#### Scenario: Escalonamento
- **WHEN** uma solicitação precisou de duas chamadas (primário e fallback)
- **THEN** o custo da solicitação soma as duas e o escalonamento entra no percentual
