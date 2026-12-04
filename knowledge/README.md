# Plant knowledge (demo plant)

Synthetic documents for the FloorVox demo plant: SOPs, a machine card and past fixes. They follow
common machining and lockout practice but were written for this demo. **Not for use on real
machines.**

- `sops/*.md`: one file per document. `# ID · Title`, then numbered `##` sections. A section whose
  heading ends in `[SAFETY]` is read out word for word and never paraphrased.
- `past_fixes.json`: the plant's history from before FloorVox, as it would be typed in at
  onboarding. From then on, every incident FloorVox closes on a verified fix becomes a past fix
  automatically, cited by its incident ID (e.g. `INC-BD521D`); see `app/knowledge/learned.py`.

FloorVox cites a section as `SOP-QA-07 §3` and a past fix by its ID, e.g. `PF-2026-044`.
`scripts/setup_agent_search.py` loads these into Agent Search; tests and local runs search them in
memory.
