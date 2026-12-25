"""Assinatura das Releases: atestado antes da Release, notas da versão e o texto de conferência do README.

A receita é a do skills-by-rdd (v1.12.0). Roda no CI e antes de cada Release, sem rede, só com a biblioteca padrão:
python3 -B -m unittest discover -s tests -t tests
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
WORKFLOW = RAIZ / ".github/workflows/release.yml"
PACOTE = RAIZ / "scripts/package.sh"
NOTAS = RAIZ / "scripts/notas-assinatura.py"
README = RAIZ / "README.md"
REPO = "robertodiasduarte/spec-make"
TITULO = "🔏 Conferir a assinatura de uma skill"
# a âncora que o GitHub dá ao título: minúsculas, sem o emoji, espaço vira hífen
ANCORA = re.sub(r"[^\w\- ]", "", TITULO.lower()).replace(" ", "-")
ATTEST = "actions/attest-build-provenance@4d101475d8b20a2381f78447822ac1eab6504dd8"
PUBLICA = "softprops/action-gh-release@3bb12739c298aeb8a4eeaf626c5b8d85266b0e65"
PERMISSOES = ["attestations: write", "contents: write", "id-token: write"]
ANTES = ("bash scripts/publish-check.sh", "python3 scripts/check-versions.py",
         "python3 -m unittest discover -s tests -t tests")


def sem_comentarios(texto: str) -> str:
    return "\n".join(re.sub(r"\s+#.*$", "", l) for l in texto.splitlines() if not l.lstrip().startswith("#"))


def passos(texto: str) -> list[str]:
    """Os passos do único job, em ordem, sem comentários."""
    corpo = sem_comentarios(texto).split("    steps:\n", 1)
    return re.split(r"^(?=      - )", corpo[1], flags=re.M)[1:] if len(corpo) == 2 else []


def permissoes(cabeca: str, recuo: str) -> list[str] | None:
    """O bloco permissions: naquele recuo, em ordem alfabética (None = não há bloco)."""
    m = re.search(r"^%spermissions:\n((?:%s  \S.*(?:\n|\Z))+)" % (recuo, recuo), cabeca, re.M)
    return sorted(l.strip() for l in m.group(1).splitlines()) if m else None


def erros(texto: str) -> list[str]:
    """As violações das regras do workflow de Release (vazia = passa)."""
    err = []
    cabeca = sem_comentarios(texto).split("    steps:\n", 1)[0]
    if not re.search(r'^on:\n  push:\n    tags: \["v\*"\]\n\s*^permissions:', cabeca, re.M):
        err.append("o disparo não é só por tag v*")
    if permissoes(cabeca, "") != ["contents: read"]:
        err.append("a permissão do topo não é só contents: read")
    if permissoes(cabeca, "    ") != PERMISSOES:
        err.append("as permissões do job não são exatamente " + ", ".join(PERMISSOES))
    if len(re.findall(r"^  [\w-]+:$", cabeca.split("jobs:\n", 1)[-1], re.M)) != 1 or texto.count("    steps:\n") != 1:
        err.append("o workflow tem mais de um job")
    if "continue-on-error" in cabeca:
        err.append("continue-on-error no job")
    ps = passos(texto)
    i_sums = next((i for i, p in enumerate(ps) if "bash scripts/package.sh" in p), None)
    i_att = next((i for i, p in enumerate(ps) if ATTEST in p), None)
    i_pub = next((i for i, p in enumerate(ps) if PUBLICA in p), None)
    if None in (i_sums, i_att, i_pub):
        return err + ["falta o passo do pacote, do atestado ou da Release"]
    if not i_sums < i_att < i_pub:
        err.append("ordem diferente de pacote, atestado, Release")
    if sum("scripts/package.sh" in p for p in ps) != 1:
        err.append("o pacote é gerado mais de uma vez: o zip publicado pode não ser o atestado")
    if sum(bool(re.search(r"action-gh-release@|\bgh release\b|/releases\b", p)) for p in ps) != 1:
        err.append("há mais de um passo que publica Release")
    for cmd in ANTES:
        if not any(re.search(r"^\s*run: %s( -v)?$" % re.escape(cmd), p, re.M) for p in ps[:i_sums]):
            err.append("saiu de antes do pacote: " + cmd)
    if not re.search(r"^\s*subject-checksums: dist/SHA256SUMS\.txt$", ps[i_att], re.M):
        err.append("o atestado não é sobre o dist/SHA256SUMS.txt")
    meio = "".join(ps[i_att + 1:i_pub])
    if not (re.search(r"^\s*BUNDLE: \$\{\{ steps\.attest\.outputs\.bundle-path \}\}$", meio, re.M)
            and re.search(r'^\s*cp "\$BUNDLE" dist/atestado\.sigstore\.json$', meio, re.M)
            and re.search(r"^\s*id: attest$", ps[i_att], re.M)):
        err.append("o atestado não é copiado para dist/ antes da Release")
    for arq in ("dist/*.zip", "dist/SHA256SUMS.txt", "dist/atestado.sigstore.json"):
        if not re.search(r"^\s*%s$" % re.escape(arq), ps[i_pub], re.M):
            err.append("a Release não publica " + arq)
    # Nenhum passo do job precisa de condição: qualquer if: ou continue-on-error abre um jeito de publicar sem conferir.
    for p in ps:
        if re.search(r"^\s*(- )?(continue-on-error|if):", p, re.M):
            err.append("passo que deixa a Release sair com uma falha antes dela")
    return err


class AtestadoAntesDaRelease(unittest.TestCase):
    def test_workflow(self):
        self.assertEqual(erros(WORKFLOW.read_text(encoding="utf-8")), [])

    def test_pacote_grava_o_sha256sums_de_todos_os_zips(self):
        self.assertRegex(PACOTE.read_text(encoding="utf-8"),
                         r"(?m)^\(cd dist && shasum -a 256 \*\.zip > SHA256SUMS\.txt\)$")


class FalhaNoAtestadoNaoPublica(unittest.TestCase):
    """Cada defeito plantado no workflow precisa reprovar, e pelo motivo certo: prova que a regra avalia alguma coisa."""

    def test_mutantes(self):
        t = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(erros(t), [])
        sujeito = "          subject-checksums: dist/SHA256SUMS.txt\n"
        att = re.search(r"^      - name: [^\n]*\n        id: attest\n.*?(?=^      - )", t, re.M | re.S).group(0)
        publica = re.search(r"^        uses: softprops[^\n]*\n", t, re.M).group(0)
        falha = "passo que deixa a Release sair"
        mutantes = {
            "atestado depois da Release": (t.replace(att, "") + "\n" + att, "ordem diferente"),
            "sem id-token": (t.replace("      id-token: write", "      id-token: read"), "permissões do job"),
            "sem attestations": (t.replace("      attestations: write", "      attestations: read"), "permissões do job"),
            "permissão a mais no job": (t.replace("      attestations: write", "      attestations: write\n"
                                                  "      packages: write"), "permissões do job"),
            "escrita no topo": (t.replace("\n  contents: read", "\n  contents: write"), "permissão do topo"),
            "continue-on-error no atestado": (t.replace(sujeito, sujeito + "        continue-on-error: true\n"), falha),
            "if always na Release": (t.replace(publica, "        if: always()\n" + publica), falha),
            "if com !cancelled na Release": (t.replace(publica, "        if: ${{ !cancelled() }}\n" + publica), falha),
            "Release sem o atestado": (t.replace("            dist/atestado.sigstore.json\n", ""), "não publica"),
            "outro sujeito": (t.replace(sujeito, "          subject-path: dist/*.txt\n"), "não é sobre"),
            "pacote refeito depois do atestado": (t.replace('          cp "$BUNDLE"', "          bash scripts/package.sh\n"
                                                            '          cp "$BUNDLE"'), "mais de uma vez"),
            "disparo também por branch": (t.replace('    tags: ["v*"]', '    tags: ["v*"]\n    branches: [main]'), "disparo"),
            "cópia do atestado que engole a falha": (t.replace("dist/atestado.sigstore.json\n          python3",
                                                              "dist/atestado.sigstore.json || true\n          python3"),
                                                    "não é copiado"),
            "outra publicação antes do atestado": (t.replace(att, "      - name: Cedo\n        run: gh release create x\n\n"
                                                             + att), "mais de um passo que publica"),
            "gate que engole a falha": (t.replace("bash scripts/publish-check.sh", "bash scripts/publish-check.sh || true"),
                                        "saiu de antes"),
            "sem os testes": (t.replace("python3 -m unittest discover -s tests -t tests", "true"), "saiu de antes"),
        }
        for nome, (m, motivo) in mutantes.items():
            with self.subTest(nome):
                self.assertNotEqual(m, t, "o mutante não mudou nada")
                self.assertTrue(any(motivo in e for e in erros(m)), erros(m))


class NotasDaRelease(unittest.TestCase):
    def roda(self, sums: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "SHA256SUMS.txt"
            arq.write_text(sums, encoding="utf-8")
            r = subprocess.run([sys.executable, str(NOTAS), "--repo", REPO, "--readme", "https://x/#a", str(arq)],
                               capture_output=True, encoding="utf-8", timeout=30)
            return r.returncode, r.stdout

    def test_um_comando_por_skill(self):
        nomes = sorted(p.name + ".zip" for p in (RAIZ / "skills").iterdir() if p.is_dir())
        self.assertEqual(len(nomes), 5)
        rc, out = self.roda("".join("%064x  %s\n" % (i, n) for i, n in enumerate(nomes)))
        self.assertEqual(rc, 0)
        self.assertEqual(re.findall(r"^gh attestation verify (\S+) --repo %s --bundle atestado\.sigstore\.json$" % REPO,
                                    out, re.M), nomes)
        for p in ("✓ Verification succeeded!", "Qualquer outra: não use", "virou uma pasta", "recompactado",
                  "Source code", "https://x/#a"):
            self.assertIn(p, out)

    def test_lista_vazia_ou_estranha_reprova(self):
        self.assertEqual(self.roda("")[0], 1)
        self.assertEqual(self.roda("isto não é um hash\n")[0], 1)

    def test_workflow_publica_as_notas_com_o_link_da_secao(self):
        ps = passos(WORKFLOW.read_text(encoding="utf-8"))
        gera = next((p for p in ps if "notas-assinatura.py" in p), "")
        self.assertIn("set -euo pipefail", gera)
        self.assertIn("--repo " + REPO, gera)
        self.assertIn("dist/SHA256SUMS.txt > dist/NOTAS.md", gera)
        self.assertIn('--readme "https://github.com/%s#%s"' % (REPO, ANCORA), gera)
        publica = next((p for p in ps if PUBLICA in p), "")
        self.assertRegex(publica, r"(?m)^\s*body_path: dist/NOTAS\.md$")
        self.assertRegex(publica, r"(?m)^\s*generate_release_notes: true$")


class TextoDeQuemBaixa(unittest.TestCase):
    def secao(self, titulo: str = TITULO) -> str:
        m = re.search(r"^## %s$.*?(?=^## |\Z)" % re.escape(titulo), README.read_text(encoding="utf-8"), re.M | re.S)
        self.assertTrue(m, "seção ausente no README: " + titulo)
        return m.group(0)

    def test_pecas_em_ordem(self):
        s = self.secao()
        pecas = ("**O que é.**", "**Por que importa.**", "**Como conferir.**", "brew install gh",
                 "winget install --id GitHub.cli -e", "cd ~/Downloads", "cd $HOME\\Downloads",
                 "✓ Verification succeeded!", "qualquer outra resposta", "Safari", "compactou de novo", "Source code",
                 "shasum -a 256 -c SHA256SUMS.txt", "Não prova quem publicou", "não prova que a skill é segura")
        pos = [s.find(p) for p in pecas]
        self.assertNotIn(-1, pos, [p for p, i in zip(pecas, pos) if i < 0])
        self.assertEqual(pos, sorted(pos))

    def test_comando_usa_uma_skill_que_existe(self):
        m = re.search(r"^\s*gh attestation verify (\S+)\.zip --repo %s --bundle atestado\.sigstore\.json$" % REPO,
                      self.secao(), re.M)
        self.assertTrue(m, "comando ausente")
        self.assertTrue((RAIZ / "skills" / m.group(1) / "SKILL.md").is_file())

    def test_nao_promete_seguranca(self):
        for frase in re.split(r"(?<=[.!?])\s+", self.secao()):
            if re.search(r"\bsegur[ao]s?\b|garant", frase, re.I):
                self.assertRegex(frase, r"\bnão\b", frase)

    def test_instalacao_aponta_para_a_secao(self):
        self.assertIn("[%s](#%s)" % (TITULO.split(" ", 1)[1], ANCORA), self.secao("Instalação"))


if __name__ == "__main__":
    unittest.main()
