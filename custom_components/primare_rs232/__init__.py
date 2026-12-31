"""Primare amplifiers over RS232."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE, Platform
from homeassistant.core import HomeAssistant

from .client import PrimareClient

PLATFORMS = [Platform.MEDIA_PLAYER]

type PrimareConfigEntry = ConfigEntry[PrimareClient]


async def async_setup_entry(hass: HomeAssistant, entry: PrimareConfigEntry) -> bool:
    """Set up the amplifier."""
    client = entry.runtime_data = PrimareClient(entry.data[CONF_DEVICE])
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(hass, client.run(), "primare_rs232")
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: PrimareConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: PrimareConfigEntry) -> bool:
    """Unload the amplifier."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
