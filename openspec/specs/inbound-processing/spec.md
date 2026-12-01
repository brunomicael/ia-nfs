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
O sistema MUST NOT enviar mensagem ao número remetente (saudação, confirmação ou pergunta) em nenhum dos fluxos de recebimento, **exceto** as mensagens automáticas permitidas de `client-greeting-menu` e `guided-intake`, enviadas somente a contato autorizado de cliente ativo, com a chave geral e a habilitação do escritório ligadas. Número desconhecido, contato sem permissão e cliente inativo MUST NOT receber nenhuma mensagem.

#### Scenario: Qualquer fluxo de entrada
- **WHEN** uma mensagem é recebida, processada e a solicitação criada, seja de cliente conhecido, desconhecido ou sem permissão, com o envio automático desligado
- **THEN** nenhuma requisição de saída é feita à API de mensagens do WhatsApp

#### Scenario: Remetente sem direito a resposta
- **WHEN** o envio automático está ligado e um número desconhecido envia "oi"
- **THEN** nenhuma mensagem é enviada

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

### Requirement: Agrupamento de mensagens em sequência
Mensagens de texto do mesmo cliente autorizado recebidas dentro da janela de agrupamento (`AI_GROUP_WINDOW_SECONDS`) SHALL ser anexadas à mesma solicitação ainda `received`, em vez de abrir uma nova por mensagem.

#### Scenario: Três mensagens seguidas
- **WHEN** o cliente envia 3 mensagens com menos de 20 segundos entre elas
- **THEN** existe uma única solicitação com as 3 mensagens, analisada depois do silêncio da janela

#### Scenario: Mensagem após a análise
- **WHEN** chega uma mensagem depois de a solicitação anterior já ter saído de `received`
- **THEN** uma nova solicitação é criada

### Requirement: Encaminhamento para a análise de IA
Toda solicitação criada como `received` para cliente autorizado SHALL ter sua análise enfileirada para depois da janela de agrupamento, e solicitações `needs_human` desde a entrada MUST NOT ser enviadas à IA.

#### Scenario: Cliente autorizado
- **WHEN** a primeira mensagem de um cliente autorizado vira solicitação
- **THEN** um job de análise é agendado para depois da janela

#### Scenario: Remetente desconhecido
- **WHEN** a solicitação nasce `needs_human` por remetente desconhecido
- **THEN** nenhuma análise de IA é agendada

### Requirement: Roteamento por fluxo ativo
Com um fluxo guiado ativo na conversa, a mensagem recebida SHALL ser tratada como resposta ao fluxo, e MUST NOT abrir uma solicitação separada nem seguir o agrupamento por janela de 20 s.

#### Scenario: Resposta durante o fluxo
- **WHEN** o cliente responde à pergunta do valor com um fluxo ativo
- **THEN** a resposta é registrada no fluxo e nenhuma solicitação nova é criada
