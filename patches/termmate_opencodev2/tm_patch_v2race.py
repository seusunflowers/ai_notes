#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TermMate OpenCode v2 model-list race fix (TermMate 0.7.0+).

Symptom: after "TermMate: Start Chat", the "TermMate: Model" picker is empty.

Cause: OpenCode v2 registers providers asynchronously after its server starts.
TermMate's OpenCodeAgent._fetch_models() fetches /api/model exactly once, right
after connect, and never retries when the list comes back empty -- so
available_models stays empty for the whole session and the picker has nothing
to show.

Fix: retry the v2 fetch a few times before giving up.

This script:
  1. moves the Package Control archive out of Installed Packages (backup kept)
  2. unpacks it into Packages/TermMate, which Sublime Text prefers over the
     archive (this is why a Package Control update silently reverts the patch)
  3. patches genfoundry/opencode_agent.py (idempotent)
  4. reminds you to restart Sublime Text

Run:  python tm_patch_v2race.py
Env:  TM_ARCHIVE / TM_TARGET / TM_BACKUP_DIR
"""

import os
import shutil
import sys
import tempfile
import time
import zipfile

APP_DATA = os.environ.get("TM_APPDATA") or os.path.join(
    os.environ.get("APPDATA") or os.path.expanduser("~"), "Sublime Text"
)
ARCHIVE = os.environ.get("TM_ARCHIVE") or os.path.join(
    APP_DATA, "Installed Packages", "TermMate.sublime-package"
)
TARGET = os.environ.get("TM_TARGET") or os.path.join(APP_DATA, "Packages", "TermMate")
ADAPTER = os.path.join(TARGET, "genfoundry", "opencode_agent.py")
BACKUP_DIR = os.environ.get("TM_BACKUP_DIR") or os.path.join(
    tempfile.gettempdir(), "termmate_backups"
)

ANCHOR = "for _attempt in range(5):"

OLD = """    async def _fetch_models(self) -> None:
        try:
            if self.version >= 2:
                raw_models = self._unwrap(await self._http("GET", "/api/model"))
                models = []
                items = (
                    raw_models
                    if isinstance(raw_models, list)
                    else (
                        raw_models.get("data")
                        if isinstance(raw_models, dict)
                        else []
                    )
                )
                for item in items:
                    if not isinstance(item, dict) or item.get("enabled") is False:
                        continue
                    provider_id = item.get("providerID")
                    model_id = item.get("id") or item.get("modelID")
                    if not provider_id or not model_id:
                        continue
                    name = item.get("name") or model_id
                    models.append({
                        "displayName": name,
                        "description": provider_id,
                        "value": f"{provider_id}/{model_id}",
                    })
                if models:
                    self.available_models = models
                    await self._message_queue.put(Message(
                        "models_update", content={"models": models}
                    ))
                return"""

NEW = """    async def _fetch_models(self) -> None:
        try:
            if self.version >= 2:
                models = []
                # OpenCode v2 registers providers asynchronously after the
                # server starts, so /api/model can be empty on the first
                # call; retry briefly before giving up.
                for _attempt in range(5):
                    raw_models = self._unwrap(await self._http("GET", "/api/model"))
                    models = []
                    items = (
                        raw_models
                        if isinstance(raw_models, list)
                        else (
                            raw_models.get("data")
                            if isinstance(raw_models, dict)
                            else []
                        )
                    )
                    for item in items:
                        if not isinstance(item, dict) or item.get("enabled") is False:
                            continue
                        provider_id = item.get("providerID")
                        model_id = item.get("id") or item.get("modelID")
                        if not provider_id or not model_id:
                            continue
                        name = item.get("name") or model_id
                        models.append({
                            "displayName": name,
                            "description": provider_id,
                            "value": f"{provider_id}/{model_id}",
                        })
                    if models:
                        break
                    await asyncio.sleep(1.0)
                if models:
                    self.available_models = models
                    await self._message_queue.put(Message(
                        "models_update", content={"models": models}
                    ))
                return"""


def main() -> int:
    if not os.path.exists(ADAPTER) and not os.path.exists(ARCHIVE):
        sys.exit("nothing to do: neither %s nor %s exists" % (ADAPTER, ARCHIVE))

    if os.path.exists(ADAPTER):
        with open(ADAPTER, "r", encoding="utf-8", newline="") as fh:
            src = fh.read()
        if ANCHOR in src:
            print("SKIP: already patched: %s" % ADAPTER)
            return 0
        if not os.path.exists(ARCHIVE):
            sys.exit(
                "adapter is unpatched but the archive is gone; "
                "set TM_ARCHIVE to the TermMate.sublime-package"
            )

    stamp = time.strftime("%Y%m%d-%H%M%S")
    os.makedirs(BACKUP_DIR, exist_ok=True)

    if os.path.exists(ADAPTER):
        shutil.copy2(
            ADAPTER, os.path.join(BACKUP_DIR, "opencode_agent-%s.py" % stamp)
        )

    backup_archive = os.path.join(BACKUP_DIR, "TermMate-%s.sublime-package" % stamp)
    shutil.move(ARCHIVE, backup_archive)
    print("archive  -> %s" % backup_archive)

    if os.path.isdir(TARGET):
        shutil.rmtree(TARGET)
    with zipfile.ZipFile(backup_archive) as zf:
        zf.extractall(TARGET)
    print("unpacked -> %s" % TARGET)

    with open(ADAPTER, "r", encoding="utf-8", newline="") as fh:
        src = fh.read()
    nl = "\r\n" if "\r\n" in src else "\n"
    old, new = OLD.replace("\n", nl), NEW.replace("\n", nl)
    hits = src.count(old)
    if hits != 1:
        sys.exit(
            "FAIL: anchor matched %d times (expected 1); the adapter changed, "
            "inspect genfoundry/opencode_agent.py manually" % hits
        )
    src = src.replace(old, new)
    compile(src, ADAPTER, "exec")  # syntax gate before writing
    with open(ADAPTER, "w", encoding="utf-8", newline="") as fh:
        fh.write(src)
    print("OK: patched %s" % ADAPTER)
    print()
    print("Restart Sublime Text, then open 'TermMate: Model'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
