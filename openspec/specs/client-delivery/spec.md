# client-delivery Specification

## Purpose
Entregar ao cliente, pelo WhatsApp, o DANFSe ou uma pergunta de esclarecimento somente por ação explícita do gestor, com guarda técnica que impede qualquer outro caminho de envio.

## Requirements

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

### Requirement: Aprovação de envio de uso único
`send_to_client()` SHALL exigir um `approval_id` de ação `approve_send`, do mesmo pedido, ainda não usado e cujo snapshot (tipo, texto final, hash do documento) seja idêntico ao conteúdo a enviar. A aprovação MUST ser marcada como usada e confirmada antes da chamada à Meta.

#### Scenario: Sem aprovação
- **WHEN** `send_to_client()` é chamada sem `approval_id` válido
- **THEN** nada é enviado e a recusa é auditada

#### Scenario: Aprovação reutilizada
- **WHEN** a mesma aprovação é usada duas vezes
- **THEN** a segunda chamada é recusada e o cliente recebe no máximo uma mensagem

#### Scenario: Conteúdo alterado após aprovar
- **WHEN** o texto ou o PDF difere do snapshot aprovado
- **THEN** o envio é recusado

### Requirement: Envio apenas pelo gestor
`POST /requests/{id}/send` SHALL ser acessível só ao papel `gestor`, com proteção CSRF, e SHALL aceitar o texto editado pelo gestor. O destino MUST ser o contato autorizado que originou a solicitação.

#### Scenario: Operador
- **WHEN** um operador chama o envio
- **THEN** a resposta é 403 e nada é enviado

#### Scenario: Estado inválido
- **WHEN** o pedido não está em `ready_to_send` (nem `awaiting_info`, para pergunta)
- **THEN** a resposta é 409 e nada é enviado

### Requirement: Envio do DANFSe dentro da janela de 24 h
Com mensagem recebida do cliente nas últimas 24 h, o sistema SHALL enviar o texto e o PDF do DANFSe (conferido por hash) e, com sucesso, levar o pedido a `sent`.

#### Scenario: Janela aberta
- **WHEN** o gestor envia um pedido `ready_to_send` com janela aberta
- **THEN** o cliente recebe texto e PDF, a mensagem de saída é gravada e o pedido vira `sent`

#### Scenario: PDF adulterado
- **WHEN** o hash do PDF armazenado não confere
- **THEN** o envio é recusado e o pedido continua `ready_to_send`

### Requirement: Template fora da janela
Com a janela fechada, o sistema SHALL enviar apenas o template `WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO` e MUST manter o pedido em `ready_to_send`. Sem template configurado, o envio MUST ser recusado com mensagem clara.

#### Scenario: Janela fechada com template
- **WHEN** o gestor envia com janela fechada e template configurado
- **THEN** só o template é enviado e o pedido segue `ready_to_send`

#### Scenario: Janela fechada sem template
- **WHEN** o template não está configurado
- **THEN** nada é enviado e o gestor vê o motivo

### Requirement: Pergunta de esclarecimento
O gestor SHALL poder enviar, por este mesmo caminho, o texto de pergunta (sugerido e editável) em `awaiting_info`, sem alterar o estado do pedido.

#### Scenario: Pergunta enviada
- **WHEN** o gestor envia a pergunta em `awaiting_info`
- **THEN** o texto vai ao cliente e o pedido continua `awaiting_info`

### Requirement: Falha de envio
Erro da Meta ou de rede SHALL gravar a mensagem de saída como `failed`, auditar e mostrar erro legível, sem mudar o estado do pedido nem reenviar automaticamente.

#### Scenario: Meta recusa
- **WHEN** a API responde erro
- **THEN** o pedido continua `ready_to_send` e o gestor pode tentar de novo com nova aprovação

### Requirement: Status de entrega
Eventos `sent`, `delivered`, `read` e `failed` da Meta SHALL atualizar a mensagem de saída correspondente (sem regredir) e o último status MUST aparecer no detalhe da solicitação.

#### Scenario: Entregue e lido
- **WHEN** chegam `delivered` e depois `read` para a mensagem enviada
- **THEN** o detalhe mostra "lida"

### Requirement: Auditoria do envio
Todo envio, recusa e falha SHALL gerar `audit_logs` com o gestor como autor, sem o corpo da mensagem nem o conteúdo do PDF.

#### Scenario: Linha do tempo
- **WHEN** um envio conclui
- **THEN** a linha do tempo mostra o evento com autor e horário
