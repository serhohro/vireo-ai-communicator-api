"""Unit tests for the v3.1 protocol state machine."""

import pytest

from core.errors import IllegalTransitionError, VireoError
from core.protocol.state import (
    TERMINAL_STATES,
    ProtocolState as S,
    VireoStateMachine,
    state_for_intent,
)
from core.types import Intent

HAPPY_PATH = [S.PROPOSE, S.NEGOTIATE, S.COMMIT, S.EXECUTE, S.VERIFY, S.DONE]


def _advance(sm, *states):
    for s in states:
        sm.transition(s)
    return sm


class TestTransitions:
    def test_initial_state(self):
        sm = VireoStateMachine()
        assert sm.state == S.DISCOVER
        assert sm.history == [S.DISCOVER]
        assert not sm.is_terminal

    @pytest.mark.parametrize("n", range(1, len(HAPPY_PATH) + 1))
    def test_happy_path_prefixes(self, n):
        sm = _advance(VireoStateMachine(), *HAPPY_PATH[:n])
        assert sm.state == HAPPY_PATH[n - 1]

    def test_full_flow_is_terminal(self):
        sm = _advance(VireoStateMachine(), *HAPPY_PATH)
        assert sm.is_terminal
        assert sm.history == [S.DISCOVER, *HAPPY_PATH]

    def test_discover_self_loop(self):
        sm = _advance(VireoStateMachine(), S.DISCOVER, S.DISCOVER)
        assert sm.state == S.DISCOVER

    def test_counter_proposal_loop(self):
        sm = _advance(VireoStateMachine(), S.PROPOSE, S.NEGOTIATE, S.PROPOSE, S.NEGOTIATE)
        assert sm.state == S.NEGOTIATE

    @pytest.mark.parametrize("path,terminal", [
        ([S.PROPOSE, S.REJECTED], S.REJECTED),
        ([S.PROPOSE, S.TIMEOUT], S.TIMEOUT),
        ([S.PROPOSE, S.NEGOTIATE, S.REJECTED], S.REJECTED),
        ([S.PROPOSE, S.NEGOTIATE, S.TIMEOUT], S.TIMEOUT),
        ([S.PROPOSE, S.NEGOTIATE, S.COMMIT, S.CANCELLED], S.CANCELLED),
        ([S.PROPOSE, S.NEGOTIATE, S.COMMIT, S.EXECUTE, S.FAILED], S.FAILED),
    ])
    def test_failure_exits_are_terminal(self, path, terminal):
        sm = _advance(VireoStateMachine(), *path)
        assert sm.state == terminal and sm.is_terminal
        with pytest.raises(IllegalTransitionError):
            sm.transition(S.PROPOSE)

    @pytest.mark.parametrize("resume", [S.NEGOTIATE, S.DONE])
    def test_escalation_resumes(self, resume):
        sm = _advance(VireoStateMachine(), *HAPPY_PATH[:-1], S.ESCALATED)
        assert sm.state == S.ESCALATED and not sm.is_terminal
        sm.transition(resume)
        assert sm.state == resume

    def test_verify_can_renegotiate(self):
        sm = _advance(VireoStateMachine(), *HAPPY_PATH[:-1], S.NEGOTIATE)
        assert sm.state == S.NEGOTIATE


class TestIllegal:
    @pytest.mark.parametrize("path,bad", [
        ([], S.DONE),
        ([], S.COMMIT),
        ([S.PROPOSE], S.COMMIT),        # v3.1 requires NEGOTIATE before COMMIT
        ([S.PROPOSE], S.VERIFY),
        ([S.PROPOSE, S.NEGOTIATE, S.COMMIT], S.TIMEOUT),
        ([S.PROPOSE, S.NEGOTIATE, S.COMMIT, S.EXECUTE], S.DONE),
    ])
    def test_illegal(self, path, bad):
        sm = _advance(VireoStateMachine(), *path)
        before = sm.history
        with pytest.raises(IllegalTransitionError) as exc:
            sm.transition(bad)
        assert exc.value.attempted == bad
        assert sm.history == before            # failed transition leaves no trace

    def test_error_is_vireo_error(self):
        assert issubclass(IllegalTransitionError, VireoError)

    def test_wrong_type(self):
        with pytest.raises(TypeError):
            VireoStateMachine().transition("PROPOSE")

    def test_can_transition(self):
        sm = VireoStateMachine()
        assert sm.can_transition(S.PROPOSE)
        assert not sm.can_transition(S.DONE)


class TestIntrospection:
    def test_reset(self):
        sm = _advance(VireoStateMachine(), S.PROPOSE, S.REJECTED)
        sm.reset()
        assert sm.state == S.DISCOVER and sm.history == [S.DISCOVER]

    def test_to_dict(self):
        sm = _advance(VireoStateMachine(), S.PROPOSE)
        assert sm.to_dict() == {
            "state": "PROPOSE",
            "is_terminal": False,
            "history": ["DISCOVER", "PROPOSE"],
        }

    def test_independent_machines(self):
        a = _advance(VireoStateMachine(), S.PROPOSE, S.NEGOTIATE, S.COMMIT)
        b = _advance(VireoStateMachine(), S.PROPOSE, S.REJECTED)
        assert a.state == S.COMMIT and b.state == S.REJECTED

    def test_terminal_set(self):
        assert TERMINAL_STATES == {S.DONE, S.REJECTED, S.CANCELLED, S.FAILED, S.TIMEOUT}


class TestIntentMapping:
    def test_every_intent_maps_to_a_state(self):
        for intent in Intent:
            assert isinstance(state_for_intent(intent), S)

    def test_reject_maps_to_rejected(self):
        assert state_for_intent(Intent.REJECT) == S.REJECTED
        assert state_for_intent("REJECT") == S.REJECTED

    def test_unknown_intent(self):
        with pytest.raises(ValueError):
            state_for_intent("PING")
