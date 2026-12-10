# CLAUDE.md — MVP Agente Contábil WhatsApp

> Instruções para o Claude Code implementar o MVP. Leia este arquivo inteiro antes de escrever código.
> Fonte: documento "Arquitetura completa — Agente de Automação Contábil com IA" (seção 14 define o escopo do MVP).

---

## 1. O que estamos construindo

Uma aplicação que **recebe solicitações de clientes de um escritório contábil pelo WhatsApp**, identifica o cliente, interpreta o pedido com IA, **prepara** o trabalho fiscal (no MVP: NFS-e) e coloca tudo numa **fila de revisão do gestor da contabilidade**.

O gestor revisa, corrige, aprova e só então algo é emitido e/ou enviado ao cliente.

**A IA interpreta. O software executa com regras explícitas. O gestor decide.**

---

## 2. Regras invioláveis (leia antes de qualquer outra coisa)

Estas regras valem para todo o código. Se uma tarefa parecer exigir quebrá-las, pare e pergunte.

1. **Nada é enviado ao cliente sem aprovação do gestor, salvo a exceção delimitada do menu automático.** Nenhuma mensagem, PDF, XML, valor, status ou confirmação de trabalho fiscal sai para o número do cliente sem uma ação explícita do gestor no painel (`POST /requests/{id}/send`). Isso inclui "recebemos seu pedido" e perguntas de esclarecimento escritas pelo gestor.
   - **Exceção (mudança `menu-saudacao-automatica`, desligada por padrão):** com `AUTO_REPLIES_ENABLED` e a habilitação do escritório ligadas, o sistema pode enviar **somente** 3 tipos de mensagem automática, de texto fixo e versionado em catálogo (nunca gerado pela IA, sem valor, documento nem dado fiscal): `menu` (resposta a uma saudação), `coleta` (pergunta fixa de um fluxo guiado) e `confirmacao_registro`. Só para contato autorizado de cliente ativo, dentro da janela de 24 h, com limite de 1 menu por conversa a cada 6 h e 10 mensagens automáticas por conversa por hora. Número desconhecido, contato sem permissão e cliente inativo **nunca** recebem resposta.
   - Implementar como **guarda técnica**, não só convenção: o único módulo que chama a API de envio do WhatsApp para um cliente é `modules/delivery`: `send_to_client()` (exige `approval_id` válido e não usado) para tudo que é entregável e `send_automatic()` apenas para os 3 tipos acima (texto resolvido no catálogo; não aceita texto livre nem documento). Teste automatizado deve garantir isso.
   - Mensagens automáticas só podem ir para o **número do gestor** (notificações internas), se configurado.
2. **Nenhuma NFS-e é emitida sem aprovação do gestor.** O sistema prepara e valida a DPS; a transmissão à API Nacional só ocorre após `approve`.
3. **MVP emite apenas em Produção Restrita** (homologação da NFS-e Nacional). A URL de produção não deve existir no código do MVP; o ambiente vem de variável e o valor `producao` deve ser rejeitado na inicialização.
4. **A IA nunca escolhe código de serviço, NBS, alíquota ou retenção.** Esses dados vêm exclusivamente do `invoice_profile` cadastrado. Se a IA não conseguir mapear o pedido para um perfil existente com confiança, a solicitação vai ao gestor como `needs_human`.
5. **A IA não acessa** banco de produção, certificados, senhas ou arquivos diretamente. Ela só chama as ferramentas listadas na seção 8.
6. **Toda ação é auditada** (`audit_logs`): quem, o quê, quando, payload resumido, resultado.
7. **Segredos nunca em código, log ou prompt.** Certificado A1 e senhas ficam fora do banco (ver seção 11).
8. **A prévia de CBS/IBS é só informativa no MVP.** O resultado da Calculadora RTC – Simples Nacional aparece para o gestor na revisão, mas **nunca altera** valores, alíquotas ou grupos da DPS. Falha da calculadora não bloqueia a solicitação: mostra "prévia indisponível" e segue o fluxo.
9. **A IA não calcula tributo.** Nenhum número de CBS/IBS vem do LLM; só da calculadora oficial.

---

## 3. Escopo do MVP

### Cenário de validação
- 1 escritório contábil de teste (tenant único, mas modelo de dados já com `tenant_id`).
  - Existe exatamente um escritório, criado por `python -m scripts.bootstrap_office` a partir das variáveis `OFFICE_*` (idempotente; recusa um segundo escritório).
  - Código com usuário logado usa `user.tenant_id`; código **sem usuário** (webhook, worker, IA) obtém o escritório por `core.tenancy.get_office(session)`, que falha se houver 0 ou mais de 1.
  - Não criar telas, rotas ou lógica de gestão de escritórios.
- Até 5 clientes cadastrados.
- 1 ou mais modelos de nota (`invoice_profiles`) por cliente.
- 1 número integrado ao WhatsApp Business Cloud API.
- 1 fluxo fiscal executado de ponta a ponta: **emissão de NFS-e**.

### Dentro do escopo
| # | Funcionalidade | Estado |
|---|---|---|
| F1 | Recebimento de mensagens via webhook do WhatsApp | ✅ etapa 3 |
| F2 | Identificação automática do cliente pelo telefone | ✅ etapa 3 |
| F3 | Interpretação da solicitação com IA (intenção + campos) | ✅ etapa 4 (precisão do modelo real ainda a medir com `tests/manual/eval_intents.py`) |
| F4 | Cadastro de clientes e modelos fiscais (painel) | ✅ etapa 2 |
| F5 | Preparação e validação da DPS (XML + XSD) | ✅ etapa 6 (DPS 1.01 não assinada, validada offline contra os XSDs oficiais) |
| F6 | Fila de revisão do gestor (painel) — editar, aprovar, rejeitar | ✅ etapas 5 e 6 (fila, detalhe, editar rascunho com versões, aprovar/rejeitar/cancelar) |
| F7 | Emissão da NFS-e em Produção Restrita após aprovação | ✅ etapa 7 (formato JSON da API e suposições fiscais ainda a confirmar com `tests/manual/emit_restrita.py`) |
| F8 | Geração do DANFSe (PDF) via gerador oficial | ✅ etapa 8 (gerador oficial tag 1.0.0; testado com NFS-e escrita à mão, falta uma NFS-e real de Produção Restrita) |
| F9 | Envio ao cliente pelo WhatsApp **somente** por ação do gestor | ✅ etapa 9 (testado com cliente falso e respx; formatos de mídia/template e o texto do template ainda a confirmar com `tests/manual/send_whatsapp.py`) |
| F10 | Auditoria e histórico por solicitação | 🟡 parcial (cadastros, login, recebimento, IA, toda transição de estado e aprovações auditados, com linha do tempo no detalhe; emissão e DANFSe nas etapas 7 e 8; envio na etapa 9: `delivery_sent`/`delivery_failed`/`delivery_refused`) |
| F11 | Prévia informativa de CBS/IBS via Calculadora RTC – Simples Nacional (código aberto da Receita) | ✅ etapa 6b (calculadora 1.0.2; alíquotas efetivas cadastradas pelo gestor; dados reais dos clientes pendentes — ponto 6 da seção 18) |

### Fora do escopo (não implementar)
- Declaração de faturamento automática (e-CAC / PGDAS-D).
- Recálculo de guias e parcelamentos.
- Múltiplos tenants em operação, billing, onboarding de escritórios.
- Emissão autônoma sem aprovação.
- Ambiente de produção da NFS-e.
- Calculadora RTC – Regime Regular (só interface preparada; ver seção 9.3).
- Uso do resultado da RTC para preencher grupos de IBS/CBS na DPS (fase seguinte).

> **Plano pós-MVP (só planejado, nada implementado):** a mudança ativa `openspec/changes/pos-mvp-escopo-ampliado` descreve, em 5 fases com flags desligadas por padrão, a RTC Regime Regular, IBS/CBS na DPS, produção da NFS-e, PGDAS-D e guias/parcelamentos. **Múltiplos tenants, billing e onboarding foram retirados desse plano** e seguem fora do escopo. Os itens acima continuam proibidos até que cada fase seja aprovada e implementada, o que exige antes reescrever as regras 3, 8 e 9 da seção 2.

**Pedidos fora do escopo** (ex.: "preciso da declaração de faturamento", "atualiza meu DAS") devem ser **reconhecidos e registrados** como solicitação com a intenção correta e status `needs_human`, aparecendo na fila do gestor para tratamento manual. Nada é executado.

---

## 4. Stack

| Camada | Tecnologia |
|---|---|
| Linguagem | Python 3.12 (gerenciado com `uv`; driver PostgreSQL `psycopg` v3) |
| API | FastAPI + Uvicorn |
| ORM / migrações | SQLAlchemy 2 + Alembic |
| Banco | PostgreSQL 16 |
| Fila / sessões / dedup | Redis com **RQ** (decidido; sessão é cookie assinado, não Redis) |
| IA | Interface `LLMProvider` com implementação **Anthropic Claude API (padrão)**, usando a **chave de API do próprio escritório** (modelo BYOK — ver 8.6). OpenAI e Ollama ficam como implementações alternativas. SDK: `anthropic` (Python) |
| Validação | Pydantic v2 |
| XML | `lxml` (montagem + validação XSD) + `signxml` (assinatura XMLDSig) |
| HTTP | `httpx` (mTLS com certificado A1 para a API NFS-e) |
| Painel do gestor | Server-side simples: FastAPI + Jinja2 + HTMX (sem SPA no MVP) |
| Armazenamento | Sistema de arquivos local com interface `DocumentStorage` (S3 depois) |
| Serviços oficiais (Receita, licença MIT) | Gerador DANFSe (Go, container `danfse`) e Calculadora RTC – Simples Nacional (Java + Spring Boot + SQLite, container `rtc-simples`) |
| Orquestração local | Docker Compose |
| Testes | pytest, pytest-asyncio, respx (mock HTTP), testcontainers ou Postgres do compose |
| Lint / tipos | ruff, mypy |

> O painel em Next.js previsto na arquitetura completa fica para depois do MVP. Para validar o fluxo, Jinja2 + HTMX é suficiente e mais rápido.

---

## 5. Arquitetura do MVP

```
Cliente (WhatsApp)
      │  mensagem
      ▼
Meta Cloud API ──► POST /webhooks/whatsapp ──► valida assinatura, dedup (Redis)
                                                   │
                                                   ▼
                                       grava message + enfileira job
                                                   │
                                                   ▼
                                  WORKER: pipeline da solicitação
                                   1. identificar cliente (telefone)
                                   2. carregar contexto (cliente, perfis, histórico)
                                   3. LLM → JSON estruturado (intenção + campos)
                                   4. validar regras de negócio
                                   5. se NFS-e: montar DPS + validar XSD
                                   5b. prévia CBS/IBS → Calculadora RTC Simples
                                       (informativa; falha não bloqueia)
                                   6. status = awaiting_review
                                   7. notificar gestor (opcional)
                                                   │
                                                   ▼
                            PAINEL DO GESTOR (fila de revisão)
                     revisar / editar campos / aprovar / rejeitar
                                                   │ aprovar
                                                   ▼
                    WORKER: assinar DPS → API NFS-e (Produção Restrita)
                          → salvar XML da NFS-e → DANFSe (PDF)
                          → status = ready_to_send
                                                   │
                                                   ▼
                     Gestor revisa PDF e clica "Enviar ao cliente"
                                                   │
                                                   ▼
                        send_to_client() → WhatsApp → status = sent
```

