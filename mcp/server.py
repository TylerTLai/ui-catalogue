#!/usr/bin/env python3
"""Zero-dependency MCP server (stdio JSON-RPC 2.0) for the local UI Catalogue."""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

MCP_DIR = Path(__file__).resolve().parent
REPO_ROOT = MCP_DIR.parent
DB_PATH = MCP_DIR / "ui_index.db"
DATA_DIR = REPO_ROOT / "data"

SERVER_INSTRUCTIONS = """\
You have access to the local UI Catalogue MCP server (5,627 curated UI designs + 3,840 captioned real-world app screens across mobile and web).

When the user is designing or building a UI feature, screen, or component, act like a senior UX/UI designer using this 3-stage workflow:
1. INFER CONTEXT FIRST: Determine from the current project whether you are building for mobile (iOS/Android/React Native/Flutter/SwiftUI) or web/desktop, light or dark mode, and what specific feature or screen is being designed.
2. FILTER CHEAPLY (TEXT ONLY): Call `search_ui_references` (passing `platform="mobile"` or `"web"`, `theme`, and focused keywords) and/or `get_app_flow` for multi-step flows (onboarding, auth, checkout, settings). Narrow down to the top 4-6 strongest candidates using titles, descriptions, tags, and screen captions.
3. INSPECT & CURATE FOR CONFIRMATION: Call `get_ui_reference` with 3-5 candidate IDs (`include_images=true`) to visually inspect the still frames. Select the 2-4 best references, ALWAYS display the actual screenshot images visually to the user (never just text titles—embed them directly in chat via Markdown `![Title](file:///abs/path)` or, in Antigravity, pass `copy_to_dir` pointing to the conversation's artifact directory and embed `![Title](/abs/copied/path)` in a user-facing artifact so the user can view every screenshot without leaving the IDE), explain WHY each fits (layout hierarchy, interaction pattern, platform ergonomics), credit creator/source, and ask the user to confirm which direction or elements to adopt before writing UI code.
"""

TOOLS = [
    {
        "name": "search_ui_references",
        "description": (
            "Fast, token-efficient metadata search across 5,627 UI designs and 3,840 captioned "
            "app screens. Returns text metadata only (no images). Always pass `platform` "
            "('mobile' or 'web') when known. Follow up with `get_ui_reference` on the top 3-5 IDs "
            "to visually inspect their screenshots."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Keywords describing the screen, feature, component, or vibe (e.g. 'onboarding carousel', 'pricing table', 'invoice bottom sheet', 'dark fintech dashboard').",
                },
                "platform": {
                    "type": "string",
                    "enum": ["any", "mobile", "web"],
                    "default": "any",
                    "description": "Target platform filter: 'mobile' (iOS/Android/mobile apps), 'web' (web/desktop/sites), or 'any'.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["all", "designs", "screens"],
                    "default": "all",
                    "description": "'designs' for curated UI shots/components/sites, 'screens' for real-world app screen flows, or 'all' for both.",
                },
                "section": {
                    "type": "string",
                    "description": "Optional exact section filter for designs: 'Apps & Screenshots', 'Sites', 'UI Elements', 'Motion', 'Graphic', or 'Ads'.",
                },
                "category": {
                    "type": "string",
                    "description": "Optional category filter for designs (e.g. 'Cards', 'Modals and Dialogs', 'Finance', 'SaaS', 'Navigation Bars').",
                },
                "theme": {
                    "type": "string",
                    "enum": ["any", "dark", "light"],
                    "default": "any",
                    "description": "Optional color theme filter for designs.",
                },
                "tag": {
                    "type": "string",
                    "description": "Optional tag substring filter for designs (e.g. 'Fintech', 'Minimal', 'Drawer', 'iOS').",
                },
                "limit": {
                    "type": "integer",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 25,
                    "description": "Maximum number of results to return (default 10, max 25).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_ui_reference",
        "description": (
            "Fetch full details, attribution, absolute file paths, and (by default) the still "
            "screenshot/poster images for 1 to 6 reference IDs returned by `search_ui_references` "
            "or `get_app_flow`. Use this to visually evaluate shortlisted candidates before "
            "presenting your top picks to the user."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 6,
                    "description": "List of 1-6 IDs (design IDs like '01M8HBZ6EGHWA36XE804049320' or screen IDs like 'screen:<app_id>:<position>').",
                },
                "include_images": {
                    "type": "boolean",
                    "default": True,
                    "description": "Whether to attach base64-encoded still screenshots/posters in the response for visual inspection.",
                },
                "copy_to_dir": {
                    "type": "string",
                    "description": "Optional absolute directory path (e.g. an Antigravity artifact directory) to copy the still images into so they can be embedded visually for the user without sandbox issues.",
                },
            },
            "required": ["ids"],
        },
    },
    {
        "name": "get_app_flow",
        "description": (
            "Retrieve the ordered sequence of captioned screens for a real-world app in the "
            "catalogue (192 apps: 127 mobile, 65 web). Ideal for studying multi-step flows like "
            "onboarding, authentication, checkout, or settings."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "app_name": {
                    "type": "string",
                    "description": "App name or partial name (e.g. 'Duolingo', 'Aave', 'Stripe', 'Airbnb'). Leave empty to list apps matching `platform`.",
                },
                "platform": {
                    "type": "string",
                    "enum": ["any", "mobile", "web"],
                    "default": "any",
                    "description": "Optional platform filter.",
                },
                "limit": {
                    "type": "integer",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Max screens (or apps, when app_name is empty) to return.",
                },
            },
        },
    },
    {
        "name": "list_ui_taxonomy",
        "description": (
            "List available sections, categories, top tags, and dataset counts so you can choose "
            "exact filter values for `search_ui_references`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "section": {
                    "type": "string",
                    "description": "Optional section name to inspect its categories only.",
                }
            },
        },
    },
]

