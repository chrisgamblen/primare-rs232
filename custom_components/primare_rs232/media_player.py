"""The amplifier as a media player."""

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import PrimareConfigEntry
from .client import INPUT, MAX_VOLUME, MUTE, POWER, VOLUME
from .config_flow import parse_inputs
from .const import CONF_INPUTS, DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PrimareConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the amplifier."""
    async_add_entities([PrimareAmplifier(entry)])


class PrimareAmplifier(MediaPlayerEntity, RestoreEntity):
    """A Primare amplifier."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _attr_device_class = MediaPlayerDeviceClass.RECEIVER
    _attr_volume_step = 0.01
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.SELECT_SOURCE
    )

    def __init__(self, entry: PrimareConfigEntry) -> None:
        """Set up the entity."""
        self._client = entry.runtime_data
        self._chosen = parse_inputs(entry.options.get(CONF_INPUTS, ""))
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="Primare",
            name=entry.title,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the amp's reports."""
        # The amp can't be asked whether it is on or muted, so start from what
        # was known before Home Assistant restarted.
        if (last := await self.async_get_last_state()) and not self._client.answering:
            self._client.power = last.state != MediaPlayerState.OFF
            self._client.mute = last.attributes.get("is_volume_muted") is True
        self.async_on_remove(self._client.subscribe(self.async_write_ha_state))

    @property
    def _inputs(self) -> dict[int, str]:
        return self._chosen or self._client.shown_inputs

    @property
    def available(self) -> bool:
        """The amp answers, which it does in standby too."""
        return self._client.answering

    @property
    def state(self) -> MediaPlayerState:
        """On or off."""
        return MediaPlayerState.ON if self._client.power else MediaPlayerState.OFF

    @property
    def volume_level(self) -> float | None:
        """The number on the amp's display, as a percentage: 32 is 0.32."""
        volume = self._client.volume
        return None if volume is None else volume / 100

    @property
    def is_volume_muted(self) -> bool:
        """Whether the amp is muted."""
        return self._client.mute

    @property
    def source_list(self) -> list[str]:
        """The inputs to choose from."""
        return list(self._inputs.values())

    @property
    def source(self) -> str | None:
        """The current input."""
        number = self._client.input
        return self._inputs.get(number) or self._client.names.get(number)

    async def _set(self, variable: int, value: int) -> None:
        try:
            await self._client.set(variable, value)
        except OSError as err:
            raise HomeAssistantError(f"The amplifier can't be reached: {err}") from err

    async def async_turn_on(self) -> None:
        """Wake the amp."""
        await self._set(POWER, 1)

    async def async_turn_off(self) -> None:
        """Put the amp in standby."""
        await self._set(POWER, 0)

    async def async_set_volume_level(self, volume: float) -> None:
        """Set the volume. The amp stops at 79."""
        await self._set(VOLUME, min(round(volume * 100), MAX_VOLUME))

    async def async_volume_up(self) -> None:
        """One step up."""
        await self._step(True)

    async def async_volume_down(self) -> None:
        """One step down."""
        await self._step(False)

    async def _step(self, up: bool) -> None:
        try:
            await self._client.step_volume(up)
        except OSError as err:
            raise HomeAssistantError(f"The amplifier can't be reached: {err}") from err

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute or unmute."""
        await self._set(MUTE, int(mute))

    async def async_select_source(self, source: str) -> None:
        """Change the input."""
        for number, name in self._inputs.items():
            if name == source:
                await self._set(INPUT, number)
                return
        raise HomeAssistantError(f"Unknown input: {source}")
