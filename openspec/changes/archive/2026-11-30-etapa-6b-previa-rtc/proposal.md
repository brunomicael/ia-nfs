# Proposal

## Why

Esta é a **etapa 6b do CLAUDE.md (seção 14)**. Ela cobre a funcionalidade **F11 (prévia informativa de CBS/IBS)** e contribui para a **F10 (auditoria)**. Sem ela, o gestor aprova a NFS-e sem nenhuma referência do impacto de CBS e IBS. A etapa estava atrasada na ordem obrigatória. O ponto 7 da seção 18 (versões a fixar) foi resolvido em 2026-11-27, e o ponto 6 (dados fiscais reais dos clientes) continua pendente. Por isso, esta etapa usa dados fictícios nos testes e no seed.

Ao ler a tag `1.0.2` da calculadora, apareceu um fato que muda o escopo. Para NFS-e (`tpDoc=91`), só existe o cálculo **não assistido** (`POST /api/calculadora/observabilidade/simples-nacional/nao-assistido`), e ele exige três coisas que o sistema não tem hoje:
- As **alíquotas efetivas de CBS e IBS do contribuinte no período**, por anexo, que vêm do PGDAS-D.
- O código de atividade do Simples (`cAtivSN`) de cada serviço.
- A `cClassTrib` de cada serviço.

O responsável decidiu que **o gestor cadastra as alíquotas efetivas por cliente e por competência**.

## What Changes

**Calculadora fixada em versão**
- Submodules sem modificação:
  - `government/calculadora-rtc-simples-nacional` na tag `1.0.2` (commit `f90b652`).
  - `government/calculadora-rtc-regime-regular` na tag `1.7.3` (commit `3542418`). Só a pasta `flyway/` é usada, para gerar a base offline.
- Dockerfile próprio, fora dos submodules (o repositório oficial não tem um). Ele usa Java 25, compila o JAR, gera a base SQLite no build e roda com o perfil `offline`, com a API na porta 8082 e as métricas e o health na 9103. Junto vem o `scripts/build_rtc_simples.sh`.
- Serviço `rtc-simples` no compose, só na rede interna, com healthcheck. `RTC_SIMPLES_URL` passa a valer `http://rtc-simples:8082`.

**Interface e cálculo da prévia**
- `RtcCalculator` com três implementações:
  - `SimplesNacionalRtcClient` (HTTP, timeout de 5 s, 1 retentativa).
  - `NullRtcCalculator` (testes e cliente fora do Simples).
  - `RegimeRegularRtcClient` (só declarado; levanta `NotImplementedError`).
- A entrada da calculadora sai da **DPS válida** (competência, valor, NBS, `opSimpNac`, `regApTribSN`, tributação e retenção do ISS), do perfil (`cAtivSN`, `cClassTrib`), do cliente (opção de IBS/CBS) e das alíquotas efetivas cadastradas para a competência. Nada vem da IA.

**Cadastros novos**
- Perfil de nota ganha `cAtivSN` e `cClassTrib`, opcionais.
- Cadastro de **alíquotas efetivas do Simples por cliente e competência**: CBS e IBS por anexo, com e sem redistribuição do ISS, mais fator "r" e impedimento por sublimite. Fica no painel e na API JSON, só para o gestor, com auditoria.

**Quando a prévia é calculada e o que aparece**
- Disparo: depois que a DPS fica válida (análise) e a cada edição do rascunho. Roda como job assíncrono, para não atrasar a requisição. O resultado vai para `tax_calculations`, vinculado à versão do rascunho e com o request, a response, as versões da app e da base e os alertas.
- Sem dado obrigatório (cliente fora do Simples, perfil sem `cAtivSN`/`cClassTrib`, competência sem alíquotas) → `indisponivel` com o motivo, **sem chamar a calculadora**. Falha ou timeout → `erro`/`indisponivel`. Nada disso bloqueia a solicitação.
- **A prévia nunca altera a DPS, o rascunho ou o estado.**
- Bloco "Prévia CBS/IBS — informativa" no detalhe, com:
  - situação por item e motivo;
  - base, alíquotas e valores de CBS e IBS;
  - memória de cálculo;
  - erros e alertas;
  - versões da calculadora e da base e data de referência;
  - o aviso fixo da Receita;
  - "não aplicável" para cliente fora do Simples;
  - um alerta quando a opção de IBS/CBS do cliente não foi informada.
- `POST /requests/{id}/rtc-preview` (gestor e operador) e o formulário do painel recalculam a prévia.
- `/health` passa a verificar o `rtc_simples`, sem afetar o status geral.
- `tests/fiscal/rtc_regression/` com pelo menos 5 casos (entrada e saída esperada) gravados a partir da versão fixada. O seed ganha dados fictícios para a demonstração.

**Fora do escopo:**
- Dados fiscais reais dos clientes (ponto 6 da seção 18, pendente).
- Buscar as alíquotas do PGDAS automaticamente (modo assistido, que não atende NFS-e na versão fixada).
- Usar o resultado para preencher o grupo IBS/CBS da DPS. A DPS continua sem esse grupo.
- Calculadora do regime regular (só a classe declarada).
- Atualização automática de versões.
- Envio ao cliente (etapa 9).

## Capabilities

### New Capabilities
- `cbs-ibs-preview`: cálculo informativo de CBS/IBS pela Calculadora RTC – Simples Nacional fixada em versão. Cobre montagem da entrada a partir da DPS e dos cadastros, disparo, persistência, indisponibilidade, recálculo manual, exibição ao gestor, garantia de não alterar a DPS e regressão.
- `sn-effective-rates`: cadastro, pelo gestor, das alíquotas efetivas do Simples Nacional por cliente e competência, usadas só pela prévia.

### Modified Capabilities
- `client-registry`: o perfil de nota passa a aceitar `cAtivSN` e `cClassTrib` opcionais, validados no formato, e o seed ganha dados fictícios para a prévia.
- `health-monitoring`: `rtc_simples` passa a ser verificado no health da calculadora, sem afetar o status geral.

## Impact

- **Código:**
  - novo `modules/rtc/` (`calculator.py`, `http_client.py`, `input_builder.py`, `preview.py`);
  - novo `modules/sn_rates/` (cadastro de alíquotas);
  - `modules/clients` (campos do perfil);
  - `modules/nfse/drafts.py` e `core/ai/tools.py` (disparo depois da DPS válida);
  - `apps/worker/jobs.py` e `modules/whatsapp/queue.py` (job `compute_rtc_preview`);
  - `modules/review/service.py`, `apps/api/routers/requests.py`, `apps/panel/queue.py` e `clients.py` e os templates;
  - `apps/api/routers/health.py`;
  - `scripts/seed.py`.
- **Banco:** migração `0006`. Adiciona `invoice_profiles.c_ativ_sn` e `c_class_trib` e cria a tabela `sn_aliquotas_efetivas`. A tabela `tax_calculations` já existe desde a `0001` e é reaproveitada.
- **Infra:** `.gitmodules`, `government/`, `docker/rtc-simples/Dockerfile`, `scripts/build_rtc_simples.sh` e `docker-compose.yml`. O build precisa de internet (Maven) e leva alguns minutos.
- **Regras invioláveis:** a IA não participa da prévia e nenhum número vem do LLM. A DPS e os valores aprovados não mudam, o que é garantido por teste. Nada é enviado ao cliente.