PROMPTS = [
    {
        "name": "ux_ui_reference_review",
        "description": "Act as a UX/UI designer to find, inspect, and recommend UI reference screenshots for the current feature.",
        "arguments": [
            {
                "name": "feature",
                "description": "The screen, flow, or component being designed (e.g. 'mobile onboarding flow', 'SaaS pricing page').",
                "required": True,
            },
            {
                "name": "platform",
                "description": "Target platform: mobile or web.",
                "required": False,
            },
        ],
    }
]


def ensure_db() -> sqlite3.Connection:
    if not DB_PATH.exists():
        import build_db  # type: ignore

        build_db.build_index()
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def build_fts_queries(raw: str) -> tuple[str, str]:
    tokens = re.findall(r"[A-Za-z0-9]+", raw.lower())
    # Deduplicate while preserving order
    seen: set[str] = set()
    clean: list[str] = []
    for tok in tokens:
        if len(tok) < 2 or tok in seen:
            continue
        seen.add(tok)
        clean.append(tok)
    if not clean:
        return "", ""
    and_q = " AND ".join(f'"{t}"*' for t in clean)
    or_q = " OR ".join(f'"{t}"*' for t in clean)
    return and_q, or_q


def search_designs(
    conn: sqlite3.Connection,
    query: str,
    platform: str,
    section: str,
    category: str,
    theme: str,
    tag: str,
    limit: int,
) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []

    if platform == "mobile":
        where.append("d.platform IN ('mobile', 'both')")
    elif platform == "web":
        where.append("d.platform IN ('web', 'both')")

    if section:
        where.append("LOWER(d.section) = LOWER(?)")
        params.append(section)
    if category:
        where.append("LOWER(d.category) LIKE LOWER(?)")
        params.append(f"%{category}%")
    if theme in ("dark", "light"):
        where.append("d.theme IN (?, 'both')")
        params.append(theme)
    if tag:
        where.append("LOWER(d.tags) LIKE LOWER(?)")
        params.append(f"%{tag}%")

    where_sql = (" AND " + " AND ".join(where)) if where else ""
    and_q, or_q = build_fts_queries(query)

    rows: list[sqlite3.Row] = []
    if and_q:
        sql = f"""
            SELECT d.*, bm25(designs_fts, 4.0, 2.0, 3.0, 1.0, 2.0, 0.5) AS score
            FROM designs_fts
            JOIN designs d ON d.id = designs_fts.id
            WHERE designs_fts MATCH ? {where_sql}
            ORDER BY score ASC
            LIMIT ?
        """
        rows = conn.execute(sql, [and_q, *params, limit]).fetchall()
        if len(rows) < min(limit, 4) and or_q != and_q:
            existing = {r["id"] for r in rows}
            extra = conn.execute(sql, [or_q, *params, limit * 2]).fetchall()
            for r in extra:
                if r["id"] not in existing:
                    rows.append(r)
                    existing.add(r["id"])
                    if len(rows) >= limit:
                        break
    else:
        sql = f"""
            SELECT d.*, 0.0 AS score
            FROM designs d
            WHERE 1=1 {where_sql}
            ORDER BY d.published DESC
            LIMIT ?
        """
        rows = conn.execute(sql, [*params, limit]).fetchall()

    results = []
    for r in rows:
        results.append(
            {
                "id": r["id"],
                "kind": "design",
                "title": r["title"],
                "description": r["description"],
                "platform": r["platform"],
                "theme": r["theme"],
                "section": r["section"],
                "category": r["category"],
                "tags": json.loads(r["tags_json"] or "[]"),
                "creator": r["creator_name"],
                "source_url": r["source_url"] or r["creator_url"],
                "image_path": str((REPO_ROOT / r["image_path"]).resolve()) if r["image_path"] else "",
            }
        )
    return results


