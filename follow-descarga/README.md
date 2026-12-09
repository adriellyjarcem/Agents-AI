# Follow de descarga

Acompanha as carretas da **descarga** nas listas postadas no grupo de logística do WhatsApp e mantém
uma planilha e um texto do follow sempre atualizados.

O monitor fica conectado ao WhatsApp. Alguns segundos depois de cada lista nova no grupo (inclusive
listas editadas ou apagadas), ele refaz o follow e grava, na pasta `saida`:

- `follow_descarga.xlsx`, com três abas:
  - **Carretas**: uma linha por carreta, com status, horários, quem postou e comentários do grupo.
  - **Alertas**: só as que saíram sem ✅ e as pendentes no fechamento.
  - **Follows**: os totais de cada follow.
- `follow_descarga.txt`: o "Follow Descarga" pronto para colar no grupo.

## Regras

- Só entram as carretas de descarga. **Escala, Transferência e Entrega ficam de fora.**
- O follow é montado **depois de cada "Status parque de Vasilhame" enviado de manhã** (05:00 às 11:59).
  O status enviado à noite é ignorado. A referência é a última carreta
  descarregada antes do status, e as carretas sem ✅ da lista anterior continuam no follow novo.
- **✅ = descarregou** (vale a primeira lista em que o ✅ aparece).
- **Saiu sem ✅**: a carreta estava numa lista e sumiu da seguinte sem ter recebido ✅. É um alerta, e
  é cancelado se ela voltar depois.
- **Continua na descarga**: a carreta estava na descarga e depois aparece na mensagem sem o título ou
  bloco de descarga (ex.: só na Escala). Um ✅ dado fora da descarga não conta.
- **Placa corrigida**: sumiu, mas na mesma lista apareceu outra placa com os mesmos produtos (ex.:
  7G87 → 7G86). Fica registrado, sem alerta.
- O próximo status fecha o follow; o que estiver sem ✅ fica "Pendente no fechamento".
- Listas sem o título DESCARGA / ROTELE / ZERO HUM também são reconhecidas: basta ter 3 ou mais
  carretas e 🚚 ou ✅.

## Instalar (uma vez)

1. Instale o Python ([python.org](https://www.python.org/downloads/)) e marque **"Add python.exe to PATH"**.
2. Coloque esta pasta **fora do OneDrive** (ex.: `C:\FollowDescarga`).
3. Dê dois cliques em `instalar.bat`.

## Ligar

1. Dê dois cliques em `iniciar.bat`.
2. Leia o **QR code** com o celular do número que está no grupo: WhatsApp → Configurações →
   Aparelhos conectados → Conectar um aparelho.
3. Na lista de grupos, digite o número do grupo do follow.

Pronto: a sessão e o grupo ficam salvos. Depois disso:

| Para | Faça |
|---|---|
| Rodar escondido, sem janela | Feche a janela e dê dois cliques em `iniciar_oculto.vbs` |
| Abrir sozinho com o Windows | Dois cliques em `ativar_inicio_automatico.bat` (rodar de novo desativa) |
| Parar | `parar.bat` |
| Ver o que aconteceu | Abrir o `monitor.log` |
| Trazer o histórico de antes de ligar | Arrastar o .zip exportado do grupo para cima de `importar_historico.bat` |
| Gravar a planilha em outra pasta (ex.: OneDrive) | `py monitor_follow.py --saida "C:\caminho"` e reiniciar |
| Trocar de grupo | `py monitor_follow.py --trocar-grupo` |

Se a planilha estiver aberta no Excel, o monitor espera e tenta de novo a cada minuto. Deixe o PC ligado
e sem suspensão.

## Sem o monitor (a partir de uma exportação)

```bash
py follow_descarga.py "C:\caminho\exportacao.zip" --saida "C:\caminho\da\pasta"
```

> O monitor usa a biblioteca **neonize**, que é um cliente **não oficial** do WhatsApp. Ele só lê
> mensagens, o que é de baixo risco. Mesmo assim, o mais seguro é usar um número dedicado que participe
> do grupo.
