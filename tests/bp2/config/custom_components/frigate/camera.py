from homeassistant.components.camera import Camera


async def async_setup_entry(hass, entry, add_entities):
    client_id = entry.data["client_id"]
    add_entities(FrigateCamera(client_id, name) for name in entry.data["cameras"])


class FrigateCamera(Camera):
    def __init__(self, client_id, name):
        super().__init__()
        self._client_id, self._name = client_id, name
        self._attr_unique_id = f"{client_id}:camera:{name}"
        self._attr_name = f"{client_id} {name}"

    @property
    def extra_state_attributes(self):
        return {"client_id": self._client_id, "camera_name": self._name}

    async def async_camera_image(self, width=None, height=None):
        return None
