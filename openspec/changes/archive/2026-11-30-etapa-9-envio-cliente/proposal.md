## Why

O fluxo termina em `ready_to_send`, mas nada chega ao cliente: falta o último passo do roteiro (CLAUDE.md seção 17, itens 6 a 8). A regra inviolável nº 1 exige que esse passo seja uma **guarda técnica** (um único caminho de código, com aprovação do gestor de uso único), não só convenção.

## What Changes

- Novo módulo `modules/delivery/` com `send_to_client()`, único chamador da API de envio do WhatsApp para clientes; exige `approval_id` do tipo `approve_send`, válido e não usado.
- Interface `WhatsAppClient` com implementação HTTP (Cloud API: texto, template, upload e envio de documento) e fake para testes.
- Janela de 24 h: dentro dela, texto + PDF; fora, só o template `WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO` (texto aprovado pela Meta ainda em aberto, ponto 4 da seção 18).
- `POST /requests/{id}/send` e formulário no painel (texto editável, PDF do DANFSe anexado), só gestor; `ready_to_send → sent`.
- Pergunta de esclarecimento em `awaiting_info` pelo mesmo caminho (texto sugerido editável, sem mudar o estado).
- Linhas de saída em `messages` criadas no envio; os eventos de status da Meta (já tratados na etapa 3) passam a aparecer no detalhe da solicitação.
- Teste automatizado da guarda: nenhum outro módulo alcança a API de envio e a função falha sem `approval_id` válido.

## Capabilities

### New Capabilities
- `client-delivery`: envio ao cliente pelo WhatsApp somente por ação do gestor, com guarda técnica, janela de 24 h, status de entrega e auditoria.

### Modified Capabilities
- `review-queue`: detalhe mostra o bloco de envio (janela, texto editável, status de entrega) e a ação "Enviar ao cliente".

## Impact

- Código: `modules/delivery/` (novo), `modules/whatsapp/client.py` e `http_client.py` (novos), `modules/review/service.py`, `apps/api/routers/requests.py`, `apps/panel/queue.py`, `request_detail.html`, `core/config.py`, `.env.example`, `README.md`.
- Banco: sem tabela nova; `approvals` (`approve_send`, `usado`) e `messages` (`direcao='out'`) já existem. Possível migração só se o snapshot exigir coluna (não previsto).
- Teste atual `test_no_outbound.py` (nada sai do recebimento) continua valendo; ganha um teste irmão da guarda.
- Dependência externa: credenciais reais da Meta (`WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`) só no teste manual.
