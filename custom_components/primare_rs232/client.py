"""Talks to a Primare I22/I32 over its RS232 port.

Protocol: https://primare.net/wp-content/uploads/2017/06/I32-RS232-2014-11-07.pdf
Message:  STX command variable value DLE ETX   (command is W or R)
Reply:    STX variable value... DLE ETX
A data byte equal to DLE is sent twice. The amp only replies, and only reports
changes made on the amp itself, while its "verbose" setting is on.

What a real I32 does, beyond the document:
- It can't be asked for its power or mute state; it only reports changes.
- A step of 0 makes it report its input or volume.
- It answers in standby too, so silence means no power or no cable.
- It wakes at its own start-up volume without reporting it.
"""

import asyncio
from collections.abc import Callable
import contextlib
import logging

from serialx import SerialException, open_serial_connection

_LOGGER = logging.getLogger(__name__)

STX, ETX, DLE = 0x02, 0x03, 0x10
WRITE, READ = 0x57, 0x52
SET = 0x80  # added to a variable to set it, rather than step or toggle it

POWER, INPUT, VOLUME, MUTE, VERBOSE = 1, 2, 3, 9, 13
INPUT_NAME, MODEL = 20, 22

MAX_VOLUME = 79
INPUTS = range(1, 13)
DEFAULT_NAMES = dict(
    zip(
        INPUTS,
        "IN1 IN2 IN3 IN4 IN5 MEDIA DIG1 DIG2 DIG3 DIG4 PC BT".split(),
        strict=True,
    )
)

REPLY_TIMEOUT = 1.5
CHECK_EVERY = 30
RETRY_AFTER = 10
# When to ask for the input and volume again after a wake or an input change.
SETTLE = (1, 8)


def encode(command: int, variable: int, value: int = 0) -> bytes:
    """Build one message."""
    data = bytes([variable, value]).replace(bytes([DLE]), bytes([DLE, DLE]))
    return bytes([STX, command]) + data + bytes([DLE, ETX])


class Decoder:
    """Splits incoming bytes into (variable, value) replies."""

    def __init__(self) -> None:
        self._data: bytearray | None = None
        self._escaped = False

    def feed(self, chunk: bytes) -> list[tuple[int, bytes]]:
        """Take new bytes and return the replies they complete."""
        replies = []
        for byte in chunk:
            if self._data is None:
                if byte == STX:
                    self._data, self._escaped = bytearray(), False
            elif self._escaped:
                self._escaped = False
                if byte == DLE:
                    self._data.append(DLE)
                    continue
                if byte == ETX and self._data:
                    replies.append((self._data[0], bytes(self._data[1:])))
                self._data = None
            elif byte == DLE:
                self._escaped = True
            else:
                self._data.append(byte)
        return replies


