"""Runs the integration in a real, empty Home Assistant against a simulated amp.

Run: python tests/test_primare.py   (needs homeassistant and serialx installed)
"""
import asyncio
from pathlib import Path
import shutil
import sys
import tempfile

from homeassistant import bootstrap, loader
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

ROOT = Path(__file__).parent.parent
ID = "media_player.primare_i32"


class Amp:
    def __init__(self):
        self.silent, self.log = False, []
        self.v = {1: 1, 2: 4, 3: 16, 9: 0, 13: 0}
        self.w = None

    async def start(self, port=0):
        self.server = await asyncio.start_server(self.client, "127.0.0.1", port)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self):
        self.server.close()
        if self.w:
            self.w.close()

    def say(self, var, data):
        if self.v[13] and not self.silent:
            self.w.write(bytes([2, var]) + data.replace(b"\x10", b"\x10\x10") + b"\x10\x03")

    async def client(self, r, w):
        self.w, buf = w, b""
        while d := await r.read(50):
            buf += d
            while len(buf) >= 6:
                i = buf.replace(b"\x10\x10", b"\0\0").find(b"\x10\x03")
                if i < 0:
                    break
                cmd, var, val = buf[1:i].replace(b"\x10\x10", b"\x10")
                buf = buf[i + 2 :]
                self.log.append((cmd, var, val))
                if cmd == 0x57 and var & 0x80:
                    self.v[var & 0x7F] = val
                    if (var, val) == (0x81, 1):
                        self.v[3] = 30  # start-up volume, not reported
                elif (cmd, var, val) == (0x57, 2, 0):
                    pass
                elif cmd == 0x57 and var == 3:
                    self.v[3] += {0: 0, 1: 1, 255: -1}[val]
                elif cmd == 0x57:
                    raise AssertionError("a toggle was sent")
                if cmd == 0x52 and var == 22:
                    self.say(22, b"I32")
                elif (cmd, var) == (0x52, 0x94) and val == 12:
                    w.write(b"\x02\x94\x10\x80\x10\x03")  # as the real I32 does
                elif (cmd, var) == (0x52, 0x94):
                    self.say(0x94, (c.DEFAULT_NAMES | {4: "TV", 5: "ROON"})[val].encode())
                elif cmd == 0x57 and var & 0x7F in self.v:
                    self.say(var & 0x7F, bytes([self.v[var & 0x7F]]))


async def until(hass, check):
    for _ in range(100):
        await asyncio.sleep(0.05)
        if (s := hass.states.get(ID)) and check(s):
            return s
    raise AssertionError(hass.states.get(ID))


async def add(hass, amp, **options):
    f = await hass.config_entries.flow.async_init("primare_rs232", context={"source": "user"})
    f = await hass.config_entries.flow.async_configure(f["flow_id"], {"device": f"socket://127.0.0.1:{amp.port}"})
    assert f["type"] == "create_entry", f
    e = f["result"]
    hass.config_entries.async_update_entry(e, options=options)
    await hass.async_block_till_done()
    return e


async def call(hass, service, **data):
    await hass.services.async_call("media_player", service, {"entity_id": ID, **data}, blocking=True)


async def test_control(hass):
    amp = await Amp().start()
    e = await add(hass, amp)
    s = await until(hass, lambda s: s.attributes.get("source") == "TV")
    assert s.state == "on" and s.attributes["volume_level"] == 0.16  # 16 is DLE
    assert s.attributes["source_list"] == ["IN1", "IN2", "IN3", "TV", "ROON", "MEDIA", "DIG1", "DIG2", "DIG3", "DIG4", "PC"]
    assert s.attributes["is_volume_muted"] is False
    await call(hass, "volume_set", volume_level=0.95); assert amp.v[3] == 79
    await call(hass, "volume_set", volume_level=0.16); assert amp.v[3] == 16
    await call(hass, "volume_up"); assert amp.v[3] == 17
    await call(hass, "volume_mute", is_volume_muted=True); assert amp.v[9] == 1
    assert hass.states.get(ID).attributes["is_volume_muted"] is True
    await call(hass, "select_source", source="ROON"); assert amp.v[2] == 5
    assert hass.states.get(ID).attributes["source"] == "ROON"
    await call(hass, "turn_off"); assert hass.states.get(ID).state == "off"
    # Still off after a reload, though the amp can't be asked.
    await hass.config_entries.async_reload(e.entry_id)
    await until(hass, lambda s: s.state == "off")
    await call(hass, "turn_on"); assert hass.states.get(ID).state == "on"
    await until(hass, lambda s: s.attributes["volume_level"] == 0.3)
    amp.v[3] = 40; amp.say(3, b"\x28")  # someone turned the knob
    await until(hass, lambda s: s.attributes["volume_level"] == 0.4)
    await hass.config_entries.async_remove(e.entry_id)
    await amp.stop()


async def test_silence_and_reconnect(hass):
    amp = await Amp().start()
    e = await add(hass, amp)
    await until(hass, lambda s: s.state == "on")
    amp.silent = True
    await until(hass, lambda s: s.state == "unavailable")
    amp.silent = False
    await until(hass, lambda s: s.state == "on")
    await amp.stop()
    await until(hass, lambda s: s.state == "unavailable")
    amp2 = await Amp().start(amp.port)
    await until(hass, lambda s: s.state == "on")
    await hass.config_entries.async_remove(e.entry_id)
    await amp2.stop()


async def test_flow(hass):
    amp = await Amp().start()
    start = lambda: hass.config_entries.flow.async_init("primare_rs232", context={"source": "user"})
    f = await start()
    f = await hass.config_entries.flow.async_configure(f["flow_id"], {"device": "socket://127.0.0.1:1"})
    assert f["errors"] == {"base": "cannot_connect"}
    amp.silent = True
    port = {"device": f"socket://127.0.0.1:{amp.port}"}
    f = await hass.config_entries.flow.async_configure(f["flow_id"], port)
    assert f["errors"] == {"base": "no_answer"}
    amp.silent = False
    f = await hass.config_entries.flow.async_configure(f["flow_id"], port)
    assert f["type"] == "create_entry" and f["title"] == "Primare I32"
    e = f["result"]
    o = await hass.config_entries.options.async_init(e.entry_id)
    o = await hass.config_entries.options.async_configure(o["flow_id"], {"inputs": "13 = X"})
    assert o["errors"]
    o = await hass.config_entries.options.async_configure(o["flow_id"], {"inputs": "6 = Roon"})
    assert o["type"] == "create_entry"
    await until(hass, lambda s: s.attributes.get("source_list") == ["Roon"])
    await hass.config_entries.async_remove(e.entry_id)
    await amp.stop()


async def main():
    with tempfile.TemporaryDirectory() as d:
        shutil.copytree(ROOT / "custom_components", Path(d) / "custom_components")
        hass = HomeAssistant(d)
        sys.path.insert(0, d)
        loader.async_setup(hass)
        assert await bootstrap.async_from_config_dict({}, hass)
        await hass.async_start()
        global c
        from custom_components.primare_rs232 import client as c
        c.REPLY_TIMEOUT, c.CHECK_EVERY, c.RETRY_AFTER, c.SETTLE = 0.15, 0.3, 0.2, (0.1, 0.3)
        try:
            for test in (test_control, test_silence_and_reconnect, test_flow):
                await test(hass)
                print("passed", test.__name__)
        finally:
            await hass.async_stop(force=True)


if __name__ == "__main__":
    asyncio.run(main())
