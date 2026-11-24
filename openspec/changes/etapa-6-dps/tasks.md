# Tasks

## 1. Esquemas e configuração

- [x] 1.1 Adicionar `lxml`; copiar `Schemas/1.01` do pacote oficial para `resources/nfse/xsd/1.01/` sem alterações, com `README.md` (origem, data, hash do zip, nota do ajuste de `serie`) e `MANIFEST.sha256`; `NFSE_XSD_VERSION` com padrão `1.01` validado em `Settings` e `.env.example`; testes: o manifesto confere com os arquivos e versão inexistente é recusada na configuração
- [x] 1.2 Implementar `modules/nfse/xsd_validator.py` (carga offline em cache, substituição em memória do padrão de `serie`, falha explícita se o texto original não existir); testes com uma DPS de exemplo válida, série `1` e `00001`, valor `1500,00` inválido, e falha ao carregar um XSD adulterado

## 2. Núcleo da DPS

- [x] 2.1 Criar a migração `0004` e os modelos (`dps_sequences` com unicidade `(client_id, serie)`; `nfse_drafts.dps_serie` e `dps_numero`); testes de integração de upgrade, downgrade e rejeição de sequência duplicada
- [x] 2.2 Implementar `numbering.allocate_number` com trava; testes de integração: primeira alocação = 1, consecutivos por cliente, clientes independentes e duas alocações simultâneas em threads com números distintos
- [x] 2.3 Implementar `checks.py` (completude) e `DpsInput`/`collect_input`; testes unitários e de integração para cada pendência (CNPJ, município, regime, código de 6 dígitos, NBS, valor, descrição longa, tomador sem nome, documento inválido)
- [x] 2.4 Implementar `dps_builder.build_dps` (campos fixos, Id de 45 caracteres, mapeamento fiscal, tomador opcional, sem assinatura e sem IBS/CBS, escape correto); testes: XML de referência (arquivo em `tests/fixtures/nfse/`), regimes, `pAliq` só para não optante, retenção, NBS e tributação municipal, tomador com e sem documento, descrição com caracteres especiais, e todas as DPS geradas validam no XSD
- [x] 2.5 Implementar `messages.py` (erros do XSD e das regras em português, por campo); testes de que cada tipo de erro vira frase legível e que nenhum nome de elemento, namespace ou faceta vaza

## 3. Orquestração e edição

- [x] 3.1 Implementar `drafts.refresh_dps` e fazer a ferramenta `prepare_nfse_draft` gerar e validar a DPS (número alocado uma vez); atualizar os testes de análise e do fluxo com workers para DPS real e adicionar o cenário de DPS com erro mantendo `awaiting_review` e aprovação bloqueada
- [x] 3.2 Implementar `drafts.edit_draft` (campos editáveis, perfil só do cliente, nova versão, estados editáveis, retorno a `awaiting_review` com DPS válida, rascunho inicial em `awaiting_info`, auditoria sem documentos); testes de integração para cada cenário da spec, incluindo 409 em estado não editável e que edição inválida não cria versão

## 4. API e painel

- [x] 4.1 Expor `PATCH /requests/{id}/draft` (gestor e operador, CSRF, 404 entre escritórios, 409, 422) com resposta de versão, validade, erros e status; testes: 401, operador permitido, valor inválido, perfil de outro cliente, pedido aprovado e aprovação habilitada depois de corrigir o valor
- [x] 4.2 Mostrar no detalhe a DPS (XML), os erros em português, as versões e o formulário de edição (aceita `1.500,00`), e habilitar o botão Aprovar com DPS válida; testes de painel para operador e gestor, erro de validação, correção que habilita a aprovação e aprovação ponta a ponta com a máquina de estados

## 5. Documentação e verificação final

- [x] 5.1 Atualizar `README.md` e `CLAUDE.md` (proveniência dos XSDs, endpoint, estado atual, F5 e edição do F6); verificar na stack Docker: criar uma solicitação `awaiting_info`, corrigir o rascunho pela API, ver a DPS válida, a solicitação ir a `awaiting_review` e a aprovação funcionar
- [x] 5.2 Verificar as regras invioláveis tocadas (3: só homologação; 4 e 9: nenhum dado fiscal da IA; 1 e 2: nada enviado nem emitido) e rodar `scripts/check.sh` e `openspec validate etapa-6-dps --strict`; fazer o commit em inglês com a suíte passando

## Workflow follow-up

- Arquivar a mudança (`/opsx:archive`) após a revisão.
