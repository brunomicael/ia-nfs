# Tasks

O envio automático nasce desligado (`AUTO_REPLIES_ENABLED=false`, habilitação do escritório desligada). Com tudo desligado, a suíte atual deve passar sem alteração de comportamento.

## 1. Regras e configuração

- [x] 1.1 Reescrever no CLAUDE.md a regra 1, a seção 9.1, o critério F1 e a seção 8.4 conforme `design.md` (exceção delimitada a 3 tipos de mensagem). Verificar: revisão do responsável antes de qualquer código.
- [x] 1.2 Adicionar `AUTO_REPLIES_ENABLED` (padrão falso) em `core/config.py` e `.env.example`, e migração `0008`: coluna `tenant_settings.auto_replies_enabled` e tabela `conversation_flows`. Verificar: teste de defaults, `alembic upgrade head` e `downgrade -1`.
- [x] 1.3 Habilitação do escritório pelo gestor (API e tela de configurações), auditada; operador recebe 403. Verificar: testes de papel, CSRF e auditoria.

## 2. Catálogo e saudação

- [x] 2.1 `modules/intake_flow/catalog.py`: intenções, rótulo, tratamento (`guiado`/`contador`), campos, origem e textos fixos pt-BR, com versão. Verificar: teste que garante todas as intenções da IA cobertas, ausência de valores fiscais nos textos e versão presente.
- [x] 2.2 Detector de saudação puro (normalização sem acento/pontuação, lista fechada). Verificar: testes unitários com saudações, pedidos com saudação ("Bom dia, preciso de uma nota…") e ruídos.
- [x] 2.3 Parser de respostas interativas em `modules/whatsapp/parser.py` e gravação do tipo `interactive`. Verificar: fixtures da Meta de lista e botão; reenvio idempotente.

## 3. Envio automático restrito

- [x] 3.1 `send_automatic()` em `modules/delivery` com tipos `menu`, `coleta` e `confirmacao_registro`, texto resolvido no catálogo, sem texto livre, sem documento. Verificar: testes de recusa para tipo desconhecido, janela fechada, contato não autorizado e chave desligada.
- [x] 3.2 Limites: 1 menu por conversa a cada 6 h, 10 automáticas por conversa por hora, disjuntor com `needs_human` e `auto_message_refused`. Verificar: testes com relógio controlado.
- [x] 3.3 Auditoria `auto_message_sent` (tipo e versão do catálogo, sem texto) e mensagem `out` na conversa; linha do tempo mostra autor `system`. Verificar: teste de auditoria e de detalhe da solicitação.
- [x] 3.4 Ampliar a guarda estática: só `modules/delivery` importa o cliente de envio; `send_automatic` não recebe texto; nenhum tipo carrega documento. Verificar: `test_delivery_guard.py` ampliado, falhando se alguém importar o cliente fora do módulo.

## 4. Fluxo guiado

- [x] 4.1 Máquina do fluxo (`conversation_flows`): iniciar, avançar, cancelar, expirar em 30 min sem enviar mensagem, um ativo por conversa. Verificar: testes de transição e expiração.
- [x] 4.2 Escolha da opção por número ou resposta interativa, com lembrete único para resposta fora do menu. Verificar: testes de número válido, inválido e texto livre.
- [x] 4.3 Coleta de emissão: valor (parser de R$), serviço por número entre os perfis do cliente, tomador opcional com validação de documento, competência padrão. Verificar: testes por campo, incluindo serviço fora da lista.
- [x] 4.4 Reperguntas (máx. 2 por campo) e saída para `needs_human` sem novas mensagens. Verificar: teste de tentativas esgotadas.
- [x] 4.5 Entrega ao fluxo atual: criar `service_request` com intenção e perfil escolhidos, rascunho e DPS pelo caminho existente, `awaiting_review`. Verificar: teste ponta a ponta com fakes, sem uso da IA para intenção nem perfil.
- [x] 4.6 Opções do tipo `contador`: confirmação fixa e `needs_human` com a intenção escolhida. Verificar: teste para cada uma das 6 opções.
- [x] 4.7 Roteamento por fluxo ativo em `modules/requests/intake.py` (sem agrupamento por 20 s). Verificar: teste de resposta durante o fluxo sem solicitação extra.

## 5. Verificação das regras e fechamento

- [x] 5.1 Teste de regressão: com as chaves desligadas, nenhuma chamada ao cliente falso em nenhum fluxo; número desconhecido, sem permissão e inativo nunca recebem resposta, mesmo ligadas. Verificar: testes passam.
- [x] 5.2 Roteiro de demonstração em `tests/integration/test_demo_flow.py`: "oi" → menu → "1" → perguntas → `awaiting_review` → aprovação → DANFSe → envio pelo gestor. Verificar: teste passa e o DANFSe só sai com `approve_send`.
- [ ] 5.3 Teste manual com a Meta real em `tests/manual/` (checklist em `docs/checklist-teste-menu-automatico.md`) (flag explícita), no número de teste. Verificar: resultado registrado no README.
- [x] 5.4 Atualizar CLAUDE.md (seções 2, 8.4, 9.1, 10, F1, endpoints), README e rodar `scripts/check.sh`. Verificar: ruff, mypy e pytest verdes.

## Workflow follow-up

- Aprovar o texto do catálogo (pt-BR) antes de ligar a chave no ambiente real.
- Arquivar com `/opsx:archive` ao concluir.
