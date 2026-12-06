"""A defect is drafted only if the supervisor said it, in whichever script it was transcribed."""

import asyncio

from app.policy.consent import ConsentTracker
from app.policy.heard import defect_was_said, known_defect


def test_known_defects_are_recognised_in_any_script() -> None:
    assert defect_was_said("chatter marks", "CNC-3 पे चैटर मार्क्स आ रहे हैं") is True
    assert defect_was_said("taper", "B-217 ના 20 પીસ ટેપર ને લીધે") is True
    assert defect_was_said("ovality", "आठ पीस ओवलिटी की प्रॉब्लम") is True
    assert defect_was_said("burr", "12 piece burr ki wajah se") is True
    assert defect_was_said("chatter marks", "CNC-3 ma vees piece ne lidhe reject thaya") is False
    assert defect_was_said("oval", "B217 25 पीस क्वालिटी रिजेक्ट") is False
    assert known_defect("crack") is None and defect_was_said("crack", "anything") is None


async def test_the_toolkit_waits_briefly_for_a_late_transcript() -> None:
    from app.tools.plant_toolkit import PlantToolkit

    consent = ConsentTracker()
    tools = PlantToolkit(None, None, consent, heard_wait_s=1.0)

    async def transcript_arrives() -> None:
        await asyncio.sleep(0.3)
        consent.heard("s1", "CNC-3 pe 40 piece chatter marks")

    task = asyncio.create_task(transcript_arrives())
    assert await tools._defect_heard("s1", "chatter marks") is True
    await task
    consent.heard("s2", "CNC-3 pe 20 piece reject")
    assert await tools._defect_heard("s2", "chatter marks") is False
    assert await tools._defect_heard("s3", "chatter marks") is True  # nothing heard: no refusal
