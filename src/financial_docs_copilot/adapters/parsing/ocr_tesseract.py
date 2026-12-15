"""Tesseract OCR engine (ADR-008, ADR-015). Runs the local `tesseract` command; no network.

Text and quality both come from Tesseract's TSV output: words are joined into lines in the
order Tesseract reports them, and quality is the mean word confidence scaled to [0, 1]. The
quality is the engine's own estimate, recorded per page so low pages go to human review. It is
not a measure of accuracy against the source (INV-09, INV-17).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess  # nosec B404: fixed argv, no shell, absolute path from shutil.which

from financial_docs_copilot.ports.parser import OcrError, OcrText

DEFAULT_TIMEOUT_S = 120.0
_VERSION_RE = re.compile(r"tesseract\s+v?(\d+(?:\.\d+){0,3})", re.IGNORECASE)


class TesseractOcr:
    name = "tesseract"

    def __init__(
        self,
        command: str,
        version: str,
        language: str = "eng",
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self._command = command
        self.version = version
        self._language = language
        self._timeout_s = timeout_s

    @classmethod
    def detect(cls, command: str = "tesseract", language: str = "eng") -> TesseractOcr | None:
        """The engine, if the binary and the language data are installed; otherwise None."""
        path = shutil.which(command)
        if path is None:
            return None
        try:
            out = _run([path, "--version"], None, 30.0)
            langs = _run([path, "--list-langs"], None, 30.0)
        except OcrError:
            return None
        match = _VERSION_RE.search(out.decode("utf-8", "replace"))
        available = {line.strip() for line in langs.decode("utf-8", "replace").splitlines()}
        if match is None or language not in available:
            return None
        return cls(path, match.group(1), language)

    def recognise(self, image: bytes) -> OcrText:
        argv = [self._command, "stdin", "stdout", "-l", self._language, "--psm", "3", "tsv"]
        out = _run(argv, image, self._timeout_s)
        return parse_tsv(out.decode("utf-8", "replace"))


_PASSED_ENV = ("PATH", "TESSDATA_PREFIX", "LANG", "LC_ALL", "HOME", "TMPDIR")


def _run(argv: list[str], data: bytes | None, timeout_s: float) -> bytes:
    # One thread per process: pages are already OCR'd in parallel by the caller. Only what
    # tesseract needs is passed on, never the app's secrets (DB URLs, API keys; INV-15).
    env = {k: os.environ[k] for k in _PASSED_ENV if k in os.environ}
    env["OMP_THREAD_LIMIT"] = "1"
    try:
        proc = subprocess.run(  # noqa: S603  # nosec B603: fixed argv, shell=False
            argv, input=data, capture_output=True, timeout=timeout_s, check=False, env=env
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        msg = f"tesseract failed: {type(exc).__name__}"
        raise OcrError(msg) from exc
    if proc.returncode != 0:
        msg = f"tesseract exited with status {proc.returncode}"
        raise OcrError(msg)
    return proc.stdout


def parse_tsv(tsv: str) -> OcrText:
    """Text (one line per Tesseract line) and mean word confidence from TSV output."""
    lines: dict[tuple[int, int, int, int], list[str]] = {}
    confidences: list[float] = []
    rows = tsv.splitlines()
    for row in rows[1:]:  # first row is the header
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5":  # level 5 = word
            continue
        try:
            key = (int(cols[1]), int(cols[2]), int(cols[3]), int(cols[4]))
            conf = float(cols[10])
        except ValueError:
            continue
        word = cols[11].strip()
        if not word or conf < 0:
            continue
        lines.setdefault(key, []).append(word)
        confidences.append(min(conf, 100.0) / 100.0)
    text = "\n".join(" ".join(words) for words in lines.values())
    quality = round(sum(confidences) / len(confidences), 4) if confidences else 0.0
    return OcrText(text=text, quality=quality)