def search_screens(
    conn: sqlite3.Connection,
    query: str,
    platform: str,
    limit: int,
) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []

    if platform in ("mobile", "web"):
        where.append("s.platform = ?")
        params.append(platform)

    where_sql = (" AND " + " AND ".join(where)) if where else ""
    and_q, or_q = build_fts_queries(query)

    rows: list[sqlite3.Row] = []
    if and_q:
        sql = f"""
            SELECT s.*, bm25(screens_fts, 2.0, 4.0, 2.0) AS score
            FROM screens_fts
            JOIN screens s ON s.id = screens_fts.id
            WHERE screens_fts MATCH ? {where_sql}
            ORDER BY score ASC
            LIMIT ?
        """
        rows = conn.execute(sql, [and_q, *params, limit]).fetchall()
        if len(rows) < min(limit, 4) and or_q != and_q:
            existing = {r["id"] for r in rows}
            extra = conn.execute(sql, [or_q, *params, limit * 2]).fetchall()
            for r in extra:
                if r["id"] not in existing:
                    rows.append(r)
                    existing.add(r["id"])
                    if len(rows) >= limit:
                        break
    else:
        sql = f"""
            SELECT s.*, 0.0 AS score
            FROM screens s
            WHERE 1=1 {where_sql}
            LIMIT ?
        """
        rows = conn.execute(sql, [*params, limit]).fetchall()

    results = []
    for r in rows:
        results.append(
            {
                "id": r["id"],
                "kind": "app_screen",
                "app": r["app_name"],
                "position": r["position"],
                "platform": r["platform"],
                "caption": r["caption"],
                "topics": r["screen_topics"],
                "pixlpin_url": r["pixlpin_url"],
                "image_path": str((REPO_ROOT / r["image_path"]).resolve()) if r["image_path"] else "",
            }
        )
    return results


