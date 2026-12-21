"""The connector manifest (`manifest.toml`): model, loader and validator.

Every field is documented in docs/manifest.md. Validation collects every
problem at once, each as an `Issue` naming the file, the field and the
problem, so a contributor can fix them all in one go.
"""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Literal
from urllib.parse import urlsplit

from sediment_connector.connector import SCOPE_PLACEHOLDER
from sediment_connector.kinds import NetworkExit, SourceKind, StorageClass

CATEGORIES: Final = (
    "video",
    "music",
    "streaming",
    "encyclopedia",
    "dictionary",
    "reference",
    "news",
    "forum",
    "blog",
    "education",
    "general",
)
"""Marketplace categories. Adding one is a change to this SDK, reviewed like any other."""

TODO_MARKER: Final = "TODO"
"""Placeholder marker: allowed in `license` and in display texts, with a warning."""

MAX_ICON_BYTES: Final = 64 * 1024

ID_PATTERN: Final = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
MAX_ID_LENGTH: Final = 40
_SEMVER_RE: Final = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$"
)
_DOMAIN_RE: Final = re.compile(r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_LANGUAGE_RE: Final = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{1,8})*$")
_TAG_RE: Final = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_EDITION_RE: Final = re.compile(r"^[a-z0-9]+([_-][a-z0-9]+)*$")
_SPDX_RE: Final = re.compile(r"^[A-Za-z0-9.+\-() ]+$")
_ENTRYPOINT_RE: Final = re.compile(r"^[A-Za-z_]\w*(\.[A-Za-z_]\w*)*:[A-Za-z_]\w*$")
_PACKAGE_NAME_RE: Final = re.compile(r"^[a-z0-9]+([._-][a-z0-9]+)*$")
# An SVG icon must not load anything: it is displayed by a UI that never goes online.
_EXTERNAL_REF_RE: Final = re.compile(
    r"""(href|src)\s*=\s*["']\s*(https?:|//)|url\(\s*["']?\s*(https?:|//)|@import""",
    re.IGNORECASE,
)
_MAX_NAME: Final = 50
_MAX_SUMMARY: Final = 120
_MAX_DESCRIPTION: Final = 2000
_MAX_TAGS: Final = 10
_MAX_CATEGORIES: Final = 3

_TOP_LEVEL_KEYS: Final = frozenset(
    {
        "id",
        "name",
        "kind",
        "version",
        "summary",
        "description",
        "authors",
        "license",
        "homepage",
        "repository",
        "icon",
        "entrypoint",
        "categories",
        "tags",
        "languages",
        "min_sediment_version",
        "storage_classes",
        "network",
        "application",
        "wiki",
        "website",
    }
)


class Severity(StrEnum):
    """How bad an `Issue` is. Errors fail validation; warnings are reported only."""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Issue:
    """One validation problem: which file, which field (dotted path), what is wrong."""

    path: Path
    field: str
    message: str
    severity: Severity = Severity.ERROR

    def __str__(self) -> str:
        location = f"{self.path}: {self.field}" if self.field else str(self.path)
        return f"{location}: {self.severity.value}: {self.message}"


class ManifestError(ValueError):
    """A manifest has at least one error. `issues` lists every problem found."""

    def __init__(self, issues: list[Issue]) -> None:
        self.issues = issues
        super().__init__("\n".join(str(issue) for issue in issues))


@dataclass(frozen=True)
class ApplicationSection:
    """The `[application]` table."""

    network_exits: tuple[NetworkExit, ...]
    auto_update: tuple[str, ...] = ()
    """Python packages Sediment keeps at their latest version on the box (e.g. `yt-dlp`)."""


@dataclass(frozen=True)
class WikiSection:
    """The `[wiki]` table."""

    editions: tuple[str, ...] | Literal["dynamic"]


@dataclass(frozen=True)
class WebsiteSection:
    """The `[website]` table."""

    url: str
    scope: str


