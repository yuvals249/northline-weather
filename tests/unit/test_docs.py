"""The documents stay in step (D46): every decision in spec.md is listed in docs/decisions.md, and
every relative link (and #anchor) in the README and the docs resolves."""

import re
from pathlib import Path

import pytest

SPEC = Path("specs/001-hub-weather-risk/spec.md")
DECISIONS = Path("docs/decisions.md")
DOCS = [Path("README.md"), Path("docs/design.md"), DECISIONS, Path("evals/README.md")]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def spec_decisions() -> set[int]:
    text = SPEC.read_text()
    section = text[text.index("### Decisions left to us by Northline"):text.index("### Our assumptions (not asked)")]
    return {int(n) for n in re.findall(r"^- \*\*D(\d+)\.", section, flags=re.M)}


def listed_decisions() -> set[int]:
    leads = re.findall(r"^- \*\*(.+?)\*\*", DECISIONS.read_text(), flags=re.M | re.S)
    return {int(n) for lead in leads for n in re.findall(r"\bD(\d+)\b", lead)}


def slug(heading: str) -> str:
    """GitHub's heading anchor: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    in_code, out = False, set()
    for line in path.read_text().splitlines():
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code and line.startswith("#"):
            out.add(slug(line.lstrip("#")))
    return out


def test_every_decision_in_spec_is_in_the_index():
    in_spec = spec_decisions()
    assert in_spec == set(range(1, max(in_spec) + 1)), "spec.md decisions are not numbered D1..Dn without gaps"
    assert listed_decisions() == in_spec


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
