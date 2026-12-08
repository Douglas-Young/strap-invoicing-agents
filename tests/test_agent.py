"""The real validation agent (create_agent + the lookup tool), driven by a scripted chat model.

This checks the wiring: the tool really reads SQLite, the loop really runs,
the typed report really comes back, and the cap really stops it. No API key.
"""

from __future__ import annotations

from itertools import count

from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from strap import config
from strap.models import ValidationReport
from strap.roles import build_validation_agent, make_lookup_tool, run_validation_agent
from tests.samples import EXTRAS


class ScriptedChat(GenericFakeChatModel):
    """A chat model that replays prepared turns. It accepts tools but ignores them."""

    def bind_tools(self, tools, **kwargs):
        return self


def tool_call(name: str, args: dict, call_id: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}])


def test_the_agent_looks_items_up_in_sqlite_and_returns_a_typed_report(app_db):
    invoice = EXTRAS["extra_misspelled_item.txt"]  # lines: "Wdgt-A", "WidgetB"
    turns = iter(
        [
            tool_call("lookup_inventory", {"item_name": "Wdgt-A"}, "call-1"),
            tool_call("lookup_inventory", {"item_name": "WidgetB"}, "call-2"),
            tool_call(
                "ValidationReport",
                {
                    "resolutions": [
                        {"line_index": 1, "inventory_item": "WidgetA", "reason": "an abbreviation of WidgetA"},
                        {"line_index": 2, "inventory_item": "WidgetB", "reason": "exact name"},
                    ]
                },
                "call-3",
            ),
        ]
    )
    lookups: list[dict] = []
    agent = build_validation_agent(
        ScriptedChat(messages=turns),
        make_lookup_tool(lookups, app_db),
        response_format=ToolStrategy(ValidationReport),
    )

    report = run_validation_agent(agent, invoice, None)

    # The tool ran against the real (temporary) database.
    assert lookups[0]["query"] == "Wdgt-A" and lookups[0]["found"] is False
    assert lookups[0]["similar"][0] == "WidgetA"  # offered as a candidate; the agent decides
    assert lookups[1]["found"] is True and lookups[1]["stock"] == 10
    # The report came back typed.
    assert isinstance(report, ValidationReport)
    assert [r.inventory_item for r in report.resolutions] == ["WidgetA", "WidgetB"]


def test_the_call_cap_stops_an_agent_that_never_finishes(app_db):
    ids = count()
    endless = (tool_call("lookup_inventory", {"item_name": "WidgetA"}, f"call-{next(ids)}") for _ in count())
    lookups: list[dict] = []
    agent = build_validation_agent(
        ScriptedChat(messages=endless),
        make_lookup_tool(lookups, app_db),
        response_format=ToolStrategy(ValidationReport),
    )

    report = run_validation_agent(agent, EXTRAS["extra_misspelled_item.txt"], None)

    assert report is None  # no report: the gate will send it back, then fail closed
    assert len(lookups) == config.AGENT_MODEL_CALL_LIMIT
