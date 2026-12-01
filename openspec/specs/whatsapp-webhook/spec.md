# whatsapp-webhook Specification

## Purpose
Receber, de forma segura e idempotente, os eventos que a Meta envia para o número do escritório, entregando-os ao processamento assíncrono sem nunca responder ao cliente.

## Requirements

### Requirement: Verificação do webhook
O sistema SHALL responder ao `GET /webhooks/whatsapp` devolvendo `hub.challenge` quando `hub.mode` for `subscribe` e `hub.verify_token` coincidir com `WHATSAPP_VERIFY_TOKEN`, e MUST responder 403 caso contrário.

#### Scenario: Token correto
- **WHEN** a Meta envia `hub.mode=subscribe`, o token correto e `hub.challenge=1234`
- **THEN** a resposta é 200 com o corpo `1234`

#### Scenario: Token incorreto
- **WHEN** o token não coincide ou `WHATSAPP_VERIFY_TOKEN` não está configurado
- **THEN** a resposta é 403

### Requirement: Autenticação da origem
O sistema MUST validar `X-Hub-Signature-256` (HMAC-SHA256 do corpo bruto com `WHATSAPP_APP_SECRET`, comparação em tempo constante) em todo `POST`, e SHALL responder 401 sem processar nada quando a assinatura estiver ausente, inválida ou o segredo não estiver configurado.

#### Scenario: Assinatura inválida
- **WHEN** um `POST` chega com assinatura errada
- **THEN** a resposta é 401 e nenhuma mensagem, conversa ou job é criado

#### Scenario: Segredo não configurado
- **WHEN** `WHATSAPP_APP_SECRET` está vazio
- **THEN** todo `POST` recebe 401

### Requirement: Resposta rápida e processamento assíncrono
O sistema SHALL responder 200 ao `POST` válido em menos de 1 segundo, gravando a mensagem e enfileirando o processamento para o worker, e MUST NOT executar a identificação do cliente nem a criação da solicitação dentro da requisição.

#### Scenario: Mensagem de texto válida
- **WHEN** chega um `POST` assinado com uma mensagem de texto
- **THEN** a mensagem é gravada, um job é enfileirado e a resposta é 200 antes de qualquer solicitação existir

#### Scenario: Falha ao enfileirar
- **WHEN** o enfileiramento falha
- **THEN** a resposta é 503 para que a Meta reenvie, e a reentrega enfileira novamente sem duplicar a mensagem

### Requirement: Idempotência de mensagens
O sistema MUST tratar a mesma mensagem entregue mais de uma vez (mesmo `wa_message_id`) como uma só, gerando um único registro em `messages` e uma única solicitação.

#### Scenario: Entrega duplicada
- **WHEN** a Meta entrega o mesmo `POST` duas vezes
- **THEN** existe 1 mensagem e, após o processamento, 1 solicitação

#### Scenario: Entregas simultâneas
- **WHEN** duas entregas da mesma mensagem chegam ao mesmo tempo
- **THEN** ambas respondem 200 e existe 1 mensagem

### Requirement: Eventos de status de entrega
O sistema SHALL atualizar o estado de entrega (`sent`, `delivered`, `read`, `failed`) da mensagem de saída de mesmo `wa_message_id`, MUST NOT regredir um estado já mais avançado, e SHALL ignorar sem erro status de mensagens desconhecidas, nunca gerando solicitação.

#### Scenario: Status avança
- **WHEN** chega `delivered` para uma mensagem de saída em `sent`
- **THEN** o estado passa a `delivered`

#### Scenario: Status fora de ordem
- **WHEN** chega `sent` para uma mensagem já `read`
- **THEN** o estado continua `read`

#### Scenario: Mensagem desconhecida
- **WHEN** chega um status para um `wa_message_id` inexistente
- **THEN** a resposta é 200, nada é criado e o evento é apenas registrado em log

### Requirement: Respostas interativas
O webhook SHALL reconhecer respostas interativas (lista e botão), extrair o identificador escolhido e gravar a mensagem com o tipo `interactive`. Uma resposta interativa MUST NOT ser tratada como mídia nem enviada a `needs_human` por esse motivo.

#### Scenario: Resposta de lista
- **WHEN** chega um evento com `interactive.list_reply.id`
- **THEN** a mensagem é gravada com o identificador e processada como escolha do menu

#### Scenario: Reenvio da Meta
- **WHEN** o mesmo evento interativo é entregue duas vezes
- **THEN** existe um único registro, como nas demais mensagens
