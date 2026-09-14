# Explicit roadmap context fixture recipe

[ExplicitContext](../../../test_work_graph_gestures.py) builds a throwaway Studio
with the existing RoadmapStudio/FlagFixture, real toolchain, native index genesis,
actual capsules and mint registry. Test identities come from the native minter;
no live source or release journal is copied as evidence. Task and roadmap births
run through the actual groomer CLI and existing freshen_many transaction.

The frozen behavior matrix covers default inbox birth, explicit project/pipeline
home, terminal prerequisite, canonical dependency metadata, actual SQLite edges,
body/comment/author-edge preservation, idempotent retry, protected-source refusal
and row-only retry, invalid/mounted/archived/self targets, dependency and membership
cycles, unreadable/missing closure, and transactional failure after writes for
both existing work and simultaneous task/roadmap birth. The subprocess test also
runs the shipped CLI argument parser and verifies zero new bus events.

The full graph lock/close/freeze, reader/index vocabulary unification, source-scope
completeness and lifecycle acceptance remain separate slices. Existing index
consumers are reused here without modification.
