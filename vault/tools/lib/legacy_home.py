"""The retained-copy home of a legacy sidecar: one name, declared once (importer v2, dev-spec f0150d693472, AC14).

When the batch importer replaces an identity a source already carries (`legacy: replace`), it copies the old
sidecar's bytes, unchanged, to `<folder>/<LEGACY_SIDECARS>/<the sidecar's path under the folder>` and never deletes
the copy. That copy is history, not a live sidecar: Argus A212's ruling on the home (Talos T110 evt 120) is that its
directory name is one constant, declared here and imported by every reader, and spelled nowhere else.

A leaf: it imports nothing, so the walker, the validator or any other reader can import it without a cycle.
Python 3.9 floor.
"""

#: The directory, beside a folder's `.tropo-studio/`, that holds the retained copies of replaced legacy sidecars.
LEGACY_SIDECARS = ".legacy-sidecars"


def _below(path, root):
    """The components of `path` between `root` and `path`, the path itself included and the root's own name left out; () when `path` is not
    under `root`. A path spelled through a symlink on one side is compared again with both resolved, so a root and a path that name the same
    place agree however they were spelled."""
    for candidate, base in ((path, root), (path.resolve(), root.resolve())):
        try:
            return candidate.relative_to(base).parts
        except ValueError:
            continue
    return ()


def in_retained_home(path, root) -> bool:
    """True when some component BETWEEN `root` and `path`, the path itself included, is LEGACY_SIDECARS (importer v2 AC14, as amended; A213 2731).

    `root` is the Studio root, or a mounted folder's root where the path is in a mount: it plays the part the Studio root plays. Components ABOVE
    it never count, so a Studio housed under a directory that carries the name is live; the root's own name never counts; and a path that is not
    under the root has no basis for being called a retained home of it (False). `path` and `root` are pathlib paths, and `root` is required: a
    caller that does not name its root has not decided its question.

    The one predicate every reader and every entry asks (the validator's sweeps, the folder tool's enumerations, the boot scan, the walker's
    roots, the readers of a mounted tree): none re-implements it. This function imports nothing, so the module stays a leaf."""
    parts = _below(path, root)
    return LEGACY_SIDECARS in parts


def refusal(path, root):
    """The one sentence an ENTRY gives when it is handed a path at or inside a retained home, or None when the path is live.

    Entries (a scan root, an ingest root, a source for create-sidecar, a folder to mount) ask this and say what it returns, so the refusal reads
    the same wherever it is met and names the path it refused."""
    if not in_retained_home(path, root):
        return None
    return (f"{path} is at or inside a retained home ({LEGACY_SIDECARS}/): retained copies are history, never live source, "
            "so nothing there was read, listed or written")
