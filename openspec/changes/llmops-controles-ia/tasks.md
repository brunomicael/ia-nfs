# Tasks

## 1. A1 — Custo por tarefa

- [x] 1.1 Migração 0009: colunas `prompt_version` e `model_id` em `llm_calls` (nulas); atualizar modelo e `log_call`; teste de migração up/down
- [x] 1.2 `config/pricing.yaml` com vigências por modelo (valores a conferir na página oficial) e leitor `Decimal`; teste com 1.000 entrada + 500 saída
- [x] 1.3 Cálculo de custo por chamada/solicitação, modelo sem preço = desconhecido; testes
- [x] 1.4 Relatório por tarefa e tenant (custo médio por nota, p95 de latência, % escalonamento) + `scripts/relatorio_custo.py`; testes de integração
- [x] 1.5 Verificar regras 6 e 7: auditoria mantida, nada de segredo em `llm_calls`/relatório

## 2. A2 — Injeção de falhas

- [x] 2.1 `FaultInjectingProvider` com semente, taxa e tipos de falha (429, timeout, saída inválida, recusa, latência); teste de reprodutibilidade
- [x] 2.2 Recusar o injetor fora de dev/teste; teste
- [x] 2.3 Experimento em 0%, 20% e 50% (teste de integração) com tabela recuperadas/humana/perdidas/p95; afirmar perdidas = 0
- [x] 2.4 Registrar os números medidos em `docs/llmops-controles.md` (só valores reais)

## 3. A3 — Circuit breaker

- [x] 3.1 Máquina de 3 estados com relógio injetável e estado compartilhado (Redis); um teste por transição
- [x] 3.2 Wrapper de `LLMProvider`; só `TRANSIENT` conta; teste de que auth/saída inválida/recusa não abrem
- [x] 3.3 Integrar a `run_extraction`/`analysis.py`: aberto → `needs_human` com aviso, sem chamada; auditoria da transição
- [x] 3.4 Teste de invariante (nenhuma solicitação perdida) usando o injetor da seção 2; calibrar parâmetros com o experimento
- [x] 3.5 Verificar regra 1: nenhuma mensagem sai ao cliente com breaker aberto

## 4. A4 — Golden set e CI

- [x] 4.1 `tests/golden/` com resposta esperada por campo a partir de `cases.json`
- [x] 4.2 `scripts/avaliar_golden.py` (acurácia por campo, custo por nota, escalonamento; provider fake por padrão, real só com flag)
- [x] 4.3 Limites do gate em configuração; teste com provider ruim (falha) e com respostas esperadas (passa)
- [x] 4.4 `.github/workflows/ci.yml` com Postgres/Redis, `scripts/check.sh` e gate; sem serviços externos reais

## 5. A5 — Canary

- [x] 5.1 Migração para `ai_rollouts` (estável, candidata, peso, limites, estado)
- [x] 5.2 Roteador por hash do `request_id`; testes de determinismo, peso 0% e convergência para 5%
- [x] 5.3 Integrar ao pipeline com `prompt_version`/`model_id`; relatório por versão
- [x] 5.4 Verificar regras 4 e 9: validações determinísticas idênticas nas duas versões

## 6. A6 — Rollback automático

- [x] 6.1 Verificação da taxa de erro da candidata (após cada solicitação da candidata; também sob demanda por job e script, pois o worker não tem agendador) com amostra mínima e limite configuráveis
- [x] 6.2 Ao exceder: peso 0% e auditoria `canary_rollback` (versão, taxa, limite); peso só sobe por ação explícita
- [x] 6.3 Teste com candidata degradada simulada (via injetor) confirmando retorno a 0% e registro
- [x] 6.4 Atualizar CLAUDE.md (seções 6, 8, 14) e rodar `scripts/check.sh`
