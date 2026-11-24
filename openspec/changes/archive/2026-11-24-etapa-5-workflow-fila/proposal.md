# Proposal

## Why

As solicitações já chegam, são analisadas pela IA e ficam no banco, mas o gestor não tem onde vê-las, e os `status` são gravados diretamente em três pontos do código, sem regra central. A **Etapa 5 — Workflow + fila de revisão** (CLAUDE.md, seção 14; F6 e parte de F10) cria a máquina de estados que governa o ciclo de vida (seção 10) e a fila onde o gestor revisa, aprova, rejeita ou cancela. É o ponto em que "o gestor decide" (regra do produto) passa a existir na interface.

## What Changes

- **Máquina de estados central** (`core/workflow`): estados e transições da seção 10, uma única função `transition()` com trava de linha, validação, e auditoria de **toda** transição (inclusive as inválidas, que levantam exceção e são registradas).
- **Integração**: recebimento, análise de IA e ferramentas passam a mudar status somente pela máquina (hoje gravam `status` diretamente); um teste impede novas gravações diretas.
- **Fila de revisão** `/panel/queue` (gestor e operador): ordenada por antiguidade, com filtros por status e cliente.
- **Detalhe da solicitação** `/panel/requests/{id}`: mensagens originais, resumo da IA, confiança, campos extraídos, perfil aplicado, prévia do rascunho, erros e alertas, linha do tempo da auditoria e, em `awaiting_info`, os campos faltantes com um **texto sugerido** de pergunta (somente exibido; o envio é da etapa 9).
- **Ações do gestor**: aprovar emissão, rejeitar (com motivo) e cancelar, pelo painel e por `POST /requests/{id}/approve|reject|cancel`, com papel `gestor`, CSRF e auditoria.
- **Aprovação válida só com DPS válida**: sem DPS (até a etapa 6) o botão fica desabilitado com o motivo e a rota recusa com 409. A aprovação grava `approvals` com `payload_snapshot` (valor, perfil, tomador, hash do XML) e uma função pura decide se a aprovação continua válida se o rascunho mudar.
- Link da fila na navegação e na home do painel.

**Fora do escopo:** gerar/validar a DPS e editar o rascunho (etapa 6), prévia CBS/IBS (6b), emissão e os estados `issued`/`emission_error`/`blocked_credentialing` em uso (etapa 7), envio e aprovação `approve_send` (etapa 9), notificação ao gestor, cancelamento da NFS-e já emitida junto à prefeitura, filtros além de status e cliente, paginação avançada.

Funcionalidades: F6 (fila e ações) e F10 (transições auditadas e linha do tempo).

## Capabilities

### New Capabilities
- `request-workflow`: ciclo de vida da solicitação como máquina de estados auditada.
- `review-queue`: fila, detalhe e ações de revisão do gestor.

### Modified Capabilities

## Impact

- Novos: `core/workflow/`, `modules/review/` (consultas e ações), `apps/api/routers/requests.py`, `apps/panel/queue.py` e templates.
- Alterados: `modules/requests/intake.py`, `modules/requests/analysis.py`, `core/ai/tools.py`, `apps/api/main.py`, navegação e home do painel, `README.md`, `CLAUDE.md`.
- Sem migração de banco: usa `service_requests`, `approvals`, `nfse_drafts` e `audit_logs` existentes.
- Comportamento externo preservado: os estados que a IA e o recebimento já produzem continuam os mesmos; muda apenas o caminho (sempre pela máquina) e a visibilidade (fila).
