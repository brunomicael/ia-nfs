# Design

## Context

**Calculadora (tag `1.0.2`, lida em 2026-11-27)**
- Spring Boot 4.1.2 com Java 25 e Maven Wrapper. Não há Dockerfile.
- Perfil `offline`: API em `:8082` com context-path `/api`. Actuator em `:9103` (`/health`, `/metrics`).
- Base SQLite somente leitura em `./calculadora/db/calculadora-pro.db`, gerada com `./mvnw flyway:migrate -Dflyway.configFiles=./flyway/flyway-pro.conf` a partir da pasta `flyway/` do repositório `calculadora-rtc-regime-regular` (ADR001/ADR009). Hoje essa pasta tem cerca de 5 MB.
- Cálculo da NFS-e:
  - Endpoint: `POST /api/calculadora/observabilidade/simples-nacional/nao-assistido` (o modo assistido só atende `tpDoc` 55/65).
  - Entrada `OperacaoSimplesNaoAssistidaInput`: `id`, `versao`, `data`, `tpDoc="91"`, `opSimpNac`, `regApIBSCBSSN`, `regApTribSN`, `aliquotasEfetivas{fatorR, impedimentoSublimite, anexoI..V{pCBSSN, pIBSSN[, semRedistribuicaoISS]}}` e `itens[1]{numero, cAtivSN, cClassTrib, nbs, baseCalculo, valorImpostoSeletivo, tribISSQN, tpRetISSQN, tpBM}`. Na NFS-e, `CRT` e `tpRegimeIBSCBS` são proibidos, e há exatamente 1 item (VSN-034).
  - Resposta: `oper`, `resolucaoAliquotas`, `objetos[{nObj, estadoItem, motivoEstado{codigo, descricao}, tribCalc{vRBSNitem, tpRBSN, vBC, pIBSSN, vIBSSN, pCBSSN, vCBSSN, ..., memoriaCalculo{cbs, ibs}}, erros[]}]` e `total{...}`, sempre com HTTP 200 mesmo quando um item tem erro.
- Versão: `GET /api/versao` → `{versaoApp, versaoDb, descricaoVersaoDb, dataVersaoDb, arquivoDb, ambiente}`. Os erros são consultados em `GET .../simples-nacional/erros?codigo=VSN-xxx`.

**No projeto**
- `tax_calculations` já existe desde a migração `0001`, com `status ∈ {ok, erro, indisponivel}` e `alertas text[]`.
- `refresh_dps` (`modules/nfse/drafts.py`) é chamado pela ferramenta `prepare_nfse_draft` e por `edit_draft`.
- `fiscal_mapping.py` concentra `opSimpNac`, `regApTribSN` e `tpRetISSQN`.
- `/health` já tem `check_http_service(url, path)`, desde a etapa 8.

## Goals / Non-Goals

**Goals:**
- A prévia reflete exatamente a DPS que o gestor vai aprovar.
- Nada na prévia pode alterar a DPS, o estado ou bloquear a fila.
- Reaproveitar os padrões das etapas 7 e 8: interface com implementação HTTP e fake, job RQ, auditoria `system`, derivação no detalhe e roteiro manual com flag.

**Non-Goals:**
- Validar regras fiscais da calculadora no Python. O sistema só verifica a presença dos dados de entrada.
- Mostrar a prévia de cliente fora do Simples (`RegimeRegularRtcClient` fica só declarado).

## Decisions

1. **A entrada sai da DPS válida, não só dos cadastros.** `input_builder.build_input(dps_xml, profile, client, rates)` lê do XML da versão: `dCompet` (vira `data`), `vServ` (vira `baseCalculo`, com 2 casas), `cNBS`, `opSimpNac`, `regApTribSN`, `tribISSQN` e `tpRetISSQN`. Isso garante que a prévia corresponde exatamente ao que será aprovado. É uma função pura, testada com a DPS de referência. `valorImpostoSeletivo="0.00"` e `tpBM` fica ausente.
   *Alternativa:* montar pelos cadastros, como a DPS faz. Foi descartada porque duplicaria `fiscal_mapping` e poderia divergir da DPS.

2. **`regApIBSCBSSN` vem de `opcao_ibs_cbs`.**
   - `no_das` → `"1"` (IBS e CBS pelo Simples).
   - `regime_regular` → `"3"`.
   - `nao_informado` → `"1"`, com o alerta "opção de IBS/CBS não informada — prévia supõe apuração no DAS; confirme com o cliente".

   O valor `"2"` (CBS pelo Simples e IBS pelo regular) não tem correspondência no cadastro atual e fica fora do MVP, o que vai registrado no README. Isso vale só para `opSimpNac` 3. Para MEI (`opSimpNac` 2), `regApIBSCBSSN` e `regApTribSN` são omitidos, como exige o VSN-031/032.

