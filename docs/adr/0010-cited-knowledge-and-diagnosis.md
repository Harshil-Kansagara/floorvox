# ADR 0010: Plant knowledge and diagnosis only from cited documents

- Status: Accepted (4 Dec 2026)

## Context
Supervisors ask how to do something ("how do I check the insert?") and why a defect keeps coming
back. A voice model answering from general knowledge sounds confident and may be wrong, and safety
steps must never be paraphrased. The panel also asked for measured accuracy.

## Decision
1. **Passages are FloorVox's unit of knowledge.** Each SOP section and each past fix in
   `knowledge/` is one passage with a citable ID ("SOP-QA-07 §7", "PF-2026-044"). FloorVox does the
   chunking, so a search result is always exactly one citable passage.
2. **Agent Search when deployed, the same passages in memory otherwise.** The passages are loaded
   into an Agent Search (Vertex AI Search) structured data store and search app
   (`scripts/setup_agent_search.py`, location `global`, where the service runs). Results are
   mapped back to the local passages by ID, so the text FloorVox reads out is always the document's
   own. Without a configured app, a small BM25 index searches the same files.
3. **Search is a normal tool, not ADK's built-in search tool**, so it can sit alongside the other
   function tools in the Live agent and FloorVox controls what comes back.
4. **`lookup_sop`** returns the top three passages; the prompt requires the answer to come only from
   them and to name the source.
5. **`suggest_causes`** gathers SOP sections and the closest past fixes (two reserved slots) for the
   open incident, and asks Gemini Flash for at most two causes as structured output, skipping fixes
   that already failed. Code then drops every citation that was not among the passages given and
   every cause left without one. The model ranks; it never adds a source.
6. **Safety steps are attached by code, never by the model**: the `[SAFETY]` sections of the cited
   SOPs, plus lockout (SOP-MT-02) when they call for it, quoted word for word.
7. **FloorVox learns from its own incidents.** Every incident closed on a verified fix becomes a
   past fix, cited by its incident ID (e.g. "INC-BD521D"): what failed, what worked and the trial
   results. Diagnosis reads them straight from the incident store for the same machine and defect,
   ahead of the plant's earlier history in `past_fixes.json`, and `lookup_sop` adds the best match.
   No index is involved, so a fix closed a minute ago already counts. Only verified fixes are used.
8. **Measured**: `scripts/knowledge_eval.py` runs 20 questions with a known source and reports
   hit@3, hit@1 and search time into `eval/results/`.

## Consequences
- An answer can always be traced to a document section; with no matching section FloorVox says the
  plant has no document for it.
- The demo documents are synthetic and the eval questions were written with them, so the in-memory
  score (100% hit@3) is an upper bound; the Agent Search run is the number to report.
- The console's Plant knowledge panel lists recent answers from the instance that served them; it
  is not a record (decisions are in the action log).
- Adding a document is: add the Markdown file, rerun the setup script.
