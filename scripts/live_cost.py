"""What a FloorVox conversation costs on Gemini Live, from the token counts Gemini reports.

The voice socket forwards Gemini's usage for every turn ({"type": "usage", ...}). Live API bills
each turn for everything in the session context, so summing the per-turn counts gives the bill.

Prices are the Vertex AI list prices for the Gemini 3.8 Live API (non-global regions, per 1M
tokens), from https://cloud.google.com/vertex-ai/generative-ai/pricing, read on 6 Dec 2026.
Pass another USD to INR rate with --usd-inr if needed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

USD_PER_M_INPUT = {"AUDIO": 3.00, "TEXT": 0.75, "IMAGE": 1.00, "VIDEO": 1.00}
USD_PER_M_OUTPUT = {"AUDIO": 12.00, "TEXT": 4.50}
DEFAULT_USD_INR = 95.0  # mid-market, early Dec 2026; override with --usd-inr


@dataclass
class LiveCost:
    usd_inr: float = DEFAULT_USD_INR
    input_tokens: dict[str, int] = field(default_factory=dict)
    output_tokens: dict[str, int] = field(default_factory=dict)
    turns: int = 0

    def add(self, usage: dict) -> None:
        """One {"type": "usage"} message from the voice socket."""
        self.turns += 1
        inputs = dict(usage.get("prompt_by_modality") or {})
        if not inputs and usage.get("prompt"):
            inputs = {"AUDIO": usage["prompt"]}  # no split reported: price it as audio (upper)
        inputs["TEXT"] = inputs.get("TEXT", 0) + usage.get("tool_use_prompt", 0)
        outputs = dict(usage.get("response_by_modality") or {})
        if not outputs and usage.get("response"):
            outputs = {"AUDIO": usage["response"]}
        outputs["TEXT"] = outputs.get("TEXT", 0) + usage.get("thoughts", 0)
        for name, count in inputs.items():
            self.input_tokens[name] = self.input_tokens.get(name, 0) + count
        for name, count in outputs.items():
            self.output_tokens[name] = self.output_tokens.get(name, 0) + count

    def merge(self, other: LiveCost) -> None:
        self.turns += other.turns
        for mine, theirs in (
            (self.input_tokens, other.input_tokens),
            (self.output_tokens, other.output_tokens),
        ):
            for name, count in theirs.items():
                mine[name] = mine.get(name, 0) + count

    @property
    def usd(self) -> float:
        cost = sum(USD_PER_M_INPUT.get(k, 3.00) * v for k, v in self.input_tokens.items())
        cost += sum(USD_PER_M_OUTPUT.get(k, 12.00) * v for k, v in self.output_tokens.items())
        return cost / 1_000_000

    @property
    def inr(self) -> float:
        return self.usd * self.usd_inr

    def to_dict(self) -> dict:
        return {
            "turns": self.turns,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "usd": round(self.usd, 5),
            "inr": round(self.inr, 3),
            "usd_inr": self.usd_inr,
        }
