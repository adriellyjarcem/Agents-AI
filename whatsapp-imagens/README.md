# Informe Estoque Visual: WhatsApp → planilha

Script em Python que pega as imagens do **Informe Estoque Visual** enviadas num grupo
do WhatsApp, **lê cada imagem** e lança os números numa planilha Excel.

A leitura é feita **no próprio computador**, com OCR (biblioteca RapidOCR): sem API, sem
internet e sem custo por imagem. Leva cerca de 1 segundo por imagem.

## O que vai para a planilha

- **Resumo**: uma linha por informe: data, unidade, total Tamborado/Grelhado, total A Tamborar,
  Aguardando reanálise, Estoque total visual, Carregamento D-1, Produção D-1, Expedição (t),
  TT veículos, Veículos em fila, Gusa irregular, Cargas de lingoteira, **Conferência**, e
  quem enviou, quando, e um link para a imagem.
- **Detalhe**: uma linha por item das tabelas Tamborado/Grelhado e A Tamborar (os itens
  mudam de unidade para unidade, ex.: "Aciária" em Ribas, "(P) Média de 0,130" em Corumbá).
- **Ignoradas**: imagens do grupo que não eram informe (fotos, prints), para não serem lidas de novo.

A coluna **Conferência** fica amarela quando algo precisa de um olhar humano:
- as contas do próprio informe não batem (itens não somam o total, ou Tamborado + A Tamborar ≠ Estoque total);
- algum campo ficou sem valor;
- o OCR leu um número com baixa confiança ("leitura incerta").

## Instalar (uma vez)

