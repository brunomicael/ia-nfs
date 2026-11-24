# Design

## Context

Estado atual: etapas 1 a 3 no código. `service_requests` nasce `received` (cliente autorizado) ou `needs_human`; `llm_calls`, `tenant_settings` (provedor, `llm_api_key_ref`, `llm_key_last4`, modelos, `llm_fallback_enabled`, `llm_monthly_token_cap`, `llm_confidence_threshold`) e `nfse_drafts` já existem; o bootstrap cria `tenant_settings` com os padrões `LLM_*_DEFAULT` e sem chave; `get_office` resolve o escritório fora do contexto de usuário; o worker RQ roda `process_inbound_message`. Ver `proposal.md` e CLAUDE.md seções 8 e 11.

Fatos da API do Claude confirmados na referência oficial (que mudam o que o CLAUDE.md sugeria):
- Em `claude-haiku-5-5` e `claude-sonnet-5-5`, `temperature`/`top_p`/`top_k` com valor diferente do padrão retornam **400**; "temperature baixa" não pode ser enviado.
- Esses modelos usam *thinking* adaptativo por padrão e os tokens de raciocínio contam em `max_tokens`; `effort` controla o gasto (padrão do Haiku 5.5 é `medium`).
- `tool_choice` forçado (`any`/`tool`) é 400 nesses modelos; assistant *prefill* é 400. Saída estruturada (`output_config.format` / `messages.parse(output_format=...)`) é o caminho para JSON garantido.
- `stop_reason` pode ser `refusal` ou `max_tokens`; o SDK já retenta 408/409/429/5xx com recuo (`max_retries`).
- A chave pode ser testada sem gastar tokens com `models.retrieve(<modelo>)`.

## Goals / Non-Goals

**Goals:** interpretação confiável e auditável; todo número e todo código fiscal vindo de código ou do cadastro; degradação segura (qualquer falha vira `needs_human`); BYOK com chave fora do banco.

**Non-Goals:** DPS/XSD, máquina de estados central, telas da fila, envio, áudio/mídia, outros provedores, *prompt caching*.

## Decisions

