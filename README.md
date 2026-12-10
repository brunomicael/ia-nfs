# contabil-ai — MVP Agente Contábil WhatsApp

Especificação completa em [`CLAUDE.md`](CLAUDE.md). Mudanças planejadas com OpenSpec em `openspec/`.

**Estado:** MVP completo no código (etapas 1 a 10) e a prontidão fiscal por cliente (procuração e-CAC + checklist por fase) arquivada em 2026-12-01. A mudança ativa `openspec/changes/pos-mvp-escopo-ampliado` é só um plano (RTC Regime Regular, IBS/CBS na DPS, produção, PGDAS-D e guias/parcelamentos): nada dela está implementado e esses itens seguem fora do escopo. Multi-tenant, billing e onboarding foram retirados do plano.

## Setup local

Requisitos: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker.

```bash
git submodule update --init               # código oficial da Receita em government/ (DANFSe e RTC)
uv sync                                   # instala dependências (inclui dev)
cp .env.example .env                      # ajuste conforme necessário (nunca versionar o .env)
docker compose up -d postgres redis       # banco e fila para desenvolvimento/testes
uv run alembic upgrade head               # cria as tabelas (usa DATABASE_URL do .env)
```

### Stack completa em containers

```bash
scripts/build_rtc_simples.sh              # imagem da Calculadora RTC (Java 25; alguns minutos)
docker compose up -d --build              # api, worker, postgres, redis, danfse, rtc-simples
curl localhost:8000/health                # {"status":"ok","checks":{...}}
```

O container `api` aplica as migrações ao iniciar.

## Do zero ao primeiro pedido (passo a passo)

1. **Setup** (acima): `git submodule update --init`, `uv sync`, `cp .env.example .env`.
2. **Segredos no `.env`** (fora de `APP_ENV=dev` são obrigatórios): `SESSION_SECRET` e `CREDENTIAL_MASTER_KEY`
   (os comandos de geração estão no próprio `.env.example`), `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`,
   `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `NFSE_BASE_URL` (Produção Restrita), `CERTS_DIR`.
3. **Subir tudo:** `scripts/build_rtc_simples.sh` e `docker compose up -d --build`; confira
   `curl localhost:8000/health`.
4. **Escritório e gestor:** variáveis `OFFICE_*` (seção abaixo); a senha inicial aparece em
   `docker compose logs api`. Para dados de demonstração em desenvolvimento: `SEED_PASSWORD=... uv run python -m scripts.seed`.
5. **Entrar no painel:** `http://localhost:8000/panel/login`.
6. **Chave da IA:** Configurações → Inteligência artificial (a chave é do escritório; o painel a testa e
   nunca a mostra de novo). Sem ela, todo pedido vai para a fila como `needs_human`.
7. **Cadastros:** cliente, contato autorizado (o número que vai escrever pelo WhatsApp) e perfis de nota.
8. **Certificado A1 do cliente** (ou do escritório como procurador): copie `<ref>.pfx` e a senha para
   `CERTS_DIR` e rode `uv run python -m scripts.register_certificate --client-cnpj <cnpj> --ref <ref>`.
9. **Webhook da Meta:** ver «WhatsApp: entrada de mensagens».

## Roteiro de demonstração

**Automatizado** (fakes para WhatsApp, IA, API NFS-e e DANFSe; roda em segundos no CI local):

```bash
docker compose up -d postgres redis
uv run pytest tests/integration/test_demo_flow.py tests/integration/test_audit_completeness.py -v
```

Ele percorre o caminho feliz, os casos `needs_human` (fora do escopo e número desconhecido),
`awaiting_info`, DPS rejeitada com nova aprovação e as tentativas de emitir/enviar sem aprovação, e varre a
auditoria (toda transição, correspondência 1:1 entre o que foi produzido e o que foi auditado, nenhum segredo).

**Manual, com os serviços reais** (o que o escritório piloto deve ver):

1. O cliente cadastrado manda pelo WhatsApp: *«Bom dia, preciso de uma nota fiscal de R$ 1.500,00 referente ao
   serviço de pintura.»*
2. **O cliente não recebe nenhuma resposta automática.**
3. Em até ~30 s o pedido aparece em `/panel/queue` como `awaiting_review`, com intenção, valor, perfil, resumo,
   DPS válida e a prévia informativa de CBS/IBS.
4. O gestor confere, ajusta o rascunho se preciso e clica **Aprovar emissão**.
5. A NFS-e é autorizada em Produção Restrita; XML e DANFSe ficam no detalhe do pedido.
6. O gestor confere o PDF, edita a mensagem e clica **Enviar ao cliente** (com a janela de 24 h aberta; fechada, só
   o template sai).
7. O cliente recebe a mensagem com o PDF; o detalhe mostra enviada, entregue e lida.
8. A linha do tempo mostra cada passo com autor e horário.

