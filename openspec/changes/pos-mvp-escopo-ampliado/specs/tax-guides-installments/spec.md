# Spec Delta

## Purpose
Obter guias recalculadas e consultar ou atualizar parcelamentos pelo órgão oficial, sob aprovação do gestor.

## ADDED Requirements

### Requirement: Guia obtida do órgão
Com `FEATURE_GUIDES` ligada, o sistema SHALL obter a guia (DAS) do órgão oficial para o período. O sistema MUST NOT calcular o valor por conta própria nem aceitar valor da IA.

#### Scenario: Pedido de nova guia
- **WHEN** o cliente pede a atualização da guia
- **THEN** a solicitação vai a `awaiting_review` com a guia devolvida pelo órgão, sem valor calculado localmente

### Requirement: Parcelamentos
O sistema SHALL consultar parcelamentos do cliente e, quando o gestor aprovar, executar a atualização permitida pelo órgão (ex.: emitir parcela). Ações sem aprovação MUST NOT ser executadas.

#### Scenario: Consulta
- **WHEN** o cliente pede a situação do parcelamento
- **THEN** o gestor vê a situação retornada pelo órgão antes de qualquer envio

### Requirement: Envio ao cliente pelo caminho aprovado
Guia ou comprovante SHALL ser enviado ao cliente somente pela ação do gestor, com aprovação do tipo envio.

#### Scenario: Envio
- **WHEN** o gestor aprova o envio da guia
- **THEN** a mensagem e o documento saem pelo caminho único de envio e ficam auditados
