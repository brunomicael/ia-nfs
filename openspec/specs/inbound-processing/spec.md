# inbound-processing Specification

## Purpose
Transformar cada mensagem recebida em uma solicitação rastreável, identificando o cliente pelo telefone e encaminhando ao gestor tudo o que o sistema não deve tratar sozinho.

## Requirements

### Requirement: Identificação do cliente pelo telefone
O sistema SHALL vincular a conversa e a solicitação ao cliente cujo contato (`client_contacts`) tenha o telefone remetente, comparando em E.164 e aceitando a variação com e sem o 9º dígito de celulares brasileiros.

#### Scenario: Telefone cadastrado
- **WHEN** chega uma mensagem de `+5531999999999`, contato autorizado de um cliente ativo
- **THEN** a conversa e a solicitação ficam vinculadas a esse cliente e a solicitação nasce com status `received`

#### Scenario: Número sem o 9º dígito
- **WHEN** a Meta envia `553199999999` e o contato está cadastrado como `+5531999999999`
- **THEN** o cliente é identificado normalmente

### Requirement: Remetente desconhecido
O sistema SHALL criar uma conversa sem cliente e uma solicitação `needs_human` com intenção `unknown_sender` quando o telefone não pertencer a nenhum contato.

#### Scenario: Número não cadastrado
- **WHEN** chega uma mensagem de um telefone sem cadastro
- **THEN** a solicitação aparece como `needs_human` / `unknown_sender` e nenhuma resposta é enviada

### Requirement: Remetente sem permissão
O sistema SHALL criar a solicitação como `needs_human`, com o motivo em `review_notes`, quando o contato não tiver `autorizado_a_solicitar` ou o cliente estiver inativo.

#### Scenario: Contato não autorizado
- **WHEN** o contato existe mas `autorizado_a_solicitar` é falso
- **THEN** a solicitação é `needs_human`, vinculada ao cliente, com o motivo registrado

#### Scenario: Cliente inativo
- **WHEN** o cliente do contato está com situação `inativo`
- **THEN** a solicitação é `needs_human` com o motivo registrado

### Requirement: Mídia e tipos não textuais
O sistema SHALL gravar mensagens de imagem, documento e áudio com seus metadados e criar a solicitação como `needs_human`, sem interpretar o conteúdo nesta etapa.

#### Scenario: Imagem recebida
- **WHEN** um cliente autorizado envia uma imagem
- **THEN** a mensagem é gravada com o tipo `image` e a solicitação é `needs_human` com o motivo "mídia não interpretada"

### Requirement: Nenhuma resposta ao remetente
O sistema MUST NOT enviar qualquer mensagem ao número remetente (saudação, confirmação ou pergunta) em nenhum dos fluxos de recebimento.

#### Scenario: Qualquer fluxo de entrada
- **WHEN** uma mensagem é recebida, processada e a solicitação criada, seja de cliente conhecido, desconhecido ou sem permissão
- **THEN** nenhuma requisição de saída é feita à API de mensagens do WhatsApp

### Requirement: Processamento idempotente
O processamento de uma mensagem SHALL criar no máximo uma solicitação por mensagem, mesmo se o job for executado mais de uma vez.

#### Scenario: Job repetido
- **WHEN** o job da mesma mensagem roda duas vezes
- **THEN** existe uma única solicitação para a mensagem

### Requirement: Auditoria do recebimento
O sistema MUST registrar em `audit_logs` o recebimento de cada mensagem e a criação de cada solicitação, com ator `system`, sem gravar o telefone completo nos detalhes.

#### Scenario: Mensagem processada
- **WHEN** uma mensagem é recebida e vira solicitação
- **THEN** existem registros de `message_received` e `request_created` com telefone mascarado
