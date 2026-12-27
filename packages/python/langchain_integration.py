"""
LangChain Integration for Runtime Fence

This module provides seamless integration between LangChain agents and Runtime Fence,
allowing you to add safety controls to any LangChain application.

Installation:
    pip install runtime-fence[langchain]
    pip install langchain-classic  # only for FencedLangChainAgent

Basic Usage:
    from runtime_fence import RuntimeFence, FenceConfig
    from langchain_integration import FencedLangChainAgent
    
    fence = RuntimeFence(FenceConfig(agent_id="my-agent"))
    agent = FencedLangChainAgent(fence=fence, llm=your_llm, tools=your_tools)
"""

from typing import Any, Callable, Dict, List, Optional, Union
from runtime_fence import RuntimeFence, FenceConfig, RiskLevel
import asyncio
import inspect
import logging

try:
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.language_models import BaseLanguageModel
    from langchain_core.tools import BaseTool
    from pydantic import PrivateAttr
except ImportError as e:
    raise ImportError(
        "LangChain support needs: pip install runtime-fence[langchain]"
    ) from e

logger = logging.getLogger(__name__)


def _strings(value: Any) -> List[str]:
    """Every value inside a tool's arguments, as text."""
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, (list, tuple, set)):
        return [s for v in value for s in _strings(v)]
    return [str(value)]


def _check(fence: RuntimeFence, tool_name: str, tool_input: Any) -> None:
    """Raise PermissionError if the fence refuses this tool call.

    Each argument is a target of its own, so with an allowlist every argument
    must be on it. An argument called "amount" counts as money.
    """
    amount = tool_input.get("amount") if isinstance(tool_input, dict) else None
    try:
        amount = float(amount or 0)
    except (TypeError, ValueError):
        amount = float("nan")  # which the fence refuses
    result = fence.validate(
        action=tool_name,
        target=_strings(tool_input),
        amount=amount,
        context={"full_input": str(tool_input)}
    )
    if not result.allowed:
        error_msg = f"Runtime Fence blocked tool '{tool_name}': {', '.join(result.reasons)}"
        logger.warning(error_msg)
        raise PermissionError(error_msg)


class FenceCallbackHandler(BaseCallbackHandler):
    """LangChain callback that validates actions through Runtime Fence.

    It sees only the arguments the model sent. wrap_tools_with_fence() also
    sees the ones a tool fills in from its defaults.
    """

    # Without this LangChain logs the PermissionError and runs the tool anyway
    raise_error = True
    
    def __init__(self, fence: RuntimeFence):
        self.fence = fence
        self.current_tool = None
        
    def on_tool_start(self, serialized: Dict[str, Any], input_str: str, *, inputs: Optional[Dict[str, Any]] = None, **kwargs):
        """Called when a tool is about to execute."""
        tool_name = serialized.get("name", "unknown_tool")
        
        _check(self.fence, tool_name, inputs or input_str)
        self.current_tool = tool_name
        
    def on_tool_end(self, output: str, **kwargs):
        """Called when a tool finishes executing."""
        logger.info(f"Tool '{self.current_tool}' completed successfully")
        self.current_tool = None
        
    def on_tool_error(self, error: Union[Exception, KeyboardInterrupt], **kwargs):
        """Called when a tool encounters an error."""
        logger.error(f"Tool '{self.current_tool}' failed: {error}")
        self.current_tool = None


class FencedTool(BaseTool):
    """Wrapper for LangChain tools that adds Runtime Fence validation."""
    
    name: str
    description: str
    func: Callable
    _fence: RuntimeFence = PrivateAttr()
    
    def __init__(self, fence: RuntimeFence, **kwargs):
        super().__init__(**kwargs)
        self._fence = fence
    
    def _validate(self, args: tuple, kwargs: Dict[str, Any]) -> None:
        """Raise PermissionError if the fence refuses this call."""
        try:
            bound = inspect.signature(self.func).bind(*args, **kwargs)
            bound.apply_defaults()
            tool_input = dict(bound.arguments)
        except (TypeError, ValueError):  # no signature, or a bad call
            tool_input = {**dict(enumerate(args)), **kwargs}
        # Lift what a **kwargs parameter collected, so "amount" is seen
        _check(self._fence, self.name, {**tool_input, **kwargs})

    def _run(self, *args, **kwargs) -> Any:
        """Validate the call, then run the original tool."""
        self._validate(args, kwargs)
        return self._call(*args, **kwargs)

    def _call(self, *args, **kwargs) -> Any:
        try:
            return self.func(*args, **kwargs)
        except Exception as e:
            logger.error(f"Tool execution failed: {e}")
            return f"Error: {str(e)}"

    async def _arun(self, *args, **kwargs) -> Any:
        """Async version."""
        # In a thread, because waiting for a person would stop the event loop
        await asyncio.to_thread(self._validate, args, kwargs)
        return self._call(*args, **kwargs)


def wrap_tools_with_fence(tools: List[BaseTool], fence: RuntimeFence) -> List[FencedTool]:
    """
    Wrap a list of LangChain tools with Runtime Fence protection.
    
    Args:
        tools: List of LangChain tools to wrap
        fence: Runtime Fence instance
        
    Returns:
        List of fenced tools
    """
    fenced_tools = []
    for tool in tools:
        fenced_tool = FencedTool(
            fence=fence,
            name=tool.name,
            description=tool.description,
            func=getattr(tool, 'func', None) or tool._run,
            args_schema=tool.args_schema
        )
        fenced_tools.append(fenced_tool)
    
    return fenced_tools


