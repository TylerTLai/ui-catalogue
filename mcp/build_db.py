#!/usr/bin/env python3
"""Build a local SQLite FTS5 search index (mcp/ui_index.db) from data/*.jsonl."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DB_PATH = Path(__file__).resolve().parent / "ui_index.db"

MOBILE_TAGS = {"iOS", "Android", "Watch", "Mobile"}
WEB_TAGS = {"Web", "Desktop"}


def infer_platform(tags: list[str], section: str) -> str:
    tag_set = set(tags)
    is_mobile = bool(tag_set & MOBILE_TAGS)
    is_web = bool(tag_set & WEB_TAGS)
    if is_mobile and is_web:
        return "both"
    if is_mobile:
        return "mobile"
    if is_web or section == "Sites":
        return "web"
    return "any"


def infer_theme(tags: list[str]) -> str:
    tag_set = set(tags)
    has_dark = "Dark mode" in tag_set
    has_light = "Light mode" in tag_set
    if has_dark and has_light:
        return "both"
    if has_dark:
        return "dark"
    if has_light:
        return "light"
    return "any"


def build_index() -> None:
    t0 = time.time()
    tmp_path = DB_PATH.with_suffix(".db.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    conn = sqlite3.connect(tmp_path)
    cur = conn.cursor()

    cur.executescript(
        """
        PRAGMA journal_mode = OFF;
        PRAGMA synchronous = OFF;

        CREATE TABLE designs (
            id TEXT PRIMARY KEY,
            slug TEXT,
            title TEXT,
            description TEXT,
            section TEXT,
            category TEXT,
            media_type TEXT,
            platform TEXT,
            theme TEXT,
            tags TEXT,
            tags_json TEXT,
            creator_name TEXT,
            creator_url TEXT,
            source_url TEXT,
            pixlpin_url TEXT,
            published TEXT,
            image_path TEXT,
            media_file TEXT,
            width INTEGER,
            height INTEGER
        );

        CREATE INDEX idx_designs_platform ON designs(platform);
        CREATE INDEX idx_designs_section ON designs(section);
        CREATE INDEX idx_designs_category ON designs(category);
        CREATE INDEX idx_designs_theme ON designs(theme);

        CREATE VIRTUAL TABLE designs_fts USING fts5(
            id UNINDEXED,
            title,
            description,
            tags,
            section,
            category,
            creator_name,
            tokenize = 'porter unicode61'
        );

        CREATE TABLE apps (
            id TEXT PRIMARY KEY,
            slug TEXT,
            name TEXT,
            platform TEXT,
            screen_count INTEGER,
            screen_topics TEXT,
            pixlpin_url TEXT
        );

        CREATE INDEX idx_apps_platform ON apps(platform);
        CREATE INDEX idx_apps_name ON apps(name COLLATE NOCASE);

        CREATE TABLE screens (
            id TEXT PRIMARY KEY,
            app_id TEXT,
            app_name TEXT,
            platform TEXT,
            position INTEGER,
            caption TEXT,
            screen_topics TEXT,
            image_path TEXT,
            pixlpin_url TEXT
        );

        CREATE INDEX idx_screens_app_id ON screens(app_id);
        CREATE INDEX idx_screens_platform ON screens(platform);

        CREATE VIRTUAL TABLE screens_fts USING fts5(
            id UNINDEXED,
            app_name,
            caption,
            screen_topics,
            tokenize = 'porter unicode61'
        );
        """
    )

    # 1. Load designs
    design_count = 0
    designs_path = DATA_DIR / "designs.jsonl"
    with designs_path.open("r", encoding="utf-8") as f:
        design_rows = []
        fts_rows = []
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            tags = d.get("tags") or []
            section = d.get("section") or ""
            media = d.get("media") or {}
            creator = d.get("creator") or {}
            image_path = media.get("poster") or media.get("file") or ""
            platform = infer_platform(tags, section)
            theme = infer_theme(tags)
            tags_str = " ".join(tags)

            design_rows.append(
                (
                    d["id"],
                    d.get("slug", ""),
                    d.get("title", ""),
                    d.get("description", ""),
                    section,
                    d.get("category", ""),
                    d.get("type", ""),
                    platform,
                    theme,
                    tags_str,
                    json.dumps(tags, ensure_ascii=False),
                    creator.get("name", ""),
                    creator.get("url", ""),
                    d.get("source_url", ""),
                    d.get("pixlpin_url", ""),
                    d.get("published", ""),
                    image_path,
                    media.get("file", ""),
                    media.get("width") or 0,
                    media.get("height") or 0,
                )
            )
            fts_rows.append(
                (
                    d["id"],
                    d.get("title", ""),
                    d.get("description", ""),
                    tags_str,
                    section,
                    d.get("category", ""),
                    creator.get("name", ""),
                )
            )
            design_count += 1

        cur.executemany(
            "INSERT INTO designs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            design_rows,
        )
        cur.executemany(
            "INSERT INTO designs_fts VALUES (?,?,?,?,?,?,?)",
            fts_rows,
        )

    # 2. Load apps & screens
    app_map: dict[str, dict] = {}
    apps_path = DATA_DIR / "apps.jsonl"
    with apps_path.open("r", encoding="utf-8") as f:
        app_rows = []
        for line in f:
            line = line.strip()
            if not line:
                continue
            a = json.loads(line)
            topics_str = ", ".join(a.get("screen_topics") or [])
            app_map[a["id"]] = {
                "name": a.get("name", ""),
                "platform": a.get("platform", "any"),
                "topics": topics_str,
                "pixlpin_url": a.get("pixlpin_url", ""),
            }
            app_rows.append(
                (
                    a["id"],
                    a.get("slug", ""),
                    a.get("name", ""),
                    a.get("platform", "any"),
                    a.get("screen_count", 0),
                    topics_str,
                    a.get("pixlpin_url", ""),
                )
            )
        cur.executemany("INSERT INTO apps VALUES (?,?,?,?,?,?,?)", app_rows)

    screen_count = 0
    screens_path = DATA_DIR / "screens.jsonl"
    with screens_path.open("r", encoding="utf-8") as f:
        screen_rows = []
        screen_fts_rows = []
        for line in f:
            line = line.strip()
            if not line:
                continue
            s = json.loads(line)
            app_id = s["app_id"]
            pos = int(s.get("position", 0))
            sid = f"screen:{app_id}:{pos}"
            app_info = app_map.get(app_id, {})
            platform = app_info.get("platform", "any")
            topics = app_info.get("topics", "")
            pixlpin_url = app_info.get("pixlpin_url", "")

            screen_rows.append(
                (
                    sid,
                    app_id,
                    s.get("app", app_info.get("name", "")),
                    platform,
                    pos,
                    s.get("caption", ""),
                    topics,
                    s.get("file", ""),
                    pixlpin_url,
                )
            )
            screen_fts_rows.append(
                (
                    sid,
                    s.get("app", app_info.get("name", "")),
                    s.get("caption", ""),
                    topics,
                )
            )
            screen_count += 1

        cur.executemany("INSERT INTO screens VALUES (?,?,?,?,?,?,?,?,?)", screen_rows)
        cur.executemany("INSERT INTO screens_fts VALUES (?,?,?,?)", screen_fts_rows)

    conn.commit()
    conn.close()

    os.replace(tmp_path, DB_PATH)
    size_mb = DB_PATH.stat().st_size / (1024 * 1024)
    print(
        f"Built {DB_PATH} ({size_mb:.2f} MB) with {design_count} designs, "
        f"{len(app_map)} apps, and {screen_count} screens in {time.time() - t0:.2f}s."
    )


if __name__ == "__main__":
    build_index()