class PrimareClient:
    """Keeps a connection open and holds what the amp last reported."""

    def __init__(self, port: str) -> None:
        self.port = port
        self.connected = False  # the serial port is open
        self.answering = False  # the amp is replying
        self.power = True
        self.input: int | None = None
        self.volume: int | None = None
        self.mute = False
        self.names: dict[int, str] = {}
        self._writer = None
        self._lock = asyncio.Lock()
        self._waiting: dict[int, asyncio.Future[bytes]] = {}
        self._listeners: list[Callable[[], None]] = []
        self._settling: asyncio.Task[None] | None = None

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call listener on every change. Returns the unsubscribe function."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    async def run(self) -> None:
        """Stay connected until cancelled."""
        warned = False
        while True:
            try:
                await self._session()
            except (OSError, SerialException, TimeoutError, ValueError) as err:
                if not warned:
                    _LOGGER.warning("Lost %s, will keep trying: %s", self.port, err)
                    warned = True
            else:
                warned = False
            await asyncio.sleep(RETRY_AFTER)

    async def _session(self) -> None:
        """Open the port and use it until it fails."""
        async with asyncio.timeout(10):
            reader, self._writer = await open_serial_connection(
                self.port, baudrate=4800
            )
        checks = asyncio.create_task(self._check_loop())
        self.connected = True
        decoder = Decoder()
        try:
            while chunk := await reader.read(64):
                for variable, value in decoder.feed(chunk):
                    self._handle(variable, value)
            raise ConnectionError("the port was closed")
        finally:
            checks.cancel()
            if self._settling:
                self._settling.cancel()
            self.connected = self.answering = False
            self._writer.close()
            self._writer = None
            with contextlib.suppress(asyncio.CancelledError, OSError, SerialException):
                await checks
            self._notify()

    async def _check_loop(self) -> None:
        """Turn on the amp's own reports, then check it still answers."""
        missed = 0
        while True:
            if await self.request(WRITE, VERBOSE | SET, 1, reply=VERBOSE) is None:
                missed += 1
                if missed >= 2 and self.answering:
                    self.answering = False
                    self._notify()
            else:
                missed = 0
                if not self.answering:
                    await self._read_everything()
                    self.answering = True
                    self._notify()
            await asyncio.sleep(CHECK_EVERY)

    async def _read_levels(self) -> None:
        await self.request(WRITE, INPUT, 0)
        await self.request(WRITE, VOLUME, 0)

    async def _settle(self) -> None:
        waited = 0
        for moment in SETTLE:
            await asyncio.sleep(moment - waited)
            waited = moment
            await self._read_levels()

    async def _read_everything(self) -> None:
        await self._read_levels()
        if not self.names:
            names = {}
            for number in INPUTS:
                # An input the amp doesn't have gives no usable name.
                if name := _text(
                    await self.request(READ, INPUT_NAME | SET, number, INPUT_NAME)
                ):
                    names[number] = name
            self.names = names

    def _handle(self, variable: int, value: bytes) -> None:
        _LOGGER.debug("Received %s: %s", variable, value.hex(" "))
        # Some replies to a "specific" read keep the extra bit, some don't.
        variable &= ~SET
        if value:
            before = self.power, self.input
            if variable == POWER:
                self.power = value[0] == 1
            elif variable == INPUT:
                self.input = value[0]
            elif variable == VOLUME:
                self.volume = value[0]
            elif variable == MUTE:
                self.mute = value[0] == 1
            if self.answering and before != (self.power, self.input) and self.power:
                if self._settling:
                    self._settling.cancel()
                self._settling = asyncio.create_task(self._settle())
        if (future := self._waiting.pop(variable, None)) and not future.done():
            future.set_result(value)
        if variable in (POWER, INPUT, VOLUME, MUTE):
            self._notify()

    async def request(
        self, command: int, variable: int, value: int = 0, reply: int | None = None
    ) -> bytes | None:
        """Send one message and wait for its reply. None means no reply."""
        reply = variable & ~SET if reply is None else reply
        async with self._lock:
            if self._writer is None:
                raise ConnectionError(f"{self.port} is not connected")
            future = asyncio.get_running_loop().create_future()
            self._waiting[reply] = future
            self._writer.write(encode(command, variable, value))
            await self._writer.drain()
            try:
                async with asyncio.timeout(REPLY_TIMEOUT):
                    return await future
            except TimeoutError:
                return None
            finally:
                self._waiting.pop(reply, None)

    @property
    def shown_inputs(self) -> dict[int, str]:
        """The inputs that were renamed on the amp, or all of them if none were."""
        renamed = {n: name for n, name in self.names.items() if name != DEFAULT_NAMES[n]}
        return renamed or self.names or DEFAULT_NAMES

    async def set(self, variable: int, value: int) -> None:
        """Set a variable to a value."""
        await self.request(WRITE, variable | SET, value)

    async def step_volume(self, up: bool) -> None:
        """Move the volume by one."""
        await self.request(WRITE, VOLUME, 0x01 if up else 0xFF)


async def test_port(port: str) -> str | None:
    """Return the model name, or None if nothing on the port answers."""
    client = PrimareClient(port)
    task = asyncio.create_task(client._session())
    try:
        async with asyncio.timeout(12):
            while not client.connected:
                if task.done():
                    await task
                await asyncio.sleep(0.05)
        for _ in range(2):
            await client.request(WRITE, VERBOSE | SET, 1, reply=VERBOSE)
            if model := _text(await client.request(READ, MODEL)):
                return model
        return None
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, OSError, SerialException):
            await task


def _text(value: bytes | None) -> str | None:
    if not value:
        return None
    return value.decode("latin-1").strip("\0 ") or None
