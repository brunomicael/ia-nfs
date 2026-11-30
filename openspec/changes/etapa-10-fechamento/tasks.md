# Tasks

## 1. Auditoria completa (F10)

- [x] 1.1 Criar `tests/integration/test_audit_completeness.py` com a varredura de transições: para todo par (origem, destino) de `core/workflow/states.py`, uma tentativa de `transition` gera exatamente uma entrada `state_transition` com o autor e o resultado esperados. Verificar rodando o teste; se falhar, corrigir só o registro de auditoria faltante em `core/workflow/machine.py`.
- [x] 1.2 No mesmo arquivo, varredura de correspondência 1:1: após o roteiro do caminho feliz (tarefa 2.1), cada linha de `llm_calls`, `approvals`, `documents` de emissão/DANFSe e mensagem de saída tem sua entrada de auditoria (`llm_call`, `approval_recorded`, `nfse_emission_*`/`danfse_generated`, `delivery_sent`). Verificar rodando o teste e listar na falha o que está sem registro; corrigir as lacunas com a mínima chamada a `record(...)` e o texto em `_describe`.
- [x] 1.3 Varredura de segredos: plantar marcadores (chave da IA, senha do `.pfx`, token da Meta, corpo da mensagem, trecho do XML e do PDF, CNPJ completo de tomador) e afirmar que nenhum `detalhes` de `audit_logs` os contém. Verificar rodando o teste; corrigir qualquer vazamento removendo o dado do `detalhes`.
- [x] 1.4 Cobrir os eventos de cadastros e configuração (cliente, contato, perfil, alíquotas do Simples, chave da IA, certificado, login) com um teste que afirma a entrada de auditoria de cada operação de escrita. Verificar rodando o teste e anotar como pendência qualquer escrita que só se feche mudando comportamento.

## 2. Roteiro de demonstração ponta a ponta

- [x] 2.1 Criar `tests/integration/test_demo_flow.py` com o ambiente de fakes (WhatsApp, LLM, API NFS-e com certificado de teste, DANFSe, RTC nulo) e o caminho feliz da seção 17 pelas funções de domínio e pelo painel/API do gestor, afirmando em cada passo estado, documentos e que o `FakeWhatsAppClient` tem zero chamadas antes do envio. Verificar rodando o teste.
- [x] 2.2 Acrescentar ao roteiro, ao fim do caminho feliz, a entrega e a leitura (`apply_status`) e a linha do tempo completa vista pelo gestor, com autor e horário. Verificar rodando o teste.
- [x] 2.3 Casos de exceção do roteiro: declaração de faturamento (`needs_human`), número desconhecido (`unknown_sender`), pedido sem valor (`awaiting_info` com pergunta sugerida e envio só por clique) e DPS rejeitada (`emission_error` → edição → `awaiting_review` → nova aprovação → `issued`). Verificar rodando o teste, incluindo que nada é enviado nos três primeiros.
- [x] 2.3b Tentativas diretas sem aprovação: `emit_nfse` sem `approve_emission` e `send_to_client` sem `approve_send` não transmitem, não mudam estado e deixam recusa auditada. Verificar rodando o teste.

## 3. Documentação e fechamento

- [x] 3.1 Reescrever a parte de setup do `README.md` para quem parte do zero (pré-requisitos, submodules, `.env`, `docker compose`, bootstrap, seed, chave da IA, webhook da Meta) e adicionar o roteiro manual de demonstração em 8 passos com a lista dos testes reais pendentes e o comando de cada um. Verificar executando os comandos de setup documentados em ambiente limpo (`docker compose config` e `scripts/check.sh`).
- [x] 3.2 Atualizar o `CLAUDE.md`: F10 concluída, status do MVP, métricas de aceite com a referência dos testes que as garantem, pontos em aberto restantes (template da Meta, teste real da emissão, dados reais para a prévia RTC, LGPD). Verificar relendo a seção 17 contra os testes.
- [x] 3.3 Rodar `scripts/check.sh` completo e registrar a contagem final de testes no `CLAUDE.md`.
