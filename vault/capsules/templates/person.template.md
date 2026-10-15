---
uid: '<<MINT:uid>>'
type: person
title: "<<MINT:title>>"
name: "<<MINT:title>>"           # the canonical name as the person writes it; change it only to correct it
status: proposed                 # birth value. proposed | active | archived
state: active
principal: '<<MINT:uid>>'        # a person is their own principal: an atomic entity signs for itself
aliases: []                      # other forms of the name: a nickname, "Last, First", a short form
not_to_be_confused_with: []      # names of different people who could be mistaken for this one
identifiers: {}                  # any identifier, each with its source in identifier_sources; never a personal contact detail
identifier_sources: {}           # per identifiers key: {source, issuer, as_of}
affiliations: []                 # {org, role, level, source, as_of, since, status, represents}
facts: []                        # {text, level, source, as_of, note}; level is confirmed | sourced | unverified
relationship_owners: []          # {rank, owner, level, declared_by, declared_on, source}; rank is ultimate | second
member_of:
  - "2d5f9b04" # <!-- OPTIONAL: replace with the owning project; the Studio inbox is the fallback -->
extraction_scope: argo-private   # records about people are private by default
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

## Who
<!-- REQUIRED: one or two sentences: who this person is and why they matter to this Studio's work -->

## Sources
<!-- REQUIRED: a link to each record the facts above come from; every fact carries a source uid -->
