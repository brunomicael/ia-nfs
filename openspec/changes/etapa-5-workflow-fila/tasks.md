# Tasks

## 1. Máquina de estados

- [x] 1.1 Criar `core/workflow` (`states.py`, tabela de transições, `can_transition`, `allowed_targets`, `InvalidTransitionError`); testes unitários cobrindo todas as transições válidas da spec, inválidas representativas, estados finais e cancelamento a partir de cada estado não final
- [x] 1.2 Implementar `transition()` com trava de linha e auditoria (`state_transition`, inválidas com `resultado="invalid_transition"`); testes de integração para válida, inválida (registro e exceção) e duas transições simultâneas em threads (só uma vence)

## 2. Integração e ponto único

- [x] 2.1 Fazer `analysis.py` e `ToolRouter._flag_for_manager` mudarem status somente por `transition` (ator `system`) e trocar as strings de estado por constantes; a suíte existente de análise e intake continua passando e passa a verificar os registros `state_transition`
- [x] 2.2 Teste estático que varre `apps/`, `core/` e `modules/` e falha em atribuição direta de `status` a solicitações fora de `core/workflow`; verificar que falha quando uma atribuição de teste é introduzida

## 3. Serviço de revisão

- [x] 3.1 Implementar `modules/review/service.py` para fila (padrão não finais, ordem por antiguidade, filtros por status e cliente, isolamento por escritório) e detalhe (mensagens, rascunho, perfil, alertas, ações permitidas, linha do tempo unindo auditoria, mensagens e chamadas de IA); testes de integração para ordem, filtros, não finais por padrão, isolamento e linha do tempo
- [x] 3.2 Implementar `suggest_question` e `can_approve` (puros); testes unitários para cada campo faltante e para cada motivo de bloqueio da aprovação
- [x] 3.3 Implementar `approve`, `reject`, `cancel` com `approvals`, `payload_snapshot` (valor, perfil, tomador, hash do XML), `approval_still_valid` e auditoria; testes de integração para aprovação com DPS simulada, bloqueio sem DPS, rejeição sem motivo, cancelamento de `needs_human` e invalidação da aprovação ao mudar valor ou XML

## 4. API JSON

- [x] 4.1 Expor `POST /requests/{id}/approve`, `/reject` e `/cancel` (gestor, CSRF, 404 entre escritórios, 409 em transição inválida ou aprovação bloqueada com a auditoria persistida, 422 sem motivo); testes: 401, 403 para operador, 409 sem DPS, 200 com DPS simulada, e nenhuma requisição de saída (respx sem rotas)

## 5. Painel

- [x] 5.1 Criar `/panel/queue` com filtros e `/panel/requests/{id}` com todas as seções do detalhe, texto sugerido para `awaiting_info`, linha do tempo e botões por papel (Aprovar desabilitado com o motivo); testes de painel para gestor e operador, filtros, ordem e botões ausentes para operador
- [x] 5.2 Criar os formulários de aprovar, rejeitar (motivo obrigatório) e cancelar com CSRF e mensagens em português, link e contagem de pendências na home e na navegação; testes de painel (rejeitar sem motivo mostra erro, cancelar tira da fila padrão, aprovar sem DPS mostra o motivo)

## 6. Documentação e verificação final

- [x] 6.1 Atualizar `README.md` e `CLAUDE.md` (estado atual, endpoints, status, critérios F6 verificados); verificar na stack Docker com a solicitação de teste existente: abrir a fila, ver o detalhe, cancelar uma `needs_human` e conferir a linha do tempo
- [x] 6.2 Verificar as regras invioláveis tocadas (1: nada enviado; 2: nada emitido sem aprovação; 6: toda transição auditada) e rodar `scripts/check.sh` e `openspec validate etapa-5-workflow-fila --strict`; fazer o commit em inglês com a suíte passando

## Workflow follow-up

- Arquivar a mudança (`/opsx:archive`) após a revisão.