Containers do `docker-compose.yml`: `api`, `worker`, `postgres`, `redis`, `danfse`, `rtc-simples` (**todos existem**; `danfse` e `rtc-simples` só na rede interna).

Estado do pipeline do worker: os passos 1 a 4 estão implementados (identificação do cliente, contexto, LLM com saída estruturada e regras de negócio); o 5 (montar DPS e validar XSD) está implementado na etapa 6, o 5b é a etapa 6b, o 6 (`awaiting_review`) acontece já na análise, com o rascunho e a DPS prontos, e o 7 é opcional.

---

## 6. Estrutura do repositório

A raiz do repositório é `ia-nfs/`. Marcas: ✅ existe; ⏳ planejado (etapa indicada).

```
ia-nfs/
├── CLAUDE.md                ✅
├── README.md                ✅ setup, bootstrap, seed, webhook
├── Dockerfile               ✅
├── docker-compose.yml       ✅ api, worker, postgres, redis, danfse, rtc-simples
├── docker/rtc-simples/      ✅ Dockerfile da Calculadora RTC (nosso; código oficial intocado)
├── pyproject.toml / uv.lock ✅
├── alembic.ini              ✅
├── .env.example             ✅
├── config/pricing.yaml      ✅ preços da IA por modelo e vigência (sem preços preenchidos)
├── .github/workflows/ci.yml ✅ lint, tipos, testes e gate do golden set (execução no GitHub confirmada verde pelo responsável em 2026-12-10)
├── openspec/                ✅ specs vigentes (`specs/`), mudanças ativas e arquivadas (`changes/`)
├── .claude/                 ✅ skills/comandos do OpenSpec
├── apps/
│   ├── api/                 ✅ main.py, routers/ (health, session, clients, whatsapp, settings_ai, requests), deps/ai.py
│   ├── worker/              ✅ main.py (RQ com scheduler), jobs.py (process_inbound_message, analyze_request)
│   └── panel/               ✅ auth.py, clients.py, settings_ai.py, queue.py, forms.py, common.py, templates/, static/ (htmx local)
├── core/
│   ├── config.py            ✅ Settings
│   ├── tenancy.py           ✅ get_office (escritório único)
│   ├── security/            ✅ passwords, csrf, deps (auth/papéis), credentials (CredentialStore); guarda de envio em `modules/delivery`
│   ├── audit/               ✅ record()
│   ├── ai/                  ✅ provider (LLMProvider/AnthropicProvider/Fake), schemas (Extraction), prompts (+ registro `PROMPTS`), calls (escalonamento + llm_calls), tools (ToolRouter), keys, stt (interface); LLMOps: pricing, faults (injeção de falhas), breaker (circuit breaker), canary (roteamento)
│   └── workflow/            ✅ states (ciclo de vida), machine (`transition()` auditada e serializada)
├── modules/
│   ├── whatsapp/            ✅ signature, parser, ingestion, queue, dedup, client (WhatsAppClient/Fake), http_client (envio; só `modules/delivery` o usa, garantido por teste)
│   ├── clients/             ✅ validation, phone, schemas, service
│   ├── requests/            ✅ intake (identificação, criação e agrupamento), analysis (pipeline da IA), amounts, documents, profiles, decision
│   ├── ai_settings/         ✅ service (chave/modelos/limites/alertas), usage (consumo mensal), costs (custo por solicitação/tarefa/tenant e por versão), rollout (canary: resolver/iniciar/peso), rollback (reversão automática)
│   ├── review/              ✅ service (fila, detalhe, linha do tempo, aprovar/rejeitar/cancelar, snapshot de aprovação)
│   ├── nfse/                ✅ etapa 6: dps_input, checks, fiscal_mapping, dps_builder, numbering, xsd_validator, messages, drafts; etapa 7: certificates, signer, client/http_client (mTLS), response_handler, emission
│   ├── danfse/              ✅ etapa 8: client (DanfseClient/Fake), http_client, generation (issued → ready_to_send)
│   ├── rtc/                 ✅ etapa 6b: calculator (RtcCalculator/Null/RegimeRegular/Fake), http_client (SimplesNacionalRtcClient), input_builder (puro), preview
│   ├── sn_rates/            ✅ etapa 6b: alíquotas efetivas do Simples por cliente e competência (schemas, service)
│   ├── delivery/            ✅ etapa 9: send_to_client() — único ponto de envio ao cliente (guarda, janela de 24 h, template); `automatic.py`: send_automatic() — exceção da regra 1, só menu/coleta/confirmação (catálogo fechado, texto simples)
│   ├── intake_flow/         ✅ menu automático e coleta guiada: catalog (textos fixos versionados), greeting, validators, service (fluxo), settings (chaves)
│   ├── documents/           ✅ etapa 7: DocumentStorage (arquivos + SHA-256), save_document
│   ├── procuration/         ✅ procuração e-CAC por cliente (schemas, service); só informativa
│   └── readiness/           ✅ checklist de prontidão por fase (checklist puro, service, sources); só informativo
├── database/
│   ├── base.py, session.py  ✅
│   ├── models/tables.py     ✅ 23 tabelas
│   └── migrations/versions/ ✅ 0001–0008
├── resources/nfse/xsd/      ✅ XSDs oficiais 1.01 fixados (README com origem/hash, MANIFEST.sha256)
├── government/              ✅ submodules da Receita: calculadora-rtc-gerador-danfse (1.0.0), calculadora-rtc-simples-nacional (1.0.2), calculadora-rtc-regime-regular (1.7.3, só flyway/)
├── scripts/                 ✅ bootstrap_office.py, seed.py, check.sh, register_certificate.py, build_rtc_simples.sh, relatorio_custo.py, avaliar_golden.py, canary.py
└── tests/
    ├── unit/                ✅
    ├── integration/         ✅
    ├── fixtures/whatsapp/   ✅ payloads da Cloud API
    ├── fixtures/messages/   ✅ suíte F3 (33 mensagens com resultado esperado)
    ├── golden/              ✅ golden.json (resposta esperada por campo) e gate.json (limites do gate)
    ├── fixtures/nfse/       ✅ DPS de referência (escrita à mão) usada como arquivo dourado
    └── manual/              ✅ eval_intents.py (avaliação do modelo real); ⏳ testes em Produção Restrita
```

---

## 7. Modelo de dados (MVP)

Todas as tabelas têm `id` (UUID), `tenant_id`, `created_at`, `updated_at` (UTC).

| Tabela | Campos principais |
|---|---|
| `tenants` | nome, cnpj |
| `tenant_settings` | llm_provider (`anthropic` padrão), llm_api_key_ref (referência no `CredentialStore`), llm_key_last4, llm_model_primary, llm_model_fallback, llm_fallback_enabled, llm_monthly_token_cap, llm_confidence_threshold, auto_replies_enabled (opt-in do menu automático; padrão falso) |
| `conversation_flows` | conversation_id, client_id, intencao (vazia enquanto o menu está aberto), etapa, coletado (json), tentativas, lembrete_enviado, expira_em (30 min), situacao (`ativo`/`concluido`/`expirado`/`cancelado`); no máximo 1 ativo por conversa |
| `llm_calls` | request_id, provider, modelo, input_tokens, output_tokens, latencia_ms, status, erro, prompt_version, model_id (nulos nas linhas anteriores à 0009), rollout_arm (`stable`/`candidate`, 0010) |
| `users` | nome, email, hash_senha, papel (`gestor`, `operador`) |
| `clients` | cnpj, razao_social, nome_contato, regime_tributario, municipio_ibge, uf, inscricao_municipal, anexo_simples, opcao_ibs_cbs (`no_das` / `regime_regular` / `nao_informado`), situacao |
| `client_contacts` | client_id, telefone_e164, nome, autorizado_a_solicitar (bool) |
| `invoice_profiles` | client_id, nome, palavras_chave[], cod_servico_nacional, cod_tributacao_municipal, nbs, descricao_padrao, aliquota_iss, retencao_iss, tomador_padrao (json, opcional), ativo, c_ativ_sn, c_class_trib (só para a prévia CBS/IBS) |
| `sn_aliquotas_efetivas` | client_id, competencia (dia 1 do mês; única por cliente), fator_r, impedimento_sublimite, anexos (json no formato da calculadora: `{"III": {"pCBSSN", "pIBSSN", "semRedistribuicaoISS"}}`) — cadastradas pelo gestor, nunca estimadas |
| `client_credentials` | client_id, tipo (`a1`), referencia_segredo (caminho/ID no cofre), validade, ativo |
| `client_procurations` | client_id (única por cliente), servicos[], validade, situacao (`pendente`/`ativa`/`revogada`/`expirada`), verificada_em, forma_verificacao (`manual`/`consulta_oficial`), observacao — procuração e-CAC outorgada ao escritório; sem segredo; só informativa (prontidão) |
| `official_source_checks` | assunto, url, versao, data_publicacao, verificado_em (vazio = a confirmar), verificado_por, observacao — fontes oficiais conferidas por um gestor (valem 180 dias) |
| `ai_rollouts` | tenant_id (única), stable_prompt_version, stable_model, candidate_prompt_version, candidate_model, weight_bp (0–10000; 500 = 5%), max_error_rate, min_sample, estado (`ativo`/`revertido`), iniciado_em, revertido_em, motivo_reversao — canary de prompt/modelo da IA |
| `conversations` | client_id (nullable), telefone, ultima_mensagem_em |
| `messages` | conversation_id, wa_message_id (unique), direcao (`in`/`out`), tipo, conteudo, payload_bruto, delivery_status (`sent`/`delivered`/`read`/`failed`, só mensagens de saída), delivery_status_at |
| `service_requests` | client_id, message_ids[], intent, extracted (json), confidence, status, missing_fields[], review_notes |
| `nfse_drafts` | request_id, profile_id, valor, descricao, tomador (json), competencia, dps_xml, validation_errors[], versao, dps_serie, dps_numero (alocados uma vez por pedido) |
| `dps_sequences` | client_id, serie, ultimo_numero (único por cliente e série; alocação com trava) |
| `tax_calculations` | request_id, draft_versao, calculadora (`rtc-simples`), versao_app, versao_base, data_referencia, request_payload, response_payload, status (`ok` / `erro` / `indisponivel`), alertas[] |
| `documents` | request_id, tipo (`dps_xml`, `nfse_xml`, `danfse_pdf`), caminho, sha256, chave_acesso, origem |
| `approvals` | request_id, user_id, acao (`approve_emission`, `approve_send`, `reject`), payload_snapshot, usado (bool) |
| `audit_logs` | actor (`system`/`llm`/user_id), acao, entidade, entidade_id, detalhes (json), resultado |

