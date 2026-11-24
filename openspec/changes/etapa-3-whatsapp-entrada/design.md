# Design

## Context

Estado atual: modelos `Conversation`, `Message`, `ServiceRequest` e `ClientContact` existem (etapa 1); `wa_message_id` é único; `normalize_phone` e `get_office` prontos; worker RQ ocioso; `Settings` já tem `WHATSAPP_APP_SECRET` e `WHATSAPP_VERIFY_TOKEN`. O webhook não tem usuário logado, então o escritório vem de `get_office`. Ver `proposal.md` e CLAUDE.md seções 5, 9.1 e 10.

## Goals / Non-Goals

**Goals:** entrada segura, idempotente e rápida; identificação correta do cliente; nenhuma resposta ao remetente; código de borda fino sobre funções puras.

**Non-Goals:** envio ao WhatsApp, IA, agrupamento de mensagens, download de mídia, máquina de estados central.

## Decisions

- **Divisão em módulos:** `modules/whatsapp/signature.py` (HMAC), `parser.py` (payload da Meta → eventos tipados, função pura), `ingestion.py` (grava conversa e mensagem, atualiza status), `queue.py` (interface `JobQueue` + `RqJobQueue` + `FakeJobQueue`), `modules/requests/intake.py` (identifica cliente e cria a solicitação), `apps/api/routers/whatsapp.py` (borda HTTP) e `apps/worker/jobs.py` (job). Não existe cliente de envio do WhatsApp nesta etapa; isso torna a regra 1 verdadeira por construção, e um teste confirma que nada sai.
- **Assinatura:** validada sobre o **corpo bruto** (`await request.body()`) antes de interpretar JSON; `hmac.compare_digest`; segredo ausente → 401 (falha fechada).
- **Persistir na requisição, processar no worker:** a requisição grava `conversation` e `message` (durável, rápido) e enfileira `process_inbound_message(message_id)`. Alternativa: enfileirar o payload bruto e gravar tudo no worker; descartada porque uma queda do Redis perderia a mensagem, enquanto assim ela já está no banco.
- **Idempotência em duas camadas:** a fonte da verdade é a restrição única de `messages.wa_message_id` (inserção com `ON CONFLICT DO NOTHING`/captura de `IntegrityError`). O Redis (`SET NX`, chave `wa:msg:<id>`, TTL 24 h) é só atalho para descartar reentregas, e a chave é gravada **depois** de gravar e enfileirar com sucesso; assim uma falha no meio não bloqueia a reentrega. Reentrega de mensagem já gravada, mas sem solicitação, é enfileirada de novo.
- **Falha ao enfileirar → 503** para que a Meta reenvie (a Meta reenvia em respostas não 2xx).
- **Job idempotente:** `pg_advisory_xact_lock` por mensagem e verificação de solicitação existente (`message_ids @> [id]`) antes de criar.
- **Uma solicitação por mensagem nesta etapa.** O agrupamento "3 mensagens em 60 s" (8.4) é da etapa 4, que poderá mesclar solicitações `received` do mesmo telefone. Suposição registrada.
- **Identificação:** `phone_variants(e164)` gera o número e a variante com/sem o 9º dígito (celulares `+55 DDD 9XXXXXXXX`); a busca usa `IN (variantes)` no escritório e o número exato vence a variante. Como o telefone é único por escritório, nunca há ambiguidade. O telefone usado é o do **remetente da mensagem** (`from`), pois a conversa guarda só a primeira variante vista.
- **Status de entrega:** migração `0003` adiciona `messages.delivery_status` (CHECK em `sent|delivered|read|failed`) e `delivery_status_at`. Ordem `sent < delivered < read`; `failed` só se não houver `read`. Status para mensagem inexistente só gera log, pois as linhas de saída serão criadas no envio (etapa 9).
- **Tipos de mensagem:** `text` vira conteúdo; `image`, `document`, `audio`, `video`, `sticker`, `location`, `contacts`, `button`, `interactive`, `reaction`, `unsupported` ficam gravados com metadados em `payload_bruto`; todos exceto `text` geram `needs_human` ("tipo de mensagem não interpretado" / "mídia não interpretada"). Reações são ignoradas (sem solicitação). Sem download de mídia.
- **Logs:** telefone mascarado (últimos 4 dígitos) e sem conteúdo de mensagem; nenhum token.
- **Testes:** fixtures JSON em `tests/fixtures/whatsapp/` no formato real da Cloud API; respx sem rotas para provar que nada sai; um teste executa o job pelo `rq.SimpleWorker` em modo burst com o Redis do compose.

## Risks / Trade-offs

- [Reentrega entre gravar e enfileirar gera 2 jobs] → job idempotente com lock.
- [Variante do 9º dígito casar com contato errado] → só vale para celulares BR; ambiguidade → `needs_human`.
- [Payload grande ou malformado] → JSON inválido com assinatura válida responde 200 e é registrado em log (a Meta não deve reenviar lixo); campos ausentes são ignorados pelo parser.
- [Segredos de webhook ausentes em dev] → webhook fechado (401/403) até configurar; documentado no README.

## Migration Plan

`alembic upgrade head` aplica a `0003` (colunas anuláveis, sem impacto em dados). Configurar o webhook na Meta apontando para `https://<host>/webhooks/whatsapp` com o verify token. Rollback: `alembic downgrade -1`.

## Open Questions

- Nenhuma que altere specs ou tarefas.
