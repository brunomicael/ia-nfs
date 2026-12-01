# Design

## Context

Estado atual (ver CLAUDE.md seções 3, 9 e 14): escritório único (`core.tenancy.get_office`, mantido), emissão só em Produção Restrita (`NFSE_AMBIENTE`, `NFSE_BASE_URL` validados na inicialização), DPS 1.01 sem IBS/CBS, prévia RTC Simples informativa, `RegimeRegularRtcClient` declarado com `NotImplementedError`, intenções de faturamento/guia/parcelamento viram `needs_human`. Motivação em proposal.md.

## Goals / Non-Goals

**Goals:**
- Entregar cada item em fase independente, ordenada por risco crescente, cada uma arquivável e revertível por configuração.
- Preservar a garantia central: IA interpreta, software executa por regra explícita, gestor decide.

**Non-Goals:**
- Autonomia sem aprovação; cálculo tributário próprio; mudar o modelo de papéis; múltiplos escritórios, onboarding e billing (retirados do escopo; o escritório único permanece).

## Decisions

1. **Uma mudança guarda-chuva, cinco fases com portão.** Cada fase vira uma mudança OpenSpec própria na hora de implementar (`/opsx:propose` por fase), reaproveitando as specs deltas daqui. Ordem: A → B → C → D → E. *Alternativa:* uma mudança única gigante — rejeitada: sem como validar nem reverter por partes.
2. **Toda fase fica atrás de flag, desligada por padrão** (`FEATURE_RTC_REGIME_REGULAR`, `FEATURE_DPS_IBS_CBS`, `NFSE_PRODUCAO_HABILITADA`, `FEATURE_PGDAS`, `FEATURE_GUIDES`). Com a flag desligada o comportamento do MVP permanece idêntico, e os testes do MVP continuam passando.
3. **Regras invioláveis reescritas, não ignoradas.** Ao iniciar cada fase, o CLAUDE.md é atualizado antes do código: regra 3 passa a "produção só com habilitação explícita por cliente"; regras 8/9 passam a "nenhum número de CBS/IBS vem do LLM; só da calculadora oficial, e o gestor aprova o valor que entra na DPS". Regras 1, 2, 4, 5, 6, 7 permanecem.
4. **Fase B (IBS/CBS na DPS):** o grupo só é preenchido com dado da calculadora oficial para o cliente/competência e com o leiaute oficial vigente. Dependência a confirmar: o leiaute 1.01 fixado em `resources/nfse/xsd/` precisa conter os grupos (se não, adotar a versão oficial nova com hash fixado, mantendo a regra de cópia sem alteração). O snapshot de aprovação passa a incluir o grupo IBS/CBS e o hash do XML; editar depois invalida a aprovação (comportamento já existente).
5. **Fase A:** container `rtc-regime-regular` construído do submodule já fixado (`1.7.3`), imagem nossa, sem alterar o código da Receita; `RegimeRegularRtcClient` implementa a mesma interface `RtcCalculator`; o disparo escolhe a calculadora por `opcao_ibs_cbs`. Falha → `indisponivel`, sem bloquear (como hoje).
6. **Fase C (produção):** três travas combinadas — (a) `NFSE_PRODUCAO_HABILITADA=true` no ambiente; (b) campo `clients.emissao_producao_habilitada` (só gestor, auditado); (c) primeira emissão de cada cliente exige emissão prévia bem-sucedida em Produção Restrita e confirmação reforçada (digitar o CNPJ) na aprovação. `tpAmb` vem do ambiente efetivo da emissão, gravado em `nfse_emissions`. URL de produção só em configuração, nunca literal no código (a regra 7 e a validação por host continuam).
7. **Fases D e E (PGDAS-D, guias, parcelamentos):** integração por interface `FiscalGateway` (`IntegraContadorGateway` + `FakeGateway`), usando a API oficial autenticada com certificado do escritório e procuração e-CAC do cliente. Fluxo igual ao da NFS-e: IA só classifica a intenção → software monta a preparação a partir de dados cadastrados e das NFS-e emitidas → gestor revisa e aprova (`approve_declaration`, `approve_guide` em `approvals`) → worker transmite → resultado e recibo guardados em `documents` → envio do recibo/DAS ao cliente só por `send_to_client`. Receita bruta da declaração é somada das NFS-e `issued` do período, nunca informada pela IA; divergências bloqueiam a aprovação. Guia recalculada e parcelamento vêm do órgão, o sistema não recalcula valor. Novos estados e transições entram em `core/workflow` com auditoria.
8. **Intenções:** as três intenções passam a abrir fluxo próprio quando a flag da fase está ligada e o cliente tem procuração cadastrada; senão continuam `needs_human`.

