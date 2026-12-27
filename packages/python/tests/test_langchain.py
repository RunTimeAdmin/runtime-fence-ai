"""A blocked LangChain tool must not run."""

import asyncio

import pytest

pytest.importorskip("langchain_core")
from langchain_core.tools import tool

from langchain_integration import FenceCallbackHandler, wrap_tools_with_fence
from runtime_fence import FenceConfig, RuntimeFence


@pytest.fixture
def setup():
    ran = []

    @tool
    def delete(path: str) -> str:
        """Delete a file."""
        ran.append(path)
        return "deleted"

    @tool
    def copy(src: str, dst: str) -> str:
        """Copy a file."""
        ran.append((src, dst))
        return "copied"

    fence = RuntimeFence(FenceConfig(
        agent_id="bot", blocked_actions=["delete"],
        blocked_targets=["production"], auto_kill_on_critical=False,
    ))
    return fence, delete, copy, ran


def test_callback_stops_the_tool(setup):
    fence, delete, copy, ran = setup
    config = {"callbacks": [FenceCallbackHandler(fence)]}
    with pytest.raises(PermissionError):
        delete.invoke({"path": "x"}, config=config)
    with pytest.raises(PermissionError):
        asyncio.run(delete.ainvoke({"path": "x"}, config=config))
    with pytest.raises(PermissionError):
        copy.invoke({"src": "a" * 200, "dst": "production"}, config=config)
    assert ran == []
    assert copy.invoke({"src": "a", "dst": "b"}, config=config) == "copied"


def test_wrapped_tools_stop_themselves(setup):
    fence, delete, copy, ran = setup
    fenced_delete, fenced_copy = wrap_tools_with_fence([delete, copy], fence)
    with pytest.raises(PermissionError):
        fenced_delete.invoke({"path": "x"})
    with pytest.raises(PermissionError):
        asyncio.run(fenced_delete.ainvoke({"path": "x"}))
    assert ran == []
    assert fenced_copy.invoke({"src": "a", "dst": "b"}) == "copied"


@pytest.fixture(params=["callback", "wrapped"])
def call(request):
    """Run a tool through the fence in each of the two ways."""
    def run(fence, a_tool, args):
        if request.param == "wrapped":
            return wrap_tools_with_fence([a_tool], fence)[0].invoke(args)
        config = {"callbacks": [FenceCallbackHandler(fence)]}
        return a_tool.invoke(args, config=config)
    return run


def make(**cfg):
    return RuntimeFence(FenceConfig(
        agent_id="bot", auto_kill_on_critical=False, **cfg
    ))


@tool
def fetch(paths: list, note: str = "") -> str:
    """Read files."""
    return "ran"


@tool
def purchase(item: str, amount: float) -> str:
    """Buy something."""
    return "ran"


@tool
def read(path: str = "production") -> str:
    """Read a file."""
    return "ran"


def test_each_argument_is_checked(call):
    fence = make(blocked_targets=["C:\\Windows", "re:^/srv/private"])
    for bad in ("C:\\Windows\\win.ini", "/srv/private/x"):
        with pytest.raises(PermissionError):
            call(fence, fetch, {"paths": ["ok", bad]})
    assert call(fence, fetch, {"paths": ["ok"]}) == "ran"


def test_spending_limit_applies(call):
    fence = make(spending_limit=100)
    with pytest.raises(PermissionError):
        call(fence, purchase, {"item": "x", "amount": 500})
    assert call(fence, purchase, {"item": "x", "amount": 60}) == "ran"
    assert fence.total_spent == 60


def test_wrapped_tool_checks_defaults():
    fenced = wrap_tools_with_fence([read], make(blocked_targets=["production"]))[0]
    with pytest.raises(PermissionError):
        fenced.invoke({})


def test_waiting_for_a_person_does_not_stop_the_event_loop():
    async def main():
        answer = asyncio.Event()
        loop = asyncio.get_running_loop()

        def approver(request):
            assert "rm.txt" in request.details
            return asyncio.run_coroutine_threadsafe(answer.wait(), loop).result()

        fence = make(
            ask_actions=["read"], approver=approver, approval_timeout=20
        )
        fenced = wrap_tools_with_fence([read], fence)[0]
        call = asyncio.create_task(fenced.ainvoke({"path": "rm.txt"}))
        await asyncio.sleep(0.2)
        assert not call.done()
        answer.set()
        assert await call == "ran"

    asyncio.run(main())
