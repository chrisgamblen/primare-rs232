# Primare RS232 for Home Assistant

Controls a Primare I32 amplifier through the RS232 port on its back. No cloud, no infrared and no guessing: the amplifier reports its own changes, so turning the knob updates Home Assistant straight away.

Unofficial, and not affiliated with Primare. Developed against an I32 with an MM30 media board. The I22 uses a similar protocol, but hasn't been tested. For Primare Prisma models, use [Sulzburg/primare](https://github.com/Sulzburg/primare) instead.

## What you get

One media player with:

- on and standby, including waking the amplifier up
- volume, using the same number as the amplifier's display (33 on the amplifier is 33% in Home Assistant, up to its maximum of 79)
- mute
- input selection, using the names stored in the amplifier

## Connect the amplifier

The port is a 9-pin male socket and needs a **null modem** (crossed) connection. A USB to RS232 null modem cable with a female end, such as the StarTech ICUSB232FTN, plugs straight in.

Plug the USB end into the computer that runs Home Assistant, or share it over the network from another computer, such as a Raspberry Pi near the amplifier, with [ser2net](https://github.com/cminyard/ser2net). An `/etc/ser2net.yaml` for ser2net 4:

```yaml
%YAML 1.1
---
connection: &primare
  accepter: tcp,4001
  connector: serialdev,/dev/serial/by-id/YOUR-CABLE,4800n81,local
  options:
    kickolduser: true
```

`ls /dev/serial/by-id/` shows your cable's name. The port has no password, so keep it on your home network.

## Install

1. In HACS (or Home Assistant's Marketplace), add `https://github.com/chrisgamblen/primare-rs232` as a custom repository of type *Integration*, and download **Primare RS232**.
2. Restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration > Primare RS232**.
4. Choose the serial port. For ser2net, choose to enter it manually and use `socket://IP-ADDRESS:4001`.

The amplifier must have mains power, but can be in standby.

## Inputs

If you have renamed any inputs in the amplifier's menu, only those are shown. Otherwise all of them are. To choose or name them yourself, open **Configure** on the integration and list them, one per line:

```
4 = TV
6 = Streamer
```

Numbers 1 to 5 are the analogue inputs, 6 is the media board, 7 to 10 are digital, 11 is PC and 12 is Bluetooth.

## Good to know

- The amplifier wakes at its own start-up volume, not the one it had before standby.
- It can't be asked whether it is on or muted; it only reports changes. After a restart, Home Assistant assumes the state it last knew. If that is wrong, turning it on or off, or muting and unmuting, puts it right.
- The entity is unavailable when the amplifier has no mains power or the cable is disconnected. In standby it is off.

## Development

`python tests/test_primare.py` runs the integration in a real, empty Home Assistant against a simulated amplifier. It needs the `homeassistant` and `serialx` packages.

The protocol is described in [Primare's document](https://primare.net/wp-content/uploads/2017/06/I32-RS232-2014-11-07.pdf). What the amplifier does beyond it is noted at the top of `client.py`.
