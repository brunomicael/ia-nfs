# Guia de estudo do sistema (contabil-ai)

Para quem precisa entender o sistema inteiro. Tamanho aproximado: ~7 mil linhas de código em `core`, `modules`,
`apps` e `database`, 83 arquivos de teste e 13 mudanças OpenSpec arquivadas. Ordem sugerida: **ideia → fluxo →
peças → regras → testes**. Todo caminho abaixo existe no repositório.

---

## 1. A ideia em uma frase

Cliente pede nota fiscal pelo WhatsApp → **a IA só interpreta** → **o software prepara a DPS com regras
explícitas** → **o gestor revisa e aprova** → emite em Produção Restrita → gera o PDF (DANFSe) → **o gestor
envia ao cliente**.

Regras que explicam quase todas as decisões de projeto (`CLAUDE.md`, seção 2):

1. Nada vai ao cliente sem ação do gestor (`modules/delivery/send_to_client`).
2. Nenhuma NFS-e sai sem aprovação.
3. Só Produção Restrita no MVP.
4. A IA nunca escolhe código de serviço, NBS, alíquota ou retenção (vêm do `invoice_profile`).
5. A IA só chama as ferramentas permitidas (`core/ai/tools.py`).
6. Toda ação é auditada (`audit_logs`).
7. Segredos fora de código, log e prompt.
8–9. A prévia de CBS/IBS é informativa e nunca vem do LLM.

---

## 2. O caminho de uma mensagem (leia nesta ordem)

| Passo | O que acontece | Onde ler |
|---|---|---|
| 1 | Meta chama o webhook; assinatura validada; mensagem gravada (idempotente); job enfileirado | `apps/api/routers/whatsapp.py`, `modules/whatsapp/{signature,parser,ingestion,dedup,queue}.py` |
| 2 | Worker identifica o cliente pelo telefone e cria a `service_request` | `apps/worker/jobs.py::process_inbound_message`, `modules/requests/intake.py` |
| 3 | Mensagens em sequência são agrupadas numa solicitação (janela `AI_GROUP_WINDOW_SECONDS`) | `modules/requests/intake.py` |
| 4 | Análise: contexto mínimo → LLM com saída estruturada → regras determinísticas | `modules/requests/analysis.py`, `core/ai/{provider,calls,schemas,prompts,tools}.py` |
| 5 | Decisão (tabela pura): `awaiting_review`, `awaiting_info` ou `needs_human` | `modules/requests/decision.py`, `amounts.py`, `profiles.py` |
| 6 | Rascunho + DPS (XML) montada e validada contra o XSD oficial | `modules/nfse/{drafts,dps_input,dps_builder,fiscal_mapping,xsd_validator,numbering}.py` |
| 7 | Prévia CBS/IBS (job assíncrono, não bloqueia) | `modules/rtc/`, `modules/sn_rates/`, job `compute_rtc_preview` |
| 8 | Gestor revisa no painel, edita, aprova ou rejeita | `apps/panel/queue.py`, `modules/review/service.py` |
| 9 | Aprovação guarda um *snapshot*; job de emissão assina e transmite | `modules/review/service.py::approve`, `modules/nfse/{emission,signer,certificates,http_client,response_handler}.py` |
| 10 | DANFSe (PDF) gerado pelo container oficial | `modules/danfse/`, job `generate_danfse` |
| 11 | Gestor envia ao cliente; janela de 24 h ou template | `modules/delivery/service.py::send_to_client` |
| 12 | Entrega/leitura voltam por webhook e atualizam `delivery_status` | `modules/whatsapp/ingestion.py` |

Tudo isso está encenado de ponta a ponta, com fakes, em `tests/integration/test_demo_flow.py`. **Comece
lendo esse teste:** é o roteiro do sistema em código.

---

## 3. O ciclo de vida (a espinha dorsal)

Arquivo: `core/workflow/states.py` (44 linhas) e `core/workflow/machine.py` (57 linhas).

```
received → processing → needs_human            (só sai por cancelamento)
                      → awaiting_info → awaiting_review
                      → awaiting_review → rejected
                                        → approved_emission → blocked_credentialing ↔ approved_emission
                                                            → emission_error → awaiting_review
                                                            → issued → ready_to_send → sent
cancelled: de qualquer estado não final
```

Ideias para fixar:
- **Só `transition()` muda `status`.** Um teste impede escrever `status` fora de `core/workflow`.
- Toda transição é auditada, inclusive as **recusadas** (`resultado="invalid_transition"`), com trava de linha.
- `needs_human` é um beco: o gestor trata manualmente ou cancela.

