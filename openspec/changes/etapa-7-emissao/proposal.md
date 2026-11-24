# Proposal

## Why

A aprovação do gestor já leva a solicitação a `approved_emission` com uma DPS válida, mas nada acontece depois: a nota não é assinada nem transmitida. A **Etapa 7 — Emissão** (CLAUDE.md, seção 14; F7 e seção 9.2) fecha esse ponto: assina a DPS aprovada com o certificado A1, transmite à API Nacional **em Produção Restrita**, trata o resultado (autorizada, rejeitada, indisponível) e guarda o XML da NFS-e, sempre sem reenviar uma DPS já autorizada e sem jamais emitir sem aprovação (regra inviolável 2).

## What Changes

- **Certificado A1** (`modules/nfse/certificates.py`): o `.pfx` fica em `CERTS_DIR` (somente leitura) e a senha vem de arquivo de segredo ou variável de ambiente; `client_credentials` guarda só a referência e a validade. Certificado vencido, ilegível ou ausente **bloqueia** a emissão (`blocked_credentialing`). Script `scripts/register_certificate.py` cadastra o certificado de um cliente (confere o CNPJ do certificado; `--procurador` quando o escritório assina por procuração).
- **Assinatura XMLDSig** (`signxml`): assina o `infDPS` da DPS **exatamente como aprovada** (o hash precisa coincidir com o `payload_snapshot`); o resultado continua válido no XSD.
- **Cliente da API Nacional** (`NfseClient`, com implementação HTTP e uma falsa para testes): mTLS com o certificado do contribuinte (material em memória), consulta de DPS (`HEAD/GET /dps/{id}`), envio (`POST /nfse`) e leitura da NFS-e (`GET /nfse/{chave}`). A URL vem de `NFSE_BASE_URL` e a inicialização **recusa** qualquer host de produção.
- **Emissão no worker** (`emit_nfse`), disparada pela aprovação: confere aprovação válida e não usada, certificado e ambiente (senão `blocked_credentialing`), **consulta se a DPS já foi autorizada antes de enviar**, assina, transmite e trata o resultado: autorizada → XML salvo, chave registrada, `issued`; rejeitada → códigos e mensagens gravados, `emission_error`, volta à fila; indisponível → retentativas com recuo, sem mudar o estado, e reenvio manual pelo gestor.
- **`DocumentStorage`** (sistema de arquivos, com SHA-256) e tabela `documents`: guardam a DPS assinada e o XML da NFS-e; `GET /documents/{id}` baixa o arquivo (gestor/operador).
- **Painel**: o detalhe mostra a situação da emissão (tentativas, erros legíveis, chave de acesso, download do XML) e o botão **Tentar emitir novamente** para o gestor.
- Tabela `nfse_emissions` (migração `0005`) registra cada emissão com resultado, tentativas e erros.
- Script de teste manual `tests/manual/emit_restrita.py` para a Produção Restrita, com flag explícita.

**Fora do escopo:** DANFSe/PDF (etapa 8), envio ao cliente (9), prévia CBS/IBS (6b), cancelamento e substituição de NFS-e, eventos, certificado A3/nuvem, upload de certificado pela interface, ambiente de produção (nunca no MVP), consulta de parâmetros municipais.

Funcionalidades: F7.

## Capabilities

### New Capabilities
- `nfse-signing`: acesso seguro ao certificado A1, bloqueio por validade e assinatura da DPS aprovada.
- `nfse-api-client`: comunicação com a API Nacional restrita a homologação, com mTLS e erros legíveis.
- `nfse-emission`: emissão pós-aprovação, idempotente, com tratamento de cada resultado.
- `document-storage`: armazenamento e download de XMLs com hash.

### Modified Capabilities
- `review-queue`: a aprovação passa a enfileirar a emissão e há reenvio manual.
- `data-persistence`: registro de emissões.
- `app-configuration`: `NFSE_BASE_URL` só aceita host de Produção Restrita.

## Impact

- Novos: `modules/nfse/{certificates,signer,client,emission,response_handler}.py`, `modules/documents/`, `scripts/register_certificate.py`, `tests/manual/emit_restrita.py`, migração `0005`, rotas `/documents/{id}` e `/requests/{id}/retry-emission`.
- Alterados: `core/config.py`, `modules/review/service.py` e rota de aprovação (enfileiram a emissão), `apps/worker/jobs.py`, `modules/whatsapp/queue.py` (fila de emissão), detalhe do painel, `docker-compose.yml` (volumes de certificados e documentos), `.env.example`, `pyproject.toml` (`signxml`), `README.md`, `CLAUDE.md`.
- **Pré-requisito externo** (CLAUDE.md, ponto em aberto 1): credenciamento do contribuinte e certificado A1 de teste. Sem eles tudo funciona até a DPS válida e a aprovação, e a emissão fica `blocked_credentialing`.
- **Não verificado nesta etapa:** o formato JSON exato do corpo e das respostas da API Nacional (o host bloqueia acesso automatizado; o manual oficial confirma só as operações). O cliente usa um parser tolerante e o teste manual em Produção Restrita confirma; também confirma as suposições fiscais do `fiscal_mapping.py` da etapa 6.
