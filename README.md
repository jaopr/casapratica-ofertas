# CasaPrática Ofertas

Robô que escolhe ofertas de casa da Shopee e do Mercado Livre, publica em um canal do Telegram e manda uma cópia no seu privado para colar no Canal do WhatsApp. Roda no GitHub Actions, sem servidor.

## Como funciona

A cada 30 minutos, das 8h às 22h (Brasília), o robô:

1. lê seus comandos no Telegram;
2. junta as ofertas de `links.csv`, do comando `/add` e da Shopee (quando houver credenciais);
3. registra os preços, pontua de 0 a 100 e descarta o que não passa nos filtros;
4. publica **no máximo uma** oferta, a melhor, respeitando o limite do dia.

O banco SQLite fica na branch `data`, criada sozinha na primeira execução em `teste` ou `producao`. Ele é checado antes do ciclo e antes de salvar: com defeito, a execução falha e a última versão boa é mantida. **O repositório é público:** código, `links.csv`, banco e logs podem ser vistos por qualquer pessoa. Os Secrets não.

## Estado atual (23/12/2026)

- [x] Código, testes e branch `data` funcionando.
- [x] Modo `teste` validado no canal privado, com a cópia para o WhatsApp.
- [ ] Primeiro post em `@casapraticaofertass`.
- [ ] Agendamento ligado (`CRON_ATIVO`).
- [ ] Acesso à Open API da Shopee e validação da assinatura.
- [ ] Programa de afiliados do Mercado Livre.

## Configuração

### 1. Telegram