---

## 4. Mapa dos diretórios

```
core/        regras transversais, sem negócio fiscal
  ai/          provider (Anthropic/Fake), schemas, prompts, tools, calls (escalonamento Haiku→Sonnet)
  audit/       record(): único jeito de gravar auditoria
  security/    senhas (Argon2), CSRF, papéis, CredentialStore (cofre Fernet)
  workflow/    estados e máquina de estados
  config.py    Settings (variáveis de ambiente)
  tenancy.py   get_office(): o escritório único
modules/     regras de negócio, por assunto
  whatsapp/ requests/ nfse/ danfse/ rtc/ sn_rates/ delivery/ review/ clients/ ai_settings/
  documents/ procuration/ readiness/
apps/        bordas (HTTP e fila)
  api/         FastAPI: routers/ (JSON) e deps/
  panel/       telas Jinja2 + HTMX (gestor/operador)
  worker/      RQ: jobs.py
database/    modelos SQLAlchemy (tables.py), sessão, migrações Alembic (0001–0007)
scripts/     bootstrap_office, seed, register_certificate, check.sh, build_rtc_simples.sh
resources/nfse/xsd/   XSDs oficiais fixados (com hash)
government/  submódulos da Receita (DANFSe, calculadoras RTC)
openspec/    specs vigentes (specs/) e histórico de mudanças (changes/archive/)
tests/       unit/ (sem serviços), integration/ (Postgres+Redis), fixtures/, manual/ (serviços reais)
```

Princípio de arquitetura (`CLAUDE.md`, seção 15): **toda integração externa fica atrás de uma interface com
uma implementação fake** (`WhatsAppClient`, `NfseClient`, `DanfseClient`, `LLMProvider`, `RtcCalculator`,
`DocumentStorage`, `CredentialStore`). Funções de domínio são puras; I/O fica nas bordas.

---

## 5. Banco de dados

Leia `database/models/tables.py` (343 linhas) com `CLAUDE.md` seção 7 ao lado. 21 tabelas, todas com `id`,
`tenant_id`, `created_at`, `updated_at`.

Grupos:
- **Cadastro:** `tenants`, `tenant_settings`, `users`, `clients`, `client_contacts`, `invoice_profiles`,
  `client_credentials`, `sn_aliquotas_efetivas`, `client_procurations`, `official_source_checks`.
- **Conversa:** `conversations`, `messages` (`wa_message_id` único = idempotência).
- **Solicitação e fiscal:** `service_requests`, `nfse_drafts` (versionado), `dps_sequences`, `nfse_emissions`,
  `tax_calculations`, `documents` (com SHA-256).
- **Controle:** `approvals` (com `payload_snapshot`), `audit_logs`, `llm_calls`.

Coisas que surpreendem:
- **Aprovação = snapshot.** Se o rascunho mudar depois de aprovado, a aprovação perde a validade
  (`review.service.approval_still_valid`).
- Clientes e perfis são **desativados**, nunca apagados.
- Dinheiro é `Decimal`/`Numeric(14,2)`, nunca `float`.
- Domínios fechados por `CHECK` (papel, estados de entrega, tipo de documento etc.).

---

## 6. Os cinco subsistemas que mais valem estudo

**a) IA (`core/ai`, `modules/requests`)**
- O LLM devolve JSON validado por Pydantic (`Extraction`). Falhou a validação: 1 nova tentativa, depois `needs_human`.
- `amount` é extraído pelo LLM **e** reconferido por regex (`amounts.py`); divergência → `needs_human`.
- O LLM recebe só o necessário (CPF/CNPJ mascarados) e escolhe **um ID de perfil existente ou nenhum**.
- Chave da Claude API é do **escritório** (BYOK), guardada no cofre; sem chave → `needs_human` "IA não configurada".
- Modelos nunca fixos no código; sem `temperature`/`top_p`/`top_k` nos modelos 5.5.

**b) DPS e validação (`modules/nfse`)**
- `DpsInput` junta cliente + perfil + rascunho (nada da IA) → `dps_builder` monta o XML (leiaute 1.01,
  `tpAmb=2`, sem IBS/CBS) → `xsd_validator` valida offline com lxml.
- Numeração por cliente e série com trava (`dps_sequences`); número só é alocado quando a DPS passa nas checagens.
- `fiscal_mapping.py` contém **suposições** (`opSimpNac`, `regApTribSN` etc.) que só a API real confirma.

**c) Emissão (`modules/nfse/emission.py`)**
- Exige `approved_emission` + aprovação não usada e ainda válida; consulta se a DPS já foi autorizada antes de enviar
  (idempotência); assina (XMLDSig) só o XML cujo hash foi aprovado; mTLS com o certificado A1.
