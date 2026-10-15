#!/usr/bin/env python3
"""---
uid: f0153e6b6391
name: scope
type: tool
title: Scope current work before authoring
description: Retrieve current source-bound context for existing work or a legitimately minted draft.
status: active
owner: argus
domain: Current authoring context through Orient and native typed artifact creation.
trigger_description: Reach for this before substantive authoring to retrieve current source-bound context for existing work, or to mint a task, design-brief or dev-spec and retrieve its context. Delivery does not certify comprehension or use.
spawnable_by: [all-executives]
transport: cli
implementation_kind: python
cli_command: python3 vault/tools/tropo-scope.py
belt_invocation: "python3 vault/tools/tropo-scope.py (--existing <uid> | --new task --title \"<t>\" --author <you>) --as <you>"
script_path: vault/tools/tropo-scope.py
input:
  type: object
  properties:
    existing: {type: string}
    new: {type: string, enum: [task, design-brief, dev-spec]}
    context: {type: string}
    question: {type: string}
    title: {type: string}
    as: {type: string}
    author: {type: string}
    root: {type: string}
  required: [as]
  oneOf:
  - required: [existing]
  - required: [new, author]
output:
  type: object
  properties:
    schema: {const: orient-scope/1}
    scope_status: {enum: [not-executed, delivered, failed]}
    minted: {type: [object, 'null']}
    packet: {type: object}
commissioned: '2026-09-13'
commissioned_by: argus-a179
modified: '2026-09-13'
schema_version: 2
capsule_version: '1.8'
extraction_scope: ship
refs: [f015bde0feb8, f015955fcc03]
belt: true
belt_moment: find and read
---

## 1. Intent
Retrieve current evidence before substantive authoring, through the shared packet.

## 2. Schema
Use --existing UID, or --new TYPE --author LABEL with --context UID or a plain
--question/--title. --as names the actual agent/principal. --json returns the
versioned result with a source-bound packet and any legitimately minted draft.

## 3. Rules
Retrieval stays outside native identifier allocation/source transactions. Failed
scope never rolls back a successful birth or claims an empty successful packet.
Delivery is not comprehension/use; no scope receipt gates birth or lock.

## 4. Process
Call the native minter for requested new work, then retrieve the supplied existing
context/current draft or plain question. Report mint and retrieval failures
separately. No implicit provider call, source migration or registry invention.

## 5. Validation
CurrentBoot and AdoptionCallers in tests/test_orient_adoption.py exercise actual
CLI, generation, current-body, native birth and failure-preservation paths.
"""
import argparse
import contextlib
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import orient_context as oc, orient_usage
from lib.orient_boot_current import _module, principal_for

ROOT = Path(__file__).resolve().parents[2]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--existing', help='existing task/brief/draft UID; its current complete source supplies context')
    source.add_argument('--new', choices=('task', 'design-brief', 'dev-spec'))
    parser.add_argument('--context', help='existing context UID for a new draft')
    parser.add_argument('--question')
    parser.add_argument('--title')
    parser.add_argument('--terms', default='')
    parser.add_argument('--as', dest='agent', required=True)
    parser.add_argument('--author', help='actual native author label required for a new draft')
    parser.add_argument('--activation-uid')
    parser.add_argument('--k', type=int, default=8)
    parser.add_argument('--body-budget', type=int, default=400000)
    parser.add_argument('--ranking-time', help='fixed ISO reference; otherwise bound once at request start')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.new and (not args.author or not (args.context or args.question or args.title)):
        parser.error('--new requires --author and an existing --context or plain --question/--title')
    result = {'schema':'orient-scope/1', 'caller':'tropo-scope', 'minted':None, 'scope_status':'not-executed',
              'observed_reads':False, 'use':None}
    if args.new:
        try:
            with contextlib.redirect_stdout(sys.stderr):
                uid, path = _module('tropo-mint-id').mint_file(args.new, author=args.author,
                    title=args.title, activation_uid=args.activation_uid, studio_root=root)
            result['minted'] = {'uid':uid, 'path':str(path)}
        except Exception as error:
            result.update(error=str(error), mint_status='failed')
            print(json.dumps(result))
            return 1
    try:
        try:
            principal = principal_for(root, args.agent)
        except ValueError:
            # An explicit principal UID remains a supported viewer input.
            from lib.governed_path import is_governed_uid_shape
            if not is_governed_uid_shape(args.agent):
                raise
            principal = args.agent
        from datetime import datetime, timezone
        ranking_time = args.ranking_time if args.ranking_time is not None else datetime.now(timezone.utc).isoformat()
        invocation = orient_usage.record_observation(root, principal=principal, caller='scope',
            event='invoked', task_uid=args.existing or args.context, details={'ranking_reference_time':ranking_time})
        packet = oc.assemble_packet(root, task_uid=args.existing or args.context,
            question=args.question or (args.title if args.new and not args.context else None),
            principal=principal, terms=tuple(t.strip() for t in args.terms.split(',') if t.strip()),
            k=args.k, body_budget=args.body_budget, ranking_time=ranking_time,
            explicit_task_context=bool(args.existing or args.context))
        if (args.existing or args.context) and packet.evidence['anchor']['status'] != 'resolved':
            raise ValueError('requested existing context unavailable; rebuild/repair source and authority')
        obs = json.loads(packet.observations_json)
        obs['request_id'] = invocation['request_id']
        obs['ranking_reference_time_source'] = 'caller-supplied' if args.ranking_time is not None else 'request-start'
        packet = oc.ContextPacket(packet.evidence_json, oc._canonical(obs), packet._chunk_snapshot)
        packet = orient_usage.record_packet_delivery(root, packet, caller='scope', prepared=True)
        result.update(scope_status='delivered', packet=packet.as_dict())
        print(json.dumps(result, indent=1) if args.json else oc.render_packet_feed(packet))
        if result['minted'] and not args.json:
            print('Minted draft: ' + result['minted']['path'])
        sys.stdout.flush()
        orient_usage.record_observation(root, principal=principal, caller='scope', event='packet-delivered',
            request_id=invocation['request_id'], task_uid=args.existing or args.context)
        return 0
    except Exception as error:
        if 'principal' in locals():
            orient_usage.record_observation(root, principal=principal, caller='scope', event='error',
                request_id=locals().get('invocation', {}).get('request_id'),
                task_uid=args.existing or args.context, details={'error_type':type(error).__name__})
        result.update(scope_status='failed', error=str(error),
                      diagnostic='No successful scope is claimed. Any returned minted draft remains intact; retry with --existing after correcting retrieval.')
        print(json.dumps(result, indent=1))
        return 1


if __name__ == '__main__':
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
