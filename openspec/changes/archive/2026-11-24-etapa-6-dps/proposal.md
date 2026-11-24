# Proposal

## Why

O sistema já interpreta o pedido e cria um rascunho de NFS-e, mas o rascunho não tem **DPS** (a Declaração de Prestação de Serviços que a API Nacional recebe), então a aprovação do gestor está sempre bloqueada. A **Etapa 6 — DPS** (CLAUDE.md, seção 14; F5) monta a DPS a partir de dados cadastrados, valida contra os XSDs oficiais e dá ao gestor e ao operador a edição do rascunho, com revalidação, de modo que a aprovação passe a ser possível quando a DPS é válida. Também fecha a lacuna deixada de propósito na etapa 4 (`awaiting_review` com rascunho sem XML).

## What Changes

- **Gerador da DPS** (`modules/nfse`, função pura): monta o XML não assinado no leiaute **1.01** da NFS-e Nacional a partir do cliente (prestador), do perfil de nota (código de serviço, NBS, retenção, alíquota) e do rascunho (valor, descrição, tomador, competência). Nenhum dado fiscal vem da IA; o ambiente é sempre homologação (`tpAmb=2`).
- **Numeração da DPS** por cliente (série e número), alocada com trava para evitar duplicidade, estável entre as edições do mesmo pedido (migração `0004`).
- **XSDs oficiais** fixados em `resources/nfse/xsd/1.01/` (pacote de 09/02/2026, com origem e hash registrados) e validação com `lxml`; erros do XSD e das regras de negócio traduzidos em mensagens legíveis em português, por campo.
- **Rascunho com DPS desde a análise**: o rascunho criado pela IA passa a receber a DPS e a validação na hora; a aprovação do gestor fica habilitada quando a DPS é válida.
- **Edição do rascunho** (`PATCH /requests/{id}/draft` e tela no detalhe): valor, descrição, tomador (nome e documento), competência e perfil (entre os do cliente). Cada edição cria uma **nova versão** do rascunho, regenera e revalida a DPS, é auditada, e pode levar `awaiting_info`/`emission_error` a `awaiting_review` quando a DPS fica válida.
- Detalhe da solicitação mostra a DPS (XML) e os erros de validação em português.

**Fora do escopo:** assinatura XMLDSig e transmissão (etapa 7), regras de negócio que só a API Sefin aplica (as rejeições voltam na etapa 7), grupo IBS/CBS e prévia da Calculadora RTC (6b), `DocumentStorage`/tabela `documents` (etapas 7 e 8), emissão pelo tomador/intermediário, substituição de NFS-e, edição de alíquota/código de serviço (vêm só do perfil cadastrado), edição de cadastros pelo detalhe.

Funcionalidades: F5 e a parte de edição de F6.

## Capabilities

### New Capabilities
- `dps-generation`: montagem da DPS 1.01 a partir de dados cadastrados e do rascunho, com numeração por cliente.
- `dps-validation`: validação da DPS contra os XSDs oficiais e regras de completude, com erros legíveis.
- `draft-editing`: edição versionada do rascunho por gestor e operador, com revalidação.

### Modified Capabilities
- `ai-extraction`: o rascunho criado pela análise passa a ter DPS gerada e validada.
- `data-persistence`: sequência de numeração de DPS por cliente.

## Impact

- Novos: `modules/nfse/` (`dps_builder.py`, `numbering.py`, `xsd_validator.py`, `messages.py`, `drafts.py`), `resources/nfse/xsd/1.01/` + README de proveniência, migração `0004`, rota `PATCH /requests/{id}/draft`, formulário no detalhe.
- Alterados: `core/ai/tools.py` (a ferramenta de rascunho gera a DPS), `modules/review/service.py` (detalhe mostra DPS e erros), `apps/panel/queue.py` e `request_detail.html`, `pyproject.toml` (`lxml`), `.env.example` (`NFSE_XSD_VERSION=1.01`), `README.md`, `CLAUDE.md`.
- Testes existentes que esperam "DPS ainda não gerada" passam a refletir DPS real.
- Nova dependência: `lxml`.
