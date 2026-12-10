# ai-fault-injection Specification

## Purpose
Simular falhas do provedor de IA de forma reproduzível, para provar que nenhuma solicitação se perde e para calibrar o circuit breaker.

## Requirements

### Requirement: Falhas determinísticas
O injetor MUST envolver qualquer provider e, com semente e taxa configuráveis, produzir limite de taxa (429), timeout, saída inválida, recusa e latência extra; a mesma semente MUST gerar a mesma sequência de falhas.

#### Scenario: Reprodutibilidade
- **WHEN** duas execuções usam a mesma semente e taxa
- **THEN** as mesmas chamadas falham, com os mesmos tipos

### Requirement: Uso restrito a teste e experimento
O injetor MUST NOT ser selecionável em ambiente de produção.

#### Scenario: Ambiente de produção
- **WHEN** a aplicação inicia com `APP_ENV` diferente de `dev`/teste e o injetor configurado
- **THEN** a inicialização é recusada

### Requirement: Nenhuma solicitação perdida
Sob qualquer taxa de falha (0%, 20%, 50%), cada solicitação MUST terminar em estado conhecido (extraída ou `needs_human`); o experimento SHALL reportar recuperadas pelo retry, enviadas à fila humana, perdidas (critério: zero) e latência p95.

#### Scenario: 50% de falha
- **WHEN** 50% das chamadas falham
- **THEN** o total de solicitações processadas é igual ao de entrada e "perdidas" é 0
