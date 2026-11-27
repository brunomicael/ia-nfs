# Spec Delta

## MODIFIED Requirements

### Requirement: Registro em documents
Cada documento SHALL ter um registro com tipo (`dps_xml`, `nfse_xml`, `danfse_pdf`), caminho, hash, chave de acesso quando houver e origem, vinculado à solicitação.

#### Scenario: NFS-e emitida
- **WHEN** a NFS-e é autorizada
- **THEN** existe um registro `nfse_xml` com a chave de acesso e outro `dps_xml` da DPS assinada

#### Scenario: DANFSe gerado
- **WHEN** o DANFSe da NFS-e é gerado
- **THEN** existe um registro `danfse_pdf` com hash, a chave de acesso da NFS-e e a origem `gerador_danfse`

### Requirement: Download autenticado
`GET /documents/{id}` SHALL exigir sessão de gestor ou operador, devolver o arquivo e conferir o hash antes de entregar, e MUST responder 404 para documento de outro escritório.

#### Scenario: Download pelo operador
- **WHEN** um operador baixa o XML de uma NFS-e do seu escritório
- **THEN** recebe o arquivo com tipo `application/xml`

#### Scenario: Outro escritório
- **WHEN** o documento pertence a outro escritório
- **THEN** a resposta é 404

#### Scenario: Arquivo adulterado
- **WHEN** o conteúdo em disco não confere com o hash registrado
- **THEN** o download é recusado com erro de integridade

## ADDED Requirements

### Requirement: Exibição embutida do PDF
`GET /documents/{id}?inline=1` SHALL entregar um documento `danfse_pdf` com tipo `application/pdf` e disposição `inline`, para exibição no navegador, com as mesmas regras de sessão, escritório e hash do download. Para os demais tipos, o parâmetro MUST ser ignorado e o arquivo entregue como anexo.

#### Scenario: Visualização do DANFSe
- **WHEN** o gestor abre o DANFSe com `inline=1`
- **THEN** recebe o PDF com `Content-Disposition: inline`

#### Scenario: XML com inline
- **WHEN** um XML é pedido com `inline=1`
- **THEN** a resposta continua com `Content-Disposition: attachment`
