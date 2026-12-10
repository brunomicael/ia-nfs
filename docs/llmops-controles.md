# Controles de LLMOps propostos para o ia-nfs

Proposta de seis controles sobre o que o `ia-nfs` já tem. Estado: **os seis controles (A1 a A6) estão implementados** (mudança `llmops-controles-ia`, arquivada em 2026-12-10). Os números dos experimentos estão em cada seção; os parâmetros continuam sendo propostas até haver medição com tráfego real. Os diagramas ficam em `docs/diagramas/llmops/`.

| Arquivo | Mostra |
|---|---|
| `mapa-controles.html` | Caminho da nota com os 6 controles numerados (existe × proposto) |
| `breaker-estados.html` | Máquina de estados do circuit breaker |
| `canary-rollback.html` | Linha do tempo do canary, do gate e do rollback |
| `reprodutibilidade.html` | Pipeline de reprodutibilidade (dados → hash → ambiente → run.json → `make repro`) |

## O que já existe (base)

- `core/ai/provider.py`: retry do SDK (3x, timeout 60 s) e status tipados (`RATE_LIMITED`, `CONNECTION_ERROR`, `INVALID_OUTPUT`, `REFUSAL`, `MAX_TOKENS`).
- `core/ai/calls.py`: escalonamento primário (`effort low`) → fallback (`effort medium`), no máximo 2 chamadas. Falha transitória ou de autenticação não escala.
- Tabela `llm_calls`: modelo, `input_tokens`, `output_tokens`, `latencia_ms`, `status`, `request_id`, `tenant_id`, mais registro em `audit_logs`.
- `core/workflow/states.py`: estados `needs_human` e `awaiting_review` para onde a requisição pode ir.
- `tests/fixtures/messages/cases.json`: casos de mensagens que servem de semente do golden set.

## Controles

### ① Gate de golden set no CI — ✅ implementado (A4)

- **Feito:** `tests/golden/` (`golden.json` derivado de `cases.json`, com intenção, status, valor, perfil e campos faltantes por caso; `gate.json` com os limites), `scripts/avaliar_golden.py` e `.github/workflows/ci.yml` (Postgres e Redis como serviços, ruff, mypy, pytest e o gate).
- **O que o gate protege:** no CI o provider é de **referência** (repete a resposta esperada), então ele vigia o **código** (tabela de decisão, parser de valor, casamento de perfil, escalonamento), não o modelo. Para medir o modelo real: `RUN_LLM_EVAL=1 ANTHROPIC_API_KEY_DEV=... uv run python -m scripts.avaliar_golden --provider anthropic` (custa dinheiro; nunca roda no CI).
- **Limites** (`tests/golden/gate.json`): acurácia mínima 90% por campo (a meta de intenção vem do CLAUDE.md; os outros campos usam o mesmo valor por falta de medição). Custo por nota e escalonamento máximo estão **nulos** (não verificados) até haver preços em `config/pricing.yaml` e uma medição com o modelo real.
- **Não verificado:** o `ci.yml` nunca rodou no GitHub (só o YAML foi validado e os mesmos passos rodam localmente). Confira a primeira execução.

- **Problema:** hoje nada impede que um prompt ou modelo pior seja liberado.
- **Proposta:** criar `tests/golden/` e `scripts/avaliar_golden.py` no `ia-nfs`, seguindo o padrão do Contabil IA (`services/avaliacao.py`). Partir de `cases.json` e acrescentar a resposta esperada por campo.
- **Gate:** o workflow falha se a acurácia ficar abaixo do mínimo ou se o custo por nota passar do limite.
- **Teste:** um caso propositalmente ruim deve ser barrado.
- **Métrica:** acurácia por campo, custo por nota, taxa de escalonamento.
- **Pré-requisito:** o `ia-nfs` ainda não tem workflow de CI (`.github`). Criar junto.

### ② Custo por tarefa — ✅ implementado (A1)

- **Feito:** migração 0009 (`prompt_version`, `model_id` em `llm_calls`), `core/ai/pricing.py`, `config/pricing.yaml`, `modules/ai_settings/costs.py` e `scripts/relatorio_custo.py`. "Tarefa" = intenção da solicitação.
- **Pendente:** `config/pricing.yaml` está **sem preços** (conferir na página oficial); enquanto isso o custo sai "desconhecido".

- **Problema:** `llm_calls` guarda tokens, mas não dinheiro, e não agrega por tarefa.
- **Proposta:** `config/pricing.yaml` com preço por milhão de tokens (entrada e saída) por modelo e data de vigência. Colunas novas em `llm_calls`: `prompt_version`, `model_id`. Consulta `custo_por_request` agrupada por `request_id`, tipo de tarefa e tenant.
- **Teste:** valores conhecidos (ex.: 1.000 tokens de entrada e 500 de saída dão R$ X).
- **Métrica:** custo médio por nota, p95 de latência, % de escalonamentos ao fallback.
- **Atenção:** conferir os preços na página oficial no momento de preencher o arquivo.

### ③ Canary de prompt e modelo — ✅ implementado (A5; o rollback A6 ainda não)

- **Feito:** `core/ai/canary.py` (hash de `request_id` + identidade da candidata; peso em pontos-base, 500 = 5%), tabela `ai_rollouts` (migração 0010, uma por escritório), coluna `llm_calls.rollout_arm`, `modules/ai_settings/rollout.py` (resolver, iniciar, mudar peso, tudo auditado), relatório por versão (`version_report`) e `scripts/canary.py`. O prompt candidato precisa estar registrado em `core.ai.prompts.PROMPTS`.
- **Desligado por padrão:** sem linha em `ai_rollouts`, ou com peso 0, toda solicitação usa a versão estável. O peso só sobe por ação explícita.
- **Mesmas regras fiscais nos dois lados:** só o prompt e o modelo da extração mudam; conferência de valor, casamento de perfil, limiar de confiança e aprovação do gestor são idênticos (testado com os dois pesos).
- **Limites e parâmetros** (limite de erro 5%, amostra mínima 20) são propostas, não medições.