Regras:
- `messages.wa_message_id` único → idempotência do webhook.
- `approvals.payload_snapshot` guarda exatamente o que foi aprovado (valor, perfil, tomador, hash do XML). Se o rascunho mudar depois da aprovação, a aprovação perde validade.
- Telefone sempre em E.164 (`+5531999999999`). Normalizar na entrada. Mensagens do WhatsApp chegam sem o 9º dígito em alguns celulares: a busca de contato aceita as duas formas (`phone_variants`); o número exato vence.
- Restrições já aplicadas: CNPJ único por escritório (`clients`), telefone único por escritório (`client_contacts`), domínios fechados por `CHECK` (papel, opção IBS/CBS, ação de aprovação, tipo de documento, status de cálculo, direção e estado de entrega).
- `tenant_id` existe em todas as tabelas, mas o MVP opera com um único escritório (ver seção 3).
- `invoice_profiles.aliquota_iss` é percentual (0–5, `Decimal`); valores monetários são `Numeric(14,2)`.
- Clientes e perfis são **desativados** (`situacao = inativo` / `ativo = false`), nunca apagados; contatos podem ser removidos.
- Valores de `service_requests.intent` criados pelo recebimento (etapa 3), fora da lista da IA: `unknown_sender`. `status` já usados: `received`, `needs_human`.

---

## 8. Camada de IA

### 8.1. Intenções
```python
INTENTS = [
    "emitir_nota_fiscal",  # executado no MVP (até a fila de revisão)
    "declaracao_faturamento",  # só registrar → needs_human
    "recalcular_guia",  # só registrar → needs_human
    "atualizar_parcelamento",  # só registrar → needs_human
    "consultar_documento",  # só registrar → needs_human
    "consultar_solicitacao",  # só registrar → needs_human
    "atendimento_humano",
    "fora_de_contexto",
]
```

> A lista acima é a da IA (etapa 4, ainda não implementada). O recebimento (etapa 3) já grava a intenção `unknown_sender` para remetente desconhecido; nos demais casos `intent` fica vazio até a análise.

### 8.2. Saída obrigatória do LLM (validada por Pydantic)
```json
{
  "intent": "emitir_nota_fiscal",
  "service_profile_hint": "pintura",
  "amount": 1500.00,
  "description_extra": null,
  "tomador": {"documento": null, "nome": null},
  "competence": null,
  "missing_fields": ["tomador.documento"],
  "confidence": 0.93,
  "summary_for_manager": "Cliente pede NFS-e de R$ 1.500,00 por serviço de pintura. Tomador não informado."
}
```
- Usar **structured outputs da Claude API**: parâmetro `output_config.format` com `type: "json_schema"` gerado a partir do modelo Pydantic (ou os helpers do SDK `anthropic`). A resposta válida vem em `response.content[0].text`. Usar modelos Pydantic aninhados em vez de `dict` livre. Mesmo assim, validar de novo com Pydantic no backend; se não validar, 1 nova tentativa; depois disso → `needs_human`.
- `amount` é extraído pelo LLM **e** reconferido por parser determinístico (regex de valores em R$). Divergência → `needs_human` com alerta.
- `service_profile_hint` é casado com `invoice_profiles` por código (palavras-chave + similaridade). O LLM recebe a lista de perfis do cliente e deve escolher **um ID existente ou nenhum**.
- `confidence < 0.80` → `needs_human`.

### 8.3. Ferramentas que a IA pode chamar
```python
TOOLS = [
    "get_client_profile",
    "get_invoice_profiles",
    "prepare_nfse_draft",  # cria/atualiza rascunho, nunca transmite
    "get_request_status",
    "flag_for_manager",  # encaminha com motivo
]
```
Não existem ferramentas de emissão ou envio disponíveis para a IA. Essas ações só são acionadas pelo painel.

### 8.4. Contexto
- Memória do cliente: cadastro + perfis (PostgreSQL).
- Memória da conversa: últimas N mensagens do telefone (padrão 10) + solicitações abertas.
- Mensagens em sequência curta (ex.: 3 mensagens em 60 s) são agrupadas numa única solicitação (janela configurável em Redis). Com um fluxo guiado ativo na conversa, a mensagem é resposta ao fluxo e não entra nesse agrupamento (ver 9.1).
- Não depender do histórico do modelo para nada fiscal.

### 8.5. Mensagens não textuais
- Áudio: a Claude API não transcreve áudio. Usar uma interface separada `SpeechToText` (implementação local com `faster-whisper`, modelo pequeno) e tratar a transcrição como texto; guardar mídia original. Se o STT estiver desligado → `needs_human`.
- Imagem/documento: armazenar e anexar à solicitação; não interpretar no MVP → `needs_human`. (O Claude lê imagens e PDFs; fica para a fase seguinte.)

### 8.6. Modelo: Claude API com a chave do escritório (BYOK)
Recomendação do sistema: cada escritório (tenant) usa **a sua própria chave da Claude API** (console da Anthropic). O custo de IA fica na conta do escritório, e a plataforma não revende tokens.

**Modelos**
| Uso | Modelo padrão | Observação |
|---|---|---|
| Classificação de intenção + extração de campos | `claude-haiku-5-5` | Rápido e barato; suficiente para o volume do MVP |
| Reprocessamento quando a 1ª tentativa falha na validação ou fica abaixo do limiar de confiança | `claude-sonnet-5-5` | Escalonamento automático, 1 vez por solicitação; desligável por tenant |
- Modelos configuráveis por tenant (`tenant_settings.llm_model_primary` / `llm_model_fallback`). Nunca fixar o nome do modelo no código.
- **Não enviar `temperature`, `top_p` nem `top_k`**: nos modelos 5.5 (`claude-haiku-5-5`, `claude-sonnet-5-5`) valores diferentes do padrão retornam 400. Controlar o gasto com `output_config.effort` (`low` no primário). `max_tokens` com folga (4096): os tokens de raciocínio contam no limite. Sem `tool_choice` forçado nem *prefill* (400 nesses modelos). Prompt de sistema e lista de perfis do cliente com *prompt caching* quando o volume justificar.

**Configuração da chave no painel** (só papel `gestor`)
- Tela "Configurações → Inteligência artificial": gestor cola a chave, o sistema faz uma chamada de teste mínima e mostra "chave válida" ou o erro. Depois de salva, a chave **nunca é exibida de novo** (só os 4 últimos caracteres).
- A chave vai para o `CredentialStore` (mesmo tratamento do certificado A1: fora do PostgreSQL, criptografada); o banco guarda só a referência. A interface nasce na etapa 4 (arquivo criptografado com `CREDENTIAL_MASTER_KEY`) e é reaproveitada na etapa 7.
- A chave pode ser testada sem gastar tokens (`models.retrieve` do modelo primário).
- Sem chave configurada ou chave inválida → o pipeline não chama IA; todas as solicitações vão para a fila como `needs_human` com o aviso "IA não configurada". O sistema continua funcionando.
- Erros da API (limite de taxa, saldo insuficiente, indisponibilidade): retentativa com backoff para 429/5xx; persistindo → `needs_human` + alerta no painel para o gestor.

**Custo e transparência**
- Registrar em `llm_calls` por chamada: tenant, request_id, modelo, tokens de entrada/saída (campo `usage` da resposta), latência, status. Painel mostra consumo do mês por modelo.
- Limite mensal opcional de tokens por tenant (`tenant_settings.llm_monthly_token_cap`); ao atingir → `needs_human` + alerta.

**Controles de LLMOps** (detalhes na seção 14, "LLMOps")
- Custo por tarefa (`config/pricing.yaml`, `llm_calls.prompt_version`/`model_id`), circuit breaker (aberto → `needs_human`, sem chamar a IA), canary de prompt/modelo por hash do `request_id` com rollback automático e golden set com gate no CI. Nenhum deles muda o que a IA pode fazer: as regras 4, 5 e 9 valem igual nas duas versões do canary e a aprovação do gestor continua obrigatória.

**Dados enviados ao modelo (LGPD)**
- Enviar só o necessário: texto da mensagem, nome fantasia do cliente, lista de perfis (nome + palavras-chave). Não enviar CNPJ/CPF completos de tomadores, certificados, senhas nem histórico fiscal.
- Registrar no termo de uso do escritório que o processamento de IA ocorre na conta Anthropic do próprio escritório.

---

## 9. Integrações externas

### 9.1. WhatsApp Business Cloud API
- Webhook `GET` (verificação com `hub.verify_token`) e `POST` (eventos).
- Validar `X-Hub-Signature-256` com o App Secret. Requisição inválida → 401, sem processar.
- Responder 200 rápido; processamento no worker. **Implementado:** a requisição valida a assinatura sobre o corpo bruto (segredo vazio → 401), grava `conversation` e `message` (idempotente: `wa_message_id` único; Redis só como atalho) e enfileira `process_inbound_message`; falha ao enfileirar → 503 para a Meta reenviar; JSON inválido com assinatura válida → 200 e log; verificação `GET` com token vazio ou errado → 403.
- Tipos não textuais (imagem, documento, áudio etc.) são gravados com seus metadados e viram `needs_human` ("mídia não interpretada"); reações são ignoradas; não há download de mídia ainda.
- Eventos de status (`sent`, `delivered`, `read`, `failed`) **nunca** geram solicitação: atualizam `delivery_status` da mensagem de saída de mesmo `wa_message_id`, sem regredir (`sent` < `delivered` < `read`; `failed` só se não houver `read`). Status de mensagem desconhecida só vira log (as linhas de saída são criadas no envio, etapa 9, por `send_to_client`).
- Número desconhecido: criar `conversation` sem cliente e uma solicitação `unknown_sender` na fila do gestor. **Não responder** (nem com o menu automático).
- **Menu automático e coleta guiada** (`modules/intake_flow/`, exceção da regra 1): uma mensagem que seja *somente* uma saudação da lista fechada (oi, olá, bom dia, boa tarde, boa noite, menu, ajuda, opções, início) recebe o menu numerado; o cliente escolhe por número (ou resposta interativa). A emissão de nota é guiada (valor, serviço entre os perfis do próprio cliente, tomador opcional, competência) e cria a solicitação já em `awaiting_review` com a intenção e o perfil escolhidos pelo cliente; as demais opções são "(com o contador)": confirmação fixa e `needs_human`. Texto com conteúdo ("Bom dia, preciso de uma nota…") não dispara o menu e segue direto para a IA. O fluxo expira em 30 min sem enviar nada; no máximo 2 reperguntas por campo.
- Envio (apenas via `send_to_client`): texto + documento (PDF). Considerar a janela de 24 h de atendimento da Meta: fora dela, o envio exige *template* aprovado. O painel deve mostrar se a janela está aberta e, se fechada, usar o template configurado (`TEMPLATE_DOCUMENTO_PRONTO`).

