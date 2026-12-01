# Tasks

Cada fase é implementada como sua própria mudança OpenSpec reaproveitando estas deltas; as flags nascem desligadas e a suíte atual deve passar com todas desligadas.

## 1. Fase 0 — Preparação comum

- [ ] 1.1 Adicionar as flags (`FEATURE_RTC_REGIME_REGULAR`, `FEATURE_DPS_IBS_CBS`, `NFSE_PRODUCAO_HABILITADA`, `FEATURE_PGDAS`, `FEATURE_GUIDES`) em `core/config.py` e `.env.example`, padrão desligadas. Verificar: teste unitário de defaults e `scripts/check.sh` verde.
- [ ] 1.2 Reescrever no CLAUDE.md as regras 3, 8 e 9 e a seção 3 conforme design (decisão 3), antes de qualquer código das fases B e C. Verificar: revisão do responsável.

## 2. Fase A — RTC Regime Regular

- [ ] 2.1 Imagem/serviço `rtc-regime-regular` no compose a partir do submodule `1.7.3` sem modificá-lo, com healthcheck. Verificar: `docker compose up` saudável.
- [ ] 2.2 Implementar `RegimeRegularRtcClient` e seleção por `opcao_ibs_cbs` em `modules/rtc`. Verificar: testes com `respx` e fake, incluindo falha sem bloqueio.
- [ ] 2.3 Casos de regressão em `tests/fiscal/rtc_regression/` (mín. 5) com flag `RUN_RTC_REGRESSION=1`. Verificar: execução contra o container.
- [ ] 2.4 Verificar as regras invioláveis: IA não importa `modules/rtc`; prévia não altera a DPS (flag B desligada). Verificar: testes estáticos existentes ampliados.

## 3. Fase B — IBS/CBS na DPS

- [ ] 3.1 Confirmar, nas fontes listadas no design.md, o leiaute/XSD oficial vigente com os grupos IBS/CBS e se a DPS de produção já o exige, fixar com hash em `resources/nfse/xsd/` e documentar. Verificar: `MANIFEST.sha256` e README atualizados.
- [ ] 3.2 Montar o grupo no builder só a partir do cálculo `ok` da versão do rascunho. Verificar: testes de DPS com e sem cálculo, validação XSD.
- [ ] 3.3 Incluir o grupo e o hash no snapshot de aprovação e invalidar na edição. Verificar: teste de aprovação invalidada.
- [ ] 3.4 Teste: nenhum valor de CBS/IBS vem de `core/ai`. Verificar: teste estático.

## 4. Fase C — Produção da NFS-e

- [ ] 4.1 Migração e campo `clients.emissao_producao_habilitada` com ação de gestor auditada (API e painel). Verificar: testes de papel e auditoria.
- [ ] 4.2 Validação de configuração (`NFSE_AMBIENTE=producao` exige habilitação; URL só por configuração). Verificar: testes de inicialização.
- [ ] 4.3 `tpAmb` efetivo na DPS e em `nfse_emissions`; recusa de incoerência. Verificar: testes de DPS e emissão.
- [ ] 4.4 Confirmação reforçada (CNPJ digitado) e exigência de emissão restrita prévia. Verificar: testes de aprovação recusada.
- [ ] 4.5 Teste manual real em `tests/manual/` com flag, com cliente piloto. Verificar: resultado registrado no README.

## 5. Fase D — PGDAS-D

- [ ] 5.1 Contratar o Integra Contador na Loja SERPRO, confirmar preço e documentos da procuração e-CAC e obter a procuração do piloto (pendência externa, ver fontes no design.md); criar `FiscalGateway` e `FakeGateway`. Verificar: testes com fake.
- [ ] 5.2 Migração e modelos de declaração; estados, transições e aprovação `approve_declaration` em `core/workflow`. Verificar: teste de auditoria de todo par de estados.
- [ ] 5.3 Preparação da declaração a partir das NFS-e `issued`, com bloqueio por divergência. Verificar: testes de soma e divergência.
- [ ] 5.4 Transmissão por job somente com aprovação válida; recibo em `documents`. Verificar: teste "sem aprovação nada transmite".
- [ ] 5.5 Intenção `declaracao_faturamento` abre o fluxo com a flag e procuração. Verificar: suíte F3 ampliada.

## 6. Fase E — Guias e parcelamentos

- [ ] 6.1 Obter guia (DAS) pelo gateway, sem cálculo local. Verificar: teste que garante ausência de cálculo de valor no código.
- [ ] 6.2 Consulta e atualização de parcelamento com aprovação do gestor. Verificar: testes de aprovação e recusa.
- [ ] 6.3 Envio de guia/comprovante apenas por `send_to_client`. Verificar: `test_delivery_guard` ampliado.
- [ ] 6.4 Intenções `recalcular_guia` e `atualizar_parcelamento` abrem o fluxo com a flag. Verificar: suíte F3 ampliada.

## 7. Fechamento

- [ ] 7.1 Roteiro ponta a ponta com fakes cobrindo cada fase, em `tests/integration/`. Verificar: teste passa.
- [ ] 7.2 Atualizar CLAUDE.md (seções 2, 3, 9, 14) e README, e rodar `scripts/check.sh`. Verificar: ruff, mypy e pytest verdes.

## Workflow follow-up

- Cada fase deve ser arquivada com `/opsx:archive` ao concluir, sincronizando as specs.