@dataclass(frozen=True)
class Manifest:
    """A validated `manifest.toml`. Field meanings: docs/manifest.md."""

    path: Path
    id: str
    name: str
    kind: SourceKind
    version: str
    summary: str
    description: str
    authors: tuple[str, ...]
    license: str
    homepage: str
    repository: str | None
    icon: str
    entrypoint: str
    categories: tuple[str, ...]
    tags: tuple[str, ...]
    languages: tuple[str, ...]
    min_sediment_version: str
    storage_classes: tuple[StorageClass, ...]
    network_domains: tuple[str, ...]
    application: ApplicationSection | None
    wiki: WikiSection | None
    website: WebsiteSection | None

    @property
    def folder(self) -> Path:
        """The connector folder: the directory containing the manifest."""
        return self.path.parent

    @property
    def package(self) -> str:
        """The connector's Python package name, derived from its id."""
        return package_name(self.id)


def package_name(connector_id: str) -> str:
    """Python package of a connector: `sediment_connector_<id>`, dashes becoming underscores."""
    return "sediment_connector_" + connector_id.replace("-", "_")


def load_manifest(path: Path) -> Manifest:
    """Load and validate a manifest. Warnings are ignored; errors raise `ManifestError`."""
    manifest, issues = check_manifest(path)
    errors = [issue for issue in issues if issue.severity is Severity.ERROR]
    if manifest is None or errors:
        raise ManifestError(errors)
    return manifest


def check_manifest(path: Path) -> tuple[Manifest | None, list[Issue]]:
    """Validate a manifest, returning it (or `None` on any error) and every issue found."""
    reader = _Reader(path)
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except OSError as error:
        reader.error("", f"cannot read file: {error.strerror or error}")
        return None, reader.issues
    except tomllib.TOMLDecodeError as error:
        reader.error("", f"invalid TOML: {error}")
        return None, reader.issues
    manifest = _parse(reader, data)
    if any(issue.severity is Severity.ERROR for issue in reader.issues):
        return None, reader.issues
    return manifest, reader.issues