- Resultados: autorizada → `issued`; rejeitada → `emission_error`; indisponível → RQ repete (30 s/2 min/5 min);
  sem URL ou certificado → `blocked_credentialing`.
- O leitor da resposta da API (`response_handler.py`) é **tolerante** porque o formato real não foi verificado.

**d) Envio (`modules/delivery`)**
- `send_to_client` é o **único** chamador do WhatsApp para cliente (teste AST garante).
- Cria aprovação `approve_send`, consome antes de chamar a Meta; janela de 24 h; fora dela, só o template, sem PDF.
- Veja `tests/integration/test_delivery_guard.py`.

**e) Prévia CBS/IBS e prontidão**
- `modules/rtc`: entrada montada só de dados cadastrados (`input_builder` puro); falha nunca bloqueia.
- `modules/readiness`: checklist **calculado na hora**; nenhum fluxo fiscal pode importá-lo (teste estático).

---

## 7. Painel e API

- Painel: `apps/panel/` com templates em `apps/panel/templates/` (`queue.html`, `request_detail.html`,
  `client_detail.html`, `readiness.html`...). HTMX local, sem SPA.
- Papéis: `gestor` (aprova, envia, cadastros) e `operador` (vê e edita rascunhos).
- API JSON: `apps/api/routers/`. Tabela completa de endpoints em `CLAUDE.md`, seção 12.
- Segurança: sessão em cookie assinado, CSRF (campo no formulário, cabeçalho `X-CSRF-Token` na API),
  Argon2, mesma mensagem para e-mail inexistente e senha errada.

---

## 8. Como estudar (roteiro de 5 sessões)

1. **Visão geral (1–2 h):** `CLAUDE.md` seções 1, 2, 5, 10; depois `tests/integration/test_demo_flow.py`.
2. **Entrada (2 h):** webhook → `ingestion` → `intake` → `analysis`. Rode `tests/fixtures/whatsapp/` mentalmente.
3. **Fiscal (3 h):** `drafts` → `dps_builder` → `xsd_validator` → `emission` → `signer`. Abra a DPS de
   referência em `tests/fixtures/nfse/` e compare com o XML gerado.
4. **Revisão e envio (2 h):** `modules/review/service.py` (o maior arquivo, 847 linhas; leia `approve`,
   `build_snapshot`, `send_message`) e `modules/delivery/service.py`.
5. **Garantias (2 h):** `tests/integration/test_audit_completeness.py`, `test_delivery_guard.py`,
   `tests/unit/test_rtc_boundaries.py`, `tests/unit/test_readiness_boundaries.py`. São os testes que *provam* as regras invioláveis.

Como cada peça foi pensada: leia a **spec** (`openspec/specs/<capacidade>/spec.md`) antes do código. Para o
porquê histórico, `openspec/changes/archive/<etapa>/{proposal,design}.md`.

---

## 9. Experimentos para aprender mexendo

```bash
docker compose up -d postgres redis
uv sync && uv run alembic upgrade head
SEED_PASSWORD=teste uv run python -m scripts.seed          # APP_ENV=dev
scripts/check.sh                                          # ruff + mypy + pytest
uv run pytest tests/integration/test_demo_flow.py -q -s   # o roteiro completo
```

Exercícios (cada um ensina uma garantia):
1. Tente mudar `status` direto num serviço e veja o teste de `core/workflow` falhar.
2. Edite o valor de um rascunho já aprovado e observe a aprovação perder a validade.
3. Em `tests/integration/test_delivery_guard.py`, adicione uma chamada de envio fora de `modules/delivery` e veja o teste reprovar.
4. Em `fiscal_mapping.py`, troque uma suposição e veja a DPS mudar (e o XSD reclamar, se inválida).
5. Rode `/panel/readiness/` com o seed e relacione cada ✗ ao dado cadastrado que falta.

---

## 10. O que ainda **não** foi verificado com serviços reais

Emissão em Produção Restrita, envio pela Meta, modelo real da Anthropic na suíte de 33 mensagens, DANFSe de
uma nota real. Os testes usam fakes. Lista de pendências para iniciar os testes: ver o histórico da conversa ou
`CLAUDE.md` seção 18.

## 11. Plano futuro (só planejado)

`openspec/changes/pos-mvp-escopo-ampliado/`: RTC Regime Regular, IBS/CBS na DPS, produção, PGDAS-D e guias.
Nada implementado; leia `design.md` para entender as travas previstas.
