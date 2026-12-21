"""The Wikipedia editions this connector offers.

To add one: append an `Edition` below, using the language code of its
subdomain (`https://<id>.wikipedia.org`) as `id`, then add the same id to
`editions` (and the language to `languages`) in manifest.toml. Run
`just check`: a test fails if the two lists disagree.
"""

from typing import Final

from sediment_connector import Edition

EDITIONS: Final = (
    Edition(id="en", name="English Wikipedia", language="en"),
    Edition(id="fr", name="French Wikipedia", language="fr"),
    Edition(id="de", name="German Wikipedia", language="de"),
)