Também confira: pedido de declaração de faturamento → `needs_human` sem execução; número desconhecido → fila
sem resposta; pedido sem valor → `awaiting_info` com a pergunta sugerida; DPS rejeitada → erro legível, correção
e nova aprovação.

### Testes reais ainda pendentes (fora do CI, com flag explícita)

| O que valida | Comando |
|---|---|
| Emissão real em Produção Restrita (formato JSON da API e suposições fiscais) | `RUN_NFSE_RESTRICTED=1 ... uv run python -m tests.manual.emit_restrita` (ver o cabeçalho do arquivo) |
| Gerador DANFSe com uma NFS-e real | `RUN_DANFSE_CONTAINER=1 ... python -m tests.manual.danfse_container` (ver «DANFSe») |
| Envio pela Cloud API da Meta (texto, mídia, template) | `RUN_WHATSAPP_SEND=1 ... uv run python -m tests.manual.send_whatsapp text\|document\|template` |
| Acerto de intenção da IA (meta ≥ 90%) com a chave real | `RUN_LLM_EVAL=1 ANTHROPIC_API_KEY_DEV=... uv run python -m tests.manual.eval_intents` |

Pontos ainda em aberto: texto do template da Meta (hoje, fora da janela de 24 h, só o template sai, sem o PDF),
notificação ao gestor no próprio WhatsApp, dados reais dos clientes para a prévia RTC e exportar/apagar dados de
um cliente por script (LGPD).

## Escritório único de teste

O MVP opera com um só escritório. Defina no `.env` (ou no ambiente) e rode o bootstrap:

```bash
export OFFICE_NAME="Meu Escritório" OFFICE_CNPJ=11222333000181 OFFICE_GESTOR_EMAIL=dono@escritorio.com
uv run python -m scripts.bootstrap_office   # idempotente; exibe a senha inicial uma única vez
```

Sem `OFFICE_GESTOR_PASSWORD`, a senha do gestor é gerada e mostrada uma só vez (no Docker, aparece
em `docker compose logs api`; troque-a em ambientes que não sejam de teste). O container `api`
executa o bootstrap ao iniciar. Um CNPJ diferente do escritório existente é recusado.
`GET /health` mostra `office: ok` quando há exatamente um escritório.

## WhatsApp: entrada de mensagens (etapa 3)

A entrada só **recebe** e grava mensagens: nada é enviado ao cliente por ela (o envio é só por ação do gestor, ver «Envio ao cliente»).

1. No app da Meta (WhatsApp Cloud API) defina o webhook como `https://<host-público>/webhooks/whatsapp`
   com o *verify token* escolhido e assine o campo `messages`. Para testar localmente, exponha a porta
   8000 com um túnel (ngrok, cloudflared etc.).
2. Configure no `.env`/ambiente `WHATSAPP_APP_SECRET` (segredo do app) e `WHATSAPP_VERIFY_TOKEN`.
   Sem eles o webhook recusa tudo (403 na verificação, 401 nos eventos).
3. O cadastro do cliente precisa ter um **contato autorizado** com o seu número (use `SEED_CONTACT_PHONE`
   no seed). Telefone desconhecido, contato sem autorização, cliente inativo e mídia viram solicitações
   `needs_human`; texto de cliente autorizado vira `received`.

Simular um evento assinado (sem a Meta):

```bash
SECRET=segredo-dev   # o mesmo WHATSAPP_APP_SECRET
F=tests/fixtures/whatsapp/text_message.json
SIG=$(python3 -c "import hmac,hashlib;print('sha256='+hmac.new(b'$SECRET',open('$F','rb').read(),hashlib.sha256).hexdigest())")
curl -i -H "Content-Type: application/json" -H "X-Hub-Signature-256: $SIG" --data-binary @$F \
  http://localhost:8000/webhooks/whatsapp
```

A solicitação aparece em `service_requests` (o painel da fila chega na etapa 5). Reenviar o mesmo evento
não duplica nada.

## DPS e edição do rascunho (etapa 6)

- A **DPS** (leiaute 1.01 da NFS-e Nacional, sem assinatura, ambiente de homologação) é gerada logo após a
  análise da IA, **somente** a partir do cliente (prestador), do perfil de nota (código de serviço, NBS,
  retenção, alíquota) e do rascunho. É validada offline contra os XSDs oficiais fixados em
  `resources/nfse/xsd/1.01/` (origem, data e hash no `README.md` da pasta; `MANIFEST.sha256` impede edição
  acidental). Os erros aparecem em português, por campo, no detalhe da solicitação.
- **Edição do rascunho** (`PATCH /requests/{id}/draft` e formulário no detalhe; gestor e operador): valor,
  descrição, tomador (nome/documento), competência (`MM/AAAA`) e perfil do próprio cliente. Cada edição cria
  uma nova versão, mantém o número da DPS e regenera a validação. Com DPS válida, `awaiting_info` e
  `emission_error` voltam a `awaiting_review` e o botão **Aprovar** é habilitado.
