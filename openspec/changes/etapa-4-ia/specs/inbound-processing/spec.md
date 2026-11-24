# Spec Delta

## ADDED Requirements

### Requirement: Agrupamento de mensagens em sequência
Mensagens de texto do mesmo cliente autorizado recebidas dentro da janela de agrupamento (`AI_GROUP_WINDOW_SECONDS`) SHALL ser anexadas à mesma solicitação ainda `received`, em vez de abrir uma nova por mensagem.

#### Scenario: Três mensagens seguidas
- **WHEN** o cliente envia 3 mensagens com menos de 20 segundos entre elas
- **THEN** existe uma única solicitação com as 3 mensagens, analisada depois do silêncio da janela

#### Scenario: Mensagem após a análise
- **WHEN** chega uma mensagem depois de a solicitação anterior já ter saído de `received`
- **THEN** uma nova solicitação é criada

### Requirement: Encaminhamento para a análise de IA
Toda solicitação criada como `received` para cliente autorizado SHALL ter sua análise enfileirada para depois da janela de agrupamento, e solicitações `needs_human` desde a entrada MUST NOT ser enviadas à IA.

#### Scenario: Cliente autorizado
- **WHEN** a primeira mensagem de um cliente autorizado vira solicitação
- **THEN** um job de análise é agendado para depois da janela

#### Scenario: Remetente desconhecido
- **WHEN** a solicitação nasce `needs_human` por remetente desconhecido
- **THEN** nenhuma análise de IA é agendada