### 9.2. NFS-e Nacional (Produção Restrita)
- Seguir o Manual de Contribuintes da API do Emissor Público e os XSDs da documentação atual (gov.br/nfse → Biblioteca → Documentação técnica). Fixar a versão dos XSDs em `resources/nfse/xsd/` e registrar a versão no README.
- Fluxo: montar DPS → validar XSD → assinar (XMLDSig, certificado A1 do contribuinte ou procurador) → enviar com mTLS → tratar resposta (autorizada / rejeitada com códigos) → baixar/guardar XML da NFS-e.
- Pré-requisito externo: credenciamento do contribuinte para uso da API no Painel do Contribuinte. Sem isso, o módulo deve funcionar até "DPS válida" e o status fica `blocked_credentialing`.
- Numeração da DPS (série/número) controlada pelo sistema por cliente, com lock para evitar duplicidade.
- Rejeição da API: gravar códigos/mensagens, status `emission_error`, voltar para a fila do gestor com o erro legível.
- Idempotência: nunca reenviar uma DPS sem antes consultar se já foi autorizada.
- **Implementado (etapa 7):** `modules/nfse/emission.py::emit_nfse` (job do worker, único chamador de `submit`, garantido por teste) exige `approved_emission` + aprovação `approve_emission` não usada e ainda válida; sem `NFSE_BASE_URL` ou certificado utilizável → `blocked_credentialing`; consulta `HEAD/GET /dps/{id}` antes de enviar; assina (`signer.py`, XMLDSig enveloped RSA-SHA256, referência `#Id`) só o XML cujo hash é o aprovado; autorizada → `issued` + `documents` (`dps_xml`, `nfse_xml`) + chave; rejeitada → `emission_error` + `nfse_emissions.erros`; indisponível → mantém o estado e o RQ repete (30 s/2 min/5 min). Certificado A1: `CERTS_DIR/<ref>.pfx` + senha em `<ref>.pass` ou `NFSE_CERT_PASSWORD_<REF>`, cadastrado por `scripts/register_certificate.py`; mTLS com o PEM em `memfd`. `NFSE_BASE_URL` recusa hosts `*.nfse.gov.br` sem `producaorestrita`. **O JSON da API (`dpsXmlGZipB64`, `chaveAcesso`, `nfseXmlGZipB64`, `erro/erros`) não foi verificado** (hosts bloqueiam acesso automatizado): leitor tolerante em `response_handler.py`, confirmar no teste manual.
- **Implementado (etapa 6):** `modules/nfse` monta a DPS (leiaute **1.01**, sem assinatura, `tpAmb=2`, sem grupo IBS/CBS) só a partir de cliente + perfil + rascunho (`DpsInput`; nada da IA). `Id` de 45 caracteres = `DPS`+município+tipo de inscrição+CNPJ+série(5)+número(15); a numeração é por cliente e série, com trava (`dps_sequences`), e fica estável nas edições do mesmo pedido. Validação offline com `lxml` contra `resources/nfse/xsd/1.01/` (cópia sem alteração do pacote `nfse-esquemas_xsd-v1-01-20260209.zip`); **um único padrão do XSD oficial (`TSSerieDPS`, que usa `^`/`$` literais) é corrigido em memória**, e o carregamento falha se o texto original mudar. Erros em português por campo (`messages.py`). O mapeamento fiscal (`fiscal_mapping.py`: `opSimpNac`, `regApTribSN`, `tpRetISSQN`, `pAliq` omitida para optantes do Simples) são **suposições sobre regras que só a API Sefin aplica**: confirmar no teste manual em Produção Restrita da etapa 7; uma rejeição ajusta só esse módulo.

### 9.3. Calculadora RTC – Simples Nacional (Receita Federal) — prévia informativa
Código aberto publicado pela Receita no GitHub (Portaria Cotec nº 342/2026, licença MIT): API REST que calcula CBS e IBS das operações de optantes do Simples Nacional (NFS-e, NF-e, NFC-e) e consulta atividades vigentes por data e anexo.

**Implantação**
- Repositório como submodule em `government/calculadora-rtc-simples-nacional`, **fixado numa tag/commit**. Não modificar o código; manter `LICENSE` e créditos à Receita Federal. Registrar a versão usada no README e em `tax_calculations.versao_app`.
- Container `rtc-simples` construído a partir das instruções do README oficial. Na tag `1.0.2`: **Java 25**, Spring Boot 4.1.2, Maven Wrapper, JAR `target/api-simples-nacional.jar`, API em `http://localhost:8082/api` (métricas na 9103), **sem Dockerfile no repositório** — o Dockerfile é nosso (fora do submodule, sem modificar o código da Receita).
- Usar o **perfil offline** (SQLite somente leitura em `./calculadora/db/calculadora-pro.db`), que exige gerar a base antes com `./mvnw flyway:migrate -Dflyway.configFiles=./flyway/flyway-pro.conf` usando a pasta `flyway/` do `calculadora-rtc-regime-regular` (ver ponto 7 da seção 18). Criar `scripts/build_rtc_simples.sh` que gera a base e a imagem. Se a geração da base for inviável no ambiente local, usar temporariamente o perfil online e registrar isso no README.
- Healthcheck no compose; `/health` da API inclui o status do `rtc-simples`.

**Endpoints** (conforme documento de arquitetura — confirmar nomes e corpo no README da tag fixada antes de codar):
- `POST /api/calculadora/observabilidade/simples-nacional` — cálculo com alertas e códigos de erro.
- `GET /api/calculadora/simples-nacional/atividades?data=AAAA-MM-DD` — atividades vigentes (com filtros por anexo, tipo de documento e cClassTrib).
- Endpoint de versão da aplicação e da base (usar para preencher `versao_app` e `versao_base`).

**Uso no fluxo**
- `modules/rtc/` implementa `RtcCalculator` com `SimplesNacionalRtcClient` (HTTP) e `NullRtcCalculator` (testes e fallback). `RegimeRegularRtcClient` fica só declarado.
- Disparo: após a DPS ficar válida (passo 5b) e a cada edição do rascunho. Só para clientes com `regime_tributario = simples_nacional`; demais → `NullRtcCalculator` com status `indisponivel`.
- Entrada montada a partir do cliente, do `invoice_profile` (NBS, cClassTrib quando cadastrado) e do rascunho (valor, data de competência, município). Campo do perfil sem correspondência obrigatória na calculadora → não chamar, registrar `indisponivel` com motivo.
- Timeout curto (5 s), 1 retentativa. Erro ou indisponibilidade → `tax_calculations.status = erro|indisponivel`, solicitação segue normalmente.
- Persistir request e response completos em `tax_calculations` (memória de cálculo + fundamentação legal devolvidas pela calculadora).

**Exibição ao gestor** (bloco "Prévia CBS/IBS — informativa" na tela de revisão):
- Base de cálculo, alíquotas, valores de CBS e IBS, fundamentação legal e alertas retornados.
- Versão da calculadora e da base usadas, data de referência.
- Aviso fixo: *"Prévia calculada pela Calculadora de Tributos da Receita Federal. Não altera a nota emitida."*
- Se `opcao_ibs_cbs = nao_informado`, mostrar alerta para o gestor confirmar a opção do cliente (a calculadora não decide entre apurar no DAS ou no regime regular).

**Atualização de versões** (não automática): verificar nova tag → ler notas da versão → atualizar submodule → rodar `tests/fiscal/rtc_regression` → gerar nova imagem → subir.

- **Implementado (etapa 6b):**
  - **Versões:** `calculadora-rtc-simples-nacional@1.0.2` + `calculadora-rtc-regime-regular@1.7.3` (só `flyway/`, para a base), sem modificação. Imagem por `docker/rtc-simples/Dockerfile` (`maven:3.9-eclipse-temurin-25`, porque o wrapper do upstream vem sem `maven-wrapper.jar`), base gerada no build, perfil offline, `VERSAO_URL` neutralizado (não consulta a instalação online); `scripts/build_rtc_simples.sh` confere os commits.
  - **Endpoint real:** NFS-e só pelo **não assistido** (`POST /api/calculadora/observabilidade/simples-nacional/nao-assistido`, `tpDoc` 91, 1 item); o assistido só atende NF-e/NFC-e. Por isso a entrada exige as **alíquotas efetivas do Simples**, que o gestor cadastra por cliente e competência (`sn_aliquotas_efetivas`, decisão do responsável em 2026-11-27), e `cAtivSN`/`cClassTrib` no perfil. Versões vêm nos cabeçalhos `x-calc-app-version`/`x-calc-db-version`.
  - **Entrada** (`modules/rtc/input_builder.py`, puro) lida da DPS válida da versão; `opcao_ibs_cbs` → `regApIBSCBSSN` (`no_das` 1, `regime_regular` 3, `nao_informado` 1 + alerta); MEI omite os campos de apuração.
  - **Disparo:** job `compute_rtc_preview(request_id, draft_versao)` enfileirado após o commit da análise e de cada edição com DPS válida, e pelo recálculo manual; fila quebrada é auditada.
  - **Exibição:** a versão 1.0.2 não devolve fundamentação legal no modo Simples — o painel mostra a memória de cálculo.
  - **Verificado contra o container:** catálogo de atividades do Simples vazio até 2026-12-31 → competência de 2026 recebe **422 VSN-015** (prévia "com erro", esperado); 2027 + atividade 07 + cClassTrib 000001 + Anexo III → `CALCULADO`. Regressão com 6 casos em `tests/fiscal/rtc_regression/` (flag `RUN_RTC_REGRESSION=1`).

### 9.3.1. Calculadora RTC – Regime Regular
- Fora do MVP. Apenas declarar a classe `RegimeRegularRtcClient` com `NotImplementedError` e não subir o container.

### 9.4. Gerador DANFSe (Receita Federal)
- Repositório `calculadora-rtc-gerador-danfse`, rodando como container `danfse` no compose.
- Chamado **somente** com o XML da NFS-e autorizada. Endpoint conforme README do repositório (na arquitetura: `POST /api/danfse`, `Content-Type: application/xml`). Confirmar no README da versão usada e usar o healthcheck documentado.
- Guardar o PDF em `documents` com hash.
- **Implementado (etapa 8):** submodule `government/calculadora-rtc-gerador-danfse` na tag `1.0.0` (commit `8d79e6b`), sem modificação; serviço `danfse` com healthcheck `GET /health/ready`. Contrato confirmado no README/Swagger da tag e contra o container: `POST /api/danfse?stc=0`, corpo = XML da NFS-e, `200 application/pdf`; erros `400 {"sucesso": false, "mensagem": ...}` (o gerador também devolve 400 para erros internos). Após a autorização, o job `emit_nfse` enfileira `generate_danfse` (`modules/danfse/generation.py`), que lê só o `nfse_xml` com hash conferido, exige `%PDF-` na resposta, guarda `danfse_pdf` (mesma chave, origem `gerador_danfse`) e leva `issued → ready_to_send` (nada é enviado). Indisponível → RQ repete (30 s/2 min/5 min); recusa ou `DANFSE_URL` vazia → fica `issued` com o motivo; gestor usa "Gerar DANFSe novamente". Situação do DANFSe derivada de `documents` + auditoria (sem tabela nova).

