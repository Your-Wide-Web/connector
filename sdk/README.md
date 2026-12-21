# sediment-connector (SDK)

The Python package `sediment_connector`, used by every connector in this
repository. Standard library only.

| Module | Contents |
| --- | --- |
| `kinds` | `SourceKind`, `StorageClass`, `NetworkExit` enums. |
| `manifest` | `Manifest` model, `load_manifest`, `check_manifest`, `Issue`. |
| `connector` | The contracts: `ApplicationConnector`, `WikiConnector`, `WebsiteConnector`, plus `Edition` and `WebsiteConfig`. |
| `archive` | The save system: `Archive` protocol, `StagingArchive`, `MemoryArchive`. |
| `entrypoint` | `load_entrypoint`: resolve a manifest's `entrypoint` to its class. |

See [docs/concepts.md](../docs/concepts.md), [docs/manifest.md](../docs/manifest.md)
and [docs/archive.md](../docs/archive.md).
