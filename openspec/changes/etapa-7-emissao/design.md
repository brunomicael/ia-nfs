# Design

## Context

Estado atual: a aprovação grava `approvals` (`approve_emission`, `payload_snapshot` com valor, perfil, tomador, hash do XML e versão do rascunho, `usado=false`) e leva a solicitação a `approved_emission`; `approval_still_valid(approval, draft)` compara o snapshot atual; a máquina de estados já prevê `approved_emission → blocked_credentialing | emission_error | issued`, `blocked_credentialing → approved_emission` e `emission_error → awaiting_review`; `client_credentials` (tipo `a1`, `referencia_segredo`, `validade`, `ativo`) e `documents` (`dps_xml`, `nfse_xml`, `danfse_pdf`) existem sem uso; `CredentialStore` (etapa 4) guarda segredos criptografados; `Settings` já tem `nfse_base_url`, `certs_dir`, `storage_dir`; `signxml` não está instalado. Ver `proposal.md` e CLAUDE.md seções 9.2 e 11.

Fatos verificados:
- O manual oficial "API do Emissor Público" confirma: `POST /nfse` (geração **síncrona**, devolve erro de validação ou o XML da NFS-e), `GET /nfse/{chaveAcesso}`, `GET /dps/{id}` (recupera a chave pelo identificador da DPS, só se o certificado for um ator da nota) e `HEAD /dps/{id}` (informa se a NFS-e foi gerada; atende qualquer certificado válido). Mensagens em JSON; o XML da DPS leva assinatura digital.
- Em Produção Restrita, a documentação fica em `adn.producaorestrita.nfse.gov.br` e `sefin.producaorestrita.nfse.gov.br/API/SefinNacional`. **Esses hosts bloqueiam acesso automatizado** (403 e tempo esgotado a partir deste ambiente), então o JSON exato do corpo e das respostas **não foi lido**.
- `signxml` assina o `infDPS` por `Id` com a `Signature` depois do `infDPS`, valida no XSD e detecta adulteração.

## Goals / Non-Goals

**Goals:** emitir só o que o gestor aprovou, sem duplicar, com cada resultado tratado e visível; certificado e senha fora do banco e de qualquer log; Produção Restrita garantida por construção.

**Non-Goals:** DANFSe, envio, cancelamento/substituição, A3/nuvem, produção.

## Decisions

- **`NfseClient` (Protocol)** em `modules/nfse/client.py`: `dps_exists(dps_id)`, `get_chave_by_dps(dps_id)`, `submit(signed_xml)`, `get_nfse(chave)`; `HttpNfseClient` (httpx síncrono, mTLS) e `FakeNfseClient` (roteirizável) para testes. Só `modules/nfse/emission.py` usa `submit`; um teste estático impede outros chamadores.
- **Formato da requisição/resposta (suposição a confirmar):** corpo `{"dpsXmlGZipB64": base64(gzip(xml))}`; resposta com `chaveAcesso`, `nfseXmlGZipB64`, `idDps`, `alertas`; erros em `erro`/`erros` (lista de `codigo`, `descricao`, `complemento`). O parser de `response_handler.py` é **tolerante** (chaves sem diferenciar capitalização, lista ou objeto único, descompacta gzip+base64) e isolado, de modo que um ajuste após o teste real mexe só nele. Fica registrado no README que esse formato não foi verificado contra o Swagger.
- **mTLS sem arquivo em disco:** converte o PKCS#12 em chave e cadeia PEM na memória e carrega no `ssl.SSLContext` por um descritor `memfd` (`/proc/self/fd/N`), descartado em seguida; fora do Linux, cai para arquivo temporário `0600` apagado no `finally`. O contexto é usado só durante a chamada; nada do certificado vai a log.
- **Guarda de ambiente:** `Settings` valida `nfse_base_url`: vazia é aceita (emissão bloqueada); host terminado em `nfse.gov.br` sem `producaorestrita` é rejeitado na inicialização; hosts de outros domínios passam (testes locais com TLS próprio). A URL de produção continua inexistente no código (o teste que varre o código permanece).
- **Certificados:** `modules/nfse/certificates.py` lê `CERTS_DIR/<ref>.pfx`; senha de `CERTS_DIR/<ref>.pass` (arquivo de segredo) ou da variável `NFSE_CERT_PASSWORD_<REF>` (REF em maiúsculas, `-` → `_`). `load_certificate(session, client)` busca a credencial ativa do cliente, carrega com `cryptography`, confere validade (`notAfter`) e devolve `LoadedCertificate` (chave, cadeia, CNPJ, validade) ou levanta `CertificateUnavailableError(motivo)`. O CNPJ do certificado vem do OID ICP-Brasil `2.16.76.1.3.3` (ou `CN=...:CNPJ`). `scripts/register_certificate.py` valida e grava `client_credentials` (referência e validade), exigindo `--procurador` quando o CNPJ difere, e audita. Escolha (ponto em aberto 1): o modelo aceita o certificado do cliente **ou** do escritório como procurador, cadastrando a mesma referência para cada cliente.
- **Assinatura (`signer.py`):** `sign_dps(unsigned_xml, cert) -> str` com `XMLSigner(enveloped, rsa-sha256, sha256, C14N 1.0)`, referência `#<Id>`, `X509Data` incluído; antes de assinar, `emission` confere `sha256(unsigned_xml) == approval.payload_snapshot["dps_sha256"]`; depois valida o resultado no XSD. `signxml` entra em `pyproject.toml`.
- **`DocumentStorage` (Protocol)** em `modules/documents/`: `FileDocumentStorage(STORAGE_DIR)` grava em `<tenant>/<request>/<tipo>-<uuid>.xml` (nome gerado pelo sistema), calcula SHA-256 e o confere na leitura; `save_document(session, request, tipo, content, chave, origem)` cria a linha em `documents`. `GET /documents/{id}` (gestor/operador, 404 entre escritórios, 409/500 se o hash não conferir) devolve o arquivo com `application/xml`; o PDF da etapa 8 reutiliza a rota.
- **Tabela `nfse_emissions` (migração `0005`):** `request_id`, `draft_versao`, `dps_id` (45), `situacao` (`sending|authorized|rejected|unavailable|blocked`, `CHECK`), `tentativas`, `http_status`, `chave_acesso`, `erros` (JSONB: lista de `{codigo, descricao, complemento}`), `mensagem`; uma linha por tentativa de emissão da mesma versão (reaproveitada nas retomadas).
- **Job `emit_nfse(request_id)` (worker)** em `modules/nfse/emission.py`, ordem fixa:
  1. trava a solicitação; exige `approved_emission`, senão sai sem efeito;
  2. exige aprovação `approve_emission` não usada com `approval_still_valid`; senão `emission_error` ("aprovação inválida: o rascunho mudou");
  3. exige URL e certificado utilizável; senão `blocked_credentialing` com o motivo;
  4. cria/retoma a linha de emissão (`sending`), **consulta `dps_exists`**: se já existe, recupera a chave e a NFS-e e segue para o passo 6 **sem enviar**;
  5. assina e envia com retentativas (recuo 5 s, 20 s, 60 s) apenas para falhas transitórias, repetindo a consulta antes de cada novo envio;
  6. trata o resultado: **autorizada** → guarda DPS assinada e NFS-e (`documents`), registra a chave, `approval.usado=True`, `transition(→ issued)`; **rejeitada** → grava os erros, `approval.usado=True`, `transition(→ emission_error)`; **401/403** → `blocked_credentialing`; **indisponível** → registra `unavailable`, não muda o estado.
  Cada etapa audita (`nfse_emission_*`) sem certificado, senha, XML completo ou documentos.
