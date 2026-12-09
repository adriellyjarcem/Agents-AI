#!/usr/bin/env python3
"""
Follow de descarga: acompanha as carretas da DESCARGA nas listas postadas no grupo de logística
e monta a planilha e o texto do follow.

Regras:
  - Toda mensagem cuja primeira linha é DESCARGA, ROTELE, ZERO HUM ou FOLLOW é uma VERSÃO da lista
    (ela é reenviada a cada atualização). Sem esse título, vale a mensagem com pelo menos 3 linhas de
    carreta e a estrutura da lista (🚚 ou ✅).
  - Só entram as carretas de descarga: Escala, Transferência (Aquidauana, Corumbá, Coxim) e Entrega
    ficam de fora. A carreta é identificada pela placa.
  - O follow é montado DEPOIS de cada mensagem "Status parque de Vasilhame" enviada de MANHÃ
    (05:00 às 11:59; o status enviado à noite é ignorado). A referência é a última
    carreta descarregada (✅) antes do status; as carretas sem ✅ da última lista antes do status
    passam para o follow novo.
  - ✅ = descarregou (vale a primeira versão em que o ✅ aparece).
  - Carreta que estava numa versão e some da versão seguinte sem nunca ter recebido ✅ = "Saiu sem ✅"
    (alerta). Se ela voltar numa versão posterior, o alerta é cancelado.
  - Carreta que estava na descarga e depois aparece na mensagem sem o título/bloco de descarga
    continua valendo como descarga (não é "saiu sem ✅"); um ✅ fora da descarga não conta.
  - O próximo "Status parque de Vasilhame" fecha o follow: carreta sem ✅ na última versão antes
    dele = "Pendente no fechamento" (e continua no follow seguinte).
  - Mensagens soltas que citam a placa (ex.: "9A10 foi retirado 4 bc 350ml") vão para Comentários.

Entrada: a exportação do grupo (.zip ou .txt; Android ou iPhone).
Saída: follow_descarga.xlsx (abas Carretas, Alertas, Follows) e follow_descarga.txt (texto pronto para
colar no grupo, um bloco por follow, o mais recente primeiro).

Uso:
    py follow_descarga.py "LOGÍSTICA - PUXADA#RETORNO.zip"
    py follow_descarga.py export.zip --saida "C:\\...\\OneDrive\\Follow descarga"
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
except ImportError:  # pragma: no cover
    sys.exit("Falta a biblioteca openpyxl. Instale com:  py -m pip install openpyxl")

INVISIVEIS = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\ufeff\u00a0"), " ")
CABECALHO_IOS = re.compile(r"^\[(\d{1,2})/(\d{1,2})/(\d{2,4}),? (\d{1,2}:\d{2}(?::\d{2})?)(?:\s*([AaPp])\.?\s*[Mm]\.?)?\] ([^:]+): ?(.*)$")
CABECALHO_ANDROID = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2,4}),? (\d{1,2}:\d{2}(?::\d{2})?)(?:\s*([AaPp])\.?\s*[Mm]\.?)? - ([^:]+): ?(.*)$")
TITULO_FOLLOW = re.compile(r"^\W*(DESCARGA|ROTELE|ZERO\s*HUM|FOLLOW)\b", re.IGNORECASE)
VASILHAME = re.compile(r"status\s+parque\s+de\s+vasilhame", re.IGNORECASE)
# Só o Status parque de Vasilhame enviado de MANHÃ abre um follow novo (o da noite é ignorado)
MANHA_INICIO, MANHA_FIM = 5, 12  # das 05:00 às 11:59
# Carreta: final de placa (8J97, 0f44) ou placa inteira (SLZ9A03, QAZ6H13)
RE_PLACA = re.compile(r"^\s*([0-9][A-Za-z][0-9]{2}|[A-Za-z]{3}[0-9][A-Za-z0-9][0-9]{2})(?![0-9A-Za-z])(.*)$")
RE_PLACA_SOLTA = re.compile(r"(?<![0-9A-Za-z])([0-9][A-Za-z][0-9]{2}|[A-Za-z]{3}[0-9][A-Za-z0-9][0-9]{2})(?![0-9A-Za-z])")
RE_BLOCO_REVENDA = re.compile(r"^\W*(?:(\d{1,2}/\d{1,2})\s+)?(ROTELE|ZERO\s*HUM)\b\s*(\d{1,2}/\d{1,2})?", re.IGNORECASE)
RE_REVENDA_NA_LINHA = re.compile(r"^\W*(RT|ZH)\b\W*", re.IGNORECASE)
RE_HORA = re.compile(r"(?:HR:?\s*)?(\d{1,2})[:h](\d{2})'?\s*(?:hr?s?)?", re.IGNORECASE)
OK, ALERTA = "\u2705", "\u26a0"
FORA_DA_DESCARGA = ("escala", "transfer", "entrega", "aquidauana", "corumba", "coxim")


def sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().casefold()


# --------------------------------------------------------------------------- leitura da exportação


@dataclass
class Mensagem:
    quando: datetime
    remetente: str
    texto: str


def _datas(brutas, mes_primeiro: bool) -> list[datetime | None]:
    saida = []
    for a, b, ano, hora, ampm in brutas:
        dia, mes = (int(b), int(a)) if mes_primeiro else (int(a), int(b))
        ano = int(ano) + (2000 if len(ano) == 2 else 0)
        h, m, *s = (int(x) for x in hora.split(":"))
        if ampm:
            h = h % 12 + (12 if ampm.lower() == "p" else 0)
        try:
            saida.append(datetime(ano, mes, dia, h, m, s[0] if s else 0))
        except ValueError:
            saida.append(None)
    return saida


def ler_exportacao(caminho: Path) -> list[Mensagem]:
    texto = caminho.read_text(encoding="utf-8", errors="replace").translate(INVISIVEIS)
    brutas, corpos = [], []
    for linha in texto.splitlines():
        m = CABECALHO_IOS.match(linha) or CABECALHO_ANDROID.match(linha)
        if m:
            brutas.append(m.groups()[:5])
            corpos.append([m.group(6).strip(), [m.group(7)]])
        elif corpos:
            corpos[-1][1].append(linha)
    # Dia/mês ou mês/dia? Fica a leitura que (1) não volta no tempo, (2) não cai no futuro,
    # (3) deixa a conversa mais curta e (4) fica mais perto de hoje ("12/8/26" = 8 de dezembro)
    agora, melhor = datetime.now(), None
    for mes_primeiro in (False, True):
        datas = _datas(brutas, mes_primeiro)
        validas = [d for d in datas if d]
        if not validas:
            continue
        voltas = sum(1 for x, y in zip(validas, validas[1:]) if y < x)
        futuras = sum(1 for d in validas if d > agora + timedelta(days=1))
        pontos = ((len(datas) - len(validas)) * 1000 + voltas, futuras > 0,
                  (max(validas) - min(validas)).days, abs((agora - max(validas)).days))
        if melhor is None or pontos < melhor[0]:
            melhor = (pontos, datas)
    if melhor is None:
        return []
    return [Mensagem(d, quem, "\n".join(linhas).strip())
            for d, (quem, linhas) in zip(melhor[1], corpos) if d is not None]


def achar_txt(origem: Path, tmp: Path) -> Path:
    if origem.suffix.lower() == ".txt":
        return origem
    if not zipfile.is_zipfile(origem):
        sys.exit(f"Use o .zip exportado do WhatsApp ou o .txt da conversa: {origem}")
    with zipfile.ZipFile(origem) as z:
        nomes = [n for n in z.namelist() if n.lower().endswith(".txt") and not n.startswith("__MACOSX")]
        if not nomes:
            sys.exit("Não encontrei o .txt da conversa dentro do .zip.")
        nome = max(nomes, key=lambda n: z.getinfo(n).file_size)
        destino = tmp / "conversa.txt"
        destino.write_bytes(z.read(nome))
        return destino


# --------------------------------------------------------------------------- uma versão da lista


@dataclass
class Linha:
    bloco: str       # seção onde está (ex.: "ROTELE 06/12", "Descarga 07/12")
    revenda: str     # ROTELE / ZERO HUM, quando dá para saber
    placa: str
    produtos: str
    hora: str
    ok: bool
    alerta: bool
    original: str


def interpretar_linha(bloco: str, revenda: str, placa: str, resto: str, original: str) -> Linha:
    ok, alerta = OK in resto, ALERTA in resto
    limpo = resto.replace(OK, " ").replace(ALERTA, " ").replace("\ufe0f", " ")
    m = RE_REVENDA_NA_LINHA.match(limpo)
    if m:  # "8B46 RT - BC 300", "5A94 ZH SPANTE 350"
        revenda = "ROTELE" if m.group(1).upper() == "RT" else "ZERO HUM"
        limpo = limpo[m.end():]
    hora = ""
    horas = list(RE_HORA.finditer(limpo))
    if horas:
        h = horas[-1]
        if int(h.group(1)) < 24 and int(h.group(2)) < 60:
            hora = f"{int(h.group(1)):02d}:{h.group(2)}"
            limpo = limpo[:h.start()] + " " + limpo[h.end():]
    produtos = re.sub(r"\s+", " ", limpo).strip(" -–/.")
    return Linha(bloco, revenda, placa.upper(), produtos, hora, ok, alerta, original.strip())


def interpretar_follow(texto: str) -> tuple[str, list[Linha], set[str]]:
    """Devolve (título, carretas da descarga, placas que aparecem fora da descarga) de uma versão."""
    linhas = texto.splitlines()
    titulo = linhas[0].strip() if linhas else ""
    bloco, revenda, na_descarga, saida, fora = "", "", True, [], set()
    for i, linha in enumerate(linhas):
        crua = linha.strip()
        if not crua:
            continue
        if crua.startswith("\U0001f69a"):  # 🚚 seção
            nome = crua.lstrip("\U0001f69a").strip()
            na_descarga = not sem_acento(nome).startswith(FORA_DA_DESCARGA)
            bloco = nome.strip(" /").title() if na_descarga else ""
            revenda = ""
            continue
        rv = RE_BLOCO_REVENDA.match(crua)
        if rv and not RE_PLACA.match(crua):
            data = rv.group(1) or rv.group(3)
            revenda = "ZERO HUM" if sem_acento(rv.group(2)).startswith("zero") else "ROTELE"
            bloco = f"{revenda} {data}" if data else revenda
            na_descarga = True
            continue
        m = RE_PLACA.match(crua)
        if i == 0 and not m:
            continue  # título ("DESCARGA 05/12")
        if not na_descarga:
            if m:
                fora.add(m.group(1).upper())  # Escala / Transferência / Entrega
            continue
        if m:
            saida.append(interpretar_linha(bloco, revenda, m.group(1), m.group(2), crua))
        elif saida and saida[-1].bloco == bloco:
            # Produtos na linha de baixo da placa ("8J97 RT" / "CHOPP 30L/CHOPP 50L/ORI 600.")
            ultima = saida[-1]
            extra = interpretar_linha(bloco, ultima.revenda, ultima.placa, crua, crua)
            ultima.produtos = " / ".join(p for p in (ultima.produtos, extra.produtos) if p)
            ultima.hora = ultima.hora or extra.hora
            ultima.ok, ultima.alerta = ultima.ok or extra.ok, ultima.alerta or extra.alerta
            ultima.original += " | " + crua
    # Mesma placa duas vezes na mesma lista: vale a primeira
    vistas, unicas = set(), []
    for ln in saida:
        if ln.placa not in vistas:
            vistas.add(ln.placa)
            unicas.append(ln)
    return titulo, unicas, fora


def eh_lista(texto: str) -> bool:
    """Versão da lista: título DESCARGA/ROTELE/ZERO HUM/FOLLOW, ou (sem título) pelo menos 3 linhas
    de carreta com a cara da lista (🚚 ou ✅)."""
    primeira = texto.splitlines()[0] if texto else ""
    if TITULO_FOLLOW.match(primeira):
        return True
    carretas = sum(1 for linha in texto.splitlines() if RE_PLACA.match(linha))
    return carretas >= 3 and ("\U0001f69a" in texto or OK in texto)


# --------------------------------------------------------------------------- acompanhamento


def produtos_iguais(a: str, b: str) -> bool:
    chave = lambda t: re.sub(r"[^0-9a-z]", "", sem_acento(t))  # noqa: E731
    return bool(chave(a)) and chave(a) == chave(b)


@dataclass
class Carreta:
    placa: str
    entrou: datetime
    entrou_por: str
    ultima: Linha
    visto_ate: datetime
    ok_em: datetime | None = None
    ok_por: str = ""
    ok_pos: int = 0
    saiu_em: datetime | None = None
    saiu_por: str = ""
    alerta_hist: bool = False
    veio_do_anterior: bool = False
    fora_da_descarga: bool = False    # saiu do bloco de descarga, mas continuou na mensagem
    corrigida_para: str = ""          # a placa foi trocada por outra com os mesmos produtos
    corrigida_de: str = ""
    comentarios: list[str] = field(default_factory=list)
    titulo: str = ""
    status: str = ""


@dataclass
class Follow:
    numero: int
    status_em: datetime | None          # "Status parque de Vasilhame" que abriu este follow
    status_por: str = ""
    referencia: Carreta | None = None   # última descarregada antes do status
    fim: datetime | None = None         # próximo status, que fechou este follow
    versoes: int = 0
    carretas: dict = field(default_factory=dict)   # placa -> Carreta
    ultima_versao: list = field(default_factory=list)
    ultimo_titulo: str = ""
    ultima_versao_em: datetime | None = None
    fora_na_ultima: set = field(default_factory=set)  # placas mantidas na última versão sem o título de descarga


def acompanhar(mensagens: list[Mensagem]) -> list[Follow]:
    follows = [Follow(0, None)]  # o trecho antes do primeiro status serve só de referência
    anteriores: set = set()
    for msg in mensagens:
        atual = follows[-1]
        if VASILHAME.search(msg.texto[:200]) and MANHA_INICIO <= msg.quando.hour < MANHA_FIM:
            atual.fim = msg.quando
            descarregadas = [c for c in atual.carretas.values() if c.ok_em]
            ref = max(descarregadas, key=lambda c: (c.ok_em, c.ok_pos)) if descarregadas else atual.referencia
            novo = Follow(atual.numero + 1, msg.quando, msg.remetente, ref)
            # As carretas sem ✅ da última lista antes do status continuam no follow novo
            for ln in atual.ultima_versao:
                c = atual.carretas[ln.placa]
                if not c.ok_em:
                    novo.carretas[ln.placa] = Carreta(ln.placa, c.entrou, c.entrou_por, ln, c.visto_ate,
                                                      alerta_hist=c.alerta_hist, veio_do_anterior=True,
                                                      titulo=c.titulo)
            novo.ultima_versao = [ln for ln in atual.ultima_versao if ln.placa in novo.carretas]
            novo.ultimo_titulo, novo.ultima_versao_em = atual.ultimo_titulo, atual.ultima_versao_em
            anteriores = set(novo.carretas)
            follows.append(novo)
            continue
        if eh_lista(msg.texto):
            titulo, linhas, fora = interpretar_follow(msg.texto)
            # Estava na descarga e agora aparece na mensagem sem o título/bloco de descarga:
            # continua valendo como descarga (não é "saiu sem ✅")
            na_lista = {ln.placa for ln in linhas}
            mantidas = [p for p in anteriores if p not in na_lista and p in fora and not atual.carretas[p].ok_em]
            if not linhas and not mantidas:
                continue  # lista sem carreta de descarga: não é uma versão do follow
            atual.versoes += 1
            atuais = set()
            for pos, ln in enumerate(linhas):
                atuais.add(ln.placa)
                c = atual.carretas.get(ln.placa)
                if c is None:
                    c = atual.carretas[ln.placa] = Carreta(ln.placa, msg.quando, msg.remetente, ln, msg.quando)
                c.ultima, c.visto_ate, c.titulo = ln, msg.quando, titulo
                c.saiu_em, c.saiu_por, c.corrigida_para = None, "", ""  # está na lista: cancela a saída
                c.alerta_hist = c.alerta_hist or ln.alerta
                if ln.ok and not c.ok_em:
                    c.ok_em, c.ok_por, c.ok_pos = msg.quando, msg.remetente, pos
            for placa in mantidas:
                c = atual.carretas[placa]
                c.visto_ate, c.fora_da_descarga = msg.quando, True
                c.saiu_em, c.saiu_por, c.corrigida_para = None, "", ""
                atuais.add(placa)
            chegaram = {ln.placa: ln for ln in linhas if ln.placa not in anteriores}
            for placa in anteriores - atuais:
                c = atual.carretas[placa]
                if not c.ok_em and c.saiu_em is None:
                    c.saiu_em, c.saiu_por = msg.quando, msg.remetente
                    # Mesmos produtos com outra placa na mesma lista = placa corrigida, não saída
                    nova = next((p for p, ln in chegaram.items()
                                 if produtos_iguais(ln.produtos, c.ultima.produtos)), "")
                    c.corrigida_para = nova
                    if nova:
                        atual.carretas[nova].corrigida_de = placa
            anteriores = atuais
            versao = linhas + [atual.carretas[p].ultima for p in mantidas]
            atual.ultima_versao, atual.ultimo_titulo, atual.ultima_versao_em = versao, titulo, msg.quando
            atual.fora_na_ultima = set(mantidas)
            continue
        # Comentário solto que cita carretas do follow atual
        for placa in {p.upper() for p in RE_PLACA_SOLTA.findall(msg.texto)}:
            if placa in atual.carretas:
                resumo = re.sub(r"\s+", " ", msg.texto)[:160]
                atual.carretas[placa].comentarios.append(f"{msg.quando:%d/%m %H:%M} {msg.remetente}: {resumo}")
    for f in follows:
        presentes = {ln.placa for ln in f.ultima_versao}
        for c in f.carretas.values():
            if c.ok_em:
                c.status = "Descarregou ✅"
            elif c.corrigida_para and (c.placa not in presentes or c.saiu_em):
                c.status = f"Placa corrigida (→ {c.corrigida_para})"
            elif c.placa not in presentes or c.saiu_em:
                c.status = "Saiu sem ✅"
            elif f.fim:
                c.status = "Pendente no fechamento"
            else:
                c.status = "No follow"
    # O follow é montado depois do status; sem nenhum status na exportação, vale a conversa toda
    depois_do_status = [f for f in follows if f.status_em]
    return depois_do_status or [f for f in follows if f.versoes]


# --------------------------------------------------------------------------- saídas


CORES = {"Descarregou ✅": "C6EFCE", "Saiu sem ✅": "FFC7CE", "Pendente no fechamento": "FFE699", "No follow": None}


def cor_do_status(status: str):
    return "DDEBF7" if status.startswith("Placa corrigida") else CORES.get(status)


def nome_follow(f: Follow) -> str:
    inicio = f"status {f.status_em:%d/%m %H:%M}" if f.status_em else "sem status de vasilhame"
    fim = f"fechado {f.fim:%d/%m %H:%M}" if f.fim else "aberto"
    return f"{inicio} ({fim})"


def desc_carreta(c: Carreta | None) -> str:
    if c is None:
        return "-"
    partes = [c.placa, c.ultima.revenda, c.ultima.produtos]
    quando = f" (✅ {c.ok_em:%d/%m %H:%M})" if c.ok_em else ""
    return " ".join(p for p in partes if p) + quando


def _aba(wb, nome, colunas):
    ws = wb.create_sheet(nome)
    for i, (titulo, largura) in enumerate(colunas, 1):
        cel = ws.cell(row=1, column=i, value=titulo)
        cel.font = Font(bold=True, color="FFFFFF")
        cel.fill = PatternFill("solid", fgColor="1F4E78")
        cel.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = largura
    ws.row_dimensions[1].height = 32
    ws.freeze_panes = "A2"
    return ws


COLUNAS = [
    ("Follow", 30), ("Última descarregada antes do status", 30), ("Lista", 16), ("Bloco", 16),
    ("Revenda", 11), ("Placa", 9), ("Produtos / observação", 48), ("Hora informada", 9), ("Status", 20),
    ("Teve ⚠️", 7), ("Apareceu fora do bloco de descarga", 10), ("Veio da lista antes do status", 10), ("Entrou no follow", 16), ("Descarregou (✅) em", 16),
    ("✅ postado por", 20), ("Saiu do follow em", 16), ("Saiu na lista de", 20), ("Última vez na lista", 16),
    ("Comentários no grupo", 60), ("Linha original", 60),
]


def linha_planilha(f: Follow, c: Carreta) -> list:
    return [nome_follow(f), desc_carreta(f.referencia), c.titulo, c.ultima.bloco or None, c.ultima.revenda or None,
            c.placa + (f" (era {c.corrigida_de})" if c.corrigida_de else ""), c.ultima.produtos,
            c.ultima.hora or None, c.status, "Sim" if c.alerta_hist else "", "Sim" if c.fora_da_descarga else "",
            "Sim" if c.veio_do_anterior else "", c.entrou, c.ok_em, c.ok_por or None, c.saiu_em,
            c.saiu_por or None, c.visto_ate, "\n".join(c.comentarios) or None, c.ultima.original]


def salvar_planilha(follows: list[Follow], caminho: Path) -> None:
    wb = Workbook()
    wb.remove(wb.active)
    ws, wa = _aba(wb, "Carretas", COLUNAS), _aba(wb, "Alertas", COLUNAS)
    for f in reversed(follows):  # mais recente primeiro
        for c in sorted(f.carretas.values(), key=lambda c: c.entrou):
            for alvo in [ws] + ([wa] if c.status in ("Saiu sem ✅", "Pendente no fechamento") else []):
                alvo.append(linha_planilha(f, c))
                r = alvo.max_row
                for col in (13, 14, 16, 18):
                    alvo.cell(row=r, column=col).number_format = "DD/MM/YYYY HH:MM"
                for col in (7, 19, 20):
                    alvo.cell(row=r, column=col).alignment = Alignment(wrap_text=True, vertical="top")
                if cor_do_status(c.status):
                    alvo.cell(row=r, column=9).fill = PatternFill("solid", fgColor=cor_do_status(c.status))
    wf = _aba(wb, "Follows", [("Follow", 30), ("Status de vasilhame postado por", 22),
                              ("Última descarregada antes do status", 40), ("Versões da lista", 10),
                              ("Carretas", 9), ("Descarregaram ✅", 12), ("Saíram sem ✅", 11),
                              ("Pendentes no fechamento", 13), ("No follow", 9), ("Placas corrigidas", 10)])
    for f in reversed(follows):
        st = [c.status for c in f.carretas.values()]
        wf.append([nome_follow(f), f.status_por or None, desc_carreta(f.referencia), f.versoes, len(st),
                   st.count("Descarregou ✅"), st.count("Saiu sem ✅"), st.count("Pendente no fechamento"),
                   st.count("No follow"), sum(1 for x in st if x.startswith("Placa corrigida"))])
    for aba in (ws, wa, wf):
        if aba.max_row > 1:
            aba.auto_filter.ref = f"A1:{get_column_letter(aba.max_column)}{aba.max_row}"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    wb.save(caminho)


def texto_follow(f: Follow) -> str:
    linhas = ["Follow Descarga"]
    if f.status_em:
        linhas.append(f"Após o Status parque de Vasilhame de {f.status_em:%d/%m %H:%M}")
        linhas.append(f"Última descarregada antes do status: {desc_carreta(f.referencia)}")
    if f.fim:
        linhas.append(f"(fechado pelo status de {f.fim:%d/%m %H:%M})")
    elif f.ultima_versao_em:
        linhas.append(f"(em aberto, lista de {f.ultima_versao_em:%d/%m %H:%M})")
    bloco_atual = None
    for ln in f.ultima_versao:
        c = f.carretas[ln.placa]
        if ln.bloco != bloco_atual:
            linhas += ["", ln.bloco or "Descarga"]
            bloco_atual = ln.bloco
        partes = [ln.placa, ln.revenda if ln.revenda and ln.revenda not in (ln.bloco or "") else "", ln.produtos, ln.hora]
        linhas.append(" ".join(p for p in partes if p) + (f" {OK}" if c.ok_em else "")
                      + (" (fora do bloco de descarga)" if c.fora_da_descarga and c.placa in f.fora_na_ultima else ""))
    feitas = sorted((c for c in f.carretas.values() if c.ok_em), key=lambda c: c.ok_em)
    if feitas:
        linhas += ["", f"{OK} Descarregadas desde o status ({len(feitas)}):"]
        linhas += [f"{c.placa} {c.ultima.produtos} - {c.ok_em:%d/%m %H:%M}".replace("  ", " ") for c in feitas]
    saiu = sorted((c for c in f.carretas.values() if c.status == "Saiu sem ✅"), key=lambda c: c.saiu_em or c.visto_ate)
    if saiu:
        linhas += ["", f"{ALERTA}\ufe0f Saíram do follow sem {OK} ({len(saiu)}):"]
        linhas += [f"{c.placa} {c.ultima.produtos} - saiu em {(c.saiu_em or c.visto_ate):%d/%m %H:%M}"
                   + (f" (lista de {c.saiu_por})" if c.saiu_por else "") for c in saiu]
    trocas = [c for c in f.carretas.values() if c.status.startswith("Placa corrigida")]
    if trocas:
        linhas += ["", f"🔁 Placas corrigidas na lista ({len(trocas)}):"]
        linhas += [f"{c.placa} → {c.corrigida_para} ({c.saiu_em:%d/%m %H:%M}, lista de {c.saiu_por})" for c in trocas]
    pend = [c for c in f.carretas.values() if c.status == "Pendente no fechamento"]
    if pend:
        linhas += ["", f"⏳ Sem {OK} no fechamento ({len(pend)}):"] + [f"{c.placa} {c.ultima.produtos}" for c in pend]
    linhas += ["", f"Descarregaram {len(feitas)} de {len(f.carretas)} carretas neste follow."]
    return "\n".join(linhas)


def main() -> None:
    p = argparse.ArgumentParser(description="Monta o follow de descarga a partir da exportação do grupo.")
    p.add_argument("origem", type=Path, help="o .zip exportado do grupo ou o .txt da conversa")
    p.add_argument("--saida", type=Path, default=Path("."), help="pasta da planilha e do texto (padrão: atual)")
    args = p.parse_args()
    if not args.origem.exists():
        sys.exit(f"Não encontrei {args.origem}")

    with tempfile.TemporaryDirectory() as tmp:
        mensagens = ler_exportacao(achar_txt(args.origem, Path(tmp)))
    if not mensagens:
        sys.exit("Não encontrei mensagens na exportação.")
    follows = acompanhar(mensagens)
    if not follows:
        sys.exit("Não encontrei nenhuma lista de descarga (DESCARGA / ROTELE / ZERO HUM) na exportação.")

    planilha, resumo = args.saida / "follow_descarga.xlsx", args.saida / "follow_descarga.txt"
    try:
        salvar_planilha(follows, planilha)
    except PermissionError:
        sys.exit(f"Não consegui salvar {planilha}. Ela está aberta no Excel? Feche e rode de novo.")
    textos = [texto_follow(f) for f in reversed(follows)]
    resumo.write_text(("\n\n" + "-" * 40 + "\n\n").join(textos) + "\n", encoding="utf-8-sig")

    print(f"{len(mensagens)} mensagens de {mensagens[0].quando:%d/%m/%Y} a {mensagens[-1].quando:%d/%m/%Y}.")
    if not follows[0].status_em:
        print("ATENÇÃO: não há 'Status parque de Vasilhame' nesta exportação; o follow cobre a conversa toda.")
    for f in reversed(follows):
        st = [c.status for c in f.carretas.values()]
        print(f"  Follow {nome_follow(f)}: {len(st)} carretas, {st.count('Descarregou ✅')} descarregaram, "
              f"{st.count('Saiu sem ✅')} saíram sem ✅, {st.count('Pendente no fechamento')} pendentes")
    print(f"\nPlanilha: {planilha}\nTexto:    {resumo}\n")
    print(textos[0])


if __name__ == "__main__":
    main()
