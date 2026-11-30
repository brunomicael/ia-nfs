# Tasks

## 1. Calculadora oficial e infraestrutura

- [x] 1.1 Adicionar os submodules `government/calculadora-rtc-simples-nacional` (tag `1.0.2`, commit `f90b6525e6d5823e784baecfc6fef0ad2f04b74f`) e `government/calculadora-rtc-regime-regular` (tag `1.7.3`, commit `354241487cc78173aa4836084b4a29c4da29d353`). Verificar com `git submodule status`, que deve mostrar os dois commits, e conferir que os dois `LICENSE` existem.
- [x] 1.2 Criar `docker/rtc-simples/Dockerfile` (multi-stage, Java 25, `mvnw package`, `flyway:migrate` com a pasta `flyway/` do regime regular, perfil `offline`, `-XX:-UseBASE64Intrinsics`, `curl` para o healthcheck, sem consulta à instalação online) e `scripts/build_rtc_simples.sh`, que confere os commits dos submodules e faz o build. Verificar com `scripts/build_rtc_simples.sh` concluindo e com `calculadora-pro.db` presente na imagem.
- [x] 1.3 Adicionar o serviço `rtc-simples` ao `docker-compose.yml` (rede interna, healthcheck `curl -fsS http://localhost:9103/health`) e `RTC_SIMPLES_URL` (padrão `http://rtc-simples:8082`) ao `x-app` e ao `.env.example`. Verificar com `docker compose up -d rtc-simples` até ficar `healthy` e com `GET /api/versao` respondendo as versões da app e da base pela rede do compose.
- [x] 1.4 Com o container no ar, consultar `GET /api/calculadora/simples-nacional/atividades?data=<competência>` e escolher os `cAtivSN`/`cClassTrib` fictícios do seed e dos testes. Verificar que um cálculo `nao-assistido` de NFS-e com esses códigos responde 200, e registrar no README o `estadoItem` obtido para uma competência de 2026.
- [x] 1.5 Documentar no `README.md`: origem e commits das duas tags, licença e créditos à Receita, build, porta e caminhos, endpoint usado e por que é o não assistido, limitação do `regApIBSCBSSN=2`, ausência de campo de fundamentação legal na versão e procedimento de atualização. Verificar que os comandos documentados rodam como escritos.

## 2. Cadastros

- [x] 2.1 Criar a migração `0006`: `invoice_profiles.c_ativ_sn`/`c_class_trib` e a tabela `sn_aliquotas_efetivas` (`UNIQUE` por escritório, cliente e competência), com os modelos em `database/models/tables.py`. Verificar com testes de `upgrade`/`downgrade` em `tests/integration/test_database.py`.
- [x] 2.2 Aceitar `c_ativ_sn` (2 dígitos) e `c_class_trib` (6 dígitos), opcionais, em `ProfileIn`/`ProfileOut`, no serviço e no formulário do perfil. Verificar com testes de API e de painel: formato válido é gravado, formato inválido dá 422 com a mensagem do campo e campo vazio vira nulo.
- [x] 2.3 Criar `modules/sn_rates/` (schemas Pydantic com `Decimal` entre 0 e 100 e até 4 casas; upsert por competência; remoção; auditoria `sn_rates_created`/`sn_rates_replaced`/`sn_rates_deleted`; isolamento por escritório). Verificar com testes unitários de validação e testes de integração do serviço.
- [x] 2.4 Expor o cadastro de alíquotas (API JSON em `/clients/{id}/sn-rates` e seção "Alíquotas efetivas do Simples" na tela do cliente, só para o gestor, com CSRF). Verificar com testes: gestor cadastra e substitui; operador recebe 403; outro escritório dá 404; valor inválido dá 422.

## 3. Cálculo da prévia

- [x] 3.1 Criar `modules/rtc/calculator.py` com `RtcCalculator`, `RtcResult`, `NullRtcCalculator`, `RegimeRegularRtcClient` (`NotImplementedError`) e um fake para testes. Verificar com o mypy estrito e com um teste unitário de que `RegimeRegularRtcClient.calculate` levanta `NotImplementedError`.
- [x] 3.2 Criar `modules/rtc/http_client.py` (`SimplesNacionalRtcClient`: `POST .../simples-nacional/nao-assistido`, timeout, 1 retentativa só para transporte e 5xx, 4xx vira rejeição, `version()` com cache). Verificar com testes respx: 200, 4xx com mensagem, 5xx duas vezes, timeout seguido de sucesso, `/api/versao` e cache da versão.
- [x] 3.3 Criar `modules/rtc/input_builder.py` (função pura: DPS + perfil + cliente + alíquotas → payload, com o mapeamento de `regApIBSCBSSN` do design, omissões para MEI, nenhum dado do tomador) e `missing_inputs`. Verificar com testes unitários sobre a DPS de referência: campos extraídos da DPS, os três valores de `opcao_ibs_cbs`, MEI, cada motivo de indisponibilidade e ausência de CPF/CNPJ no payload.
- [x] 3.4 Criar `modules/rtc/preview.py::compute_preview(session, request_id, draft_versao, ctx)`, que grava `tax_calculations` (`ok`/`erro`/`indisponivel`, versões, data de referência, request e response, alertas) e a auditoria `rtc_preview_*` sem os payloads. Verificar com testes de integração: cada status, alerta de opção não informada, item `NAO_CALCULADO` registrado como `ok` com o estado, e a garantia de que **o XML da DPS, o hash, o rascunho, o estado e a validade da aprovação ficam idênticos** depois do cálculo.