---

## 10. Ciclo de vida da solicitação

```
received
  └─► processing
        ├─► needs_human            (fora do escopo, baixa confiança, número desconhecido, erro de parsing)
        ├─► awaiting_info          (faltam campos; o GESTOR decide se pergunta ao cliente)
        └─► awaiting_review        (rascunho de NFS-e pronto e validado)
              ├─► rejected
              └─► approved_emission
                    ├─► blocked_credentialing
                    ├─► emission_error ─► awaiting_review
                    └─► issued          (NFS-e autorizada + DANFSe gerado)
                          └─► ready_to_send
                                └─► sent  (somente após "Enviar ao cliente")
cancelled  (a partir de qualquer estado não final, pelo gestor)
```

- **Máquina de estados implementada (etapa 5):** `core/workflow` define as transições acima; toda mudança de status usa `transition()` (auditada, inclusive as recusadas, com trava de linha) e um teste impede gravar `status` fora de `core/workflow`. `needs_human` só sai por cancelamento; `awaiting_info → awaiting_review` está reservada à etapa 6; os estados de emissão existem na tabela e só são usados na etapa 7.
- Origem dos estados hoje: o recebimento cria a solicitação direto em `received` (cliente autorizado) ou `needs_human` (remetente desconhecido, contato não autorizado, cliente inativo, mídia). Os demais estados só passam a existir com a etapa 4 em diante; a análise deixa o pedido completo em `awaiting_review` com o rascunho e a DPS já gerada e validada (etapa 6); a aprovação só é habilitada com DPS válida e sem erros.
- Transições implementadas numa máquina de estados central (`core/workflow`). Transição inválida = exceção + auditoria.
- `awaiting_info`: o sistema **não** pergunta ao cliente. O painel mostra os campos faltantes e sugere um texto de pergunta; o gestor edita e envia (mesmo caminho `send_to_client`, com aprovação do tipo `approve_send`).

---

## 11. Segurança

- Painel com login (email + senha, hash Argon2; mesma mensagem para e-mail inexistente e senha errada), sessão em cookie assinado (`HttpOnly`, `SameSite=Lax`, `Secure` fora de `dev`, segredo `SESSION_SECRET` obrigatório fora de `dev`), proteção CSRF (campo `csrf_token` nos formulários; cabeçalho `X-CSRF-Token` na API JSON, obtido em `GET /session`), papéis `gestor` (aprova/envia; **único que acessa os cadastros**) e `operador` (vê e edita rascunhos, não aprova nem envia). Sem sessão: API 401, painel redireciona ao login.
- Certificado A1 (.pfx) e senha: fora do PostgreSQL. No MVP, diretório montado somente leitura + senha em variável de ambiente/arquivo de segredo; `client_credentials` guarda só a referência. Interface `CredentialStore` para trocar por AWS Secrets Manager/KMS depois.
- Certificado carregado em memória apenas durante a assinatura/envio; nunca logado.
- Chave da Claude API do escritório: mesmo tratamento do certificado (cofre, referência no banco, nunca em log, nunca devolvida pela API do painel, só os 4 últimos caracteres na tela). **Implementado:** `FileCredentialStore` (Fernet; `CREDENTIAL_MASTER_KEY`; arquivos em `CREDENTIALS_DIR`, nomeados por hash da referência `llm/<tenant_id>/anthropic`); o banco guarda só a referência e os 4 últimos caracteres.
- Logs sem CPF/CNPJ completos de tomadores, sem conteúdo de certificado, sem tokens.
- Bloquear uso de certificado vencido.
- LGPD: registrar finalidade, permitir exportar/apagar dados de um cliente via script.

---

## 12. Endpoints

Estado: ✅ implementado · ⏳ planejado (etapa).

| Estado | Método | Endpoint | Quem | Finalidade |
|---|---|---|---|---|
| ✅ | GET/POST | `/webhooks/whatsapp` | Meta | Verificação e eventos |
| ✅ | GET/POST | `/panel/login`, `/panel/logout` | todos | Login e logout do painel |
| ✅ | GET | `/panel/` | autenticado | Página inicial do painel |
| ✅ | GET | `/session` | autenticado | Usuário atual e token CSRF para a API JSON |
| ✅ | CRUD | `/clients`, `/clients/{id}/contacts`, `/clients/{id}/invoice-profiles` | gestor | Cadastros (JSON; `DELETE` de cliente/perfil desativa) |
| ✅ | GET/POST | `/panel/clients/...` | gestor | Telas de cadastros (clientes, contatos, perfis) |
| ✅ | GET | `/health` | infra | Saúde: banco, Redis, escritório; DANFSe por `/health/ready` do gerador (não afeta o status geral); RTC `not_configured` até existir |
| ✅ | GET | `/panel/queue` | gestor/operador | Fila de revisão (ordem por antiguidade; filtros por status e cliente) |
| ✅ | GET | `/panel/requests/{id}` | gestor/operador | Detalhe: mensagens, extração da IA, rascunho, DPS (XML), erros de validação, versões, linha do tempo |
| ✅ | PATCH | `/requests/{id}/draft` | gestor/operador | Editar rascunho (nova versão; regenera e revalida a DPS) |
| ✅ | POST | `/panel/requests/{id}/draft` | gestor/operador | Formulário de edição do rascunho (aceita `1.500,00`) |
| ✅ | POST | `/requests/{id}/approve` | gestor | Aprovar emissão (exige DPS válida; registra a aprovação e enfileira o job `emit_nfse`; não transmite na requisição) |
| ✅ | POST | `/requests/{id}/retry-emission` | gestor | Nova tentativa de emissão (`approved_emission` ou `blocked_credentialing`) |
| ✅ | POST | `/requests/{id}/retry-danfse` | gestor | Nova geração do DANFSe (só `issued`; enfileira o job, 409 nos demais estados) |
| ✅ | POST | `/requests/{id}/reject` | gestor | Rejeitar com motivo |
| ✅ | POST | `/requests/{id}/send` | gestor | Enviar ao cliente (texto editável; DANFSe anexado; em `awaiting_info`, a pergunta). 409 recusa/estado, 422 texto > 1024, 502 falha da Meta |
| ✅ | POST | `/panel/requests/{id}/send` | gestor | Formulário "Enviar ao cliente" no detalhe |
| ✅ | POST | `/requests/{id}/cancel` | gestor | Cancelar solicitação |
| ✅ | POST | `/panel/requests/{id}/approve\|reject\|cancel\|retry-emission\|retry-danfse` | gestor | Ações pelo painel (formulários com CSRF) |
| ✅ | GET | `/documents/{id}` | gestor/operador | Download de XML/PDF (404 entre escritórios; confere o SHA-256); `?inline=1` exibe o DANFSe no navegador |
| ✅ | GET/PUT | `/settings/ai` | gestor | Configurar chave da Claude API, modelos, limite mensal (PUT testa a chave antes de salvar) |
| ✅ | GET/PUT | `/settings/auto-replies` | gestor | Habilitar o menu automático no escritório (exige também `AUTO_REPLIES_ENABLED`) |
| ✅ | GET/POST | `/panel/settings/auto-replies` | gestor | Tela Configurações → Menu automático |
| ✅ | GET | `/settings/ai/usage` | gestor | Consumo de tokens do mês por modelo |
| ✅ | GET/POST | `/panel/settings/ai` | gestor | Tela Configurações → Inteligência artificial |
| ✅ | POST | `/requests/{id}/rtc-preview` | gestor/operador | Recalcular a prévia CBS/IBS da versão vigente (409 sem DPS válida; enfileira o job) |
| ✅ | POST | `/panel/requests/{id}/rtc-preview` | gestor/operador | Recalcular a prévia pelo painel (CSRF) |
| ✅ | GET/PUT/DELETE | `/clients/{id}/sn-rates` | gestor | Alíquotas efetivas do Simples por competência (PUT cria ou substitui) |
| ✅ | POST | `/panel/clients/{id}/sn-rates`, `/panel/clients/{id}/sn-rates/{rid}/delete` | gestor | Seção "Alíquotas efetivas do Simples Nacional" na tela do cliente |
| ✅ | GET/PUT/DELETE | `/clients/{id}/procuration` | gestor | Procuração e-CAC do cliente (informativa; 404 entre escritórios) |
| ✅ | GET | `/clients/{id}/readiness`, `/readiness` | gestor | Checklist de prontidão por fase de um cliente e matriz do escritório |
| ✅ | GET/POST | `/panel/readiness/`, `/panel/readiness/sources...`, `/panel/clients/{id}/procuration` | gestor | Matriz de prontidão, fontes oficiais (confirmar/registrar) e procuração no cliente |

---

## 13. Funcionalidades e critérios de aceite

### F1 — Recebimento WhatsApp
- [x] Webhook verifica assinatura e rejeita requisições inválidas.
- [x] Mesma mensagem entregue 2× pela Meta gera 1 registro e 1 solicitação.
- [x] Resposta ao webhook em < 1 s; processamento assíncrono.

### F2 — Identificação do cliente
- [x] Telefone cadastrado em `client_contacts` vincula a mensagem ao cliente certo.
- [x] Telefone não cadastrado gera solicitação `needs_human` / `unknown_sender` e nenhuma resposta (nem com o menu automático ligado).
- [x] Contato sem `autorizado_a_solicitar` gera `needs_human`.

### F3 — Interpretação
- [ ] "Bom dia, preciso de uma nota fiscal de R$ 1.500,00 referente ao serviço de pintura" → `emitir_nota_fiscal`, valor 1500.00, perfil "Serviço de pintura". _(pendente: medir com o modelo real em `tests/manual/eval_intents.py`)_
- [x] Pedido de declaração de faturamento → intent correta, `needs_human`, nada executado.
- [x] Valor ambíguo ou ausente → `awaiting_info` com `missing_fields`.
- [x] Serviço sem perfil cadastrado → `needs_human` (IA não inventa código).
- [x] Gestor cadastra a chave da Claude API do escritório no painel; chave inválida é recusada com mensagem clara; chave salva nunca reaparece.
- [x] Sem chave configurada, solicitações chegam à fila como `needs_human` ("IA não configurada"), sem erro.
- [x] Cada chamada ao Claude grava modelo e tokens em `llm_calls`; painel mostra consumo do mês.
- [ ] Suíte de pelo menos 30 mensagens de exemplo em `tests/fixtures/messages/` com resultado esperado; acerto de intenção ≥ 90%. _(pendente: medir com o modelo real em `tests/manual/eval_intents.py`)_

