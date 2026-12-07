#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TermMate upgrade-revert fixes (0.7.0 … 0.10.2): empty model list, no compress.

Two hunks, both still missing as of TermMate 0.10.2:

1. Model-list race.  Symptom: after "TermMate: Start Chat", "TermMate: Model"
   is empty.  OpenCode v2 registers providers asynchronously after its server
   starts, but OpenCodeAgent._fetch_models() fetches /api/model once and never
   retries when it comes back empty, so available_models stays empty.
   Fix: retry the v2 fetch up to five times.
2. Compress permission.  The adapter passes {"*": "ask"} to OpenCode and only
   pre-approves the tools it can answer for itself; "compress" is a plugin
   tool OpenCode has no prompt for, so it is denied mid-turn.
   Fix: permission["compress"] = "allow".

This script:
  1. moves the Package Control archive out of Installed Packages (backup kept;
     skipped when Package Control already did that or you did it by hand)
  2. unpacks it into Packages/TermMate when the adapter is not there yet,
     which Sublime Text prefers over the archive (a Package Control update
     silently reverts both fixes)
  3. applies whichever hunks are missing to genfoundry/opencode_agent.py,
     idempotently, and won't write unless every anchor matches exactly once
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
                # v2 registers providers asynchronously after the server
                # starts, so the first /api/model call can come back empty.
                models = []
                for _attempt in range(5):
                    raw_models = self._unwrap(
                        await self._http("GET", "/api/model")
                    )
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

# Compress is a plugin tool: OpenCode has no prompt it can show for it, so the
# {"*": "ask"} default in _build_env disables it mid-turn.
COMPRESS_OLD = '        inline["permission"] = permission\n'

COMPRESS_NEW = """        # Compress is a plugin tool: OpenCode cannot prompt for it, so the
        # "*": "ask" default above would disable it outright.
        permission["compress"] = "allow"

        inline["permission"] = permission
"""

EDITS = [
    ("model-list retry", ANCHOR, OLD, NEW),
    ("compress permission", 'permission["compress"]', COMPRESS_OLD, COMPRESS_NEW),
]


def move_archive(stamp: str) -> None:
    """The archive outranks Packages/TermMate, so it has to leave the load path."""
    if not os.path.exists(ARCHIVE):
        return
    backup = os.path.join(BACKUP_DIR, "TermMate-%s.sublime-package" % stamp)
    shutil.move(ARCHIVE, backup)
    print("archive  -> %s" % backup)


def main() -> int:
    if not os.path.exists(ADAPTER) and not os.path.exists(ARCHIVE):
        sys.exit("nothing to do: neither %s nor %s exists" % (ADAPTER, ARCHIVE))

    stamp = time.strftime("%Y%m%d-%H%M%S")
    os.makedirs(BACKUP_DIR, exist_ok=True)
    move_archive(stamp)

    if not os.path.exists(ADAPTER):
        archive = os.path.join(BACKUP_DIR, "TermMate-%s.sublime-package" % stamp)
        if os.path.isdir(TARGET):
            shutil.rmtree(TARGET)
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(TARGET)
        print("unpacked -> %s" % TARGET)

    with open(ADAPTER, "r", encoding="utf-8", newline="") as fh:
        src = fh.read()

    pending = [edit for edit in EDITS if edit[1] not in src]
    if not pending:
        print("SKIP: already patched: %s" % ADAPTER)
        return 0

    nl = "\r\n" if "\r\n" in src else "\n"
    for name, _, old, new in pending:
        hits = src.count(old)
        if hits != 1:
            sys.exit(
                "FAIL: %s anchor matched %d times (expected 1); the adapter "
                "changed, inspect genfoundry/opencode_agent.py manually"
                % (name, hits)
            )
        src = src.replace(old, new.replace("\n", nl))
        print("edits    : %s" % name)

    compile(src, ADAPTER, "exec")  # syntax gate before writing
    backup = os.path.join(BACKUP_DIR, "opencode_agent-%s.py" % stamp)
    shutil.copy2(ADAPTER, backup)
    with open(ADAPTER, "w", encoding="utf-8", newline="") as fh:
        fh.write(src)
    print("patched  -> %s" % ADAPTER)
    print("backup   -> %s" % backup)
    print()
    print("Restart Sublime Text, then open 'TermMate: Model'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
