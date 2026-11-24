# Design

## Context

Estado atual: `service_requests.status` é uma string livre gravada em três pontos (`intake.py` ao criar, `analysis.py` ao reivindicar e decidir, `ToolRouter._flag_for_manager`); `approvals` (com `acao` em `approve_emission|approve_send|reject`, `payload_snapshot`, `usado`) existe e não é usada; `nfse_drafts` guarda valor, perfil, descrição, tomador, `dps_xml` (nulo até a etapa 6) e `validation_errors`; `audit_logs` recebe `request_created`, `request_extended`, `ai_decision`, `ai_flagged`, `llm_call`. O painel tem login, papéis, CSRF, cadastros e configurações de IA. Ver `proposal.md` e CLAUDE.md seções 10 e 13 (F6, F10).

## Goals / Non-Goals

**Goals:** ponto único e auditado de mudança de estado; fila e detalhe úteis para o gestor decidir; aprovação, rejeição e cancelamento seguros; nada enviado ao cliente.

**Non-Goals:** DPS e edição de rascunho, emissão, envio, notificações, métricas.

## Decisions

- **Máquina de estados em `core/workflow/machine.py`:** tabela `TRANSITIONS: dict[str, frozenset[str]]` e `FINAL = {rejected, sent, cancelled}`; `cancelled` é permitido a partir de qualquer estado não final. `transition(session, request, to, *, actor, reason=None)` bloqueia a linha (`SELECT ... FOR UPDATE`), relê o estado atual, valida, grava e audita (`acao="state_transition"`, detalhes `{from, to, motivo}`). Transição inválida: audita com `resultado="invalid_transition"` e levanta `InvalidTransitionError(from, to)`. Funções puras `can_transition` e `allowed_targets` servem à interface (botões).
- **A criação não é transição:** a solicitação nasce em `received` ou `needs_human` (decidido no recebimento, já auditado como `request_created`); a máquina só governa mudanças. Constantes de estado ficam em `core/workflow/states.py` e substituem as strings espalhadas.
- **Auditoria da falha:** o registro da tentativa inválida fica na mesma transação; os pontos de entrada HTTP capturam `InvalidTransitionError`, respondem 409 e confirmam a transação (sem propagar a exceção), de modo que o registro persiste.
- **Ponto único:** `analysis.py`, `ToolRouter._flag_for_manager` e o novo serviço de revisão usam `transition`. Teste estático percorre `apps/`, `core/`, `modules/` e falha em qualquer atribuição `.status = ` a objetos de solicitação fora de `core/workflow` (a criação por construtor é permitida).
- **`needs_human` só sai por cancelamento**, como no ciclo de vida do CLAUDE.md (o gestor trata manualmente e cancela com motivo "tratado manualmente"); `awaiting_info → awaiting_review` existe para a etapa 6 (preenchimento do valor pelo gestor). Os estados de emissão ficam definidos na tabela e sem uso até a etapa 7.
- **Camada `modules/review/service.py`:** `list_queue(session, user, status, client_id)` (padrão: não finais; ordem `created_at ASC`), `get_detail(session, user, request_id)` (mensagens em ordem, rascunho, perfil, alertas, linha do tempo, ações permitidas), `approve`, `reject`, `cancel`. Rotas JSON e painel chamam o mesmo serviço (padrão da etapa 2). Isolamento por `tenant_id` como nos cadastros (404 entre escritórios).
- **Linha do tempo:** união ordenada por tempo de `audit_logs` do próprio `service_requests`, das mensagens recebidas (`messages` listadas em `message_ids`) e das chamadas de IA (`llm_calls.request_id`); cada item mostra instante em `America/Sao_Paulo`, autor e ação legível em português.
- **Aprovação:** condições (`can_approve`, função pura): papel `gestor` (checado na rota), status `awaiting_review`, rascunho existente, `dps_xml` não nulo e `validation_errors` vazio; senão `ApprovalBlockedError(motivo)` → 409. Ao aprovar: `transition(→ approved_emission)` + `Approval(acao="approve_emission", payload_snapshot)` com `{valor (str), profile_id, tomador, dps_sha256, draft_versao}`. `approval_still_valid(approval, draft)` recalcula o snapshot atual e compara, para uso pela emissão (etapa 7). Não há emissão nem envio aqui; a regra 1 e a regra 2 continuam valendo por construção.
- **Rejeição e cancelamento:** `reject` exige motivo (422 sem ele), transição a `rejected`, `Approval(acao="reject", payload_snapshot={motivo})`, motivo em `review_notes`; `cancel` aceita motivo opcional e não cria `approvals` (a ação não existe no domínio; fica na auditoria).
- **Texto sugerido:** função pura `suggest_question(missing_fields)` com modelos em português para `amount` e fallback genérico; só exibido (copiável), nunca enviado.
- **Painel:** `/panel/queue` e `/panel/requests/{id}` (gestor e operador), formulários POST para aprovar/rejeitar/cancelar (CSRF) só para gestor; o botão Aprovar vem desabilitado com o motivo quando `can_approve` falha. A home do painel ganha o link e a contagem de pendências.
- **Sem migração:** usa tabelas existentes; índices extras só se a consulta da fila mostrar necessidade (volume do MVP é baixo).

## Risks / Trade-offs

- [Status direto reaparecer em código novo] → teste estático no CI local.
- [Aprovar sem DPS parece inútil nesta etapa] → é o comportamento exigido pelo F6; o caminho feliz é coberto por teste que cria um rascunho com DPS simulada, e a etapa 6 o habilita de verdade.
- [Cancelar `issued`/`ready_to_send` deixaria uma NFS-e emitida sem cancelamento fiscal] → permitido pela regra do ciclo de vida, mas o painel avisa; cancelamento junto à prefeitura está fora do MVP.
- [Linha do tempo cresce] → limitada ao próprio pedido; sem paginação no MVP.

## Migration Plan

Sem migração de banco. Solicitações existentes continuam válidas (os estados atuais já pertencem à tabela de transições). Rollback: reverter o commit.

## Open Questions

- Nenhuma que altere specs ou tarefas.
