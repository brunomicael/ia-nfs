# Spec Delta

## ADDED Requirements

### Requirement: Bloco de envio ao cliente
O detalhe da solicitação SHALL mostrar, para o gestor, o estado da janela de 24 h, o texto editável da mensagem, o PDF a ser anexado e o botão "Enviar ao cliente" em `ready_to_send`; em `awaiting_info`, o texto de pergunta sugerido com botão de envio. O operador MUST NOT ver os botões de envio.

#### Scenario: Pronta para enviar
- **WHEN** o gestor abre um pedido `ready_to_send`
- **THEN** vê a janela (aberta/fechada), o texto editável e o botão de envio

#### Scenario: Operador
- **WHEN** um operador abre o mesmo pedido
- **THEN** não há botão de envio

#### Scenario: Status de entrega
- **WHEN** a mensagem enviada foi lida
- **THEN** o detalhe mostra o status "lida" com horário
