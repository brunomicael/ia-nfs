# Spec Delta

## MODIFIED Requirements

### Requirement: Nenhuma resposta ao remetente
O sistema MUST NOT enviar mensagem ao número remetente (saudação, confirmação ou pergunta) em nenhum dos fluxos de recebimento, **exceto** as mensagens automáticas permitidas de `client-greeting-menu` e `guided-intake`, enviadas somente a contato autorizado de cliente ativo, com a chave geral e a habilitação do escritório ligadas. Número desconhecido, contato sem permissão e cliente inativo MUST NOT receber nenhuma mensagem.

#### Scenario: Qualquer fluxo de entrada
- **WHEN** uma mensagem é recebida, processada e a solicitação criada, seja de cliente conhecido, desconhecido ou sem permissão, com o envio automático desligado
- **THEN** nenhuma requisição de saída é feita à API de mensagens do WhatsApp

#### Scenario: Remetente sem direito a resposta
- **WHEN** o envio automático está ligado e um número desconhecido envia "oi"
- **THEN** nenhuma mensagem é enviada

## ADDED Requirements

### Requirement: Roteamento por fluxo ativo
Com um fluxo guiado ativo na conversa, a mensagem recebida SHALL ser tratada como resposta ao fluxo, e MUST NOT abrir uma solicitação separada nem seguir o agrupamento por janela de 20 s.

#### Scenario: Resposta durante o fluxo
- **WHEN** o cliente responde à pergunta do valor com um fluxo ativo
- **THEN** a resposta é registrada no fluxo e nenhuma solicitação nova é criada