### F4 — Cadastros
- [x] Gestor cadastra cliente, contatos e perfis pelo painel.
- [x] Validação de CNPJ (dígitos), telefone E.164 e campos fiscais obrigatórios do perfil.
- [x] Script `scripts/seed.py` cria 1 escritório, 1 gestor, 5 clientes e perfis de teste.

### F5 — DPS
- [x] DPS montada a partir de cliente + perfil + valores extraídos.
- [x] XML validado contra o XSD oficial; erros exibidos de forma legível no painel.
- [x] Rascunho editado pelo gestor é revalidado antes de permitir aprovação.

### F6 — Fila de revisão
- [x] Fila ordenada por antiguidade, com filtros por status e cliente.
- [x] Tela de detalhe mostra: mensagens originais, resumo da IA, confiança, campos extraídos, perfil aplicado, prévia da nota, erros.
- [x] Botão "Aprovar" só habilitado com DPS válida e papel `gestor`.

### F7 — Emissão
- [x] Após aprovação, DPS é assinada e transmitida à Produção Restrita. _(testado com cliente falso, `respx` e servidor mTLS local; falta o teste real: `tests/manual/emit_restrita.py`)_
- [x] Nota autorizada: XML salvo, chave de acesso registrada, status `issued`.
- [x] Rejeição: erro gravado e solicitação volta para a fila (`emission_error`).
- [x] Falha de rede: retentativa com backoff e consulta prévia para evitar duplicidade.

### F8 — DANFSe
- [x] PDF gerado pelo container oficial a partir do XML autorizado e salvo com hash. _(testado com o container e uma NFS-e escrita à mão; repetir com uma NFS-e real de Produção Restrita)_
- [x] Gestor visualiza o PDF no painel antes de enviar.

### F9 — Envio ao cliente
- [x] Só ocorre via botão do gestor; texto da mensagem é editável.
- [x] Teste automatizado: nenhum outro módulo consegue enviar ao cliente (inspeção de chamadas + teste que falha sem `approval_id`). _(`tests/integration/test_delivery_guard.py` e `test_delivery.py`)_
- [x] Status de entrega da Meta (enviado/entregue/lido) aparece na solicitação.

### F10 — Auditoria
- [x] Toda transição de estado, chamada ao LLM (sem segredos), aprovação, emissão e envio gera `audit_logs`. _(`tests/integration/test_audit_completeness.py`: todo par de estados, correspondência 1:1 com o caminho completo, marcadores de segredo e um vigia que reprova transação com escrita sem auditoria)_
- [x] Linha do tempo completa visível no detalhe da solicitação, em ordem cronológica e com autor.

### F11 — Prévia CBS/IBS (Calculadora RTC – Simples Nacional)
- [x] Container `rtc-simples` sobe pelo compose a partir do repositório oficial fixado em versão, com healthcheck verde.
- [x] Para cliente do Simples com DPS válida, a tela de revisão mostra a prévia com valores, alertas e versão da calculadora/base. _(a 1.0.2 não devolve fundamentação legal no modo Simples: o painel mostra a memória de cálculo; competências de 2026 saem "com erro" VSN-015 porque o cálculo da NFS-e no Simples só vale a partir de 2027)_
- [x] Editar o valor no rascunho gera nova prévia vinculada à nova versão do rascunho.
- [x] Calculadora fora do ar → solicitação chega normalmente à fila com "prévia indisponível".
- [x] Teste garante que nenhum campo da DPS é alterado pelo resultado da RTC.
- [x] Cliente fora do Simples → bloco mostra "não aplicável".
- [x] `tests/fiscal/rtc_regression/` com pelo menos 5 casos (entrada → saída esperada) gravados a partir da versão fixada, para detectar mudanças ao atualizar. _(6 casos; rodam contra o container com flag)_

---

## 14. Plano de implementação (ordem obrigatória)

Implementar em etapas pequenas, com testes passando ao fim de cada uma. Não avançar de etapa com testes quebrados.

1. ✅ **Fundação** (concluída em 2026-11-24; arquivada em `openspec/changes/archive/2026-11-24-etapa-1-fundacao`, specs em `openspec/specs/`) — `pyproject.toml`, Docker Compose (api, worker, postgres, redis), config via `.env`, Alembic, modelos da seção 7, `/health`, ruff + mypy + pytest no CI local.
2. ✅ **Cadastros + painel básico** (concluída em 2026-11-24; arquivada em `openspec/changes/archive/2026-11-24-etapa-2-cadastros-painel`) — login, papéis, CRUD de clientes/contatos/perfis, seed.
3. ✅ **WhatsApp entrada** (concluída em 2026-11-24; arquivada em `openspec/changes/archive/2026-11-24-etapa-3-whatsapp-entrada`) — webhook, assinatura, dedup, gravação de mensagens, identificação do cliente, enfileiramento. Testar com payloads de exemplo da Meta em fixtures.
4. ✅ **IA** (concluída em 2026-11-24; arquivada em `openspec/changes/archive/2026-11-24-etapa-4-ia`) — `CredentialStore`, `LLMProvider` com `AnthropicProvider` (structured outputs), tela de configuração da chave do escritório, `llm_calls`, escalonamento Haiku → Sonnet, prompt, schema de saída, casamento com perfis, parser de valor, agrupamento de mensagens, suíte de fixtures da F3.
5. ✅ **Workflow + fila de revisão** (concluída em 2026-11-24; arquivada em `openspec/changes/archive/2026-11-24-etapa-5-workflow-fila`) — máquina de estados, telas de fila e detalhe, aprovar/rejeitar/cancelar.
6. ✅ **DPS** (concluída em 2026-11-24; arquivada em `openspec/changes/archive/2026-11-24-etapa-6-dps`) — builder, XSDs oficiais, validação, edição de rascunho no painel.
6b. ✅ **Prévia RTC Simples** (implementada em 2026-11-27; arquivada em `openspec/changes/archive/2026-11-30-etapa-6b-previa-rtc`) — submodule fixado, script de build da base offline, container `rtc-simples`, `RtcCalculator`, tabela `tax_calculations`, bloco na tela de revisão, testes de regressão.
7. **Emissão** — reaproveita o `CredentialStore` (criado na etapa 4) para o certificado A1, assinatura, cliente mTLS, tratamento de respostas, idempotência. Testes com respx; teste real manual em Produção Restrita.
8. ✅ **DANFSe** (concluída em 2026-11-27; arquivada em `openspec/changes/archive/2026-11-27-etapa-8-danfse`) — container, cliente HTTP, armazenamento do PDF.
9. ✅ **Envio ao cliente** (implementada em 2026-11-30; arquivada em `openspec/changes/archive/2026-11-30-etapa-9-envio-cliente`) — `send_to_client`, janela de 24 h / template, status de entrega, teste da guarda.
10. ✅ **Fechamento** (implementada em 2026-11-30; arquivada em `openspec/changes/archive/2026-11-30-etapa-10-fechamento`) — auditoria completa, README com setup, roteiro de teste ponta a ponta.

---

### Fluxo de trabalho com OpenSpec

Cada etapa acima é uma mudança OpenSpec (`openspec/`): `/opsx:propose` → `/opsx:apply` → `/opsx:archive`.
Ao arquivar, as specs vão para `openspec/specs/` e passam a descrever o comportamento vigente.
Portão de qualidade local: `scripts/check.sh` (ruff + mypy + pytest). Setup: `README.md`.

