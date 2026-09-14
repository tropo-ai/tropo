# Work graph vocabulary fixture v1

[Legacy C0 bytes](legacy-c0.json) are frozen from the existing C0 codec test's
file record, before the vocabulary extension. Identities in this fixture family
reuse that existing test record's UID, parent, owner and audience identifiers;
none is minted as a new governed source.

[Scalar Markdown](scalar-markdown.txt) and [structured alias Markdown](structured-markdown.txt)
are equivalent source facts with different authored encodings. The `.txt` fixture
extension prevents enrollment as governed Markdown. Tests parse the actual bytes
using the shared production Markdown parser. Bodies are not relationship input.

This proves only source vocabulary/codec/planning parity. Indexing, source-scope
completeness, runtime gestures, ranking and the complete five-question lifecycle
remain separately unimplemented and unverified by this fixture family.
