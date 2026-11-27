# Tasks

## 1. Gerador oficial e infraestrutura

- [x] 1.1 Adicionar o submodule `government/calculadora-rtc-gerador-danfse` fixado na tag `1.0.0` (commit `8d79e6b2f7fad6375340afcb51c85ed370c64a14`). Verificar com `git submodule status`, que deve mostrar esse commit, e confirmar que `LICENSE` existe no diretório.
- [x] 1.2 Adicionar o serviço `danfse` ao `docker-compose.yml`: build do Dockerfile oficial, sem porta exposta ao host, healthcheck `wget` em `/health/ready`. Passar `DANFSE_URL` (padrão `http://danfse:8080`) ao `x-app` e atualizar o `.env.example`. Verificar com `docker compose config` e com `docker compose up -d --build danfse` até ficar `healthy`.
- [x] 1.3 Adicionar `danfse_timeout_seconds` (padrão 30) a `core/config.py` e ao `.env.example`. Verificar com um teste em `tests/unit/test_config.py`.
- [x] 1.4 Documentar no `README.md` a origem do gerador (tag, commit, licença MIT, créditos à Receita Federal), o endpoint usado, a ressalva do `alpine:latest`/amd64 e o `git submodule update --init`. Verificar que os comandos documentados rodam como escrito.

## 2. Cliente do gerador

- [x] 2.1 Criar `modules/danfse/client.py` com o `DanfseClient` (Protocol), `DanfseUnavailableError`, `DanfseRejectedError` e o `FakeDanfseClient`, que registra o XML recebido e é configurável para PDF, recusa ou indisponibilidade. Verificar com o mypy estrito em `modules`.
- [x] 2.2 Criar `modules/danfse/http_client.py` (`HttpDanfseClient`), que faz `POST /api/danfse?stc=0` com `application/xml` e timeout. Verificar com testes respx em `tests/unit/test_http_danfse_client.py` cobrindo: 200 com PDF; 200 sem `%PDF-`; 400 com `mensagem`; 400 com corpo inválido; 500; timeout e erro de conexão; corpo acima do limite; e que o corpo enviado é idêntico ao XML de entrada.
- [x] 2.3 Adicionar a fixture `tests/fixtures/nfse/nfse_autorizada.xml` (NFS-e escrita à mão, raiz `NFSe`, sem dados reais) e um PDF mínimo de teste. Verificar que os testes de 2.2 e 3.x usam essas fixtures.

## 3. Geração e encadeamento

- [x] 3.1 Implementar `modules/danfse/generation.py::generate_danfse` na ordem do design (trava, status `issued`, idempotência, configuração, leitura com hash, render, `save_document` `danfse_pdf` com chave e origem `gerador_danfse`, `transition` para `ready_to_send`, auditoria `danfse_*` sem XML/PDF). Verificar com `tests/integration/test_danfse_generation.py` cobrindo: geração bem-sucedida; estado diferente de `issued` ignorado; PDF já existente sem nova chamada; não configurado; `nfse_xml` ausente ou adulterado; recusa 400; indisponível; resposta não-PDF; e auditoria sem XML/PDF.
- [x] 3.2 Adicionar `enqueue_danfse` ao `JobQueue`/`RqJobQueue`/`FakeJobQueue` (job `apps.worker.jobs.generate_danfse`, com retentativa `[30, 120, 300]`). Adicionar o job `generate_danfse` em `apps/worker/jobs.py`, que levanta `DanfseRetryError` só em `unavailable`. Verificar com testes unitários da fila e um teste em `tests/integration/test_danfse_worker.py` com o worker RQ real (`SimpleWorker`).
- [x] 3.3 Encadear no job `emit_nfse`: depois do commit com resultado `authorized`, enfileirar o DANFSe. Se a fila falhar, auditar `danfse_enqueue_failed` sem levantar exceção. Verificar com testes que a autorização enfileira uma geração, que as outras saídas não enfileiram e que uma fila quebrada mantém `issued` e não reemite.

## 4. Revisão, API e painel

- [x] 4.1 Implementar `retry_danfse` e `start_danfse` em `modules/review/service.py` (só em `issued`; recusa auditada como `refused`), mais `POST /requests/{id}/retry-danfse` (gestor, CSRF, 409 retornado) e `POST /panel/requests/{id}/retry-danfse`. Verificar com testes de API e de painel: gestor em `issued` enfileira; `ready_to_send` dá 409 sem enfileirar; operador recebe 403; sem CSRF dá 403.
- [x] 4.2 Expor no detalhe a situação derivada do DANFSe (gerado, erro com motivo, pendente) e descrever os eventos `danfse_*` na linha do tempo (`_describe`). Verificar com testes em `tests/integration/test_review_service.py` e `tests/unit/test_review_pure.py`.
- [x] 4.3 Adicionar o bloco "DANFSe" em `request_detail.html`: situação, erro, `<object>` com `?inline=1`, link de download e botão "Gerar DANFSe novamente" só para o gestor em `issued`. Verificar com testes em `tests/integration/test_panel_emission.py`, que conferem a presença do PDF embutido em `ready_to_send`, do botão em erro e a ausência do botão para o operador.
- [x] 4.4 Fazer `GET /documents/{id}` aceitar `?inline=1` (disposição `inline` só para `danfse_pdf`). Verificar com testes em `tests/integration/test_documents_api.py`: PDF inline, XML com inline continua como anexo, outro escritório dá 404 e PDF adulterado é recusado.

## 5. Health

- [x] 5.1 Fazer `check_http_service` receber o caminho e exigir 200, e usar `/health/ready` para o `danfse`. Verificar com testes em `tests/integration/test_health.py`, usando respx: pronto vira `ok`; 503 ou sem resposta vira `unavailable` com HTTP geral 200; sem URL vira `not_configured`.

## 6. Regras invioláveis e integração

- [x] 6.1 Verificar as regras invioláveis tocadas pela etapa:
  - `tests/integration/test_no_outbound.py` continua passando e cobre o fluxo emissão → DANFSe → `ready_to_send`, sem nenhuma requisição ao WhatsApp.
  - Um teste garante que o gerador recebe exatamente o `nfse_xml` e nunca a DPS.
  - `tests/unit/test_single_status_writer.py` continua passando (o status só muda por `transition()`).
  - Um teste garante que a auditoria `danfse_*` não contém XML nem PDF.
- [x] 6.2 Criar `tests/manual/danfse_container.py`, que só roda com flag explícita: manda a fixture `nfse_autorizada.xml` ao container local e confere que a resposta é um PDF. Rodar contra `docker compose up -d danfse` e registrar o resultado no README. Se a fixture for recusada pelo gerador, ajustar a fixture, não o código.
- [x] 6.3 Rodar `scripts/check.sh` (ruff, mypy, pytest) com tudo verde. Atualizar o `CLAUDE.md` (F8 marcada, seção 6 com `modules/danfse/` e `danfse` no compose, endpoints da seção 12, estado atual e status da seção 14).

## Workflow follow-up

- Arquivar a mudança com `/opsx:archive` depois da revisão e com o teste manual 6.2 registrado.
- Fazer commit e conferir que as specs `danfse-generation`, `document-storage` e `health-monitoring` foram sincronizadas em `openspec/specs/`.
