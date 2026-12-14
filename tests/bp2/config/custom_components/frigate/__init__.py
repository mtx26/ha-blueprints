"""Test double of the Frigate integration (BP2 tests): only what the blueprint reads.

The real integration (5.16.0, custom_components/frigate/camera.py) gives each
camera entity the attributes camera_name and client_id, under one config entry
per Frigate instance. This double creates the same registry shape, from
configuration.yaml, without any Frigate server.
"""
from homeassistant.config_entries import SOURCE_IMPORT

DOMAIN = "frigate"


async def async_setup(hass, config):
    present = {entry.data["client_id"] for entry in hass.config_entries.async_entries(DOMAIN)}
    for instance in config.get(DOMAIN) or []:
        if instance["client_id"] not in present:
            hass.async_create_task(hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_IMPORT}, data=instance))
    return True


async def async_setup_entry(hass, entry):
    await hass.config_entries.async_forward_entry_setups(entry, ["camera"])
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, ["camera"])
