#!/usr/bin/env python3
"""Pull upstream Valkey release notes into this repo.

For every release published at https://github.com/valkey-io/valkey/releases
that is at or above --min-version and has no page in docs/release-notes/ yet,
this script:

  * renders docs/release-notes/<tag>.md from .github/release-notes/template.md
    (Percona style: contributor handles removed, PR numbers turned into inline
    links, sentence-case headings, link to the upstream notes at the top;
    for new minor releases (x.y.0) only the sections in KEEP_SECTIONS_MINOR
    are kept and the rest is summarised with a link to upstream),
  * adds the release to docs/release-notes/release-notes.md,
  * adds the release to the "Release notes" nav in mkdocs.yml,
  * writes a pull request body listing every release that differs from
    --base-ref, with links to the upstream notes at the top.

Upstream text is treated as untrusted: raw HTML is escaped, script-style
links and snippet includes are removed, and generated pages turn off
mkdocs-macros so nothing in them is run at build time.

Standard library only, so it runs on a bare GitHub runner.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import string
# B404: only runs git with fixed arguments, see changed_tags()
import subprocess  # nosec B404
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

UPSTREAM_REPO = "valkey-io/valkey"
API_PREFIX = f"https://api.github.com/repos/{UPSTREAM_REPO}/releases?"
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
UPSTREAM_RELEASE_URL = f"https://github.com/{UPSTREAM_REPO}/releases/tag/{{tag}}"
UPSTREAM_PR_URL = f"https://github.com/{UPSTREAM_REPO}/pull/{{num}}"

# Template and ignore list sit next to this script. The docs it edits are in
# --repo-root, which defaults to the repo this script is in. The workflow runs
# a copy of main's script against the PR branch's checkout.
TOOLS = Path(__file__).resolve().parents[2]
TEMPLATE = TOOLS / ".github" / "release-notes" / "template.md"
IGNORE = TOOLS / ".github" / "release-notes" / "ignore.txt"


def set_root(root: Path) -> None:
    global ROOT, RN_DIR, INDEX, MKDOCS
    ROOT = root.resolve()
    RN_DIR = ROOT / "docs" / "release-notes"
    INDEX = RN_DIR / "release-notes.md"
    MKDOCS = ROOT / "mkdocs.yml"


set_root(TOOLS)
MAX_NEW = 20  # pages added per run; the oldest go first and the rest wait for the next run

TAG_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-rc(\d+))?$")


# --------------------------------------------------------------------------
# Versions
# --------------------------------------------------------------------------

def version_key(tag: str):
    """Sort key: GA sorts above its own RCs. None if not a release tag."""
    m = TAG_RE.match(tag)
    if not m:
        return None
    major, minor, patch, rc = m.groups()
    return (int(major), int(minor), int(patch), 0 if rc else 1, int(rc or 0))


def series(tag: str) -> str:
    major, minor = TAG_RE.match(tag).groups()[:2]
    return f"{major}.{minor}"


def label(tag: str) -> str:
    m = TAG_RE.match(tag)
    base = ".".join(m.groups()[:3])
    return f"{base} RC{m.group(4)}" if m.group(4) else base


# --------------------------------------------------------------------------
# Upstream
# --------------------------------------------------------------------------

def fetch_releases(min_key) -> list[dict]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "release-notes-sync"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    releases = []
    for page in range(1, 6):
        url = f"{API_PREFIX}per_page=100&page={page}"
        if not url.startswith(API_PREFIX):  # only ever the fixed https GitHub API URL
            raise SystemExit(f"refusing to fetch {url}")
        req = urllib.request.Request(url, headers=headers)
        # B310: fixed https URL, checked above
        with urllib.request.urlopen(req, timeout=30) as resp:  # nosec B310
            batch = json.loads(resp.read(20 * 1024 * 1024))
        if not isinstance(batch, list):
            raise SystemExit(f"unexpected response from {url}")
        if not batch:
            break
        releases.extend(batch)
        # Releases come newest first; stop paging once a whole page is too old.
        keys = [version_key(r["tag_name"]) for r in batch]
        if all(k is None or k < min_key for k in keys):
            break
    return releases


# --------------------------------------------------------------------------
# Body conversion
# --------------------------------------------------------------------------

ATTRIBUTION_RE = re.compile(r"\s+by\s+@[\w.-]+(?:\s*(?:,|and|&)\s*@[\w.-]+)*", re.I)
PR_GROUP_RE = re.compile(r"\((#\d+(?:\s*,\s*#\d+)*)\)")
HEADING_RE = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
URGENCY_RE = re.compile(r"^upgrade\s+urgency\s*:?\s*\**([A-Za-z]+)\**\s*:?\s*(.*)$", re.I)
SKIP_SECTION_RE = re.compile(r"^(new\s+)?contributors\b", re.I)
FENCE_RE = re.compile(r"^\s*(```|~~~)")
SNIPPET_RE = re.compile(r"-{1,}8<-{1,}")
UNSAFE_LINK_RE = re.compile(r"\]\(\s*(?:javascript|data|vbscript|file):[^)]*\)", re.I)
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def escape_html(line: str) -> str:
    """Escape < outside inline code so upstream text cannot inject HTML."""
    parts = re.split(r"(`+[^`]*`+)", line)
    return "".join(p if p.startswith("`") else p.replace("<", "&lt;") for p in parts)


def sanitize(lines: list[str]) -> list[str]:
    out, in_fence = [], False
    for line in lines:
        line = CONTROL_RE.sub("", line)
        if SNIPPET_RE.search(line):
            continue  # never let upstream text include files at build time
        if FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if not in_fence:
            line = escape_html(UNSAFE_LINK_RE.sub("](#)", line))
        out.append(line)
    return out


def sentence_case(text: str) -> str:
    words = text.split(" ")
    out = [words[0]]
    for w in words[1:]:
        # Keep acronyms (TLS, RDB), names with inner capitals (OpenSSL) and versions.
        if w.isupper() or any(c.isdigit() for c in w) or any(c.isupper() for c in w[1:]):
            out.append(w)
        else:
            out.append(w.lower())
    return " ".join(out)


SETEXT_RE = re.compile(r"^\s*(=+|-+)\s*$")
LIST_RE = re.compile(r"^\s*([*+-]|\d+\.)\s")


def setext_to_atx(lines: list[str]) -> list[str]:
    """Turn 'Title' + '=====' (older upstream notes) into '### Title'."""
    out, i, in_fence = [], 0, False
    while i < len(lines):
        line = lines[i]
        if FENCE_RE.match(line):
            in_fence = not in_fence
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if (not in_fence and line.strip() and SETEXT_RE.match(nxt)
                and not LIST_RE.match(line) and not HEADING_RE.match(line)):
            out.append(f"### {line.strip()}")
            i += 2
            continue
        out.append(line)
        i += 1
    return out


# For new minor releases (x.y.0 and its RCs) upstream lists hundreds of items.
# Keep only the sections that matter when upgrading; count the rest.
KEEP_SECTIONS_MINOR = [
    re.compile(r"^security\b", re.I),
    re.compile(r"^behaviou?r changes?\b", re.I),
    re.compile(r"^new features\b", re.I),
]


def is_minor_release(tag: str) -> bool:
    return version_key(tag)[2] == 0


def trim_minor(body: list[str], tag: str) -> list[str]:
    """Keep intro text and the KEEP_SECTIONS_MINOR sections; summarise the rest."""
    out, keep, dropped = [], True, 0
    for line in body:
        if line.startswith("### "):
            keep = any(p.match(line[4:]) for p in KEEP_SECTIONS_MINOR)
        if keep:
            out.append(line)
        elif line.startswith("* "):
            dropped += 1  # top-level items only; wrapped lines and sub-items are not counted
    if dropped:
        out += ["", f"This release also includes {dropped} other improvements and bug fixes. "
                    f"For the full list, see the [Valkey {label(tag)} release notes]"
                    f"({UPSTREAM_RELEASE_URL.format(tag=tag)})."]
    return out


def convert(release: dict) -> dict:
    tag = release["tag_name"]
    lines = sanitize((release.get("body") or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"))

    # Title, for example "Valkey 9.2.0 GA  -  Released Wed 18 November 2026",
    # optionally underlined with dashes or written as a markdown heading.
    heading = None
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines:
        first = HEADING_RE.sub(r"\1", lines[0]).strip()
        if first.lower().startswith("valkey"):
            heading = re.sub(r"\s+", " ", first)
            lines.pop(0)
            if lines and re.fullmatch(r"\s*[-=]{3,}\s*", lines[0]):
                lines.pop(0)
    lines = setext_to_atx(lines)
    if not heading:
        published = datetime.strptime(release["published_at"][:10], "%Y-%m-%d")
        heading = f"Valkey {label(tag)} - Released {published:%a %d %B %Y}"

    urgency, urgency_text = "LOW", ""
    body, skipping, in_urgency = [], False, False

    def link_group(m: re.Match) -> str:
        nums = re.findall(r"\d+", m.group(1))
        return "(" + ", ".join(f"[#{n}]({UPSTREAM_PR_URL.format(num=n)})" for n in nums) + ")"

    for raw in lines:
        line = raw.rstrip()
        if in_urgency:
            # The urgency sentence can wrap over several lines; it ends at a blank line.
            if line.strip() and not HEADING_RE.match(line):
                urgency_text += " " + line.strip()
                continue
            in_urgency = False
        m = URGENCY_RE.match(line.strip())
        if m and not any(b.strip() for b in body):
            urgency = m.group(1).upper()
            urgency_text = (" " + m.group(2).strip()) if m.group(2).strip() else ""
            in_urgency = True
            continue
        h = HEADING_RE.match(line)
        if h:
            title = h.group(1).strip()
            skipping = bool(SKIP_SECTION_RE.match(title))
            if not skipping:
                body.append(f"### {sentence_case(title)}")
            continue
        if skipping or line.strip().lower().startswith("**full changelog**"):
            continue
        line = ATTRIBUTION_RE.sub("", line)
        line = PR_GROUP_RE.sub(link_group, line)
        line = re.sub(r"^(\s*)[-+] ", r"\1* ", line)
        body.append(line)

    if is_minor_release(tag):
        body = trim_minor(body, tag)

    # Blank line around headings, no runs of blank lines, trimmed ends.
    text = "\n".join(body)
    text = re.sub(r"\n*(^### .*$)\n*", r"\n\n\1\n\n", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    return {
        "version": label(tag),
        "upstream_url": UPSTREAM_RELEASE_URL.format(tag=tag),
        "heading": heading,
        "urgency": urgency,
        "urgency_text": urgency_text,
        "body": text,
    }


def render(release: dict) -> str:
    template = string.Template(TEMPLATE.read_text(encoding="utf-8"))
    out = template.substitute(convert(release))
    return re.sub(r"\n{3,}", "\n\n", out).rstrip() + "\n"


# --------------------------------------------------------------------------
# Index page and mkdocs nav
# --------------------------------------------------------------------------

def file_key(filename: str):
    return version_key(filename[:-3]) if filename.endswith(".md") else None


def update_index(tag: str) -> None:
    lines = INDEX.read_text(encoding="utf-8").split("\n")
    new_entry = f"* [{label(tag)}]({tag}.md)"
    target = series(tag)
    sec_re = re.compile(r"^## Version (\d+)\.(\d+)\.x\s*$")

    for i, line in enumerate(lines):
        m = sec_re.match(line)
        if m and f"{m.group(1)}.{m.group(2)}" == target:
            start = i + 1
            while start < len(lines) and not lines[start].startswith("* "):
                start += 1
            end = start
            while end < len(lines) and lines[end].startswith("* "):
                end += 1
            entries = lines[start:end] + [new_entry]
            entries.sort(key=lambda e: file_key(re.search(r"\(([^)]+)\)", e).group(1)) or (), reverse=True)
            lines[start:end] = entries
            break
    else:
        block = [f"## Version {target}.x", "", new_entry, ""]
        tkey = tuple(map(int, target.split(".")))
        pos = len(lines)
        for i, line in enumerate(lines):
            m = sec_re.match(line)
            if m and (int(m.group(1)), int(m.group(2))) < tkey:
                pos = i
                break
        else:
            if lines and lines[-1] == "":
                pos = len(lines) - 1
                block = [""] + block[:-1]
        lines[pos:pos] = block

    INDEX.write_text("\n".join(lines), encoding="utf-8")


def update_nav(tag: str) -> None:
    lines = MKDOCS.read_text(encoding="utf-8").split("\n")
    top = next(i for i, l in enumerate(lines) if re.match(r"^\s*- Release notes:\s*$", l))
    indent = len(lines[top]) - len(lines[top].lstrip())
    child = " " * (indent + 2)
    grandchild = " " * (indent + 4)
    block_end = top + 1
    while block_end < len(lines) and (
        not lines[block_end].strip() or len(lines[block_end]) - len(lines[block_end].lstrip()) > indent
    ):
        block_end += 1

    target = series(tag)
    new_entry = f'{grandchild}- "{label(tag)}": release-notes/{tag}.md'
    ser_re = re.compile(rf"^{child}- (\d+)\.(\d+)\.x:\s*$")

    for i in range(top + 1, block_end):
        m = ser_re.match(lines[i])
        if m and f"{m.group(1)}.{m.group(2)}" == target:
            end = i + 1
            while end < block_end and lines[end].startswith(grandchild + "- "):
                end += 1
            entries = lines[i + 1:end] + [new_entry]
            entries.sort(key=lambda e: file_key(e.rsplit("/", 1)[-1].strip()) or (), reverse=True)
            lines[i + 1:end] = entries
            break
    else:
        tkey = tuple(map(int, target.split(".")))
        pos, last_series_end = None, None
        for i in range(top + 1, block_end):
            m = ser_re.match(lines[i])
            if m:
                if (int(m.group(1)), int(m.group(2))) < tkey and pos is None:
                    pos = i
                j = i + 1
                while j < block_end and lines[j].startswith(grandchild):
                    j += 1
                last_series_end = j
        if pos is None:
            pos = last_series_end if last_series_end is not None else top + 2
        lines[pos:pos] = [f"{child}- {target}.x:", new_entry]

    MKDOCS.write_text("\n".join(lines), encoding="utf-8")


# --------------------------------------------------------------------------
# PR body
# --------------------------------------------------------------------------

def changed_tags(base_ref: str) -> list[str]:
    """Release pages on disk that the base ref does not have."""
    git = shutil.which("git")
    if not git:
        raise SystemExit("git not found")
    # B603: absolute git path, no shell, validated ref after --end-of-options.
    cmd = [git, "ls-tree", "--name-only", "--end-of-options", base_ref, "docs/release-notes/"]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True)  # nosec B603
    out = result.stdout.split()
    on_base = {Path(p).stem for p in out}
    tags = [p.stem for p in RN_DIR.glob("*.md") if version_key(p.stem) and p.stem not in on_base]
    return sorted(tags, key=version_key, reverse=True)


def pr_body(tags: list[str], reviewers: str, remaining: int = 0) -> str:
    upstream = "\n".join(
        f"- **{label(t)}**: {UPSTREAM_RELEASE_URL.format(tag=t)}" for t in tags
    )
    files = "\n".join(f"- `docs/release-notes/{t}.md`" for t in tags)
    who = " ".join(f"@{r.strip()}" for r in reviewers.split(",") if r.strip())
    waiting = ""
    if remaining:
        waiting = (f"**{remaining} more upstream releases are waiting.** At most {MAX_NEW} are added per run. "
                   "Run the workflow again, or wait for the next scheduled run, to add them to this PR.\n\n")
    return f"""## Upstream Valkey release notes

