## Context

Já existem: `core/workflow/machine.py::transition` (único escritor de `status`, audita inclusive recusas), `core.audit.record`, eventos `llm_call`, `approval_recorded`, `nfse_emission_*`, `danfse_*`, `delivery_*`, `rtc_preview_recorded`, `certificate_registered`, cadastros e login auditados. Os testes atuais cobrem cada módulo isolado; `test_ai_e2e.py` cobre mensagem → análise com workers RQ reais, e `test_emission.py`/`test_delivery.py` cobrem emissão e envio em separado. Não há teste que encadeie tudo nem que varra a auditoria como um todo.

## Goals / Non-Goals

**Goals:** provar F10 e as métricas de aceite da seção 17; um roteiro executável que sirva de regressão; README suficiente para outra pessoa reproduzir.

**Non-Goals:** funcionalidade nova, telas, rotas, mudanças de modelo de dados, teste contra serviços reais (continuam em `tests/manual/`), exportar/apagar dados LGPD por script (segue fora desta etapa e registrado como pendência).

## Decisions

1. **Roteiro por funções de domínio, não por workers RQ.** O roteiro chama na ordem as mesmas funções que os jobs chamam (`process_inbound_message`, `analyze_request`, `review.approve`, `emit_nfse`, `generate_danfse`, `review.send_message`, `apply_status`) com fakes injetados, e as ações do gestor passam pela API/painel com `TestClient`. Workers RQ reais já têm testes próprios; encadeá-los aqui só acrescentaria lentidão e flutuação. Cada passo afirma estado, documentos e mensagens de saída.
2. **"Nada sai antes do clique"** é afirmado no roteiro: o `FakeWhatsAppClient` injetado deve ter zero chamadas até o passo de envio; os demais fakes registram o que receberam.
3. **Completude de auditoria por três varreduras:**
   - *Transições:* para todo par (origem, destino) da tabela de estados, `transition` gera exatamente uma entrada `state_transition` (`ok` ou `invalid_transition`) com o autor informado.
   - *Eventos do roteiro:* ao fim do caminho feliz, a linha do tempo contém, em ordem, recebimento, criação, chamada ao LLM, decisão da IA, aprovação, emissão, DANFSe e envio, cada uma com autor; e cada `llm_calls`/`approvals`/`documents`/mensagem de saída tem uma entrada de auditoria correspondente (contagem 1:1).
   - *Segredos:* nenhum `detalhes` contém a chave da IA, a senha do certificado, o token da Meta, o corpo da mensagem ou o conteúdo de XML/PDF (busca textual por marcadores plantados no ambiente do teste).
4. **Lacunas viram correção mínima.** Se uma varredura falhar, a correção é a chamada a `record(...)` que faltava (mais o texto em `_describe`, se aparecer na linha do tempo); nada além disso. Lacuna que exigiria mudança de comportamento para ser fechada é registrada como pendência, não implementada aqui.
5. **README orientado a quem nunca viu o projeto:** pré-requisitos, `git submodule update --init`, `.env`, `docker compose up`, bootstrap, seed, configuração da chave da IA, webhook da Meta, roteiro manual de demonstração em 8 passos (espelho da seção 17) e a lista dos testes reais pendentes com o comando de cada um.

## Risks / Trade-offs

- Roteiro com fakes não prova integração real → mitigado pelos testes manuais já existentes e listados no README; o roteiro é regressão de lógica, não aceite com a Receita/Meta/Anthropic.
- Varredura de segredos por busca textual só encontra o que foi plantado → plantar marcadores distintivos em todos os segredos conhecidos (chave da IA, senha do `.pfx`, token da Meta) e no corpo do texto/PDF.
- Chave de acesso e CNPJ de tomador em auditoria: a chave de acesso é dado público da nota e é permitida; CNPJ/CPF completo de tomador não deve aparecer (checado na varredura).

## Open Questions

- Exportar/apagar dados de um cliente por script (seção 11, LGPD) ainda não existe; decidir se vira etapa 11 ou fica fora do MVP.