1. No [@BotFather](https://t.me/BotFather), envie `/newbot` e guarde o token. Não o envie a ninguém.
2. Crie o canal público e um canal privado de teste.
3. Nos dois, adicione o bot como administrador com permissão de **postar mensagens**.
4. Abra a conversa com o seu bot e toque em **Iniciar**. Sem isso, ele não consegue escrever para você.
5. No [@userinfobot](https://t.me/userinfobot), descubra o seu `chat_id`.
6. O canal de teste é privado e não tem @, então você precisa do id dele, que começa com `-100`.

### 2. Secrets

No GitHub: **Settings > Secrets and variables > Actions > Secrets > New repository secret**.

| Secret | Valor | Obrigatório |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | token do BotFather | sim |
| `TELEGRAM_CHANNEL` | `@nome_do_canal` | sim |
| `TELEGRAM_TEST_CHANNEL` | id do canal de teste (`-100...`) | para o teste |
| `TELEGRAM_ADMIN_CHAT_ID` | seu chat_id | sim |
| `SHOPEE_APP_ID`, `SHOPEE_SECRET` | credenciais da Open API | quando aprovado |
| `GEMINI_API_KEY` | chave do Google AI Studio | não |

### 3. Ajustes

Na aba **Variables** da mesma tela. Só crie o que quiser mudar.

| Variável | Padrão | O que faz |
|---|---|---|
| `CRON_ATIVO` | desligado | `true` liga o agendamento |
| `KILL_SWITCH` | desligado | `true` pausa toda a publicação |
| `MIN_SCORE` | 70 | nota mínima |
| `MAX_POSTS_PER_DAY` | 8 | posts por dia |
| `MIN_PRICE`, `MAX_PRICE` | 15, 300 | faixa de preço |
| `MIN_DISCOUNT` | 20 | desconto mínimo (%): o real ou, sem histórico, o declarado |
| `WINDOW_START`, `WINDOW_END` | 8, 22 | horário; para ampliar, mude também o cron em `robo.yml` |
| `REPEAT_DAYS` | 7 | dias sem repetir o produto |
| `RELEVANT_DROP` | 10 | queda (%) que permite repetir antes |
| `MIN_HISTORY_DAYS` | 7 | dias de preço para calcular o desconto real |
| `MANUAL_MAX_AGE_HOURS` | 24 | validade de um preço informado por você |
| `EXCLUDED_TERMS` | vazio | termos proibidos, separados por vírgula |
| `SHOPEE_KEYWORDS` | lista de casa | buscas na Shopee, separadas por vírgula |
| `GEMINI_ENABLED` | desligado | `true` usa o Gemini na frase de abertura |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | modelo |

## Cadastrar ofertas

Gere o link de afiliado no painel da loja. Links comuns de produto são recusados, porque não rendem comissão.

**Pelo Telegram (mais prático)**, no privado do bot:

```
/add https://link-de-afiliado | Organizador de gaveta | 39,90 | organização | 4,8 | 59,90 | https://link-da-foto
```

A ordem é link, título, preço, categoria, nota, preço anterior e foto. Só os três primeiros são obrigatórios; para pular um campo, deixe-o vazio entre as barras. Em vez do link da foto, você pode enviar a imagem com o `/add` na legenda.

O preço anterior serve para conferir o desconto mínimo e não aparece no post. A resposta avisa quando faltam a nota ou o preço anterior e quando a oferta não passaria nos filtros. Outros comandos: `/status`, `/pausar`, `/retomar`. O bot responde no ciclo seguinte.

**Pelo `links.csv`:**

```
link,titulo,preco,categoria,conferido_em,imagem,nota,vendas,comissao
https://link-de-afiliado,Organizador de gaveta,"39,90",organização,2026-12-22 09:30,,4.8,1500,8
```

`conferido_em` é quando você viu o preço. Depois de 24 horas a oferta deixa de valer, para o canal não anunciar preço velho. `comissao` é em %. Com a Open API ativa, um link comum da Shopee (`...-i.123.456`) pode ir sozinho na linha: o robô busca o resto.

## Pontuação

Desconto real 25, avaliações 20, vendas 15, comissão 20, relevância 10, qualidade do anúncio 10.

- Dado ausente sai da conta e o peso é redistribuído. Por isso, uma oferta manual com poucos dados tende a ter nota alta: nesse caso, o filtro é a sua escolha.
- O desconto real compara o preço com a mediana dos últimos 30 dias. Sem 7 dias de histórico, vale o desconto declarado (pela loja ou pelo preço anterior do `/add`), com peso 10, e o post não cita porcentagem.
- Nos dois casos, abaixo de `MIN_DISCOUNT` a oferta é descartada. Oferta manual sem histórico nem preço anterior passa sem essa conferência.
- Um produto conta como repetido se tiver o mesmo identificador ou, na mesma loja, as mesmas palavras no título. O mesmo produto com outro link **e** outro título ainda passa como novo: use sempre o título da loja.

## Validação

Em **Actions > Robô de ofertas > Run workflow**:

- [ ] `demo`: mostra no log posts fictícios, sem precisar de Secrets.
- [ ] `dry-run`: usa suas ofertas do `links.csv`, sem publicar nem salvar. Não lê comandos do Telegram.
- [ ] `teste`: publica no canal de teste e manda a cópia no privado. Ignora horário e intervalo.
- [ ] `producao`: primeiro post real.
- [ ] Criar a variável `CRON_ATIVO` com valor `true`.

## Pausar

O mais imediato é criar a variável `KILL_SWITCH=true`. Também funcionam um arquivo chamado `KILL_SWITCH` na raiz do repositório e o comando `/pausar`, lido no ciclo seguinte.

## Limitações

- **Mercado Livre:** a API recusou consultas sem token e o site bloqueia robôs. As ofertas entram por `/add` ou `links.csv`.
- **Shopee:** campos conferidos no explorer oficial. A assinatura veio de fonte não oficial e só poderá ser validada com as credenciais.
- **Agendamento:** o GitHub atrasa e pula execuções. Nas primeiras 29 horas (22 e 23/12), só 5 foram disparadas, em vez de uma a cada 30 minutos. Como cada execução publica no máximo um post, o limite diário pode não ser alcançado. O GitHub também desliga o cron de repositórios públicos após 60 dias sem atividade. Se parar, reative em Actions.

## Rodar no computador

```
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
.venv\Scripts\python -m src.main --mode demo
```
