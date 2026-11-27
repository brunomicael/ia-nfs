# Proposal

## Why

A etapa 7 já leva a solicitação a `issued` com o XML da NFS-e autorizada, mas o fluxo para aí: falta o DANFSe (PDF) que o gestor precisa revisar antes do envio ao cliente (etapa 9). Esta é a **etapa 8 do CLAUDE.md (seção 14)** e cobre a funcionalidade **F8 — DANFSe**, além de contribuir para a **F10 (auditoria)**. O gerador oficial da Receita (`receitafederal/calculadora-rtc-gerador-danfse`, licença MIT) já está publicado na tag `1.0.0` e é acessível, então esta etapa não depende de nenhum ponto em aberto da seção 18 (ao contrário da 6b).

## What Changes

- Submodule `government/calculadora-rtc-gerador-danfse` fixado na tag `1.0.0` (commit `8d79e6b2f7fad6375340afcb51c85ed370c64a14`), sem modificação, com `LICENSE` e créditos preservados.
- Container `danfse` no `docker-compose.yml`, construído a partir do Dockerfile oficial, com healthcheck em `GET /health/ready`. A porta é exposta só na rede interna do compose. `DANFSE_URL` passa a valer `http://danfse:8080` no compose.
- Interface `DanfseClient` com `HttpDanfseClient` (`POST /api/danfse`, `Content-Type: application/xml`, com o endpoint confirmado no README e no Swagger da tag fixada) e `FakeDanfseClient` para testes.
- Job do worker `generate_danfse`, enfileirado logo depois que a NFS-e é autorizada. Ele lê **somente** o documento `nfse_xml` da solicitação, conferindo o hash, chama o gerador, valida que a resposta é um PDF, guarda o arquivo em `documents` (`danfse_pdf`, SHA-256) e leva a solicitação de `issued` para `ready_to_send`.
- Falhas não mudam o estado. Gerador fora do ar gera retentativa automática com recuo. Gerador sem configuração ou que recusa o XML deixa a solicitação em `issued` com o erro legível. O job é idempotente: se já existe um `danfse_pdf`, ele não gera outro.
- O gestor ganha a ação "Gerar DANFSe novamente" (`POST /requests/{id}/retry-danfse` e o formulário equivalente no painel), válida só em `issued`.
- O painel ganha um bloco "DANFSe" no detalhe, com situação, erro e o PDF exibido embutido. `GET /documents/{id}` passa a aceitar `?inline=1`, que exibe o PDF no navegador em vez de baixar.
- `/health` passa a consultar `DANFSE_URL` + `/health/ready` e reporta `ok` ou `unavailable` (ou `not_configured` sem URL). Esse status continua sem alterar o status geral.
- Novos eventos de auditoria (`danfse_*`) aparecem na linha do tempo, sem o XML nem o PDF.

**Fora do escopo:**
- Envio do PDF ao cliente, `send_to_client`, janela de 24 h e status de entrega (etapa 9). `ready_to_send` **não** dispara nenhum envio.
- DANFSe de nota substituída ou cancelada (`stc=1/2`). O MVP só gera a nota válida (`stc=0`).
- Opção de ocultar o canhoto, o build em WebAssembly do gerador e a telemetria OTel do gerador.
- Calculadora RTC (etapa 6b) e o teste real em Produção Restrita da etapa 7.
- Mudanças no ciclo de vida: as transições `issued → ready_to_send` já existem em `core/workflow`.

## Capabilities

### New Capabilities
- `danfse-generation`: cobre a geração do DANFSe pelo gerador oficial a partir do XML da NFS-e autorizada: disparo após a autorização, cliente HTTP, validação do PDF, retentativas, idempotência, reprocessamento manual, auditoria e o bloco do DANFSe no detalhe.

### Modified Capabilities
- `document-storage`: o registro passa a incluir `danfse_pdf`, e o download ganha a exibição embutida (`inline`) do PDF.
- `health-monitoring`: `danfse` deixa de ser só `not_configured` e passa a ser verificado no endpoint de prontidão oficial, sem afetar o status geral.

## Impact

- **Código:** novo `modules/danfse/` (`client.py`, `http_client.py`, `generation.py`); `apps/worker/jobs.py` (job `generate_danfse` e encadeamento após `emit_nfse` autorizado); `modules/whatsapp/queue.py` (`enqueue_danfse` com retentativa); `modules/review/service.py` (retry, detalhe, linha do tempo); `apps/api/routers/requests.py` e `documents.py`; `apps/panel/queue.py` e `templates/request_detail.html`; `apps/api/routers/health.py`; `core/config.py` (`danfse_timeout_seconds`).
- **Infra:** `.gitmodules`, `government/`, `docker-compose.yml` (serviço `danfse`) e `.env.example`.
- **Banco:** sem migração. O tipo `danfse_pdf` já está no `CHECK` de `documents`, e a situação do DANFSe é derivada dos documentos e da auditoria.
- **Dependências:** nenhuma nova em Python, porque `httpx` e `respx` já existem. É preciso Docker para construir a imagem Go oficial.
- **Regras invioláveis:** nenhuma comunicação com o WhatsApp é adicionada, e o gerador só recebe XML de NFS-e autorizada, nunca a DPS nem dados de certificado.
