"""Drive TermMate's live opencode adapter outside Sublime and report what it emits.

Reads the installed package, so it always tests the code Sublime loads:
  python tm_probe_live.py [cwd] [seconds]
"""
import asyncio
import os
import sys

PKG = os.environ.get(
    "TM_PKG",
    r"C:\Users\95330\AppData\Roaming\Sublime Text\Packages\TermMate",
)
sys.path.insert(0, PKG)

from genfoundry.base_agent import AgentOptions  # noqa: E402
from genfoundry.opencode_agent import OpenCodeAgent, find_opencode_v2_service  # noqa: E402


async def main() -> None:
    cwd = sys.argv[1] if len(sys.argv) > 1 else r"C:\Users\95330"
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0

    svc = find_opencode_v2_service()
    print("discovered service:", {k: ("<set>" if k == "password" else v) for k, v in (svc or {}).items()})

    opts = AgentOptions(
        cli_path=r"C:\Users\95330\AppData\Roaming\npm\opencode.cmd",
        cwd=cwd,
        model="opencode/muse-ember-1.1-free",
        debug_agent_message=True,
    )
    agent = OpenCodeAgent(opts)
    await agent.connect()
    print("connected: version=%s server=%s" % (agent.version, agent.server_url))

    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    seen = 0
    try:
        while loop.time() < deadline:
            remaining = deadline - loop.time()
            try:
                msg = await asyncio.wait_for(agent.receive_messages().__anext__(), timeout=remaining)
            except asyncio.TimeoutError:
                break
            seen += 1
            extra = ""
            if msg.type == "models_update":
                extra = "  -> %d models" % len(msg.content.get("models", []))
            print("MSG[%d] %s %s%s" % (seen, msg.type, str(msg.content)[:160], extra))
    finally:
        print("agent.available_models = %d" % len(agent.available_models))
        await agent.disconnect()
        print("disconnected")


if __name__ == "__main__":
    asyncio.run(main())