## 4. Disparo e fila

- [x] 4.1 Adicionar `enqueue_rtc_preview(request_id, draft_versao)` ao `JobQueue`, `RqJobQueue` e `FakeJobQueue`, e o job `compute_rtc_preview` em `apps/worker/jobs.py` (com `RTC_CALCULATOR_FACTORY` substituível). Verificar com testes da fila e um teste com o worker RQ real.
- [x] 4.2 Enfileirar a prévia depois da DPS válida: no fim do job de análise (`prepare_nfse_draft` com DPS válida) e na rota de edição do rascunho (API e painel), sempre depois do commit. Fila quebrada é auditada sem falhar a requisição. Verificar com testes: análise completa enfileira a versão 1; edição válida enfileira a nova versão; DPS inválida não enfileira; fila quebrada mantém a edição salva.

## 5. Revisão, painel e health

- [x] 5.1 Adicionar `rtc_preview` ao detalhe (a prévia da versão vigente, ou a mais recente marcada como desatualizada) e descrever os eventos `rtc_preview_*` na linha do tempo. Verificar com testes em `test_review_service.py` e `test_review_pure.py`.
- [x] 5.2 Criar o bloco "Prévia CBS/IBS — informativa" em `request_detail.html`: valores, situação e motivo do item, memória de cálculo, erros, alertas, versões, data de referência, aviso fixo, "não aplicável", "prévia indisponível" com motivo e "desatualizada". Verificar com testes de painel para cada variante.
- [x] 5.3 Implementar `POST /requests/{id}/rtc-preview` e `POST /panel/requests/{id}/rtc-preview` (gestor e operador, CSRF, 409 sem DPS válida, auditado). Verificar com testes de API e de painel, incluindo 409 e fila quebrada.
- [x] 5.4 Fazer `/health` usar `check_http_service(rtc_simples_url, "/api/versao")`. Verificar com testes respx em `test_health.py`: 200 vira `ok`; falha vira `unavailable` com o HTTP geral em 200; sem URL fica `not_configured`.

## 6. Seed, regressão e regras invioláveis

- [x] 6.1 Preencher o seed com os dados fictícios: `c_ativ_sn`/`c_class_trib` no perfil do primeiro cliente, `opcao_ibs_cbs=no_das` e alíquotas efetivas da competência corrente, marcados como fictícios. Verificar com um teste em `tests/integration/test_seed.py`.
- [x] 6.2 Criar `tests/fiscal/rtc_regression/` com o `record.py` e pelo menos 5 casos gravados contra o container (Anexo III calculado, cAtivSN inadmissível, regime regular, impedimento por sublimite, inconsistência VSN), e o `test_rtc_regression.py`, que só roda com `RUN_RTC_REGRESSION=1`. Verificar rodando a regressão contra o container com todos os casos iguais e registrando o resultado no README.
- [x] 6.3 Verificar as regras invioláveis tocadas:
  - um teste estático garante que `modules/rtc` e `modules/sn_rates` não importam `core.ai`, e que `core/ai` não importa `modules/rtc`/`sn_rates`;
  - um teste garante que a prévia não altera a DPS nem a aprovação;
  - `test_no_outbound.py` cobre o fluxo com a prévia sem nenhuma requisição ao WhatsApp;
  - `test_single_status_writer.py` continua passando.
- [x] 6.4 Rodar `scripts/check.sh` com tudo verde. Atualizar o `CLAUDE.md`: F11 marcada, seções 5, 6, 7 (tabela nova e campos do perfil), 9.3, 12, 13, estado atual e status da seção 14.

## Workflow follow-up

- Arquivar com `/opsx:archive` depois da revisão e com a regressão 6.2 registrada.
- Confirmar que as specs `cbs-ibs-preview`, `sn-effective-rates`, `client-registry` e `health-monitoring` foram sincronizadas.
