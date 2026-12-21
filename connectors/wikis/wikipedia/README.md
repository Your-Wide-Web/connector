# Wikipedia

Import Wikipedia from the official Wikimedia dumps. This is the reference
**wiki** connector. Each edition (English, French...) is a separate source
with its own `.sediment` file.

## What is saved

One entry per article of the main namespace, redirects included:

| Key | Content | MIME | Storage class |
| --- | --- | --- | --- |
| page title, e.g. `Albert Einstein` | current wikitext | `text/x-wiki; charset=utf-8` | `text` |

Metadata: `url` (the page on `<edition>.wikipedia.org`), `page_id`,
`revision_id`, `redirect` (target title, or `null`). Timestamp: the time of the
current revision.

## How it works

- `editions.py` lists the editions offered (English, French, German).
- `dumps.py` holds pure functions: `dump_url` builds the URL of a dump on
  `dumps.wikimedia.org`, e.g.
  `https://dumps.wikimedia.org/enwiki/latest/enwiki-latest-pages-articles-multistream.xml.bz2`,
  and `parse_pages` streams pages out of the XML.
- `connector.py` opens the dump over HTTPS, decompresses it with `bz2` and
  parses it with `xml.etree.ElementTree.iterparse` on the fly, so memory use
  stays flat however big the dump is. It commits every 10,000 pages.

Standard library only. Tests use a fake transport serving a small in-memory
dump.

## Adding an edition

1. Append an `Edition` to `EDITIONS` in `src/sediment_connector_wikipedia/editions.py`,
   with the subdomain's language code as `id` (`it` for
   `https://it.wikipedia.org`). Codes with a dash, like `zh-yue`, map to
   database names with an underscore (`zh_yuewiki`), which `database_name`
   handles.
2. Add the same id to `editions` and the language to `languages` in
   `manifest.toml`.
3. Run `just check`: a test fails if the manifest and the code disagree.

## Privacy

Contributor user names and IP addresses are present in the dump; they are
never read. Only article text and public page facts are archived.

## Limitations

- Wikitext is stored as-is; rendering to HTML is Sediment's job (not done yet).
- Images and other media files are not imported.
- Dumps are not checked against Wikimedia's published checksums yet.
- Updating an edition re-imports the whole latest dump; deleted articles are
  not detected yet.
