"""The documents stay in step (D46): every decision in spec.md has its own anchor and is listed in
docs/decisions.md with a link to it, and every relative link (and #anchor) in the README and the
docs resolves."""

import re
from pathlib import Path

import pytest

SPEC = Path("specs/001-hub-weather-risk/spec.md")
DECISIONS = Path("docs/decisions.md")
DOCS = [Path("README.md"), Path("docs/design.md"), DECISIONS, Path("evals/README.md")]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


SPEC_LINK = "../specs/001-hub-weather-risk/spec.md"


def spec_entries() -> list[tuple[str, str]]:
    """(anchor number or "", decision number) for each decision entry in spec.md."""
    text = SPEC.read_text()
    section = text[text.index("### Decisions left to us by Northline"):text.index("### Our assumptions (not asked)")]
    return re.findall(r'^- (?:<a id="d(\d+)"></a>)?\*\*D(\d+)\.', section, flags=re.M)


def spec_decisions() -> set[int]:
    return {int(n) for _, n in spec_entries()}


def index_leads() -> list[str]:
    return re.findall(r"^- \*\*(.+?)\*\*", DECISIONS.read_text(), flags=re.M | re.S)


def listed_decisions() -> set[int]:
    return {int(n) for lead in index_leads() for n in re.findall(r"\bD(\d+)\b", lead)}


def slug(heading: str) -> str:
    """GitHub's heading anchor: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    """Heading anchors plus explicit <a id="..."></a> anchors."""
    in_code, out = False, set()
    for line in path.read_text().splitlines():
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code:
            if line.startswith("#"):
                out.add(slug(line.lstrip("#")))
            out.update(re.findall(r'<a id="([^"]+)"></a>', line))
    return out


def test_every_decision_in_spec_is_in_the_index():
    in_spec = spec_decisions()
    assert in_spec == set(range(1, max(in_spec) + 1)), "spec.md decisions are not numbered D1..Dn without gaps"
    assert listed_decisions() == in_spec


def test_every_spec_decision_has_its_anchor():
    assert all(anchor == number for anchor, number in spec_entries()), [n for a, n in spec_entries() if a != n]


def test_every_decision_number_in_the_index_links_to_its_entry():
    for lead in index_leads():
        for n in re.findall(r"\bD(\d+)\b", lead):
            assert f"[D{n}]({SPEC_LINK}#d{n})" in lead, f"D{n} in decisions.md does not link to spec.md#d{n}"


@pytest.mark.parametrize("doc", DOCS, ids=str)
def test_relative_links_and_anchors_resolve(doc):
    for target in LINK.findall(doc.read_text()):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        path, _, anchor = target.partition("#")
        file = (doc.parent / path).resolve() if path else doc.resolve()
        assert file.exists(), f"{doc}: link to missing {target}"
        if anchor and file.suffix == ".md":
            assert anchor in anchors(file), f"{doc}: no heading for #{anchor} in {file.name}"
