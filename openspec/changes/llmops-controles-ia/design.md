# Design

## Context

Estado atual observado: `core/ai/provider.py` define o protocolo `LLMProvider` (`extract`, `check_key`), `AnthropicProvider` (retry do SDK) e `FakeLLMProvider`; `core/ai/calls.py::run_extraction` faz o escalonamento primário → fallback (no máximo 2 chamadas) e grava `llm_calls` + auditoria; `llm_calls` tem modelo, tokens, latência, status, erro, sem prompt_version/model_id. Não há `.github/`. Migrações vão até 0008. Ver proposal.md para o motivo.

## Goals / Non-Goals

**Goals:**
- Controles como decoradores de `LLMProvider`/pontos de `run_extraction`, sem mudar o contrato do pipeline.
- Tudo determinístico e testável sem rede.

**Non-Goals:**
- Painel novo; mudar regras fiscais; calibrar números finais (os valores do plano são propostas, não medições).

## Decisions

1. **Custo em `Decimal`, arquivo YAML versionado.** `config/pricing.yaml` com lista de vigências por modelo; preços em USD por milhão de tokens e cotação configurável para exibir em R$. Placeholders até o responsável conferir a página oficial. Alternativa: tabela no banco — descartada, pois o preço deve ir a revisão em Git.
2. **`prompt_version` vem de constante em `core/ai/prompts.py`;** `model_id` é o modelo devolvido pela API (pode diferir do alias configurado). Colunas nulas para linhas antigas (migração 0009 sem backfill).
3. **Relatório como consulta/função em `modules/ai_settings/usage.py` + script** `scripts/relatorio_custo.py`; sem rota nova. Alternativa: rota JSON — adiável.
4. **`FaultInjectingProvider` com `random.Random(seed)`** e lista de falhas ponderada; devolve `ProviderCall` com os status já tipados (`RATE_LIMITED`, `CONNECTION_ERROR`, `INVALID_OUTPUT`, `REFUSAL`), de modo que `run_extraction` os trata como os reais. Fábrica recusa em produção.
5. **Breaker em memória por processo, com estado em Redis?** Decisão: Redis (já existe) para o worker RQ com vários processos compartilharem o estado; relógio injetável para testes. O wrapper devolve status `CIRCUIT_OPEN`, que `run_extraction` converte em falha `api` sem registrar chamada; `analysis.py` mapeia para `needs_human` "IA temporariamente indisponível". Só `TRANSIENT` conta.
6. **Golden set** reutiliza `cases.json`, acrescenta `expected` por campo; `avaliar_golden.py` recebe o provider (fake por padrão, real só com flag) e sai com código ≠ 0 no gate. CI: GitHub Actions com Postgres/Redis de serviço rodando `scripts/check.sh` + gate.
7. **Canary:** `sha256(request_id)` → inteiro → bucket 0–9999; candidata se bucket < peso×100. Peso e versões em `tenant_settings`? Decisão: tabela `ai_rollouts` pequena (versão estável, candidata, peso, limites, estado) para o rollback poder gravar o peso 0 de forma auditável. Alternativa: variável de ambiente — não permite rollback automático persistente.
8. **Rollback:** o worker não tem agendador periódico, então a checagem roda por evento (logo após cada solicitação servida pela candidata) e também sob demanda (job `check_canary`, `scripts/canary.py verificar`). Ela calcula a taxa de erro da candidata numa janela com amostra mínima; ao exceder, zera o peso e audita `canary_rollback` (ator `system`).

## Risks / Trade-offs

- Preço desatualizado → relatório errado: data de vigência obrigatória e aviso de "confira a página oficial".
- Breaker com estado compartilhado: se o Redis cair, falha aberta ou fechada? → falha fechada (continua chamando a IA, o retry existente protege); registrar em log.
- Amostra pequena no canary gera falso rollback → amostra mínima configurável.
- Parâmetros (5 falhas/60 s, 30 s, 5%) são propostas; calibrar após A2.

## Migration Plan

Migração 0009 aditiva (colunas nulas, tabela `ai_rollouts`). Tudo desligado por padrão (peso candidata 0%, breaker com limiar configurado mas só atua em falhas reais). Reverter = `alembic downgrade` e remover flags.

## Open Questions

- Moeda de exibição do custo (USD ou R$ com cotação fixa em arquivo)? Assumido USD + cotação configurável.