- **Disparo:** `approve` enfileira `emit_nfse` depois do `commit` da aprovação (a requisição não transmite); falha ao enfileirar não desfaz a aprovação e o gestor usa "Tentar emitir novamente". `POST /requests/{id}/retry-emission` (gestor, CSRF) aceita `approved_emission` e `blocked_credentialing` (esta volta a `approved_emission` pela máquina) e enfileira de novo; os demais estados → 409.
- **Estado `issued`:** na etapa 7 significa NFS-e autorizada; o DANFSe e `ready_to_send` chegam na etapa 8.
- **Painel:** o detalhe ganha o bloco "Emissão" (situação, tentativas, mensagem, erros com código e descrição, chave de acesso, links para os XMLs) e o botão de reenvio para o gestor.
- **Teste manual** `tests/manual/emit_restrita.py` (`RUN_NFSE_RESTRICTED=1`) emite uma DPS de exemplo com um certificado real de teste e imprime o resultado, para confirmar o formato da API e as suposições fiscais.
- **Testes sem rede real:** `respx` para o `HttpNfseClient`; `FakeNfseClient` para a emissão; um servidor HTTPS local com `CERT_REQUIRED` valida o mTLS por memfd; certificados A1 de teste gerados com `cryptography`.

## Risks / Trade-offs

- [Formato da API não verificado] → parser tolerante e isolado; teste manual obrigatório antes de usar de verdade; documentado.
- [Suposições fiscais da etapa 6 podem ser rejeitadas] → a rejeição vira `emission_error` legível; ajuste só em `fiscal_mapping.py`.
- [`GET /dps/{id}` exige que o certificado seja ator da nota (procurador pode não ser)] → se o `HEAD` confirmar a geração mas a chave não for recuperável, a solicitação vai a `emission_error` com a orientação de consultar o portal, sem reenviar.
- [Aprovação consumida e emissão rejeitada exige nova aprovação] → intencional: a aprovação cobre exatamente um XML.
- [memfd só no Linux] → fallback documentado para arquivo temporário `0600`.
- [Credenciamento ausente impede teste real] → todo o fluxo é coberto por fakes e servidor TLS local; sem certificado a solicitação fica `blocked_credentialing`.

## Migration Plan

`alembic upgrade head` (migração `0005`); montar `CERTS_DIR` somente leitura e um volume para `STORAGE_DIR`; definir `NFSE_BASE_URL` da Produção Restrita (documentada, não no código); cadastrar o certificado com `scripts/register_certificate.py`. Rollback: `alembic downgrade -1`; sem certificado, o sistema segue até a aprovação.

## Open Questions

- Nenhuma que altere specs ou tarefas; o formato exato da API e as suposições fiscais são verificados no teste manual.
