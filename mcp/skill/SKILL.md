---
name: ui-reference-designer
description: >-
  Act as a senior UX/UI designer using the local `ui-catalogue` MCP server (5,627 UI designs
  and 3,840 captioned real-world app screens). Use whenever designing or building a new screen,
  user flow, page, or UI component (mobile or web) so you can find, visually inspect, and
  recommend matching UI reference screenshots for user confirmation before coding.
---

# UI Reference Designer Workflow

When the user asks to design, redesign, or build a UI screen, flow, or component, follow this
efficient 3-stage UX/UI designer workflow using the `ui-catalogue` MCP server.

## Stage 1: Infer Context from the Current Project

Before searching, quickly infer from the user's request and workspace files:
- **Platform (`mobile` vs `web`):**
  - `mobile`: Swift/SwiftUI (`.xcodeproj`, `Package.swift`), React Native / Expo, Flutter (`pubspec.yaml`), Kotlin/Android, or explicit mobile/iOS/Android mention.
  - `web`: Next.js, Vite, React, Vue, Svelte, Tailwind, HTML/CSS, or desktop/SaaS web app.
- **Theme (`dark`, `light`, or `any`):** Check existing CSS/Tailwind tokens, SwiftUI color assets, or user preference.
- **Scope (`screens` vs `designs`):**
  - Multi-step flows (onboarding, signup/login, OTP verification, checkout, settings, profile) → include `app_screens` (`kind="all"` or `kind="screens"`, plus `get_app_flow`).
  - Specific components or micro-interactions (cards, modals, bottom sheets, buttons, nav bars, pricing, dashboards, landing pages) → emphasize `designs` (`UI Elements`, `Sites`, `Apps & Screenshots`).

## Stage 2: Fast Metadata Filtering (Text Only)

1. Call `search_ui_references` with focused 2–4 word queries and `platform` set accurately (`"mobile"` or `"web"`).
   - Run 1–2 targeted queries (e.g., one for the feature/flow, one for the specific component or industry).
   - If you need exact category/tag names, call `list_ui_taxonomy`.
   - For multi-step real-world flows, call `get_app_flow(app_name=...)` to see the ordered screen sequence.
2. Do **not** load images yet. Shortlist the **3–5 strongest candidates** purely from titles, descriptions, tags, and screen captions.

## Stage 3: Visual Inspection & User Confirmation

1. Call `get_ui_reference(ids=[...], include_images=True)` with your 3–5 shortlisted IDs to visually inspect the still screenshots/poster frames.
2. Evaluate them like a senior UX/UI designer:
   - Visual hierarchy & information density
   - Platform ergonomics (touch targets, bottom sheets, safe areas on mobile vs. keyboard/hover/multi-column layout on web)
   - Alignment with the user's product domain and visual tone
3. Present your **top 2–4 curated picks** to the user for confirmation before writing UI code:
   - Show the visual references (in Antigravity, you can copy shortlisted images to the artifact directory to embed them in a review artifact, or link their local file paths).
   - For each pick, explain **why it works** (layout structure, interaction pattern, what to borrow, and what to adapt).
   - Credit the creator and link `source_url` (for designs) or app name (for app screens).
   - Ask the user which direction (or combination of elements) they want to proceed with.
4. Only start implementing the UI once the user confirms (unless they explicitly asked you to pick the best reference and build immediately).
