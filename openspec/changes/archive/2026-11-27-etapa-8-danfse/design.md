# Design

## Context

- A etapa 7 (`modules/nfse/emission.py::emit_nfse`) termina em `issued` e guarda o XML da NFS-e como documento `nfse_xml` (origem `sefin_nacional`, com `chave_acesso`) via `modules/documents/storage.save_document`. O job RQ `apps.worker.jobs.emit_nfse` faz commit e só levanta exceção em `unavailable`, para o RQ repetir.
- `core/workflow/states.py` já tem `ISSUED → READY_TO_SEND`, e o `CHECK` de `documents.tipo` já aceita `danfse_pdf`. `CONTENT_TYPES` e `EXTENSIONS` do storage também já conhecem o PDF.
- `/health` já tem `danfse` em `checks`, mas `check_http_service` faz `GET` na URL-base e considera qualquer resposta como `ok`.
- O gerador oficial (tag `1.0.0`, commit `8d79e6b`) foi lido nesta etapa:
  - Expõe `POST /api/danfse` com o corpo XML bruto da NFS-e (raiz `NFSe`) e `Content-Type: application/xml`. A query `stc` (`0/1/2`, padrão 0) e `canhoto` (padrão `true`) são opcionais. A resposta é `200 application/pdf`.
  - Os erros vêm como `400` JSON `{"sucesso": false, "mensagem": "..."}`. O README avisa que hoje erros internos também saem como 400.
  - Os health checks são `GET /health/live` e `GET /health/ready` (`200 {"status":"ok"}`, ou `503` no shutdown). A porta padrão é 8080, e o XML pode ter até 5 MiB.
  - O Dockerfile faz build em `golang:1.27.1` e roda em `alpine:latest`, com `GOARCH=amd64` fixo.
  - O gerador nunca loga o corpo.

## Goals / Non-Goals

**Goals:**
- Reaproveitar o padrão da etapa 7: interface com implementação HTTP e fake, job RQ com retentativa só para falha transitória, auditoria com autor `system` e transição só por `transition()`.
- Garantir que o gerador nunca receba nada além do `nfse_xml` com hash conferido.

**Non-Goals:**
- Nova tabela para tentativas de DANFSe (ver decisão 4).
- Reproduzir no Python a validação ou a renderização do gerador.

## Decisions

1. **Encadeamento no worker, não dentro de `emit_nfse`.** O job `apps.worker.jobs.emit_nfse`, depois do commit com resultado `authorized`, chama `queue.enqueue_danfse(request_id)`. Se a fila falhar, ele audita `danfse_enqueue_failed` e faz commit, sem levantar exceção (não reemitir é crítico). Assim `modules/nfse/emission.py` continua sem depender da fila, e a geração só começa depois que a NFS-e está confirmada no banco.
   *Alternativa:* gerar o PDF no mesmo job da emissão. Foi descartada porque uma falha do gerador faria o RQ repetir o job de emissão inteiro e misturaria as retentativas das duas integrações.

2. **Módulo `modules/danfse/`.**
   - `client.py` tem o `DanfseClient` (Protocol) com `render(nfse_xml: bytes) -> bytes`, as exceções `DanfseUnavailableError` (timeout, conexão ou 5xx) e `DanfseRejectedError(mensagem, http_status)` (4xx), e o `FakeDanfseClient`.
   - `http_client.py` tem o `HttpDanfseClient(base_url, timeout)` com `httpx`, que manda `POST {base}/api/danfse?stc=0` e cabeçalhos `Content-Type: application/xml` e `Accept: application/pdf`. Na resposta 200, exige que o corpo comece com `%PDF-` e tenha no máximo 20 MiB; se não, levanta `DanfseRejectedError("resposta não é um PDF")`. Num 4xx, lê `mensagem` do JSON (tolerante a corpo inválido) e corta em 500 caracteres. Não passa `canhoto`, para valer o padrão oficial.
   - `generation.py` tem `generate_danfse(session, request_id, ctx) -> Outcome`, em que `ctx` traz `client: DanfseClient | None` e `storage`. Os resultados possíveis são `ignored`, `generated`, `already_generated`, `not_configured`, `rejected`, `integrity_error` e `unavailable`.

3. **Ordem dentro de `generate_danfse`.**
   1. Faz `session.get(..., with_for_update=True)`. Se o status não for `issued`, devolve `ignored` (sem auditoria, como em `emit_nfse`).
   2. Se já existe um `danfse_pdf`, faz a transição para `ready_to_send` e devolve `already_generated`.
   3. Sem cliente configurado, audita `danfse_failed` com o motivo "Gerador de DANFSe não configurado" e devolve `not_configured`.
   4. Lê o `nfse_xml` mais recente com `storage.read(caminho, sha256)`. Se faltar o documento ou o hash não conferir, audita `danfse_failed` e devolve `integrity_error`.
   5. Audita `danfse_started` e chama `client.render`.
   6. Em caso de sucesso, chama `save_document(..., "danfse_pdf", pdf, chave_acesso=nfse.chave_acesso, origem="gerador_danfse")`, audita `danfse_generated` com o sha256, faz `transition(..., READY_TO_SEND, reason="DANFSe gerado")` e devolve `generated`.
   7. Num `DanfseRejectedError`, audita `danfse_failed` com a mensagem e devolve `rejected`. Num `DanfseUnavailableError`, audita `danfse_unavailable` e devolve `unavailable`, e o job levanta `DanfseRetryError` para o RQ repetir com `[30, 120, 300]` s.

   Todas as falhas mantêm `issued`. A trava de linha garante um único PDF quando dois jobs correm juntos.