- **Proposta:** roteador que decide por hash do `request_id` entre a versão estável (95%) e a candidata (5%). Hash em vez de sorteio, para o resultado ser reproduzível.
- **Teste:** a divisão converge para o percentual configurado e a mesma requisição sempre cai no mesmo lado.
- **Métrica:** taxa de erro e custo por versão, lado a lado.

### ④ Circuit breaker — ✅ implementado (A3)

- **Feito:** `core/ai/breaker.py` (3 estados, estado compartilhado no Redis por escritório, auditoria `ai_breaker_transition`), ligado em `analyze_request`. Parâmetros por `BREAKER_*` (padrão 5 falhas/60 s, cooldown 30 s). Só 429, timeout/conexão e 5xx contam. Se o Redis falhar, a chamada passa.
- **Medido** (`tests/integration/test_breaker.py -s`, relógio simulado, 1 solicitação por segundo, 100 solicitações, semente 20260101):

| Falha injetada | Fila humana (com breaker) | Chamadas à IA | Transições |
|---|---|---|---|
| 20% | 35 | 77 | 3 |
| 50% | 68 | 51 | 6 |

  Sem breaker (A2) eram 7 e 28 na fila humana. O breaker troca solicitações processadas por chamadas poupadas. Nenhuma solicitação se perde. **Decisão pendente:** com o tráfego real do piloto (poucas notas por hora) 5 falhas em 60 s quase nunca ocorrem; o limiar precisa de calibragem com tráfego real, não com esta simulação.

- **Proposta:** wrapper do provider com três estados (ver `breaker-estados.html`). Parâmetros iniciais: abre com 5 falhas em 60 s, cooldown de 30 s, uma chamada de teste no meio-aberto.
- **Quando abre:** a requisição vai direto a `needs_human`, sem chamar a IA.
- **Teste:** um teste por transição e um teste de invariante (nenhuma requisição se perde).
- **Métrica:** tempo aberto, requisições desviadas, tempo até recuperar.
- **Decisão pendente:** os parâmetros devem ser calibrados com o experimento de ⑤.

### ⑤ Injeção de falhas — ✅ implementado (A2)

- **Feito:** `core/ai/faults.py` (`FaultInjectingProvider`; variáveis `FAULT_INJECTION_RATE`/`FAULT_INJECTION_SEED`, recusadas fora de `APP_ENV` dev/test) e o experimento acima.

- **Proposta:** `FaultInjectingProvider` que envolve qualquer provider e injeta, com semente fixa e taxa configurável, 429, timeout, saída inválida, recusa e latência extra. Só existe em teste e em ambiente de experimento.
- **Experimento:** rodar com 0%, 20% e 50% de falha.

| Falha injetada | Recuperadas pelo retry/fallback | Foram à fila humana | Perdidas | Latência p95 |
|---|---|---|---|---|
| 0% | 0 | 0 | 0 | 5 ms |
| 20% | 13 | 7 | 0 | 5005 ms |
| 50% | 13 | 28 | 0 | 5005 ms |

Medido por `tests/integration/test_fault_experiment.py` (100 solicitações por taxa, semente 20260101, provider falso por baixo). "Recuperadas" = a solicitação chegou a `awaiting_review` depois de uma chamada que falhou (saída inválida ou recusa → nova tentativa/fallback). Falhas de taxa (429) e timeout não são repetidas pelo pipeline e vão à fila humana. **A latência p95 é simulada** (a falha de latência soma 5000 ms ao valor registrado, sem dormir), então não representa a latência real da API.

- **Critério de aceite:** a coluna "Perdidas" fica em zero.

### ⑥ Rollback automático — ✅ implementado (A6)

- **Feito:** `modules/ai_settings/rollback.py`. Se a taxa de erro da candidata (últimas 24 h, desde o início do canary, sem erros de chave) passa do limite com a amostra mínima, o peso vai a 0%, o estado vira `revertido` e `ai_canary_rollback` entra em `audit_logs` (versão, taxa observada, limite, chamadas, peso anterior). A checagem roda logo depois de cada solicitação servida pela candidata, e também por `scripts/canary.py verificar` ou pelo job `check_canary`. O worker não tem agendador periódico, por isso a checagem é por evento. Só `start_canary` rearma.
- **Testado:** limite exato não reverte; amostra pequena não reverte; erros da estável, antigos ou de erro de chave não contam; reversão idempotente; candidata degradada simulada pelo pipeline é cortada logo depois da amostra mínima.

- **Proposta:** se a taxa de erro da versão candidata passar do limite durante o canary, o peso volta a 0% e o evento é gravado em `audit_logs`.
- **Teste:** simular a candidata degradada e verificar o retorno a 0% e o registro do evento.
- **Distinção:** existem três rollbacks (código, modelo/prompt e dados). Este cobre o de modelo/prompt. O de dados já existe no Contabil IA (`backup.py` e `restaurar.py`).

## Ordem sugerida

1. ② custo por tarefa (menor esforço, entrega números cedo).
2. ⑤ e ④ juntos: o injetor serve para calibrar e testar o breaker.
3. ① gate e CI, depois ③ e ⑥ (dependem do gate e de `prompt_version`).
4. Exercício D de reprodutibilidade no `troca-mvp`.

## Honestidade dos números

Os valores nos diagramas (5%, 2%, 0,4%, 5 falhas, 60 s, 30 s) são parâmetros propostos para ilustrar. Nenhum é medição. Só apresente números reais depois de rodar os experimentos.
