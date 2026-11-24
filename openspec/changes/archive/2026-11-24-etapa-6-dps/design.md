# Design

## Context

Estado atual: `nfse_drafts` guarda valor, perfil, descrição, tomador (JSON), competência, `dps_xml` e `validation_errors`, com `versao`; a análise cria a versão 1 sem XML e com o erro "DPS ainda não gerada"; `can_approve` exige `dps_xml` e `validation_errors` vazio; a máquina de estados já prevê `awaiting_info → awaiting_review` e `emission_error → awaiting_review`; o perfil tem `cod_servico_nacional` (com máscara, ex. `07.02.01`), `cod_tributacao_municipal`, `nbs`, `aliquota_iss` e `retencao_iss`; o cliente tem CNPJ, razão social, inscrição municipal, município IBGE e regime. Ver `proposal.md` e CLAUDE.md seções 9.2 e 13 (F5).

Fatos confirmados nos XSDs oficiais (pacote `nfse-esquemas_xsd-v1-01-20260209.zip`, baixado em `gov.br/nfse`, SHA-256 `e7935cbd9470527c6cc32984c1b2263e614183bf0139ce2733eaaed2de9a8072`):
- Há duas versões (`1.00` e `1.01`); a vigente é a **1.01**. O raiz é `DPS` (namespace `http://www.sped.fazenda.gov.br/nfse`, atributo `versao`) com `infDPS` (atributo `Id`, padrão `DPS` + 42 dígitos) e `Signature` opcional.
- `infDPS` exige `tpAmb`, `dhEmi` (com fuso), `verAplic`, `serie`, `nDPS`, `dCompet` (`AAAA-MM-DD`), `tpEmit`, `cLocEmi`, `prest`, `serv`, `valores`; `toma` é opcional, mas, quando existe, exige CNPJ/CPF/NIF e `xNome`.
- O XSD carrega offline com `lxml`. **Defeito do esquema oficial:** o padrão de `serie` (`^0{0,4}\d{1,5}$`) usa `^` e `$`, que em XSD são texto literal; nenhum valor comum (`1`, `00001`) é aceito. Com a troca desse único padrão por `0{0,4}[0-9]{1,5}`, uma DPS completa valida.

## Goals / Non-Goals

**Goals:** DPS 1.01 correta e determinística a partir do cadastro; validação offline com mensagens úteis; edição versionada; aprovação habilitada só com DPS válida.

**Non-Goals:** assinatura, transmissão, regras da Sefin, IBS/CBS, armazenamento em `documents`.

## Decisions

