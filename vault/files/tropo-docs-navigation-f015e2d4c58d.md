---
uid: 'f015e2d4c58d'
type: document
title: "Tropo documentation: navigation"
description: "The order, sections and URL slugs of the Tropo documentation, on tropo-ai.com/docs and in every box."
status: published
published_by: orpheus-o42
published_at: '2026-09-29'
state: active
extraction_scope: ship
owner: orpheus
created: '2026-09-29'
created_by: orpheus-o42
modified: '2026-09-29'
modified_by: orpheus-o42
schema_version: 2
capsule_version: '3.3'
governed_by: 8dd772a0
member_of:
  - "7b2e94c1"
refs:
  - f015da656468
supersedes:
  - c92ae197
docs_home: f015b938ae5e
docs_nav:
  - title: Get started
    segment: start
    pages:
      - {uid: f0152873c86d, slug: what-is-tropo}
      - {uid: f015e4d57fe2, slug: quickstart}
  - title: Guides
    segment: guides
    pages:
      - {uid: f01550987c98, slug: create-an-agent}
      - {uid: f015c99b27b1, slug: session-compacted}
  - title: Examples
    segment: examples
    pages:
      - {uid: f0152c978fd3, slug: the-argo-crew}
  - title: Reference
    segment: reference
    pages:
      - {uid: afccc0b2, slug: glossary}
  - title: Releases
    segment: releases
    pages:
      - {generated: changelog, slug: changelog, title: Changelog}
---

# Tropo documentation: navigation

<!-- nav-block:start -->
**📍 Vault Path:** [tropo-work](b8e5f3a2.md) → [web-pipeline](7b2e94c1.md) → **Tropo documentation: navigation**
<!-- nav-block:end -->

This file decides what the Tropo documentation contains and in what order. The website at
tropo-ai.com/docs builds its sidebar, its page URLs and its pager from the list above, and every
release box carries the same file and the same pages.

Each page is its own file in this folder, named by the uid in the list. A page's web address is
`/docs/<section segment>/<slug>`; for example, the Quickstart is `/docs/start/quickstart`. The
docs home, at `/docs`, is the page named by `docs_home`, and it is not listed in a section.

The Changelog is not written by hand. It is generated from `CHANGELOG.md` each time the site is
built, so it is listed here with `generated:` instead of a uid.

To add a page: write it as a knowledge-base article, then add its uid and slug to a section above.
A page that is not listed here is not published, and a listed page that does not exist stops the
build.
