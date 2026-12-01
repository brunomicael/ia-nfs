# Proposal

## Why

Hoje o cliente precisa saber o que escrever, e o gestor precisa ler cada mensagem, descobrir a intenção e, quando falta dado, escrever e enviar a pergunta. Isso consome o tempo do gestor com trabalho repetitivo. Esta mudança faz o sistema **responder sozinho a uma saudação com um menu fixo de opções** e **coletar do cliente os dados de cada opção por perguntas fixas**, de modo que o gestor só **revise o trabalho já preparado** (DPS, prévia, documento final) antes de aprovar e enviar.

Base: opção 2 da discussão anterior (menu automático em resposta a um "oi"). Ela **exige uma exceção à regra 1 do CLAUDE.md** ("nada é enviado ao cliente automaticamente"), delimitada abaixo.

## What Changes

Referência: CLAUDE.md seção 2 (regra 1), seção 8 (IA), seção 9.1 (WhatsApp), F1–F3 e F9; sem relação com as fases de `pos-mvp-escopo-ampliado`, mas o catálogo cresce quando elas chegarem.

- **Menu automático:** quando um contato autorizado de cliente ativo envia **só uma saudação** (ex.: "oi", "bom dia", "menu"), o sistema responde com um menu numerado de opções, em texto fixo versionado (nunca gerado pela IA).
- **Coleta guiada:** ao escolher uma opção (número ou resposta interativa), o sistema envia uma pergunta fixa pedindo os dados daquela intenção, valida a resposta por regras determinísticas e repete a pergunta no máximo 2 vezes por campo.
- **Entrega ao gestor:** com os dados completos, cria a solicitação com a **intenção escolhida pelo cliente** (não inferida) e segue o fluxo atual: `awaiting_review` → revisão → aprovação → emissão → envio pelo gestor.
- **Opções ainda sem automação** (guia, parcelamento, declaração, segunda via, situação do pedido): aparecem no menu marcadas "(com o contador)". Ao escolhê-las, o sistema envia uma confirmação fixa e a solicitação vai ao gestor como `needs_human`, sem coleta.
- **Exceção delimitada à regra 1:** apenas 3 tipos de mensagem automática (`menu`, `coleta`, `confirmacao_registro`), com texto vindo de um catálogo fechado, sem valor fiscal, sem documento, só dentro da janela de 24 h, só para contato autorizado de cliente ativo, com limites de frequência e chave geral desligada por padrão.
- **Mensagens com conteúdo continuam como hoje:** "Bom dia, preciso de uma nota de R$ 1.500,00 de pintura" **não** dispara o menu e vai direto à IA.
- **Tudo que é entregável continua dependendo do gestor:** NFS-e, DANFSe, guia, declaração e qualquer documento só saem por `send_to_client` com `approve_send`.
- **BREAKING (regra):** CLAUDE.md regra 1, seção 9.1, o critério F1 "nenhuma resposta ao remetente" e as specs `inbound-processing` e `client-delivery` mudam.

## Capabilities

### New Capabilities
- `client-greeting-menu`: detecção de saudação, menu fixo, catálogo de opções, limites de frequência, chave geral e habilitação por escritório, auditoria.
- `guided-intake`: fluxo de coleta por intenção, dados exigidos e sua origem, validação determinística, expiração, reperguntas e entrega à fila do gestor.

### Modified Capabilities
- `client-delivery`: passa a admitir o envio automático restrito (`send_automatic`) ao lado de `send_to_client`, mantendo a guarda para todo o resto.
- `inbound-processing`: a regra "nenhuma resposta ao remetente" ganha a exceção do menu; roteamento por fluxo ativo.
- `whatsapp-webhook`: leitura de respostas interativas (lista e botão).
- `ai-extraction`: a intenção pode vir da escolha do cliente; a IA só extrai campos.

## Impact

- **Código:** `modules/whatsapp/parser.py` (interativas), `modules/requests/intake.py` (saudação e fluxo), novo `modules/intake_flow/` (catálogo, máquina do fluxo, validadores), `modules/delivery/service.py` (`send_automatic`), `core/config.py` e `tenant_settings` (chaves), painel (configuração e visão do fluxo), `apps/worker/jobs.py`.
- **Banco:** tabela `conversation_flows`; colunas em `tenant_settings`; migração a partir da `0008`.
- **Documentação:** CLAUDE.md (regra 1, seções 8.4, 9.1, 10, F1), README.
- **Testes:** guarda de envio ampliada, suíte de saudações e de escolhas, fluxo ponta a ponta com fake.

## Fora do escopo desta mudança

- Qualquer mensagem automática com dado fiscal, valor, documento, status ou conteúdo gerado por IA.
- Resposta automática a número desconhecido ou contato sem permissão (continuam sem resposta).
- Implementar guia, parcelamento, declaração, segunda via e consulta de situação (só o encaminhamento ao contador).
- Menu por template da Meta ou envio fora da janela de 24 h.
- Conversa livre com a IA, áudio e imagem.