Requer Python 3.10 ou mais novo ([python.org](https://www.python.org/downloads/); na instalação,
marque **"Add python.exe to PATH"**).

**No Windows:** dê dois cliques em `instalar.bat`. Ele acha o Python, instala as bibliotecas e
testa; se algo der errado, diz o que fazer.

**Pelo cmd:** dentro da pasta `whatsapp-imagens`:

```bash
py -m pip install -r requirements.txt
```

Os modelos de OCR vêm junto com a biblioteca; a leitura das imagens funciona sem internet.

## Modo automático (tempo real), recomendado

O monitor fica conectado ao WhatsApp e lança cada informe na planilha **assim que ele chega no grupo**.

1. Dê dois cliques em `iniciar_monitor.bat`.
2. Na primeira vez aparece um **QR code** (na janela e numa imagem que abre sozinha). No celular do
   número que está no grupo: **WhatsApp → Configurações → Aparelhos conectados → Conectar um aparelho**
   e leia o QR code.
3. O monitor lista os grupos do número: digite o número do grupo dos informes.
4. Pronto. A sessão e o grupo ficam salvos; das próximas vezes ele já conecta sozinho.

Depois dessa primeira vez, dá para rodar **sem janela nenhuma**:

| Arquivo | O que faz |
|---|---|
| `iniciar_oculto.vbs` | inicia o monitor escondido, em segundo plano |
| `parar_monitor.bat` | para o monitor (escondido ou com janela) |
| `ativar_inicio_automatico.bat` | inicia escondido sempre que você entra no Windows (rodar de novo desativa) |
| `monitor.log` | tudo o que o monitor fez: conexões, imagens recebidas, informes lançados, erros |

**Salvar a planilha também em outra pasta** (ex.: OneDrive/SharePoint, para o dashboard): rode uma vez
no cmd, na pasta do monitor, com o caminho entre aspas:

```bash
py monitorar_grupo.py --copiar-para "C:\caminho\da\pasta"
```

Depois de cada lançamento, o monitor grava a planilha na pasta dele e salva uma cópia nessa pasta
(com o mesmo nome, `estoque_visual.xlsx`). Se a cópia estiver aberta por alguém ou o OneDrive
estiver fora do ar, ele tenta de novo a cada minuto: os dados nunca deixam de ser lançados na planilha
principal. Para parar de copiar: `py monitorar_grupo.py --sem-copia`. Com o monitor oculto rodando,
o comando só salva a configuração: reinicie o monitor (`parar_monitor.bat` e `iniciar_oculto.vbs`).

Só roda um monitor por vez: se tentar abrir outro, ele avisa e não abre. Se o WhatsApp pedir um
QR code novo com o monitor escondido, a imagem do QR code abre sozinha na tela.

O que é bom saber:
- **O PC precisa estar ligado** (e sem entrar em suspensão: Configurações → Sistema → Energia).
  Mensagens que chegam com o PC desligado são entregues quando o monitor volta a conectar.
- Se a planilha estiver **aberta no Excel**, o lançamento espera e tenta de novo a cada minuto;
  feche a planilha para os dados entrarem. Nada se perde: cada imagem é salva em `imagens/`
  (com um `.json` de quem enviou e quando) antes de ser lançada, e o que ficou pendente é lançado
  quando o monitor abre de novo.
- O histórico do que aconteceu fica em `monitor.log`.
- Para trocar de grupo: `py monitorar_grupo.py --trocar-grupo`.
- Se o celular desconectar o aparelho, o monitor pede um QR code novo.
- Imagens enviadas **antes** de conectar o monitor não são pegas: para essas, use o modo manual abaixo.

> ⚠️ O monitor usa a biblioteca **neonize**, um cliente **não oficial** do WhatsApp (o WhatsApp não
> oferece API para ler grupos comuns). Ele só lê mensagens, o que é de baixo risco, mas o WhatsApp
> pode bloquear números que usam clientes não oficiais. O mais seguro é usar um **número dedicado**
> (um chip só para isso) adicionado ao grupo.

## Visitas (mensagens e fotos de um contato)

O mesmo monitor também coleta as **visitas** que uma pessoa manda numa conversa individual com o
número conectado. Cada visita é o que vem entre duas linhas de traços (`-----------`), e para cada uma
é criada uma pasta:

```
Relatórios de visita\
  2026-11-19 10h41 - Terminal do Breja\
    Foto 01 - 10h42.jpg
    Foto 02 - 10h42.jpg
    Informações da visita.txt   (data, quem enviou, situação e todas as mensagens em ordem)
    visita.json                 (as mesmas informações, para gerar relatórios depois)
```

- O nome da pasta usa a data, a hora da primeira mensagem e a **primeira linha do texto**.
- Fotos, vídeos, áudios e documentos vão para a pasta, numerados e com o horário; localizações viram
  um link do Google Maps no `.txt`. Fotos encaminhadas e mensagens editadas são indicadas.
- A pasta é atualizada a cada mensagem. A visita fica "em andamento" até chegar o próximo separador.
- **Edições e exclusões** no WhatsApp atualizam a pasta (foto apagada sai da pasta; título editado
  renomeia a pasta). Se um separador for apagado e duas visitas virarem uma, a pasta que sobrou vai para
  `_descartadas` (nada é apagado).
- Mensagens de outras conversas, de grupos e as respostas do próprio número são ignoradas.
- Se o OneDrive estiver indisponível, as mensagens ficam guardadas na pasta `visitas` do monitor e as
  pastas são montadas quando ele voltar.
- Só são coletadas as mensagens que chegam **depois** de configurar.

**Configurar (uma vez)**, no cmd, na pasta do monitor:

```bash
py monitorar_grupo.py --visitas-contato "67 99999-9999" --visitas-pasta "C:\caminho\Relatórios de visita"
```

O contato pode ser o número com DDD (com ou sem o 9 e o +55) ou o nome salvo na agenda. Depois,
reinicie o monitor (`parar_monitor.bat` e `iniciar_oculto.vbs`). Para desligar: `--sem-visitas`.

**Visitas numa pasta separada, sem parar o monitor do estoque:** copie os arquivos do zip para outra
pasta (ex.: `C:\MonitorVisitas`) e, nela, rode:

```bash
py monitorar_grupo.py --sem-estoque --visitas-contato "67 99999-9999" --visitas-pasta "C:\caminho\Relatórios de visita"
```

Aparece um QR code: leia no celular em **Aparelhos conectados → Conectar um aparelho** (o WhatsApp
aceita até 4 aparelhos conectados no mesmo número). Essa pasta vira um segundo monitor, com sessão,
log, `parar_monitor.bat`, `iniciar_oculto.vbs` e início automático próprios; o do estoque continua rodando.

**Visitas antigas (recebidas antes de ligar o monitor):** exporte a conversa com a pessoa no celular
(conversa → ⋮ → **Mais** → **Exportar conversa** → **Incluir mídia**), salve o `.zip` no computador e
**arraste o `.zip` para cima do `importar_visitas.bat`** da pasta do monitor das visitas (ou, no cmd:
`py importar_visitas.py "caminho\do\arquivo.zip"`).

- Cria as pastas das visitas antigas do mesmo jeito que o monitor, na pasta configurada.
- Pula o que o monitor já coletou e pode ser rodado de novo sem duplicar; pode rodar com o monitor ligado.
- Na primeira vez pergunta quem é a pessoa que manda as visitas (a exportação traz as suas mensagens também).
- Mensagens apagadas e figurinhas são ignoradas; mensagens editadas entram com o texto final.
- Na exportação os horários vêm só com hora e minuto, e fotos encaminhadas não vêm marcadas.

## Modo manual (exportação da conversa)

Útil para lançar o histórico antigo. No celular: abra o grupo → ⋮ → **Mais** → **Exportar conversa**
→ **Incluir mídia**. Salve o `.zip` numa pasta e rode:

```bash
py coletar_imagens.py pasta_das_exportacoes --grupo "Estoque Gusa"
```

`--grupo` aceita parte do nome, sem diferenciar maiúsculas e acentos. Se a pasta tiver vários
grupos e você não disser qual, o script lista os grupos encontrados. Também dá para apontar
direto para um `.zip`. Rodar de novo com uma exportação mais nova só acrescenta os informes novos.

| Opção | O que faz |
|---|---|
| `--planilha estoque.xlsx` | planilha de saída (padrão `estoque_visual.xlsx`) |
| `--pasta-imagens pasta` | onde guardar as cópias das imagens (padrão `imagens/` ao lado da planilha) |
| `--desde 01/11/2026` / `--ate 30/11/2026` | filtra pela data de envio |
| `--remetente "Maria"` | só imagens de quem tem esse nome |
| `--mes-primeiro` | se o celular exporta datas no formato americano (MM/DD) |

## Follow de descarga (grupo de logística)

`follow_descarga.py` lê a exportação do grupo de logística e acompanha as carretas da **descarga** nas
listas que são reenviadas a cada atualização (blocos ROTELE / ZERO HUM / "🚚DESCARGA dd/mm").
**Escala, Transferência e Entrega ficam de fora.**

- O follow é montado **depois de cada "Status parque de Vasilhame"**. A referência é a última carreta
  descarregada (✅) antes do status; as carretas sem ✅ da última lista antes do status continuam no follow.
- **✅ = descarregou** (vale a primeira lista em que o ✅ aparece).
- **Saiu sem ✅**: a carreta estava numa lista e sumiu da seguinte sem ter recebido ✅ (alerta). Se ela
  voltar depois, o alerta é cancelado.
- Carreta que estava na descarga e depois aparece **sem o título/bloco de descarga** (ex.: só na Escala
  ou na Transferência) continua valendo como descarga; um ✅ dado fora da descarga não conta. Lista
  postada sem o título "DESCARGA" também é reconhecida (3 ou mais carretas com 🚚 ou ✅).
- **Placa corrigida**: sumiu, mas na mesma lista apareceu outra placa com os mesmos produtos
  (ex.: 7G87 → 7G86). Fica registrado, sem alerta.
- O próximo status fecha o follow: o que estiver sem ✅ fica "Pendente no fechamento".
- Mensagens soltas que citam a placa (ex.: "9A10 foi retirado 4 bc 350ml") vão para a coluna Comentários.

No celular: grupo → ⋮ → Mais → Exportar conversa (sem mídia basta). Depois, no cmd:

```bash
py follow_descarga.py "C:\caminho\LOGÍSTICA - PUXADA#RETORNO.zip" --saida "C:\caminho\da\pasta"
```

Gera `follow_descarga.xlsx` (abas Carretas, Alertas e Follows) e `follow_descarga.txt` (o "Follow
Descarga" pronto para colar no grupo, o mais recente primeiro). Cada execução refaz os arquivos a partir
da exportação inteira. Aceita exportação do Android e do iPhone.

### Follow ao vivo (ligado no WhatsApp)

O monitor também pode acompanhar o grupo de logística sozinho: guarda cada mensagem de texto do grupo
(com edições e mensagens apagadas) e, alguns segundos depois de cada lista nova, refaz o follow com as
mesmas regras e grava `follow_descarga.xlsx` e `follow_descarga.txt` na pasta escolhida. O número
conectado precisa participar do grupo.

Configurar (uma vez), no cmd, na pasta do monitor:

```bash
py monitorar_grupo.py --follow-grupo "LOGÍSTICA - PUXADA" --follow-saida "C:\caminho\Follow descarga"
```

Trazer o histórico de antes de ligar (uma vez; não duplica o que o monitor já recebeu):

```bash
py follow_ao_vivo.py --importar "C:\caminho\LOGÍSTICA - PUXADA#RETORNO.zip"
```

Depois, reinicie o monitor (`parar_monitor.bat` e `iniciar_oculto.vbs`). Se a planilha estiver aberta
no Excel ou o OneDrive fora, o monitor tenta de novo a cada minuto. Para desligar: `--sem-follow`.

## Testar a leitura de uma imagem

```bash
py leitor_informe.py imagem.jpg
py leitor_informe.py imagem.jpg --caixas   # mostra tudo o que o OCR enxergou
```

Útil se um informe novo vier com um layout diferente e algum campo não for lido.

## Como a leitura funciona

1. A imagem é padronizada no tamanho e endireitada se estiver levemente torta (foto da tela).
2. O OCR acha cada texto da imagem e a sua posição.
3. Cada campo é localizado pelo **rótulo** ("Carregamento D-1:", "TT Veículos:", "Total:"...) e o
   valor é o número à direita, alinhado na mesma linha e no mesmo painel. Por isso o script não
   depende de posições fixas e aceita as diferenças entre as unidades.
4. Se o número não foi encontrado, a célula é recortada, limpa das linhas da tabela e lida sozinha.

Testado com os informes de Ribas do Rio Pardo e Corumbá, inclusive em versões degradadas
(JPEG muito comprimido, imagem pequena, grande, desfocada e girada 1,5°): todos os campos corretos.
