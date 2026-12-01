#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER_PATH="${REPO_ROOT}/mcp/server.py"
SKILL_SRC="${REPO_ROOT}/mcp/skill/SKILL.md"

echo "==> 1/3 Building local SQLite FTS5 index..."
python3 "${REPO_ROOT}/mcp/build_db.py"
chmod +x "${SERVER_PATH}"

echo "==> 2/3 Registering 'ui-catalogue' MCP server & global skill..."
python3 - "${SERVER_PATH}" "${SKILL_SRC}" <<'PY'
import json
import shutil
import sys
from pathlib import Path

server_path = sys.argv[1]
skill_src = Path(sys.argv[2])
home = Path.home()

mcp_entry = {
    "command": "python3",
    "args": [server_path],
}

def upsert_mcp_json(config_path: Path, label: str) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    if config_path.exists():
        raw = config_path.read_text(encoding="utf-8").strip()
        if not raw:
            data = {}
        else:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                print(f"  [!] Skipping {label}: {config_path} is not valid JSON.")
                return
    else:
        data = {}

    if not isinstance(data, dict):
        print(f"  [!] Skipping {label}: unexpected root type in {config_path}.")
        return

    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        print(f"  [!] Skipping {label}: 'mcpServers' is not an object in {config_path}.")
        return

    servers["ui-catalogue"] = mcp_entry
    config_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"  [+] Registered MCP server for {label}: {config_path}")

def install_skill(dest_dir: Path, label: str) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_file = dest_dir / "SKILL.md"
    shutil.copy2(skill_src, dest_file)
    print(f"  [+] Installed global skill for {label}: {dest_file}")

# Antigravity
upsert_mcp_json(home / ".gemini" / "config" / "mcp_config.json", "Antigravity")
install_skill(home / ".gemini" / "config" / "skills" / "ui-reference-designer", "Antigravity")

# Cursor
upsert_mcp_json(home / ".cursor" / "mcp.json", "Cursor")
install_skill(home / ".cursor" / "skills" / "ui-reference-designer", "Cursor")
PY

echo ""
echo "==> 3/3 Xcode Setup (copy into Xcode -> Settings -> Intelligence -> MCP Servers):"
cat <<EOF
{
  "mcpServers": {
    "ui-catalogue": {
      "command": "python3",
      "args": ["${SERVER_PATH}"]
    }
  }
}
EOF
echo ""
echo "Done! Restart Cursor / Antigravity / Xcode if they are already open."
