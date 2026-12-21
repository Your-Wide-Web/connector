from pathlib import Path

import pytest

from sediment_connector import (
    ManifestError,
    NetworkExit,
    Severity,
    SourceKind,
    StorageClass,
    check_manifest,
    load_manifest,
    package_name,
)

ICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><rect width="1" height="1"/></svg>'
)

VALID = """\
id = "example"
name = "Example"
kind = "application"
version = "0.1.0"
summary = "Save videos from Example."
description = "README.md"
authors = ["Jane Doe"]
license = "MIT"
homepage = "https://example.org"
repository = "https://github.com/example/connector"
icon = "icon.svg"
entrypoint = "sediment_connector_example:ExampleConnector"
categories = ["video"]
tags = ["video", "creative-commons"]
languages = ["mul"]
min_sediment_version = "0.1.0"
storage_classes = ["text", "media", "raw-seekable"]

[network]
domains = ["example.org", "*.cdn.example.org"]

[application]
network_exits = ["local", "vpn", "proxy"]
"""


def write(tmp_path: Path, text: str, folder: str = "example") -> Path:
    directory = tmp_path / folder
    directory.mkdir(exist_ok=True)
    (directory / "icon.svg").write_text(ICON)
    (directory / "README.md").write_text("# Example\n")
    path = directory / "manifest.toml"
    path.write_text(text)
    return path


def messages(path: Path) -> dict[str, str]:
    _, issues = check_manifest(path)
    return {issue.field: issue.message for issue in issues if issue.severity is Severity.ERROR}


def test_loads_a_valid_manifest(tmp_path: Path) -> None:
    manifest = load_manifest(write(tmp_path, VALID))

    assert manifest.id == "example"
    assert manifest.kind is SourceKind.APPLICATION
    assert manifest.storage_classes == (
        StorageClass.TEXT,
        StorageClass.MEDIA,
        StorageClass.RAW_SEEKABLE,
    )
    assert manifest.network_domains == ("example.org", "*.cdn.example.org")
    assert manifest.application is not None
    assert manifest.application.network_exits == tuple(NetworkExit)
    assert manifest.wiki is None and manifest.website is None
    assert manifest.package == "sediment_connector_example"
    assert manifest.folder == tmp_path / "example"


def test_reports_missing_required_fields_all_at_once(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, 'id = "example"\n'))

    for field in ("name", "kind", "version", "summary", "license", "icon", "network"):
        assert field in errors
    assert errors["name"] == "missing required field"


def test_issue_names_file_field_and_problem(tmp_path: Path) -> None:
    path = write(tmp_path, VALID.replace('\nversion = "0.1.0"', '\nversion = "1.0"'))

    with pytest.raises(ManifestError) as raised:
        load_manifest(path)

    assert str(raised.value) == (
        f"{path}: version: error: '1.0' is not a semantic version like '1.2.3'"
    )


def test_rejects_invalid_toml(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, "id = \n"))

    assert errors[""].startswith("invalid TOML")


def test_rejects_unknown_fields_to_catch_typos(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, "sumary = 'x'\n" + VALID))

    assert "sumary" in errors


def test_id_must_equal_folder_name(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, VALID, folder="other"))

    assert "must equal the connector folder name 'other'" in errors["id"]


@pytest.mark.parametrize("bad_id", ["Example", "ex_ample", "-example", "1example", "ex--ample"])
def test_id_must_be_a_slug(tmp_path: Path, bad_id: str) -> None:
    errors = messages(write(tmp_path, VALID.replace('id = "example"', f'id = "{bad_id}"'), bad_id))

    assert "lower-case letters and digits" in errors["id"]


def test_rejects_unknown_kind(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, VALID.replace('kind = "application"', 'kind = "forum"')))

    assert errors["kind"] == "'forum' is not one of 'application', 'wiki', 'website'"


def test_license_todo_is_a_warning_not_an_error(tmp_path: Path) -> None:
    path = write(tmp_path, VALID.replace('license = "MIT"', 'license = "TODO"'))

    manifest, issues = check_manifest(path)

    assert manifest is not None
    assert [(issue.field, issue.severity) for issue in issues] == [("license", Severity.WARNING)]


def test_accepts_spdx_expressions(tmp_path: Path) -> None:
    path = write(tmp_path, VALID.replace('"MIT"', '"MIT OR Apache-2.0"'))

    assert load_manifest(path).license == "MIT OR Apache-2.0"


def test_rejects_non_https_homepage(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, VALID.replace("https://example.org", "http://example.org")))

    assert "homepage" in errors


def test_description_path_must_exist(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, VALID.replace('"README.md"', '"MISSING.md"')))

    assert errors["description"] == "file 'MISSING.md' does not exist"


def test_description_path_must_stay_inside_the_folder(tmp_path: Path) -> None:
    (tmp_path / "outside.md").write_text("x")

    errors = messages(write(tmp_path, VALID.replace('"README.md"', '"../outside.md"')))

    assert "inside the connector folder" in errors["description"]


