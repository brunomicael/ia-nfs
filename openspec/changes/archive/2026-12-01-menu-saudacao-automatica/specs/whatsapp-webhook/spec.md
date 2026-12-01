# Spec Delta

## ADDED Requirements

### Requirement: Respostas interativas
O webhook SHALL reconhecer respostas interativas (lista e botão), extrair o identificador escolhido e gravar a mensagem com o tipo `interactive`. Uma resposta interativa MUST NOT ser tratada como mídia nem enviada a `needs_human` por esse motivo.

#### Scenario: Resposta de lista
- **WHEN** chega um evento com `interactive.list_reply.id`
- **THEN** a mensagem é gravada com o identificador e processada como escolha do menu

#### Scenario: Reenvio da Meta
- **WHEN** o mesmo evento interativo é entregue duas vezes
- **THEN** existe um único registro, como nas demais mensagens
