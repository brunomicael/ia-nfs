# Design

## Context

`clients` já tem `anexo_simples` e `opcao_ibs_cbs`; `invoice_profiles` tem `nbs`, `c_ativ_sn`, `c_class_trib`; `sn_aliquotas_efetivas` guarda alíquotas por competência; `client_credentials` guarda a referência do certificado A1. Falta a procuração e falta uma visão que cruze tudo isso. Ver proposal.md.

## Goals / Non-Goals

**Goals:** um lugar único para dados de prontidão; checklist determinístico e explicável; trilha de auditoria; só leitura sobre os fluxos fiscais.
**Non-Goals:** integração com e-CAC/SERPRO; qualquer decisão automática baseada no checklist.

## Decisions

1. **Checklist calculado, não armazenado.** Função pura recebe cliente, perfis, alíquotas, credencial e procuração e devolve, por fase, a lista de critérios com `ok`/`faltando` e o motivo. *Alternativa:* guardar o resultado — rejeitada, ficaria desatualizado.
2. **Critérios por fase** (todos sobre dado cadastrado):
   - RTC Simples: regime simples, anexo, opção IBS/CBS informada, perfil ativo com NBS/`cAtivSN`/`cClassTrib`, alíquotas efetivas da competência corrente.
   - RTC Regime Regular: `opcao_ibs_cbs = regime_regular`, perfil com NBS/`cClassTrib`.
   - IBS/CBS na DPS: tudo da fase de prévia correspondente + fonte do leiaute confirmada (decisão 4).
   - Produção: credencial A1 ativa e não vencida, habilitação do cliente (quando existir), ao menos uma emissão `issued` em Produção Restrita.
   - PGDAS-D / guias: procuração `ativa`, não vencida, cobrindo o serviço, certificado do escritório disponível.
3. **Procuração:** tabela `client_procurations` (`client_id`, `servicos[]`, `validade`, `situacao` ∈ `pendente|ativa|revogada|expirada`, `verificada_em`, `forma_verificacao` ∈ `manual|consulta_oficial`, `observacao`). Só o gestor edita; toda alteração é auditada; `expirada` é derivada da validade na leitura. Sem arquivo nem segredo.
4. **Fontes oficiais confirmadas:** tabela `official_source_checks` (`assunto`, `url`, `versao`, `data_publicacao`, `verificado_em`, `verificado_por`, `observacao`). O critério "fonte do leiaute confirmada" exige um registro recente para o assunto. Parte do levantamento já está em `openspec/changes/pos-mvp-escopo-ampliado/design.md` (a confirmar).
5. **Superfície:** `GET /clients/{id}/readiness` e `GET /readiness` (JSON, gestor), mais seção no detalhe do cliente e página `/panel/readiness` (matriz cliente × fase).
6. **Sem acoplamento:** o módulo só lê; um teste estático garante que `core/ai`, `modules/nfse` e `modules/delivery` não o importam.

## Risks / Trade-offs

- [Checklist dar falsa segurança] → texto fixo "prontidão de cadastro, não garante aceitação pelo órgão"; procuração `manual` é rotulada como não verificada oficialmente.
- [Critérios mudarem com as fases] → critérios em um único módulo com testes por fase.
- [Dado de procuração desatualizado] → `validade` e `verificada_em` visíveis; alerta quando verificada há mais de 90 dias (valor configurável).

## Migration Plan

Migração `0007` aditiva (duas tabelas). Rollback: `downgrade` remove as tabelas; nada mais depende delas.

## Open Questions

- Quais serviços exatos a procuração deve listar (nomes do Integra Contador): definir ao concluir a contratação; o campo é texto livre validado por lista configurável.
