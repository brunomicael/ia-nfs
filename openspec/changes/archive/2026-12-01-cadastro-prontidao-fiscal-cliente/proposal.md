# Proposal

## Why

As fases de `pos-mvp-escopo-ampliado` dependem de dados por cliente que hoje não têm lugar no cadastro (procuração e-CAC) ou estão incompletos (ponto 6 do CLAUDE.md: anexo, opção IBS/CBS, `cAtivSN`/`cClassTrib`/NBS, alíquotas efetivas, credenciamento e certificado, ponto 1). Sem um cadastro verificável e um checklist de prontidão, o gestor não sabe quais clientes podem entrar em cada fase, e a validação com dados reais segue adiada. Esta mudança entrega essa base de dados, sem depender de contrato externo.

## What Changes

Referência: CLAUDE.md seção 7 (modelo de dados), seção 18 (pontos 1 e 6) e F4, F11; apoia as fases de `pos-mvp-escopo-ampliado`.

- Novo cadastro de **procuração e-CAC por cliente** (serviços outorgados, validade, situação, data e forma de verificação), sem guardar segredo.
- Novo **checklist de prontidão por cliente e por fase** (prévia RTC Simples, RTC Regime Regular, IBS/CBS na DPS, emissão em produção, declaração PGDAS-D, guias/parcelamentos), calculado a partir dos dados cadastrados, mostrando o que falta.
- Tela no painel (gestor) com o checklist por cliente e visão consolidada de todos os clientes.
- Registro das **versões de fonte oficial confirmadas** (leiaute/XSD, notas técnicas, documentação do Integra Contador) com data de verificação, para as fases só fixarem versões conferidas.
- Nenhuma emissão, transmissão ou envio muda de comportamento; o checklist é informativo e não bloqueia fluxos existentes.

## Capabilities

### New Capabilities
- `client-procuration`: cadastro e situação da procuração e-CAC de cada cliente para o escritório.
- `client-readiness`: checklist calculado de prontidão por cliente e fase, com visão consolidada.

### Modified Capabilities
- `client-registry`: o cadastro do cliente passa a incluir a procuração e a seção de prontidão no painel.

## Impact

- **Código:** `modules/clients/` (ou novo `modules/readiness/`), `apps/api/routers/clients.py`, `apps/panel/` (seção e página de prontidão), `scripts/seed.py` (dados fictícios).
- **Banco:** nova tabela `client_procurations` e tabela `official_source_checks`; migração `0007`.
- **Dependências:** nenhuma externa; não chama Receita, SERPRO nem NFS-e.
- **Documentação:** README e CLAUDE.md (seção 7 e ponto 1/6 da seção 18).

## Fora do escopo desta mudança

- Obter ou criar a procuração no e-CAC, ou contratar o Integra Contador (ações externas).
- Consultar a situação da procuração em serviço oficial (fase futura; aqui o registro é manual, auditado).
- Bloquear emissão, aprovação ou envio com base no checklist.
- Estimar alíquotas ou preencher dados fiscais automaticamente (a IA não participa).
- Multi-tenant.
