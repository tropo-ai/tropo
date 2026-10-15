---
uid: '<<MINT:uid>>'
name: "<<MINT:title>>"   # this type's own name: its records carry it as type:, and this file is named <prefix>-<name>.capsule.md with your Studio's own prefix
type: capsule-definition
capsule_kind: instance-type   # one of: instance-type | meta | convention — see the capsule-of-capsules §Capsule Kinds
title: "<<MINT:title>> — Capsule Definition"
version: '0.1'
# every record minted at or above this capsule version is checked against your template's required sections; raise it when the template's body changes
template_enforced_from_version: '0.1'
status: draft                  # the principal's lock flips this; mint refuses a draft type
mint_mode: disabled            # to plant-test, declare human and the four mint_ binding fields; a draft stays disabled in the registry until the lock
owner: <<MINT:author>>
author: <<MINT:author>>
created: '<<MINT:date>>'
created_by: <<MINT:author>>
created_by_activation_uid: <<MINT:activation_uid>>
modified: '<<MINT:date>>'
modified_by: <<MINT:author>>
schema_version: 2
capsule_version: '<<MINT:capsule_version>>'
governed_by: 8dd772a0
---

# <<MINT:title>> — Capsule Definition

## Intent
<!-- REQUIRED: what this type is FOR and why it earns being a type rather than a field on an existing one (the earn-the-abstraction bar) -->

## Required Frontmatter
<!-- REQUIRED: LEG schema (1 of 3): the instance schema table, every enum with its full value set; a Studio type's enums are documented here and not enforced in this release -->

## Optional Frontmatter
<!-- OPTIONAL: table of optional fields (delete if none) -->

## State Machine
<!-- REQUIRED for instance-type: states, legal transitions, and the single legal BIRTH value, as prose; a lifecycle machine declaration is not supported for a Studio capsule in this release -->

## Governance Rules
<!-- REQUIRED: numbered, binding -->

## Validation Checks
<!-- REQUIRED: LEG verifier (3 of 3): what the verifier reads for this type, as named checks; the generic instance verifier reads the template leg, and type-specific checks live here -->

## §Template
<!-- REQUIRED for instance-type: LEG template (2 of 3): the mint-stamped instance scaffold per the Template-Leg Contract (b933eafb), frontmatter defaults valid-by-construction plus a body skeleton with consumable placeholders, saved as a companion under vault/capsules/templates and bound by the four mint_ fields. Plant-test before the lock: tropo-mint-id.py --type <type> --author <slug> --output-dir agents/<slug>/.tropo-capsule/workspace/<dir> stamps one instance into scratch, and tropo-check-one passes it with zero edits beyond placeholder consumption -->

## Inheritance
<!-- REQUIRED: extends core.capsule (ee814120); name any pattern_exemplar -->

## Changelog
| Version | Date | Change | Author |
|---------|------|--------|--------|
| 0.1 | <<MINT:date>> | Initial proposal. | <<MINT:author>> |
