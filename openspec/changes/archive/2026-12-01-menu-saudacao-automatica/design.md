# Design

## Context

Hoje o recebimento nunca responde (regra 1; spec `inbound-processing`), `send_to_client()` é o único chamador do cliente WhatsApp e exige aprovação de uso único, e o parser só trata texto e mídia (`modules/whatsapp/parser.py`). O agrupamento por 20 s existe (`intake.py`), a IA extrai tudo de um texto livre e `awaiting_info` exige que o gestor escreva a pergunta. Ver proposal.md.

## Goals / Non-Goals

**Goals:** tirar do gestor a leitura de saudações e a coleta de dados; manter a revisão do gestor sobre o trabalho fiscal; manter o envio ao cliente de qualquer entregável sob `approve_send`.
**Non-Goals:** conversa aberta, mensagens com dados fiscais, IA redigindo texto ao cliente.

## Decisions

1. **Exceção mínima e testável à regra 1.** Nova função `send_automatic(session, conversation, kind, params)` **em `modules/delivery`** (continua o único módulo que importa o cliente WhatsApp). Ela aceita só `kind ∈ {menu, coleta, confirmacao_registro}` e **resolve o texto no catálogo**; quem chama não passa texto livre. Teste AST garante: nenhum outro módulo importa o cliente; `send_automatic` não aceita texto; nenhum kind carrega documento ou valor.
2. **Camadas de proteção, todas desligadas por padrão:** (a) `AUTO_REPLIES_ENABLED` (ambiente); (b) `tenant_settings.auto_replies_enabled` (gestor, auditado); (c) só contato autorizado de cliente ativo; (d) só dentro da janela de 24 h (sempre verdadeira quando a resposta é a uma mensagem recebida); (e) limites: no máximo 1 menu por conversa a cada 6 h e 10 mensagens automáticas por conversa por hora, com disjuntor que desliga o envio automático da conversa e abre `needs_human`.
3. **Detecção de saudação determinística, sem IA.** Texto normalizado (minúsculas, sem acento nem pontuação) igual a um item de lista fechada: `oi, ola, bom dia, boa tarde, boa noite, menu, ajuda, opcoes, inicio`. Qualquer texto com outro conteúdo **não** dispara o menu e segue o caminho atual até a IA, preservando o exemplo F3 ("Bom dia, preciso de uma nota…"). *Alternativa:* classificar saudação com a IA — rejeitada: custo, latência e risco de responder a pedidos reais.
4. **Catálogo versionado em código** (`modules/intake_flow/catalog.py`) com, por intenção: rótulo, `tratamento` (`guiado` ou `contador`), campos, origem de cada campo, validador e texto da pergunta. Versão do catálogo vai na auditoria. Mudar texto exige mudança de código revisada; não há edição livre no painel nesta mudança.
5. **Menu em texto numerado** (funciona sem template e sem recurso interativo). Resposta interativa (lista/botão) é aceita se chegar, mas o envio v1 é texto. Escolha por número exato `1`–`7`; outro texto durante o menu → 1 lembrete fixo ("responda com o número") e depois segue ao fluxo normal da IA.
6. **Estado do fluxo em `conversation_flows`:** `conversation_id`, `intencao`, `etapa`, `coletado` (JSON), `tentativas`, `expira_em` (30 min de inatividade), `situacao` (`ativo|concluido|expirado|cancelado`). No máximo 1 ativo por conversa. Expirar **não envia nada**; a próxima mensagem é tratada como nova entrada.
7. **Dados por intenção (resposta à pergunta "quais dados seriam usados"):**

| Intenção (opção) | Pedido ao cliente | Validação | Vem do cadastro/sistema (nunca do cliente nem da IA) |
|---|---|---|---|
| `emitir_nota_fiscal` | valor; serviço (escolher o número entre os perfis do próprio cliente); tomador: nome e CPF/CNPJ (opcional); competência (padrão: mês atual); descrição extra (opcional) | valor pelo parser de R$ existente; serviço por número da lista; documento por dígitos verificadores | código de serviço, NBS, alíquota, retenção (`invoice_profile`); emitente, município, numeração da DPS; prévia CBS/IBS |
| `declaracao_faturamento` (contador) | nenhum | — | encaminha ao gestor |
| `recalcular_guia` (contador) | nenhum | — | encaminha ao gestor |
| `atualizar_parcelamento` (contador) | nenhum | — | encaminha ao gestor |
| `consultar_documento` (contador) | nenhum | — | encaminha ao gestor |
| `consultar_solicitacao` (contador) | nenhum | — | encaminha ao gestor |
| `atendimento_humano` | nenhum | — | encaminha ao gestor |

