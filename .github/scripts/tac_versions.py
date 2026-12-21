"""Print the latest patch of each twilio-agent-connect minor in range, with a Python to test it on.

Output is a JSON list of `{"tac": VERSION, "python": "3.X"}`. The Python is the oldest
one that both this package and that release support, from the release's
`data-requires-python` on the index; a release no supported Python can install is left
out, since users can't install it either.

Reads the package's simple index page from UV_INDEX_URL (set by the Artifactory
OIDC action on internal runners, where pypi.org may not be reachable), falling
back to pypi.org. Usage: tac_versions.py [SPECIFIER]
"""

from __future__ import annotations

import base64
import html.parser
import json
import os
import re
import sys
import urllib.parse
import urllib.request

import tomllib
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

PACKAGE = "twilio-agent-connect"
PYTHON_CANDIDATES = [f"3.{minor}" for minor in range(8, 20)]
FILENAME = re.compile(r"twilio[_-]agent[_-]connect-([^-/#\"']+?)(?:-py|\.tar\.gz|\.zip)", re.I)


def load_project() -> dict:
    with open("pyproject.toml", "rb") as f:
        return tomllib.load(f)["project"]


def declared_spec(project: dict) -> SpecifierSet:
    for dependency in project["dependencies"]:
        requirement = Requirement(dependency)
        if requirement.name == PACKAGE:
            return requirement.specifier
    sys.exit(f"{PACKAGE} not found in pyproject.toml dependencies")


def supported_pythons(project: dict) -> list[str]:
    spec = SpecifierSet(project["requires-python"])
    return [python for python in PYTHON_CANDIDATES if python in spec]


class _IndexLinks(html.parser.HTMLParser):
    """Collects (href, data-requires-python) for every link on a simple index page."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            attributes = dict(attrs)
            self.links.append(
                (attributes.get("href") or "", attributes.get("data-requires-python"))
            )


def fetch_index(index_url: str) -> str:
    parts = urllib.parse.urlsplit(index_url.rstrip("/") + f"/{PACKAGE}/")
    headers = {"Accept": "text/html"}
    if parts.username is not None or parts.password is not None:
        user = urllib.parse.unquote(parts.username or "")
        password = urllib.parse.unquote(parts.password or "")
        creds = f"{user}:{password}"
        headers["Authorization"] = "Basic " + base64.b64encode(creds.encode()).decode()
        parts = parts._replace(netloc=parts.hostname + (f":{parts.port}" if parts.port else ""))
    request = urllib.request.Request(urllib.parse.urlunsplit(parts), headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode()


def release_pythons(page: str) -> dict[Version, str | None]:
    """Map each release on the index page to its `Requires-Python`, or None if unstated."""
    parser = _IndexLinks()
    parser.feed(page)
    releases: dict[Version, str | None] = {}
    for href, requires_python in parser.links:
        match = FILENAME.search(href)
        if not match:
            continue
        try:
            version = Version(match.group(1))
        except InvalidVersion:
            continue
        if releases.get(version) is None:
            releases[version] = requires_python
    return releases


def latest_patches(versions: set[Version], spec: SpecifierSet) -> list[Version]:
    latest: dict[tuple[int, int], Version] = {}
    for version in versions:
        if version.is_prerelease or version.is_devrelease or version not in spec:
            continue
        key = (version.major, version.minor)
        if key not in latest or version > latest[key]:
            latest[key] = version
    return [latest[key] for key in sorted(latest)]


def oldest_python(requires_python: str | None, pythons: list[str]) -> str | None:
    if not requires_python:
        return pythons[0] if pythons else None
    spec = SpecifierSet(requires_python)
    return next((python for python in pythons if f"{python}.0" in spec), None)


def main() -> None:
    project = load_project()
    spec = SpecifierSet(sys.argv[1]) if len(sys.argv) > 1 else declared_spec(project)
    pythons = supported_pythons(project)
    index_url = os.environ.get("UV_INDEX_URL") or "https://pypi.org/simple/"
    releases = release_pythons(fetch_index(index_url))
    result = []
    for version in latest_patches(set(releases), spec):
        python = oldest_python(releases[version], pythons)
        if python is None:
            print(
                f"Skipping {PACKAGE} {version}: needs Python {releases[version]}, "
                f"this package supports {', '.join(pythons)}",
                file=sys.stderr,
            )
            continue
        result.append({"tac": str(version), "python": python})
    if not result:
        sys.exit(f"No {PACKAGE} releases match {spec}")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
