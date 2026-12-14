from homeassistant.config_entries import ConfigFlow

DOMAIN = "frigate"


class FrigateFlow(ConfigFlow, domain=DOMAIN):
    async def async_step_import(self, data):
        await self.async_set_unique_id(data["client_id"])
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=data["client_id"], data=data)
