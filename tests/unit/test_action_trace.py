"""The steps behind each action: ERP writes timed by the desk, tool calls added by the monitor."""

from types import SimpleNamespace

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.erp.memory import InMemoryErpGateway
from app.policy.engine import PolicyEngine
from app.tools.monitor import MAX_PENDING, ToolCallMonitor


def make() -> ActionDesk:
    return ActionDesk(InMemoryErpGateway(), InMemoryActionLedger(), PolicyEngine(), ActionEvents())


def names(action) -> list[str]:
    return [f"{t.kind}:{t.name}" for t in action.trace]


async def test_erp_writes_are_timed_on_the_action() -> None:
    desk = make()
    hold = await desk.propose_hold("s", "CNC-3", "B-217", "reject rate 15%")
    assert names(hold.action) == ["erp:draft Stock Entry"]
    done = await desk.confirm(hold.action.id, "supervisor (voice)", "haan")
    assert names(done) == [
        "erp:draft Stock Entry",
        "erp:submit Stock Entry",
        "erp:Workstation → Problem",
    ]
    assert all(t.ms >= 0 and t.ok for t in done.trace)
    undone = await desk.undo(done.id, "supervisor (voice)")
    assert names(undone)[-2:] == ["erp:cancel Stock Entry", "erp:Workstation → Production"]


async def test_a_refused_draft_delete_is_marked_not_ok() -> None:
    desk = make()
    erp = desk._erp

    async def refuse(ref):
        from app.erp.gateway import ErpError

        raise ErpError("locked")

    erp.discard = refuse
    proposal = await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks")
    discarded = await desk.discard(proposal.action.id, "supervisor (voice)", "nahi")
    assert names(discarded)[-1] == "erp:delete draft Stock Entry"
    assert discarded.trace[-1].ok is False


def tool(name: str):
    return SimpleNamespace(name=name)


def context(session: str, call: str):
    return SimpleNamespace(session=SimpleNamespace(id=session), function_call_id=call)


async def call(monitor: ToolCallMonitor, name: str, session: str, call_id: str, result: dict):
    ctx = context(session, call_id)
    await monitor.before(tool(name), {}, ctx)
    await monitor.after(tool(name), {}, ctx, result)


async def test_lookups_are_attached_to_the_next_action_of_the_same_session() -> None:
    desk = make()
    monitor = ToolCallMonitor(trace_sink=desk.add_trace)
    proposal = await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks")
    await call(monitor, "plant_overview", "s1", "c1", {"machines": []})
    await call(monitor, "lookup_sop", "s2", "c2", {"found": True})  # another session
    await call(
        monitor, "report_rejection", "s1", "c3", {"ok": True, "action_id": proposal.action.id}
    )
    traced = await desk.get(proposal.action.id)
    assert [t.name for t in traced.trace if t.kind == "tool"] == [
        "plant_overview",
        "report_rejection",
    ]
    assert [t.started_at for t in traced.trace] == sorted(t.started_at for t in traced.trace)


async def test_trace_problems_never_break_a_tool_call() -> None:
    async def broken(action_id, steps):
        raise RuntimeError("Firestore unavailable")

    monitor = ToolCallMonitor(trace_sink=broken)
    await call(monitor, "confirm_action", "s1", "c1", {"ok": True, "action_id": "ACT-1"})
    for n in range(MAX_PENDING + 5):
        await call(monitor, "lookup_sop", "s1", f"x{n}", {"found": True})
    assert len(monitor._pending["s1"]) == MAX_PENDING