def handle_search(conn: sqlite3.Connection, args: dict[str, Any]) -> list[dict[str, Any]]:
    query = str(args.get("query") or "").strip()
    platform = str(args.get("platform") or "any").lower()
    kind = str(args.get("kind") or "all").lower()
    section = str(args.get("section") or "").strip()
    category = str(args.get("category") or "").strip()
    theme = str(args.get("theme") or "any").lower()
    tag = str(args.get("tag") or "").strip()
    limit = max(1, min(25, int(args.get("limit") or 10)))

    payload: dict[str, Any] = {
        "query": query,
        "filters": {
            "platform": platform,
            "kind": kind,
            "section": section or None,
            "category": category or None,
            "theme": theme,
            "tag": tag or None,
        },
        "designs": [],
        "app_screens": [],
    }

    if kind == "designs" or section or category or theme != "any" or tag:
        payload["designs"] = search_designs(conn, query, platform, section, category, theme, tag, limit)
        if kind == "all" and not section and not category and theme == "any" and not tag:
            payload["app_screens"] = search_screens(conn, query, platform, max(3, limit // 2))
    elif kind == "screens":
        payload["app_screens"] = search_screens(conn, query, platform, limit)
    else:
        design_lim = max(1, (limit + 1) // 2)
        screen_lim = max(1, limit - design_lim)
        payload["designs"] = search_designs(conn, query, platform, "", "", "any", "", design_lim)
        payload["app_screens"] = search_screens(conn, query, platform, screen_lim)

    payload["total_returned"] = len(payload["designs"]) + len(payload["app_screens"])
    return [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]


def handle_get_reference(conn: sqlite3.Connection, args: dict[str, Any]) -> list[dict[str, Any]]:
    ids = args.get("ids") or []
    if isinstance(ids, str):
        ids = [ids]
    ids = [str(i).strip() for i in ids if str(i).strip()][:6]
    include_images = bool(args.get("include_images", True))
    copy_to_dir_raw = str(args.get("copy_to_dir") or "").strip()
    copy_dir = Path(copy_to_dir_raw).expanduser().resolve() if copy_to_dir_raw else None
    if copy_dir:
        copy_dir.mkdir(parents=True, exist_ok=True)

    blocks: list[dict[str, Any]] = []
    for idx, ref_id in enumerate(ids, start=1):
        if ref_id.startswith("screen:"):
            r = conn.execute("SELECT * FROM screens WHERE id = ?", (ref_id,)).fetchone()
            if not r:
                blocks.append({"type": "text", "text": json.dumps({"id": ref_id, "error": "Not found"})})
                continue
            abs_img = (REPO_ROOT / r["image_path"]).resolve() if r["image_path"] else None
            meta = {
                "id": r["id"],
                "kind": "app_screen",
                "app": r["app_name"],
                "platform": r["platform"],
                "position": r["position"],
                "caption": r["caption"],
                "topics": r["screen_topics"],
                "pixlpin_url": r["pixlpin_url"],
                "image_path": str(abs_img) if abs_img else "",
            }
            slug_hint = re.sub(r"[^a-z0-9]+", "-", f"{r['app_name']}-s{r['position']}".lower()).strip("-")
        else:
            r = conn.execute("SELECT * FROM designs WHERE id = ?", (ref_id,)).fetchone()
            if not r:
                blocks.append({"type": "text", "text": json.dumps({"id": ref_id, "error": "Not found"})})
                continue
            abs_img = (REPO_ROOT / r["image_path"]).resolve() if r["image_path"] else None
            meta = {
                "id": r["id"],
                "kind": "design",
                "title": r["title"],
                "description": r["description"],
                "platform": r["platform"],
                "theme": r["theme"],
                "section": r["section"],
                "category": r["category"],
                "media_type": r["media_type"],
                "tags": json.loads(r["tags_json"] or "[]"),
                "creator": {"name": r["creator_name"], "url": r["creator_url"]},
                "source_url": r["source_url"],
                "pixlpin_url": r["pixlpin_url"],
                "image_path": str(abs_img) if abs_img else "",
                "dimensions": {"width": r["width"], "height": r["height"]},
            }
            slug_hint = re.sub(r"[^a-z0-9]+", "-", (r["slug"] or r["id"]).lower()).strip("-")[:48]

        if copy_dir and abs_img and abs_img.is_file():
            dest = copy_dir / f"ref_{idx}_{slug_hint}{abs_img.suffix}"
            shutil.copy2(abs_img, dest)
            meta["copied_image_path"] = str(dest)

        blocks.append({"type": "text", "text": json.dumps(meta, indent=2, ensure_ascii=False)})

        if include_images and abs_img and abs_img.is_file():
            mime, _ = mimetypes.guess_type(str(abs_img))
            if not mime:
                mime = "image/webp" if abs_img.suffix.lower() == ".webp" else "image/png"
            if mime.startswith("image/"):
                data = abs_img.read_bytes()
                if len(data) <= 4 * 1024 * 1024:
                    blocks.append(
                        {
                            "type": "image",
                            "data": base64.b64encode(data).decode("ascii"),
                            "mimeType": mime,
                        }
                    )
                else:
                    blocks.append(
                        {
                            "type": "text",
                            "text": f"Image omitted (>4MB): {abs_img}",
                        }
                    )

    if not blocks:
        return [{"type": "text", "text": json.dumps({"error": "No valid IDs provided."})}]
    return blocks


def handle_get_app_flow(conn: sqlite3.Connection, args: dict[str, Any]) -> list[dict[str, Any]]:
    app_name = str(args.get("app_name") or "").strip()
    platform = str(args.get("platform") or "any").lower()
    limit = max(1, min(50, int(args.get("limit") or 20)))

    if not app_name:
        where = "WHERE platform = ?" if platform in ("mobile", "web") else ""
        params: list[Any] = [platform] if platform in ("mobile", "web") else []
        rows = conn.execute(
            f"SELECT name, platform, screen_count, screen_topics FROM apps {where} ORDER BY name LIMIT ?",
            [*params, limit],
        ).fetchall()
        return [
            {
                "type": "text",
                "text": json.dumps([dict(r) for r in rows], indent=2, ensure_ascii=False),
            }
        ]

    where = "WHERE LOWER(name) LIKE LOWER(?)"
    params = [f"%{app_name}%"]
    if platform in ("mobile", "web"):
        where += " AND platform = ?"
        params.append(platform)

    app_row = conn.execute(f"SELECT * FROM apps {where} ORDER BY LENGTH(name) ASC LIMIT 1", params).fetchone()
    if not app_row:
        return [{"type": "text", "text": json.dumps({"error": f"No app found matching '{app_name}'"})}]

    screens = conn.execute(
        "SELECT id, position, caption, image_path FROM screens WHERE app_id = ? ORDER BY position ASC LIMIT ?",
        (app_row["id"], limit),
    ).fetchall()

    result = {
        "app": app_row["name"],
        "app_id": app_row["id"],
        "platform": app_row["platform"],
        "screen_count": app_row["screen_count"],
        "screen_topics": app_row["screen_topics"],
        "pixlpin_url": app_row["pixlpin_url"],
        "screens": [
            {
                "id": s["id"],
                "position": s["position"],
                "caption": s["caption"],
                "image_path": str((REPO_ROOT / s["image_path"]).resolve()) if s["image_path"] else "",
            }
            for s in screens
        ],
    }
    return [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}]


def handle_list_taxonomy(args: dict[str, Any]) -> list[dict[str, Any]]:
    section = str(args.get("section") or "").strip()
    taxonomy = json.loads((DATA_DIR / "taxonomy.json").read_text(encoding="utf-8"))
    stats = json.loads((DATA_DIR / "stats.json").read_text(encoding="utf-8"))
    tags = json.loads((DATA_DIR / "tags.json").read_text(encoding="utf-8"))

    if section:
        matched = {k: v for k, v in taxonomy.items() if k.lower() == section.lower()}
        out = {"section": matched or f"Unknown section '{section}'", "available_sections": list(taxonomy.keys())}
    else:
        top_tags = [
            {"tag": k, "count": v["count"]}
            for k, v in sorted(tags.items(), key=lambda kv: kv[1]["count"], reverse=True)[:50]
        ]
        out = {
            "stats": stats,
            "taxonomy": taxonomy,
            "top_50_tags": top_tags,
        }
    return [{"type": "text", "text": json.dumps(out, indent=2, ensure_ascii=False)}]


def send_response(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    conn = ensure_db()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            send_response(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
            )
            continue

        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        # Notifications have no id and must not receive a response
        if req_id is None:
            continue

        try:
            if method == "initialize":
                client_ver = params.get("protocolVersion") or "2024-11-05"
                result = {
                    "protocolVersion": client_ver,
                    "capabilities": {"tools": {}, "prompts": {}},
                    "serverInfo": {"name": "ui-catalogue", "version": "1.0.0"},
                    "instructions": SERVER_INSTRUCTIONS,
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                name = params.get("name")
                arguments = params.get("arguments") or {}
                if name == "search_ui_references":
                    content = handle_search(conn, arguments)
                elif name == "get_ui_reference":
                    content = handle_get_reference(conn, arguments)
                elif name == "get_app_flow":
                    content = handle_get_app_flow(conn, arguments)
                elif name == "list_ui_taxonomy":
                    content = handle_list_taxonomy(arguments)
                else:
                    send_response(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                        }
                    )
                    continue
                result = {"content": content, "isError": False}
            elif method == "prompts/list":
                result = {"prompts": PROMPTS}
            elif method == "prompts/get":
                pname = params.get("name")
                pargs = params.get("arguments") or {}
                if pname != "ux_ui_reference_review":
                    send_response(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32602, "message": f"Unknown prompt: {pname}"},
                        }
                    )
                    continue
                feature = pargs.get("feature", "the current UI feature")
                plat = pargs.get("platform", "auto-detect from workspace")
                result = {
                    "description": "UX/UI Designer reference selection workflow",
                    "messages": [
                        {
                            "role": "user",
                            "content": {
                                "type": "text",
                                "text": (
                                    f"Act as a senior UX/UI designer. Find the best UI reference "
                                    f"screenshots in the ui-catalogue MCP server for: {feature} "
                                    f"(platform: {plat}). Filter via search_ui_references first, "
                                    f"visually inspect the top 4-5 posters via get_ui_reference, "
                                    f"present your top 2-4 picks with UX rationale and attribution, "
                                    f"and wait for my confirmation before writing UI code."
                                ),
                            },
                        }
                    ],
                }
            else:
                send_response(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32601, "message": f"Method not found: {method}"},
                    }
                )
                continue

            send_response({"jsonrpc": "2.0", "id": req_id, "result": result})
        except Exception as exc:
            send_response(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32603, "message": f"Internal error: {exc}"},
                }
            )


if __name__ == "__main__":
    main()