3. **Pré-checagem antes de chamar** (`preview.missing_inputs`). Cada falta gera `indisponivel` sem HTTP:
   - cliente fora do Simples/MEI (`não aplicável`);
   - perfil sem `c_ativ_sn` ou `c_class_trib`;
   - nenhuma alíquota cadastrada para a competência;
   - `RTC_SIMPLES_URL` vazia.

   A alíquota do anexo exato não é checada aqui, porque o anexo vem do catálogo de atividades da calculadora. Se faltar, a calculadora devolve um erro VSN, que é exibido.

4. **Cadastro das alíquotas: tabela `sn_aliquotas_efetivas`.** Uma linha por cliente e competência, com `UNIQUE(tenant_id, client_id, competencia)`.
   - Colunas: `competencia DATE` (sempre o dia 1), `fator_r BOOL NULL`, `impedimento_sublimite BOOL DEFAULT false` e `anexos JSONB`, no formato `{"III": {"pCBSSN": "2.3874", "pIBSSN": "0.0263", "semRedistribuicaoISS": {"pCBSSN": ..., "pIBSSN": ...}}, ...}`.
   - As alíquotas são guardadas como **texto decimal** validado por Pydantic (`Decimal`, 0–100, até 4 casas), porque a calculadora recebe texto e usa todas as casas.
   - Para substituir, faz um upsert na mesma linha, com auditoria `sn_rates_replaced`.
   - *Alternativa:* uma linha por anexo, com colunas numéricas. Foi descartada porque o formulário e o payload são por competência, e o JSON espelha o contrato da calculadora sem conversão.

5. **Disparo assíncrono.** `refresh_dps` não chama a calculadora. Quem chama `refresh_dps` (a ferramenta e o `edit_draft`) enfileira `compute_rtc_preview(request_id, draft_versao)` **depois do commit**, quando a DPS ficou válida:
   - A ferramenta `prepare_nfse_draft` roda no worker de análise e enfileira ao fim do job.
   - O `edit_draft` HTTP enfileira na rota, depois do commit, no mesmo molde de `start_emission`.

   O job roda numa transação própria e grava `tax_calculations`. Se a fila estiver indisponível, isso é auditado e o detalhe mostra "prévia pendente" com o botão de recalcular. O job não usa a retentativa do RQ: a retentativa única fica no cliente HTTP, como pede o CLAUDE.md. Um job de uma versão que já não é a vigente ainda grava o resultado, vinculado à sua versão.

6. **`SimplesNacionalRtcClient`.**
   - `calculate(payload) -> RtcResult`: timeout de `RTC_TIMEOUT_SECONDS` (5 s) e 1 retentativa só para erros de transporte e 5xx. Um 4xx vira `RtcRejected(mensagem)`.
   - As versões vêm dos cabeçalhos da resposta de cálculo (`x-calc-app-version`, `x-calc-db-version`, confirmados contra o container). `version()` (`GET /api/versao`) fica só como fallback quando os cabeçalhos faltam, com cache em memória de 10 min.
   - `NullRtcCalculator` devolve `indisponivel` com o motivo, e `RegimeRegularRtcClient.calculate` levanta `NotImplementedError`.

   O `status` gravado é:
   - `ok` quando a resposta é 200, mesmo que o item venha `NAO_CALCULADO` (a situação do item vai para a exibição);
   - `erro` para 4xx;
   - `indisponivel` para pré-checagem ou transporte.

   Os `alertas` incluem a opção não informada, os erros dos itens e o cabeçalho `x-warning-*` quando presente.

7. **Exibição.** `review.service.rtc_preview(session, request)` devolve o `tax_calculations` mais recente da versão vigente. Se não houver, devolve o mais recente de qualquer versão, marcado como `desatualizada`. O template mostra:
   - base, alíquotas e valores de CBS e IBS (com 4 casas nas alíquotas);
   - `estadoItem` com `motivoEstado.descricao`;
   - memória de cálculo em `<details>`;
   - erros e alertas;
   - versões e data de referência;
   - o aviso fixo.

   A versão 1.0.2 não devolve um campo específico de fundamentação legal no modo Simples. A "fundamentação" exibida é a memória de cálculo, e isso vai registrado no README.

