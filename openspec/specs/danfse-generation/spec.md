# danfse-generation Specification

## Purpose
Gerar o DANFSe (PDF) de cada NFS-e autorizada, usando o gerador oficial da Receita Federal, para que o gestor possa revisá-lo antes de qualquer envio ao cliente.

## Requirements

### Requirement: Disparo após a autorização
Quando uma NFS-e é autorizada e a solicitação chega a `issued`, o sistema SHALL enfileirar a geração do DANFSe sem ação manual. Se a fila estiver indisponível, isso MUST ser auditado e MUST NOT desfazer a emissão.

#### Scenario: NFS-e autorizada
- **WHEN** a emissão termina com a NFS-e autorizada
- **THEN** a geração do DANFSe é enfileirada para essa solicitação

#### Scenario: Fila indisponível
- **WHEN** a NFS-e é autorizada e a fila recusa o job
- **THEN** a solicitação continua `issued`, a falha é auditada e o gestor pode pedir nova geração

### Requirement: Entrada restrita ao XML autorizado
O gerador SHALL receber somente o XML da NFS-e autorizada guardado na solicitação (`nfse_xml`), lido do armazenamento com conferência do hash. O sistema MUST NOT enviar a DPS, dados do certificado ou texto vindo da IA, e MUST gerar só para solicitações em `issued`.

#### Scenario: Conteúdo enviado ao gerador
- **WHEN** o DANFSe é gerado
- **THEN** o corpo enviado ao gerador é exatamente o XML da NFS-e registrado, com tipo `application/xml`

#### Scenario: Solicitação fora de `issued`
- **WHEN** o job de geração roda para uma solicitação `awaiting_review`
- **THEN** nada é chamado e o estado não muda

#### Scenario: XML adulterado
- **WHEN** o arquivo da NFS-e em disco não confere com o hash registrado
- **THEN** o gerador não é chamado, a solicitação continua `issued` e o erro de integridade é registrado

### Requirement: DANFSe gerado
Quando o gerador devolve um PDF válido, o sistema SHALL guardá-lo como documento `danfse_pdf` com SHA-256, vinculado à solicitação e com a mesma chave de acesso da NFS-e, e SHALL levar a solicitação de `issued` a `ready_to_send`. Essa transição MUST NOT enviar nada ao cliente.

#### Scenario: Geração bem-sucedida
- **WHEN** o gerador responde 200 com um PDF
- **THEN** existe um documento `danfse_pdf` com hash, a solicitação fica `ready_to_send` e nenhuma requisição é feita ao WhatsApp

#### Scenario: Resposta que não é PDF
- **WHEN** o gerador responde 200 com um corpo que não começa com a assinatura de PDF
- **THEN** nada é guardado, a solicitação continua `issued` e o erro é registrado

### Requirement: Idempotência da geração
O sistema SHALL gerar no máximo um `danfse_pdf` por solicitação. Uma reexecução do job com o PDF já guardado MUST apenas concluir a transição pendente, sem chamar o gerador de novo.

#### Scenario: Job repetido
- **WHEN** o job roda de novo para uma solicitação que já tem `danfse_pdf`
- **THEN** o gerador não é chamado e continua existindo um único `danfse_pdf`

### Requirement: Falhas do gerador não mudam o estado
Uma falha de comunicação com o gerador (timeout, conexão ou HTTP 5xx) SHALL ser retentada automaticamente com recuo. Uma recusa do XML (HTTP 4xx) ou a falta de `DANFSE_URL` SHALL ser registrada sem retentativa automática. Em todos os casos a solicitação MUST permanecer `issued`.

#### Scenario: Gerador fora do ar
- **WHEN** o gerador não responde
- **THEN** a solicitação continua `issued`, a falha é auditada e uma nova tentativa é agendada

#### Scenario: XML recusado
- **WHEN** o gerador responde 400 com uma mensagem
- **THEN** a solicitação continua `issued` e a mensagem do gerador fica visível ao gestor

#### Scenario: Gerador não configurado
- **WHEN** `DANFSE_URL` está vazia
- **THEN** a solicitação continua `issued` com o aviso "Gerador de DANFSe não configurado"

### Requirement: Nova geração manual
O gestor SHALL poder acionar "Gerar DANFSe novamente" (`POST /requests/{id}/retry-danfse` e o formulário do painel com CSRF) em solicitações `issued`, o que MUST enfileirar uma nova geração. O pedido MUST ser recusado com 409 nos demais estados e com 403 para o operador.

#### Scenario: Depois de corrigir o gerador
- **WHEN** o gestor pede nova geração para uma solicitação `issued`
- **THEN** uma geração é enfileirada e o pedido é auditado

#### Scenario: Estado inadequado
- **WHEN** a nova geração é pedida para uma solicitação `ready_to_send`
- **THEN** a resposta é 409 e nada é enfileirado

#### Scenario: Operador
- **WHEN** um operador pede nova geração
- **THEN** a resposta é 403

### Requirement: Auditoria da geração
Cada geração SHALL gerar auditoria com autor `system`: início, PDF guardado (com o hash), falha (com o motivo) e agendamento de nova tentativa. A auditoria MUST NOT conter o XML nem o PDF, e cada evento SHALL aparecer na linha do tempo da solicitação.

#### Scenario: Geração concluída
- **WHEN** o DANFSe é gerado
- **THEN** a linha do tempo mostra o início e a conclusão, e nenhuma entrada de auditoria contém o XML ou o PDF

### Requirement: DANFSe no detalhe da solicitação
O detalhe de uma solicitação `issued` ou `ready_to_send` SHALL mostrar a situação do DANFSe (pendente, gerado ou com erro), a última mensagem de erro quando houver e, uma vez gerado, o PDF embutido na página com um link para download.

#### Scenario: DANFSe gerado
- **WHEN** o gestor abre uma solicitação `ready_to_send`
- **THEN** vê o PDF do DANFSe na página e o link para baixá-lo

#### Scenario: DANFSe com erro
- **WHEN** a última geração falhou
- **THEN** o detalhe mostra o motivo e, para o gestor, o botão "Gerar DANFSe novamente"

### Requirement: Gerador oficial fixado em versão
O sistema SHALL usar o gerador DANFSe oficial da Receita Federal sem modificação, fixado numa tag com o commit registrado no README, com a licença e os créditos preservados. Ele SHALL rodar como serviço `danfse` no compose, com healthcheck no endpoint de prontidão oficial.

#### Scenario: Subida do ambiente
- **WHEN** o ambiente é iniciado com o compose
- **THEN** o serviço `danfse` fica saudável e a API alcança o gerador pela rede interna
