"""Compatibility entry for p7/p8, now collected by normal acceptance.

The real tests live in test_project_revision_f015d52162cf.py::RevisionHeldPathCLI,
run through the installed public CLI, and match the locked -k fault selector.
Real held_paths wiring protects the interrupted decisions. This old explicit
entry preserves its prior selector names; neither entry skips cases or mocks a
hold provider.
"""
from tests.test_project_revision_f015d52162cf import RevisionHeldPathCLI


class RevisionSliceB(RevisionHeldPathCLI):
    test_p7_activation_between_version_copy_and_record_then_retry = (
        RevisionHeldPathCLI.test_fault_p7_activation_between_version_copy_and_record_then_public_retry)
    test_p8_activation_between_move_link_and_record_then_retry = (
        RevisionHeldPathCLI.test_fault_p8_activation_between_move_link_and_record_then_public_retry)
    test_fault_p7_activation_between_version_copy_and_record_then_public_retry = None
    test_fault_p8_activation_between_move_link_and_record_then_public_retry = None


del RevisionHeldPathCLI
