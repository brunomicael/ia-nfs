# Tasks

## 1. Cliente WhatsApp de envio

- [x] 1.1 Criar `modules/whatsapp/client.py` com o `WhatsAppClient` (Protocol: `send_text`, `send_template`, `upload_media`, `send_document`), erros `WhatsAppUnavailableError`/`WhatsAppRejectedError` e o `FakeWhatsAppClient` (registra chamadas, configurável para falhar). Verificar com mypy estrito.
- [x] 1.2 Criar `modules/whatsapp/http_client.py` (`HttpWhatsAppClient`, Graph API, token e `phone_number_id` de `Settings`, timeout 10 s) e `apps/api/deps` para injeção. Verificar com testes respx em `tests/unit/test_http_whatsapp_client.py`: sucesso de cada operação, 4xx com erro da Meta, 5xx, timeout, corpo sem `messages[0].id`, e que o token não aparece em log.
- [x] 1.3 Documentar em `core/config.py`/`.env.example` os campos já existentes de envio e `WHATSAPP_API_VERSION`, `WHATSAPP_TEMPLATE_LANGUAGE` (padrão `pt_BR`). Verificar com teste em `tests/unit/test_config.py`.

## 2. Guarda e serviço de envio

- [x] 2.1 Criar `modules/delivery/service.py::send_to_client` (validação da aprovação `approve_send`, snapshot, `usado=True` + commit antes da chamada, janela de 24 h, destino do contato originador, mensagem de saída, auditoria sem corpo/PDF). Verificar com `tests/integration/test_delivery.py`: janela aberta (texto + PDF → `sent`), fechada com e sem template, pergunta em `awaiting_info`, sem aprovação, aprovação usada, snapshot divergente, PDF adulterado, falha da Meta (`failed`, estado mantido), cancelado/final.
- [x] 2.2 Teste da guarda em `tests/integration/test_delivery_guard.py`: análise AST proibindo importar `modules.whatsapp.client`/`http_client` e chamar `send_*`/`upload_media` fora de `modules/delivery` e da composição, o host da Graph API só no cliente HTTP e `send_to_client` chamada só pelo serviço de revisão. Os fluxos automáticos continuam cobertos por `test_no_outbound.py` (respx sem rotas), pois nenhum deles recebe cliente de envio.
- [x] 2.3 Garantir que `apply_status` atualize a mensagem de saída criada no envio e adicionar o resumo de entrega por pedido. Verificar com teste de sequência `sent → delivered → read` e `failed` após `read` ignorado.

## 3. API e painel

- [x] 3.1 Implementar em `modules/review/service.py` o preparo do envio (`prepare_send`: texto padrão, janela, tipo, PDF) e a ação de envio (cria `approve_send` e chama `send_to_client`), mais `POST /requests/{id}/send` (gestor, CSRF, 409/422 retornados, auditoria da recusa) e `POST /panel/requests/{id}/send`. Verificar com testes de API e painel: gestor envia; operador 403; sem CSRF 403; estado inválido 409; texto vazio 422.
- [x] 3.2 Adicionar o bloco "Enviar ao cliente" em `request_detail.html` (janela, texto editável, PDF, status de entrega) e eventos `delivery_*` na linha do tempo (`_describe`). Verificar com testes em `tests/integration/test_panel_delivery.py`: bloco para gestor, ausência para operador, status "lida", aviso de janela fechada.
- [x] 3.3 Manter a garantia do recebimento em `tests/integration/test_no_outbound.py` (respx sem rotas) e excluir da varredura de imports de `modules/whatsapp` apenas os arquivos do cliente de envio, agora vigiados por `test_delivery_guard.py`. Verificar que a suíte inteira continua verde.

## 4. Teste manual e fechamento

- [x] 4.1 Criar `tests/manual/send_whatsapp.py` (flag `RUN_WHATSAPP_SEND=1`, número de teste do escritório) para validar texto, mídia e template contra a Meta real.
- [x] 4.2 Atualizar `README.md` (envio, janela, template) e `CLAUDE.md` (seções 3 F9, 6, 9.1, 12, 14, estado atual). Verificar `scripts/check.sh` verde.
