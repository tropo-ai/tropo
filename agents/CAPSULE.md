---
spec_version: 2
tier: capsule
folder_type: registry
owner: concierge
write_access:
  - concierge
  - human-owner
read_access: all
purpose: Agent files — one folder per agent
naming: '[agent-name]/ with identity paths declared by the activation pointer'
lifecycle: permanent
uid: 208457f4
---

# agents/ — Agent Files

Every agent in the Studio has a home here. Each agent gets its own folder.

## Operating Logic

- One folder per agent, named for the agent: `agents/strategist/`
- Follow the agent’s activation pointer to its declared identity and charter files; supported layouts need not use one filename.
- Identity declarations follow the supported [charter schema](../.tropo/schema/charter-schema.md) and the agent’s activation pointer.
- All agent files must have a `uid:` in frontmatter for registry tracking.
- New agents require human owner approval
- Use the operational workspace declared for that agent; do not move an existing workspace to match an assumed layout.
