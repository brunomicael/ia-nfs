# Spec Delta

## MODIFIED Requirements

### Requirement: Rascunho sem DPS e destino final
Para pedido completo (valor e perfil válidos), o sistema SHALL criar um rascunho de NFS-e com valor, perfil, descrição, tomador e competência, gerar e validar a DPS desse rascunho, e marcar a solicitação como `awaiting_review`; nenhuma transmissão MUST ocorrer, e uma DPS com erros SHALL manter a solicitação em revisão com os erros registrados.

#### Scenario: Pedido completo
- **WHEN** a análise conclui com valor e perfil válidos
- **THEN** existe um `nfse_drafts` com `valor` exato em `Decimal`, DPS gerada e sem erros, e a solicitação está em `awaiting_review`

#### Scenario: Dados que impedem a DPS
- **WHEN** a análise conclui mas a DPS resultante tem erros
- **THEN** o rascunho guarda os erros, a solicitação fica em `awaiting_review` e a aprovação permanece bloqueada
