# Spec Delta

## Purpose
Preparar e transmitir a declaração mensal de faturamento do Simples (PGDAS-D) somente após aprovação do gestor.

## ADDED Requirements

### Requirement: Preparação a partir das NFS-e emitidas
Com `FEATURE_PGDAS` ligada e pedido de declaração de cliente com procuração, o sistema SHALL montar a declaração do período a partir das NFS-e `issued`. A receita bruta MUST NOT vir da IA, e divergência com o que o cliente informou SHALL bloquear a aprovação com alerta.

#### Scenario: Pedido de declaração
- **WHEN** o cliente pede a declaração de faturamento
- **THEN** a solicitação vai a `awaiting_review` com a declaração preparada e a receita somada das NFS-e do período

#### Scenario: Sem procuração
- **WHEN** o cliente não tem procuração cadastrada
- **THEN** a solicitação vai a `needs_human`

### Requirement: Transmissão só após aprovação
A declaração SHALL ser transmitida ao órgão somente após aprovação do gestor, com snapshot do conteúdo aprovado. Alteração posterior MUST invalidar a aprovação.

#### Scenario: Sem aprovação
- **WHEN** não existe aprovação válida e não usada
- **THEN** nada é transmitido

### Requirement: Recibo guardado e auditado
O recibo SHALL ser guardado com hash e toda ação (preparar, aprovar, transmitir, resultado) MUST ser auditada. O envio do recibo ao cliente MUST ocorrer somente pelo caminho de envio com aprovação.

#### Scenario: Transmissão concluída
- **WHEN** o órgão aceita a declaração
- **THEN** o recibo fica em `documents` e a linha do tempo registra cada passo
