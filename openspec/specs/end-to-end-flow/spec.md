# end-to-end-flow Specification

## Purpose
Definir o comportamento do fluxo completo do MVP e dos casos de exceção, como roteiro de demonstração executável que protege as regras invioláveis.

## Requirements

### Requirement: Caminho feliz sem envio antecipado
Do recebimento da mensagem até a aprovação da emissão, nenhuma mensagem SHALL ser enviada ao cliente. O primeiro envio MUST ocorrer somente na ação "Enviar ao cliente" do gestor.

#### Scenario: Pedido de nota
- **WHEN** o cliente cadastrado pede uma NFS-e de R$ 1.500,00 de pintura
- **THEN** o pedido chega a `awaiting_review` com valor, perfil, DPS válida e resumo, e o cliente não recebe nada

#### Scenario: Da aprovação ao envio
- **WHEN** o gestor aprova, a emissão é autorizada, o DANFSe é gerado e o gestor envia
- **THEN** o pedido passa por `approved_emission`, `issued` e `ready_to_send` até `sent`, e o status de entrega e leitura aparece no detalhe

### Requirement: Pedidos fora do fluxo fiscal
Pedido fora do escopo (ex.: declaração de faturamento) e remetente desconhecido SHALL aparecer na fila como `needs_human`, sem execução e sem resposta ao cliente.

#### Scenario: Declaração de faturamento
- **WHEN** o cliente pede a declaração de faturamento
- **THEN** o pedido fica `needs_human` com a intenção correta e nada é emitido nem enviado

#### Scenario: Número desconhecido
- **WHEN** chega mensagem de número não cadastrado
- **THEN** surge uma solicitação `unknown_sender` na fila e nenhuma resposta é enviada

### Requirement: Pedido sem valor
Pedido sem valor SHALL ficar em `awaiting_info` com os campos faltantes e um texto de pergunta sugerido, que só chega ao cliente por ação do gestor.

#### Scenario: Valor ausente
- **WHEN** a mensagem não informa o valor
- **THEN** o pedido é `awaiting_info`, o painel sugere a pergunta e nada é enviado até o gestor clicar

### Requirement: DPS rejeitada
Rejeição da API NFS-e SHALL levar o pedido a `emission_error` com o erro legível; após o gestor corrigir o rascunho, o pedido volta a `awaiting_review` e pode ser reaprovado.

#### Scenario: Rejeição e reaprovação
- **WHEN** a API rejeita a DPS, o gestor edita o rascunho e aprova de novo
- **THEN** a nova emissão usa uma aprovação nova e a antiga permanece consumida

### Requirement: Nenhuma emissão ou envio sem aprovação
O sistema SHALL recusar emissão sem aprovação `approve_emission` válida e envio sem aprovação `approve_send` válida, em qualquer ponto do roteiro.

#### Scenario: Tentativas diretas
- **WHEN** a emissão ou o envio é chamado sem aprovação válida
- **THEN** nada é transmitido, o estado não muda e a recusa é auditada
