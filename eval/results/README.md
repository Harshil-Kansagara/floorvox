# Evaluation results

Raw output of the evaluation scripts, kept as measured. The main [README](../../README.md#results)
quotes the published runs.

| File | What it is | Status |
|---|---|---|
| `knowledge-20261204-085715-agent-search.json` | Agent Search retrieval, 20 questions | Published |
| `latency-*.json` | Turn-taking latency probes, 2 Dec | Published (Voice turn-taking) |
| `voice-20261206-162858.*` | Harness smoke test, clips 01 and 06, local server | Check only |
| `voice-20261206-165435.*` | First full voice run, 60 turns, Cloud Run | Superseded by the 18:04 run |
| `loops-20261206-171051.*` | First loop run, 10 loops of 3 pieces; scored with a rule that wrongly required a hold below the 5% limit (8/10 when re-scored) | Superseded by the 18:29 run |
| `voice-20261206-180448.*` | Voice run after the batch-letter and prompt fixes, 60 turns | **Published** |
| `loops-20261206-182906.*` | 10 loops of 20 pieces, full chain with hold and release | **Published** |
| `voice-20261206-185010.*` | Clips 01, 04, 05, 09 after the code check for unheard defects | **Published** (verifies the check) |
| `loops-20261206-185443.*` | 2-loop sanity check after the same change | Check only |

Reproduce with `scripts/voice_eval.py` and `scripts/loop_eval.py` (see the main README). The voice
clips in `eval/utterances/` are personal recordings and are not in the repository.
