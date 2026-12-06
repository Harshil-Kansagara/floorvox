from __future__ import annotations

import re
from dataclasses import dataclass

from app.erp.gateway import ErpGateway


def _key(spoken: str) -> str:
    """Spoken IDs compared without case, spaces or hyphens: "cnc 3" and "CNC-3" match."""
    return re.sub(r"[^A-Z0-9]", "", spoken.upper())


def _digits(batch: str) -> str:
    return re.sub(r"\D", "", batch)


@dataclass(frozen=True)
class Reference:
    value: str | None  # the ERP's ID, or None when the supervisor must be asked
    message: str = ""


class ReferenceResolver:
    def __init__(self, erp: ErpGateway) -> None:
        self._erp = erp

    async def machine(self, spoken: str) -> Reference:
        machines = sorted(await self._erp.machines())
        known = ", ".join(machines)
        key = _key(spoken)
        if not key:
            return Reference(None, f"Ask which machine. Machines in the ERP: {known}.")
        if exact := [m for m in machines if _key(m) == key]:
            return Reference(exact[0])
        partial = [m for m in machines if key in _key(m)]
        if len(partial) == 1:
            return Reference(partial[0])  # "CNC" with one CNC: the read-back shows which
        if partial:
            return Reference(
                None, f'"{spoken}" could be {", ".join(partial)}. Ask which one. Nothing drafted.'
            )
        return Reference(
            None,
            f'Machine "{spoken}" is not in the ERP. Nothing drafted. Ask again; '
            f"machines in the ERP: {known}.",
        )

    async def batch(self, spoken: str) -> Reference:
        batches = sorted(await self._erp.batches())
        if not _key(spoken):
            active = [b for b in batches if (await self._erp.batch_quantities(b))["finished"] > 0]
            return Reference(
                None,
                "Ask for the batch number. Nothing drafted. Batches with pieces in Finished "
                f"Goods: {', '.join(active) or 'none'}.",
            )
        if exact := [b for b in batches if _key(b) == _key(spoken)]:
            return Reference(exact[0])
        digits = [b for b in batches if _digits(b) == _key(spoken)]
        if len(digits) == 1:
            return Reference(digits[0])  # "batch 2-1-7": the plant's B- prefix is implied
        # One letter misheard before the right digits ("E217", "P 217", "D-217": speech
        # recognition often confuses B with E, P, D or V). Matched only when the digits fit
        # exactly one batch; the read-back says the real batch, and nothing is done without
        # the supervisor's yes to it.
        if re.fullmatch(r"[A-Z]\d+", _key(spoken)):
            letters = [b for b in batches if _digits(b) == _digits(spoken)]
            if len(letters) == 1:
                return Reference(letters[0])
        return Reference(
            None,
            f'Batch "{spoken}" does not match a batch in the ERP. Nothing drafted. Ask the '
            "supervisor to say the batch number again, digit by digit. Batches in the ERP: "
            f"{', '.join(batches)}.",
        )
