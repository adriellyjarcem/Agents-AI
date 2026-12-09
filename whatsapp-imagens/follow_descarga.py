#!/usr/bin/env python3
"""
Follow de descarga: acompanha as carretas das listas postadas no grupo de logística
(ROTELE / ZERO HUM / Escala / Transferência / Entrega) e monta a planilha e o resumo.

Regras:
  - Toda mensagem cuja primeira linha é DESCARGA, ROTELE, ZERO HUM ou FOLLOW é uma VERSÃO do
    follow (a lista é reenviada a cada atualização).
  - Carreta com ✅ = descarregou (vale a primeira versão em que o ✅ aparece).
  - Carreta que estava numa versão e some da versão seguinte sem nunca ter recebido ✅
    = "Saiu sem ✅" (alerta). Se ela voltar numa versão posterior, o alerta é cancelado.
  - A mensagem "Status parque de Vasilhame" FECHA o ciclo: a última versão do follow antes dela é a
    foto final. Carreta sem ✅ nessa foto = "Pendente no fechamento".
  - Mensagens soltas que citam a carreta (ex.: "9A10 foi retirado 4 bc 350ml") vão para a coluna
    Comentários.

Entrada: a exportação do grupo (.zip ou .txt; Android ou iPhone).
Saída: follow_descarga.xlsx (abas Carretas, Alertas, Ciclos) e follow_descarga.txt (texto pronto
para colar no grupo, um bloco por ciclo).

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
from datetime import datetime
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
# Carreta: final de placa (8J97, 0f44) ou placa inteira (SLZ9A03, QAZ6H13)
RE_PLACA = re.compile(r"^\s*([0-9][A-Za-z][0-9]{2}|[A-Za-z]{3}[0-9][A-Za-z0-9][0-9]{2})(?![0-9A-Za-z])(.*)$")
RE_PLACA_SOLTA = re.compile(r"(?<![0-9A-Za-z])([0-9][A-Za-z][0-9]{2}|[A-Za-z]{3}[0-9][A-Za-z0-9][0-9]{2})(?![0-9A-Za-z])")
RE_BLOCO_REVENDA = re.compile(r"^\W*(?:(\d{1,2}/\d{1,2})\s+)?(ROTELE|ZERO\s*HUM)\b\s*(\d{1,2}/\d{1,2})?", re.IGNORECASE)
RE_HORA = re.compile(r"(?:HR:?\s*)?(\d{1,2})[:h](\d{2})'?\s*(?:hr?s?)?", re.IGNORECASE)
OK, ALERTA = "\u2705", "\u26a0"
CIDADES_TRANSFERENCIA = {"aquidauana": "Aquidauana", "corumba": "Corumbá", "coxim": "Coxim"}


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
    for a, b, ano, hora, ampm, *_ in brutas:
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
    # Dia/mês ou mês/dia? A conversa é cronológica: fica a leitura que não volta no tempo
    melhor = None
    for mes_primeiro in (False, True):
        datas = _datas(brutas, mes_primeiro)
        validas = [d for d in datas if d]
        voltas = sum(1 for x, y in zip(validas, validas[1:]) if y < x)
        # Empate (as duas leituras andam para a frente): fica a que deixa a conversa mais curta
        # no tempo ("12/3" a "12/7" = 3 a 7 de dezembro, não 12 de março a 12 de julho)
        dias = (max(validas) - min(validas)).days if validas else 0
        pontos = ((len(datas) - len(validas)) * 1000 + voltas, dias)
        if melhor is None or pontos < melhor[0]:
            melhor = (pontos, datas)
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


# --------------------------------------------------------------------------- uma versão do follow


@dataclass
class Linha:
    bloco: str          # como aparece (ex.: "ROTELE 06/12")
    categoria: str      # sem data, identifica a carreta entre versões (ex.: "ROTELE")
    placa: str
    produtos: str
    hora: str
    ok: bool
    alerta: bool
    original: str


def interpretar_linha(bloco: str, categoria: str, placa: str, resto: str, original: str) -> Linha:
    ok, alerta = OK in resto, ALERTA in resto
    limpo = resto.replace(OK, " ").replace(ALERTA, " ").replace("\ufe0f", " ")
    hora = ""
    horas = list(RE_HORA.finditer(limpo))
    if horas:
        h = horas[-1]
        if int(h.group(1)) < 24 and int(h.group(2)) < 60:
            hora = f"{int(h.group(1)):02d}:{h.group(2)}"
            limpo = limpo[:h.start()] + " " + limpo[h.end():]
    produtos = re.sub(r"\s+", " ", limpo).strip(" -–/.")
    return Linha(bloco, categoria, placa.upper(), produtos, hora, ok, alerta, original.strip())


def interpretar_follow(texto: str) -> tuple[str, list[Linha]]:
    """Devolve (título, carretas) de uma versão do follow."""
    linhas = texto.splitlines()
    titulo = linhas[0].strip() if linhas else ""
    bloco, categoria, transferencia, saida = "", "", False, []
    for linha in linhas:
        crua = linha.strip()
        if not crua:
            continue
        if crua.startswith("\U0001f69a"):  # 🚚 seção
            nome = crua.lstrip("\U0001f69a").strip()
            chave = sem_acento(nome)
            if chave.startswith("transfer"):
                transferencia, bloco = True, "Transferência"
            elif chave.startswith("escala"):
                transferencia, bloco = False, "Escala"
            elif chave.startswith("entrega"):
                transferencia, bloco = False, "Entrega"
            elif transferencia:
                cidade = next((v for k, v in CIDADES_TRANSFERENCIA.items() if chave.startswith(k)), nome.title())
                bloco = f"Transferência {cidade}"
            else:
                bloco = nome.title()
            categoria = bloco
            continue
        revenda = RE_BLOCO_REVENDA.match(crua)
        if revenda and not RE_PLACA.match(crua):
            data = revenda.group(1) or revenda.group(3)
            nome = "ZERO HUM" if sem_acento(revenda.group(2)).startswith("zero") else "ROTELE"
            bloco = f"{nome} {data}" if data else nome
            categoria, transferencia = nome, False
            continue
        m = RE_PLACA.match(crua)
        if m:
            saida.append(interpretar_linha(bloco or "ROTELE", categoria or "ROTELE", m.group(1), m.group(2), crua))
    return titulo, saida


# --------------------------------------------------------------------------- acompanhamento por ciclo


@dataclass
class Carreta:
    bloco: str
    placa: str
    entrou: datetime
    entrou_por: str
    ultima: Linha
    visto_ate: datetime
    ok_em: datetime | None = None
    ok_por: str = ""
    saiu_em: datetime | None = None   # versão em que sumiu sem ✅
    saiu_por: str = ""
    alerta_hist: bool = False
    mudou_para: str = ""              # seção para onde foi, se saiu desta seção mas continuou no follow
    comentarios: list[str] = field(default_factory=list)
    titulo: str = ""

    @property
    def status(self) -> str:
        return self._status

    def definir_status(self, ciclo_fechado: bool, presente_no_fim: bool) -> None:
        if self.ok_em:
            self._status = "Descarregou ✅"
        elif not presente_no_fim and self.mudou_para:
            self._status = f"Mudou de seção (→ {self.mudou_para})"
        elif not presente_no_fim:
            self._status = "Saiu sem ✅"
        elif ciclo_fechado:
            self._status = "Pendente no fechamento"
        else:
            self._status = "No follow"


@dataclass
class Ciclo:
    numero: int
    inicio: datetime | None
    fim: datetime | None = None          # horário do Status parque de Vasilhame que fechou
    fechado_por: str = ""
    versoes: int = 0
    carretas: dict = field(default_factory=dict)  # (bloco, placa) -> Carreta
    ultima_versao: list = field(default_factory=list)
    ultimo_titulo: str = ""
    ultima_versao_em: datetime | None = None


def acompanhar(mensagens: list[Mensagem]) -> list[Ciclo]:
    ciclos = [Ciclo(1, mensagens[0].quando if mensagens else None)]
    anteriores: set = set()
    for msg in mensagens:
        ciclo = ciclos[-1]
        primeira = msg.texto.splitlines()[0] if msg.texto else ""
        if VASILHAME.search(msg.texto[:200]):
            ciclo.fim, ciclo.fechado_por = msg.quando, msg.remetente
            ciclos.append(Ciclo(ciclo.numero + 1, msg.quando))
            anteriores = set()
            continue
        if TITULO_FOLLOW.match(primeira):
            titulo, linhas = interpretar_follow(msg.texto)
            if not linhas:
                continue
            ciclo.versoes += 1
            atuais = set()
            for ln in linhas:
                chave = (ln.categoria, ln.placa)
                if chave in atuais:
                    continue  # mesma carreta repetida no mesmo bloco: vale a primeira
                atuais.add(chave)
                c = ciclo.carretas.get(chave)
                if c is None:
                    c = ciclo.carretas[chave] = Carreta(ln.bloco, ln.placa, msg.quando, msg.remetente, ln, msg.quando)
                c.ultima, c.visto_ate, c.titulo, c.bloco = ln, msg.quando, titulo, ln.bloco
                c.saiu_em, c.mudou_para = None, ""  # voltou à lista: cancela o "saiu sem ✅"
                if ln.alerta:
                    c.alerta_hist = True
                if ln.ok and not c.ok_em:
                    c.ok_em, c.ok_por = msg.quando, msg.remetente
            blocos_por_placa = {}
            for ln in linhas:
                blocos_por_placa.setdefault(ln.placa, ln.bloco)
            for chave in anteriores - atuais:
                c = ciclo.carretas[chave]
                if not c.ok_em and c.saiu_em is None:
                    c.saiu_em, c.saiu_por = msg.quando, msg.remetente
                    # Continua na mensagem em outra seção (ex.: Escala -> Transferência): não é "saiu"
                    c.mudou_para = blocos_por_placa.get(c.placa, "")
            anteriores = atuais
            ciclo.ultima_versao, ciclo.ultimo_titulo, ciclo.ultima_versao_em = linhas, titulo, msg.quando
            continue
        # Comentário solto que cita carretas do ciclo
        for placa in {p.upper() for p in RE_PLACA_SOLTA.findall(msg.texto)}:
            for (bloco, p), c in ciclo.carretas.items():
                if p == placa:
                    resumo = re.sub(r"\s+", " ", msg.texto)[:160]
                    c.comentarios.append(f"{msg.quando:%d/%m %H:%M} {msg.remetente}: {resumo}")
    if not ciclos[-1].versoes and len(ciclos) > 1:
        ciclos.pop()  # nada depois do último Status parque de Vasilhame
    for ciclo in ciclos:
        presentes = {(ln.categoria, ln.placa) for ln in ciclo.ultima_versao}
        for chave, c in ciclo.carretas.items():
            c.definir_status(ciclo.fim is not None, chave in presentes)
    return [c for c in ciclos if c.versoes]


# --------------------------------------------------------------------------- saídas


CORES = {"Descarregou ✅": "C6EFCE", "Saiu sem ✅": "FFC7CE", "Pendente no fechamento": "FFE699", "No follow": None}


def cor_do_status(status: str):
    return "DDEBF7" if status.startswith("Mudou") else CORES.get(status)


def nome_ciclo(c: Ciclo) -> str:
    fim = f"{c.fim:%d/%m %H:%M}" if c.fim else "aberto"
    return f"{c.inicio:%d/%m %H:%M} a {fim}"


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


COLUNAS_CARRETAS = [
    ("Ciclo", 22), ("Fechado (vasilhame)", 12), ("Follow", 16), ("Bloco", 20), ("Placa", 10),
    ("Produtos / observação", 48), ("Hora informada", 10), ("Status", 22), ("Teve ⚠️", 8),
    ("Entrou no follow", 16), ("Descarregou (✅) em", 16), ("✅ postado por", 20),
    ("Saiu do follow em", 16), ("Última vez no follow", 16), ("Comentários no grupo", 60), ("Linha original", 60),
]


def linha_planilha(ciclo: Ciclo, c: Carreta) -> list:
    return [nome_ciclo(ciclo), "Sim" if ciclo.fim else "Não", c.titulo, c.bloco, c.placa, c.ultima.produtos,
            c.ultima.hora or None, c.status, "Sim" if c.alerta_hist else "", c.entrou, c.ok_em, c.ok_por or None,
            c.saiu_em, c.visto_ate, "\n".join(c.comentarios) or None, c.ultima.original]


def salvar_planilha(ciclos: list[Ciclo], caminho: Path) -> None:
    wb = Workbook()
    wb.remove(wb.active)
    ws = _aba(wb, "Carretas", COLUNAS_CARRETAS)
    wa = _aba(wb, "Alertas", COLUNAS_CARRETAS)
    for ciclo in reversed(ciclos):  # ciclo mais recente primeiro
        for c in sorted(ciclo.carretas.values(), key=lambda c: c.entrou):
            for alvo in [ws] + ([wa] if c.status in ("Saiu sem ✅", "Pendente no fechamento") else []):
                alvo.append(linha_planilha(ciclo, c))
                r = alvo.max_row
                for col in (10, 11, 13, 14):
                    alvo.cell(row=r, column=col).number_format = "DD/MM/YYYY HH:MM"
                for col in (6, 15, 16):
                    alvo.cell(row=r, column=col).alignment = Alignment(wrap_text=True, vertical="top")
                cor = cor_do_status(c.status)
                if cor:
                    alvo.cell(row=r, column=8).fill = PatternFill("solid", fgColor=cor)
    wc = _aba(wb, "Ciclos", [("Ciclo", 22), ("Fechado por", 22), ("Versões do follow", 10), ("Carretas", 10),
                             ("Descarregaram ✅", 12), ("Saíram sem ✅", 12), ("Pendentes no fechamento", 14),
                             ("No follow", 10), ("Mudaram de seção", 10)])
    for ciclo in reversed(ciclos):
        st = [c.status for c in ciclo.carretas.values()]
        wc.append([nome_ciclo(ciclo), ciclo.fechado_por or "(aberto)", ciclo.versoes, len(st),
                   st.count("Descarregou ✅"), st.count("Saiu sem ✅"), st.count("Pendente no fechamento"),
                   st.count("No follow"), sum(1 for x in st if x.startswith("Mudou"))])
    for aba in (ws, wa, wc):
        if aba.max_row > 1:
            aba.auto_filter.ref = f"A1:{get_column_letter(aba.max_column)}{aba.max_row}"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    wb.save(caminho)


def texto_follow(ciclo: Ciclo) -> str:
    """Resumo no formato do grupo: a última versão do ciclo, com os alertas no fim."""
    situacao = (f"fechado pelo Status parque de Vasilhame {ciclo.fim:%d/%m %H:%M}" if ciclo.fim
                else f"em aberto, última versão {ciclo.ultima_versao_em:%d/%m %H:%M}")
    linhas = [f"Follow Descarga - {ciclo.ultimo_titulo}", f"({situacao})"]
    bloco_atual = None
    for ln in ciclo.ultima_versao:
        c = ciclo.carretas[(ln.categoria, ln.placa)]
        if ln.bloco != bloco_atual:
            linhas += ["", ln.bloco]
            bloco_atual = ln.bloco
        partes = [ln.placa, ln.produtos, ln.hora]
        marca = OK if c.ok_em else ("⏳" if ciclo.fim else "")
        linhas.append(" ".join(p for p in partes if p) + (f" {marca}" if marca else ""))
    saiu = [c for c in ciclo.carretas.values() if c.status == "Saiu sem ✅"]
    pend = [c for c in ciclo.carretas.values() if c.status == "Pendente no fechamento"]
    if saiu:
        linhas += ["", f"{ALERTA}\ufe0f Saíram do follow sem ✅:"]
        linhas += [f"{c.placa} ({c.bloco}) - {c.ultima.produtos or 'sem produtos'} - saiu em {c.saiu_em:%d/%m %H:%M}"
                   for c in sorted(saiu, key=lambda c: c.saiu_em)]
    if pend:
        linhas += ["", "⏳ Sem ✅ no fechamento:"]
        linhas += [f"{c.placa} ({c.bloco}) - {c.ultima.produtos or 'sem produtos'}" for c in pend]
    total = len(ciclo.carretas)
    ok = sum(1 for c in ciclo.carretas.values() if c.ok_em)
    linhas += ["", f"Descarregaram: {ok} de {total} carretas no ciclo."]
    return "\n".join(linhas)


def main() -> None:
    p = argparse.ArgumentParser(description="Monta o follow de descarga a partir da exportação do grupo.")
    p.add_argument("origem", type=Path, help="o .zip exportado do grupo ou o .txt da conversa")
    p.add_argument("--saida", type=Path, default=Path("."), help="pasta da planilha e do resumo (padrão: atual)")
    args = p.parse_args()
    if not args.origem.exists():
        sys.exit(f"Não encontrei {args.origem}")

    with tempfile.TemporaryDirectory() as tmp:
        mensagens = ler_exportacao(achar_txt(args.origem, Path(tmp)))
    if not mensagens:
        sys.exit("Não encontrei mensagens na exportação.")
    ciclos = acompanhar(mensagens)
    if not ciclos:
        sys.exit("Não encontrei nenhuma lista de follow (DESCARGA / ROTELE / ZERO HUM) na exportação.")

    planilha = args.saida / "follow_descarga.xlsx"
    resumo = args.saida / "follow_descarga.txt"
    try:
        salvar_planilha(ciclos, planilha)
    except PermissionError:
        sys.exit(f"Não consegui salvar {planilha}. Ela está aberta no Excel? Feche e rode de novo.")
    textos = [texto_follow(c) for c in reversed(ciclos)]
    resumo.write_text(("\n\n" + "-" * 40 + "\n\n").join(textos) + "\n", encoding="utf-8-sig")

    print(f"{len(mensagens)} mensagens de {mensagens[0].quando:%d/%m} a {mensagens[-1].quando:%d/%m}; "
          f"{len(ciclos)} ciclos de follow.")
    for c in reversed(ciclos):
        st = [x.status for x in c.carretas.values()]
        print(f"  Ciclo {nome_ciclo(c)}: {c.versoes} versões, {len(st)} carretas, "
              f"{st.count('Descarregou ✅')} descarregaram, {st.count('Saiu sem ✅')} saíram sem ✅, "
              f"{st.count('Pendente no fechamento')} pendentes no fechamento")
    print(f"\nPlanilha: {planilha}\nResumo:   {resumo}\n")
    print(textos[0])


if __name__ == "__main__":
    main()
