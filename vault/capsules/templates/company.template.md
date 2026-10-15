---
uid: '<<MINT:uid>>'
type: company
title: "<<MINT:title>>"
name: "<<MINT:title>>"           # the canonical name as the company writes it; change it only to correct it
status: proposed                 # birth value. proposed | active | archived
state: active
principal: null                  # null at birth; from status active on, the uid of the person record that answers for this company in this Studio, never this record's own uid
aliases: []                      # other forms of the name: a short form, a former name, "Inc." and "Ltd." variants
not_to_be_confused_with: []      # names of different companies that could be mistaken for this one
identifiers: {}                  # any identifier: email_domain (a bare domain) needs no source; every other key needs identifier_sources
identifier_sources: {}           # {key: {issuer, source, as_of}} for each identifier except email_domain
roles: []                        # {role, level, source, as_of}; role is self | investor | customer | prospect | partner | vendor | competitor | other
facts: []                        # {text, level, source, as_of, note}; level is confirmed | sourced | unverified
relationship_owners: []          # {rank, owner, level, declared_by, declared_on, source}; rank is ultimate | second
member_of:
  - "2d5f9b04" # <!-- OPTIONAL: replace with the owning project; the Studio inbox is the fallback -->
extraction_scope: argo-private   # records about companies are private by default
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
<!-- REQUIRED: one or two sentences: what this company is and why it matters to this Studio's work -->

## Sources
<!-- REQUIRED: a link to each record the facts above come from; every fact carries a source uid -->
