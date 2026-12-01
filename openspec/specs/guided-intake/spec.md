# guided-intake Specification

## Purpose
Coletar do cliente, por perguntas fixas, os dados da opção escolhida e entregar ao gestor a solicitação já preparada para revisão.

## Requirements

### Requirement: Escolha da opção
O sistema SHALL aceitar como escolha um número válido do menu ou uma resposta interativa equivalente enquanto o menu estiver ativo. Resposta diferente disso SHALL gerar um único lembrete fixo e, persistindo, seguir o fluxo normal de análise.

#### Scenario: Número válido
- **WHEN** o cliente responde "1" ao menu
- **THEN** o fluxo de emissão de nota é iniciado e a primeira pergunta fixa é enviada

#### Scenario: Resposta fora do menu
- **WHEN** o cliente responde um texto livre ao menu
- **THEN** recebe um lembrete para responder com o número, e na segunda resposta livre a mensagem segue para a análise normal

### Requirement: Dados por intenção e sua origem
Cada opção guiada SHALL declarar os campos que pede ao cliente e a origem de todo dado fiscal. Código de serviço, NBS, alíquota, retenção, emitente, município e numeração MUST vir do cadastro ou do sistema, nunca do cliente nem da IA. Para emissão de nota, o sistema SHALL pedir valor, serviço (escolhido por número entre os perfis do próprio cliente), tomador (opcional) e competência (padrão: mês corrente).

#### Scenario: Emissão de nota
- **WHEN** o cliente escolhe emitir nota
- **THEN** o sistema pede valor, serviço, tomador e competência, e os dados fiscais da DPS vêm do perfil escolhido

#### Scenario: Serviço fora da lista
- **WHEN** o cliente responde um serviço que não é um dos perfis listados
- **THEN** a resposta é rejeitada e a pergunta é repetida, sem criar perfil nem código

### Requirement: Validação determinística
Cada resposta SHALL ser validada por regra determinística (valor pelo parser de R$, serviço pelo número da lista, documento pelos dígitos verificadores). Resposta inválida SHALL repetir a pergunta do campo no máximo 2 vezes; esgotadas, a solicitação MUST ir a `needs_human` com o motivo e nenhuma nova mensagem automática MUST ser enviada.

#### Scenario: Valor inválido
- **WHEN** o cliente responde "quinhentos" ao pedido de valor
- **THEN** a pergunta é repetida e a tentativa é contada

#### Scenario: Tentativas esgotadas
- **WHEN** o campo continua inválido após a segunda repetição
- **THEN** a solicitação vai a `needs_human` e o cliente não recebe mais mensagens automáticas

### Requirement: Entrega ao gestor já preparada
Com os campos obrigatórios completos, o sistema SHALL criar a solicitação com a intenção escolhida pelo cliente e o perfil escolhido, gerar rascunho e DPS pelo caminho existente e deixá-la em `awaiting_review`. A aprovação da emissão e o envio do DANFSe MUST continuar dependendo do gestor.

#### Scenario: Fluxo completo de emissão
- **WHEN** o cliente conclui as perguntas de emissão
- **THEN** o gestor vê uma solicitação `awaiting_review` com DPS válida e prévia, sem ter lido o menu nem as perguntas

#### Scenario: Entregável só com o gestor
- **WHEN** a nota é autorizada
- **THEN** o DANFSe só é enviado ao cliente por ação do gestor com `approve_send`

### Requirement: Opções atendidas pelo contador
Ao escolher uma opção sem automação, o sistema SHALL enviar uma confirmação fixa, criar a solicitação como `needs_human` com a intenção escolhida e MUST NOT coletar dados nem executar ação.

#### Scenario: Atualizar guia
- **WHEN** o cliente escolhe "Atualizar guia"
- **THEN** recebe a confirmação fixa e a solicitação aparece na fila como `needs_human` com intenção `recalcular_guia`

### Requirement: Estado e expiração do fluxo
O fluxo SHALL ter no máximo uma instância ativa por conversa e expirar após 30 minutos sem resposta. A expiração MUST NOT enviar mensagem, e a mensagem seguinte do cliente SHALL ser tratada como nova entrada.

#### Scenario: Expiração
- **WHEN** o cliente não responde por 30 minutos e depois escreve "oi"
- **THEN** nenhuma mensagem foi enviada na expiração, o fluxo é marcado como expirado e a nova mensagem segue o tratamento normal; um novo menu só é enviado se já passaram 6 horas do último

#### Scenario: Menu pedido durante um fluxo
- **WHEN** há um fluxo ativo e o cliente escreve "menu" no lugar da resposta
- **THEN** a mensagem é tratada como resposta inválida (o menu não é reenviado dentro do intervalo de 6 horas) e o fluxo continua