## Risks / Trade-offs

- [Erro fiscal em produção é irreversível/oneroso] → travas combinadas da decisão 6, emissão de teste prévia, cancelamento pelo fluxo oficial documentado.
- [Integra Contador é pago e exige procuração] → fases D/E só começam com contrato e procuração de pelo menos um cliente piloto; testes só com fake e testes manuais com flag.
- [Leiaute com IBS/CBS pode mudar] → XSD fixado com hash, regressão com casos gravados (`tests/fiscal/`).
- [Escopo muito grande] → fases independentes, flags desligadas, uma mudança OpenSpec por fase.
- [Quebra do MVP] → suíte atual (1094 testes) deve continuar verde com todas as flags desligadas.

## Migration Plan

Migrações Alembic aditivas (a partir da `0007`), sem apagar colunas. Cada fase: atualizar CLAUDE.md → migração → código atrás de flag → testes → teste manual com serviço real → ligar flag no piloto. Rollback: desligar a flag; dados novos permanecem inertes. 

## Open Questions

- Valor, contrato e escopo exato do Integra Contador (serviços PGDASD e parcelamentos) e quem detém a procuração: confirmar antes da Fase D.
- Versão/prazo do leiaute com IBS/CBS e obrigatoriedade para optantes do Simples: confirmar antes da Fase B.

## Fontes oficiais a consultar (levantadas em 2026-12-01, a confirmar antes de implementar)

Resultado de busca na web; nada abaixo foi lido na íntegra nem validado. Versões e datas divergem entre páginas, então a versão vigente deve ser conferida no portal no momento de fixar.

**Leiaute com IBS/CBS (Fase B)**
- Documentação técnica (índice): https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica
- Seção RTC (leiautes e XSD com IBS/CBS): https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/rtc
- Seção Produção Restrita (pacote de XSD, ex.: `NFSe-ESQUEMAS_XSD-PRODREST-v1.01-20260727`): https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/producao-restrita
- NT 004 SE/CGNFS-e (novo layout RTC, v2.00): https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/rtc-producao-restrita-piloto/nt-004-se-cgnfse-novo-layout-rtc-v2-00-20251210.pdf
- NT 007 SE/CGNFS-e: https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/rtc/nt-007-se-cgnfse-v1-0.pdf
- NT 009 (fonte secundária, não oficial; indica que a DPS de produção segue no leiaute 1.01 e ignora campos novos — confirmar no portal): https://nfe.io/docs/release-notes/2026-11-nfse-leiaute-nt-009-simples-nacional/

**Procuração e-CAC e Integra Contador (Fases D e E)**
- Loja SERPRO (contratação e catálogo): https://loja.serpro.gov.br/en/integracontador
- Integra Parcelamento: https://www.serpro.gov.br/menu/noticias/noticias-2024/integra-parcelamento
- PGDAS-D no Integra Contador: https://www.contabeis.com.br/noticias/68360/serpro-e-rfb-ampliam-servicos-do-pgdas-d-no-integra-contador/
- Lacunas: documentos exigidos para a procuração, passo a passo de contratação e preço não foram confirmados (um blog de terceiros cita cobrança pós-paga por volume).