8. **Infra.**
   - Os submodules ficam em `government/calculadora-rtc-simples-nacional@1.0.2` e `government/calculadora-rtc-regime-regular@1.7.3`.
   - O `docker/rtc-simples/Dockerfile` é multi-stage, com o contexto na raiz do repositório:
     - Estágio de build: `eclipse-temurin:25-jdk` copia o submodule da calculadora e a pasta `flyway/` do regime regular, roda `./mvnw -B -DskipTests package` e `./mvnw -B flyway:migrate -Dflyway.configFiles=./flyway/flyway-pro.conf`.
     - Estágio final: `eclipse-temurin:25-jre` com `curl`, o JAR e `calculadora/db/`, `WORKDIR` apropriado, `java -XX:-UseBASE64Intrinsics -Dspring.profiles.active=offline -jar`. A flag de JVM é a mitigação da 1.0.1, e o README do upstream a menciona.
   - O healthcheck é `curl -fsS http://localhost:9103/health`.
   - `scripts/build_rtc_simples.sh` confere se os submodules estão nos commits fixados e roda `docker compose build rtc-simples`.
   - `VERSAO_URL` fica vazia ou apontando para lugar nenhum, para o perfil offline não consultar a instalação online da Receita. Isso vale se o `/versao/status` não for usado e precisa ser confirmado no build.
   - *Alternativa:* `spring-boot:build-image`. Foi descartada porque não gera a base, e a base é obrigatória para o perfil offline.

9. **Regressão.** `tests/fiscal/rtc_regression/cases/*.json` traz `{entrada, saida_esperada}` gravados contra o container da versão fixada: pelo menos 5 casos, cobrindo Anexo III calculado, `NAO_CALCULADO` por cAtivSN inadmissível, `regime_regular` (somente receita), impedimento por sublimite e inconsistência de entrada (VSN). O `test_rtc_regression.py` só roda com `RUN_RTC_REGRESSION=1` e `RTC_SIMPLES_URL`, e compara `objetos` e `total`, ignorando `oper.id`. Há também `tests/fiscal/rtc_regression/record.py`, para regravar os casos ao atualizar.

## Verificado na implementação (2026-11-27, container da tag 1.0.2 com base V0074)

- O catálogo de atividades do Simples (`GET .../atividades?data=`) está **vazio até 2026-12-31** e tem 15 atividades a partir de 2027-01-01. Para NFS-e servem os códigos `07`–`14` e `90`. A `07` (Anexo III, serviços com ISS) é a usada no seed fictício.
- NFS-e com competência de 2026 → **HTTP 422 VSN-015** ("Tipo de documento não suportado pelo cálculo do Simples Nacional, recebido: '91'"). A prévia fica `erro` com essa mensagem, o que é correto: CBS e IBS no Simples só começam em 2027.
- Competência de 2027 com `cAtivSN` 07, `cClassTrib` 000001 e Anexo III → 200 `CALCULADO` (base 1.500,00; CBS 2,39% = 35,85; IBS 0,03% = 0,45), com a memória de cálculo em texto.
- O NBS é opcional para a `cClassTrib` 000001, e um NBS desconhecido gera `INCONSISTENCIA_ENTRADA` VSN-050. Por isso o NBS não entra na pré-checagem.

## Risks / Trade-offs

- [Pode ser que a calculadora devolva `NAO_CALCULADO` para competências de 2026, por vigência do catálogo, e a prévia não mostre valores no MVP] → O comportamento real fica registrado nos casos de regressão. O item aparece como "não calculado" com o motivo da Receita, e isso é informação válida para o gestor. O README documenta o resultado.
- [Build lento e dependente de internet (Maven, base de imagem Java 25 e cerca de 5 MB de SQL)] → O build é feito só pelo script e pelo compose, e os testes automatizados usam o fake e respx. Se a geração da base for inviável, o plano B do CLAUDE.md é o perfil online, registrado no README.
- [As alíquotas digitadas à mão podem estar erradas] → A prévia é informativa e mostra as alíquotas usadas. A auditoria registra quem cadastrou, e a DPS não é afetada.
- [`regApIBSCBSSN=2` não é representável no cadastro] → Fica documentado como limitação. Mudar exige um novo valor em `opcao_ibs_cbs`, fora do escopo.
- [O README do upstream não documenta o `VERSAO_URL` no offline] → Ele é configurado para não sair da rede, e isso é verificado no build.

## Migration Plan

1. A migração `0006` adiciona `invoice_profiles.c_ativ_sn VARCHAR(2) NULL` e `c_class_trib VARCHAR(6) NULL` e cria `sn_aliquotas_efetivas` com o `UNIQUE`. O downgrade remove os dois.
2. `git submodule update --init` → `scripts/build_rtc_simples.sh` → `docker compose up -d rtc-simples`.
3. As solicitações existentes ficam sem prévia até o recálculo manual. O rollback é deixar `RTC_SIMPLES_URL` vazia, e a prévia fica `indisponivel` sem afetar nada.

## Open Questions

- Quais códigos `cAtivSN`/`cClassTrib` usar no seed fictício: escolher no catálogo da base gerada (`GET /api/calculadora/simples-nacional/atividades?data=...`) durante a implementação. Isso não muda o design.
