# Local export fixture v1

Synthetic, sanitized standalone export documents; copy outside the test Studio before use.
[HTML page](page.html) models a Confluence page export; [text note](note.txt) models a
normalized text export; [Office document](reference.docx) models a SharePoint-downloaded
DOCX. No vendor-native manifest parser or real upstream connection is claimed.

Body-only needles and expected evidence: amber → manual review; cobalt → continuity desk;
violet → two reviewers. Filenames carry none of the answer needles. The HTML script
needle Secretdecoy must never match. Original HTTPS locators in tests are supplied
mapping metadata and must never be fetched.

Supported normalization is documented in [the adapter](../../../../lib/orient_reach.py).
DOCX/PPTX/XLSX reuse the existing OOXML run extractor; XLSX inline-only sheets are
explicitly unsupported. Source revision hashes cover original bytes; span offsets and
body hashes cover the named extracted-text domain. This fixture proves local reference
reach only; live hosted ACL freshness, founder Office acceptance and AC12 remain open.


## Explicit packet selection

The current packet CLI accepts `--reach-source reference-export --reach-corpus operations`
with `--task` or `--question`. Neither source nor corpus grants access. There is no request
option for an export root, configuration path or permission. No selection means no installed
config or export read, even if configuration exists.

The Studio administrator installs the following JSON at
`.tropo-studio/orient-reach.json` (not shipped enabled by default):

```json
{
  "version": 1,
  "protected_roots": ["/absolute/canonical-import-home"],
  "sources": [{
    "source_id": "reference-export",
    "export_root": "/absolute/approved-sanitized-export",
    "documents": [{
      "path": "page.html",
      "corpus_id": "operations",
      "document_id": "page-17",
      "original_locator": "https://example.invalid/export/page-17"
    }],
    "permissions": [{
      "principal": "installed-principal-uid",
      "corpus_id": "operations",
      "context": "approved-static-export:v1",
      "allowed_paths": ["page.html"]
    }],
    "limits": {"max_bytes": 4194304, "max_results": 8, "timeout_seconds": 10}
  }]
}
```

`protected_roots` is required and can add exclusions; it cannot remove installed boundaries.
The caller reads adopted canonical import homes through `tropo-folder.mounts()` and the adapter
always excludes the Studio Vault. Adopted roots are rechecked on both permission checks;
a changed or unreadable mount boundary withholds delivery. Roots and documents remain approved installation data.
The configuration is limited to 1 MiB, 32 sources and 256 documents per source. The adapter's
existing byte/result/time limits still apply. Duplicate source/grant keys and undeclared
permission paths refuse. Installed bytes are checked on each permission resolution, including
immediately before delivery, so changed grants cannot release already-extracted text.

The shared packet adds `evidence.external` (selection, status, bounded adapter results and
candidate count) and `evidence.external_blocks` (the selected source/corpus's unranked hits,
with stable `chunk_id`, external source identity, revision, locator, exact text/span/context
and permission label). They are separate from governed ranked blocks and never minted as
Vault UIDs or enrolled in the graph. The Librarian feed labels them as external evidence.
Request/retrieval timestamps stay in the result and bounded observations; the packet's
content snapshot excludes those volatile fields. Hosted sources remain unconfigured.
