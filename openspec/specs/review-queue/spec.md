# review-queue Specification

## Purpose
Dar ao gestor e ao operador uma fila de revisão para entender cada solicitação e ao gestor os meios de aprová-la, rejeitá-la ou cancelá-la, sem que nada seja enviado ao cliente.

## Requirements

### Requirement: Fila ordenada com filtros
O painel SHALL listar as solicitações da fila de revisão ordenadas da mais antiga para a mais recente, com filtros por status e por cliente, mostrando por padrão as não finais.

#### Scenario: Ordem por antiguidade
- **WHEN** existem solicitações de datas diferentes
- **THEN** a mais antiga aparece primeiro

#### Scenario: Filtro por status
- **WHEN** o usuário filtra por `needs_human`
- **THEN** só aparecem solicitações nesse status

#### Scenario: Filtro por cliente
- **WHEN** o usuário filtra por um cliente
- **THEN** só aparecem solicitações desse cliente

### Requirement: Acesso por papel
A fila e o detalhe SHALL estar disponíveis a `gestor` e `operador`, e as ações de aprovar, rejeitar e cancelar MUST ser exclusivas do `gestor`.

#### Scenario: Operador consulta
- **WHEN** um operador abre a fila e o detalhe
- **THEN** vê as informações sem botões de ação

#### Scenario: Operador tenta aprovar
- **WHEN** um operador envia `POST /requests/{id}/approve`
- **THEN** a resposta é 403 e nada muda

### Requirement: Detalhe completo da solicitação
O detalhe SHALL mostrar as mensagens originais, o resumo da IA, a confiança, os campos extraídos, o perfil aplicado, a prévia do rascunho com seus erros, os alertas e a linha do tempo de auditoria da solicitação.

#### Scenario: Solicitação analisada
- **WHEN** o gestor abre uma solicitação `awaiting_review`
- **THEN** vê as mensagens do cliente, o resumo, a confiança, o valor, o perfil e a linha do tempo com cada transição

### Requirement: Texto sugerido para informação faltante
Para solicitação `awaiting_info`, o detalhe SHALL listar os campos faltantes e sugerir um texto de pergunta ao cliente, e o sistema MUST NOT enviar esse texto.

#### Scenario: Falta o valor
- **WHEN** o gestor abre uma solicitação `awaiting_info` com `missing_fields = ["amount"]`
- **THEN** vê o campo faltante e um texto sugerido pedindo o valor, e nenhuma mensagem é enviada ao cliente

### Requirement: Aprovação condicionada a DPS válida
A aprovação de emissão SHALL exigir papel `gestor`, solicitação `awaiting_review` e rascunho com DPS presente e sem erros de validação; sem isso o botão MUST ficar desabilitado com o motivo e a rota responder 409; ao aprovar, a emissão SHALL ser enfileirada para o worker e a transmissão MUST NOT ocorrer dentro da requisição de aprovação.

#### Scenario: Sem DPS
- **WHEN** o rascunho não tem DPS
- **THEN** o botão Aprovar está desabilitado com o motivo e `POST /requests/{id}/approve` responde 409 sem alterar nada

#### Scenario: DPS válida
- **WHEN** o gestor aprova um rascunho com DPS válida
- **THEN** a solicitação vai a `approved_emission`, a emissão é enfileirada e a resposta é imediata, sem transmissão na requisição

### Requirement: Registro da aprovação
A aprovação MUST gravar em `approvals` o usuário, a ação e um `payload_snapshot` com valor, perfil, tomador e hash do XML, e a aprovação SHALL perder a validade se o rascunho mudar depois.

#### Scenario: Rascunho alterado
- **WHEN** o valor ou o XML do rascunho muda após a aprovação
- **THEN** a verificação de validade da aprovação indica que ela não vale mais

### Requirement: Rejeição com motivo
A rejeição SHALL exigir motivo, levar a solicitação de `awaiting_review` a `rejected`, registrar `approvals` com a ação `reject` e auditar o autor.

#### Scenario: Rejeitar sem motivo
- **WHEN** o gestor tenta rejeitar sem informar o motivo
- **THEN** a resposta é 422 e o estado não muda

#### Scenario: Rejeitar com motivo
- **WHEN** o gestor rejeita informando o motivo
- **THEN** a solicitação fica `rejected` com o motivo nas observações

### Requirement: Cancelamento pelo gestor
O gestor SHALL cancelar solicitações não finais, opcionalmente com motivo, e o cancelamento MUST ser auditado com o autor.

#### Scenario: Cancelar solicitação needs_human
- **WHEN** o gestor cancela uma solicitação `needs_human` após tratá-la manualmente
- **THEN** ela fica `cancelled` e sai da fila padrão

### Requirement: Nada é enviado ao cliente
Nenhuma ação da fila SHALL enviar mensagem ao cliente.

#### Scenario: Ações da fila
- **WHEN** o gestor aprova, rejeita ou cancela
- **THEN** nenhuma requisição de saída é feita à API do WhatsApp

### Requirement: Reenvio manual da emissão
O gestor SHALL poder acionar "Tentar emitir novamente" (`POST /requests/{id}/retry-emission`) para solicitações `approved_emission` ou `blocked_credentialing`, que MUST enfileirar nova emissão (levando `blocked_credentialing` de volta a `approved_emission`) e ser recusada com 409 nos demais estados e com 403 para operador.

#### Scenario: Depois de cadastrar o certificado
- **WHEN** o gestor reenvia uma solicitação `blocked_credentialing`
- **THEN** ela volta a `approved_emission` e uma emissão é enfileirada

#### Scenario: Estado inadequado
- **WHEN** o reenvio é pedido para uma solicitação `awaiting_review`
- **THEN** a resposta é 409 e nada é enfileirado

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
