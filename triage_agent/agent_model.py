"""The agent wearing the harness's Model interface, so the stock harness can run and score it."""
from __future__ import annotations

from llm_eval.models import ModelResponse

from triage_agent.agent import ModelClient, run_agent
from triage_agent.tools import ToolBox
from triage_agent.trajectory import Trajectory

NO_VERDICT = "no_verdict"  # never a gold category, so a run without a verdict always fails the answer check


class AgentModel:
    def __init__(self, client: ModelClient, toolbox: ToolBox, max_steps: int = 8, tracer=None):
        self.client = client
        self.toolbox = toolbox
        self.max_steps = max_steps
        self.tracer = tracer
        self.name = f"agent:{client.name}"
        self.records: dict[str, Trajectory] = {}

    async def generate(self, prompt: str) -> ModelResponse:
        """`prompt` is the test id; the response text is only the category."""
        trajectory = await run_agent(self.client, self.toolbox, prompt, self.max_steps, self.tracer)
        self.records[prompt] = trajectory
        category = trajectory.verdict["category"] if trajectory.verdict else NO_VERDICT
        return ModelResponse(category, trajectory.input_tokens, trajectory.output_tokens)
