"""Setup and options for Primare RS232."""

from typing import Any

from serialx import SerialException
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_DEVICE
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SerialPortSelector,
    TextSelector,
    TextSelectorConfig,
)

from .client import INPUTS, test_port
from .const import CONF_INPUTS, DOMAIN


def parse_inputs(text: str) -> dict[int, str]:
    """Read lines like "7 = TV". Raises ValueError on a bad line."""
    inputs = {}
    for line in filter(str.strip, text.splitlines()):
        number, _, name = line.partition("=")
        if int(number) not in INPUTS or not name.strip():
            raise ValueError(line)
        inputs[int(number)] = name.strip()
    if len(set(inputs.values())) != len(inputs):
        raise ValueError("two inputs have the same name")
    return inputs


class PrimareConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the port."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the port and check that the amp answers on it."""
        errors = {}
        if user_input is not None:
            self._async_abort_entries_match(user_input)
            try:
                model = await test_port(user_input[CONF_DEVICE])
            except (OSError, SerialException, TimeoutError, ValueError):
                errors["base"] = "cannot_connect"
            else:
                if model:
                    return self.async_create_entry(
                        title=f"Primare {model}", data=user_input
                    )
                errors["base"] = "no_answer"
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_DEVICE): SerialPortSelector()}),
                user_input,
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Return the options flow."""
        return PrimareOptionsFlow()


class PrimareOptionsFlow(OptionsFlow):
    """Choose and name the inputs."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which inputs to show."""
        errors = {}
        if user_input is not None:
            try:
                parse_inputs(user_input.get(CONF_INPUTS, ""))
            except ValueError:
                errors[CONF_INPUTS] = "bad_inputs"
            else:
                return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Optional(CONF_INPUTS): TextSelector(
                            TextSelectorConfig(multiline=True)
                        )
                    }
                ),
                user_input or self.config_entry.options,
            ),
            errors=errors,
        )