class _Reader:
    """Reads typed fields from a TOML table and records issues instead of raising."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.folder = path.parent
        self.issues: list[Issue] = []

    def error(self, field: str, message: str) -> None:
        self.issues.append(Issue(self.path, field, message))

    def warn(self, field: str, message: str) -> None:
        self.issues.append(Issue(self.path, field, message, Severity.WARNING))

    def unknown_keys(self, table: Mapping[str, Any], allowed: frozenset[str], prefix: str) -> None:
        for key in sorted(set(table) - allowed):
            self.error(f"{prefix}{key}", "unknown field (check the spelling in docs/manifest.md)")

    def string(
        self,
        table: Mapping[str, Any],
        key: str,
        prefix: str = "",
        *,
        required: bool = True,
        max_length: int | None = None,
        multiline: bool = False,
        allow_empty: bool = False,
    ) -> str:
        field = f"{prefix}{key}"
        if key not in table:
            if required:
                self.error(field, "missing required field")
            return ""
        value = table[key]
        if not isinstance(value, str):
            self.error(field, f"must be a string, got {_toml_type(value)}")
            return ""
        if not value.strip() and not allow_empty:
            self.error(field, "must not be empty")
            return ""
        if not multiline and "\n" in value:
            self.error(field, "must be a single line")
        if max_length is not None and len(value) > max_length:
            self.error(field, f"must be at most {max_length} characters, got {len(value)}")
        return value

    def string_list(
        self,
        table: Mapping[str, Any],
        key: str,
        prefix: str = "",
        *,
        required: bool = True,
        allow_empty: bool = False,
        max_items: int | None = None,
        pattern: re.Pattern[str] | None = None,
        pattern_hint: str = "",
    ) -> tuple[str, ...]:
        field = f"{prefix}{key}"
        if key not in table:
            if required:
                self.error(field, "missing required field")
            return ()
        value = table[key]
        if not isinstance(value, list):
            self.error(field, f"must be a list of strings, got {_toml_type(value)}")
            return ()
        if not value and not allow_empty:
            self.error(field, "must not be empty")
        if max_items is not None and len(value) > max_items:
            self.error(field, f"must have at most {max_items} items, got {len(value)}")
        items: list[str] = []
        for index, item in enumerate(value):
            item_field = f"{field}[{index}]"
            if not isinstance(item, str) or not item.strip():
                self.error(item_field, f"must be a non-empty string, got {item!r}")
                continue
            if pattern is not None and not pattern.match(item):
                self.error(item_field, f"{item!r} is not valid: {pattern_hint}")
            if item in items:
                self.error(item_field, f"duplicate value {item!r}")
            items.append(item)
        return tuple(items)

    def enum_list[E: StrEnum](
        self, table: Mapping[str, Any], key: str, enum: type[E], prefix: str = ""
    ) -> tuple[E, ...]:
        allowed = ", ".join(repr(member.value) for member in enum)
        names = self.string_list(table, key, prefix)
        members: list[E] = []
        for index, name in enumerate(names):
            try:
                members.append(enum(name))
            except ValueError:
                self.error(f"{prefix}{key}[{index}]", f"{name!r} is not one of {allowed}")
        return tuple(members)

    def table(
        self, data: Mapping[str, Any], key: str, *, required: bool = True
    ) -> Mapping[str, Any] | None:
        if key not in data:
            if required:
                self.error(key, f"missing required table [{key}]")
            return None
        value = data[key]
        if not isinstance(value, dict):
            self.error(key, f"must be a table ([{key}]), got {_toml_type(value)}")
            return None
        return value

    def local_file(self, field: str, value: str) -> Path | None:
        """Resolve a path relative to the connector folder; it must exist and stay inside it."""
        if not value:
            return None
        relative = Path(value)
        resolved = (self.folder / relative).resolve()
        if relative.is_absolute() or not resolved.is_relative_to(self.folder.resolve()):
            self.error(field, f"{value!r} must be a relative path inside the connector folder")
            return None
        if not resolved.is_file():
            self.error(field, f"file {value!r} does not exist")
            return None
        return resolved


def _parse(reader: _Reader, data: Mapping[str, Any]) -> Manifest:
    reader.unknown_keys(data, _TOP_LEVEL_KEYS, "")

    connector_id = reader.string(data, "id", max_length=MAX_ID_LENGTH)
    if connector_id:
        _check_id(reader, connector_id)

    name = reader.string(data, "name", max_length=_MAX_NAME)

    kind_value = reader.string(data, "kind")
    kind: SourceKind | None = None
    if kind_value:
        try:
            kind = SourceKind(kind_value)
        except ValueError:
            allowed = ", ".join(repr(member.value) for member in SourceKind)
            reader.error("kind", f"{kind_value!r} is not one of {allowed}")

    version = reader.string(data, "version")
    if version and not _SEMVER_RE.match(version):
        reader.error("version", f"{version!r} is not a semantic version like '1.2.3'")

    summary = reader.string(data, "summary", max_length=_MAX_SUMMARY)

    description = reader.string(data, "description", multiline=True)
    if _is_markdown_path(description):
        reader.local_file("description", description)
    elif len(description) > _MAX_DESCRIPTION:
        reader.error(
            "description",
            f"inline description must be at most {_MAX_DESCRIPTION} characters "
            "(or point to a .md file instead)",
        )

    authors = reader.string_list(data, "authors")

    license_value = reader.string(data, "license")
    if license_value == TODO_MARKER:
        reader.warn("license", "no license chosen yet; pick an SPDX identifier before publishing")
    elif license_value and not _SPDX_RE.match(license_value):
        reader.error("license", f"{license_value!r} is not an SPDX license expression")

    homepage = reader.string(data, "homepage")
    if homepage:
        _check_https_url(reader, "homepage", homepage)
    repository = reader.string(data, "repository", required=False) or None
    if repository:
        _check_https_url(reader, "repository", repository)

    icon = reader.string(data, "icon")
    _check_icon(reader, icon)

    entrypoint = reader.string(data, "entrypoint")
    if entrypoint:
        _check_entrypoint(reader, entrypoint, connector_id)

    categories = reader.string_list(
        data,
        "categories",
        max_items=_MAX_CATEGORIES,
        pattern=re.compile("^(" + "|".join(CATEGORIES) + ")$"),
        pattern_hint="must be one of " + ", ".join(CATEGORIES),
    )
    tags = reader.string_list(
        data,
        "tags",
        required=False,
        allow_empty=True,
        max_items=_MAX_TAGS,
        pattern=_TAG_RE,
        pattern_hint="tags are lower-case words separated by dashes",
    )
    languages = reader.string_list(
        data,
        "languages",
        pattern=_LANGUAGE_RE,
        pattern_hint="use a BCP 47 language tag like 'en' or 'pt-BR' ('mul' for many)",
    )

    min_sediment_version = reader.string(data, "min_sediment_version")
    if min_sediment_version and not _SEMVER_RE.match(min_sediment_version):
        reader.error(
            "min_sediment_version",
            f"{min_sediment_version!r} is not a semantic version like '0.1.0'",
        )

    storage_classes = reader.enum_list(data, "storage_classes", StorageClass)

    network = reader.table(data, "network") or {}
    reader.unknown_keys(network, frozenset({"domains"}), "network.")
    domains = reader.string_list(
        network,
        "domains",
        "network.",
        allow_empty=True,
        pattern=_DOMAIN_RE,
        pattern_hint="use a lower-case host name like 'example.org' or '*.example.org'",
    )

    application, wiki, website = _parse_kind_tables(reader, data, kind)

    for field, value in (("name", name), ("summary", summary), ("description", description)):
        if TODO_MARKER in value:
            reader.warn(field, "still contains a TODO placeholder")
    for index, author in enumerate(authors):
        if TODO_MARKER in author:
            reader.warn(f"authors[{index}]", "still contains a TODO placeholder")

    # A generic website connector contacts whatever site the user adds.
    generic_website = website is not None and not website.url
    if kind is not None and "domains" in network and not domains and not generic_website:
        reader.error("network.domains", "must list every domain the connector contacts")
    if website is not None and website.url and domains:
        host = urlsplit(website.url).hostname or ""
        if not any(_domain_matches(pattern, host) for pattern in domains):
            reader.error("network.domains", f"must include the host of website.url ({host!r})")

    return Manifest(
        path=reader.path,
        id=connector_id,
        name=name,
        kind=kind or SourceKind.WEBSITE,
        version=version,
        summary=summary,
        description=description,
        authors=authors,
        license=license_value,
        homepage=homepage,
        repository=repository,
        icon=icon,
        entrypoint=entrypoint,
        categories=categories,
        tags=tags,
        languages=languages,
        min_sediment_version=min_sediment_version,
        storage_classes=storage_classes,
        network_domains=domains,
        application=application,
        wiki=wiki,
        website=website,
    )


def _parse_kind_tables(
    reader: _Reader, data: Mapping[str, Any], kind: SourceKind | None
) -> tuple[ApplicationSection | None, WikiSection | None, WebsiteSection | None]:
    for other in SourceKind:
        if other is not kind and other.value in data and kind is not None:
            reader.error(
                other.value, f"table [{other.value}] is only allowed for kind = {other.value!r}"
            )

    application = wiki = website = None
    if kind is SourceKind.APPLICATION:
        table = reader.table(data, "application")
        if table is not None:
            reader.unknown_keys(table, frozenset({"network_exits", "auto_update"}), "application.")
            exits = reader.enum_list(table, "network_exits", NetworkExit, "application.")
            auto_update = reader.string_list(
                table,
                "auto_update",
                "application.",
                required=False,
                allow_empty=True,
                pattern=_PACKAGE_NAME_RE,
                pattern_hint="a Python package name such as yt-dlp",
            )
            application = ApplicationSection(network_exits=exits, auto_update=auto_update)
    elif kind is SourceKind.WIKI:
        table = reader.table(data, "wiki")
        if table is not None:
            reader.unknown_keys(table, frozenset({"editions"}), "wiki.")
            wiki = WikiSection(editions=_parse_editions(reader, table))
    elif kind is SourceKind.WEBSITE:
        table = reader.table(data, "website")
        if table is not None:
            reader.unknown_keys(table, frozenset({"url", "scope"}), "website.")
            url = reader.string(table, "url", "website.", allow_empty=True)
            if url:
                _check_site_url(reader, url)
            scope = reader.string(table, "scope", "website.")
            if scope and scope != SCOPE_PLACEHOLDER:
                reader.error(
                    "website.scope",
                    f"the scope format is not defined yet; use {SCOPE_PLACEHOLDER!r}",
                )
            website = WebsiteSection(url=url, scope=scope)
    return application, wiki, website


def _parse_editions(
    reader: _Reader, table: Mapping[str, Any]
) -> tuple[str, ...] | Literal["dynamic"]:
    value = table.get("editions")
    if value == "dynamic":
        return "dynamic"
    if isinstance(value, str):
        reader.error("wiki.editions", f"must be a list of edition ids or 'dynamic', got {value!r}")
        return ()
    return reader.string_list(
        table,
        "editions",
        "wiki.",
        pattern=_EDITION_RE,
        pattern_hint="edition ids are lower-case words separated by '-' or '_'",
    )


def _check_id(reader: _Reader, connector_id: str) -> None:
    if not ID_PATTERN.match(connector_id):
        reader.error(
            "id", f"{connector_id!r} must be lower-case letters and digits separated by dashes"
        )
    if connector_id != reader.folder.name:
        reader.error(
            "id", f"{connector_id!r} must equal the connector folder name {reader.folder.name!r}"
        )


def _check_https_url(reader: _Reader, field: str, url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        reader.error(field, f"{url!r} must be an https:// URL")


def _check_site_url(reader: _Reader, url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        reader.error("website.url", f"{url!r} must be an http:// or https:// URL, or empty")
    elif parts.username is not None or parts.password is not None:
        reader.error("website.url", "must not contain a user name or password")


def _check_icon(reader: _Reader, icon: str) -> None:
    if not icon:
        return
    if not icon.endswith(".svg"):
        reader.error("icon", f"{icon!r} must be an .svg file")
        return
    path = reader.local_file("icon", icon)
    if path is None:
        return
    content = path.read_bytes()
    if len(content) > MAX_ICON_BYTES:
        reader.error("icon", f"must be at most {MAX_ICON_BYTES} bytes, got {len(content)}")
    text = content.decode("utf-8", errors="replace")
    if "<svg" not in text:
        reader.error("icon", "is not an SVG document")
    if _EXTERNAL_REF_RE.search(text):
        reader.error("icon", "must not reference external resources (http, //, @import)")


def _check_entrypoint(reader: _Reader, entrypoint: str, connector_id: str) -> None:
    if not _ENTRYPOINT_RE.match(entrypoint):
        reader.error("entrypoint", f"{entrypoint!r} must look like 'package.module:ClassName'")
        return
    if connector_id:
        expected = package_name(connector_id)
        top_level = entrypoint.split(":", 1)[0].split(".", 1)[0]
        if top_level != expected:
            reader.error("entrypoint", f"must be inside the connector's package {expected!r}")


def _is_markdown_path(value: str) -> bool:
    return "\n" not in value and value.strip().endswith(".md")


def _domain_matches(pattern: str, host: str) -> bool:
    if pattern.startswith("*."):
        return host.endswith(pattern[1:])
    return host == pattern


def _toml_type(value: object) -> str:
    names = {
        str: "a string",
        int: "an integer",
        float: "a float",
        bool: "a boolean",
        list: "a list",
        dict: "a table",
    }
    return names.get(type(value), type(value).__name__)