- **Gerador puro e sem IA:** `modules/nfse/dps_builder.py::build_dps(DpsInput, *, number, serie, now) -> str` monta a árvore com `lxml.etree` (nunca concatenando strings, para escapar corretamente nomes e descrições). `DpsInput` é um dataclass imutável preenchido por `collect_input(session, request, draft)` a partir de cliente, perfil e rascunho; a extração da IA não entra no gerador (regras 4 e 9). A saída é texto UTF-8 sem declaração XML (a etapa 7 canoniza e assina).
- **Campos fixos:** `versao=1.01`, `tpAmb=2` (derivado de `NFSE_AMBIENTE=producao_restrita`), `tpEmit=1`, `verAplic=ContabilAI-<versão>` (≤ 20 caracteres), `dhEmi` em America/Sao_Paulo com 60 s de folga para trás (evita rejeição por data no futuro), `dCompet` = competência do rascunho (dia 1), `cLocEmi` e `cLocPrestacao` = município IBGE do cliente.
- **Identificador e número:** `Id = "DPS" + cLocEmi(7) + tpInsc(1: 2 para CNPJ) + CNPJ(14) + serie(5, zeros à esquerda) + nDPS(15, zeros à esquerda)` = 45 caracteres. No XML, `serie` e `nDPS` vão sem zeros à esquerda desnecessários.
- **Numeração:** tabela `dps_sequences (tenant_id, client_id, serie, ultimo_numero)` com unicidade `(client_id, serie)`; `allocate_number(session, client)` insere a linha se faltar (`ON CONFLICT DO NOTHING`), bloqueia com `SELECT ... FOR UPDATE`, incrementa e devolve. A série padrão é `1`. O número é alocado na primeira geração do pedido e **copiado** para as versões seguintes do rascunho (`nfse_drafts.dps_serie`/`dps_numero`), então editar não consome números. Pedidos rejeitados ou cancelados deixam lacuna na numeração, o que é aceitável.
- **Mapeamento fiscal (isolado em um módulo, para ajuste fácil):** regime → `opSimpNac` (`simples_nacional`→3, `mei`→2, `lucro_presumido`/`lucro_real`→1); `regApTribSN=1` só para `opSimpNac=3`; `regEspTrib=0`; `tribISSQN=1`; `tpRetISSQN` = 2 se o perfil retém ISS, senão 1; `pAliq` somente quando `opSimpNac=1` (optantes do Simples não informam alíquota); `totTrib/indTotTrib=0`; sem `IBSCBS` e sem `Signature`. **São suposições sobre regras que só a API Sefin aplica** (o XSD não as impõe); serão confirmadas no teste manual em Produção Restrita da etapa 7, e uma rejeição ali ajusta apenas esse módulo.
- **Código de serviço e NBS:** `cTribNac` = dígitos de `cod_servico_nacional` (deve resultar em 6); `cNBS` = dígitos de `nbs` quando existir (9); `cTribMun` só se existir no perfil; `xDescServ` = descrição do rascunho (≤ 2000).
- **Tomador:** incluído apenas com documento CPF/CNPJ **válido** e nome; sem isso é omitido (o XSD não admite tomador sem identificação) e a tela mostra "tomador não identificado".
- **XSDs fixados:** os arquivos de `Schemas/1.01/` ficam em `resources/nfse/xsd/1.01/` sem alteração, com `README.md` (URL, data, nome e hash do zip, nota do ajuste) e `MANIFEST.sha256` (hash de cada arquivo), conferido por teste para impedir edição acidental. `NFSE_XSD_VERSION` passa a ter padrão `1.01` e só aceita versões presentes em `resources`.
- **Validador:** `modules/nfse/xsd_validator.py` carrega o esquema com `lxml` (em cache), aplicando em memória a substituição exata do padrão de `serie`; se o texto original não for encontrado, falha com erro que explica a divergência (proteção contra troca de versão do XSD). Nenhuma chamada de rede.
- **Verificações de completude antes do XSD** (`checks.py`, puras): CNPJ/município/regime do prestador, código de serviço de 6 dígitos, NBS de 9 dígitos, valor positivo com 2 casas, descrição ≤ 2000, documento do tomador válido e nome obrigatório quando há documento. Cada pendência vira um erro legível; se houver pendência, a DPS não é gerada (`dps_xml` nulo) e os erros são gravados.
- **Mensagens legíveis:** `messages.py` traduz erros do XSD usando o nome local do elemento e a faceta (padrão, tamanho, enumeração, elemento ausente) para frases como "Valor do serviço: formato inválido", com dicionário de rótulos; um teste garante que nenhum `vServ`, namespace ou nome de faceta vaza.
- **Orquestração (`modules/nfse/drafts.py`):** `refresh_dps(session, draft)` coleta, verifica, gera, valida e grava `dps_xml`/`validation_errors`; a ferramenta `prepare_nfse_draft` passa a chamá-la; `edit_draft(session, user, request_id, changes)` bloqueia o pedido (`FOR UPDATE`), exige estado editável, cria a **nova versão** (cópia do último + alterações), regenera/valida, audita (`draft_edited` com nomes dos campos, sem documentos) e, se válida em `awaiting_info`/`emission_error`, chama `transition(→ awaiting_review)`. Em `awaiting_info` sem rascunho prévio, exige valor e perfil.
- **API e painel:** `PATCH /requests/{id}/draft` (gestor e operador, CSRF) devolve versão, validade, erros e status; o painel ganha o formulário no detalhe (aceita `1.500,00`), a visualização da DPS (`<details>` com o XML) e a lista de versões. Respostas 409/422 são retornadas (não levantadas) para que a auditoria se mantenha, como na etapa 5.
- **Status após a análise:** continua `awaiting_review` mesmo se a DPS vier com erros (aprovação bloqueada e erros visíveis para correção), em coerência com a etapa 5.

## Risks / Trade-offs

- [Suposições fiscais (alíquota para Simples, `regApTribSN`) podem divergir da Sefin] → isoladas em um módulo; verificação no teste manual da etapa 7; a aprovação nunca emite por si só.
- [Ajuste do padrão de `serie` altera o XSD oficial] → mínimo, em memória, documentado e protegido por teste que acusa mudança do texto original.
- [Troca de versão do leiaute] → versão fixada, manifesto de hashes e `NFSE_XSD_VERSION`; atualizar é uma mudança explícita.
- [Lacunas na numeração] → aceitas; unicidade por trava.
- [`dhEmi` ainda pode ser considerada tardia na transmissão] → a etapa 7 decide se regenera antes de assinar; a aprovação fixa o hash do XML aprovado.

## Migration Plan

`alembic upgrade head` aplica a `0004` (tabela nova e colunas anuláveis). Rascunhos antigos sem DPS continuam válidos e ganham DPS ao serem editados. Rollback: `alembic downgrade -1`.

## Open Questions

- Nenhuma que altere specs ou tarefas; as suposições fiscais acima ficam registradas para a etapa 7.
