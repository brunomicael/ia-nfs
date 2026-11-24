# Tasks

## 1. Migração e fixtures

- [x] 1.1 Adicionar `delivery_status` (CHECK `sent|delivered|read|failed`) e `delivery_status_at` a `Message` e criar a migração `0003`; teste de integração confirma o upgrade, o downgrade e a rejeição de estado inválido
- [x] 1.2 Criar fixtures em `tests/fixtures/whatsapp/` no formato da Cloud API (texto, texto duplicado, vários itens no mesmo payload, imagem, documento, áudio, reação, status sent/delivered/read/failed, remetente sem o 9º dígito); verificar que cada JSON carrega com `json.load` num teste

## 2. Funções puras

- [x] 2.1 Implementar `modules/whatsapp/signature.py` (HMAC-SHA256, tempo constante); testes unitários para assinatura válida, inválida, ausente e segredo vazio
- [x] 2.2 Implementar `modules/whatsapp/parser.py` (payload → `InboundMessage`/`StatusEvent`, telefone em E.164, ignora campos ausentes e reações); testes unitários sobre todas as fixtures
- [x] 2.3 Implementar `phone_variants` em `modules/clients/phone.py` (com/sem 9º dígito para celulares BR, sem alterar fixos nem números estrangeiros); testes unitários

## 3. Webhook e ingestão

- [x] 3.1 Implementar `GET /webhooks/whatsapp` (verificação com 403 se token ausente ou errado); testes cobrem token correto, errado e não configurado
- [x] 3.2 Implementar `modules/whatsapp/queue.py` (`JobQueue`, `RqJobQueue`, `FakeJobQueue`) e `modules/whatsapp/ingestion.py` (conversa, mensagem, estado de entrega sem regressão); testes de integração para criação, duplicidade e ordem de status
- [x] 3.3 Implementar `POST /webhooks/whatsapp` (assinatura sobre corpo bruto, 401 sem processar, grava e enfileira, atalho Redis gravado após sucesso, 503 se o enfileiramento falhar, JSON inválido → 200 com log); testes: assinatura inválida/ausente/segredo vazio, entrega duplicada, entregas simultâneas, falha de fila com reentrega e tempo de resposta < 1 s

## 4. Processamento no worker

- [x] 4.1 Implementar `modules/requests/intake.py` (identificação por telefone com variantes, criação idempotente da solicitação com lock, casos desconhecido, sem permissão, cliente inativo, mídia) e a auditoria `message_received`/`request_created` com telefone mascarado; testes de integração para cada cenário da spec
- [x] 4.2 Criar `apps/worker/jobs.py` (`process_inbound_message`) e registrá-lo no worker; teste executa um job real com `rq.SimpleWorker` em burst e confere a solicitação criada
- [x] 4.3 Teste de que nenhum fluxo de entrada faz requisição de saída (respx sem rotas) e de que `modules/whatsapp` não contém cliente de envio; incluir no `scripts/check.sh` via pytest

## 5. Documentação e verificação final

- [x] 5.1 Atualizar `README.md` (configurar `WHATSAPP_APP_SECRET`/`WHATSAPP_VERIFY_TOKEN`, URL pública, como simular um evento assinado com curl) e `CLAUDE.md` (estado atual e status); verificar o roteiro simulando um evento assinado na stack Docker e vendo a solicitação criada no banco
- [x] 5.2 Verificar as regras invioláveis tocadas (1: nada enviado ao cliente; 6: auditoria; 7: segredos fora de log) e rodar `scripts/check.sh` e `openspec validate etapa-3-whatsapp-entrada --strict`; fazer o commit em inglês com a suíte passando

## Workflow follow-up

- Arquivar a mudança (`/opsx:archive`) após a revisão.
