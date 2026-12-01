# Checklist: teste real do menu automático com a Meta (tarefa 5.3)

Objetivo: confirmar, com o WhatsApp de verdade, que o menu e a coleta guiada funcionam e que **nada além do
permitido** sai sozinho. Marque cada item; anote data, número de teste e qualquer divergência na última seção.
Roteiro técnico de apoio: `tests/manual/auto_menu.py`.

## 0. Antes de começar (bloqueios)

- [ ] **Texto aprovado.** O responsável leu e aprovou os textos de `modules/intake_flow/catalog.py`
      (menu, perguntas, confirmações). Versão do catálogo aprovada: `__________`
- [ ] Número de teste (o seu WhatsApp, `WHATSAPP_TEST_TO`): `+55__________`
- [ ] Meta configurada: `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET`,
      `WHATSAPP_VERIFY_TOKEN` e o webhook público apontando para `/webhooks/whatsapp` (o `GET` de
      verificação responde 200).
- [ ] Ambiente de teste (não o de produção do escritório real).
- [ ] Um cliente ativo com **pelo menos 2 perfis de nota ativos** (para testar a lista de serviços) e o número
      de teste cadastrado como **contato autorizado** (`SEED_CONTACT_PHONE` no seed faz isso no primeiro cliente).
- [ ] Um segundo número, **não cadastrado**, para o teste de remetente desconhecido.

## 1. Verificar a aparência dos textos (script, sem ligar o menu)

```bash
RUN_AUTO_MENU=1 WHATSAPP_PHONE_NUMBER_ID=... WHATSAPP_ACCESS_TOKEN=... \
WHATSAPP_TEST_TO=+55... uv run python -m tests.manual.auto_menu
```
Antes, mande uma mensagem do seu celular ao número do negócio (abre a janela de 24 h).

- [ ] Chegaram 5 mensagens (menu, pergunta do valor, pergunta do serviço, 2 confirmações), todas em texto simples.
- [ ] Acentos, quebras de linha e numeração aparecem corretos no aparelho.
- [ ] Nenhuma mensagem tem valor, documento, link ou dado fiscal.

## 2. Ligar o menu (ordem importa)

- [ ] `AUTO_REPLIES_ENABLED=true` no `.env`; reiniciar `api` e `worker`.
- [ ] Painel → **Menu automático** → habilitar o escritório → salvar (aparece "Configuração salva").
- [ ] A tela mostra a chave geral como "ligada".

## 3. Cenários do cliente (do número cadastrado)

| # | Envie | Esperado | OK |
|---|---|---|---|
| 1 | `oi` | Chega o menu com as 7 opções; **nenhuma** solicitação na fila | [ ] |
| 2 | `oi` de novo logo em seguida | **Não** chega outro menu; a mensagem entra na fila normalmente | [ ] |
| 3 | `Bom dia, preciso de uma nota de R$ 1.500,00 de pintura` (em outro momento/conversa) | **Não** chega menu; segue para a IA como antes | [ ] |
| 4 | `oi`, depois `1` | Chega a pergunta do valor | [ ] |
| 5 | `quinhentos` | Chega "Não consegui entender…" repetindo a pergunta | [ ] |
| 6 | `R$ 1.500,00` | Chega a lista de serviços do cliente | [ ] |
| 7 | `9` (fora da lista) | Repete a pergunta; nenhum perfil novo é criado | [ ] |
| 8 | `1` (um serviço válido) | Pergunta do CPF/CNPJ | [ ] |
| 9 | `pular` | Pergunta da competência | [ ] |
| 10 | `pular` | Chega a confirmação "Recebi os dados da nota…" | [ ] |
| 11 | (painel) | Solicitação em **`awaiting_review`**, com DPS válida, valor e perfil escolhidos, prévia CBS/IBS e a linha do tempo com "Menu de opções enviado(a) automaticamente" por **Sistema** | [ ] |
| 12 | `oi`, depois `3` (após 6 h do último menu, ou em outro ambiente limpo) | Chega "Anotei o seu pedido…"; solicitação `needs_human` com intenção `recalcular_guia` | [ ] |
| 13 | `oi`, depois `texto qualquer` duas vezes | 1 lembrete e depois a mensagem segue para a análise normal | [ ] |
| 14 | `oi`, `1`, e não responder por 30 min, depois escrever `1500` | **Nada** foi enviado na expiração; a mensagem segue o tratamento normal | [ ] |

Observação: o limite é 1 menu por conversa a cada 6 h. Para repetir cenários, aguarde ou use outro contato.

## 4. O que **não** pode acontecer

- [ ] Do número **não cadastrado**: `oi` → **nenhuma** resposta; aparece na fila como `unknown_sender`.
- [ ] Contato com `autorizado_a_solicitar` desmarcado: `oi` → nenhuma resposta; `needs_human`.
- [ ] Cliente desativado: `oi` → nenhuma resposta.
- [ ] Com o escritório **desabilitado** no painel (mesmo com a chave do ambiente ligada): `oi` → nenhuma resposta.
- [ ] Com `AUTO_REPLIES_ENABLED=false` (mesmo com o escritório habilitado): `oi` → nenhuma resposta.
- [ ] Em nenhum momento chegou PDF, DANFSe, template, imagem ou mensagem com valor/chave de acesso sem o seu clique.

## 5. Fechar o ciclo da nota (a parte do gestor)

- [ ] Na solicitação do cenário 11: aprovar → emissão em Produção Restrita → DANFSe gerado → `ready_to_send`.
- [ ] Até aqui, o cliente **não** recebeu nada além das mensagens automáticas.
- [ ] Clicar em **Enviar ao cliente**: chega a mensagem com o PDF; o painel mostra entregue/lido.

## 6. Auditoria

- [ ] A linha do tempo mostra cada mensagem automática (menu, perguntas, confirmação) com autor "Sistema".
- [ ] Nenhum texto de mensagem aparece na auditoria (só o tipo e a versão do catálogo).
- [ ] Recusas aparecem como "Mensagem automática não enviada: <motivo>" (ex.: `menu_recente`).

## 7. Encerramento

- [ ] Tudo acima OK → registrar o resultado abaixo e no `README.md` (seção "Menu automático e coleta guiada",
      linha "Teste real"), marcar a tarefa 5.3 e arquivar com `/opsx:archive menu-saudacao-automatica`.
- [ ] Algo falhou → **desligar** (`AUTO_REPLIES_ENABLED=false` volta ao comportamento antigo na hora) e anotar.

### Registro do teste

- Data: `__________`  Responsável: `__________`  Versão do catálogo: `__________`
- Divergências / ajustes de texto pedidos:

  `______________________________________________________________________`
