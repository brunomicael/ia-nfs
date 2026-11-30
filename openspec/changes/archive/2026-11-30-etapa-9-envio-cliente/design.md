## Context

`ready_to_send` já existe (etapa 8) e `READY_TO_SEND → SENT` está na máquina de estados. `approvals` tem a ação `approve_send` e o campo `usado`; a emissão (etapa 7) já usa o padrão "aprovação de uso único com snapshot". `messages` aceita `direcao='out'` e `delivery_status`; `ingestion.apply_status` já atualiza o status sem regredir, mas ignora mensagens de saída desconhecidas porque ainda não existem. Não há cliente de envio: um teste existente garante isso.

## Goals / Non-Goals

**Goals:** guarda técnica verificável; envio de texto + PDF na janela; template fora dela; entrega visível; auditoria completa; fake para todos os testes.

**Non-Goals:** download de mídia, notificações ao número do gestor (ponto 3, aberto), resposta automática de qualquer tipo, reenvio automático, multi-número.

## Decisions

1. **Único ponto de envio.** `modules/delivery/service.py::send_to_client(session, client, *, approval_id, ...)` é a única função que chama `WhatsAppClient.send_*`. O `HttpWhatsAppClient` só é importado em `modules/delivery` e na composição do app (`apps/api/deps`). Teste AST: nenhum outro módulo de `core`, `modules`, `apps` importa `modules.whatsapp.client`/`http_client` nem chama métodos `send_*`. Alternativa descartada: convenção em revisão de código (não falha sozinha).
2. **Aprovação `approve_send`.** O handler de envio cria a aprovação com `payload_snapshot` = {texto final, tipo (`document`|`question`|`template`), `document_sha256`, `request_id`} e chama `send_to_client` na mesma ação do gestor. A função revalida: aprovação existe, é do pedido, ação `approve_send`, `usado=False`, snapshot igual ao conteúdo a enviar. Qualquer divergência → `ApprovalInvalidError`, nada sai.
3. **No máximo uma vez.** A aprovação é marcada `usado=True` e confirmada (commit) **antes** da chamada HTTP. Falha depois disso grava a mensagem de saída como `failed`, audita e devolve erro legível; o gestor tenta de novo com nova aprovação. Prefere-se perder uma tentativa a enviar duplicado ao cliente.
4. **Síncrono na requisição.** O envio é uma chamada curta (timeout 10 s) disparada pelo clique do gestor, sem job RQ; o resultado aparece de imediato. Alternativa (job) adiciona estado intermediário sem ganho no MVP.
5. **Janela de 24 h.** Aberta se houver mensagem `in` da conversa do cliente nas últimas 24 h (`messages.direcao='in'`, horário do registro). Dentro: texto + documento (upload de mídia, depois mensagem `document` com `id`). Fora: só o template configurado, com o nome fantasia do cliente como parâmetro `{{1}}`, idioma `pt_BR`. O template **não leva o PDF**: o pedido continua `ready_to_send` e o painel orienta a enviar o PDF quando o cliente responder (janela reabre). Template vazio fora da janela → envio recusado com mensagem clara.
6. **Destino.** Telefone do contato autorizado que originou a solicitação (E.164, sem `+` na API); nunca digitado livremente no formulário.
7. **Mensagens de saída.** Cada envio cria `messages` `direcao='out'` com o `wa_message_id` devolvido pela Meta, `tipo` (`text`/`document`/`template`) e `delivery_status='sent'` inicial (ou `failed`). `service_requests.message_ids` continua só com mensagens de entrada; o detalhe localiza as de saída pelas auditorias `delivery_*` (`entidade_id` = pedido, `detalhes.message_id`).
8. **Estados.** Documento enviado → `transition(SENT)`. Pergunta em `awaiting_info` e template não mudam o estado. Cancelado/final → recusa.
9. **Auditoria.** `delivery_sent`, `delivery_failed`, `delivery_refused` (ator = gestor), sem corpo do texto nem do PDF (só tamanho, hash e `wa_message_id`).

## Risks / Trade-offs

- Formato exato das chamadas da Meta (mídia, template) não foi verificável aqui → implementação isolada no `HttpWhatsAppClient`, testada com respx, confirmada em `tests/manual/send_whatsapp.py` (flag explícita).
- Template fora da janela não entrega o PDF → degradação aceita até definir o template com cabeçalho de documento (ponto 4 da seção 18).
- Falha entre "aprovação usada" e a resposta da Meta exige novo clique → aceito (decisão 3).

## Open Questions

- Texto do template e se ele terá cabeçalho de documento (ponto 4).
- Notificação ao gestor no próprio WhatsApp (ponto 3): fora desta etapa.
