# XSDs oficiais da NFS-e Nacional

Fonte: Portal NFS-e Nacional → Biblioteca → Documentação técnica (documentação atual)
<https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica>

| Item | Valor |
|---|---|
| Pacote | `nfse-esquemas_xsd-v1-01-20260209.zip` |
| Data do pacote | 2026-02-09 |
| SHA-256 do zip | `e7935cbd9470527c6cc32984c1b2263e614183bf0139ce2733eaaed2de9a8072` |
| Versão do leiaute usada | `1.01` (`resources/nfse/xsd/1.01/`, de `Schemas/1.01/` do zip) |
| Configuração | `NFSE_XSD_VERSION=1.01` |

Os arquivos de `1.01/` são **cópias sem alteração** do pacote oficial; `1.01/MANIFEST.sha256` guarda o
hash de cada um e um teste impede edição acidental. Para atualizar a versão: baixar o novo pacote,
substituir a pasta, regenerar o manifesto, atualizar esta tabela e rodar a suíte (incluindo a
regressão do ajuste abaixo).

## Ajuste aplicado em memória (não altera os arquivos)

O padrão do tipo `TSSerieDPS` em `tiposSimples_v1.01.xsd` é `^0{0,4}\d{1,5}$`. Em XSD, `^` e `$` são
texto literal (não âncoras), então nenhum valor comum de série (`1`, `00001`) é aceito por um
validador XSD estrito. O validador do sistema troca, **apenas em memória**, esse padrão por
`0{0,4}[0-9]{1,5}` (mesma intenção). Se o texto original deixar de existir no arquivo (nova versão do
XSD), o carregamento falha com erro explícito para que a decisão seja revista.
