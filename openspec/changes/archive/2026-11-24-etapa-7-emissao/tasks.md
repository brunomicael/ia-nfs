# Tasks

## 1. Configuração e proteção de ambiente

- [x] 1.1 Adicionar `signxml`; validar `NFSE_BASE_URL` em `Settings` (vazia aceita; host `*.nfse.gov.br` sem `producaorestrita` recusado; outros domínios aceitos) e documentar a URL restrita só em `.env.example`/README; testes unitários para produção, restrita, vazia e host de teste, e o teste existente que varre o código por URL de produção continua passando

## 2. Certificados e assinatura

- [x] 2.1 Implementar `modules/nfse/certificates.py` (`.pfx` em `CERTS_DIR`, senha por arquivo ou variável, validade, CNPJ do titular, motivos legíveis, nada sensível em mensagens) e `scripts/register_certificate.py` (confere CNPJ, `--procurador`, grava `client_credentials`, audita); testes com certificados A1 de teste gerados em `tmp_path` para válido, vencido, senha errada, ausente, credencial inativa, CNPJ diferente com e sem `--procurador`
- [x] 2.2 Implementar `modules/nfse/signer.py` (`signxml`, referência `#Id`, RSA-SHA256, C14N, X509Data; conferência do hash aprovado; validação do XSD após assinar); testes: assinatura verifica, DPS assinada valida no XSD, adulteração detectada, hash divergente recusa assinar, certificado/senha ausentes de qualquer mensagem

## 3. Documentos

- [x] 3.1 Implementar `modules/documents/` (`DocumentStorage`, `FileDocumentStorage` com SHA-256 e caminho gerado pelo sistema, `save_document`) e `GET /documents/{id}` (gestor/operador, 404 entre escritórios, recusa se o hash não conferir); testes: gravar e ler, caminho com `..` recusado, download pelo operador, outro escritório, arquivo adulterado

## 4. Cliente da API Nacional

- [x] 4.1 Implementar `modules/nfse/response_handler.py` (parser tolerante de autorização, rejeição, 401/403 e indisponibilidade, gzip+base64) e `FakeNfseClient`; testes com variações de capitalização, lista e objeto único de erros, XML ausente e resposta malformada
- [x] 4.2 Implementar `HttpNfseClient` (mTLS com certificado em memória por memfd e fallback `0600`, `HEAD/GET /dps/{id}`, `POST /nfse`, `GET /nfse/{chave}`, tempo limite, retentativa com recuo só para transitórios); testes com `respx` (corpo `dpsXmlGZipB64`, rejeição sem retentativa, 5xx e queda seguidos de sucesso, 401/403) e um servidor HTTPS local que exige certificado de cliente (aceita com o A1, recusa sem)

## 5. Emissão

- [x] 5.1 Criar a migração `0005` e o modelo `NfseEmission` (situação com `CHECK`, tentativas, chave, erros JSONB); testes de upgrade, downgrade e rejeição de situação inválida
- [x] 5.2 Implementar `modules/nfse/emission.py::emit_nfse` (pré-condições de aprovação, bloqueio por certificado/URL, consulta antes de enviar, assinatura, transmissão, tratamento de autorizada/rejeitada/401-403/indisponível, `approval.usado`, documentos, auditoria sem dados sensíveis); testes de integração com `FakeNfseClient` para cada cenário da spec, incluindo "DPS já autorizada sem POST", retomada após queda, aprovação usada/invalidada, estado errado e que nenhum `submit` ocorre sem aprovação
- [x] 5.3 Teste estático de que só `emission.py` chama `submit` e job `emit_nfse` registrado no worker (`jobs.py`, fila com `enqueue_emission`); teste de ponta a ponta com `rq.SimpleWorker`: aprovar → emissão → `issued` com documentos

## 6. API e painel

- [x] 6.1 Fazer `approve` (JSON e painel) enfileirar a emissão após o `commit` sem transmitir na requisição, e implementar `POST /requests/{id}/retry-emission` (gestor, CSRF; 409 em estado inadequado; `blocked_credentialing` volta a `approved_emission`); testes: aprovação enfileira e responde sem transmitir, falha de fila não desfaz a aprovação, reenvio nos estados permitidos e recusado nos demais, 403 para operador
- [x] 6.2 Mostrar no detalhe o bloco "Emissão" (situação, tentativas, erros com código e descrição, chave de acesso, links dos XMLs) e o botão "Tentar emitir novamente" para o gestor; testes de painel para `blocked_credentialing`, `emission_error` com códigos, `issued` com download e visão do operador sem botão

## 7. Documentação, teste manual e verificação final

- [x] 7.1 Criar `tests/manual/emit_restrita.py` (`RUN_NFSE_RESTRICTED=1`, certificado real de teste, imprime o resultado) e atualizar `README.md` e `CLAUDE.md` (certificado, `NFSE_BASE_URL`, volumes, formato da API **não verificado**, suposições fiscais, estado atual, F7); verificar na stack Docker: aprovar uma solicitação sem certificado leva a `blocked_credentialing` com o motivo, e, depois de cadastrar um certificado de teste e apontar `NFSE_BASE_URL` para um servidor de simulação local, o reenvio emite e a NFS-e simulada fica `issued` com o XML baixável _Nota: no Docker foi verificado o bloqueio sem certificado/URL (`blocked_credentialing` com o motivo); o reenvio com certificado e servidor simulado ficou coberto pelos testes automatizados (servidor HTTPS mTLS local e worker RQ real), não pelo Compose._
- [x] 7.2 Verificar as regras invioláveis (2: nada emitido sem aprovação; 3: só Produção Restrita; 7: certificado e senha fora de código, banco e log) e rodar `scripts/check.sh` e `openspec validate etapa-7-emissao --strict`; fazer o commit em inglês com a suíte passando

## Workflow follow-up

- Arquivar a mudança (`/opsx:archive`) após a revisão.
