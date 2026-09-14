#!/usr/bin/env python3
"""The documented 500-char event body cap is measured at the emit door (f015474ddf77).

`vault/capsules/tropo-events.capsule.md` (72ef5ffe) has carried this cap twice
since v1.1 -- line 183 for tropo.message.sent, line 494 for
tropo.broadcast.crew, both as "<=500 chars inline; else use body_file" -- and
nothing ever measured it. Po found four events over the cap accepted silently
on the v1.96.0-c6 box (516, 525, 543, 530 chars; observation log
58ff24142d13, finding 12): the cap held only where a caller chose to honour it.

The row asks for a warning, not a refusal, so the interesting failures are the
quiet ones -- a false positive on replies, or the check going missing. Both are
covered here, the second by an explicit removal control.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
# An exec-loaded tool resolves its own `from lib import ...` against sys.path,
# not against its file location (studio memory f0158f934b60).
sys.path.insert(0, str(TOOLS))

_spec = importlib.util.spec_from_file_location(
    "tropo_emit_event", TOOLS / "tropo-emit-event.py"
)
emitter = importlib.util.module_from_spec(_spec)
sys.modules["tropo_emit_event"] = emitter
_spec.loader.exec_module(emitter)


class EventBodyCapWarning(unittest.TestCase):
    """Exercises body_cap_warning() -- never emit(), which writes the real bus."""

    def test_over_cap_warns_on_message_sent(self) -> None:
        msg = emitter.body_cap_warning(
            "tropo.message.sent", {"body": "x" * 501}
        )
        self.assertIsNotNone(msg)
        self.assertIn("501", msg)
        self.assertIn("500-character", msg)
        self.assertIn("data.body_file", msg)

    def test_over_cap_warns_on_broadcast_crew(self) -> None:
        """The second capped type. The record's manual check only covers one."""
        msg = emitter.body_cap_warning(
            "tropo.broadcast.crew", {"body": "y" * 900}
        )
        self.assertIsNotNone(msg)
        self.assertIn("900", msg)

    def test_exactly_at_the_cap_is_silent(self) -> None:
        """Off-by-one guard: the capsule says <=500 inline, so 500 is legal."""
        self.assertIsNone(
            emitter.body_cap_warning("tropo.message.sent", {"body": "x" * 500})
        )

    def test_replies_are_never_warned(self) -> None:
        """The false-positive that a blanket data.body check would cause.

        tropo.message.replied carries a body (capsule line 204) and the capsule
        declares NO cap for it. Terminal replies are the longest bodies on the
        bus, so a blanket check would warn on the healthiest traffic there is.
        """
        self.assertIsNone(
            emitter.body_cap_warning(
                "tropo.message.replied", {"body": "z" * 5000}
            )
        )

    def test_unrelated_types_are_untouched(self) -> None:
        for event_type in ("tropo.work.updated", "tropo.distill.usage.recorded"):
            with self.subTest(event_type=event_type):
                self.assertIsNone(
                    emitter.body_cap_warning(event_type, {"body": "q" * 4000})
                )

    def test_shapes_that_are_not_a_string_body_do_not_crash(self) -> None:
        """emit() accepts arbitrary --data JSON; this must never be the raiser."""
        for data in (None, {}, [], "a string", {"body": None},
                     {"body": 12345}, {"body": ["x" * 600]},
                     {"body_file": "somewhere.md"}):
            with self.subTest(data=data):
                self.assertIsNone(
                    emitter.body_cap_warning("tropo.message.sent", data)
                )

    def test_capped_types_match_what_the_capsule_documents(self) -> None:
        self.assertEqual(
            emitter.BODY_CAPPED_TYPES,
            {"tropo.message.sent", "tropo.broadcast.crew"},
        )
        self.assertEqual(emitter.BODY_CAP_CHARS, 500)

    def test_control_without_the_type_scope_replies_would_warn(self) -> None:
        """Removal control: prove the scoping is what keeps replies quiet.

        If tropo.message.replied stays silent even with the type scope removed,
        then test_replies_are_never_warned is measuring something other than
        the guard it names.
        """
        original = emitter.BODY_CAPPED_TYPES
        emitter.BODY_CAPPED_TYPES = original | {"tropo.message.replied"}
        try:
            leaked = emitter.body_cap_warning(
                "tropo.message.replied", {"body": "z" * 5000}
            )
        finally:
            emitter.BODY_CAPPED_TYPES = original

        self.assertIsNotNone(
            leaked,
            "control failed: replies stay silent even unscoped, so the scope "
            "is not what the false-positive test is measuring",
        )
        self.assertIsNone(
            emitter.body_cap_warning(
                "tropo.message.replied", {"body": "z" * 5000}
            ),
            "control leaked: BODY_CAPPED_TYPES was not restored",
        )


class TheRuleIsActuallyWiredIntoEmit(unittest.TestCase):
    """A tested helper nobody calls is the defect family this row belongs to.

    The behavioural tests above exercise body_cap_warning() directly, because
    emit() writes to the append-only bus and its SQLite projection -- there is
    no dry-run. That leaves one hole: delete the call site in emit() and every
    test above stays green while the warning silently stops reaching anyone.
    Measured, not theorised -- removing the call site during this build did
    exactly that, and only the record's manual check caught it.

    So assert the call site itself, structurally.
    """

    def test_emit_calls_body_cap_warning(self) -> None:
        import ast

        source = (TOOLS / "tropo-emit-event.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        emit_fn = next(
            (node for node in ast.walk(tree)
             if isinstance(node, ast.FunctionDef) and node.name == "emit"),
            None,
        )
        self.assertIsNotNone(emit_fn, "emit() not found in tropo-emit-event.py")

        called = {
            node.func.id
            for node in ast.walk(emit_fn)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        self.assertIn(
            "body_cap_warning", called,
            "emit() no longer calls body_cap_warning(): the cap is documented "
            "and measured, but nothing on the emit path measures it -- which "
            "is the exact state task f015474ddf77 was filed to end",
        )


if __name__ == "__main__":
    unittest.main()
