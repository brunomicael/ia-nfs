## Why

As etapas 1 a 9 entregaram cada peça do fluxo, mas ninguém prova ainda que as peças funcionam **juntas** nem que a regra 6 (toda ação é auditada) vale de ponta a ponta. A definição de pronto (CLAUDE.md seção 17) pede: roteiro de demonstração completo, "100% das transições auditadas", "0 envios/0 emissões sem aprovação" e um README que permita a outra pessoa subir o MVP. F10 segue com um critério em aberto.

## What Changes

- **Auditoria verificável (F10):** testes que percorrem cada transição possível, cada chamada ao LLM, aprovação, emissão, DANFSe e envio e exigem uma entrada em `audit_logs` com autor e sem segredos/corpos. Qualquer lacuna encontrada é corrigida com a mínima mudança no código de auditoria (sem funcionalidade nova).
- **Roteiro ponta a ponta automatizado** (seção 17) com fakes para WhatsApp, LLM, API NFS-e, DANFSe e RTC: o caminho feliz (mensagem → `awaiting_review` → aprovação → emissão → DANFSe → envio → entregue/lido) e os casos `needs_human` (fora do escopo e número desconhecido), `awaiting_info` e DPS rejeitada (`emission_error` → corrigir → reaprovar), sempre afirmando que nada sai ao cliente antes do clique do gestor.
- **README** com setup do zero e roteiro manual de demonstração (inclui os testes reais pendentes: Produção Restrita, Meta e Anthropic).
- **CLAUDE.md** final: F10 marcada, status do MVP, pontos em aberto atualizados.

## Capabilities

### New Capabilities
- `audit-trail`: regras verificáveis do que é auditado, por quem e o que nunca entra no registro.
- `end-to-end-flow`: comportamento do fluxo completo e dos casos de exceção do roteiro de demonstração.

### Modified Capabilities
(nenhuma)

## Impact

- Código de produção: só correções pontuais de auditoria, se os testes revelarem lacunas.
- Testes novos: `tests/integration/test_audit_completeness.py`, `tests/integration/test_demo_flow.py`.
- Documentação: `README.md`, `CLAUDE.md`.
- Sem migração, sem nova dependência, sem nova rota.
