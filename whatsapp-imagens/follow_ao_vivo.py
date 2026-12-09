#!/usr/bin/env python3
"""
Follow de descarga ao vivo: o monitor guarda cada mensagem de texto do grupo de logística e,
a cada lista nova, refaz o follow (as regras são as do follow_descarga.py) e grava a planilha e o
texto na pasta configurada.

As mensagens ficam num registro local (pasta "follow" do monitor): uma linha por mensagem,
edição ou exclusão. Assim edições e mensagens apagadas no WhatsApp entram no follow, e nada se
perde se a pasta de destino (OneDrive) estiver indisponível ou a planilha aberta no Excel.

Para trazer o histórico de antes de ligar o monitor (uma vez), na pasta do monitor:
    py follow_ao_vivo.py --importar "LOGÍSTICA - PUXADA#RETORNO.zip"
Pode rodar com o monitor ligado; o que o monitor já recebeu não é duplicado.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA))

import follow_descarga as fd  # noqa: E402
import visitas as vs  # noqa: E402  (leitura das mensagens do WhatsApp e trava entre programas)

log = logging.getLogger("monitor")
JANELA_DUPLICADA = timedelta(minutes=2)


def _normal(texto: str) -> str:
    return re.sub(r"\s+", " ", texto or "").strip().casefold()


class ColetorFollow:
    def __init__(self, pasta_local: Path, destino: Path):
        self.pasta_local = pasta_local
        self.registro = pasta_local / "mensagens.jsonl"
        self.destino = destino
        pasta_local.mkdir(parents=True, exist_ok=True)
        self._trava_thread = threading.Lock()

    @contextmanager
    def _trava(self):
        with self._trava_thread, vs.trava_de_arquivo(self.pasta_local / ".trava"):
            yield

    # ---------------------------------------------------------------- registro

    def registrar(self, evento) -> bool:
        """Guarda uma mensagem do grupo (texto, edição ou exclusão). Devolve True se mudou algo."""
        dado = vs.interpretar(evento)
        if dado is None:
            return False
        dado.pop("_baixar", None)
        if dado["tipo"] == "msg" and "texto" not in dado:
            return False  # foto, áudio etc.: o follow é feito só com texto
        if dado["tipo"] == "edicao" and "texto" not in dado:
            return False
        if not dado.get("remetente") and evento.Info.MessageSource.IsFromMe:
            dado["remetente"] = "eu"
        with self._trava():
            if dado["tipo"] == "msg" and dado["id"] in {r.get("id") for r in self._ler() if r["tipo"] == "msg"}:
                return False  # o WhatsApp às vezes entrega a mesma mensagem de novo
            self._acrescentar([dado])
        return True

    def _acrescentar(self, registros: list[dict]) -> None:
        with self.registro.open("a", encoding="utf-8") as f:
            for r in registros:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def _ler(self) -> list[dict]:
        if not self.registro.exists():
            return []
        saida = []
        for linha in self.registro.read_text(encoding="utf-8").splitlines():
            try:
                saida.append(json.loads(linha))
            except json.JSONDecodeError:
                continue  # linha cortada (PC desligou no meio da gravação)
        return saida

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

    # ---------------------------------------------------------------- histórico pela exportação

    def importar(self, exportacao: Path) -> tuple[int, int]:
        """Acrescenta as mensagens da exportação que o monitor ainda não tem. Devolve (novas, puladas)."""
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

    # ---------------------------------------------------------------- planilha e texto

    def publicar(self) -> str | None:
        """Refaz o follow e grava planilha + texto no destino. Devolve o resumo do follow atual.

        Levanta OSError se o destino não estiver disponível ou a planilha estiver aberta."""
        mensagens = self.mensagens()
        follows = fd.acompanhar(mensagens) if mensagens else []
        if not follows:
            return None
        if not self.destino.is_dir() and self.destino.parent.is_dir():
            self.destino.mkdir()
        if not self.destino.is_dir():
            raise FileNotFoundError(f"a pasta {self.destino} não existe ou o OneDrive não está sincronizado")
        planilha = self.destino / "follow_descarga.xlsx"
        texto = self.destino / "follow_descarga.txt"
        # Grava num temporário e troca de uma vez: quem lê a pasta nunca pega o arquivo pela metade
        tmp_planilha = planilha.with_name("~tmp_" + planilha.name)
        try:
            fd.salvar_planilha(follows, tmp_planilha)
            os.replace(tmp_planilha, planilha)
        finally:
            tmp_planilha.unlink(missing_ok=True)
        textos = [fd.texto_follow(f) for f in reversed(follows)]
        tmp_texto = texto.with_name("~tmp_" + texto.name)
        tmp_texto.write_text(("\n\n" + "-" * 40 + "\n\n").join(textos) + "\n", encoding="utf-8-sig")
        os.replace(tmp_texto, texto)
        atual = follows[-1]
        st = [c.status for c in atual.carretas.values()]
        return (f"{len(st)} carretas, {st.count('Descarregou ✅')} descarregaram, "
                f"{st.count('Saiu sem ✅')} saíram sem ✅")


def main() -> None:
    p = argparse.ArgumentParser(description="Traz o histórico do grupo de logística para o follow ao vivo.")
    p.add_argument("--importar", type=Path, required=True, metavar="EXPORTACAO",
                   help="o .zip (ou .txt) exportado do grupo")
    args = p.parse_args()
    tela = logging.StreamHandler(sys.stdout)
    tela.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(tela)
    log.setLevel(logging.INFO)
    log.propagate = False
    try:
        config = json.loads((PASTA / "config.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        config = {}
    if not config.get("follow_saida"):
        sys.exit("Configure o follow primeiro, nesta pasta:  py monitorar_grupo.py --follow-grupo \"LOGÍSTICA\" "
                 "--follow-saida \"C:\\...\\pasta\"")
    if not args.importar.exists():
        sys.exit(f"Não encontrei {args.importar}")
    coletor = ColetorFollow(PASTA / "follow", Path(config["follow_saida"]))
    novas, puladas = coletor.importar(args.importar)
    print(f"Histórico: {novas} mensagens novas, {puladas} já estavam no registro.")
    try:
        resumo = coletor.publicar()
    except OSError as erro:
        sys.exit(f"As mensagens foram guardadas, mas não consegui gravar o follow ({erro}). "
                 "O monitor grava quando o destino estiver disponível.")
    print(f"Follow atualizado em {coletor.destino}" + (f": {resumo}" if resumo else ""))


if __name__ == "__main__":
    main()
