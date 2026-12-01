# Proposal

## Why

O MVP (etapas 1–10, seção 14 do CLAUDE.md) validou o fluxo de NFS-e em Produção Restrita com um único escritório. A seção 3 listou seis itens (cinco seguem nesta mudança) como "Fora do escopo" para proteger o MVP; o responsável decidiu planejar todos eles como a fase seguinte (exceto múltiplos escritórios, retirado do escopo). Esta mudança é um **guarda-chuva de planejamento**: define requisitos, decisões e uma ordem de entrega em fases, para que cada fase possa ser implementada e validada separadamente.

## What Changes

Referência: CLAUDE.md seção 3 ("Fora do escopo"), seção 9.3/9.3.1 e F1–F11 (todas já entregues; nenhuma é removida).

- **Fase A — Calculadora RTC Regime Regular:** implementar `RegimeRegularRtcClient` (hoje só declarado com `NotImplementedError`), subir o container `rtc-regime-regular` e usá-lo para clientes com `opcao_ibs_cbs = regime_regular` na prévia.
- **Fase B — IBS/CBS na DPS:** usar o resultado da RTC para preencher os grupos de IBS/CBS da DPS, depois de revisão e aprovação do gestor. A prévia deixa de ser apenas informativa nesse caso. **BREAKING** em relação às regras 8 e 9 do CLAUDE.md e ao leiaute 1.01 (exige leiaute/XSD que contenha o grupo; ver design).
- **Fase C — Ambiente de produção da NFS-e:** permitir emissão em produção, com bloqueio por padrão, habilitação explícita por cliente e confirmação reforçada do gestor. **BREAKING** em relação à regra 3 (a URL de produção passa a existir no código, atrás de uma configuração explícita).
- **Fase D — Declaração de faturamento (PGDAS-D):** preparar a declaração mensal a partir das NFS-e emitidas e transmiti-la somente após aprovação do gestor, por integração oficial (e-CAC / Integra Contador).
- **Fase E — Guias e parcelamentos:** recalcular/emitir guia (DAS) e consultar/atualizar parcelamentos, também com aprovação do gestor.
- As intenções `declaracao_faturamento`, `recalcular_guia` e `atualizar_parcelamento` deixam de ir direto a `needs_human`: passam a gerar preparação (rascunho) quando a fase correspondente estiver habilitada.

Regras mantidas em todas as fases: nada é enviado ao cliente nem transmitido a órgão público sem aprovação do gestor; a IA nunca calcula tributo nem escolhe dados fiscais; toda ação é auditada; segredos fora de código, log e prompt.

## Capabilities

### New Capabilities
- `rtc-regime-regular`: cálculo de CBS/IBS para clientes do regime regular pela Calculadora RTC oficial, com cliente, container e regressão.
- `dps-ibs-cbs-groups`: preenchimento dos grupos de IBS/CBS da DPS a partir do cálculo oficial, com aprovação do gestor sobre o valor final.
- `nfse-production-environment`: emissão em produção com guardas (padrão desligado, habilitação por cliente, confirmação reforçada, emissão de teste prévia).
- `pgdas-declaration`: preparação, aprovação e transmissão da declaração de faturamento (PGDAS-D) por integração oficial.
- `tax-guides-installments`: recálculo/emissão de guias e consulta/atualização de parcelamentos com aprovação do gestor.

### Modified Capabilities
- `app-configuration`: `NFSE_AMBIENTE=producao` deixa de ser rejeitado, passando a exigir habilitação explícita.
- `nfse-api-client`: host de produção aceito somente com a habilitação de produção.
- `dps-generation`: DPS de produção (`tpAmb=1`) e grupo IBS/CBS opcional.
- `cbs-ibs-preview`: a prévia deixa de ser sempre sem efeito sobre a DPS quando a Fase B estiver ligada.
- `ai-extraction`: intenções de faturamento, guia e parcelamento passam a preparar trabalho quando habilitadas.

## Impact

- **Código:** `core/config.py`, `modules/nfse/*`, `modules/rtc/*`, `modules/requests/*`, `core/ai/*`, `modules/delivery/*`, novos módulos `modules/pgdas/` e `modules/guides/`.
- **Banco:** novas tabelas (declarações, guias, parcelamentos, habilitações por cliente); migrações a partir da `0007`.
- **Infra:** container `rtc-regime-regular`; credenciais de integração oficial.
- **Dependências externas:** SERPRO Integra Contador (contrato pago, procuração no e-CAC), emissor nacional em produção.
- **Documentação:** CLAUDE.md seções 2, 3, 9 e 14 precisam ser reescritas ao arquivar cada fase.

## Fora do escopo desta mudança

- Qualquer ação autônoma sem aprovação do gestor.
- Painel Next.js/SPA.
- Múltiplos escritórios em operação, billing e onboarding de escritórios (retirados do escopo; o MVP segue com escritório único).
- Estimar alíquotas ou apurar tributos por conta própria (só cálculo oficial ou dado cadastrado).
- Outros tributos além de Simples/CBS/IBS/DAS.
