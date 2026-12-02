from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date

from app.models.erp import ErpDocRef, ErpStatus, MachineStatus, StockLevel


class ErpError(Exception):
    """The ERP refused or failed a request. The message is safe to show the supervisor."""


class ErpGateway(ABC):
    # Reads

    @abstractmethod
    async def status(self) -> ErpStatus: ...

    @abstractmethod
    async def stock_levels(self, item_code: str) -> list[StockLevel]:
        """Quantity of an item in every warehouse that holds it."""

    @abstractmethod
    async def batch_qty(self, batch: str, warehouse_role: str) -> float: ...

    @abstractmethod
    async def machine_status(self, machine: str) -> MachineStatus: ...

    # Drafts (phase 1)

    @abstractmethod
    async def draft_batch_transfer(
        self, item_code: str, batch: str, qty: float, from_role: str, to_role: str, remark: str
    ) -> ErpDocRef:
        """Move pieces of a batch between warehouses, e.g. rejected pieces or a held batch."""

    @abstractmethod
    async def draft_purchase_request(
        self, item_code: str, qty: float, required_by: date, remark: str
    ) -> ErpDocRef: ...

    # Lifecycle (phase 2)

    @abstractmethod
    async def submit(self, ref: ErpDocRef) -> ErpDocRef: ...

    @abstractmethod
    async def discard(self, ref: ErpDocRef) -> None: ...

    @abstractmethod
    async def cancel(self, ref: ErpDocRef) -> ErpDocRef: ...

    # Machine state has no draft in the ERP: it is only written after confirmation, and undo
    # restores the previous status that this call returns.

    @abstractmethod
    async def set_machine_status(self, machine: str, status: MachineStatus) -> MachineStatus:
        """Sets the status and returns the previous one."""
