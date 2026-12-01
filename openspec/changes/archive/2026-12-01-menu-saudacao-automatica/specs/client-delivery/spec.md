# Spec Delta

## MODIFIED Requirements

### Requirement: Único ponto de envio ao cliente
O sistema SHALL enviar mensagens a clientes exclusivamente pelo módulo de entrega: `send_to_client()` para tudo que depende de aprovação do gestor e `send_automatic()` somente para as mensagens automáticas permitidas (menu, coleta e confirmação de registro). Nenhum outro módulo MUST importar o cliente de envio do WhatsApp nem chamar suas operações de envio. `send_automatic()` MUST resolver o texto num catálogo fechado a partir do tipo da mensagem, MUST NOT aceitar texto livre e MUST NOT enviar documento, valor nem dado fiscal.

#### Scenario: Inspeção estática
- **WHEN** o teste da guarda analisa o código de `core`, `modules` e `apps`
- **THEN** só `modules/delivery` e a composição do app referenciam o cliente de envio

#### Scenario: Fluxos automáticos não enviam
- **WHEN** recebimento, análise, emissão, DANFSe e prévia RTC rodam com um cliente de envio falso e o envio automático desligado
- **THEN** o falso não registra nenhuma chamada

#### Scenario: Envio automático restrito
- **WHEN** o envio automático está ligado e uma saudação chega
- **THEN** o falso registra apenas uma mensagem de texto do tipo menu, sem documento nem valor

#### Scenario: Tipo fora da lista
- **WHEN** `send_automatic()` é chamada com um tipo que não está no catálogo
- **THEN** a chamada é recusada, nada é enviado e a recusa é auditada
