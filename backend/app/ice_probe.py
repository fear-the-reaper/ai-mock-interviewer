"""AMI-53 owner check on the VM: does aiortc get a server-reflexive candidate through STUN?

    docker compose exec backend python -m app.ice_probe

Gathers WebRTC candidates with the same configuration an interview uses (ENV, ICE_SERVERS) and
prints each one's type and address. Behind GCP's 1:1 NAT the host candidate is the VM's private
IP (10.x); the srflx candidate must be the VM's external IP, or browsers on other networks can't
reach it. Contacts only the configured STUN/TURN servers. Exit 0 with a srflx or relay
candidate, 1 without.
"""

from __future__ import annotations

import asyncio
import sys

from aiortc import RTCPeerConnection

from app.config import get_settings
from app.netconfig import ice_hosts, ice_servers
from app.rtc import candidate_types, rtc_configuration


async def probe() -> int:
    hosts = ice_hosts(ice_servers(get_settings()))
    print(f"ice servers: {', '.join(hosts) or 'none (host candidates only)'}")
    pc = RTCPeerConnection(configuration=rtc_configuration())
    try:
        pc.addTransceiver("audio", direction="sendrecv")
        await pc.setLocalDescription(await pc.createOffer())  # gathers every candidate
        sdp = pc.localDescription.sdp
    finally:
        await pc.close()
    for line in sdp.splitlines():
        if line.startswith("a=candidate:"):
            parts = line.split()
            typ = parts[parts.index("typ") + 1] if "typ" in parts[:-1] else "?"
            print(f"  {typ:<6} {parts[2]} {parts[4]}:{parts[5]}")
    types = candidate_types(sdp)
    if types.get("srflx") or types.get("relay"):
        print("OK: a server-reflexive or relay candidate; browsers elsewhere can reach this VM")
        return 0
    print("NO server-reflexive candidate: check ICE_SERVERS and outbound UDP to the STUN server")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(probe()))
