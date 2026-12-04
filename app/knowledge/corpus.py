import json
from pathlib import Path
import re
from typing import Self

from app.models.knowledge import Passage, PassageKind

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"
SAFETY_MARK = "[SAFETY]"
LOCKOUT_SOP = "SOP-MT-02"

_TITLE = re.compile(r"^#\s+(?P<doc>[A-Z0-9-]+)\s+·\s+(?P<title>.+)$")
_SECTION = re.compile(r"^##\s+(?P<num>\d+)\.\s+(?P<heading>.+)$")

class KnowledgeCorpus:
    def __init__(self, passages: list[Passage]) -> None:
        self._passages = {p.id: p for p in passages}
        self._by_search_id = {p.search_id: p for p in passages}
    
    @classmethod
    def from_folder(cls, folder: Path = KNOWLEDGE_DIR) -> Self:
        passages: list[Passage] = []
        for path in sorted((folder / "sops").glob("*.md")):
            passages.extend(cls._parse_document(path.read_text(encoding="utf-8")))
        fixes = folder / "past_fixes.json"
        if fixes.exists():
            passages.extend(cls._past_fix(f) for f in json.loads(fixes.read_text(encoding="utf-8")))
        return cls(passages)

    @property
    def passages(self) -> list[Passage]:
        return list(self._passages.values())
    
    def get(self, passage_id: str) -> Passage | None:
        return self._passages.get(passage_id) or self._by_search_id.get(passage_id)

    def safety_steps(self, doc_ids: set[str]) -> list[Passage]:
        """The [SAFETY] sections of these documents, plus lockout if any of them calls for it."""
        if any(LOCKOUT_SOP in p.text for p in self._passages.values() if p.doc_id in doc_ids):
            doc_ids = doc_ids | {LOCKOUT_SOP}
        return [p for p in self._passages.values() if p.safety and p.doc_id in doc_ids]
    
    # Parsing
    
    @staticmethod
    def _parse_document(markdown: str) -> list[Passage]:
        lines = markdown.splitlines()
        head = _TITLE.match(lines[0].strip()) if lines else None
        if head is None:
            raise ValueError(f"First line must be '# ID · Title', got: {lines[:1]}")
        doc_id, title = head["doc"], head["title"].strip()
        machine = "CNC-3" if "CNC-3" in markdown else None
        passages, heading, number, body = [], None, None, []

        def flush() -> None:
            if heading is None:
                return
            safe = heading.endswith(SAFETY_MARK)
            passages.append(
                Passage(
                    id=f"{doc_id} §{number}",
                    doc_id=doc_id,
                    title=title,
                    heading=heading.removesuffix(SAFETY_MARK).strip(),
                    text="\n".join(body).strip(),
                    kind=PassageKind.SOP,
                    safety=safe,
                    machine=machine,
                )
            )

        for line in lines[1:]:
            section = _SECTION.match(line.strip())
            if section:
                flush()
                heading, number, body = section["heading"].strip(), section["num"], []
            elif heading is not None:
                body.append(line)
        flush()
        return passages
    
    @staticmethod
    def _past_fix(record: dict) -> Passage:
        tried = "; ".join(record.get("tried") or []) or "nothing before this fix"
        text = (
            f"On {record['date']}, {record['machine']} ({record['item']}) had "
            f"{record['defect']}. Tried first: {tried}. Cause found: {record['cause']}. "
            f"Fix: {record['fix']}. Result: {record['result']}."
        )
        return Passage(
            id=record["id"],
            doc_id=record["id"],
            title=f"Past fix {record['id']}",
            heading=f"{record['defect']} on {record['machine']}: {record['cause']}",
            text=text,
            kind=PassageKind.PAST_FIX,
            machine=record["machine"],
        )