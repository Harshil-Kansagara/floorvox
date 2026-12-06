"""The floor agent's instructions must keep the rules that stop false claims of actions."""

from app.agents.floor_agent import PromptLibrary


def test_prompt_lists_capabilities_and_refuses_the_rest() -> None:
    prompt = PromptLibrary().load("floor_agent")
    assert "You cannot delete, create or edit anything else" in prompt
    assert "Yeh FloorVox nahi kar sakta" in prompt
    assert "Never say an action is done unless a tool you called in this turn" in prompt
    assert "Never call `confirm_action` without hearing a clear yes" in prompt


def test_prompt_leaves_the_verdict_to_the_verifier() -> None:
    prompt = PromptLibrary().load("floor_agent")
    assert "Never decide yourself whether a fix worked" in prompt
    for tool in ("propose_fix", "report_trial_result", "propose_release", "incident_status"):
        assert f"`{tool}`" in prompt


def test_prompt_keeps_knowledge_to_cited_documents_and_safety_verbatim() -> None:
    prompt = PromptLibrary().load("floor_agent")
    assert "`lookup_sop`" in prompt and "`suggest_causes`" in prompt
    assert "Never answer from general knowledge" in prompt
    assert "word for word" in prompt and "never translate, shorten, reorder or add a step" in prompt


def test_batch_numbers_are_not_in_the_speech_vocabulary() -> None:
    """A listed batch pulled a spoken "B do saat ek" (B-271) towards B-217 in a live run."""
    import re

    from app.voice.live_config import SHOP_FLOOR_VOCABULARY

    assert not [term for term in SHOP_FLOOR_VOCABULARY if re.fullmatch(r"B-?\d+", term)]


def test_prompt_never_fills_a_missing_value_and_ends_on_the_read_back() -> None:
    prompt = PromptLibrary().load("floor_agent")
    assert "Never fill in a value the supervisor did not say" in prompt
    assert "end your turn with that question" in prompt