def test_accepts_inline_markdown_description(tmp_path: Path) -> None:
    text = VALID.replace('description = "README.md"', 'description = """\n**Bold** text.\n"""')

    assert load_manifest(write(tmp_path, text)).description == "**Bold** text.\n"


def test_icon_must_not_load_external_resources(tmp_path: Path) -> None:
    path = write(tmp_path, VALID)
    (path.parent / "icon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><image href="https://tracker.example/x.png"/></svg>'
    )

    assert "external resources" in messages(path)["icon"]


def test_icon_must_be_svg(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, VALID.replace('"icon.svg"', '"icon.png"')))

    assert errors["icon"] == "'icon.png' must be an .svg file"


def test_entrypoint_must_be_in_the_connector_package(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, VALID.replace("sediment_connector_example:", "other:")))

    assert (
        errors["entrypoint"]
        == "must be inside the connector's package 'sediment_connector_example'"
    )


def test_rejects_unknown_category_and_storage_class(tmp_path: Path) -> None:
    text = VALID.replace('["video"]', '["videos"]').replace('"raw-seekable"', '"raw"')

    errors = messages(write(tmp_path, text))

    assert errors["categories[0]"].startswith("'videos' is not valid: must be one of")
    assert errors["storage_classes[2]"].startswith("'raw' is not one of")


def test_rejects_duplicates_in_lists(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, VALID.replace('["mul"]', '["en", "en"]')))

    assert errors["languages[1]"] == "duplicate value 'en'"


def test_rejects_malformed_domains(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, VALID.replace('"example.org", ', '"https://example.org", ')))

    assert "network.domains[0]" in errors


def test_application_must_list_its_domains(tmp_path: Path) -> None:
    text = VALID.replace('domains = ["example.org", "*.cdn.example.org"]', "domains = []")

    errors = messages(write(tmp_path, text))

    assert errors["network.domains"] == "must list every domain the connector contacts"


def test_kind_table_is_required_and_others_rejected(tmp_path: Path) -> None:
    text = VALID.replace("[application]", "[wiki]").replace("network_exits", "editions")

    errors = messages(write(tmp_path, text))

    assert errors["application"] == "missing required table [application]"
    assert errors["wiki"] == "table [wiki] is only allowed for kind = 'wiki'"


def test_rejects_unknown_network_exit(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, VALID.replace('"proxy"]', '"tor"]')))

    assert errors["application.network_exits[2]"].startswith("'tor' is not one of")


def wiki_manifest(editions: str) -> str:
    head = VALID.split("[application]")[0].replace('kind = "application"', 'kind = "wiki"')
    return head + f"[wiki]\neditions = {editions}\n"


def test_wiki_editions_can_be_a_static_list(tmp_path: Path) -> None:
    manifest = load_manifest(write(tmp_path, wiki_manifest('["en", "fr", "zh-yue"]')))

    assert manifest.wiki is not None
    assert manifest.wiki.editions == ("en", "fr", "zh-yue")


def test_wiki_editions_can_be_dynamic(tmp_path: Path) -> None:
    manifest = load_manifest(write(tmp_path, wiki_manifest('"dynamic"')))

    assert manifest.wiki is not None
    assert manifest.wiki.editions == "dynamic"


def test_wiki_editions_reject_other_strings(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, wiki_manifest('"all"')))

    assert "'dynamic'" in errors["wiki.editions"]


def website_manifest(url: str, domains: str, scope: str = "to-be-defined") -> str:
    head = VALID.split("[network]")[0].replace('kind = "application"', 'kind = "website"')
    return f'{head}[network]\ndomains = {domains}\n\n[website]\nurl = "{url}"\nscope = "{scope}"\n'


def test_generic_website_may_have_no_fixed_domains(tmp_path: Path) -> None:
    manifest = load_manifest(write(tmp_path, website_manifest("", "[]")))

    assert manifest.website is not None
    assert manifest.website.url == ""
    assert manifest.network_domains == ()


def test_site_specific_website_must_list_its_host(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, website_manifest("https://blog.example.net/", '["a.org"]')))

    assert errors["network.domains"] == "must include the host of website.url ('blog.example.net')"


def test_site_specific_website_host_may_match_a_wildcard(tmp_path: Path) -> None:
    path = write(tmp_path, website_manifest("https://blog.example.net/", '["*.example.net"]'))

    assert load_manifest(path).website is not None


def test_website_scope_only_accepts_the_placeholder(tmp_path: Path) -> None:
    errors = messages(write(tmp_path, website_manifest("", "[]", scope="/blog/*")))

    assert "not defined yet" in errors["website.scope"]


def test_package_name_replaces_dashes() -> None:
    assert package_name("my-wiki") == "sediment_connector_my_wiki"


def test_todo_placeholders_are_warnings(tmp_path: Path) -> None:
    text = VALID.replace('"Jane Doe"', '"TODO: your name"').replace(
        '"Save videos from Example."', '"TODO: one line."'
    )

    manifest, issues = check_manifest(write(tmp_path, text))

    assert manifest is not None
    assert {(issue.field, issue.severity) for issue in issues} == {
        ("summary", Severity.WARNING),
        ("authors[0]", Severity.WARNING),
    }