4. **Situação do DANFSe derivada, sem migração.** O detalhe calcula a situação assim: há `danfse_pdf` → "gerado"; o último evento `danfse_*` é uma falha → "erro" com o motivo; nos outros casos → "pendente". O detalhe já carrega a auditoria para montar a linha do tempo.
   *Alternativa:* uma tabela `danfse_renders` espelhando `nfse_emissions`. Foi descartada porque não há estado de negócio a guardar além do PDF (ao contrário da emissão, aqui não há chave nem idempotência remota), e ela custaria uma migração.

5. **Retentativa manual.** A função `review.service.retry_danfse(session, user, request_id)` aceita só `issued` e audita `danfse_retry_requested`. Ela é recusada (com auditoria `refused`) nos outros estados e depois chama `start_danfse(session, queue, request_id)`, que faz commit e enfileira, no mesmo molde de `start_emission`. Ela é exposta em `POST /requests/{id}/retry-danfse` (JSON, `Gestor`, CSRF) e em `POST /panel/requests/{id}/retry-danfse`. Os handlers **retornam** 409, em vez de levantar, como já é convenção, para confirmar a auditoria da recusa.

6. **Visualização no painel.** `GET /documents/{id}?inline=1` responde com `Content-Disposition: inline` só para `danfse_pdf`. O detalhe embute o PDF com `<object data="/documents/{id}?inline=1" type="application/pdf">`, com fallback para o link de download. Hoje não há CSP nem `X-Frame-Options`, então a exibição na mesma origem funciona. Se uma política de segurança for adicionada depois, ela precisa permitir `frame-ancestors 'self'`.

7. **Infra.**
   - O submodule fica em `government/calculadora-rtc-gerador-danfse`, no commit da tag `1.0.0`.
   - O serviço `danfse` do compose usa `build: ./government/calculadora-rtc-gerador-danfse`, sem `ports` para o host (só a rede interna). O healthcheck é `["CMD", "wget", "-q", "-O", "/dev/null", "http://localhost:8080/health/ready"]` (o busybox wget vem no alpine), e `LOG_LEVEL` fica em `info`.
   - O `x-app` recebe `DANFSE_URL: ${DANFSE_URL:-http://danfse:8080}`. Não haverá `depends_on` duro: api e worker sobem mesmo se o build do gerador falhar, e o fluxo já trata o gerador ausente.
   - `Settings` ganha `danfse_timeout_seconds: float = 30.0`.

8. **Health.** `check_http_service(url, path)` passa a pedir `url + path` e exige status 200. O DANFSe usa `/health/ready`, e o RTC mantém o comportamento atual até a etapa 6b.

## Risks / Trade-offs

- [O Dockerfile oficial usa `alpine:latest` e `GOARCH=amd64`, então a imagem não é reprodutível bit a bit e não roda nativamente em ARM] → Fixamos o código-fonte (commit), que é o que importa para o leiaute. Registramos no README e não alteramos o upstream. Um ARM pode usar emulação.
- [O gerador classifica erros internos como 400, então uma recusa pode ser falha transitória] → 400 não tem retentativa automática, mas o gestor tem o botão "Gerar DANFSe novamente" e a mensagem fica visível.
- [Para testar com o XML real é preciso uma NFS-e autorizada, que só existe após o teste manual da etapa 7] → Testes automatizados usam `FakeDanfseClient`, respx e um XML de NFS-e escrito à mão em `tests/fixtures/nfse/`. Há também um roteiro manual (`tests/manual/danfse_container.py`, com flag explícita) que manda esse XML ao container local e confere que volta um PDF.
- [O build Go no `docker compose up --build` deixa o primeiro start mais lento] → Isso só afeta o primeiro build, e o cache do Docker resolve os seguintes.
- [Um `issued` sem DANFSe pode ficar parado se a fila cair] → O caso é auditado e aparece no detalhe como "pendente", com o botão de nova geração.

## Migration Plan

Não há migração de banco. Para implantar: `git submodule update --init`, `docker compose up -d --build`. Solicitações `issued` de antes da etapa 8 ficam "pendentes", e o gestor usa "Gerar DANFSe novamente". O rollback é remover o serviço `danfse` e deixar `DANFSE_URL` vazia: as notas continuam `issued` com o aviso de gerador não configurado.