- Numeração por cliente e série (`dps_sequences`), alocada com trava só quando a DPS passa nas checagens.
- Ajuste conhecido: o padrão de `serie` do XSD oficial usa `^`/`$` literais e rejeitaria qualquer série; o
  validador o corrige **em memória** (ver `resources/nfse/xsd/README.md`).
- Atenção: regras fiscais aplicadas só pela API Sefin (ex.: omitir a alíquota de ISS para optantes do Simples)
  estão em `modules/nfse/fiscal_mapping.py` como suposições a confirmar no teste real da etapa 7.

## Emissão da NFS-e em Produção Restrita (etapa 7)

- **Só depois da aprovação do gestor.** Aprovar (painel ou `POST /requests/{id}/approve`) registra a
  aprovação e **enfileira** o job `emit_nfse`; a requisição nunca transmite. O job assina exatamente o XML
  aprovado (o hash precisa bater com o `payload_snapshot`), envia por mTLS e trata o resultado:
  autorizada → XML da DPS assinada e da NFS-e guardados (`documents`, com SHA-256), chave de acesso
  registrada e status `issued`; rejeitada → códigos e descrições legíveis no detalhe e status
  `emission_error` (a aprovação é consumida: corrija o rascunho e aprove de novo); sem certificado, URL ou
  com 401/403 → `blocked_credentialing` com o motivo.
- **Sem duplicidade.** Antes de cada envio o job consulta se a DPS já virou NFS-e (`HEAD/GET /dps/{id}`).
  Falhas de comunicação mantêm `approved_emission`; o RQ repete o job com recuo (30 s, 2 min, 5 min) e o
  botão **Tentar emitir novamente** (`POST /requests/{id}/retry-emission`, só gestor) refaz o pedido.
- **Certificado A1.** Coloque `<ref>.pfx` em `CERTS_DIR` (somente leitura; o Compose monta
  `./secrets/certs`, ou `CERTS_HOST_DIR`) e a senha em `<ref>.pass` ou na variável
  `NFSE_CERT_PASSWORD_<REF>`. Cadastre com
  `uv run python -m scripts.register_certificate --client-cnpj <cnpj> --ref <ref> [--procurador]`
  (o banco guarda só referência e validade; `--procurador` quando o certificado é do escritório).
  O certificado é carregado em memória (`memfd`) apenas durante a chamada.
- **Ambiente.** `NFSE_BASE_URL` vazio bloqueia a emissão; hosts `*.nfse.gov.br` sem `producaorestrita`
  são recusados na inicialização. Produção Restrita: `https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional`.
- **Não verificado.** Os hosts da API bloqueiam acesso automatizado, então o JSON exato (`dpsXmlGZipB64`,
  `chaveAcesso`, `nfseXmlGZipB64`, `erro/erros`) é uma suposição tratada por um leitor tolerante
  (`modules/nfse/response_handler.py`). Confirme com `tests/manual/emit_restrita.py`
  (`RUN_NFSE_RESTRICTED=1`, certificado real) junto com as suposições fiscais de `fiscal_mapping.py`.
- Download dos XMLs: `GET /documents/{id}` (gestor e operador do mesmo escritório). O envio ao cliente
  é a etapa 9 (seção «Envio ao cliente»).

## DANFSe (etapa 8)

