# Spec Delta

## MODIFIED Requirements

### Requirement: Aprovação condicionada a DPS válida
A aprovação de emissão SHALL exigir papel `gestor`, solicitação `awaiting_review` e rascunho com DPS presente e sem erros de validação; sem isso o botão MUST ficar desabilitado com o motivo e a rota responder 409; ao aprovar, a emissão SHALL ser enfileirada para o worker e a transmissão MUST NOT ocorrer dentro da requisição de aprovação.

#### Scenario: Sem DPS
- **WHEN** o rascunho não tem DPS
- **THEN** o botão Aprovar está desabilitado com o motivo e `POST /requests/{id}/approve` responde 409 sem alterar nada

#### Scenario: DPS válida
- **WHEN** o gestor aprova um rascunho com DPS válida
- **THEN** a solicitação vai a `approved_emission`, a emissão é enfileirada e a resposta é imediata, sem transmissão na requisição

## ADDED Requirements

### Requirement: Reenvio manual da emissão
O gestor SHALL poder acionar "Tentar emitir novamente" (`POST /requests/{id}/retry-emission`) para solicitações `approved_emission` ou `blocked_credentialing`, que MUST enfileirar nova emissão (levando `blocked_credentialing` de volta a `approved_emission`) e ser recusada com 409 nos demais estados e com 403 para operador.

#### Scenario: Depois de cadastrar o certificado
- **WHEN** o gestor reenvia uma solicitação `blocked_credentialing`
- **THEN** ela volta a `approved_emission` e uma emissão é enfileirada

#### Scenario: Estado inadequado
- **WHEN** o reenvio é pedido para uma solicitação `awaiting_review`
- **THEN** a resposta é 409 e nada é enfileirado
