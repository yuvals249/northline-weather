"""T054: the AI session exports in docs/ai-sessions/ carry no secrets, and the index lists every
file. The exporter redacts matches as [REDACTED]; this test fails if any file still matches.
The public demo sign-in value (demo-token-1 and the other demo-token values) and obvious
placeholders (<...>, $VAR, PASTE_..., YOUR_...) are allowed."""

import re
from pathlib import Path

DIR = Path(__file__).resolve().parents[2] / "docs" / "ai-sessions"
FILES = sorted(p for p in DIR.glob("*.md") if p.name != "README.md")

# (name, pattern). Each pattern needs a long value, so a prefix named in prose is not a match.
SECRET_PATTERNS = [
    ("xAI key", re.compile(r"\bxai-[A-Za-z0-9]{16,}")),
    ("sk- key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("AWS key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer token", re.compile(r"(?i)\bBearer\s+(?!demo-token|<)[A-Za-z0-9._~+/=-]{16,}")),
    ("key, secret or password assignment",
     re.compile(r"\b[A-Z][A-Z0-9_]*(?:API_KEY|SECRET|PASSWORD|PASSWD)\s*=\s*[\"']?(?![<$]|\[REDACTED\]|PASTE|YOUR)[^\s\"'<>]{8,}")),
    ("password or secret value",
     re.compile(r"(?i)\b(?:password|passwd|secret)\b[\"']?\s*[:=]\s*[\"']?(?![<$]|\[REDACTED\]|demo-token|PASTE|YOUR)[^\s\"',<>]{6,}")),
]
TOKENS = re.compile(r"\bNORTHLINE_TOKENS\s*=\s*[\"']?([^\s\"'<>`;)]+)")


def test_there_are_exports_to_check():
    assert len(FILES) >= 20, "the session exports and the two earlier files should be here"


def test_no_export_matches_a_secret_pattern():
    found = []
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        for name, rx in SECRET_PATTERNS:
            for m in rx.finditer(text):
                found.append(f"{path.name}: {name} at {text.count(chr(10), 0, m.start()) + 1}")
        for m in TOKENS.finditer(text):
            value = m.group(1)
            if "demo-token" not in value and value[0] not in "<$[":
                found.append(f"{path.name}: NORTHLINE_TOKENS value at {text.count(chr(10), 0, m.start()) + 1}")
    assert not found, found


def test_no_env_file_contents_are_exported():
    """A line that looks like an .env assignment of a real secret variable would match above;
    this also catches the file being dumped under its own name."""
    rx = re.compile(r"(?m)^(?:XAI_API_KEY|NORTHLINE_TOKENS)=(?![<$]|\[REDACTED\]|.*demo-token).+$")
    found = [p.name for p in FILES if rx.search(p.read_text(encoding="utf-8"))]
    assert not found, found


def test_the_index_lists_every_file():
    index = (DIR / "README.md").read_text(encoding="utf-8")
    missing = [p.name for p in FILES if f"({p.name})" not in index]
    assert not missing, missing


# Folders and tools on the author's machine that have nothing to do with this project. The
# exporter omits any line that names one, and any directory listing outside the repository.
UNRELATED = re.compile(r"(?i)savannah|nanoclaw|updated-cv|onecli|Application[ -]Support|scratch-workspaces")


def test_no_file_names_an_unrelated_folder():
    found = []
    for path in FILES:
        for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
            if UNRELATED.search(line):
                found.append(f"{path.name}:{number}")
    assert not found, found
