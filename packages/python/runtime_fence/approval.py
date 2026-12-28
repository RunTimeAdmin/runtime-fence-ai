"""Ask a person before an action goes ahead.

The fence asks during the check itself, so a yes covers that one call and
there is no saved approval to reuse. Only the value True is a yes. An error,
any other answer, or no answer in time refuses the action.
"""

import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger("runtime_fence")

_terminal = threading.Lock()


@dataclass(frozen=True)
class ApprovalRequest:
    """What a person is asked to approve.

    The agent chose action and target, so escape them (repr() will do)
    before showing them. details is escaped already.
    """
    agent_id: str
    action: str
    target: str
    amount: float
    details: str  # the rest of what the fence was told about this call
    expires_at: float  # time.time() after which a yes no longer counts
    reason: str = ""  # the sequence rules behind the question, if any


Approver = Callable[[ApprovalRequest], bool]


def refusal(
    approver: Optional[Approver], request: ApprovalRequest, timeout: float
) -> Optional[str]:
    """Ask, and return why the action is refused, or None on a yes."""
    if approver is None:
        return "Needs a person's approval, and no approver is set"

    answers = []

    def ask():
        try:
            answers.append(approver(request))
        except Exception:
            logger.exception("The approver failed")

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        return "Nobody approved it in time"
    if not answers:
        return "The approver failed"
    if answers[0] is not True:
        return "A person did not approve it"
    return None


def ask_in_terminal(request: ApprovalRequest) -> bool:
    """Approver that asks in the terminal. Only a typed "yes" approves."""
    # One question at a time, so an answer can't land on another request
    with _terminal:
        if time.time() >= request.expires_at:
            return False
        print(
            f"\nAgent {request.agent_id!r} wants to do this:\n"
            + (f"  Reason:  {request.reason}\n" if request.reason else "") +
            f"  Details: {request.details}\n"
            f"  Amount:  {request.amount}\n"
            f"  Target:  {request.target!r}\n"
            f"  Action:  {request.action!r}"
        )
        answer = input("Allow it this once? Type yes to allow: ")
        if time.time() >= request.expires_at:
            print("Too late. It was already refused.")
            return False
        return answer.strip().lower() == "yes"