**Estado atual do código** (verificado em 2026-11-24):
- Config: `core/config.py` (`Settings`, `get_settings()`); segredos são `SecretStr` (inclui `database_url`, `session_secret`); `safe_summary()` para logs.
- Banco: `database/base.py` (mixin `StandardColumns`, `check_in`), `database/models/tables.py` (23 tabelas), migrações `0001`–`0010` em `database/migrations/versions/` (Alembic; `alembic.ini` na raiz). `database/session.py` tem `get_session` (dependência FastAPI).
- Segurança: `core/security/` (Argon2 em `passwords.py`, CSRF, dependências `current_user`/`require_gestor`/`verify_csrf`); sessão por cookie assinado (`AppSessionMiddleware` em `apps/api/main.py`). Auditoria: `core/audit.record()`.
- Cadastros: `modules/clients/` (`validation.py` CNPJ/UF/IBGE/alíquota, `phone.py` E.164, `schemas.py`, `service.py` com isolamento por tenant, 404/409 e auditoria). API JSON em `apps/api/routers/clients.py`; painel Jinja2 em `apps/panel/` (rotas `auth.py`, `clients.py`, templates, `static/` com htmx local).
- API: `apps/api/main.py` + `routers/health.py`, `session.py`, `clients.py`, `whatsapp.py`; worker RQ em `apps/worker/main.py` e jobs em `apps/worker/jobs.py`.
- WhatsApp entrada: `modules/whatsapp/` (`signature.py`, `parser.py` puro, `ingestion.py`, `queue.py` com `JobQueue`/`FakeJobQueue`, `dedup.py`); `modules/requests/intake.py` identifica o cliente (telefone do remetente, tolerante ao 9º dígito via `phone_variants`) e cria a `service_request` (`received` ou `needs_human`). A requisição só grava e enfileira; o worker processa. **Não existe cliente de envio do WhatsApp** (um teste garante); fixtures em `tests/fixtures/whatsapp/`. Hoje uma solicitação por mensagem (o agrupamento em sequência entra na etapa 4).
- IA (etapa 4): `core/ai/provider.py` (`LLMProvider`; `AnthropicProvider` com `messages.parse(output_format=Extraction)`, `effort`, **sem** parâmetros de amostragem; `FakeLLMProvider` nos testes), `core/ai/calls.py` (registra `llm_calls` + auditoria ator `llm`; escalonamento primário → secundário em no máximo 2 chamadas), `core/ai/tools.py` (`ToolRouter`: só as 5 ferramentas permitidas), `modules/requests/analysis.py` (pipeline: tomada atômica, chave/limite, contexto mínimo com CPF/CNPJ mascarados, decisão, rascunho com DPS). Regras determinísticas: `amounts.py` (parser de R$; divergência → `needs_human`), `profiles.py` (perfil só entre os cadastrados do cliente), `decision.py` (tabela de decisão pura), `documents.py` (documento do tomador por código). Agrupamento: mensagens do mesmo cliente dentro de `AI_GROUP_WINDOW_SECONDS` entram na mesma solicitação `received`; a análise roda como job atrasado (RQ com scheduler) após o silêncio.
- Revisão (etapa 5): `core/workflow/machine.py::transition()` é o único escritor de `service_requests.status` (auditoria `state_transition`, inválidas com `resultado="invalid_transition"`); `modules/review/service.py` (`list_queue`, `get_detail`, `approve`, `reject`, `cancel`, `can_approve`, `suggest_question`, `build_snapshot`/`approval_still_valid`). Aprovar exige DPS presente e sem erros (hoje sempre bloqueado: DPS é a etapa 6); rejeitar exige motivo; cancelar vale para todo estado não final. Os handlers HTTP **retornam** 409 (não levantam) para que a auditoria da recusa seja confirmada. Telas: `apps/panel/queue.py` (`/panel/queue`, `/panel/requests/{id}`).
- DPS (etapa 6): a ferramenta `prepare_nfse_draft` gera e valida a DPS logo após a IA; `modules/nfse/drafts.py` tem `refresh_dps` e `edit_draft` (cada edição cria uma **nova versão** do rascunho, mantém a numeração, audita `draft_edited` sem documentos e, com DPS válida, leva `awaiting_info`/`emission_error` a `awaiting_review`). Campos editáveis: valor, descrição, tomador (nome/documento), competência e perfil (só do cliente); código de serviço, alíquota e retenção vêm do perfil. Sem número queimado: o número só é alocado quando a DPS passa nas checagens. DPS com erro mantém `awaiting_review` com a aprovação bloqueada.
- Resultado da análise: `service_requests.intent/extracted/confidence/missing_fields/status/review_notes`; pedido completo → `awaiting_review` + `nfse_drafts` (versão 1, `valor` Decimal, DPS gerada e validada na etapa 6); sem valor → `awaiting_info`; fora do escopo, baixa confiança, divergência de valor, serviço sem perfil, IA não configurada, erro/limite da API → `needs_human`. Áudio e mídia seguem `needs_human` (`SpeechToText` só declarado).
- Convenções do código: e-mails de usuário em minúsculas; CNPJ sem máscara; alíquota de ISS em percentual (0–5, `Decimal`); telefone único por escritório; clientes/perfis são desativados, não apagados.
- Escritório único: `core/tenancy.py` (`get_office`), `scripts/bootstrap_office.py` (`bootstrap_office`, roda no start do container `api`; variáveis `OFFICE_*`); `/health` informa `office` (`ok`/`not_configured`); o painel mostra o nome do escritório.
- Dev: `SEED_PASSWORD=... [SEED_CONTACT_PHONE=...] uv run python -m scripts.seed` (só `APP_ENV=dev`) reutiliza o bootstrap e cria operador demo, 5 clientes, contatos e perfis; `SEED_CONTACT_PHONE` vira o contato autorizado do primeiro cliente (teste real via WhatsApp).
- DANFSe (etapa 8): `modules/danfse/` (`DanfseClient`, `HttpDanfseClient`, `FakeDanfseClient`, `generate_danfse`); job `apps.worker.jobs.generate_danfse` encadeado após `emit_nfse` autorizado (fila quebrada → auditoria `danfse_enqueue_failed`, sem reemitir); `review.service.retry_danfse`/`start_danfse`/`danfse_status`; bloco "DANFSe" no detalhe com o PDF embutido. Teste manual: `tests/manual/danfse_container.py` (`RUN_DANFSE_CONTAINER=1`, roda num container na rede do compose).
- Menu automático (mudança `menu-saudacao-automatica`, arquivada em `openspec/changes/archive/2026-12-01-menu-saudacao-automatica`; **desligado por padrão**): `modules/intake_flow/` decide (saudação → menu → perguntas fixas → solicitação `awaiting_review` com a intenção e o perfil escolhidos pelo cliente; sem IA) e `modules/delivery/automatic.py::send_automatic` envia, só `menu`/`coleta`/`confirmacao_registro`, texto do catálogo (`catalog.py`, versionado, sem valor/documento/dado fiscal), só a contato autorizado de cliente ativo dentro da janela de 24 h, com limite de 1 menu por conversa a cada 6 h e 10 mensagens por conversa por hora (excesso → `needs_human`). O worker compõe os dois (`apps/worker/jobs.py::process_inbound_message`); com as chaves desligadas o comportamento é o anterior. Chaves: `AUTO_REPLIES_ENABLED` + `tenant_settings.auto_replies_enabled` (`/settings/auto-replies`, `/panel/settings/auto-replies`, só gestor, auditado). Auditoria `auto_message_sent`/`auto_message_refused`/`auto_message_failed`/`auto_flow_*`/`auto_inbound_handled`, mostrada na linha do tempo com autor Sistema. Testes: `test_send_automatic.py`, `test_intake_flow.py`, `test_delivery_guard.py` (guarda ampliada), demo em `test_demo_flow.py`. **Falta:** aprovar o texto do catálogo e o teste real com a Meta (`tests/manual/auto_menu.py`).
- Prontidão fiscal (mudança `cadastro-prontidao-fiscal-cliente`, arquivada em `openspec/changes/archive/2026-12-01-cadastro-prontidao-fiscal-cliente`; falta a verificação visual do painel e o preenchimento dos dados reais dos clientes): `modules/procuration/` (cadastro da procuração, situação derivada da validade, alerta de verificação > `PROCURATION_STALE_DAYS`=90), `modules/readiness/` (`checklist.py` puro com os critérios por fase; `service.py` carrega os fatos; `sources.py` fontes oficiais). API `GET /clients/{id}/readiness`, `GET /readiness`, `/clients/{id}/procuration`; painel: seção no cliente e `/panel/readiness/`. **Só informativo:** teste estático impede que IA, workflow, NFS-e, envio, revisão, RTC, DANFSe, WhatsApp e worker importem esses módulos.
- Prévia CBS/IBS (etapa 6b): `modules/rtc/` (`RtcCalculator`, `SimplesNacionalRtcClient`, `input_builder` puro, `preview.compute_preview` grava `tax_calculations` e auditoria `rtc_preview_recorded` sem payloads); `modules/sn_rates/` (alíquotas efetivas por cliente/competência, upsert auditado); `review.service` (`valid_draft_versao`, `request_rtc_preview`, `start_rtc_preview`, `rtc_preview` no detalhe, com "desatualizada" e "não aplicável"); job `compute_rtc_preview`. Testes estáticos garantem que `core/ai` e `modules/requests` não importam `modules/rtc`/`sn_rates` (e vice-versa) e que `modules/nfse` não lê a prévia.
- LLMOps (mudança `llmops-controles-ia`, arquivada em `openspec/changes/archive/2026-12-10-llmops-controles-ia`; plano e medições em `docs/llmops-controles.md`; **A1 a A6 implementados**): custo por tarefa em `core/ai/pricing.py` + `config/pricing.yaml` (**sem preços preenchidos**: conferir na página oficial; sem preço o custo é "desconhecido", nunca estimado), `modules/ai_settings/costs.py`, `scripts/relatorio_custo.py`; `PROMPT_VERSION` em `core/ai/prompts.py` (subir a cada mudança de prompt). Injeção de falhas: `core/ai/faults.py` (`FaultInjectingProvider`, semente fixa; `FAULT_INJECTION_RATE`/`_SEED`, **recusado fora de dev/test**, ligado no worker por `with_fault_injection`). Circuit breaker: `core/ai/breaker.py` (`CircuitBreaker`, `BreakerProvider`, estado no Redis por escritório; `BREAKER_ENABLED`/`BREAKER_FAILURE_THRESHOLD`/`BREAKER_WINDOW_SECONDS`/`BREAKER_COOLDOWN_SECONDS`); aberto → `needs_human` "IA temporariamente indisponível" sem chamar a IA nem registrar `llm_calls`; só 429/timeout/5xx contam; transições em `audit_logs` (`ai_breaker_transition`). Golden set + gate: `tests/golden/` (`golden.json`, `gate.json`), `scripts/avaliar_golden.py` (provider de referência no CI; `--provider anthropic` só manual) e `.github/workflows/ci.yml` (confirmado verde no GitHub em 2026-12-10, informado pelo responsável); `run_extraction` aceita `session=None` e devolve `calls`. `.claude/` está fora do ruff. Canary (A5): `core/ai/canary.py` (puro), `modules/ai_settings/rollout.py`, tabela `ai_rollouts` (migração 0010, 1 por escritório), `llm_calls.rollout_arm`, prompts candidatos em `core.ai.prompts.PROMPTS`, controle por `scripts/canary.py`; sem linha ou peso 0 = só a versão estável; só prompt/modelo da extração mudam (regras 4, 5 e 9 intactas). Rollback automático (A6): `modules/ai_settings/rollback.py` (`check_canary`; dispara após cada solicitação servida pela candidata, e sob demanda por `scripts/canary.py verificar` ou pelo job `check_canary`; sem agendador no worker): taxa de erro da candidata (chamadas dos últimos 24 h desde `ai_rollouts.iniciado_em`, sem `auth_error`) acima de `max_error_rate` com pelo menos `min_sample` chamadas → peso 0, estado `revertido`, auditoria `ai_canary_rollback`; só `start_canary` rearma.
- Testes: `tests/unit` (sem serviços) e `tests/integration` (PostgreSQL/Redis do Compose; `docker compose up -d postgres redis`; fixtures `engine`, `session`, `app_client`).
- Specs vigentes em `openspec/specs/` (35, incluindo `client-greeting-menu`, `guided-intake` e as cinco de LLMOps: `ai-canary-rollout`, `ai-circuit-breaker`, `ai-cost-tracking`, `ai-fault-injection`, `ai-golden-gate`): `ai-extraction`, `ai-settings`, `app-configuration`, `audit-trail`, `cbs-ibs-preview`, `client-delivery`, `client-greeting-menu`, `client-procuration`, `client-readiness`, `client-registry`, `credential-store`, `danfse-generation`, `data-persistence`, `dps-generation`, `document-storage`, `dps-validation`, `draft-editing`, `end-to-end-flow`, `guided-intake`, `health-monitoring`, `inbound-processing`, `nfse-api-client`, `nfse-emission`, `nfse-signing`, `office-setup`, `panel-authentication`, `request-workflow`, `review-queue`, `sn-effective-rates`, `whatsapp-webhook`.
- Qualidade: `scripts/check.sh` roda ruff, mypy (estrito em `core`, `modules`, `database`) e pytest; 1350 testes passando e 7 pulados em 2026-12-10 (os pulados são a regressão RTC e testes manuais, que só rodam com flag) (inclui a suíte F3 de 33 mensagens, workers RQ reais, o roteiro de demonstração e as varreduras de auditoria).
- Comandos: `uv sync`, `scripts/check.sh`, `uv run alembic upgrade head`, `docker compose up -d --build`.
- Envio (etapa 9): `modules/delivery/service.py::send_to_client` é o único chamador do `WhatsAppClient` (guarda por teste AST); `review.service.send_message` cria a aprovação `approve_send` (snapshot: tipo, texto, hash do PDF) e a consome antes de chamar a Meta (no máximo uma vez); janela de 24 h pela última mensagem `in` da conversa; fora dela, só o template (sem PDF). Pergunta de `awaiting_info` pelo mesmo caminho.
- O que já funciona de ponta a ponta (com fakes, em `tests/integration/test_demo_flow.py`): login do gestor → cadastros → chave da IA do escritório → mensagem assinada no webhook → análise pela IA → fila de revisão (`awaiting_review`/`awaiting_info`/`needs_human`) → aprovação → emissão → DANFSe → envio pelo gestor → entrega/leitura → linha do tempo auditada. Nada é enviado ao cliente sem o clique do gestor. **Ainda não verificado com serviços reais:** emissão em Produção Restrita, envio pela Meta e o modelo real da Anthropic (os testes usam fakes; a recusa de chave inválida foi confirmada contra a API real).
- Todo trabalho novo segue o ciclo OpenSpec acima; ao concluir uma etapa, atualizar esta seção e o status.