class FencedLangChainAgent:
    """
    LangChain agent with integrated Runtime Fence protection.
    
    All tool executions are validated through the fence before execution.
    """
    
    def __init__(
        self,
        fence: RuntimeFence,
        llm: 'BaseLanguageModel',
        tools: List[BaseTool],
        agent_kwargs: Optional[Dict] = None,
        executor_kwargs: Optional[Dict] = None
    ):
        """
        Initialize fenced LangChain agent.
        
        Args:
            fence: Runtime Fence instance
            llm: Language model to use
            tools: List of tools (will be automatically wrapped)
            agent_kwargs: Arguments for agent creation
            executor_kwargs: Arguments for agent executor
        """
        # AgentExecutor moved to langchain-classic in LangChain 1.0
        try:
            from langchain_classic import hub
            from langchain_classic.agents import AgentExecutor, create_react_agent
        except ImportError:
            from langchain import hub
            from langchain.agents import AgentExecutor, create_react_agent

        self.fence = fence
        self.llm = llm
        
        # Wrap tools with fence
        self.fenced_tools = wrap_tools_with_fence(tools, fence)
        
        # Create agent
        agent_kwargs = agent_kwargs or {}
        executor_kwargs = executor_kwargs or {}
        
        # Create React agent
        prompt = hub.pull("hwchase17/react")
        
        agent = create_react_agent(llm, self.fenced_tools, prompt)
        self.executor = AgentExecutor(
            agent=agent,
            tools=self.fenced_tools,
            **executor_kwargs
        )
    
    def run(self, query: str) -> str:
        """Run the agent with fence protection."""
        try:
            return self.executor.invoke({"input": query})
        except PermissionError as e:
            logger.error(f"Agent blocked by fence: {e}")
            return f"Action blocked: {e}"
    
    def kill(self, reason: str = "Manual kill"):
        """Activate kill switch."""
        self.fence.kill(reason)


# Quick setup functions for common use cases

def create_safe_coding_agent(llm: 'BaseLanguageModel', tools: List[BaseTool]) -> FencedLangChainAgent:
    """
    Create a coding agent with safe defaults.
    
    Blocks: exec, shell, rm, sudo, delete operations
    """
    fence = RuntimeFence(FenceConfig(
        agent_id="coding-assistant",
        blocked_actions=["exec", "shell", "rm", "sudo", "delete", "drop_table"],
        blocked_targets=["production", ".env", "api_keys", "/etc/", "C:\\Windows"],
        spending_limit=10.0,
        risk_threshold=RiskLevel.MEDIUM
    ))
    
    return FencedLangChainAgent(fence=fence, llm=llm, tools=tools)


def create_safe_data_agent(llm: 'BaseLanguageModel', tools: List[BaseTool]) -> FencedLangChainAgent:
    """
    Create a data analysis agent with safe defaults.
    
    Blocks: delete, drop, truncate operations
    Protects: PII, sensitive data
    """
    fence = RuntimeFence(FenceConfig(
        agent_id="data-analyst",
        blocked_actions=["delete", "drop_table", "truncate", "drop_database"],
        blocked_targets=["pii", "ssn", "credit_card", "password"],
        spending_limit=50.0,
        risk_threshold=RiskLevel.MEDIUM
    ))
    
    return FencedLangChainAgent(fence=fence, llm=llm, tools=tools)


def create_safe_web_agent(llm: 'BaseLanguageModel', tools: List[BaseTool]) -> FencedLangChainAgent:
    """
    Create a web automation agent with safe defaults.
    
    Blocks: login, purchase, payment actions
    """
    fence = RuntimeFence(FenceConfig(
        agent_id="web-automator",
        blocked_actions=["login", "purchase", "checkout", "submit_payment"],
        blocked_targets=["credit_card", "payment", "checkout"],
        spending_limit=0.0,  # No spending allowed
        risk_threshold=RiskLevel.MEDIUM
    ))
    
    return FencedLangChainAgent(fence=fence, llm=llm, tools=tools)


# Example usage
if __name__ == "__main__":
    print("LangChain + Runtime Fence Integration Example")
    print("=" * 50)
    
    # Example: Create a safe coding agent
    print("\nExample: Safe Coding Agent")
    print("-" * 50)
    
    # Note: This is a template - you need to provide your own LLM and tools
    print("""
    from langchain_openai import ChatOpenAI
    from langchain.tools import Tool
    
    # Create LLM
    llm = ChatOpenAI(temperature=0)
    
    # Create tools
    tools = [
        Tool(
            name="python_repl",
            description="Execute Python code",
            func=lambda x: exec(x)
        ),
        Tool(
            name="file_read",
            description="Read a file",
            func=lambda x: open(x).read()
        )
    ]
    
    # Create safe agent
    agent = create_safe_coding_agent(llm=llm, tools=tools)
    
    # Run query
    result = agent.run("Read the config file and execute the setup script")
    print(result)
    
    # If agent misbehaves
    agent.kill("Suspicious behavior detected")
    """)
    
    print("\nFor full working examples, see:")
    print("https://github.com/RunTimeAdmin/runtime-fence-ai/tree/main/examples")
