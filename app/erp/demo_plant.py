from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DemoItem:
    code: str
    name: str
    item_group: str
    uom: str
    valuation_rate: float
    opening_qty: float
    warehouse: str
    hsn_code: str
    batch: str | None = None
    hsn_alternatives: tuple[str, ...] = ()


# Warehouse roles -> ERPNext warehouse names without the company suffix ("Stores - FVD").
WAREHOUSES = {
    "stores": "Stores",
    "finished": "Finished Goods",
    "quarantine": "Quarantine",  # created by the seed: held batches
    "rejected": "Rejected",  # created by the seed: rejected pieces
}
NEW_WAREHOUSES = ("quarantine", "rejected")

FLANGE = DemoItem(
    code="FLG-D120",
    name="Flange, Dia 120",
    item_group="Products",
    uom="Nos",
    valuation_rate=850.0,
    opening_qty=300,
    warehouse="finished",
    hsn_code="730791",
    batch="B-217",
)
SPINDLE_BEARING = DemoItem(
    code="SPR-BRG-7014",
    name="Spindle bearing 7014",
    item_group="Consumable",
    uom="Nos",
    valuation_rate=18_400.0,
    opening_qty=0,  # out of stock, so the demo raises a purchase request
    warehouse="stores",
    hsn_code="848210",
)
CARBIDE_INSERT = DemoItem(
    code="SPR-INS-CNMG",
    name="Carbide insert CNMG 120408",
    item_group="Consumable",
    uom="Nos",
    valuation_rate=420.0,
    opening_qty=40,
    warehouse="stores",
    hsn_code="820900",
)
COOLANT = DemoItem(
    code="SPR-CLT-5L",
    name="Cutting coolant, 5 L can",
    item_group="Consumable",
    uom="Nos",
    valuation_rate=1_150.0,
    opening_qty=6,
    warehouse="stores",
    hsn_code="340319",
    hsn_alternatives=("34031900", "340399", "34039900", "271019", "27101980"),
)
ITEMS = (FLANGE, SPINDLE_BEARING, CARBIDE_INSERT, COOLANT)

MACHINE = "CNC-3"
MACHINE_DESCRIPTION = "CNC lathe, Bay 4"

QUALITY_PROCEDURE = "FloorVox - Rejected Batch Handling"