- **Gerador oficial.** [`receitafederal/calculadora-rtc-gerador-danfse`](https://github.com/receitafederal/calculadora-rtc-gerador-danfse)
  (Receita Federal do Brasil, licença MIT — ver `government/calculadora-rtc-gerador-danfse/LICENSE`),
  submodule em `government/` fixado na tag **`1.0.0`** (commit `8d79e6b2f7fad6375340afcb51c85ed370c64a14`),
  **sem modificação**. Roda como serviço `danfse` do Compose (só rede interna, `http://danfse:8080`),
  com healthcheck em `GET /health/ready`. Endpoint usado (README e Swagger da tag):
  `POST /api/danfse?stc=0`, corpo = XML da NFS-e (`Content-Type: application/xml`), resposta `application/pdf`;
  erros `400` com `{"sucesso": false, "mensagem": ...}`.
- **Fluxo.** Quando a NFS-e é autorizada (`issued`), o worker enfileira `generate_danfse`, que lê **somente**
  o XML da NFS-e guardado (hash conferido), chama o gerador, confere que a resposta é um PDF, guarda
  `danfse_pdf` em `documents` (SHA-256, mesma chave de acesso) e leva a solicitação a `ready_to_send`.
  Nada é enviado ao cliente. Gerador fora do ar → retentativa automática (30 s, 2 min, 5 min); XML recusado
  ou `DANFSE_URL` vazia → continua `issued` com o motivo no detalhe e o botão
  **Gerar DANFSe novamente** (`POST /requests/{id}/retry-danfse`, só gestor).
- **Painel.** O detalhe mostra o PDF embutido (`GET /documents/{id}?inline=1`) e o link de download.
- **Ressalvas.** O Dockerfile oficial usa `alpine:latest` e compila com `GOARCH=amd64`: o código está
  fixado pelo commit, mas a imagem base não; em ARM é preciso emulação. O gerador também devolve `400`
  para erros internos, por isso a recusa não tem retentativa automática.
- **Teste manual contra o container** (o `danfse` não expõe porta ao host):
  ```bash
  docker compose up -d danfse
  docker run --rm --network ia-nfs_default -v "$PWD":/src -w /src \
    -e RUN_DANFSE_CONTAINER=1 -e DANFSE_URL=http://danfse:8080 \
    ia-nfs-api python -m tests.manual.danfse_container [nfse.xml] [saida.pdf]
  ```
  Resultado em 2026-11-27 (tag `1.0.0`): `/health/ready` 200; a fixture escrita à mão
  `tests/fixtures/nfse/nfse_autorizada.xml` gerou um PDF de 79.743 bytes (`%PDF-1.7`, página única,
  "Ambiente de Homologação — NFS-e SEM VALIDADE JURÍDICA", chave, prestador, tomador, serviço e
  valores corretos). XML malformado → `400 {"sucesso":false,"mensagem":"XML syntax error ..."}`.
  Ainda falta repetir com uma NFS-e real autorizada em Produção Restrita (depende do teste da etapa 7).
- **Atualização** (manual): ler as notas da nova tag → `git -C government/calculadora-rtc-gerador-danfse checkout <tag>`
  → rodar `tests/manual/danfse_container.py` → `docker compose up -d --build danfse`.

## Prévia CBS/IBS — Calculadora RTC Simples Nacional (etapa 6b)

- **Código oficial, fixado e sem modificação** (Receita Federal do Brasil, licença MIT — ver os `LICENSE`
  de cada submodule):
  - [`receitafederal/calculadora-rtc-simples-nacional`](https://github.com/receitafederal/calculadora-rtc-simples-nacional)
    em `government/`, tag **`1.0.2`** (commit `f90b6525e6d5823e784baecfc6fef0ad2f04b74f`): a API.
  - [`receitafederal/calculadora-rtc-regime-regular`](https://github.com/receitafederal/calculadora-rtc-regime-regular)
    em `government/`, tag **`1.7.3`** (commit `354241487cc78173aa4836084b4a29c4da29d353`): só a pasta
    `flyway/`, que gera a base SQLite do perfil offline (ADR001/ADR009 da calculadora).
- **Build.** O repositório oficial não tem Dockerfile, e o Maven Wrapper vem sem `maven-wrapper.jar`;
  por isso o `docker/rtc-simples/Dockerfile` (nosso, fora dos submodules) usa `maven:3.9-eclipse-temurin-25`,
  roda `mvn package` e `mvn flyway:migrate -Dflyway.configFiles=./flyway/flyway-pro.conf` (README oficial,
  seções 3 e 6) e executa o JAR com `-Dspring.profiles.active=offline` e `-XX:-UseBASE64Intrinsics`
  (mitigação da 1.0.1). `scripts/build_rtc_simples.sh` confere os commits dos submodules (e que não há
  alteração local) antes de construir. `VERSAO_URL` aponta para lugar nenhum: o modo offline não consulta
  a instalação online da Receita. Serviço `rtc-simples` só na rede interna: API em `http://rtc-simples:8082/api`,
  health em `:9103/health` (healthcheck do compose); `/health` da nossa API consulta `/api/versao`.
- **Endpoint.** NFS-e só é calculada pelo modo **não assistido** nesta versão:
  `POST /api/calculadora/observabilidade/simples-nacional/nao-assistido` (`tpDoc` 91, um item). O modo
  assistido (que busca as alíquotas do PGDAS) só atende NF-e/NFC-e. As versões da app e da base vêm nos
  cabeçalhos `x-calc-app-version` / `x-calc-db-version` e são gravadas em `tax_calculations`.
- **Entradas** (nada vem da IA; nenhum dado do tomador): a DPS válida da versão do rascunho (competência,
  valor, NBS, `opSimpNac`, `regApTribSN`, tributação/retenção do ISS); `cAtivSN` e `cClassTrib` do perfil
  de nota; opção de IBS/CBS do cliente (`no_das` → `regApIBSCBSSN` 1, `regime_regular` → 3,
  `nao_informado` → 1 com alerta); e as **alíquotas efetivas do Simples** que o gestor cadastra por
  cliente e competência (tela do cliente ou `PUT /clients/{id}/sn-rates`). O valor 2 de `regApIBSCBSSN`
  (CBS pelo Simples e IBS pelo regular) não tem correspondência no cadastro do MVP.
- **Fluxo.** Quando a DPS de uma versão do rascunho fica válida (análise ou edição), o job
  `compute_rtc_preview` é enfileirado depois do commit; timeout de 5 s e 1 retentativa. Faltando dado
  (cliente fora do Simples, perfil sem códigos, competência sem alíquotas, `RTC_SIMPLES_URL` vazia) a prévia
  fica `indisponivel` sem chamar a calculadora. Nada disso muda a DPS, a aprovação ou o estado
  (garantido por teste). O detalhe mostra o bloco "Prévia CBS/IBS — informativa"; gestor e operador podem
  recalcular (`POST /requests/{id}/rtc-preview`). A versão 1.0.2 não devolve um campo de fundamentação
  legal no modo Simples: o painel mostra a memória de cálculo devolvida.
- **Verificado contra o container (2026-11-27, base `V0074` de 2026-11-26).** O catálogo de atividades do
  Simples está vazio até 2026-12-31 (15 atividades a partir de 2027-01-01; para NFS-e, `07`–`14` e `90`).
  NFS-e com competência de **2026 recebe HTTP 422 VSN-015** ("Tipo de documento não suportado...") — a
  prévia fica "com erro" com essa mensagem, o que é esperado: CBS/IBS no Simples começam em 2027. Com
  competência de 2027, atividade 07, cClassTrib 000001 e Anexo III: `CALCULADO` (base 1.500,00; CBS 2,39% =
  35,85; IBS 0,03% = 0,45). Com IBS vazio por sublimite e `regApIBSCBSSN` 1, a calculadora exige a
  alíquota de IBS (VSN-006) e avisa da divergência.
- **Regressão** (`tests/fiscal/rtc_regression/`, 6 casos gravados da versão fixada: Anexo III calculado,
  atividade inadmissível na NFS-e, regime regular, sublimite, NBS desconhecido, competência 2026):
  ```bash
  docker compose up -d rtc-simples
  docker run --rm --network ia-nfs_default -v "$PWD":/src -w /src -u "$(id -u):$(id -g)" -e HOME=/tmp \
    -e RUN_RTC_REGRESSION=1 -e RTC_REGRESSION_URL=http://rtc-simples:8082 --entrypoint sh ia-nfs-api \
    -c "pip install -q --target /tmp/pt pytest && PYTHONPATH=/tmp/pt python -m pytest -q -p no:cacheprovider tests/fiscal/rtc_regression"
  ```
  Resultado em 2026-11-27: 7 passed (6 casos + contagem).
- **Atualização** (manual, nunca automática): ler as notas da nova tag → `git -C government/<repo> checkout <tag>`
  → atualizar os commits em `scripts/build_rtc_simples.sh` → `scripts/build_rtc_simples.sh` →
  `docker compose up -d rtc-simples` → rodar a regressão; diferenças são revisadas e, se aceitas, os casos
  são regravados com `python -m tests.fiscal.rtc_regression.record` (mesmo `docker run`, com `RTC_SIMPLES_URL`).
- **Dados fictícios.** O seed preenche o primeiro cliente com `cAtivSN` 07, `cClassTrib` 000001 e alíquotas
  do Anexo III da competência corrente, **fictícios** (auditoria `seed_dados_ficticios`). Os dados reais
  dos clientes estão pendentes (CLAUDE.md, seção 18, ponto 6).

## Fila de revisão e workflow (etapa 5)

- **Fila:** `/panel/queue` (gestor e operador) lista as solicitações da mais antiga para a mais recente, com
  filtros por status e cliente; por padrão mostra as não finalizadas. **Detalhe:** `/panel/requests/{id}`
  mostra mensagens, resumo e confiança da IA, campos extraídos, perfil aplicado, prévia do rascunho,
  alertas e a linha do tempo da auditoria. Em `awaiting_info` há um texto sugerido para perguntar ao cliente
  (apenas exibido: nada é enviado automaticamente).
- **Ações do gestor** (painel e API `POST /requests/{id}/approve|reject|cancel`): aprovar só é possível com
  DPS presente e sem erros (até a etapa 6 o botão fica desabilitado com o motivo); rejeitar exige motivo;
  cancelar vale para qualquer estado não final. Nenhuma ação envia mensagem ao cliente nem emite nota.
- **Máquina de estados** (`core/workflow`): toda mudança de status passa por `transition()`, é auditada
  (inclusive as recusadas) e serializada por trava de linha. Um teste impede gravar `status` fora dela.

## IA: interpretação dos pedidos (etapa 4)

A IA usa a **conta Anthropic do próprio escritório** (BYOK). O custo fica na conta do escritório.

1. Gere a chave mestra do cofre e defina-a no `.env`/ambiente (o cofre grava a chave da IA
   criptografada em `CREDENTIALS_DIR`, fora do banco):

   ```bash
   python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
   export CREDENTIAL_MASTER_KEY=<chave gerada>
   ```

2. Entre no painel como gestor → **Inteligência artificial**, cole a chave da Claude API e salve. A
   chave é testada na Anthropic antes de ser salva e **nunca mais é exibida** (só os 4 últimos
   caracteres). Aí também ficam os modelos, o limiar de confiança, o limite mensal de tokens e o consumo
   do mês. API equivalente: `GET/PUT /settings/ai` e `GET /settings/ai/usage`.
3. Sem chave (ou com chave recusada), toda solicitação vira `needs_human` com "IA não configurada".

Fluxo: mensagem → solicitação `received` → (após `AI_GROUP_WINDOW_SECONDS`, mensagens seguidas do mesmo
cliente são agrupadas) análise pela IA → `awaiting_review` (rascunho de NFS-e sem XML; a DPS vem na etapa 6),
`awaiting_info` (falta o valor) ou `needs_human`. A IA só extrai e classifica: código de serviço, alíquota
e tributos vêm do perfil cadastrado. CPF/CNPJ são mascarados antes de ir ao modelo.

Avaliar a acurácia do modelo real na suíte de 33 mensagens (meta: intenção ≥ 90%; gera pequeno custo):

```bash
RUN_LLM_EVAL=1 ANTHROPIC_API_KEY_DEV=sk-ant-... uv run python -m tests.manual.eval_intents
```

## Painel e cadastros (etapa 2)

```bash
SEED_PASSWORD='uma-senha' SEED_CONTACT_PHONE='(31) 98888-7777' \
  uv run python -m scripts.seed          # só com APP_ENV=dev; idempotente; o telefone é opcional
```

O seed usa o escritório do bootstrap (ou um escritório demo se `OFFICE_*` não estiver definido), 1 gestor (`gestor@demo.local` no demo), 1 operador (`operador@demo.local`),
5 clientes com contatos e perfis de nota. Com `SEED_CONTACT_PHONE`, o primeiro cliente recebe esse número
(seu WhatsApp real) como contato autorizado. Sem `SEED_PASSWORD`, uma senha aleatória é gerada e
exibida uma única vez (vale só para usuários recém-criados).

- Painel: `http://localhost:8000/panel/login` → Clientes (somente `gestor`).
- API JSON (cookie de sessão + cabeçalho `X-CSRF-Token`, obtido em `GET /session`):
  `/clients`, `/clients/{id}/contacts`, `/clients/{id}/invoice-profiles`.
- Cadastros são exclusivos do `gestor`; `operador` recebe 403. Sem sessão: 401 (API) ou redirecionamento ao login (painel).

## Prontidão fiscal por cliente

Cadastro de apoio às fases seguintes (RTC Regime Regular, IBS/CBS na DPS, produção, PGDAS-D, guias):
**só informativo**, não bloqueia emissão, aprovação nem envio.

- **Procuração e-CAC** (gestor): na tela do cliente ou em `PUT /clients/{id}/procuration`. Registre serviços,
  validade, situação e como foi verificada (`manual` ou `consulta_oficial`). Não informe certificado, senha
  nem token. Validade vencida aparece como `expirada`; `pendente` nunca conta como utilizável; verificação
  com mais de `PROCURATION_STALE_DAYS` (90) dias gera alerta.
- **Prontidão por fase**: seção no detalhe do cliente e matriz em `/panel/readiness/` (também
  `GET /readiness`). Calculada a cada consulta a partir do que está cadastrado.
- **Fontes oficiais**: na mesma página, "Carregar fontes do levantamento inicial" cria as fontes como
  *a confirmar*. Um gestor confirma ("Confirmar que li") depois de abrir a documentação vigente; a
  confirmação vale 180 dias e é exigida pelos critérios de leiaute IBS/CBS e Integra Contador.
- Em dev, `scripts.seed` cria procurações fictícias (ativa, expirada, pendente) e as fontes a confirmar.
- Pendente: conferir o layout da seção no painel e preencher os dados reais dos clientes do piloto, usando a matriz como guia.

## Menu automático e coleta guiada

Exceção **delimitada** à regra de que nada vai ao cliente sem o gestor. **Desligado por padrão.**

- **O que faz:** se um contato autorizado de cliente ativo manda *só* uma saudação ("oi", "bom dia",
  "menu"…), recebe um menu numerado. Ao escolher **1 (emitir nota)**, o sistema pergunta valor, serviço
  (entre os perfis do próprio cliente), tomador (opcional) e competência, e entrega ao gestor a
  solicitação já em `awaiting_review`, com DPS e prévia. As outras opções ("com o contador") recebem uma
  confirmação fixa e vão à fila como `needs_human`. Quem escreve um pedido com conteúdo ("Bom dia,
  preciso de uma nota…") não recebe menu: segue direto para a IA, como antes.
- **O que nunca faz:** enviar valor, documento, status ou dado fiscal; usar texto gerado pela IA;
  responder a número desconhecido, contato sem permissão ou cliente inativo; enviar PDF ou template
  automaticamente. Notas, DANFSe e qualquer entregável só saem por clique do gestor (`approve_send`).
- **Para ligar:** (1) o responsável aprova o texto em `modules/intake_flow/catalog.py`;
  (2) `AUTO_REPLIES_ENABLED=true` no `.env` e reinício de `api` e `worker`; (3) painel → **Menu
  automático** → habilitar o escritório. Qualquer uma das duas chaves desligada = comportamento antigo.
- **Limites:** 1 menu por conversa a cada 6 h; 10 mensagens automáticas por conversa por hora (excesso
  vira `needs_human`); o fluxo expira em 30 min sem enviar nada; no máximo 2 reperguntas por campo.
- **Rastreio:** cada mensagem automática aparece na linha do tempo da solicitação com autor "Sistema".
- **Teste real (pendente):** siga o checklist em [`docs/checklist-teste-menu-automatico.md`](docs/checklist-teste-menu-automatico.md)
  (apoio: `RUN_AUTO_MENU=1 uv run python -m tests.manual.auto_menu`). Só depois disso o menu deve ser ligado em produção.

## Envio ao cliente (etapa 9)

- **Único caminho de saída.** Só `modules/delivery/service.py::send_to_client` chama a API de envio do
  WhatsApp para um cliente. Ela exige um `approval_id` de ação `approve_send`, do mesmo pedido, ainda não
  usado e com snapshot igual ao conteúdo (tipo, texto final, hash do PDF). A aprovação é consumida e
  confirmada **antes** da chamada à Meta: nunca há envio duplicado (uma falha custa um novo clique).
  `tests/integration/test_delivery_guard.py` falha se outro módulo importar o cliente de envio ou chamar
  `send_*`.
- **Ação do gestor.** `POST /requests/{id}/send` (JSON `{"text": "..."}`, só gestor, CSRF) e o formulário
  "Enviar ao cliente" no detalhe do pedido (texto editável; o PDF do DANFSe vai anexado). Em `ready_to_send`
  o envio leva o pedido a `sent`; em `awaiting_info` o mesmo caminho envia a pergunta de esclarecimento
  (estado inalterado). O destino é sempre o telefone da conversa que originou o pedido.
- **Janela de 24 h.** Aberta se o cliente escreveu nas últimas 24 h: vai texto + PDF. Fechada: só o
  template `WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO` (idioma `WHATSAPP_TEMPLATE_LANGUAGE`, parâmetro `{{1}}` = razão
  social do cliente), **sem o PDF**, e o pedido continua `ready_to_send`; depois da resposta do cliente o gestor
  envia o PDF. Sem template configurado, o envio é recusado com mensagem clara. O texto do template ainda
  precisa ser definido e aprovado na Meta (ponto 4 da seção 18 do `CLAUDE.md`).
- **Entrega.** Cada envio grava uma mensagem de saída; os eventos `sent`/`delivered`/`read`/`failed` da Meta
  (webhook) atualizam seu status, mostrado em "Mensagens enviadas" no detalhe.
- **Teste real** (número de teste da Meta; fora do CI):
  `RUN_WHATSAPP_SEND=1 WHATSAPP_PHONE_NUMBER_ID=... WHATSAPP_ACCESS_TOKEN=... WHATSAPP_TEST_TO=+55... uv run python -m tests.manual.send_whatsapp text|document|template`.
  Os formatos de mídia e template da Cloud API ainda não foram confirmados contra a Meta real.

## LLMOps: custo, falhas e controles da IA

Plano em `docs/llmops-controles.md`; mudança OpenSpec `llmops-controles-ia` (arquivada em `openspec/changes/archive/2026-12-10-llmops-controles-ia`; as 5 specs estão em `openspec/specs/ai-*`).

- **Custo por tarefa (A1):** `llm_calls` guarda `prompt_version` e `model_id`. O relatório usa
  `config/pricing.yaml`, que **vem sem preços**: confira a página oficial da Anthropic e preencha antes
  de usar. Sem preço o custo sai "desconhecido", nunca estimado.

  ```bash
  uv run python -m scripts.relatorio_custo [--mes AAAA-MM] [--precos arquivo.yaml]
  ```

  Suba `PROMPT_VERSION` (`core/ai/prompts.py`) a cada mudança de prompt.
- **Injeção de falhas (A2):** `FAULT_INJECTION_RATE` (0 a 1) e `FAULT_INJECTION_SEED` fazem o worker
  simular falhas do provedor (429, timeout, saída inválida, recusa, latência). Só vale com `APP_ENV=dev`
  ou `test`; fora disso a aplicação não inicia. O experimento com 0%, 20% e 50% é
  `uv run pytest tests/integration/test_fault_experiment.py -s`.

- **Circuit breaker (A3):** após `BREAKER_FAILURE_THRESHOLD` falhas do provedor (429, timeout, 5xx) em
  `BREAKER_WINDOW_SECONDS`, o circuito abre por `BREAKER_COOLDOWN_SECONDS`: as solicitações vão a
  `needs_human` ("IA temporariamente indisponível") sem chamar a IA. Depois do cooldown uma chamada de
  teste decide se fecha. Estado compartilhado no Redis; `BREAKER_ENABLED=false` desliga. Cada transição
  fica em `audit_logs` (`ai_breaker_transition`).

- **Golden set e gate (A4):** `uv run python -m scripts.avaliar_golden` avalia os 33 casos de
  `tests/golden/` campo a campo e sai com erro se ficar abaixo dos limites de `tests/golden/gate.json`.
  No CI usa um provider de referência (guarda o código, não o modelo). Para medir o modelo real:
  `RUN_LLM_EVAL=1 ANTHROPIC_API_KEY_DEV=... uv run python -m scripts.avaliar_golden --provider anthropic`
  (custa dinheiro). O CI está em `.github/workflows/ci.yml`.

- **Canary de prompt/modelo (A5):** `uv run python -m scripts.canary status|start|peso`. Registre o prompt
  candidato em `core/ai/prompts.PROMPTS`, inicie com `start --prompt v2 --peso 500` (5%) e compare erro e
  custo por versão em `status`. Sem canary (ou peso 0) tudo usa a versão estável; só prompt e modelo da
  extração mudam, as regras fiscais e a aprovação do gestor são as mesmas.
- **Rollback automático (A6):** se a taxa de erro da candidata passar do limite (padrão 5%, amostra
  mínima 20, últimas 24 h) o peso volta a 0%, o canary fica `revertido` e `ai_canary_rollback` é gravado
  em `audit_logs`. A checagem roda depois de cada solicitação da candidata; também por
  `uv run python -m scripts.canary verificar`. Subir de novo exige `start` explícito.

## Variáveis de ambiente

Veja `.env.example`. Pontos importantes:

- `DATABASE_URL` é obrigatória; a aplicação não inicia sem ela.
- `SESSION_SECRET` assina o cookie de sessão; obrigatório fora de `APP_ENV=dev` (em dev é gerado a cada início).
- `NFSE_BASE_URL`, `CERTS_DIR` e `STORAGE_DIR` (etapa 7): ver a seção de emissão.
- `AUTO_REPLIES_ENABLED` (padrão `false`): chave geral do menu automático (ver "Menu automático e coleta guiada").
- `PROCURATION_STALE_DAYS` (padrão 90): idade máxima da verificação da procuração e-CAC antes do alerta de "desatualizada" (ver "Prontidão fiscal por cliente").
- `RTC_SIMPLES_URL` e `RTC_TIMEOUT_SECONDS` (etapa 6b): no Compose o padrão é `http://rtc-simples:8082`;
  vazia fora dele, a prévia CBS/IBS fica "indisponível" e nada mais muda.
- `DANFSE_URL` e `DANFSE_TIMEOUT_SECONDS` (etapa 8): no Compose o padrão é `http://danfse:8080`;
  vazia fora dele, o DANFSe fica "não configurado" e a nota continua `issued`.
- `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO`, `WHATSAPP_TEMPLATE_LANGUAGE`,
  `WHATSAPP_API_VERSION` e `WHATSAPP_SEND_TIMEOUT_SECONDS` (etapa 9): usados só no envio ao cliente.
- `NFSE_AMBIENTE` só aceita `producao_restrita`; qualquer outro valor (inclusive `producao`)
  bloqueia a inicialização.
- `FAULT_INJECTION_RATE` e `FAULT_INJECTION_SEED`: só experimento (padrão 0 = desligado); recusadas fora de dev/test.
- A chave da Claude API é do escritório e é cadastrada no painel (etapa 4), não no `.env`.

## Qualidade e testes

```bash
scripts/check.sh                          # ruff + mypy + pytest
uv run pytest tests/unit                  # só testes unitários (não precisam de serviços)
```

Os testes de integração usam o PostgreSQL e o Redis do Compose
(`TEST_ADMIN_DATABASE_URL` sobrescreve a conexão administrativa). Nenhum teste chama serviço externo.

## Migrações

```bash
uv run alembic revision --autogenerate -m "descricao"
uv run alembic upgrade head
uv run alembic downgrade base             # apenas em desenvolvimento
```

Migrações atuais: `0001` a `0008` (a `0007` cria `client_procurations` e `official_source_checks`; a `0008`, `conversation_flows` e `tenant_settings.auto_replies_enabled`).

## Convenções

Código e commits em inglês; textos de interface em português. Dinheiro sempre `Decimal`.
Datas em UTC no banco.
