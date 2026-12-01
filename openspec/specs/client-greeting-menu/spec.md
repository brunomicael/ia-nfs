# client-greeting-menu Specification

## Purpose
Responder automaticamente a uma saudação do cliente com um menu fixo de opções, sem expor dado fiscal e sem depender do gestor, dentro de limites estritos.

## Requirements

### Requirement: Menu em resposta a uma saudação
Com o envio automático habilitado, o sistema SHALL responder com o menu quando um contato autorizado de cliente ativo enviar um texto que seja **somente** uma saudação da lista fechada (oi, olá, bom dia, boa tarde, boa noite, menu, ajuda, opções, início), comparada sem acento, caixa nem pontuação. Texto com qualquer outro conteúdo MUST NOT disparar o menu e SHALL seguir o fluxo normal de análise.

#### Scenario: Saudação simples
- **WHEN** um contato autorizado envia "Bom dia!"
- **THEN** recebe o menu numerado e a solicitação não vai à fila do gestor

#### Scenario: Pedido com saudação
- **WHEN** o contato envia "Bom dia, preciso de uma nota de R$ 1.500,00 de pintura"
- **THEN** nenhum menu é enviado e a mensagem segue para a análise como hoje

#### Scenario: Remetente sem permissão
- **WHEN** um número desconhecido, contato não autorizado ou cliente inativo envia "oi"
- **THEN** nada é enviado e o tratamento atual (`needs_human`, sem resposta) permanece

### Requirement: Conteúdo fixo e versionado
O texto do menu SHALL vir de um catálogo versionado e fechado, e MUST NOT ser gerado pela IA nem editado por quem chama. O menu MUST listar todas as intenções atendíveis, e cada opção sem automação SHALL vir marcada como atendida pelo contador. O menu MUST NOT conter valor, documento, status nem dado fiscal.

#### Scenario: Opção sem automação
- **WHEN** a opção "Atualizar guia" ainda não tem tratamento automático
- **THEN** o menu a mostra marcada "(com o contador)"

### Requirement: Habilitação em camadas, desligada por padrão
O envio automático SHALL exigir a chave geral do ambiente e a habilitação do escritório (alterada só pelo gestor, com auditoria). Com qualquer uma desligada, o sistema MUST se comportar como hoje, sem resposta ao cliente.

#### Scenario: Chave desligada
- **WHEN** uma saudação chega com a chave geral desligada
- **THEN** nenhuma mensagem é enviada e a mensagem segue o tratamento atual

#### Scenario: Gestor habilita
- **WHEN** o gestor liga a habilitação do escritório
- **THEN** a mudança é auditada e passa a valer para as próximas mensagens

### Requirement: Limites de frequência e disjuntor
O sistema SHALL enviar no máximo um menu por conversa a cada 6 horas e no máximo 10 mensagens automáticas por conversa por hora. Ao exceder, MUST interromper o envio automático da conversa, auditar a recusa e encaminhar ao gestor como `needs_human`.

#### Scenario: Saudação repetida
- **WHEN** o cliente envia "oi" duas vezes em uma hora
- **THEN** só o primeiro recebe o menu e o segundo segue o tratamento normal

#### Scenario: Excesso de mensagens
- **WHEN** o limite horário é atingido
- **THEN** nenhuma outra mensagem automática sai e o gestor vê a conversa na fila

### Requirement: Somente dentro da janela de 24 h
A resposta automática SHALL ser enviada só como resposta a mensagem recebida dentro da janela de 24 h do WhatsApp. Fora dela, MUST NOT ser enviada.

#### Scenario: Janela fechada
- **WHEN** a janela de 24 h da conversa está fechada
- **THEN** nada é enviado e a recusa é auditada

### Requirement: Auditoria e rastreio
Cada mensagem automática SHALL gerar registro de auditoria com o tipo e a versão do catálogo, e uma mensagem de saída na conversa. O texto MUST NOT ser gravado na auditoria. A linha do tempo da solicitação SHALL mostrar essas mensagens com autor `system`.

#### Scenario: Menu enviado
- **WHEN** o menu é enviado
- **THEN** existem `auto_message_sent` (tipo `menu`, versão do catálogo) e uma mensagem `out` na conversa
