# Tasks

## 1. Dependências, configuração e cofre

- [x] 1.1 Adicionar `anthropic` e `cryptography` ao `pyproject.toml` e as variáveis `CREDENTIAL_MASTER_KEY` (segredo), `CREDENTIALS_DIR`, `AI_GROUP_WINDOW_SECONDS` e `LLM_MAX_TOKENS` a `Settings`, `.env.example` e `docker-compose.yml` (volume do cofre); teste unitário de valores padrão e de mascaramento da chave mestra
- [x] 1.2 Implementar `CredentialStore` (`FileCredentialStore` com Fernet e `InMemoryCredentialStore`); testes: gravar/ler, arquivo sem texto claro, sem chave mestra falha sem criar arquivos, chave trocada falha, substituir e remover

## 2. Domínio puro da IA

- [x] 2.1 Implementar o esquema `Extraction` e o prompt do sistema em `core/ai/` (sem dados sensíveis, instruindo a escolher um ID existente ou nenhum); testes unitários de validação aceitando JSON válido e rejeitando intenção, confiança e competência inválidas
- [x] 2.2 Implementar `parse_brl_amounts` em `modules/requests/amounts.py`; testes unitários com `R$ 1.500,00`, `1500,00 reais`, `R$1500`, `1.500 reais`, múltiplos valores, datas e números que não são dinheiro
- [x] 2.3 Implementar `redact_documents`, `extract_documents` e validação de CPF (reaproveitando a de CNPJ) em `modules/requests/documents.py`; testes unitários com e sem máscara, dígitos inválidos e texto sem documento
- [x] 2.4 Implementar o casamento de perfil (`match_profile`) por ID validado e palavras-chave sem acento; testes unitários para ID válido, ID de outro cliente, único por palavra-chave, ambíguo e sem correspondência
- [x] 2.5 Implementar a função pura de decisão (`decide`) com a regra da spec (intenção, divergência de valor, perfil, falta de valor, confiança) e o `ToolRouter` com as cinco ferramentas; testes unitários de cada destino e de que nenhuma ferramenta de emissão/envio existe

## 3. Provedor, registro de chamadas e escalonamento

- [x] 3.1 Implementar `LLMProvider`, `AnthropicProvider` (parse com saída estruturada, `effort`, sem parâmetros de amostragem, tratamento de `refusal`/`max_tokens`/erros tipados) e `FakeLLMProvider`; testes com cliente SDK falso cobrindo sucesso, saída inválida, recusa, truncamento, 401, 429 e 5xx
- [x] 3.2 Implementar o registro em `llm_calls` e `audit_logs` (ator `llm`, sem chave nem texto bruto) e o escalonamento primário → secundário com limiar e fallback desligável; testes de integração para 1 e 2 chamadas, falha dupla e confiança baixa persistente
- [x] 3.3 Implementar o limite mensal de tokens e `monthly_usage` (por modelo, mês UTC); testes de integração com chamadas de meses diferentes e limite atingido

## 4. Pipeline de análise

- [x] 4.1 Alterar `modules/requests/intake.py` para anexar mensagens à solicitação `received` dentro da janela e agendar `analyze_request` com atraso (fila com `enqueue_in`, `FakeJobQueue` ajustada); testes: 3 mensagens seguidas em 1 solicitação, mensagem após a análise abre nova, remetente desconhecido não agenda
- [x] 4.2 Implementar `modules/requests/analysis.py` e o job `analyze_request`: tomada atômica, checagem de chave e limite, contexto mínimo com máscara, chamada, decisão, rascunho sem XML e `awaiting_review`/`awaiting_info`/`needs_human` com `extracted`, `confidence`, `missing_fields` e auditoria; testes de integração com `FakeLLMProvider` para cada cenário da spec, incluindo "IA não configurada", API indisponível e idempotência do job
- [x] 4.3 Declarar `SpeechToText` e `NullSpeechToText`; teste de que áudio continua `needs_human` e um teste ponta a ponta com `rq.SimpleWorker` executando a análise com provedor falso

## 5. Configurações de IA (API e painel)

- [x] 5.1 Implementar `modules/ai_settings/service.py` (ler, atualizar, testar chave com `models.retrieve`, salvar no cofre, alertas, consumo) e as rotas `GET/PUT /settings/ai` e `GET /settings/ai/usage` só para `gestor`; testes: chave válida e inválida, resposta sem a chave, 403 para operador, limiar inválido, consumo do mês
- [x] 5.2 Criar a tela "Configurações → Inteligência artificial" (chave, modelos, fallback, limite, limiar, consumo) e o banner de alertas na home do painel, com CSRF e mensagens em português; testes de painel (chave nunca reaparece, erro de chave inválida, alerta sem chave)

## 6. Fixtures F3, documentação e verificação final

- [x] 6.1 Criar `tests/fixtures/messages/` com 30+ mensagens e resultado esperado (intenção, valor, perfil) cobrindo todas as intenções, valores em formatos variados, tomador com CPF e serviços sem perfil, e o script `tests/manual/eval_intents.py` (`RUN_LLM_EVAL=1`, chave de desenvolvimento) que reporta o acerto de intenção; testes automáticos validam o formato das fixtures e o parser/casamento de perfil sobre elas
- [x] 6.2 Atualizar `README.md` (gerar `CREDENTIAL_MASTER_KEY`, cadastrar a chave, rodar a avaliação manual) e `CLAUDE.md` (estado atual e status); verificar na stack Docker: sem chave a solicitação vira `needs_human` "IA não configurada" e uma chave inválida é recusada pela API real da Anthropic sem salvar nada (o caminho com chave válida até `awaiting_review` é coberto por testes com provedor falso e pela avaliação manual `tests/manual/eval_intents.py`, que exige uma chave de desenvolvimento)
- [x] 6.3 Verificar as regras invioláveis tocadas (4: IA não escolhe código/alíquota; 5: ferramentas limitadas; 7: chave só no cofre e fora de log; 9: nenhum tributo calculado pela IA) e rodar `scripts/check.sh` e `openspec validate etapa-4-ia --strict`; fazer o commit em inglês com a suíte passando

## Workflow follow-up

- Arquivar a mudança (`/opsx:archive`) após a revisão.
