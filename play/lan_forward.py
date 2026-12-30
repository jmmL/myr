#!/usr/bin/env python3
"""Make Battlesphere reachable from the home network (phone, other computers).

Battlesphere binds 127.0.0.1:PORT. Its binary is rebuilt often, and macOS's application firewall asks again about
incoming connections for every new build, so Battlesphere itself is not exposed. Instead this forwarder, run by the
system Python the firewall already allows, listens on each of this Mac's home-network IPv4 addresses at the same port
and copies bytes both ways to 127.0.0.1:PORT (plain TCP, so websockets work). It re-checks the addresses every
minute, so a new Wi-Fi address is picked up, and it keeps running across Battlesphere restarts.

    /usr/bin/python3 play/lan_forward.py [PORT]      # default 8081; run detached (organic/expq/start_detached.sh)
"""
import asyncio
import re
import subprocess
import sys

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8081


def lan_addresses() -> set:
    out = subprocess.run(["/sbin/ifconfig"], capture_output=True, text=True).stdout
    addrs = set(re.findall(r"\binet (\d+\.\d+\.\d+\.\d+)", out))
    # home-network (private) addresses only; never loopback
    return {a for a in addrs if a.startswith(("192.168.", "10.")) or re.match(r"172\.(1[6-9]|2\d|3[01])\.", a)}


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        try:
            writer.close()
        except OSError:
            pass


async def handle(cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
    try:
        ur, uw = await asyncio.open_connection("127.0.0.1", PORT)
    except OSError:
        cw.close()  # Battlesphere not running
        return
    await asyncio.gather(pipe(cr, uw), pipe(ur, cw))


async def main() -> None:
    servers = {}
    while True:
        want = lan_addresses()
        for a in list(servers):
            if a not in want:
                servers.pop(a).close()
                print(f"[lan_forward] stopped {a}:{PORT}", flush=True)
        for a in want - servers.keys():
            try:
                servers[a] = await asyncio.start_server(handle, a, PORT)
                print(f"[lan_forward] http://{a}:{PORT}/ -> 127.0.0.1:{PORT}", flush=True)
            except OSError as e:
                print(f"[lan_forward] cannot listen on {a}:{PORT}: {e}", flush=True)
        await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
