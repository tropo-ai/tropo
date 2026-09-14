---
uid: '<<MINT:uid>>'
type: release-plan
title: "<<MINT:title>>"
description: "<!-- REQUIRED: what this release delivers, at most 120 characters -->"
status: design
state: active
owner: <<MINT:author>>
author: <<MINT:author>>
release_version: "<!-- REQUIRED: the planned release as major.minor.patch -->"
release_claims:
  - "<!-- REQUIRED: choose this release's claims — patch | first-minute | machinery. first-minute and machinery compose; patch is the baseline and never composes. This is your judgement about what the release claims, never a diff-size or file-count inference. -->"
rehearsal_return_mode: "<!-- REQUIRED: choose fresh-context or calendar, or delete this key entirely to take the fresh-context default. calendar when this release claims date-sensitive return behaviour; the first-run rule may upgrade the effective mode to calendar regardless. -->"
member_of:
  - "2d5f9b04" # Replace with the release's actual owning project when known.
created: '<<MINT:date>>'
created_by: <<MINT:author>>
created_by_activation_uid: <<MINT:activation_uid>>
modified: '<<MINT:date>>'
modified_by: <<MINT:author>>
schema_version: 2
capsule_version: '<<MINT:capsule_version>>'
governed_by: 8dd772a0
---

# <<MINT:title>>

## Thesis
<!-- REQUIRED: State what this release delivers and why it matters. -->

## Foundation
<!-- REQUIRED: Link the architectural context and completed build specifications this release draws on. -->

## Streams
<!-- REQUIRED: Describe the work groups, their owners and scope in prose. -->

## Sub-Systems
<!-- REQUIRED: Explain which subsystems change, or state that none change. -->

## Blocking Decisions
<!-- REQUIRED: Name unresolved decisions and why they matter, or state that none remain. -->

## Ship Gates
<!-- REQUIRED: State the Definition of Done and the verification and delivery evidence needed to ship. -->
<!-- The release lock renders your declared claims and the instruments they select into a managed block at the top of this section. Write your own gates around it; do not hand-edit inside the block, which is re-rendered on every lock. -->

## Out of Scope
<!-- REQUIRED: Name the work deliberately excluded from this release. -->
