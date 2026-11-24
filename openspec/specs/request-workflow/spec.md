# request-workflow Specification

## Purpose
Garantir que toda solicitação percorra somente transições previstas no ciclo de vida do produto, com cada mudança de estado auditada.

## Requirements

### Requirement: Estados e transições do ciclo de vida
O sistema SHALL permitir somente as transições do ciclo de vida: `received` → `processing`; `processing` → `needs_human`, `awaiting_info` ou `awaiting_review`; `awaiting_info` → `awaiting_review`; `awaiting_review` → `rejected` ou `approved_emission`; `approved_emission` → `blocked_credentialing`, `emission_error` ou `issued`; `blocked_credentialing` → `approved_emission`; `emission_error` → `awaiting_review`; `issued` → `ready_to_send`; `ready_to_send` → `sent`.

#### Scenario: Transição prevista
- **WHEN** uma solicitação `received` passa para `processing`
- **THEN** o estado muda e a transição é registrada

#### Scenario: Transição fora do ciclo
- **WHEN** se tenta levar `needs_human` para `approved_emission`
- **THEN** a operação falha e o estado não muda

### Requirement: Cancelamento e estados finais
O gestor SHALL poder cancelar qualquer solicitação que não esteja em estado final, e `rejected`, `sent` e `cancelled` MUST ser finais, sem transição de saída.

#### Scenario: Cancelar solicitação em revisão
- **WHEN** uma solicitação `awaiting_review` é cancelada
- **THEN** o estado passa a `cancelled`

#### Scenario: Estado final
- **WHEN** se tenta alterar uma solicitação `cancelled`
- **THEN** a operação falha

### Requirement: Auditoria de toda transição
Toda transição realizada SHALL gerar registro em `audit_logs` com autor, estado de origem, estado de destino, motivo e instante, e toda tentativa inválida MUST gerar registro com resultado de erro e levantar exceção explícita.

#### Scenario: Transição válida auditada
- **WHEN** a análise de IA leva uma solicitação a `awaiting_review`
- **THEN** existe registro com ator `system`, origem `processing` e destino `awaiting_review`

#### Scenario: Transição inválida auditada
- **WHEN** uma transição inválida é tentada
- **THEN** existe registro de erro com origem, destino pretendido e autor, e a exceção identifica as duas pontas

### Requirement: Ponto único de mudança de estado
Nenhum código fora da máquina de estados SHALL gravar diretamente o status de uma solicitação existente; o recebimento, a análise de IA e as ferramentas MUST usar a máquina.

#### Scenario: Gravação direta
- **WHEN** o código-fonte da aplicação é inspecionado
- **THEN** não há atribuição direta de `status` a solicitações fora de `core/workflow`

### Requirement: Concorrência segura
Duas transições simultâneas da mesma solicitação MUST ser serializadas, e a segunda SHALL ser avaliada contra o estado já alterado pela primeira.

#### Scenario: Duas aprovações ao mesmo tempo
- **WHEN** dois pedidos de aprovação chegam juntos para a mesma solicitação
- **THEN** apenas um é aplicado e o outro falha por transição inválida
