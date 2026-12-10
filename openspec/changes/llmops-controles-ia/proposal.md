# Proposal

## Why

A camada de IA (etapa 4) registra tokens e latência em `llm_calls`, mas não sabe quanto cada nota custa, não foi testada sob falha da API, não tem proteção contra queda prolongada do provedor e nada impede que um prompt ou modelo pior seja liberado. Antes de operar com o escritório piloto, o MVP precisa de controles de LLMOps mensuráveis. Plano de origem: `docs/llmops-controles.md` (nada ali estava implementado).

## What Changes

Pós-MVP, só sobre a camada de IA (CLAUDE.md seção 8; features F3 e F10). Seis controles, na ordem A1 → A6:

- **A1 Custo por tarefa:** `config/pricing.yaml` (preço por milhão de tokens, entrada/saída, por modelo e vigência); colunas `prompt_version` e `model_id` em `llm_calls` (migração 0009); relatório de custo por tarefa e por tenant.
- **A2 Injeção de falhas:** `FaultInjectingProvider` que envolve qualquer `LLMProvider`, com semente fixa e taxa configurável; experimento em 0%, 20% e 50%.
- **A3 Circuit breaker:** wrapper de provider com 3 estados (fechado, aberto, meio-aberto). Aberto → a solicitação vai a `needs_human` sem chamar a IA.
- **A4 Golden set + gate no CI:** `tests/golden/`, `scripts/avaliar_golden.py` e `.github/workflows/ci.yml` (hoje não existe CI); falha abaixo da acurácia mínima ou acima do custo máximo por nota.
- **A5 Canary de prompt/modelo:** roteador por hash do `request_id` (95% estável, 5% candidata).
- **A6 Rollback automático:** se a taxa de erro da candidata passar do limite, o peso volta a 0% e o evento vai para `audit_logs`.

Fora de escopo:
- Rollback de código e de dados; reprodutibilidade (exercício D, outro repositório).
- Mudar o que a IA pode fazer: regras 4, 5 e 9 da seção 2 seguem intactas (a IA nunca escolhe dado fiscal; canary só troca prompt/modelo de extração).
- Painel/UI nova para custo ou canary (relatório por script/consulta).
- Chamadas reais à API da Anthropic nos testes (seção 15); o golden set roda com fake, e a avaliação com modelo real continua em `tests/manual/`.
- Preencher preços reais sem conferir a página oficial; calibragem final dos parâmetros do breaker (só depois de A2).
- Novos envios ao cliente: nenhum controle envia mensagem (regra 1).

## Capabilities

### New Capabilities
- `ai-cost-tracking`: custo em moeda por chamada, solicitação, tarefa e tenant, com versão de prompt e modelo registrados.
- `ai-fault-injection`: falhas determinísticas injetáveis no provider, para teste e experimento.
- `ai-circuit-breaker`: proteção contra provedor de IA instável, com desvio para o gestor.
- `ai-golden-gate`: avaliação automática contra casos esperados que bloqueia a liberação de prompt/modelo pior.
- `ai-canary-rollout`: distribuição reproduzível entre versão estável e candidata, com rollback automático auditado.

### Modified Capabilities
<!-- nenhuma: os requisitos de ai-extraction e audit-trail não mudam; só se acrescentam comportamentos novos -->

## Impact

- `core/ai/` (provider, calls, novos módulos de custo, breaker, canary), `modules/requests/analysis.py` (compõe breaker/canary), `database/models/tables.py` + migração 0009, `config/pricing.yaml`, `scripts/`, `tests/golden/`, `.github/workflows/ci.yml`.
- Sem mudança de API pública nem de dependências obrigatórias (PyYAML se ainda não estiver presente).
- Itens CLAUDE.md: regras 4, 6 e 7 (auditoria, segredos) verificadas; seção 8 e 14 atualizadas ao concluir.
