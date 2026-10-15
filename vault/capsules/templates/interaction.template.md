---
uid: '<<MINT:uid>>'
type: interaction
title: "<<MINT:title>>"          # the date first, then what happened: "2026-08-14 Ada introduces Bob to Cleo"
status: active                   # birth value. active | archived
state: active
interaction_type: "<!-- REQUIRED: email | meeting | call | conversation | introduction | message | mention -->"
occurrence: occurred             # occurred | scheduled. A meeting that has not happened yet is scheduled
occurred: "<!-- REQUIRED: the date as YYYY-MM-DD, a month as YYYY-MM or a year as YYYY (a partial date stays partial), or null with an occurred_note when no date is known -->"
participants:                    # {party, name, role, group}; party is a person or company uid, or null when there is no record yet
  - party: null
    name: "<!-- REQUIRED: the name as the source gives it -->"
    role: "<!-- REQUIRED: author | recipient | cc | bcc | attended | invited | mentioned | introducer | introduced | introduced_to -->"
source:
  uid: "<!-- REQUIRED: the uid of the record this comes from -->"
  where: "<!-- REQUIRED: the place in it: a heading, a line, a timestamp -->"
  basis: "<!-- REQUIRED: primary (the thing itself) | summary (someone's account of it) -->"
level: unverified                # confirmed | sourced | unverified. Unverified is the default
summary: "<!-- REQUIRED: one or two sentences: what happened -->"
member_of:
  - "2d5f9b04" # <!-- OPTIONAL: replace with the owning project; the Studio inbox is the fallback -->
extraction_scope: argo-private   # records about interactions are private by default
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

## What happened
<!-- REQUIRED: the summary in a few sentences. It matches the summary field and holds no contact detail -->

## Sources
<!-- REQUIRED: a link to the record named in source.uid, and to each participant's record -->
