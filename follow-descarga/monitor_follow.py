#!/usr/bin/env python3
"""
Monitor do follow de descarga: fica conectado ao WhatsApp, guarda cada mensagem de texto do grupo de
logística e, a cada lista nova, refaz o follow (regras em follow_descarga.py) e grava a planilha e o
texto na pasta de saída.

Como funciona:
  - Entra no WhatsApp como "aparelho conectado" (biblioteca neonize). Na primeira vez mostra um QR code:
    no celular, WhatsApp > Configurações > Aparelhos conectados > Conectar um aparelho.
  - Na primeira vez também pergunta qual grupo acompanhar (ou use --grupo) e guarda em config.json.
  - Cada mensagem do grupo vai para um registro local (pasta "registro"), com edições e exclusões.
    Alguns segundos depois da última mensagem (as listas chegam em rajadas), o follow é refeito.
  - Planilha aberta no Excel ou pasta de saída indisponível: tenta de novo a cada minuto; nada se perde.

Uso:
    py monitor_follow.py                                   # primeira vez: QR code + escolha do grupo
    py monitor_follow.py --grupo "PUXADA#RETORNO" --saida "C:\\...\\Follow descarga"
    py monitor_follow.py --importar "exportacao.zip"       # traz o histórico (pode com o monitor ligado)
    py monitor_follow.py --trocar-grupo                    # escolher outro grupo

Atenção: é um cliente não oficial do WhatsApp. O ideal é usar um número dedicado que participe do grupo.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import queue
import re
import socket
import sys
import tempfile
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA))

try:
    import follow_descarga as fd  # noqa: E402
except ModuleNotFoundError as erro:
    sys.exit(f"Falta a biblioteca '{erro.name}'. Rode o instalar.bat, ou: py -m pip install -r requirements.txt")

ARQUIVO_CONFIG = PASTA / "config.json"
ARQUIVO_SESSAO = "sessao_whatsapp.sqlite3"  # criado na pasta do monitor
ARQUIVO_QR = PASTA / "qrcode_whatsapp.png"
ARQUIVO_PARAR = PASTA / "parar.flag"  # criado pelo parar.bat
ARQUIVO_PID = PASTA / "monitor.pid"
PASTA_REGISTRO = PASTA / "registro"
SAIDA_PADRAO = PASTA / "saida"
# Só uma cópia do monitor por pasta (porta local, não abre nada para a rede)
PORTA_TRAVA = 50000 + int(hashlib.sha1(str(PASTA).casefold().encode()).hexdigest(), 16) % 1000
SAIDA_JA_RODANDO = 3
ESPERA_FOLLOW = 8          # segundos sem mensagem nova antes de refazer o follow
ESPERA_TENTAR = 60         # segundos entre tentativas quando a planilha está aberta / pasta indisponível
JANELA_DUPLICADA = timedelta(minutes=2)
TIPO_REVOGAR, TIPO_EDICAO = 0, 14  # ProtocolMessage: mensagem apagada / editada

log = logging.getLogger("follow")


# --------------------------------------------------------------------------- utilidades


def configurar_log(arquivo: bool = True) -> None:
    formato = logging.Formatter("%(asctime)s  %(message)s", "%d/%m/%Y %H:%M:%S")
    tela = logging.StreamHandler(sys.stdout)
    tela.setFormatter(formato)
    log.addHandler(tela)
    if arquivo:
        f = logging.FileHandler(PASTA / "monitor.log", encoding="utf-8")
        f.setFormatter(formato)
        log.addHandler(f)
    log.setLevel(logging.INFO)
    log.propagate = False  # o neonize configura o log geral; evita mensagens duplicadas


def ler_config() -> dict:
    try:
        return json.loads(ARQUIVO_CONFIG.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def salvar_config(config: dict) -> None:
    ARQUIVO_CONFIG.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", sem_acento).strip().casefold()


def chave_jid(jid) -> str:
    return f"{jid.User}@{jid.Server}"


def para_datahora(timestamp: int) -> datetime:
    # O neonize entrega o horário em milissegundos; aceita segundos por garantia
    return datetime.fromtimestamp(timestamp / 1000 if timestamp > 10**11 else timestamp)


def processo_vivo(pid: int) -> bool:
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        codigo = ctypes.c_ulong()
        vivo = k.GetExitCodeProcess(h, ctypes.byref(codigo)) and codigo.value == 259  # STILL_ACTIVE
        k.CloseHandle(h)
        return bool(vivo)
    try:
        os.kill(pid, 0)  # Linux/Mac: sinal 0 só confere se o processo existe
        return True
    except OSError:
        return False


def monitor_rodando() -> bool:
    try:
        pid = int(ARQUIVO_PID.read_text().strip())
    except (OSError, ValueError):
        return False
    return pid != os.getpid() and processo_vivo(pid)


@contextmanager
def trava_de_arquivo(caminho: Path):
    """Só um programa por vez mexe no registro (o monitor e a importação do histórico)."""
    while True:
        try:
            fd_ = os.open(caminho, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd_, str(os.getpid()).encode())
            os.close(fd_)
            break
        except FileExistsError:
            try:
                dono = int(caminho.read_text().strip() or 0)
            except (OSError, ValueError):
                dono = 0
            if dono and not processo_vivo(dono):
                caminho.unlink(missing_ok=True)  # quem travou foi fechado no meio
                continue
            time.sleep(0.3)
    try:
        yield
    finally:
        caminho.unlink(missing_ok=True)


# --------------------------------------------------------------------------- mensagens do WhatsApp


def _texto(m) -> str:
    if m.conversation:
        return m.conversation
    if m.HasField("extendedTextMessage"):
        return m.extendedTextMessage.text
    return ""


def interpretar(evento) -> dict | None:
    """Mensagem de texto, edição ou exclusão -> registro simples (o resto é ignorado)."""
    info, m = evento.Info, evento.Message
    origem = info.MessageSource
    base = {"id": info.ID, "quando": para_datahora(info.Timestamp).isoformat(),
            "remetente": info.Pushname or ("eu" if origem.IsFromMe else "")}
    if m.HasField("editedMessage"):  # edição embrulhada (formato mais novo)
        m = m.editedMessage.message
    if m.HasField("protocolMessage"):
        pm = m.protocolMessage
        if pm.type == TIPO_EDICAO:
            texto = _texto(pm.editedMessage)
            return {**base, "tipo": "edicao", "alvo": pm.key.ID, "texto": texto} if texto else None
        if pm.type == TIPO_REVOGAR:
            return {**base, "tipo": "apagada", "alvo": pm.key.ID}
        return None
    texto = _texto(m)
    return {**base, "tipo": "msg", "texto": texto} if texto else None


def _normal(texto: str) -> str:
    return re.sub(r"\s+", " ", texto or "").strip().casefold()


class Registro:
    """Mensagens do grupo guardadas em registro/mensagens.jsonl (uma linha por mensagem, edição ou exclusão)."""

    def __init__(self, pasta: Path, saida: Path):
        self.pasta = pasta
        self.arquivo = pasta / "mensagens.jsonl"
        self.saida = saida
        pasta.mkdir(parents=True, exist_ok=True)
        self._trava_thread = threading.Lock()

    @contextmanager
    def _trava(self):
        with self._trava_thread, trava_de_arquivo(self.pasta / ".trava"):
            yield

    def _ler(self) -> list[dict]:
        if not self.arquivo.exists():
            return []
        saida = []
        for linha in self.arquivo.read_text(encoding="utf-8").splitlines():
            try:
                saida.append(json.loads(linha))
            except json.JSONDecodeError:
                continue  # linha cortada (PC desligou no meio da gravação)
        return saida

    def _acrescentar(self, registros: list[dict]) -> None:
        with self.arquivo.open("a", encoding="utf-8") as f:
            for r in registros:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def registrar(self, evento) -> bool:
        dado = interpretar(evento)
        if dado is None:
            return False
        with self._trava():
            if dado["tipo"] == "msg" and dado["id"] in {r.get("id") for r in self._ler() if r["tipo"] == "msg"}:
                return False  # o WhatsApp às vezes entrega a mesma mensagem de novo
            self._acrescentar([dado])
        return True

    def mensagens(self) -> list[fd.Mensagem]:
        """Mensagens em ordem de horário, já com edições e exclusões aplicadas."""
        registros = self._ler()
        msgs = {}
        for ordem, r in enumerate(registros):
            if r["tipo"] == "msg":
                msgs.setdefault(r["id"], {**r, "ordem": ordem})
        for r in registros:  # edições e exclusões podem chegar antes da mensagem original
            if r["tipo"] == "edicao" and r["alvo"] in msgs:
                msgs[r["alvo"]]["texto"] = r["texto"]
            elif r["tipo"] == "apagada":
                msgs.pop(r["alvo"], None)
        ordenadas = sorted(msgs.values(), key=lambda m: (m["quando"], m["ordem"]))
        return [fd.Mensagem(datetime.fromisoformat(m["quando"]), m.get("remetente") or "?", m["texto"].strip())
                for m in ordenadas]

    def importar(self, exportacao: Path) -> tuple[int, int]:
        """Acrescenta as mensagens da exportação que ainda não estão no registro. Devolve (novas, puladas)."""
        with tempfile.TemporaryDirectory() as tmp:
            exportadas = fd.ler_exportacao(fd.achar_txt(exportacao, Path(tmp)))
        with self._trava():
            atuais = [(m.quando, _normal(m.texto)) for m in self.mensagens()]
            ids = {r.get("id") for r in self._ler()}
            novas, puladas = [], 0
            for i, m in enumerate(exportadas):
                normal = _normal(m.texto)
                chave = f"{m.quando.isoformat()}|{m.remetente}|{normal}|{i}"
                ident = "exp-" + hashlib.sha1(chave.encode()).hexdigest()[:16]
                repetida = any(t == normal and abs(q - m.quando) <= JANELA_DUPLICADA for q, t in atuais)
                if ident in ids or repetida or not normal:
                    puladas += 1
                    continue
                novas.append({"id": ident, "tipo": "msg", "quando": m.quando.isoformat(),
                              "remetente": m.remetente, "texto": m.texto, "importada": True})
                atuais.append((m.quando, normal))
            if novas:
                self._acrescentar(novas)
        return len(novas), puladas

    def publicar(self) -> str | None:
        """Refaz o follow e grava planilha + texto na saída. Levanta OSError se não der para gravar."""
        with self._trava():  # o monitor e a importação do histórico não gravam ao mesmo tempo
            return self._publicar()

    def _publicar(self) -> str | None:
        mensagens = self.mensagens()
        follows = fd.acompanhar(mensagens) if mensagens else []
        if not follows:
            return None
        if not self.saida.is_dir() and self.saida.parent.is_dir():
            self.saida.mkdir()
        if not self.saida.is_dir():
            raise FileNotFoundError(f"a pasta {self.saida} não existe ou o OneDrive não está sincronizado")
        planilha, texto = self.saida / "follow_descarga.xlsx", self.saida / "follow_descarga.txt"
        # Grava num temporário e troca de uma vez: quem lê a pasta nunca pega o arquivo pela metade
        tmp_planilha = planilha.with_name(f"~tmp{os.getpid()}_" + planilha.name)
        try:
            fd.salvar_planilha(follows, tmp_planilha)
            os.replace(tmp_planilha, planilha)
        finally:
            tmp_planilha.unlink(missing_ok=True)
        textos = [fd.texto_follow(f) for f in reversed(follows)]
        tmp_texto = texto.with_name(f"~tmp{os.getpid()}_" + texto.name)
        tmp_texto.write_text(("\n\n" + "-" * 40 + "\n\n").join(textos) + "\n", encoding="utf-8-sig")
        os.replace(tmp_texto, texto)
        st = [c.status for c in follows[-1].carretas.values()]
        return (f"{len(st)} carretas, {st.count('Descarregou ✅')} descarregaram, "
                f"{st.count('Saiu sem ✅')} saíram sem ✅")


# --------------------------------------------------------------------------- monitor


class Monitor:
    def __init__(self, config: dict):
        self.config = config
        self.registro = Registro(PASTA_REGISTRO, Path(config.get("saida") or SAIDA_PADRAO))
        self.grupo_jid = config.get("grupo_jid")
        self.grupo_nome = config.get("grupo_nome", "")
        self.fila: queue.Queue = queue.Queue()
        self.conectado = threading.Event()
        self.encerrar = threading.Event()
        self.trava = threading.Lock()
        self.antes_da_escolha: list = []  # mensagens de grupo que chegaram antes de achar o grupo
        self.pendente = True               # ao abrir, refaz o follow uma vez
        self.ultima_msg = 0.0
        self.ultima_tentativa = 0.0
        self._aviso = None

    # ---------------------------------------------------------------- eventos do WhatsApp

    def ao_receber_qr(self, _cliente, dados: bytes) -> None:
        import segno
        qr = segno.make_qr(dados)
        qr.save(ARQUIVO_QR, scale=8, border=4)
        log.info("Leia o QR code com o celular do número que está no grupo:")
        log.info("  WhatsApp > Configurações > Aparelhos conectados > Conectar um aparelho")
        log.info(f"  (o QR code também foi salvo em {ARQUIVO_QR.name} e aberto na tela)")
        try:
            qr.terminal(compact=True)
        except Exception:
            pass
        if hasattr(os, "startfile"):
            try:
                os.startfile(ARQUIVO_QR)  # abre a imagem no Windows (útil no modo oculto)
            except OSError:
                pass

    def ao_conectar(self, _cliente, _evento) -> None:
        ARQUIVO_QR.unlink(missing_ok=True)
        log.info("Conectado ao WhatsApp.")
        self.conectado.set()

    def ao_desconectar_sessao(self, _cliente, _evento) -> None:
        log.error("O celular desconectou este aparelho. Rode de novo para ler um novo QR code.")
        (PASTA / ARQUIVO_SESSAO).unlink(missing_ok=True)
        self.encerrar.set()

    def ao_receber_mensagem(self, cliente, evento) -> None:
        origem = evento.Info.MessageSource
        if not origem.IsGroup:
            return
        with self.trava:
            if self.grupo_jid is None:
                self.antes_da_escolha.append(evento)
                return
        if chave_jid(origem.Chat) == self.grupo_jid:
            self.fila.put(evento)

    # ---------------------------------------------------------------- escolha do grupo

    def escolher_grupo(self, cliente, nome_pedido: str | None) -> bool:
        grupos = sorted(cliente.get_joined_groups(), key=lambda g: g.GroupName.Name.casefold())
        if not grupos:
            log.error("Este número não participa de nenhum grupo.")
            return False
        if nome_pedido:
            alvo = normalizar(nome_pedido)
            achados = [g for g in grupos if alvo in normalizar(g.GroupName.Name)]
            exatos = [g for g in achados if normalizar(g.GroupName.Name) == alvo]
            achados = exatos or achados
            if len(achados) != 1:
                nomes = "\n  ".join(g.GroupName.Name for g in (achados or grupos))
                log.error(f'"{nome_pedido}" {"combina com mais de um grupo" if achados else "não foi encontrado"}. '
                          f"Grupos deste número:\n  {nomes}\nRode de novo com --grupo e um nome mais específico.")
                return False
            grupo = achados[0]
        else:
            print("\nGrupos deste número:")
            for i, g in enumerate(grupos, 1):
                print(f"  {i:3}. {g.GroupName.Name}")
            while True:
                resposta = input("\nNúmero do grupo do follow de descarga: ").strip()
                if resposta.isdigit() and 1 <= int(resposta) <= len(grupos):
                    grupo = grupos[int(resposta) - 1]
                    break
                print("Digite um dos números da lista.")
        with self.trava:
            self.grupo_jid, self.grupo_nome = chave_jid(grupo.JID), grupo.GroupName.Name
            self.config.update(grupo_jid=self.grupo_jid, grupo_nome=self.grupo_nome)
            salvar_config(self.config)
            pendentes, self.antes_da_escolha = self.antes_da_escolha, []
        for evento in pendentes:
            if chave_jid(evento.Info.MessageSource.Chat) == self.grupo_jid:
                self.fila.put(evento)
        return True

    # ---------------------------------------------------------------- trabalho em segundo plano

    def trabalhar(self) -> None:
        while not self.encerrar.is_set():
            try:
                evento = self.fila.get(timeout=1)
            except queue.Empty:
                agora = time.monotonic()
                if self.pendente and agora - self.ultima_msg >= ESPERA_FOLLOW \
                        and agora - self.ultima_tentativa >= (ESPERA_TENTAR if self._aviso else 0):
                    self.publicar()
                continue
            try:
                if self.registro.registrar(evento):
                    self.pendente, self.ultima_msg = True, time.monotonic()
            except Exception:
                log.exception("Erro inesperado; o monitor continua rodando.")

    def publicar(self) -> None:
        self.ultima_tentativa = time.monotonic()
        try:
            resumo = self.registro.publicar()
        except OSError as erro:
            if self._aviso is None or self.ultima_tentativa - self._aviso > 1800:
                self._aviso = self.ultima_tentativa  # avisa no máximo a cada 30 min
                motivo = "a planilha está aberta no Excel" if isinstance(erro, PermissionError) else erro
                log.warning(f"Não consegui gravar o follow em {self.registro.saida} ({motivo}). "
                            f"As mensagens estão guardadas; tento de novo a cada {ESPERA_TENTAR // 60} min.")
            self.pendente = True
            return
        except Exception:
            log.exception("Erro ao montar o follow; tento de novo na próxima mensagem.")
            self.pendente = False
            return
        self._aviso = None
        self.pendente = False
        if resumo:
            log.info(f"Follow atualizado: {resumo}")


# --------------------------------------------------------------------------- principal


def main() -> None:
    p = argparse.ArgumentParser(description="Monitora o grupo de logística e mantém o follow de descarga.")
    p.add_argument("--grupo", help="nome (ou parte do nome) do grupo; sem isso, pergunta na primeira vez")
    p.add_argument("--trocar-grupo", action="store_true", help="esquece o grupo salvo e pergunta de novo")
    p.add_argument("--saida", help="pasta da planilha e do texto (padrão: pasta 'saida' aqui)")
    p.add_argument("--importar", type=Path, metavar="EXPORTACAO",
                   help="traz o histórico de uma exportação do grupo (.zip ou .txt) e sai")
    args = p.parse_args()

    config = ler_config()
    if args.trocar_grupo or (args.grupo and normalizar(args.grupo) not in normalizar(config.get("grupo_nome", ""))):
        config.pop("grupo_jid", None)
        config.pop("grupo_nome", None)
    if args.saida:
        config["saida"] = args.saida.strip().strip('"')
    config.setdefault("saida", str(SAIDA_PADRAO))
    salvar_config(config)

    if args.importar:  # não conecta ao WhatsApp; pode rodar com o monitor ligado
        configurar_log(arquivo=False)
        if not args.importar.exists():
            sys.exit(f"Não encontrei {args.importar}")
        registro = Registro(PASTA_REGISTRO, Path(config["saida"]))
        novas, puladas = registro.importar(args.importar)
        log.info(f"Histórico: {novas} mensagens novas, {puladas} já estavam no registro.")
        try:
            resumo = registro.publicar()
        except OSError as erro:
            sys.exit(f"As mensagens foram guardadas, mas não consegui gravar o follow ({erro}).")
        log.info(f"Follow gravado em {registro.saida}" + (f": {resumo}" if resumo else ""))
        return

    configurar_log()
    trava = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if monitor_rodando():
            raise OSError("já rodando")
        trava.bind(("127.0.0.1", PORTA_TRAVA))
    except OSError:
        log.info("O monitor já está rodando (talvez escondido). Para parar: parar.bat")
        sys.exit(SAIDA_JA_RODANDO)
    ARQUIVO_PARAR.unlink(missing_ok=True)
    ARQUIVO_PID.write_text(str(os.getpid()))

    try:
        from neonize.client import NewClient
        from neonize.events import ConnectedEv, LoggedOutEv, MessageEv
    except ImportError:
        ARQUIVO_PID.unlink(missing_ok=True)
        sys.exit("Falta a biblioteca neonize. Rode o instalar.bat, ou: py -m pip install -r requirements.txt")

    monitor = Monitor(config)
    os.chdir(PASTA)  # a sessão do WhatsApp fica salva nesta pasta
    cliente = NewClient(ARQUIVO_SESSAO)
    cliente.event.qr(monitor.ao_receber_qr)
    cliente.event(ConnectedEv)(monitor.ao_conectar)
    cliente.event(LoggedOutEv)(monitor.ao_desconectar_sessao)
    cliente.event(MessageEv)(monitor.ao_receber_mensagem)

    try:  # cria a pasta de saída já ao ligar, para ela estar lá mesmo antes da primeira lista
        monitor.registro.saida.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    log.info(f"Saída: {monitor.registro.saida}")
    log.info("Conectando ao WhatsApp...")

    def conectar():
        try:
            cliente.connect()
        except Exception as erro:  # sem internet, WhatsApp fora do ar...
            log.error(f"Falha na conexão com o WhatsApp: {erro}")
        monitor.encerrar.set()  # o iniciar.bat abre o monitor de novo em seguida

    threading.Thread(target=conectar, daemon=True).start()
    threading.Thread(target=monitor.trabalhar, daemon=True).start()

    def pediram_para_parar() -> bool:
        if ARQUIVO_PARAR.exists():
            log.info("Parando o monitor (pedido pelo parar.bat).")
            monitor.encerrar.set()
        return monitor.encerrar.is_set()

    try:
        while not monitor.conectado.wait(1):
            if pediram_para_parar():
                break
        if monitor.conectado.is_set() and monitor.grupo_jid is None and not monitor.encerrar.is_set():
            if not monitor.escolher_grupo(cliente, args.grupo):
                monitor.encerrar.set()
        if monitor.grupo_jid and not monitor.encerrar.is_set():
            log.info(f'Acompanhando o grupo "{monitor.grupo_nome}". Deixe esta janela aberta ou minimizada '
                     f"(Ctrl+C para sair).")
            if not monitor.registro.mensagens():
                log.info("Aguardando a primeira lista no grupo: a planilha e o texto aparecem na pasta de "
                         "saída alguns segundos depois dela (ou importe o histórico com importar_historico.bat).")
        while not monitor.encerrar.wait(1):
            pediram_para_parar()
    except KeyboardInterrupt:
        log.info("Encerrando...")
    finally:
        monitor.encerrar.set()
        try:
            cliente.disconnect()
        except Exception:
            pass
        ARQUIVO_PID.unlink(missing_ok=True)
    sys.exit(0 if monitor.grupo_jid else 1)


if __name__ == "__main__":
    main()
