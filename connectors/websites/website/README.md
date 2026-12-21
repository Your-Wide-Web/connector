# Website

Keep a full or partial, auto-updating copy of any website. This is the
generic **website** connector: the user adds a site by entering its address
and a scope, and each site becomes a separate source with its own `.sediment`
file.

## Status

**Crawling is not implemented yet.** The maintainer will specify the scope
format and crawling behavior later. What exists today:

- The manifest: `website.url` is empty (the user provides it) and
  `website.scope` holds the placeholder `to-be-defined`.
- Configuration validation, in the SDK (`sediment_connector.WebsiteConfig`):
  `http`/`https` URL with a host, no credentials, no fragment; scope must be
  the placeholder.
- `is_same_site(site, url)`: whether a URL is on the configured host.
- `GenericWebsiteConnector.refresh` raises `NotImplementedError`.

## Privacy

`network.domains` is empty because this connector contacts only the site the
user adds; Sediment shows that host when the site is added. Credentials in the
URL are refused, since they would be personal data.