Quando as fases de `pos-mvp-escopo-ampliado` entrarem, cada opção do tipo `contador` passa a `guiado` com seus campos previstos: **declaração** (período; receitas não emitidas por NFS-e ou "sem movimento"; a receita das NFS-e emitidas vem do sistema), **guia** (competência; data prevista de pagamento; o valor vem do órgão), **parcelamento** (qual parcelamento; consultar ou emitir parcela; o valor vem do órgão), **segunda via** (tipo e período ou número; o documento vem de `documents` do próprio cliente). Cada uma exige procuração e a fase correspondente; a prontidão por cliente indica quando liberar.
8. **Entrega ao fluxo atual:** com os campos completos, cria a `service_request` com `intent` fixada pela escolha e `extracted` já preenchido; o **perfil é o escolhido pelo cliente** (regra 4 preservada: a IA não escolhe código fiscal). A IA fica opcional nesse caminho (no máximo para normalizar a descrição extra) e **não decide** intenção nem perfil. `decide()` continua aplicando valor, confiança (quando houver IA) e regras de DPS. O gestor recebe `awaiting_review` como hoje.
9. **Pedir o menu no meio do fluxo** conta como resposta inválida: o limite de 1 menu por 6 h impede reenviá-lo, e o fluxo expira sozinho em 30 min. Um comando de cancelar fica fora desta mudança (exigiria um quarto tipo de mensagem).
10. **Reperguntas fixas:** campo inválido ou ausente → repete a pergunta daquele campo, no máximo 2 vezes; depois cria a solicitação `needs_human` com o motivo, sem novas mensagens automáticas. `awaiting_info` com pergunta escrita pelo gestor continua existindo no caminho de texto livre.
11. **Auditoria:** cada mensagem automática grava `auto_message_sent` (kind, versão do catálogo, conversa) e uma linha em `messages` (direção `out`); recusas e disjuntor gravam `auto_message_refused`. O texto não vai à auditoria, só o kind e a versão.
12. **Privacidade (LGPD):** o menu pode usar o nome do contato; a pergunta do serviço lista **os nomes dos perfis do próprio cliente**, enviados ao número autorizado desse cliente. Nenhum CNPJ, valor, documento ou dado de outro cliente é enviado. Registrar a finalidade no termo do escritório.
13. **Parser:** `interactive` (`list_reply.id`, `button_reply.id`) passa a ser lido como escolha; hoje seria tratado como mídia e iria a `needs_human`.

## Risks / Trade-offs

- [Resposta indevida a um cliente] → lista fechada de saudações, só contato autorizado, chaves desligadas por padrão, limites e disjuntor.
- [Cliente espera algo que não existe] → opções sem automação marcadas "(com o contador)" e confirmação fixa; `needs_human`.
- [Quebra da regra 1] → exceção restrita a três kinds sem dado fiscal, por função própria e teste AST; documentos e valores continuam só por `send_to_client` + `approve_send`.
- [Cliente digita livre no meio do fluxo] → resposta inválida vira reiteração limitada e depois `needs_human`.
- [Loop entre bots/spam] → limite por hora e disjuntor por conversa.
- [Gestor perde visibilidade] → fila e linha do tempo mostram o fluxo e as mensagens automáticas, com autor `system`.

## Migration Plan

Migração aditiva (`conversation_flows`, colunas em `tenant_settings`), a partir da `0008` (a `0007` já existe). Rollback: desligar `AUTO_REPLIES_ENABLED`; o comportamento volta ao atual, sem resposta ao cliente. Ligar primeiro só no número de teste do escritório piloto.

## Open Questions

- Texto exato do menu e das perguntas: o responsável aprova o catálogo (pt-BR) antes de ligar a chave; não muda a estrutura.
- Se a confirmação de registro deve existir para as opções "com o contador" ou se basta o menu avisar. A estrutura suporta ambas.