- **Sem tool-calling no modelo; "ferramentas" são funções de código.** A IA só devolve JSON estruturado. As cinco ferramentas do CLAUDE.md (`get_client_profile`, `get_invoice_profiles`, `prepare_nfse_draft`, `get_request_status`, `flag_for_manager`) viram um `ToolRouter` em `core/ai/tools.py`, uma lista fechada que o pipeline usa; um teste garante que não existe ferramenta de emissão/envio. Alternativa (loop de tool use): mais caro, mais lento e `tool_choice` forçado é 400 nos modelos escolhidos.
- **`LLMProvider` (Protocol)** em `core/ai/provider.py`: `extract(request) -> ProviderResult` (saída validada, tokens, latência, `stop_reason`) e `check_key(model)`. `AnthropicProvider` usa `client.messages.parse(output_format=Extraction, output_config={"effort": ...})`, `max_retries=3`, **sem** parâmetros de amostragem. O cliente SDK é injetado, o que permite testar com um cliente falso (o SDK 1.x usa `httpx2`, que o `respx` não intercepta). `FakeLLMProvider` roteiriza respostas e erros nos testes.
- **Esquema de saída `Extraction` (Pydantic, `extra="forbid"`)**: `intent` (Literal das 8 intenções), `service_profile_id` (str | None), `service_profile_hint` (str | None), `amount` como **string decimal** (`"1500.00"`, nunca float; convertida a `Decimal` no código), `description_extra`, `tomador.nome`, `competence` (`AAAA-MM` | None), `missing_fields`, `confidence` (0–1), `summary_for_manager`. O código revalida e tolera o esquema transformado pelo SDK.
- **Parâmetros de chamada:** `max_tokens` 4096 (`LLM_MAX_TOKENS`; o 1024 do CLAUDE.md truncaria com raciocínio), `effort: "low"` no primário e `"medium"` no escalonamento; `stop_reason` `max_tokens` ou `refusal` contam como falha da tentativa.
- **Escalonamento (no máximo 2 chamadas):** tentativa 1 no modelo primário; se a saída for inválida/truncada/recusada ou `confidence < limiar`, tentativa 2 no secundário (se `llm_fallback_enabled`; sem fallback, repete no primário só para saída inválida); persistindo, `needs_human`.
- **Valores:** parser determinístico `parse_brl_amounts(text) -> set[Decimal]` (`R$ 1.500,00`, `1500,00 reais`, `R$1500`, `1.500 reais`). Divergência = IA com valor fora do conjunto, ou IA sem valor e parser com valor → `needs_human` com alerta. Sem valor em nenhum dos dois → `awaiting_info` (`missing_fields=["amount"]`). Campos de tomador faltantes **não** bloqueiam (o tomador é opcional no pedido).
- **Perfil:** a IA recebe `[{id, nome, palavras_chave}]` e devolve um ID ou nulo. O código aceita o ID só se pertencer a um perfil **ativo do cliente**; sem ID válido, tenta casar por palavras-chave (normalizadas, sem acento) com o texto e o `service_profile_hint`; resultado único → usa; zero ou ambíguo → `needs_human` ("serviço sem perfil cadastrado").
- **Privacidade:** `redact_documents(text)` troca CPF/CNPJ (com ou sem máscara) por `[CPF]`/`[CNPJ]` antes do envio; `extract_documents(text)` devolve documentos com dígitos válidos, que o código usa no tomador do rascunho. Contexto enviado: textos (até 10 últimas mensagens da conversa, as do pedido em destaque), razão social do cliente e perfis. Nunca CNPJ do cliente, certificados ou histórico fiscal.
- **Agrupamento:** `AI_GROUP_WINDOW_SECONDS` (padrão 20) em vez de janela em Redis (o CLAUDE.md sugere Redis; manter na configuração evita estado extra e é equivalente para um escritório). Na entrada (`intake`), se houver solicitação `received` do mesmo cliente com a última mensagem dentro da janela, a nova mensagem é anexada em `message_ids`; senão, cria-se solicitação. Cada mensagem agenda `analyze_request(request_id)` com `enqueue_in(janela)`; o job só age se a solicitação ainda for `received` **e** a última mensagem tiver mais de uma janela (senão não faz nada, pois há um job posterior agendado). A tomada é atômica: `UPDATE ... SET status='processing' WHERE id=... AND status='received'`.
- **Destinos:** `emitir_nota_fiscal` completo → `nfse_drafts` (versão 1, `valor` Decimal, `profile_id`, descrição = `descricao_padrao` + extra, tomador, competência; `dps_xml` nulo; `validation_errors=["DPS ainda não gerada"]`) e `awaiting_review`. Esse status é **interino**: o ciclo de vida exige rascunho validado, mas a DPS só existe na etapa 6; a etapa 5 impedirá aprovar sem DPS válida (regra do F6). Demais casos conforme a spec.
- **Chave e cofre:** `CredentialStore` (Protocol) em `core/security/credentials.py` com `FileCredentialStore` (Fernet, chave mestra `CREDENTIAL_MASTER_KEY`, arquivos em `CREDENTIALS_DIR`, referência `llm/<tenant_id>/anthropic`) e `InMemoryCredentialStore` para testes. A etapa 7 reaproveita a interface para o certificado A1.
- **Configurações:** `modules/ai_settings/service.py` (ler/atualizar, testar chave via `models.retrieve`, consumo do mês, alertas calculados do estado: sem chave, última chamada com 401, limite atingido, ≥3 falhas seguidas). Rotas JSON `/settings/ai`, `/settings/ai/usage` e telas `/panel/settings/ai`, ambas só para `gestor`, com CSRF como no restante do painel; alertas aparecem na home do painel (sem tabela nova).
- **Auditoria:** cada chamada → `llm_calls` + `audit_logs` (ator `llm`, só modelo/tokens/status); cada decisão → `audit_logs` (ator `system`). Nenhuma chave nem texto bruto nos detalhes.
- **Áudio:** `SpeechToText` (Protocol) + `NullSpeechToText`; o pipeline não o usa ainda (áudio já é `needs_human` desde a etapa 3).
- **Avaliação F3:** o acerto ≥ 90% depende do modelo real e custa tokens; roda em `tests/manual/eval_intents.py` com `RUN_LLM_EVAL=1` e `ANTHROPIC_API_KEY_DEV`. O CI valida o formato das fixtures, o parser de valores, o casamento de perfil e o pipeline com o provedor falso.

## Risks / Trade-offs

- [Modelo erra a intenção] → confiança mínima, escalonamento e revisão obrigatória do gestor; nada é emitido ou enviado sem ele.
- [Janela de agrupamento atrasa o resultado] → padrão de 20 s; o roteiro de demonstração exige ≤ 30 s e inclui a janela e a chamada do modelo.
- [Valor por extenso ("mil e quinhentos") não é lido pelo parser] → divergência → `needs_human`; falso positivo seguro.
- [Máscara de CPF/CNPJ remove contexto] → o documento vem do parser de código; o nome do tomador continua com a IA.
- [Mudança de comportamento dos modelos novos (raciocínio, `effort`)] → parâmetros isolados em `AnthropicProvider`, sem amostragem, e testados com cliente falso.
- [Status `awaiting_review` sem DPS] → interino e documentado; a etapa 5 bloqueia a aprovação.

## Migration Plan

Sem migração de banco. Gerar `CREDENTIAL_MASTER_KEY` (Fernet) e montar `CREDENTIALS_DIR` como volume. Depois de subir, o gestor cadastra a chave em Configurações → IA. Rollback: remover a chave do cofre faz o sistema voltar a encaminhar tudo a `needs_human`.

## Open Questions

- Nenhuma que altere specs ou tarefas.
