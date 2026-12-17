"""Check the skill package: one skill folder, its frontmatter, the plugin manifests, one version.

The version is written in four places: SKILL.md's metadata.version (which is also the Python
package's version, through pyproject.toml's [tool.hatch.version]), .claude-plugin/plugin.json,
plugin.json at the root, and CHANGELOG.md's newest release heading. When given, the release tag
is a fifth. All must agree.

plugin.json at the root is the Agent Plugins 1.0.0 manifest that GitHub Copilot and the
awesome-copilot marketplace read. Its schema allows fewer fields than Claude Code's, so it is a
second file rather than the same one. Each field the two formats share must hold the same value in
both files or be absent from both; its version is compared above with the other version sources.
Run with no arguments in CI and with `--tag vX.Y.Z` in the release workflow.

The frontmatter is read with regular expressions rather than a YAML parser, to keep the project
free of dependencies. That is why the description must be one double-quoted line.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from scripts import release_notes

ROOT = Path(__file__).resolve().parent.parent
NAME = "reask"
SKILL = Path("skills") / NAME / "SKILL.md"
DESCRIPTION_LIMIT = 1024  # the Agent Skills specification's cap
IGNORED = {".git", ".venv", "build", "dist"}
AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AGENT_PLUGINS_FIELDS = {
    "$schema",
    "name",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
    "extensions",
}
# The fields both manifest formats define. `version` is left to versions(), so that one stale
# version is reported once.
SHARED_FIELDS = sorted(AGENT_PLUGINS_FIELDS - {"$schema", "extensions", "version"})


def _frontmatter(skill: str) -> str | None:
    match = re.match(r"\A---\n(.*?)\n---\n", skill, re.S)
    return match.group(1) if match else None


def _field(frontmatter: str, pattern: str) -> str | None:
    match = re.search(pattern, frontmatter, re.M)
    return match.group(1) if match else None


def _json(root: Path, name: str, directory: str = ".claude-plugin") -> dict[str, Any]:
    data: dict[str, Any] = json.loads((root / directory / name).read_text("utf-8"))
    return data


def versions(root: Path) -> dict[str, str | None]:
    frontmatter = _frontmatter((root / SKILL).read_text(encoding="utf-8")) or ""
    return {
        "SKILL.md metadata.version": _field(frontmatter, r'^\s+version:\s*"([^"]+)"\s*$'),
        ".claude-plugin/plugin.json": _json(root, "plugin.json").get("version"),
        "plugin.json": _json(root, "plugin.json", ".").get("version"),
        "CHANGELOG.md's newest release": release_notes.latest(
            (root / "CHANGELOG.md").read_text(encoding="utf-8")
        ),
    }


def structure(root: Path) -> list[str]:
    problems = []
    skills = sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("SKILL.md")
        if not IGNORED & set(p.relative_to(root).parts)
    )
    if skills != [SKILL.as_posix()]:
        problems.append(f"expected exactly one skill, {SKILL.as_posix()}; found {skills}")
        if not (root / SKILL).is_file():
            return problems
    frontmatter = _frontmatter((root / SKILL).read_text(encoding="utf-8"))
    if frontmatter is None:
        return [*problems, "SKILL.md must begin with YAML frontmatter"]
    if _field(frontmatter, r"^name:\s*(\S+)\s*$") != NAME:
        problems.append(f"SKILL.md name must be {NAME!r}")
    description = _field(frontmatter, r'^description:\s*"((?:[^"\\]|\\.)*)"\s*$')
    if description is None:
        problems.append("SKILL.md description must be one double-quoted line")
    elif len(description) > DESCRIPTION_LIMIT:
        problems.append(
            f"SKILL.md description is {len(description)} chars, over {DESCRIPTION_LIMIT}"
        )
    # The plugin finds the skill through the default skills/ directory; a "skills" override
    # would load something else.
    plugin = _json(root, "plugin.json")
    if plugin.get("name") != NAME or "skills" in plugin:
        problems.append(f'plugin.json must be named {NAME!r} and must not override "skills"')
    agent = _json(root, "plugin.json", ".")
    if agent.get("$schema") != AGENT_PLUGINS_SCHEMA:
        problems.append(f"the root plugin.json's $schema must be {AGENT_PLUGINS_SCHEMA}")
    if extra := sorted(set(agent) - AGENT_PLUGINS_FIELDS):
        problems.append(f"the root plugin.json has fields outside Agent Plugins 1.0.0: {extra}")
    if missing := [k for k in ("name", "version", "description") if not agent.get(k)]:
        problems.append(f"the root plugin.json lacks {missing}, which Agent Plugins requires")
    if differ := [k for k in SHARED_FIELDS if agent.get(k) != plugin.get(k)]:
        problems.append(f"the root plugin.json differs from .claude-plugin's in {differ}")
    market = _json(root, "marketplace.json")
    entries = [(p.get("name"), p.get("source")) for p in market.get("plugins", [])]
    if entries != [(NAME, "./")]:
        problems.append(f'marketplace.json must list one plugin {NAME!r} with source "./"')
    return problems


def check(root: Path, tag: str | None = None) -> list[str]:
    problems = structure(root)
    if not (root / SKILL).is_file():
        return problems
    found = versions(root)
    expected = found["SKILL.md metadata.version"]
    if tag is not None:
        found["tag"] = tag[1:] if tag.startswith("v") else None
    problems += [
        f"{name}: {value!r} != SKILL.md's {expected!r}"
        for name, value in found.items()
        if value != expected
    ]
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    if expected is not None and release_notes.notes(changelog, expected) is None:
        problems.append(f"CHANGELOG.md has no release notes for {expected}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="the release tag, vX.Y.Z")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    problems = check(args.root, args.tag)
    for problem in problems:
        print(f"::error::{problem}", file=sys.stderr)
    if not problems:
        version = versions(args.root)["SKILL.md metadata.version"]
        print(f"skill package ok, one version everywhere: {version}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