**Status:** etapas 1 a 8 e 6b implementadas (a 7 arquivada em `openspec/changes/archive/2026-11-24-etapa-7-emissao`, falta o teste real em Produção Restrita; a 8 arquivada em `openspec/changes/archive/2026-11-27-etapa-8-danfse`; a 6b arquivada em `openspec/changes/archive/2026-11-30-etapa-6b-previa-rtc`, com os dados reais dos clientes pendentes — ponto 6 da seção 18); ajuste de escritório único aplicado (arquivado em `openspec/changes/archive/2026-11-24-mvp-escritorio-unico`) · etapa 9 (envio ao cliente) arquivada em `openspec/changes/archive/2026-11-30-etapa-9-envio-cliente`; falta definir/aprovar o template da Meta (ponto 4 da seção 18; hoje fora da janela de 24 h só o template sai, sem o PDF) · etapa 10 (fechamento: auditoria verificável, roteiro de demonstração automatizado, README) arquivada em `openspec/changes/archive/2026-11-30-etapa-10-fechamento`. **MVP completo no código;** falta a validação com serviços reais (emissão, Meta, Anthropic), o template da Meta e os dados reais para a prévia RTC. Depois do MVP: controles de LLMOps da IA (custo por tarefa, injeção de falhas, circuit breaker, golden set com CI, canary e rollback; mudança arquivada em 2026-12-10, CI do GitHub verde), cadastro de procuração e prontidão fiscal por cliente (mudança arquivada em 2026-12-01, informativa) e o plano `pos-mvp-escopo-ampliado` (apenas planejado, nenhuma tarefa iniciada). Fora do MVP e ainda inexistente: exportar/apagar dados de um cliente por script (LGPD, seção 11).

## 15. Convenções

- Código, nomes de variáveis e commits em inglês; textos de interface, mensagens e domínio fiscal em português (termos como `dps`, `nfse`, `danfse`, `competencia` podem ficar em português).
- Valores monetários sempre `Decimal`, nunca `float`. Arredondamento `ROUND_HALF_EVEN` só onde o leiaute exigir.
- Datas em UTC no banco; exibição em `America/Sao_Paulo`.
- Integrações externas sempre atrás de uma interface (`WhatsAppClient`, `NfseClient`, `DanfseClient`, `LLMProvider`, `DocumentStorage`, `CredentialStore`, `RtcCalculator`) com implementação fake para testes.
- Nenhum teste chama serviço externo real; testes contra Produção Restrita ficam em `tests/manual/` e rodam só com flag explícita.
- Funções de domínio puras e testáveis; I/O nas bordas.

---

## 16. Variáveis de ambiente (`.env.example`)

Espelha o `.env.example` do repositório.

```
APP_ENV=dev
DATABASE_URL=postgresql+psycopg://contabil:contabil@localhost:5432/contabil
REDIS_URL=redis://localhost:6379/0
SESSION_SECRET=                  # obrigatório fora de dev; gere com: python -c "import secrets;print(secrets.token_urlsafe(48))"

WHATSAPP_PHONE_NUMBER_ID=
WHATSAPP_ACCESS_TOKEN=
WHATSAPP_APP_SECRET=
WHATSAPP_VERIFY_TOKEN=
WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO=
MANAGER_NOTIFY_PHONE=            # opcional, só notificações internas

# IA: a chave da Claude API é do ESCRITÓRIO e é cadastrada no painel (Configurações → IA),
# não aqui. As variáveis abaixo são só valores padrão para novos tenants.
LLM_PROVIDER_DEFAULT=anthropic           # anthropic | openai | ollama
LLM_MODEL_PRIMARY_DEFAULT=claude-haiku-5-5
LLM_MODEL_FALLBACK_DEFAULT=claude-sonnet-5-5
LLM_CONFIDENCE_THRESHOLD=0.80
ANTHROPIC_API_KEY_DEV=                   # só para desenvolvimento/testes manuais; nunca em produção
LLM_MAX_TOKENS=4096                      # com folga: os tokens de raciocínio contam no limite
AI_GROUP_WINDOW_SECONDS=20               # mensagens seguidas do mesmo cliente dentro da janela viram 1 solicitação
CREDENTIAL_MASTER_KEY=                   # chave Fernet do cofre; gere com: python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
CREDENTIALS_DIR=/data/credentials        # cofre de segredos (chave da IA); montar como volume
STT_ENABLED=false                        # transcrição de áudio local (faster-whisper)

# Escritório único de teste (opcional; sem estes valores o bootstrap é ignorado)
OFFICE_NAME=
OFFICE_CNPJ=
OFFICE_GESTOR_NAME=Gestor
OFFICE_GESTOR_EMAIL=
OFFICE_GESTOR_PASSWORD=          # se vazio, uma senha aleatória é gerada e exibida uma única vez

NFSE_AMBIENTE=producao_restrita  # qualquer outro valor bloqueia a inicialização no MVP
NFSE_BASE_URL=                   # URL da Produção Restrita conforme manual vigente
NFSE_XSD_VERSION=1.01            # versão dos XSDs em resources/nfse/xsd/ (ver README da pasta)
CERTS_DIR=/run/secrets/certs

DANFSE_URL=                      # gerador DANFSe oficial; no compose o padrão é http://danfse:8080
DANFSE_TIMEOUT_SECONDS=30
RTC_SIMPLES_URL=                 # Calculadora RTC Simples; no compose o padrão é http://rtc-simples:8082 (vazio = prévia indisponível)
RTC_SIMPLES_PROFILE=offline               # offline | online
RTC_TIMEOUT_SECONDS=5
PROCURATION_STALE_DAYS=90        # verificação da procuração e-CAC mais antiga que isto gera alerta (prontidão)
AUTO_REPLIES_ENABLED=false       # chave geral do menu automático (exceção da regra 1); exige também a habilitação do escritório no painel
STORAGE_DIR=/data/documents
```

---

## 17. Resultado esperado do MVP (definição de pronto)

Roteiro de demonstração que deve funcionar do início ao fim:

1. Cliente cadastrado manda pelo WhatsApp: *"Bom dia, preciso de uma nota fiscal de R$ 1.500,00 referente ao serviço de pintura."*
2. **O cliente não recebe resposta automática ao pedido de nota** (com o menu automático ligado, só recebe o menu e as perguntas fixas de coleta, nunca dado fiscal).
3. Em até 30 s a solicitação aparece na fila do gestor como `awaiting_review`, com intenção, valor, perfil "Serviço de pintura", resumo, DPS válida e a **prévia informativa de CBS/IBS** da Calculadora RTC – Simples Nacional (com fundamentação legal e versão da calculadora).
4. Gestor confere, ajusta se precisar e aprova.
5. NFS-e é autorizada em Produção Restrita; XML e DANFSe ficam disponíveis no painel.
6. Gestor revisa o PDF, edita a mensagem e clica "Enviar ao cliente".
7. Cliente recebe a mensagem com o PDF; o painel mostra entregue/lido.
8. A linha do tempo da solicitação mostra cada passo com autor e horário.

Também deve funcionar:
- Pedido de declaração de faturamento → aparece na fila como `needs_human`, sem execução.
- Número desconhecido → aparece na fila, sem resposta.
- Pedido sem valor → `awaiting_info`, gestor vê os campos faltantes e um texto de pergunta sugerido.
- DPS rejeitada pela API → erro legível na fila, pedido pode ser corrigido e reaprovado.

Métricas de aceite:
- Acerto de intenção ≥ 90% na suíte de fixtures. _(suíte de 33 mensagens pronta; medir com o modelo real em `tests/manual/eval_intents.py`)_
- 0 envios ao cliente sem aprovação (garantido por `test_delivery.py`, `test_delivery_guard.py` e `test_demo_flow.py`).
- 0 emissões sem aprovação (garantido por `test_emission.py` e `test_demo_flow.py`).
- 100% das transições auditadas (garantido por `test_audit_completeness.py`).
- Roteiro desta seção executável de ponta a ponta com fakes: `tests/integration/test_demo_flow.py` (roteiro manual com serviços reais no `README.md`).

---

## 18. Pontos em aberto (confirmar com o responsável antes de implementar a etapa correspondente)

1. Credenciamento dos 5 clientes de teste na API NFS-e (Painel do Contribuinte) e quem assina: certificado do próprio cliente ou do escritório como procurador.
2. ~~Provedor de LLM~~ **Definido:** Claude API com a chave do próprio escritório (seção 8.6). Falta o escritório piloto criar a conta no console da Anthropic, gerar a chave e definir um limite de gasto mensal.
3. Se o gestor quer receber notificação no próprio WhatsApp a cada nova solicitação ou só pelo painel.
4. Texto do template da Meta para envio fora da janela de 24 h.
5. ~~Política para mensagens de áudio~~ **Definido e implementado (etapa 4):** áudio vai para `needs_human`; a interface `SpeechToText` existe só como declaração (implementação nula), sem transcrição nem download de mídia por ora.
6. **Pendente (adiado pelo responsável em 2026-11-27; a matriz `/panel/readiness/` mostra o que falta por cliente):** para cada cliente de teste, anexo do Simples, opção de apuração de IBS/CBS (no DAS ou regime regular) e cClassTrib/NBS de cada serviço — necessários para a prévia RTC. A etapa 6b pode ser implementada e testada com dados fictícios; sem esses dados, a prévia dos clientes reais fica `indisponivel` ou com o alerta de opção não informada.
7. ~~Qual tag da Calculadora RTC – Simples Nacional fixar~~ **Definido em 2026-11-27** (tags mais recentes publicadas; revisar se surgir tag nova até o início da 6b):
   - `receitafederal/calculadora-rtc-simples-nacional` → tag **`1.0.2`** (commit `f90b6525e6d5823e784baecfc6fef0ad2f04b74f`, 2026-11-18; MIT). Única outra tag: `0.0.6`.
   - A base offline é gerada pelos scripts Flyway do **outro** repositório `receitafederal/calculadora-rtc-regime-regular` (diretório `flyway/`, ADR001/ADR009 da calculadora) → tag **`1.7.3`** (commit `354241487cc78173aa4836084b4a29c4da29d353`, 2026-11-26; inclui `V0071` cálculo do Simples para NF-e/NFS-e e `V0074` vigências de NBS/indicador de operação). Fixar também como submodule (só os scripts são usados) e registrar as duas versões em `tax_calculations.versao_app`/`versao_base` via `GET /api/versao`.
