"""
PDF export of a brief: report data -> LaTeX (latex/brief.tex.j2) -> PDF, black and white.

The engine is SANOX_LATEX if set, otherwise the first of tectonic, xelatex, lualatex, pdflatex found on PATH,
otherwise Tectonic in %LOCALAPPDATA%/Programs/tectonic (where it was installed on the dev machine).
The template works with all of them (TeX Gyre Heros; fontspec under XeTeX/LuaTeX, T1 + tgheros under pdfTeX).
"""

import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import jinja2

HERE = Path(__file__).resolve().parent / "latex"
ENGINES = ("tectonic", "xelatex", "lualatex", "pdflatex")
MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre")


class LatexUnavailable(RuntimeError):
    pass


class LatexFailed(RuntimeError):
    pass


_SPECIAL = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
    "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "°": r"\textdegree{}", "≥": r"$\geq$", "≤": r"$\leq$",
    "→": r"$\rightarrow$", "×": r"$\times$", "µ": r"\textmu{}", "…": r"\dots{}", "\n": r"\newline ",
}
_SPECIAL_RE = re.compile("|".join(re.escape(k) for k in _SPECIAL))


def tex(value: Any) -> str:
    if value is None:
        return ""
    return _SPECIAL_RE.sub(lambda m: _SPECIAL[m.group(0)], str(value))


_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(HERE)),
    block_start_string=r"\BLOCK{", block_end_string="}",
    variable_start_string=r"\VAR{", variable_end_string="}",
    comment_start_string=r"\#{", comment_end_string="}",
    trim_blocks=True, lstrip_blocks=True, autoescape=False,
    finalize=lambda v: tex(v) if isinstance(v, str) else ("" if v is None else v),
)


def french_datetime(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year} à {d.hour} h {d:%M}"


def render_tex(report: Dict[str, Any], *, ticket: str, arrived_at: str,
               signed: Optional[Dict[str, Any]] = None) -> str:
    """`report` is report_generator.apply_review(...) output, without the conversation."""
    order = report.get("section_order") or [s["id"] for s in report["sections"]]
    by_id = {s["id"]: s for s in report["sections"]}
    choices = report.get("abbreviation_choices") or {}
    abbreviations = []
    for a in report.get("abbreviations", []):
        chosen = choices.get(a["abbreviation"])
        if not a["ambiguous"]:
            meaning = a["expansion"]
        elif chosen and chosen != "__keep__":
            meaning = f"{chosen} (précisé par le médecin)"
        else:
            meaning = "plusieurs sens possibles : " + " / ".join(m["meaning"] for m in a["meanings"])
        abbreviations.append({"abbreviation": a["abbreviation"], "meaning": meaning})
    headline_note = {
        "gemma": "Motif rédigé par Gemma à partir de la synthèse française.",
        "composed": "Motif composé à partir de la synthèse française.",
        "doctor": "Motif rédigé par le médecin.",
    }.get(report["headline"].get("source"), "")
    attention = sorted((a for a in report["attention"] if a["kind"] != "to_clarify"),
                       key=lambda a: a["kind"] != "warning_sign")
    return _env.get_template("brief.tex.j2").render(
        report=report,
        sections=[by_id[s] for s in order if s in by_id and s != "coverage"],  # coverage stays on screen only
        attention=attention,
        abbreviations=abbreviations,
        headline_note=headline_note,
        exam_items=report.get("exam_items") or [],
        doctor_note=(report.get("doctor_note") or "").strip(),
        ticket=ticket,
        arrived=french_datetime(arrived_at),
        signed={**signed, "at": french_datetime(signed["at"])} if signed else None,
    )


def engine() -> Optional[str]:
    configured = os.environ.get("SANOX_LATEX")
    if configured:
        return configured if shutil.which(configured) or Path(configured).exists() else None
    found = next((e for e in ENGINES if shutil.which(e)), None)
    if found:
        return found
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "tectonic" / "tectonic.exe"
    return str(local) if os.environ.get("LOCALAPPDATA") and local.exists() else None


def compile_pdf(source: str, timeout: int = 180) -> bytes:
    exe = engine()
    if not exe:
        raise LatexUnavailable("Aucun moteur LaTeX n'est installé sur le serveur (tectonic, xelatex, lualatex ou pdflatex).")
    with tempfile.TemporaryDirectory(prefix="sanox-brief-") as tmp:
        work = Path(tmp)
        (work / "brief.tex").write_text(source, encoding="utf-8")
        shutil.copy(HERE / "sanox-logo-bw.png", work / "sanox-logo-bw.png")
        name = Path(exe).stem.lower()
        if name == "tectonic":
            runs = [[exe, "--keep-logs", "brief.tex"]]  # tectonic reruns by itself until references settle
        else:
            once = [exe, "-interaction=nonstopmode", "-halt-on-error", "brief.tex"]
            runs = [once, once]  # second run resolves "Page x / y"
        for cmd in runs:
            done = subprocess.run(cmd, cwd=work, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=timeout)
            if done.returncode != 0:
                log = (work / "brief.log").read_text(encoding="utf-8", errors="replace") if (work / "brief.log").exists() else ""
                raise LatexFailed((done.stdout + done.stderr + log)[-3000:])
        return (work / "brief.pdf").read_bytes()
