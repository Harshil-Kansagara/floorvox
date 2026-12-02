from app.core.config import Settings
from app.erp.erpnext import ErpNextGateway
from app.erp.gateway import ErpGateway
from app.erp.memory import InMemoryErpGateway


class ErpGatewayFactory:
    """ERPNext when a site and API key are configured, otherwise the in-memory demo plant."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def build(self) -> ErpGateway:
        s = self._settings
        if s.erpnext_url and s.erpnext_api_key.get_secret_value():
            return ErpNextGateway.from_settings(s)
        return InMemoryErpGateway()