Compare against the upstream notes while reviewing:

{upstream}

## What this PR does

Adds release notes generated from the upstream Valkey releases above, using `.github/release-notes/template.md`:

{files}

The index page (`docs/release-notes/release-notes.md`) and the `Release notes` nav in `mkdocs.yml` are updated too.

## Review checklist

- [ ] Wording follows the Percona style guide
- [ ] Upgrade urgency and release date match upstream
- [ ] Items that do not apply to Percona packages are removed
- [ ] Links resolve in the built site

{waiting}Review requested from {who or "the docs team"}. Created by the `Sync Valkey release notes` workflow, which adds new releases to this PR until it is merged. To skip a release for good, add its tag to `.github/release-notes/ignore.txt`.
"""


# --------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-version", default="9.2.0", help="oldest upstream tag to track")
    ap.add_argument("--tags", default="", help="comma-separated tags to process (default: all new ones)")
    ap.add_argument("--include-rc", action="store_true", help="also track release candidates")
    ap.add_argument("--base-ref", default="origin/main", help="ref the PR body is computed against")
    ap.add_argument("--reviewers", default="", help="comma-separated GitHub logins, for the PR body")
    ap.add_argument("--pr-body", help="write the PR body to this file")
    ap.add_argument("--dry-run", action="store_true", help="list what would be added and stop")
    ap.add_argument("--repo-root", type=Path, help="docs repo to edit (default: the repo this script is in)")
    args = ap.parse_args()
    if args.repo_root:
        set_root(args.repo_root)
    if not (INDEX.is_file() and MKDOCS.is_file()):
        sys.exit(f"{ROOT} does not look like the percona-valkey-doc repo")

    if not REF_RE.match(args.base_ref) or ".." in args.base_ref:
        sys.exit(f"--base-ref {args.base_ref!r} is not a plain git ref like origin/main")
    min_key = version_key(args.min_version)
    if not min_key:
        sys.exit(f"--min-version {args.min_version!r} is not a version like 9.2.0")
    wanted = {t.strip() for t in args.tags.split(",") if t.strip()}
    ignored = set()
    if IGNORE.exists():
        ignored = {l.split("#")[0].strip() for l in IGNORE.read_text(encoding="utf-8").splitlines()} - {""}

    pending = []
    for rel in fetch_releases(min_key):
        tag = rel["tag_name"]
        key = version_key(tag)
        if rel.get("draft") or key is None or key < min_key:
            continue
        if wanted and tag not in wanted:
            continue
        if (rel.get("prerelease") or key[3] == 0) and not (args.include_rc or tag in wanted):
            continue
        if tag in ignored or (RN_DIR / f"{tag}.md").exists():
            continue
        pending.append(rel)
    pending.sort(key=lambda r: version_key(r["tag_name"]))
    remaining = max(0, len(pending) - MAX_NEW)
    pending = pending[:MAX_NEW]

    for rel in pending:
        tag = rel["tag_name"]
        print(f"{'would add' if args.dry_run else 'adding'} {tag}")
        if args.dry_run:
            continue
        (RN_DIR / f"{tag}.md").write_text(render(rel), encoding="utf-8")
        update_index(tag)
        update_nav(tag)
    if not pending:
        print("no new upstream releases")
    if remaining:
        print(f"{remaining} more new releases wait for the next run (at most {MAX_NEW} per run)")

    added = ",".join(r["tag_name"] for r in pending)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"added={added}\nremaining={remaining}\n")

    if args.pr_body and not args.dry_run:
        tags = changed_tags(args.base_ref)
        if tags:
            Path(args.pr_body).write_text(pr_body(tags, args.reviewers, remaining), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
