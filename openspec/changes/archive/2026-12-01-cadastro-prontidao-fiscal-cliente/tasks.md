# Tasks

## 1. Dados

- [x] 1.1 Migração `0007`: tabelas `client_procurations` e `official_source_checks` (com `tenant_id`, `CHECK` nos domínios) e modelos em `database/models/tables.py`. Verificar: `alembic upgrade head` e `downgrade -1` passam; teste de integração das constraints.
- [x] 1.2 Serviço e API JSON de procuração (`/clients/{id}/procuration`, só gestor, 404 entre escritórios, auditoria sem dados sensíveis). Verificar: testes de papel, isolamento e auditoria.
- [x] 1.3 Situação derivada (`expirada` por validade) e alerta de verificação desatualizada (limite configurável). Verificar: testes unitários com datas.
- [x] 1.4 Registro de fontes oficiais (`official_source_checks`) com criação pelo gestor e carga inicial a partir das fontes listadas em `pos-mvp-escopo-ampliado/design.md`, marcadas como "a confirmar" até a verificação humana. Verificar: teste do serviço e da regra de "registro recente".

## 2. Checklist

- [x] 2.1 Módulo puro de prontidão com os critérios por fase (design, decisão 2). Verificar: testes unitários por fase com casos completo, parcial e vazio.
- [x] 2.2 `GET /clients/{id}/readiness` e `GET /readiness` (gestor; 403 para operador; sem clientes de outro escritório). Verificar: testes de API.
- [x] 2.3 Teste estático: `core/ai`, `modules/nfse`, `modules/delivery`, `modules/requests` e `core/workflow` não importam o módulo de prontidão. Verificar: teste passa e falha se o import for adicionado.

## 3. Painel

- [ ] 3.1 Seção de procuração e prontidão no detalhe do cliente, com aviso fixo e rótulo manual/oficial. Verificar: teste do painel e verificação visual.
- [x] 3.2 Página `/panel/readiness` com a matriz cliente × fase e formulário de fontes oficiais. Verificar: testes de acesso (gestor ok, operador 403) e renderização.

## 4. Dados e fechamento

- [x] 4.1 `scripts/seed.py`: procurações e fontes fictícias em `APP_ENV=dev`. Verificar: seed idempotente e matriz com estados variados.
- [ ] 4.2 Preencher, com os clientes reais, os dados do ponto 6 e a procuração, usando a matriz como guia (atividade humana, fora do código). Verificar: matriz sem itens faltando para a fase da prévia RTC Simples nos clientes do piloto.
- [x] 4.3 Atualizar CLAUDE.md (seção 7, pontos 1 e 6 da seção 18), README e rodar `scripts/check.sh`. Verificar: ruff, mypy e pytest verdes, com o checklist sem efeito sobre emissão e envio.

## Workflow follow-up

- Arquivar com `/opsx:archive` ao concluir, sincronizando as specs.
