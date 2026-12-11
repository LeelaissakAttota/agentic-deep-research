# ruff: noqa: E501  (inline HTML/CSS templates)
"""Agentic Deep Research dashboard.

Run: ``streamlit run src/deep_research/dashboard/app.py --server.port 8502``. It talks to the
supervised-control API on 127.0.0.1:8711 (DEEP_RESEARCH_CONTROL_TOKEN). Every number shown comes
from that API or from runs saved under ``dashboard_runs/``; nothing is invented.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import streamlit as st

from deep_research.assistant.followup import ask_report, build_chat_gateway
from deep_research.assistant.notes import NotesService
from deep_research.assistant.profile import DEPTHS, UserProfile, load_profile, save_profile
from deep_research.assistant.store import AssistantStore, default_db_path
from deep_research.core.config import Settings
from deep_research.demo import DEMO_BANNER
from deep_research.tools.registry import SOURCE_TOOLS
from deep_research.dashboard.benchmarks import SUITE_LABELS, BenchmarkRow, load_benchmarks
from deep_research.dashboard.trust import (
    default_test_counts_path,
    load_test_counts,
    mask_share_url,
    publication_gate_panel,
    read_system_health,
    render_system_html,
    render_trust_html,
    trace_notice,
    trust_bundle,
)
from deep_research.dashboard.core import (
    APP_TITLE,
    APP_VERSION,
    display_zone,
    live_feed,
    md_safe,
    TERMINAL,
    ControlClient,
    ControlError,
    Prefs,
    RunStore,
    attachment_from_url,
    page_label,
    media_status,
    build_attachment,
    build_header_notifications,
    citations,
    claims,
    fmt_duration,
    duration_seconds,
    entity_graph,
    knowledge,
    knowledge_graph,
    local_time,
    memory_items,
    memory_search,
    memory_status,
    rag_line,
    rag_search,
    merge_runs,
    needs_detail,
    preview_text,
    provider_health,
    report_charts,
    report_of,
    run_stats,
    run_tags,
    shorten,
    source_kind,
    strip_section,
    verdict_label,
    verification_line,
    verification_rows,
    source_rows,
    source_catalog,
    SOURCE_TOOL_ROWS,
    KIND_ICONS,
    SOURCE_FILTERS,
    stage_rows,
    status_badge,
    summary,
    title_of,
    tool_catalog,
    tool_usage_rows,
    filter_runs,
    STEP_HELP,
    STEP_LABEL,
    approval_state_html,
    run_log_bytes,
    DEMO_BADGE,
    HONEST_STATUS_LINE,
    demo_mode_enabled,
    model_policy_line,
    sanitize_text,
    verification_stats,
    token_usage_table,
    AUDIT_LIMITS,
    AUDIT_PAGE_SIZES,
    NOTE_MAX_CHARS,
    approval_rows,
    audit_actions,
    audit_rows,
    build_info,
    build_info_line,
    default_preselect_tools,
    filter_audit,
    paginate,
    ARTIFACT_MIME,
    DEFAULT_SCHEDULE_TZ,
    SCHEDULE_FREQUENCIES,
    SCHEDULE_NAME_MAX,
    SCHEDULE_QUERY_MAX,
    SCHEDULE_WEEKDAYS,
    SCHEDULES_UNAVAILABLE,
    build_schedule_payload,
    schedule_rows,
    schedules_unavailable,
    ARTIFACT_TEXT_TYPES,
    artifact_downloadable,
    artifact_ext,
    artifact_rows,
    artifact_viewable,
    decode_preview,
    filter_artifacts,
    health_report,
    health_table,
    runs_with_reports,
)

_THEMES = {
    "Warm paper": {
        "bg": "#faf5ee",
        "panel": "#fffaf3",
        "panel2": "#f5ebdd",
        "line": "#e6d5bf",
        "text": "#3b2a20",
        "mut": "#8a7360",
        "blue": "#c2593a",
    },
    "Ocean": {
        "bg": "#eef5fa",
        "panel": "#f8fcff",
        "panel2": "#e3f0f8",
        "line": "#c6dcea",
        "text": "#173243",
        "mut": "#5b7c8d",
        "blue": "#1e6fa3",
    },
    "Forest": {
        "bg": "#f0f6ee",
        "panel": "#fbfef9",
        "panel2": "#e5f1e1",
        "line": "#cbe0c5",
        "text": "#24402a",
        "mut": "#68816c",
        "blue": "#2f7d43",
    },
    "Slate": {
        "bg": "#f2f4f7",
        "panel": "#fbfcfe",
        "panel2": "#e8ecf2",
        "line": "#d2d9e3",
        "text": "#26313f",
        "mut": "#6b7888",
        "blue": "#3b5b8c",
    },
}

NAV = [
    ("dashboard", "Dashboard", "▦"),
    ("new", "New Research", "＋"),
    ("researches", "My Researches", "☰"),
    ("reports", "Reports", "📄"),
    ("knowledge", "Knowledge Base", "◈"),
    ("sources", "Sources", "⌘"),
    ("tools", "Tools & Integration", "⚙"),
    ("learning", "Identity & Learning", "✦"),
    ("benchmarks", "Benchmarks", "▤"),
    ("trust", "Trust", "✓"),
    ("audit", "Audit", "⧗"),
    ("artifacts", "Artifacts", "▣"),
    ("schedules", "Schedules", "⏲"),
    ("health", "Health", "♥"),
    ("settings", "Settings", "⚒"),
]
ROOT = Path(os.environ.get("DEEP_RESEARCH_DASHBOARD_DIR") or Path.cwd() / "dashboard_runs")
EXAMPLES = [
    (
        "⚛️",
        "Small modular reactors",
        "Benefits, risks and costs of SMRs",
        "What are the main benefits and risks of small modular nuclear reactors?",
    ),
    (
        "🌾",
        "Climate and agriculture",
        "Impact of climate change on crop yields",
        "How is climate change affecting global crop yields, and which adaptations work best?",
    ),
    (
        "💻",
        "AI in education",
        "Evidence on AI tutors and learning outcomes",
        "What does current evidence say about AI tutoring systems and student learning outcomes?",
    ),
    (
        "🩺",
        "Health and wellness",
        "Health effects of intermittent fasting",
        "What are the proven health benefits and risks of intermittent fasting?",
    ),
]

st.set_page_config(page_title=APP_TITLE, page_icon="🔬", layout="wide", initial_sidebar_state="expanded")

LOGO = (
    "<svg width='30' height='30' viewBox='0 0 32 32' fill='none'><circle cx='16' cy='16' r='3' fill='#c2593a'/>"
    "<ellipse cx='16' cy='16' rx='13' ry='5' stroke='#c2593a' stroke-width='1.6'/>"
    "<ellipse cx='16' cy='16' rx='13' ry='5' stroke='#c2593a' stroke-width='1.6' transform='rotate(60 16 16)'/>"
    "<ellipse cx='16' cy='16' rx='13' ry='5' stroke='#c2593a' stroke-width='1.6' transform='rotate(120 16 16)'/></svg>"
)

CSS = """
<style>
:root { --bg:#faf5ee; --panel:#fffaf3; --panel2:#f5ebdd; --line:#e6d5bf; --text:#3b2a20; --mut:#8a7360; --blue:#c2593a; }
html, body, [data-testid="stAppViewContainer"], [data-testid="stMain"] { background:var(--bg) !important; color:var(--text); }
header[data-testid="stHeader"] { display:none; }
[data-testid="stSidebar"] { background:#f3eadc !important; border-right:1px solid var(--line); top:58px !important; height:calc(100vh - 58px) !important; }
[data-testid="stSidebar"] > div:first-child { padding-top:0; }
[data-testid="stSidebarHeader"], [data-testid="stSidebarCollapseButton"] { display:none; }
[data-testid="stSidebarUserContent"] { padding:14px 12px 16px 12px; }
.block-container { padding:76px 28px 40px 28px !important; max-width:1600px; }
* { overflow-wrap:anywhere; box-sizing:border-box; }
a { text-decoration:none !important; }
.topbar { position:fixed; top:0; left:0; right:0; height:58px; z-index:999990; background:#f3eadc; border-bottom:1px solid var(--line);
          display:flex; align-items:center; gap:12px; padding:0 22px; }
.topbar .t { font-weight:700; font-size:1.08rem; color:var(--text); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; min-width:0; flex:1; }
.topbar .r { display:flex; align-items:center; gap:18px; color:var(--mut); font-size:.8rem; white-space:nowrap; flex:none; }
.on { display:inline-block; width:8px; height:8px; border-radius:50%; background:#22c55e; margin-right:6px; box-shadow:0 0 6px #22c55e; }
.off { display:inline-block; width:8px; height:8px; border-radius:50%; background:#ef4444; margin-right:6px; }
/* Streamlit toggle: keep silver chrome; inner knob/track fill only. */
[data-testid="stToggle"] [data-baseweb="switch"] { background-color:#cbd5e1 !important; }
[data-testid="stToggle"] [data-baseweb="switch"] > div { background-color:#ef4444 !important; }
[data-testid="stToggle"] [data-baseweb="switch"][aria-checked="true"] > div { background-color:#22c55e !important; }
.ico { width:30px; height:30px; border-radius:50%; background:var(--panel2); display:inline-flex; align-items:center; justify-content:center;
       color:var(--text); position:relative; font-size:.9rem; }
.ico .n { position:absolute; top:-4px; right:-4px; background:#ef4444; color:#fff; border-radius:9px; font-size:.6rem; padding:0 5px; }
.nav a { display:flex; align-items:center; gap:10px; padding:9px 12px; border-radius:8px; color:#5c4636 !important; font-size:.88rem; margin-bottom:3px; }
.nav a:hover { background:var(--panel2); }
.nav a.act { background:var(--blue); color:#fff !important; font-weight:600; }
.nav .i { width:18px; text-align:center; opacity:.9; }
.proj { border:1px solid var(--line); background:var(--panel); border-radius:10px; padding:12px; margin-top:22px; font-size:.78rem; color:var(--mut); }
.proj b { color:var(--text); font-size:.82rem; }
.bar { height:6px; background:#ecd9c3; border-radius:4px; overflow:hidden; margin:6px 0 4px 0; }
.bar > div { height:100%; background:linear-gradient(90deg,#c2593a,#d9774f); }
h1.pt { font-size:1.45rem !important; margin:0 0 2px 0 !important; padding:0 !important; color:var(--text); }
.sub { color:var(--mut); margin:0 0 18px 0; font-size:.88rem; }
.panel { border:1px solid var(--line); background:var(--panel); border-radius:12px; padding:16px 18px; margin-bottom:16px; min-width:0; }
.panel h4, .ph { margin:0 0 12px 0; font-size:.98rem; color:var(--text); font-weight:650; display:flex; justify-content:space-between; align-items:center; }
.ph a { font-size:.75rem; color:#d9774f !important; font-weight:500; }
.banner { border:1px solid #e3b49a; background:linear-gradient(110deg,#fbe9da 0%,#fffaf3 60%,#f6dcc8 100%); border-radius:12px;
          padding:20px 22px; display:flex; gap:18px; align-items:center; margin-bottom:16px; min-height:112px; }
.banner .bt { font-size:1.25rem; font-weight:700; color:var(--text); margin-bottom:4px; }
.banner .bs { color:#5c4636; font-size:.86rem; max-width:620px; }
.banner .side { margin-left:auto; border:1px solid #e3b49a; background:#f8ede0; border-radius:10px; padding:12px 14px; width:260px; flex:none; font-size:.78rem; color:var(--mut); }
.btn { display:inline-block; background:var(--blue); color:#fff !important; padding:7px 14px; border-radius:8px; font-size:.8rem; font-weight:600; margin-top:8px; }
.btn.g { background:transparent; border:1px solid var(--line); color:#5c4636 !important; }
.tiles { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:14px; margin-bottom:16px; }
.tile { border:1px solid var(--line); background:var(--panel); border-radius:12px; padding:14px 16px; height:104px; display:flex; gap:14px; align-items:center; min-width:0; }
.tile .tx { min-width:0; flex:1; }
.tile .l { color:var(--mut); font-size:.78rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.tile .v { color:var(--text); font-size:1.6rem; font-weight:750; line-height:1.2; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.tile .s { font-size:.74rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; color:#4ade80; }
.tile .s.m { color:var(--mut); }
.sq { width:42px; height:42px; border-radius:10px; display:flex; align-items:center; justify-content:center; font-size:1.15rem; flex:none; }
.c1 { background:#f6dccd; } .c2 { background:#14532d; } .c3 { background:#7c2d12; } .c4 { background:#4c1d95; } .c5 { background:#164e63; } .c6 { background:#7f1d1d; }
.row { display:flex; gap:12px; align-items:center; padding:10px 4px; border-bottom:1px solid #efe2d0; min-width:0; color:var(--text) !important; }
a.row:hover { background:#f5ebdd; border-radius:8px; }
.row:last-child { border-bottom:none; }
.row .tx { min-width:0; flex:1; }
.row .tt { font-weight:600; font-size:.88rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.row .ts { color:var(--mut); font-size:.75rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.row .rt { text-align:right; flex:none; font-size:.72rem; color:var(--mut); white-space:nowrap; }
.badge { display:inline-block; padding:2px 9px; border-radius:6px; font-size:.7rem; font-weight:650; white-space:nowrap; }
.b-ok { background:#14532d; color:#4ade80; } .b-bad { background:#7f1d1d; color:#fca5a5; } .b-wait { background:#78350f; color:#fbbf24; }
.b-run { background:#f6dccd; color:#a8452a; } .b-off { background:#ecd9c3; color:var(--mut); } .b-soon { background:#3b2a5c; color:#c4b5fd; }
.tag { display:inline-block; padding:1px 8px; border-radius:5px; font-size:.68rem; background:#ecd9c3; color:#5c4636; margin:3px 4px 0 0; white-space:nowrap; }
.grid { display:grid; gap:10px; }
.g2 { grid-template-columns:repeat(2,minmax(0,1fr)); } .g3 { grid-template-columns:repeat(3,minmax(0,1fr)); }
.g4 { grid-template-columns:repeat(4,minmax(0,1fr)); } .g6 { grid-template-columns:repeat(6,minmax(0,1fr)); }
.cap { border:1px solid var(--line); background:var(--panel2); border-radius:10px; padding:10px; min-width:0; min-height:96px; }
.cap .ct { font-weight:600; font-size:.8rem; margin-top:6px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.cap .cn { color:var(--text); font-size:1.35rem; font-weight:750; line-height:1.15; margin-top:4px; }
.cap .cs { color:var(--mut); font-size:.7rem; line-height:1.3; }
.cap.dis { opacity:.55; }
.qa { display:flex; gap:12px; align-items:center; border:1px solid var(--line); background:var(--panel2); border-radius:10px; padding:11px 12px; margin-bottom:9px; color:var(--text) !important; min-width:0; }
.qa.p { background:var(--blue); border-color:var(--blue); }
.qa .tt { font-weight:600; font-size:.85rem; } .qa .ts { font-size:.72rem; color:#5c4636; }
.st-row { display:flex; gap:12px; align-items:center; padding:9px 0; border-bottom:1px solid #efe2d0; min-width:0; }
.dot { width:28px; height:28px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-weight:700; flex:none; }
.d-ok { background:#14532d; color:#4ade80; } .d-wait { background:#78350f; color:#fbbf24; } .d-bad { background:#7f1d1d; color:#fca5a5; }
.d-idle { background:#ecd9c3; color:var(--mut); } .d-run { background:#f6dccd; color:#a8452a; }
.muted { color:var(--mut); font-size:.8rem; }
.cit { color:#a8452a; font-weight:600; white-space:nowrap; flex:none; min-width:2.2em; }
.note { border-left:3px solid var(--blue); background:#f8ede0; padding:10px 14px; border-radius:6px; color:#5c4636; font-size:.84rem; margin:4px 0 14px 0; }
.ellipsis { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.kv { display:flex; justify-content:space-between; gap:12px; padding:9px 0; border-bottom:1px solid #efe2d0; font-size:.85rem; }
.kv span:last-child { color:var(--text); text-align:right; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.kv span:first-child { color:var(--mut); flex:none; }
[data-testid="stVerticalBlockBorderWrapper"] { border-color:var(--line) !important; background:var(--panel); border-radius:12px !important; }
.stTabs [data-baseweb="tab-list"] { gap:6px; }
.stTabs [data-baseweb="tab"] { background:var(--panel2); border-radius:8px; padding:6px 14px; height:auto; }
.stTabs [aria-selected="true"] { background:var(--blue) !important; color:#fff !important; }
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] { display:none; }
[data-testid="stFileUploaderDropzone"] { background:#f8ede0; border:1.5px dashed #e3b49a; }
.ready { display:inline-block; margin-left:8px; padding:1px 8px; border-radius:6px; font-size:.68rem; font-weight:650; background:#14532d; color:#4ade80; }
.st-key-report h1, .st-key-report h2 { font-size:1.2rem !important; } .st-key-report h3 { font-size:1.02rem !important; }
.lucy { display:grid; grid-template-columns:minmax(0,1.1fr) minmax(0,1fr); gap:14px; height:400px; margin-bottom:16px; }
.stack { position:relative; border:1px solid var(--line); background:radial-gradient(circle at 30% 20%,#fbe9da,#faf5ee 70%); border-radius:12px; overflow:hidden; min-width:0; }
.stack .hd, .term .hd { position:absolute; top:0; left:0; right:0; padding:8px 12px; font-size:.72rem; color:var(--mut); background:#fffaf3; z-index:50; display:flex; justify-content:space-between; }
.stack .stage { position:absolute; top:32px; left:0; right:0; bottom:0; }
.stack .empty { position:absolute; inset:0; display:flex; align-items:center; justify-content:center; color:var(--mut); font-size:.85rem; padding:16px; text-align:center; }
.wcard { position:absolute; left:50%; top:50%; width:200px; height:200px; margin:-100px 0 0 -100px; display:flex; flex-direction:column; background:#f4f7ff; color:#111827; border-radius:12px; padding:12px 14px; box-shadow:0 -6px 18px rgba(0,0,0,.45); min-width:0; overflow:hidden; transform:var(--land, none); }
.wcard .bar2 { display:flex; gap:4px; margin-bottom:8px; flex:none; } .wcard .bar2 i { width:8px; height:8px; border-radius:50%; background:#cbd5e1; display:block; }
.wcard .d { font-size:.66rem; color:#c2593a; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; flex:none; }
.wcard .t, .wcard .t a { font-size:.8rem; font-weight:700; color:#111827; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; display:block; min-width:0; flex:none; }
.wcard .s { font-size:.68rem; color:#475569; line-height:1.35; margin-top:8px; display:-webkit-box; -webkit-line-clamp:4; -webkit-box-orient:vertical; overflow:hidden; }
.wcard.new { animation:slidein .45s cubic-bezier(.2,.9,.3,1.2) both; }
@keyframes slidein { from { transform:translate(120%,-30px) rotate(8deg); opacity:0; } to { transform:var(--land, none); opacity:1; } }
.term { position:relative; border:1px solid #14532d; background:#020a05; border-radius:12px; overflow:hidden; min-width:0; }
.term .hd { background:rgba(2,10,5,.9); color:#4ade80; border-bottom:1px solid #14532d; }
.term .body { position:absolute; top:32px; bottom:0; left:0; right:0; overflow:hidden; display:flex; flex-direction:column; justify-content:flex-end; padding:8px 12px;
  font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:.7rem; line-height:1.45; color:#4ade80; }
.term .ln { flex-shrink:0; height:16px; line-height:16px; font-size:11px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; } .term .ln b { color:#86efac; font-weight:600; display:inline-block; width:56px; }
.term .ln.new { animation:typein .35s ease-out both; } @keyframes typein { from { opacity:0; transform:translateY(6px); } to { opacity:1; } }
.term .cur { display:inline-block; width:7px; height:12px; background:#4ade80; animation:blink 1s steps(1) infinite; vertical-align:middle; }
@keyframes blink { 50% { opacity:0; } }

/* --- theme extras --- */
[data-testid="stAppViewContainer"] p,[data-testid="stAppViewContainer"] li,[data-testid="stAppViewContainer"] label,[data-testid="stMarkdownContainer"],h1,h2,h3,h4 { color:#3b2a20; }
.stTabs [data-baseweb="tab"] { color:#5c4636; }
input,textarea,[data-baseweb="select"]>div,[data-baseweb="input"],[data-baseweb="textarea"] { background:#f5ebdd !important; color:#3b2a20 !important; border-color:#e6d5bf !important; }
.stButton button,.stFormSubmitButton button { background:#f5ebdd; color:#3b2a20; border:1px solid #e6d5bf; }
.stButton button[kind="primary"],.stFormSubmitButton button[kind="primary"] { background:#c2593a; border:none; color:#fff; }
.sq[style*="#1d4ed8"] { background:#c2593a !important; }
a[style*="#60a5fa"],.proj a { color:#d9774f !important; }
.c1 { background:#f6dccd; }
.banner .side b,.banner .side strong { color:#3b2a20 !important; }
.qa.p .sq { background:rgba(255,255,255,.22) !important; }

.b-ok,.d-ok { background:#dcfce7; color:#15803d; } .b-bad,.d-bad { background:#fee2e2; color:#b91c1c; }
.b-wait,.d-wait { background:#fef3c7; color:#b45309; } .b-run,.d-run { background:#f6dccd; color:#a8452a; }
.b-soon { background:#ede9fe; color:#6d28d9; } .tile .s { color:#15803d; }
.c2 { background:#dcfce7; } .c3 { background:#ffedd5; } .c4 { background:#ede9fe; } .c5 { background:#cffafe; } .c6 { background:#fee2e2; }
.nav a { color:#5c4636 !important; } .qa .ts { color:#8a7360; } .qa.p .tt,.qa.p .ts { color:#fff; }
.panel,.tile,.banner { box-shadow:0 1px 3px rgba(0,0,0,.06); }
.stack { background:radial-gradient(circle at 30% 20%,#f6dcc8,#f5ebdd 70%); }
/* light-theme polish */
[data-testid="stDownloadButton"] button,[data-testid="stBaseButton-secondary"] { background:#fffaf3 !important; color:#3b2a20 !important; border:1px solid #e6d5bf !important; }
[data-testid="stDownloadButton"] button:hover,.stButton button:hover { border-color:#c2593a !important; color:#c2593a !important; }
[data-testid="stExpander"] details { background:#fffaf3; border:1px solid #e6d5bf !important; border-radius:10px; }
[data-testid="stExpander"] summary { color:#3b2a20; }
[data-testid="stDataFrame"],[data-testid="stTable"] { border:1px solid #e6d5bf; border-radius:8px; }
[data-testid="stTable"] th,.stMarkdown table th { background:#f5ebdd; color:#3b2a20; }
.stMarkdown table td,.stMarkdown table th { border-color:#e6d5bf !important; }
[data-testid="stVegaLiteChart"],[data-testid="stArrowVegaLiteChart"] { background:#fffaf3; border-radius:8px; }
code { background:#f5ebdd !important; color:#a8452a !important; }
[data-testid="stAlert"] { color:#3b2a20; }
.wcard { background:#ffffff; box-shadow:0 6px 18px rgba(59,42,32,.16); border:1px solid rgba(230,213,191,.7); }
.st-key-report a { color:#a8452a; }

.topbar { overflow:visible; }
.topbar .r { overflow:visible; position:relative; }
.ico-wrap { position:relative; display:inline-flex; align-items:center; flex:none; }
.ico-wrap > .ico { cursor:default; }
.ico-wrap:hover > .ico, .ico-wrap:focus-within > .ico { outline:2px solid rgba(109,90,154,.35); outline-offset:1px; }
.pop { display:none; position:absolute; top:calc(100% + 10px); right:0; width:320px; max-width:min(320px,86vw);
       background:#fffaf3; border:1px solid var(--line); border-radius:12px; box-shadow:0 10px 28px rgba(59,42,32,.18);
       z-index:999999; padding:8px 0; max-height:min(70vh,420px); overflow:auto; color:var(--text); white-space:normal; }
.ico-wrap:hover > .pop, .ico-wrap:focus-within > .pop { display:block; }
.pop-h { font-size:.72rem; font-weight:700; letter-spacing:.04em; text-transform:uppercase; color:var(--mut);
         padding:4px 14px 8px 14px; }
.pop a.item, .pop .item { display:block; padding:9px 14px; color:var(--text) !important; border-top:1px solid #efe2d0; }
.pop a.item:hover { background:#f5ebdd; }
.pop .item .it { font-size:.82rem; font-weight:600; line-height:1.3; }
.pop .item .id { font-size:.7rem; color:var(--mut); margin-top:2px; line-height:1.3; }
.pop .empty { padding:12px 14px; color:var(--mut); font-size:.8rem; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)
e = html.escape
Q = st.query_params


@st.cache_resource
def client() -> ControlClient:
    return ControlClient()


@st.cache_data(ttl=60, show_spinner=False)
def cached_build_info() -> dict[str, str]:
    """Research API ``/version`` + checkout commit, refreshed at most once a minute."""
    return build_info()


@st.cache_resource
def rag_service() -> Any:
    """Hybrid RAG service when report RAG is enabled and a free embedder is available, else None (word overlap)."""
    from deep_research.rag.service import build_service

    try:
        return build_service()
    except Exception:  # noqa: BLE001 - never block the dashboard on optional RAG
        return None


store = RunStore(ROOT)
prefs = Prefs(ROOT / "prefs.json", default_mode=Settings().research_mode)
os.environ["DEEP_RESEARCH_DISPLAY_TZ"] = str(prefs.load().get("display_tz") or "Asia/Kolkata")
_theme = _THEMES.get(str(prefs.load().get("theme") or ""), _THEMES["Warm paper"])
st.markdown(
    "<style>:root {" + "".join(f"--{k}:{v};" for k, v in _theme.items()) + "}</style>",
    unsafe_allow_html=True,
)
#: Streamlit re-executes this whole script on every interaction, so this is recomputed each rerun.
DEMO = demo_mode_enabled(prefs)
DEMO_LOCK_HELP = "Locked in Interview / Demo Mode — switch it off in Settings → General"
logger = logging.getLogger("deep_research.dashboard")


def effective_mode() -> str:
    """Active research mode for display/routing.

    Interview / Demo Mode locks controls and masks secrets; it no longer
    silently forces offline. The active mode is always shown in the header.
    """
    return str(prefs.load()["default_mode"])


def safe_error(text: Any, *, clip: int | None = None) -> None:
    """Show an error, redacting secrets/personal paths when Demo Mode is on."""

    message = str(text)
    st.error(sanitize_text(shorten(message, clip) if clip is not None else message, demo_mode=DEMO))


@st.cache_resource
def _assistant_at(path: str) -> AssistantStore:
    return AssistantStore(path)


def assistant() -> AssistantStore:
    """PostgreSQL-backed store for chat history, profile, notes and reminders."""
    return _assistant_at(str(default_db_path(Settings().memory_dir)))


notes = NotesService(assistant())


def api_ok() -> bool:
    try:
        client().health()
        return True
    except ControlError:
        return False


def link(page: str, **extra: str) -> str:
    q = f"?page={page}" + "".join(f"&{k}={quote(v)}" for k, v in extra.items())
    return q


def go(page: str, **extra: str) -> None:
    Q.clear()
    Q.update({"page": page, **extra})
    st.rerun()


def fetch(run_id: str) -> dict[str, Any] | None:
    try:
        run = client().get_run(run_id)
    except ControlError:
        return store.get(run_id)
    store.save(run)
    return run


def all_runs() -> list[dict[str, Any]]:
    try:
        live = client().list_runs()
    except ControlError:
        live = []
    runs = merge_runs(live, store.list())
    out = []
    for r in runs:
        if needs_detail(r):
            r = fetch(str(r["run_id"])) or r
        out.append(r)
    return out


def act(fn: Any) -> None:
    try:
        fn()
    except (ControlError, ValueError, KeyError) as exc:
        safe_error(exc)
        return
    time.sleep(0.3)
    st.rerun()


def head(title: str, sub: str) -> None:
    st.markdown(f"<h1 class='pt'>{e(title)}</h1><p class='sub'>{e(sub)}</p>", unsafe_allow_html=True)


def tiles(items: list[tuple[str, str, str, str, str, bool]]) -> None:
    body = "".join(
        f"<div class='tile'><div class='sq {c}'>{i}</div><div class='tx'><div class='l'>{e(lab)}</div>"
        f"<div class='v' title='{e(v)}'>{e(v)}</div><div class='s{'' if good else ' m'}' title='{e(s)}'>{e(s)}</div></div></div>"
        for i, c, lab, v, s, good in items
    )
    st.markdown(f"<div class='tiles'>{body}</div>", unsafe_allow_html=True)


def badge(status: Any) -> str:
    label, cls = status_badge(status)
    return f"<span class='badge {cls}'>{e(label)}</span>"


def run_icon(run: dict[str, Any]) -> str:
    kinds = {str(a.get("kind")) for a in (run.get("params") or {}).get("attachments") or [] if isinstance(a, dict)}
    if "image" in kinds:
        return "<div class='sq c4'>🖼️</div>"
    if kinds & {"pdf", "document"}:
        return "<div class='sq c3'>📄</div>"
    return "<div class='sq c5'>🌐</div>" if (run.get("params") or {}).get("mode") == "live" else "<div class='sq c1'>🔬</div>"


def run_row(r: dict[str, Any], *, tags: bool = False) -> str:
    view = "report" if r.get("status") == "completed" else "live"
    tg = "".join(f"<span class='tag'>{e(t)}</span>" for t in run_tags(r)) if tags else ""
    sub = tg or e(" · ".join(run_tags(r)))
    return (
        f"<a class='row' target='_self' href='{link('researches', run=str(r['run_id']), view=view)}'>{run_icon(r)}"
        f"<div class='tx'><div class='tt' title='{e(title_of(r))}'>{e(title_of(r))}</div>"
        f"<div class='ts'>{sub}</div></div><div class='rt'>{badge(r.get('status'))}<br>"
        f"{e(local_time(r.get('created_at')))}</div></a>"
    )


def dot_class(state: str) -> str:
    return {
        "succeeded": "d-ok",
        "approved": "d-ok",
        "pending_approval": "d-wait",
        "running": "d-run",
        "failed": "d-bad",
        "rejected": "d-bad",
    }.get(state, "d-idle")


# ----- chrome: header + sidebar ------------------------------------------------------------------
ok = api_ok()
runs_cache = all_runs()
ack_ver = str(Q.get("ack_version") or "").strip()
if ack_ver:
    prefs.save(last_seen_version=ack_ver)
pref_now = prefs.load()
waiting_runs = [r for r in runs_cache if r.get("status") not in TERMINAL and r.get("pending_approvals")]
try:
    rem_items = notes.upcoming(8)
except Exception:  # noqa: BLE001 - never break the topbar
    rem_items = []
try:
    note_items = notes.list_notes()
except Exception:  # noqa: BLE001
    note_items = []
notif_items = build_header_notifications(
    reminders=rem_items,
    notes=note_items,
    version=APP_VERSION,
    last_seen_version=str(pref_now.get("last_seen_version") or ""),
    waiting_runs=waiting_runs,
)
n_count = len(notif_items)


def _notif_html(items: list[dict[str, str]]) -> str:
    if not items:
        return "<div class='empty'>No notifications</div>"
    rows = []
    for it in items:
        body = f"<div class='it'>{e(it['title'])}</div><div class='id'>{e(it['detail'])}</div>"
        href = it.get("href") or ""
        if href:
            rows.append(f"<a class='item' target='_self' href='{e(href)}'>{body}</a>")
        else:
            rows.append(f"<div class='item'>{body}</div>")
    return "".join(rows)


demo_html = f"<span class='badge b-wait'>🎤 {e(DEMO_BADGE)}</span>" if DEMO else ""
active_mode = effective_mode()
mode_label = "OFFLINE DEMO" if active_mode == "offline" else "LIVE"
mode_html = (
    f"<span class='badge {'b-off' if active_mode == 'offline' else 'b-ok'}'>"
    f"Research: {e(active_mode)} ({'synthetic demo' if active_mode == 'offline' else 'real web'})</span>"
    f"<span class='badge {'b-off' if active_mode == 'offline' else 'b-ok'}'>{mode_label}</span>"
)
now = datetime.now().astimezone(display_zone())
zone = "IST" if (now.utcoffset() or 0) and now.utcoffset().total_seconds() == 19800 else now.tzname()  # type: ignore[union-attr]
st.markdown(
    f"<div class='topbar'>{LOGO}<div class='t'>{e(APP_TITLE)}</div><div class='r'>"
    f"<span><span class='{'on' if ok else 'off'}'></span>{'System Online' if ok else 'Control API offline'}</span>"
    f"{demo_html}{mode_html}"
    f"<span>{now:%b %d, %Y · %H:%M} {e(zone or '')}</span>"
    f"<div class='ico-wrap' tabindex='0' aria-label='Notifications'>"
    f"<div class='ico' title='Notifications'>🔔"
    f"{f'<span class=n>{n_count}</span>' if n_count else ''}</div>"
    f"<div class='pop' role='menu'><div class='pop-h'>Notifications</div>{_notif_html(notif_items)}</div></div>"
    f"</div></div>",
    unsafe_allow_html=True,
)

page = Q.get("page", "dashboard")
if page not in {k for k, _, _ in NAV}:
    page = "dashboard"
with st.sidebar:
    st.markdown(
        "<div class='nav'>"
        + "".join(
            f"<a target='_self' class='{'act' if k == page else ''}' href='{link(k)}'><span class='i'>{i}</span>{e(lab)}</a>"
            for k, lab, i in NAV
        )
        + "</div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<div class='muted' style='margin-top:14px;font-size:.78rem' title='{e(cached_build_info()['source'])}'>"
        f"ⓘ {e(build_info_line(cached_build_info()))}</div>",
        unsafe_allow_html=True,
    )


# ----- Agent Identity & Learning -------------------------------------------------------------------
def _learning_store() -> Any:
    from deep_research.learning import LessonStore

    s = Settings()
    return LessonStore(Path(s.memory_dir) / "learning.db", max_lessons=s.self_improvement_max_lessons)


def page_learning() -> None:  # noqa: C901 - one screen of layout
    from deep_research.learning import load_identity

    head("Agent Identity & Learning", "Who the agent is, what it has learned from past runs, and whether it is getting better.")
    ident, s = load_identity(), Settings()
    store = _learning_store()
    lessons, tools, runs = store.all_lessons(), store.tool_stats(), store.runs()
    done = [r for r in runs if r["metrics"].get("status", "completed") == "completed"]  # failed runs would skew the average
    before = [r["score"] for r in done if not r["lessons_applied"]]
    after = [r["score"] for r in done if r["lessons_applied"]]

    def avg(xs: list[float]) -> str:
        return f"{sum(xs) / len(xs):.0f}" if xs else "–"

    tiles(
        [
            ("✦", "c1", "Identity version", f"v{ident.version}", "core values are human-owned", True),
            (
                "💡",
                "c2",
                "Learned lessons",
                str(sum(x.enabled for x in lessons)),
                f"{len(lessons)} stored · max {s.self_improvement_max_lessons}",
                True,
            ),
            (
                "📈",
                "c3",
                "Avg score before → after",
                f"{avg(before)} → {avg(after)}",
                f"completed runs without vs with lessons · {len(runs) - len(done)} failed excluded",
                True,
            ),
            ("⚙", "c4", "Self-improvement", "On" if s.self_improvement else "Off", "DEEP_RESEARCH_SELF_IMPROVEMENT", s.self_improvement),
        ]
    )
    left, right = st.columns([1, 1.4], gap="medium")
    with left:
        st.markdown(
            f"<div class='panel'><div class='ph'>Identity <span class='muted'>v{e(ident.version)} · core {e(ident.core_hash)}</span></div>"
            f"<div style='display:flex;gap:10px;align-items:center'><div class='sq c1' style='width:40px;height:40px'>🔬</div>"
            f"<div><b>{e(ident.name)}</b><div class='muted'>{e(ident.role)}</div></div></div>"
            f"<div style='margin-top:8px'>{e(ident.mission)}</div><div class='ph' style='margin-top:10px'>Principles</div>"
            + "".join(f"<div style='margin:4px 0'>• {e(v)}</div>" for v in ident.values)
            + f"<div class='muted' style='margin-top:8px'>Style: {e(ident.style)}</div>"
            + "<div class='ph' style='margin-top:10px'>Identity changelog</div>"
            + "".join(
                f"<div class='kv'><span>v{e(c.get('version', ''))} · {e(c.get('date', ''))}</span>"
                f"<span title='{e(c.get('change', ''))}'>{e(c.get('change', ''))}</span></div>"
                for c in ident.changelog
            )
            + "</div>",
            unsafe_allow_html=True,
        )
        with st.container(border=True):
            st.markdown("<div class='ph'>Tool reliability</div>", unsafe_allow_html=True)
            if tools:
                st.dataframe(
                    [
                        {
                            "tool": t["tool"],
                            "calls": t["calls"],
                            "success %": round(100 * t["success_rate"]),
                            "avg latency ms": round(t["avg_latency_ms"]),
                            "last error": t["last_error"] or "",
                        }
                        for t in tools
                    ],
                    hide_index=True,
                    width="stretch",
                )
            else:
                st.markdown("<div class='muted'>No tool calls recorded yet.</div>", unsafe_allow_html=True)
            st.markdown(
                "<div class='muted'>Tools are ranked by smoothed success rate, then latency; a tool under 25% "
                "success after 3+ calls is skipped.</div>",
                unsafe_allow_html=True,
            )
    with right:
        with st.container(border=True):
            st.markdown("<div class='ph'>Improvement across runs <span class='muted'>run score 0-100</span></div>", unsafe_allow_html=True)
            if runs:
                st.line_chart(
                    {"run": [i for i, r in enumerate(runs, start=1) if r in done], "score": [r["score"] for r in done]},
                    x="run",
                    y="score",
                    color="#c2593a",
                    height=220,
                )
                st.markdown(
                    "<div class='muted'>"
                    + " · ".join(
                        (
                            f"#{i}: failed ({e(r['metrics'].get('failure_reason') or 'not scored')})"
                            if r["metrics"].get("status", "completed") != "completed"
                            else f"#{i}: {r['score']:.0f} ({r['lessons_applied']} lesson{'s' if r['lessons_applied'] != 1 else ''} used)"
                        )
                        for i, r in enumerate(runs[-8:], start=max(1, len(runs) - 7))
                    )
                    + "</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    "<div class='muted'>No scored runs yet. Every finished run is scored and reflected on.</div>", unsafe_allow_html=True
                )
        with st.container(border=True):
            st.markdown(f"<div class='ph'>Learned lessons ({len(lessons)})</div>", unsafe_allow_html=True)
            if not lessons:
                st.markdown("<div class='muted'>No lessons yet. They appear after the first run.</div>", unsafe_allow_html=True)
            for x in lessons:
                a, b, c = st.columns([5, 1.1, 0.7], vertical_alignment="center")
                a.markdown(
                    f"<div style='min-width:0'><b>{e(x.text)}</b><div class='muted'>{e(x.topic)} · confidence "
                    f"{store.effective_confidence(x):.2f} · used {x.usage_count}× · {e(x.source)}</div>"
                    f"<div class='muted ellipsis' title='{e(x.evidence)}'>evidence: {e(x.evidence)}</div></div>",
                    unsafe_allow_html=True,
                )
                on = b.toggle("On", value=x.enabled, key=f"lesson-on-{x.id}", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None)
                if on != x.enabled:
                    store.set_enabled(x.id, on)
                    st.rerun()
                if c.button("🗑", key=f"lesson-del-{x.id}", help=(DEMO_LOCK_HELP if DEMO else "Delete this lesson"), disabled=DEMO):
                    store.delete(x.id)
                    st.rerun()


# ----- Dashboard -----------------------------------------------------------------------------------
def page_dashboard() -> None:
    runs = runs_cache
    s = summary(runs)
    keys = keys_or_none()
    policy = model_policy_line(Settings(), keys, ok)
    st.markdown(
        f"<div class='banner'><div class='sq c1' style='width:64px;height:64px;font-size:1.8rem'>🔭</div><div>"
        f"<div class='bt'>Welcome to Agentic Deep Research</div><div class='bs'>Plan, search, read PDFs and images, "
        f"and get cited reports. Every step can wait for your approval. {e(policy)}</div>"
        f"<a class='btn' target='_self' href='{link('new')}'>＋ Start new research</a></div>"
        f"<div class='side'><b style='color:#3b2a20'>Supervised control</b><br>Control API "
        f"{'online on :8711' if ok else 'offline'}<br>{s['awaiting']} run{'s' if s['awaiting'] != 1 else ''} waiting for approval<br>"
        f"{e(HONEST_STATUS_LINE)}</div></div>",
        unsafe_allow_html=True,
    )
    if DEMO:
        st.markdown(
            f"<div class='note'>🎤 <b>{e(DEMO_BADGE)}</b> · active research mode: "
            f"<b>{e(effective_mode())}</b>; risky controls are disabled and "
            "tokens / personal paths are masked.</div>",
            unsafe_allow_html=True,
        )
    tiles(
        [
            ("📊", "c1", "Total Researches", str(s["total"]), f"{s['failed']} failed or stopped", False),
            ("✅", "c2", "Completed", str(s["completed"]), f"{s['success_rate']} success rate", s["completed"] > 0),
            ("⏳", "c3", "In Progress", str(s["active"]), f"{s['awaiting']} waiting for approval", False),
            ("⏱️", "c4", "Avg. Completion Time", s["avg"], f"across {s['timed']} completed run{'s' if s['timed'] != 1 else ''}", False),
        ]
    )
    st.markdown(render_system_html(read_system_health(), load_test_counts(default_test_counts_path(ROOT))), unsafe_allow_html=True)
    left, right = st.columns([1.35, 1], gap="medium")
    with left:
        rows = (
            "".join(run_row(r) for r in runs[: prefs.load()["list_limit"]])
            or "<div class='muted'>No researches yet. Start one from New Research.</div>"
        )
        st.markdown(
            f"<div class='panel'><div class='ph'>Recent Researches <a target='_self' href='{link('researches')}'>"
            f"View all →</a></div>{rows}</div>",
            unsafe_allow_html=True,
        )
        kb = knowledge(runs)
        types = [
            ("🌐", "c1", "Web", str(kb["web"]), "cited pages from saved runs"),
            ("📄", "c3", "Documents", str(kb["documents"]), "PDFs / docs uploaded"),
            ("🖼️", "c4", "Images", str(kb["images"]), "images uploaded"),
            ("🎬", "c6", "Audio / Video", str(kb["videos"]), "media attachments"),
        ]
        cells = "".join(
            f"<div class='cap'><div class='sq {c}' style='width:32px;height:32px'>{i}</div>"
            f"<div class='ct'>{e(n)}</div><div class='cn'>{e(v)}</div>"
            f"<div class='cs'>{e(d)}</div></div>"
            for i, c, n, v, d in types
        )
        st.markdown(
            f"<div class='panel'><div class='ph'>Recent Sources <a target='_self' href='{link('sources')}'>View all →</a></div>"
            f"<div class='muted' style='margin:0 0 8px 0'>Counts by source type across your saved researches "
            f"(not a list of example URLs).</div>"
            f"<div class='grid g4'>{cells}</div></div>",
            unsafe_allow_html=True,
        )
    with right:
        reminders_panel()
        catalog = tool_catalog(Settings(), keys, effective_mode(), prefs.load().get("enabled_tools") or None)
        try:
            stats = _learning_store().tool_stats()
        except Exception:
            stats = []
        usage_rows = tool_usage_rows(catalog, stats)
        cells = "".join(
            f"<div class='cap{' dis' if t['state'] in ('coming soon', 'not installed', 'disabled') else ''}'>"
            f"<div class='sq c1' style='width:32px;height:32px'>{t['icon']}</div>"
            f"<div class='ct' title='{e(t['name'])}'>{e(t['name'])}</div>"
            f"<div class='cn' title='{e(t['usage'])}'>{t['calls']}</div>"
            f"<div class='cs' title='{e(t['detail'])}'>{e(t['usage'])}</div></div>"
            for t in usage_rows
        )
        st.markdown(
            f"<div class='panel'><div class='ph'>Tool usage <a target='_self' href='{link('tools')}'>Details →</a></div>"
            f"<div class='muted' style='margin:0 0 8px 0'>How many times each tool was used in recorded runs "
            f"(0 means not used yet).</div>"
            f"<div class='grid g3'>{cells}</div></div>",
            unsafe_allow_html=True,
        )


def reminders_panel(limit: int = 5) -> None:
    """Upcoming local reminders (overdue first). Nothing is sent anywhere."""
    items = notes.upcoming(limit)
    rows = (
        "".join(
            f"<div class='st-row'><div style='min-width:0;flex:1'>{e(r['text'])}"
            + (f" <a target='_self' href='{link('researches', run=r['run_id'], view='report')}'>report →</a>" if r.get("run_id") else "")
            + f"</div><span class='badge {'b-off' if r['overdue'] else 'b-ok'}'>{e(('overdue · ' if r['overdue'] else '') + local_time(r['due']))}</span></div>"
            for r in items
        )
        or "<div class='muted'>No upcoming reminders. Add one from a report or Settings → Reminders.</div>"
    )
    st.markdown(
        f"<div class='panel'><div class='ph'>Upcoming Reminders <a target='_self' href='{link('settings', tab='reminders')}'>"
        f"Manage →</a></div>{rows}</div>",
        unsafe_allow_html=True,
    )


def keys_or_none() -> dict[str, Any] | None:
    try:
        return client().keys() if ok else None
    except ControlError:
        return None


# ----- New Research (+ live run / report views) ---------------------------------------------------
def saved_step_approval() -> bool:
    """The saved "Step-by-step approval" setting from the control API (OFF when the API is offline)."""
    try:
        return bool(client().settings().get("approval_mode", False)) if ok else False
    except ControlError:
        return False


def _use_example(full: str) -> None:
    """Button callback: runs before widgets are rebuilt, so setting the q text area is allowed."""
    st.session_state["q"] = full


def _file_kind_label(name: str) -> tuple[str, str]:
    """Icon + label from filename extension (UI only)."""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in {"pdf", "docx", "pptx", "txt", "md", "markdown"}:
        return "📄", "Document"
    if ext in {"png", "jpg", "jpeg", "webp", "gif"}:
        return "🖼️", "Image"
    if ext in {"mp3", "wav", "m4a", "ogg", "flac"}:
        return "🎵", "Audio"
    if ext in {"mp4", "webm", "mov", "mkv"}:
        return "🎥", "Video"
    return "📎", "File"


_ALL_UPLOAD_TYPES = [
    "pdf",
    "docx",
    "pptx",
    "txt",
    "md",
    "png",
    "jpg",
    "jpeg",
    "webp",
    "gif",
    "mp3",
    "wav",
    "m4a",
    "ogg",
    "flac",
    "mp4",
    "webm",
    "mov",
    "mkv",
]


def _attach_files_ui(media_ready: bool) -> list[Any]:
    """Single mixed-format drop zone for Pre-select. Returns uploaded files."""
    st.markdown("<div class='ph' style='margin-top:12px'>📎 Attach Files (optional)</div>", unsafe_allow_html=True)
    files = st.file_uploader(
        "Drop files here or click to browse.  PDF · DOCX · PPTX · TXT · MD  ·  PNG · JPG · WEBP · GIF  ·  "
        "MP3 · WAV · MP4 · MOV · MKV.  Multiple files · 20MB each.",
        type=_ALL_UPLOAD_TYPES,
        accept_multiple_files=True,
        key="preselect_files",
    )
    names = [getattr(f, "name", "") for f in (files or [])]
    if any(_file_kind_label(n)[1] in {"Audio", "Video"} for n in names) and not media_ready:
        st.warning("⚠️ Media extras not installed")
    if files:
        rows = "".join(
            f"<div class='row'><div class='tx'><div class='tt'>{e(_file_kind_label(f.name)[0])} {e(f.name)}"
            f" — {e(_file_kind_label(f.name)[1])}</div></div>"
            f"<span class='ready'>Ready for analysis</span></div>"
            for f in files
        )
        st.markdown(rows, unsafe_allow_html=True)
    return list(files or [])


_APPROVAL_MODES = (
    "🔵 Pre-select",
    "🟡 Step-by-step",
    "🟢 Auto",
)
_APPROVAL_HELP = {
    "🔵 Pre-select": "A dialog opens to choose which public-source tools this run may use; upload your files, then it runs without stage approvals.",
    "🟡 Step-by-step": "Approve each research step while it is running. You control every agent decision in real time.",
    "🟢 Auto": "Fully autonomous. The system plans, searches, verifies and reports without interruption.",
}
_APPROVAL_BY_QUERY = {"pre": "🔵 Pre-select", "step": "🟡 Step-by-step", "auto": "🟢 Auto"}


def _approval_changed() -> None:
    """Open the tool picker as soon as Pre-select is chosen."""
    if str(st.session_state.get("approval_choice", "")).startswith("🔵"):
        st.session_state.open_preselect_dialog = True


@st.dialog("🔵 Pre-select — sources & tools")
def _preselect_dialog() -> None:
    st.markdown(
        "Choose the public-source tools this run may use. Unchecked tools are disabled **for this run only** "
        "(the global settings are untouched). Your question, files and live/offline mode stay as selected."
    )
    defaults = list(st.session_state.get("preselect_tools") or [tool for tool, *_ in SOURCE_TOOL_ROWS])
    chosen: list[str] = []
    for tool_id, name, detail, icon, _label in SOURCE_TOOL_ROWS:
        if st.checkbox(f"{icon} {name}", value=tool_id in defaults, help=detail, key=f"ps_{tool_id}"):
            chosen.append(tool_id)
    st.caption("Step-by-step approval is unchanged: you still approve every stage in the live-run view.")
    confirm_col, cancel_col = st.columns([1, 1])
    if confirm_col.button("Confirm selection", type="primary", width="stretch"):
        st.session_state.preselect_tools = chosen
        st.session_state.open_preselect_dialog = False
        st.rerun()
    if cancel_col.button("Cancel", width="stretch"):
        st.session_state.open_preselect_dialog = False
        st.rerun()


def page_new() -> None:  # noqa: C901 - single form with mutually exclusive approval modes
    head("New Research", "Start a new research project. Ask a question, or link a web page or file.")
    media = media_status()
    left, right = st.columns([1.6, 1], gap="medium")
    with left, st.container(border=True):
        q = st.text_area(
            "💬 What would you like to research?",
            key="q",
            height=120,
            placeholder="What would you like to research? Be specific for better results…",
        )
        url = st.text_input("🔗 Web page or file link", placeholder="https://example.org/article  or  …/report.pdf")
        st.markdown(
            "<div class='muted'>Web pages are read as a cited primary source (needs Web Search on). "
            "PDF, DOCX, PPTX, TXT/MD and image links are downloaded and attached. Only public addresses "
            "are allowed. YouTube links are analysed as video (captions first, then local "
            f"transcription): {e(media['line'])}.</div>",
            unsafe_allow_html=True,
        )
        web = effective_mode() == "live"
        files: list[Any] = _attach_files_ui(bool(media["ready"]))
        st.markdown("<div class='ph' style='margin-top:12px'>Research Approval Mode</div>", unsafe_allow_html=True)
        if "approval_choice" not in st.session_state:
            raw = str(st.query_params.get("approval") or "auto").lower()
            st.session_state.approval_choice = _APPROVAL_BY_QUERY.get(raw, "🟢 Auto")
        if "preselect_tools" not in st.session_state:
            # Settings → General "Enabled source tools" is the starting selection of the Pre-select picker.
            st.session_state.preselect_tools = default_preselect_tools(prefs.load().get("enabled_tools"))
        choice = st.radio(
            "Research Approval Mode",
            list(_APPROVAL_MODES),
            horizontal=True,
            label_visibility="collapsed",
            key="approval_choice",
            on_change=_approval_changed,
        )
        if choice.startswith("🔵") and st.session_state.get("open_preselect_dialog"):
            _preselect_dialog()
        st.markdown(f"<div class='muted'>{e(_APPROVAL_HELP[choice])}</div>", unsafe_allow_html=True)
        step = choice.startswith("🟡")
        start = st.button("Start Research  →", type="primary", width="stretch")
        if start:
            if not str(q).strip():
                st.error("Please type a research question.")
                return
            try:
                atts = [build_attachment(f.name, f.getvalue()) for f in files]
                if url.strip():
                    atts.append(attachment_from_url(url))
                    if atts[-1]["kind"] == "media" and not media["ready"]:
                        raise ValueError(f"Audio/video analysis is not available: {media['line']}.")
                    if atts[-1]["kind"] == "url" and not web:
                        raise ValueError("Reading a web page needs Web Search on (live mode).")
                run = client().create_run(
                    str(q).strip(),
                    mode="live" if web else "offline",
                    attachments=atts,
                    approval_mode=bool(step),
                    source_tools=(list(st.session_state.get("preselect_tools") or []) if choice.startswith("🔵") else None),
                )
            except (ValueError, ControlError) as exc:
                safe_error(exc)
                return
            store.save(run)
            go("new", run=str(run["run_id"]), view="live")
    with right:
        st.markdown("<div class='ph' style='margin-top:4px'>Example Research Ideas</div>", unsafe_allow_html=True)
        for i, (ic, t, s, full) in enumerate(EXAMPLES):
            st.button(f"{ic}  {t}", key=f"ex{i}", help=s, width="stretch", on_click=_use_example, args=(full,))
        active = [r for r in runs_cache if r.get("status") not in TERMINAL]
        rows = "".join(run_row(r) for r in active[:3]) or "<div class='muted'>No run in progress.</div>"
        st.markdown(
            f"<div class='panel' style='margin-top:10px'><div class='ph'>Runs in progress</div>{rows}</div>", unsafe_allow_html=True
        )
    st.markdown(
        "<div class='note'><b>Step-by-step mode:</b> the run pauses before every stage (Plan, Research, Analyze, "
        "Evaluate, Report). You see what it will do and press <b>Approve</b> or <b>Reject</b>.</div>",
        unsafe_allow_html=True,
    )


@st.fragment(run_every=2)
def live_view(run_id: str) -> None:  # noqa: C901 - one screen of layout
    run = fetch(run_id) or {}
    status = str(run.get("status", ""))
    st.markdown(f"<a class='btn g' target='_self' href='{link('researches')}'>← My Researches</a>", unsafe_allow_html=True)
    head(f"Live Run · {run_id[:8]}", title_of(run))
    s = run_stats(run)
    pending = len(run.get("pending_approvals") or [])
    short = {"waiting_approval": "Awaiting", "completed": "Completed"}.get(status, s["status"])
    tiles(
        [
            ("📌", "c1", "Status", short, "waiting for you" if pending else ("finished" if status in TERMINAL else "working"), False),
            ("🧩", "c5", "Steps", s["steps"], f"{pending} awaiting approval", False),
            ("⚡", "c3", "Calls used", s["calls"], "tool + model calls", False),
            ("⏱️", "c4", "Elapsed", fmt_duration(duration_seconds(run)), "wall-clock time", False),
        ]
    )
    research_view(run_id, status)
    left, right = st.columns([1.15, 1], gap="medium")
    with left, st.container(border=True):
        st.markdown("<div class='ph'>Pipeline stages</div>", unsafe_allow_html=True)
        st.markdown(approval_state_html(run), unsafe_allow_html=True)
        rows = stage_rows(run.get("steps") or [])
        if not rows:
            st.markdown("<div class='muted'>Waiting for the first stage…</div>", unsafe_allow_html=True)
        for r in rows:
            a, b = st.columns([3, 2], vertical_alignment="center")
            a.markdown(
                f"<div class='st-row'><div class='dot {dot_class(r.state)}'>{e(r.icon)}</div>"
                f"<div style='min-width:0'><b>{r.index + 1}. {e(r.label)}</b> <span class='muted'>· {e(r.agent)}</span>"
                f"<div class='muted ellipsis' title='{e(r.detail)}'>{e(r.detail)}</div></div></div>",
                unsafe_allow_html=True,
            )
            if r.awaiting:
                note = b.text_input(
                    "Note (optional)",
                    key=f"note{r.step_id}",
                    max_chars=NOTE_MAX_CHARS,
                    placeholder="Why approve / reject? Saved in the audit log",
                    label_visibility="collapsed",
                    disabled=DEMO,
                )
                x, y = b.columns(2)
                if x.button(
                    "Approve",
                    key=f"ap{r.step_id}",
                    type="primary",
                    width="stretch",
                    disabled=DEMO,
                    help=DEMO_LOCK_HELP if DEMO else None,
                ):
                    act(lambda: client().decide(run_id, r.step_id, "approve", note))
                if y.button("Reject", key=f"rj{r.step_id}", width="stretch", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
                    act(lambda: client().decide(run_id, r.step_id, "reject", note))
            else:
                x, y = b.columns([3, 2], vertical_alignment="center")
                x.markdown(
                    f"<span class='badge {'b-ok' if r.state in ('succeeded', 'approved') else 'b-off'}'>"
                    f"{e(r.state.replace('_', ' '))}</span>",
                    unsafe_allow_html=True,
                )
                if r.retryable and y.button(
                    "↻ Retry",
                    key=f"rt{r.step_id}",
                    width="stretch",
                    disabled=DEMO,
                    help=DEMO_LOCK_HELP if DEMO else "Re-run this research step (adds a new step; the original is kept).",
                ):
                    with st.spinner("Re-running step…"):
                        act(lambda: client().retry_step(run_id, r.step_id))
        if status not in TERMINAL:
            st.write("")
            p1, p2, p3 = st.columns(3)
            if p1.button("⏸ Pause", width="stretch", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
                act(lambda: client().lifecycle(run_id, "pause"))
            if p2.button("▶ Resume", width="stretch", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
                act(lambda: client().lifecycle(run_id, "resume"))
            if p3.button("■ Stop", width="stretch", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
                act(lambda: client().lifecycle(run_id, "stop"))
        if run.get("error"):
            safe_error(run["error"], clip=300)
    with right, st.container(border=True):
        st.markdown("<div class='ph'>Report preview</div>", unsafe_allow_html=True)
        report = report_of(run)
        if report:
            text = preview_text(str(report.get("content", ""))) or f"{len(claims(report))} claims. Open the full report."
            st.markdown(f"<div style='color:#5c4636;line-height:1.6'>{e(text)}</div>", unsafe_allow_html=True)
            st.write("")
            cits(report, limit=6)
            st.markdown(
                f"<a class='btn' target='_self' href='{link('researches', run=run_id, view='report')}'>Open full report →</a>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown("<div class='muted'>The report appears here when the Report stage finishes.</div>", unsafe_allow_html=True)
            st.write("")
    if status in TERMINAL and not report_of(run):  # failed/stopped runs: the timeline shows where it broke
        with st.container(border=True, key="trace_live"):
            st.download_button(
                "⤓ Run log (JSON)",
                run_log_bytes(run),
                file_name=f"run-{run_id}-log.json",
                mime="application/json",
                key=f"runlog_live_{run_id}",
            )
            st.markdown("<div class='ph'>⏱ Trace timeline</div>", unsafe_allow_html=True)
            report_trace(run_id)


def research_view(run_id: str, status: str) -> None:
    """Live Research View: real sources sliding in as a fanned square-card deck + a green terminal of real run events."""

    try:
        logs = client().logs(run_id)
    except ControlError:
        logs = []
    feed = live_feed(logs, max_cards=7)
    seen_key = f"seen_{run_id}"
    first = seen_key not in st.session_state
    seen = int(st.session_state.get(seen_key, -1))
    st.session_state[seen_key] = max([seen, *[x["seq"] for x in feed["lines"]]])
    live = status not in TERMINAL
    cards = []
    n = len(feed["cards"])
    for i, c in enumerate(reversed(feed["cards"])):  # oldest first, newest painted on top
        if n == 1:
            tx, ty, rot, bright = 0.0, 0.0, 0.0, 1.0
        else:
            t = i / (n - 1)
            tx, ty = -42 + t * 80, 22 + t * -34
            rot, bright = -8 + t * 14.2, 0.82 + t * 0.18
        style = f"--land:translate({tx:.1f}px,{ty:.1f}px) rotate({rot:.2f}deg);z-index:{10 + i};filter:brightness({bright:.2f})"
        title = (
            f"<a href='{e(c['url'])}' target='_blank' style='color:#111827'>{e(c['title'])}</a>"
            if c["url"].startswith("http")
            else e(c["title"])
        )
        cards.append(
            f"<div class='wcard{' new' if c['seq'] > seen else ''}' style='{style}'><div class='bar2'><i></i><i></i><i></i></div>"
            f"<div class='d' title='{e(c['domain'])}'>{e(c['domain'])}</div>"
            f"<div class='t' title='{e(c['title'])}'>{title}</div>"
            f"<div class='s' title='{e(c['snippet'])}'>{e(c['snippet'])}</div></div>"
        )
    lines = "".join(
        f"<div class='ln{' new' if x['seq'] > seen and not first else ''}' title='{e(x['text'])}'>[{e(x['time'])}] <b>{e(x['tag']):<6}</b> {e(x['text'])}</div>"
        for x in feed["lines"]
    )
    state = "LIVE" if live else "FINISHED"
    empty = (
        ""
        if cards
        else (
            f"<div class='empty'>{'Waiting for the first source…' if live else ('No web sources were logged for this run.' if logs else 'Source trail not available for this saved run.')}</div>"
        )
    )
    st.markdown(
        f"<div class='ph'>Live Research View <span class='muted'>{feed['sources']} sources · {feed['queries']} searches · real run events only</span></div>"
        f"<div class='lucy'><div class='stack'><div class='hd'><span>SOURCES BEING READ</span><span>{state}</span></div><div class='stage'>{''.join(cards)}{empty}</div></div>"
        f"<div class='term'><div class='hd'><span>agent@deep-research:~$ tail -f run/{e(run_id[:8])}.log</span><span>{state}</span></div>"
        f"<div class='body'>{lines or ('<div class=ln>waiting for events…</div>' if live else '<div class=ln>run log not available here (saved run, or it predates this view)</div>')}"
        f"<div class='ln'>{'<span class=cur></span>' if live else '— run ' + e(status) + ' —'}</div></div></div></div>",
        unsafe_allow_html=True,
    )


_CRED_COLORS = {
    "High": ("#dcfce7", "#15803d"),
    "Provided": ("#e0e7ff", "#3730a3"),
    "Medium": ("#fef3c7", "#b45309"),
    "Unverified": ("#efe2d0", "#5c4636"),
    "Low": ("#fee2e2", "#b91c1c"),
}


def cred_badge(cred: Any) -> str:
    """Small coloured credibility pill with the heuristic reason as a tooltip."""

    if not isinstance(cred, dict) or "label" not in cred:
        return ""
    bg, fg = _CRED_COLORS.get(str(cred["label"]), _CRED_COLORS["Unverified"])
    return (
        f"<span class='cred' title='Credibility {float(cred.get('score', 0)):.2f}: {e(str(cred.get('reason', '')))}' "
        f"style='background:{bg};color:{fg};border-radius:999px;padding:1px 8px;font-size:11px;white-space:nowrap'>"
        f"{e(str(cred['label']))} {float(cred.get('score', 0)):.0%}</span>"
    )


def conf_badge(claim: dict[str, Any]) -> str:
    label = {"High": "High", "Medium": "Medium"}.get(str(claim.get("label")), "Low")
    return cred_badge({"label": label, "score": claim.get("score", 0), "reason": claim.get("reason", "")}).replace(
        "Credibility", "Confidence"
    )


def cits(report: dict[str, Any], limit: int | None = None) -> None:
    rows = citations(report)
    st.markdown(f"<div class='ph'>Citations ({len(rows)})</div>", unsafe_allow_html=True)
    out = []
    for c in rows[:limit] if limit else rows:
        title = e(str(c["title"]))
        url = str(c.get("url") or "")
        name = f"<a href='{e(url)}' target='_blank' style='color:#3b2a20;font-weight:600'>{title}</a>" if url.startswith("http") else title
        where = e(url.split("/")[2]) if url.startswith("http") else e(f"{c['kind']}{page_label(c.get('page'))}")
        out.append(
            f"<div class='row'><span class='cit'>[{e(str(c['number']))}]</span><div class='tx'>"
            f"<div class='tt' style='font-weight:500' title='{title}'>{name}</div><div class='ts'>{where} "
            f"{cred_badge(c.get('credibility'))}</div></div></div>"
        )
    st.markdown("".join(out) or "<div class='muted'>No numbered citations in this report.</div>", unsafe_allow_html=True)


def _chart_frame(chart: dict[str, Any]) -> dict[str, list[Any]]:
    return {"label": chart["labels"], "value": chart["values"]}


def _render_chart(chart: dict[str, Any]) -> None:
    """Render a saved chart spec with its real kind and colours (bar / pie / donut / line)."""
    frame = _chart_frame(chart)
    height = 60 + 28 * len(chart["values"])
    kind = str(chart.get("kind") or "bar").lower()
    try:
        import altair as alt
        import pandas as pd

        df = pd.DataFrame(frame)
        palette = ["#c2593a", "#1e40af", "#2e8b57", "#955a9a", "#d6a028", "#3c8ca0", "#a05050", "#5a783c"]
        color = alt.Color("label:N", scale=alt.Scale(range=palette), legend=None)
        if kind == "line":
            spec = (
                alt.Chart(df)
                .mark_line(point=True)
                .encode(
                    x=alt.X("label:N", sort=None, title=""),
                    y=alt.Y("value:Q", title=chart.get("unit") or ""),
                    color=alt.value(palette[0]),
                )
            )
        elif kind in ("pie", "donut"):
            spec = (
                alt.Chart(df)
                .mark_arc(innerRadius=55 if kind == "donut" else 0)
                .encode(
                    theta=alt.Theta("value:Q"),
                    color=color,
                    tooltip=["label", "value"],
                )
            )
        else:
            spec = (
                alt.Chart(df)
                .mark_bar()
                .encode(
                    x=alt.X("value:Q", title=chart.get("unit") or ""),
                    y=alt.Y("label:N", sort="-x", title=""),
                    color=color,
                )
            )
        st.altair_chart(spec.properties(height=height), width="stretch")
    except Exception:  # optional charting dependency unavailable: keep the plain bar chart
        st.bar_chart(frame, x="label", y="value", horizontal=True, color="#c2593a", height=height)
    if chart.get("explanation"):
        st.markdown(f"<div class='muted'>{e(str(chart['explanation']))}</div>", unsafe_allow_html=True)


def _engine_claim_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Engine claims including placeholder 'Claim based on evidence …' rows."""
    out: list[dict[str, Any]] = []
    for c in report.get("claims") or []:
        if not isinstance(c, dict) or not c.get("text"):
            continue
        conf = c.get("confidence")
        out.append(
            {
                "text": shorten(str(c["text"]), 240),
                "evidence": len(c.get("evidence_ids") or []),
                "confidence": f"{float(conf):.0%}" if isinstance(conf, (int, float)) else "–",
                "label": "",
                "citations": [],
            }
        )
    return out


def _evidence_lines(report: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for item in report.get("evidence_gathered") or []:
        if isinstance(item, dict):
            text = str(item.get("text") or item.get("snippet") or item.get("id") or item.get("source") or "").strip()
            if text:
                out.append(shorten(text, 200))
        else:
            sid = str(item).strip()
            if sid:
                out.append(sid)  # show the full evidence id; the panel wraps it
    return out


def _render_sections(sections: list[Any]) -> None:
    for section in sections[:12]:
        if isinstance(section, dict):
            heading = str(section.get("title") or section.get("heading") or "Section")
            text = str(section.get("content") or section.get("text") or "").strip()
            st.markdown(f"#### {heading}")
            st.markdown(md_safe(text) if text else "*Empty section*")
        elif isinstance(section, str) and section.strip():
            st.markdown(md_safe(section))


def _render_report_body(report: dict[str, Any]) -> None:
    charts = report_charts(report)
    body = str(report.get("content") or "").strip()
    sections = [x for x in (report.get("sections") or []) if x]
    if body:
        st.markdown(md_safe(strip_section(body, "Charts") if charts else body))
    elif not sections:
        st.info("No report content available")
    _render_sections(sections)
    for chart in charts:
        st.markdown(f"#### {e(chart['title'])}")
        _render_chart(chart)
    ver = verification_rows(report)
    if ver["rows"]:
        st.markdown(f"#### Fact check · support {e(ver['score'])} · {e(', '.join(ver['methods']))}")
        st.markdown(
            "".join(
                f"<div class='st-row'><div style='min-width:0;flex:1'>{e(r['claim'])} "
                f"<span class='muted'>[{e(r['cites'])}]</span></div>"
                f"<span class='badge {r['css']}' title='{e(r['method'])}'>{e(r['label'])}</span></div>"
                for r in ver["rows"][:25]
            ),
            unsafe_allow_html=True,
        )
    cl = claims(report) or _engine_claim_rows(report)
    if cl:
        scored = any(c.get("label") for c in cl)
        st.markdown("#### Claim confidence" if scored else "#### Claims")
        if scored:
            st.markdown(
                "<div class='muted'>Each cited statement, scored by how many distinct sources back it and how "
                "credible they are (hedged wording lowers it). Heuristic, not a fact check.</div>",
                unsafe_allow_html=True,
            )
        st.markdown(
            "".join(
                f"<div class='st-row'><div style='min-width:0;flex:1'>{e(c['text'])}</div>"
                + (conf_badge(c) if c.get("label") else f"<span class='badge b-ok'>{e(c['confidence'])}</span>")
                + "<span class='muted' style='white-space:nowrap'>"
                + (f"cites {e(', '.join(f'[{n}]' for n in c['citations']))}" if c.get("citations") else f"{c['evidence']} evidence")
                + "</span></div>"
                for c in cl[:20]
            ),
            unsafe_allow_html=True,
        )
    ev_lines = _evidence_lines(report)
    if ev_lines:
        st.markdown(f"#### Evidence ({len(ev_lines)})")
        st.markdown(
            "".join(f"<div class='st-row'><div style='min-width:0;flex:1'>{e(line)}</div></div>" for line in ev_lines[:30]),
            unsafe_allow_html=True,
        )


def verification_panel(run: dict[str, Any], report: dict[str, Any]) -> None:
    """Compact Verification / Evidence panel; every figure comes from the real run and report."""

    v = verification_stats(run, report)
    items = [
        ("Claims", v["claims"]),
        ("Evidence IDs", v["evidence_ids"]),
        ("Sources", v["sources"]),
        ("Verdicts", v["verdicts"]),
        ("Mean support", v["support"]),
        ("Contradictions", v["contradictions"]),
        ("External API calls", v["external_api_calls"]),
        ("Estimated cost", v["cost"]),
    ]
    st.markdown(
        "<div class='panel'><div class='ph'>Verification / Evidence</div>"
        + "".join(f"<div class='kv'><span>{e(k)}</span><span title='{e(value)}'>{e(value)}</span></div>" for k, value in items)
        + f"<div class='muted' style='margin-top:8px'>{e(v['test_suite'])}</div></div>",
        unsafe_allow_html=True,
    )
    tokens = token_usage_table(report)
    if tokens is not None:
        st.markdown("#### Token usage and cost per agent")
        st.caption(tokens["line"])
        st.dataframe(tokens["rows"], hide_index=True, width="stretch")


def report_view(run_id: str) -> None:
    run = fetch(run_id)
    st.markdown(f"<a class='btn g' target='_self' href='{link('researches')}'>← My Researches</a>", unsafe_allow_html=True)
    if not run:
        st.error("Run not found.")
        return
    report = report_of(run)
    head("Research Report", title_of(run))
    run_mode = str((run.get("params") or {}).get("mode") or "")
    if isinstance(report, dict) and (report.get("synthetic") is True or (run_mode == "offline" and "synthetic" not in report)):
        st.warning(f"**{DEMO_BANNER}** — this report uses placeholder evidence and confidence 0; no real research was performed.")
    if not report:
        st.info("This run has no report yet.")
        st.markdown(
            f"<a class='btn' target='_self' href='{link('researches', run=run_id, view='live')}'>Open live run →</a>",
            unsafe_allow_html=True,
        )
        if str(run.get("status", "")) in TERMINAL:  # failed or stopped: still show where the time went
            st.download_button(
                "⤓ Run log (JSON)", run_log_bytes(run), file_name=f"run-{run_id}-log.json", mime="application/json", key=f"runlog_{run_id}"
            )
            st.markdown("#### ⏱ Trace timeline")
            report_trace(run_id)
        return
    s = run_stats(run)
    tiles(
        [
            ("📌", "c2", "Status", s["status"], "run outcome", False),
            ("🔗", "c1", "Citations", str(len(citations(report))), "numbered sources", False),
            ("🧾", "c3", "Evidence", s["evidence"], "items gathered", False),
            ("⏱️", "c4", "Elapsed", fmt_duration(duration_seconds(run)), f"{s['calls']} calls", False),
        ]
    )
    left, right = st.columns([2, 1], gap="medium")
    with left, st.container(border=True, key="report_body"):
        _render_report_body(report)
    with right, st.container(border=True):
        cits(report)
        export_buttons(report, run_id)
    with st.expander("🔎 Verification / Evidence panel", expanded=False):
        verification_panel(run, report)
    with st.expander("Why this report can be trusted", expanded=True):
        _render_trust(run, key_prefix=f"report_{run_id}")
    chat_tab, notes_tab, share_tab, trace_tab = st.tabs(["💬 Ask this report", "📝 Notes & reminders", "🔗 Share", "⏱ Trace"])
    with chat_tab:
        report_chat(run_id, report)
    with notes_tab:
        report_notes(run_id)
    with share_tab:
        report_share(run_id, report)
    with trace_tab:
        report_trace(run_id)


def report_trace(run_id: str) -> None:
    """Per-run span waterfall from the local span store (names, durations, attributes, errors)."""
    from deep_research.scale.spanstore import load_spans, open_store, waterfall

    store_enabled = open_store() is not None
    rows = waterfall(load_spans(run_id)) if store_enabled else []
    message = trace_notice(store_enabled, len(rows))
    if message:
        st.info(message)
        return
    total = max(r["start_ms"] + r["duration_ms"] for r in rows)
    errors = sum(1 for r in rows if r["error"])
    st.caption(f"{len(rows)} spans · {fmt_duration(total / 1000)} total" + (f" · {errors} with errors" if errors else ""))
    bars = []
    for r in rows:
        color = (
            "#ff5c7a"
            if r["error"]
            else "#4f7cff"
            if r["name"].endswith(".run")
            else "#36c48f"
            if r["name"].endswith(".agent")
            else "#f5b94a"
        )
        name = r["name"] + (f" · {r['label']}" if r["label"] else "")
        tip = "; ".join(f"{k}={v}" for k, v in sorted(r["attrs"].items()))[:600]
        bars.append(
            f"<div class='st-row' title='{e(tip)}'><div style='width:32%;min-width:0;padding-left:{12 * r['depth']}px;"
            f"white-space:nowrap;overflow:hidden;text-overflow:ellipsis'>{e(name)}"
            + (f" <span class='badge b-bad'>{e(r['error'])}</span>" if r["error"] else "")
            + "</div>"
            f"<div style='flex:1;position:relative;height:14px;background:rgba(136,146,176,.12);border-radius:3px'>"
            f"<div style='position:absolute;left:{r['offset_pct']:.2f}%;width:{r['width_pct']:.2f}%;height:100%;"
            f"background:{color};border-radius:3px'></div></div>"
            f"<span class='muted' style='width:80px;text-align:right'>{r['duration_ms']:.0f} ms</span></div>"
        )
    st.markdown("".join(bars), unsafe_allow_html=True)
    with st.expander("Span attributes"):
        st.dataframe(
            [
                {
                    "span": r["name"],
                    "start ms": round(r["start_ms"], 1),
                    "duration ms": round(r["duration_ms"], 1),
                    "status": r["status"],
                    "error": r["error"],
                    "attributes": ", ".join(f"{k}={v}" for k, v in sorted(r["attrs"].items())),
                }
                for r in rows
            ],
            hide_index=True,
        )


def report_chat(run_id: str, report: dict[str, Any]) -> None:
    """Follow-up Q&A grounded only in this report's evidence; unsupported questions are refused."""
    st.markdown(
        "<div class='muted'>Answers use only this report's text, claims and cited sources, with [n] citations. "
        "If the report doesn't cover a question, the assistant says so. Uses a free model when an OpenRouter "
        "key is set, otherwise an offline extractive answer. Retrieval is hybrid BM25 + vector search when "
        "report RAG is enabled, otherwise word overlap.</div>",
        unsafe_allow_html=True,
    )
    for msg in assistant().chat_history(run_id):
        with st.chat_message(msg["role"]):
            st.markdown(md_safe(msg["text"]))
            meta = msg.get("meta") or {}
            if msg["role"] == "assistant":
                st.caption(
                    ("⚠ not supported by this report" if not meta.get("supported") else f"grounded · {meta.get('mode', '')}")
                    + (f" · {meta['retrieval']} retrieval" if meta.get("retrieval") else "")
                    + (f" · {meta['reason']}" if meta.get("reason") else "")
                )
    question = st.chat_input("Ask a follow-up question about this report", key=f"chat_{run_id}")
    if question:
        try:
            asyncio.run(ask_report(assistant(), run_id, question, report, build_chat_gateway(Settings()), rag_service()))
        except ValueError as exc:
            safe_error(exc)
            return
        st.rerun()


def report_notes(run_id: str) -> None:
    left, right = st.columns(2, gap="medium")
    with left:
        st.markdown("<div class='ph'>Notes</div>", unsafe_allow_html=True)
        for n in notes.list_notes(run_id):
            with st.expander(f"{shorten(n['text'], 60)} · {local_time(n['updated_at'])}"):
                text = st.text_area("Edit note", n["text"], key=f"note_{n['id']}", label_visibility="collapsed")
                a, b = st.columns(2)
                if a.button("Save", key=f"note_save_{n['id']}"):
                    act(lambda nid=n["id"], t=text: notes.edit_note(nid, t))
                if b.button("Delete", key=f"note_del_{n['id']}", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
                    act(lambda nid=n["id"]: notes.delete_note(nid))
        new = st.text_area("New note", key=f"note_new_{run_id}", placeholder="Your note on this report…")
        if st.button("Add note", type="primary", key=f"note_add_{run_id}"):
            act(lambda: notes.add_note(run_id, new))
    with right:
        st.markdown("<div class='ph'>Reminders</div>", unsafe_allow_html=True)
        # Show both reminders attached to this report and general reminders
        # (they are useful here too); a report-specific filter used to hide
        # every general reminder and made this tab look empty.
        visible = [r for r in notes.list_reminders() if not r.get("run_id") or r.get("run_id") == run_id]
        reminder_rows(visible)
        reminder_form(run_id)


def reminder_rows(items: list[dict[str, Any]]) -> None:
    if not items:
        st.markdown("<div class='muted'>No open reminders.</div>", unsafe_allow_html=True)
    for r in items:
        a, b, c = st.columns([4, 1, 1])
        a.markdown(
            f"{e(r['text'])} <span class='badge {'b-off' if r['overdue'] else 'b-ok'}'>{e(local_time(r['due']))}</span>",
            unsafe_allow_html=True,
        )
        if b.button("Done", key=f"rem_done_{r['id']}"):
            act(lambda rid=r["id"]: notes.set_done(rid))
        if c.button("Delete", key=f"rem_del_{r['id']}", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
            act(lambda rid=r["id"]: notes.delete_reminder(rid))


def reminder_form(run_id: str | None) -> None:
    key = run_id or "global"
    text = st.text_input("Reminder", key=f"rem_text_{key}", placeholder="e.g. re-check the sources")
    a, b = st.columns(2)
    day = a.date_input("Due date", value=datetime.now(display_zone()).date() + timedelta(days=1), key=f"rem_day_{key}")
    at = b.time_input("Time", value=datetime.strptime("09:00", "%H:%M").time(), key=f"rem_time_{key}")
    if st.button("Add reminder", key=f"rem_add_{key}"):
        due = datetime.combine(day, at).replace(tzinfo=display_zone())
        act(lambda: notes.add_reminder(text, due, run_id=run_id))


def report_share(run_id: str, report: dict[str, Any]) -> None:
    """Self-contained HTML download + revocable token link served read-only by the local control API."""
    from deep_research.assistant.share import render_html

    st.download_button(
        "⤓ Static HTML (self-contained)",
        render_html(report).encode("utf-8"),
        file_name=f"report-{run_id}.html",
        mime="text/html",
        key=f"html_{run_id}",
    )
    if not ok:
        st.warning("Control API is offline: share links need it running on 127.0.0.1.")
        return
    days = st.number_input("Link expires after (days, 0 = never)", 0, 365, int(Settings().share_ttl_days), key=f"share_days_{run_id}")
    if st.button("Create share link", type="primary", key=f"share_{run_id}", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
        try:
            share = client().create_share(run_id, report, expires_in_days=float(days))
        except ControlError as exc:
            safe_error(exc)
        else:
            st.success("Read-only link created. Copy it now: the token is not stored and is shown only once.")
            st.code(sanitize_text(share["url"], demo_mode=DEMO), language=None)
    st.markdown(
        "<div class='muted'>Links are served on 127.0.0.1 only (local network sharing needs you to expose the port).</div>",
        unsafe_allow_html=True,
    )
    try:
        shares = client().list_shares(run_id)
    except ControlError as exc:
        safe_error(exc)
        return
    for sh in shares:
        a, b = st.columns([4, 1])
        status = str(sh.get("status") or ("active" if sh["active"] else "revoked"))
        expiry = f" · expires {local_time(sh['expires_at'])}" if sh.get("expires_at") else " · never expires"
        link = sh.get("url")
        link_html = f"<br><span class='muted'>Link (masked): {e(mask_share_url(str(link)))}</span>" if link else ""
        a.markdown(
            f"<span class='badge {'b-ok' if sh['active'] else 'b-off'}'>{e(status)}</span> "
            f"{e(sh['id'])} · created {e(local_time(sh['created_at']))}{e(expiry)}{link_html}",
            unsafe_allow_html=True,
        )
        if sh["active"] and b.button("Revoke", key=f"revoke_{sh['id']}", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
            act(lambda sid=sh["id"]: client().revoke_share(sid))


#: Display labels for the export formats, in download-grid order.
_EXPORT_LABELS = {"pdf": "PDF", "docx": "Word", "pptx": "Slides", "json": "JSON", "md": "Markdown", "html": "HTML"}
_EXPORT_ORDER = ("pdf", "docx", "pptx", "json", "md", "html")


@st.cache_data(show_spinner=False, max_entries=64)
def _export_bytes(report_json: str, fmt: str) -> bytes:
    """Render one report format once per (report content, format), then serve the cache.

    The key is the whole serialized report, so a changed report can never reuse stale bytes.
    """
    from deep_research.export import export_report

    return export_report(json.loads(report_json), fmt)


def _preview_base() -> str:
    """Base URL of a server that actually serves ``dashboard_runs/``; empty when nothing is configured.

    There is deliberately no default port: a preview link is only rendered when an operator configures
    ``DEEP_RESEARCH_PREVIEW_BASE``, so the dashboard never points at a port where nothing listens.
    """
    return (os.environ.get("DEEP_RESEARCH_PREVIEW_BASE") or "").rstrip("/")


def _write_preview_file(report: dict[str, Any], run_id: str) -> None:
    """Write the self-contained HTML where a configured preview server can serve it."""
    from deep_research.export import export_report

    preview_dir = Path(os.environ.get("DEEP_RESEARCH_DASHBOARD_DIR") or Path.cwd() / "dashboard_runs")
    target = preview_dir / "preview" / f"{run_id}.html"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(export_report(report, "html"))
    except Exception:  # noqa: BLE001 - preview is additive; the download still works
        logger.debug("Could not write HTML preview for %s", run_id, exc_info=True)


def export_buttons(report: dict[str, Any], run_id: str) -> None:
    """One download button per format; clicking a button never reruns the page.

    Bytes are cached by (report content, format), so a format is rendered once and every later
    download — here or on the Reports page — is a cache hit. Switching formats neither reloads
    nor re-renders the report, and the report body/trust panels stay untouched.
    """
    from deep_research.export import ExportUnavailable, FORMATS, export_filename

    st.markdown("<div class='ph' style='margin-top:10px'>Export report</div>", unsafe_allow_html=True)
    st.caption(
        "One button per format. Each format is generated once and cached by run + format; "
        "clicking a download does not reload or re-render this report."
    )
    report_json = json.dumps(report, default=str, sort_keys=True)
    cols = st.columns(3)
    for index, fmt in enumerate(_EXPORT_ORDER):
        col = cols[index % 3]
        label = f"⤓ {_EXPORT_LABELS[fmt]}"
        try:
            data = _export_bytes(report_json, fmt)
        except ExportUnavailable as exc:
            col.button(label, disabled=True, help=str(exc), key=f"x_{run_id}_{fmt}", width="stretch")
        except Exception:
            logger.exception("Export failed for format %s (run %s)", fmt, run_id)
            col.button(
                label,
                disabled=True,
                help="This format could not be generated for this report.",
                key=f"x_{run_id}_{fmt}",
                width="stretch",
            )
        else:
            col.download_button(
                label,
                data,
                file_name=export_filename(report, fmt, run_id),
                mime=FORMATS[fmt][0],
                key=f"dl_{run_id}_{fmt}",
                on_click="ignore",
                width="stretch",
            )
    with st.expander("HTML preview (rendered in-page)"):
        try:
            html_bytes = _export_bytes(report_json, "html")
        except Exception:
            st.caption("HTML is not available for this report.")
        else:
            html_text = html_bytes.decode("utf-8", errors="replace")
            if hasattr(st, "iframe"):
                st.iframe(html_text, height=520)
            else:  # older Streamlit
                st.components.v1.html(html_text, height=520, scrolling=True)
    preview_base = _preview_base()
    if preview_base:
        _write_preview_file(report, run_id)
        st.markdown(
            f"<a class='btn g' target='_blank' href='{preview_base}/dashboard_runs/preview/{quote(run_id, safe='')}.html'>"
            "Open in browser (HTML preview) ↗</a>",
            unsafe_allow_html=True,
        )
    else:
        st.caption(
            "No preview server is configured, so there is no browser link. Set DEEP_RESEARCH_PREVIEW_BASE "
            "to a URL that serves dashboard_runs/ to enable one; otherwise use the in-page preview or download."
        )


# ----- My Researches ---------------------------------------------------------------------------------
def page_reports() -> None:
    """Past completed runs, newest first, with one download button per format.

    Runs come from the control API (tenant-scoped, so RLS applies) and fall back to the dashboard's
    own store when the API is offline. Share links are never listed with their tokens.
    """
    head("Reports", "Past completed runs, newest first, with downloads for PDF, Word, Slides, HTML, Markdown and JSON.")
    runs = [r for r in runs_cache if str(r.get("status", "")) in TERMINAL and report_of(r)]
    runs.sort(key=lambda r: str(r.get("finished_at") or r.get("created_at") or ""), reverse=True)
    if not runs:
        st.info("No completed reports yet. Finish a research run and it will appear here.")
        return
    st.caption(
        f"{len(runs)} completed report{'s' if len(runs) != 1 else ''} · listed through the control API with your "
        "tenant token (RLS-scoped); the local dashboard store is only used when the API is offline. "
        "Share tokens are masked and never displayed here."
    )
    labels = [
        f"{shorten(title_of(r), 60)} · {local_time(r.get('finished_at') or r.get('created_at'))} · {str(r.get('run_id'))[:8]}" for r in runs
    ]
    picked = st.selectbox(
        "Report",
        list(range(len(runs))),
        format_func=lambda i: labels[i],
        label_visibility="collapsed",
        key="reports_pick",
    )
    run = runs[picked]
    report = report_of(run) or {}
    status, css = _evidence_label(run)
    a, b = st.columns([3, 1], vertical_alignment="center")
    with a:
        objective = str((run.get("params") or {}).get("objective") or "")
        st.markdown(f"<div class='tt'>{e(title_of(run))}</div><div class='muted'>{e(objective)}</div>", unsafe_allow_html=True)
    with b:
        st.markdown(
            f"<span class='badge {css}'>{status}</span> <span class='muted'>run {e(str(run.get('run_id')))}</span>",
            unsafe_allow_html=True,
        )
    st.caption(f"Finished {e(local_time(run.get('finished_at') or run.get('created_at')))} · {len(citations(report))} citations")
    st.markdown("<div class='ph'>Download this report</div>", unsafe_allow_html=True)
    report_json = json.dumps(report, default=str, sort_keys=True)
    cols = st.columns(3)
    for index, fmt in enumerate(_EXPORT_ORDER):
        col = cols[index % 3]
        try:
            data = _export_bytes(report_json, fmt)
        except Exception as exc:
            col.button(
                f"⤓ {_EXPORT_LABELS[fmt]}",
                disabled=True,
                help=str(exc),
                key=f"rep_x_{run.get('run_id')}_{fmt}",
                width="stretch",
            )
        else:
            from deep_research.export import FORMATS, export_filename

            col.download_button(
                f"⤓ {_EXPORT_LABELS[fmt]}",
                data,
                file_name=export_filename(report, fmt, str(run.get("run_id"))),
                mime=FORMATS[fmt][0],
                key=f"rep_dl_{run.get('run_id')}_{fmt}",
                on_click="ignore",
                width="stretch",
            )
    st.divider()
    st.markdown("<div class='ph'>All reports</div>", unsafe_allow_html=True)
    rows = []
    for r in runs[:100]:
        label, badge_cls = _evidence_label(r)
        rows.append(
            f"<div class='row'><div class='sq c1'>📝</div><div class='tx'>"
            f"<div class='tt'>{e(title_of(r))}</div>"
            f"<div class='ts'>{e(local_time(r.get('finished_at') or r.get('created_at')))} · "
            f"run {e(str(r.get('run_id'))[:8])} · {e(str(r.get('status')))}</div></div>"
            f"<span class='badge {badge_cls}'>{label}</span>"
            f"<a class='btn' target='_self' href='{link('researches', run=str(r.get('run_id')), view='report')}'>Open</a></div>"
        )
    st.markdown("<div class='panel'>" + "".join(rows) + "</div>", unsafe_allow_html=True)


def _evidence_label(run: dict[str, Any]) -> tuple[str, str]:
    """(badge text, css class) for a run's evidence status, from the recorded publication gate."""
    gate = publication_gate_panel(run)
    result = str(gate.get("result") or "")
    if result == "passed":
        return "Verified", "b-ok"
    if result == "blocked":
        return "Blocked", "b-bad"
    return "Not verified", "b-wait"


def page_researches() -> None:
    head("My Researches", "Every research run, live from the control API and saved to dashboard_runs/.")
    a, b = st.columns([3, 1])
    query = a.text_input("Search", placeholder="🔍  Search researches…", label_visibility="collapsed")
    opts = ["All", "Completed", "In Progress", "Needs approval", "Failed", "Stopped"]
    want = Q.get("status", "All")
    status = b.selectbox("Status", opts, index=opts.index(want) if want in opts else 0, label_visibility="collapsed")
    rows = filter_runs(runs_cache, query, status)
    body = "".join(run_row(r, tags=True) for r in rows[:100])
    st.markdown(
        f"<div class='panel'><div class='ph'>{len(rows)} of {len(runs_cache)} researches</div>"
        f"{body or '<div class=muted>No researches match.</div>'}</div>",
        unsafe_allow_html=True,
    )


# ----- Knowledge Base ------------------------------------------------------------------------------
def page_knowledge() -> None:
    head("Knowledge Base", "Everything your researches produced: reports, claims, cited sources and uploaded files.")
    kb = knowledge(runs_cache)
    cats = [
        ("📝", "c1", "Research Reports", len(kb["reports"])),
        ("💡", "c2", "Claims", len(kb["claims"])),
        ("🌐", "c5", "Web Sources", kb["web"]),
        ("📄", "c3", "Documents", kb["documents"]),
        ("🖼️", "c4", "Images", kb["images"]),
        ("🎬", "c6", "Audio & Video", kb["videos"]),
    ]
    cells = "".join(
        f"<div class='cap{' dis' if n is None else ''}'><div class='sq {c}' style='width:34px;height:34px'>{i}</div>"
        f"<div class='ct'>{e(t)}</div><div class='cs'>{'coming soon' if n is None else f'{n} items'}</div></div>"
        for i, c, t, n in cats
    )
    st.markdown(f"<div class='panel'><div class='ph'>Categories</div><div class='grid g6'>{cells}</div></div>", unsafe_allow_html=True)
    st.markdown(
        f"<div class='panel'><div class='ph'>Fact check</div><div class='muted'>{e(verification_line(kb['verification']))}</div></div>",
        unsafe_allow_html=True,
    )
    t1, t2, t3, t4, t5 = st.tabs(["Reports", "Claims", "Files", "Memory", "Graph"])
    with t5:
        graph_tab()
    with t4:
        ms = memory_status(Path(Settings().memory_dir) / "vector_store")
        st.markdown(
            "<div class='panel'><div class='ph'>Long-term memory</div>"
            + "".join(
                f"<div class='row'><div class='tx'><div class='tt'>{e(k)}</div></div><div class='rt'>{e(str(v))}</div></div>"
                for k, v in [
                    ("Embeddings", ms["embedder"]),
                    ("Memory reranker", ms["reranker"]),
                    ("Vector store", ms["vector_store"]),
                    ("Store path", sanitize_text(ms["path"], demo_mode=DEMO)),
                    ("On disk", f"{ms['bytes_on_disk']:,} bytes"),
                    ("Indexable items", f"{len(memory_items(runs_cache))} claims + sources"),
                    ("Report RAG", rag_line(rag_service())),
                ]
            )
            + "</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            "<div class='muted'>Memory is built automatically from saved reports — this panel is read-only "
            "status. To make the agent remember topics for future runs, use "
            f"<a target='_self' href='{link('settings', tab='profile')}'>Settings → Profile &amp; "
            "Preferences → Saved topics ↗</a>.</div>",
            unsafe_allow_html=True,
        )
        q = st.text_input("Search memory", placeholder="Search claims and sources across all saved researches")
        if q:
            hits = rag_search(rag_service(), runs_cache, q) or memory_search(runs_cache, q, vector_dir=Path(ms["path"]))
            st.caption(f"Searched the {hits[0]['backend']} index" if hits else "")

            def _row(h: dict[str, Any]) -> str:
                icon = {"claim": ("c2", "💡"), "source": ("c1", "🌐")}.get(h["kind"], ("c5", "◈"))
                inner = (
                    f"<div class='sq {icon[0]}'>{icon[1]}</div><div class='tx'><div class='tt' style='white-space:normal'>"
                    f"{e(h['text'])}</div><div class='ts'>{e(h['title'])}</div></div><div class='rt'>{h['score']:.2f}</div>"
                )
                if h.get("run_id"):
                    return f"<a class='row' target='_self' href='{link('researches', run=str(h['run_id']), view='report')}'>{inner}</a>"
                return f"<div class='row'>{inner}</div>"

            st.markdown(
                "<div class='panel'>" + ("".join(_row(h) for h in hits) or "<div class='muted'>No matching memory.</div>") + "</div>",
                unsafe_allow_html=True,
            )
    with t1:
        st.markdown(
            "<div class='panel'>"
            + (
                "".join(
                    f"<a class='row' target='_self' href='{link('researches', run=str(r['run_id']), view='report')}'><div class='sq c1'>📝</div>"
                    f"<div class='tx'><div class='tt'>{e(r['title'])}</div><div class='ts'>{r['claims']} claims · {r['citations']} citations"
                    + (
                        f" · fact check {r['verification']['score']:.0%} {e(r['verification']['label'])}"
                        if r.get("verification") and r["verification"]["score"] is not None
                        else ""
                    )
                    + "</div></div>"
                    f"<div class='rt'>{e(local_time(r['when']))}</div></a>"
                    for r in kb["reports"]
                )
                or "<div class='muted'>No reports yet.</div>"
            )
            + "</div>",
            unsafe_allow_html=True,
        )
    with t2:
        st.markdown(
            "<div class='panel'>"
            + (
                "".join(
                    f"<div class='row'><div class='sq c2'>💡</div><div class='tx'><div class='ts' style='white-space:normal;color:#3b2a20;font-size:.84rem'>"
                    f"{e(c['text'])}</div></div><div class='rt'>"
                    + (conf_badge(c) if c.get("label") else f"<span class='badge b-ok'>{e(c['confidence'])}</span>")
                    + "</div></div>"
                    for c in kb["claims"][:60]
                )
                or "<div class='muted'>No claims yet.</div>"
            )
            + "</div>",
            unsafe_allow_html=True,
        )
    with t3:
        st.markdown(
            "<div class='panel'>"
            + (
                "".join(
                    f"<div class='row'><div class='sq {'c3' if f['kind'] == 'pdf' else 'c4'}'>{'📄' if f['kind'] == 'pdf' else '🖼️'}</div>"
                    f"<div class='tx'><div class='tt'>{e(f['name'])}</div><div class='ts'>run {e(str(f['run_id'])[:8])}</div></div>"
                    f"<div class='rt'>{e(local_time(f['when']))}</div></div>"
                    for f in kb["files"]
                )
                or "<div class='muted'>No uploaded files yet. Attach a PDF or image on New Research.</div>"
            )
            + "</div>",
            unsafe_allow_html=True,
        )


def graph_tab() -> None:
    from deep_research.scale import backend_status
    from deep_research.scale.graph import sync_neo4j, to_dot, top_sources

    graph = knowledge_graph(runs_cache)
    c = graph.counts()
    st.caption(
        f"{c['report']} reports · {c['claim']} claims · {c['source']} sources · {c['domain']} domains · "
        f"{c['entity']} entities · {c['edges']} links. Claims link to the sources that support them; sources link to their site."
    )
    if not graph.nodes:
        st.markdown("<div class='muted'>No reports yet. Finished researches appear here as a graph.</div>", unsafe_allow_html=True)
        return
    limit = st.slider("Max nodes shown", 20, 200, 80, step=10)
    st.graphviz_chart(to_dot(graph, max_nodes=limit), width="stretch")
    with st.expander("Entity graph used by knowledge-graph retrieval (RAG KG flag)"):
        from deep_research.rag.kg import to_dot as entity_dot

        entities = entity_graph(runs_cache)
        ec = entities.counts
        st.caption(
            f"{ec['entities']} entities · {ec['edges']} co-occurrence links across {ec['chunks']} chunks. "
            "Retrieval boosts chunks that mention a query entity or its one-hop neighbours."
        )
        if ec["entities"]:
            st.graphviz_chart(entity_dot(entities, max_nodes=min(limit, 120)), width="stretch")
    tops = top_sources(graph)
    if tops:
        st.markdown(
            "<div class='panel'><div class='ph'>Most supporting sources</div>"
            + "".join(
                f"<div class='row'><div class='tx'><div class='tt'>{e(t)}</div></div><div class='rt'>{n} claims</div></div>"
                for t, n in tops
            )
            + "</div>",
            unsafe_allow_html=True,
        )
    row = next(r for r in backend_status() if r["name"].startswith("Knowledge graph"))
    if row["state"] == "off":
        st.caption("Neo4j sync: not configured (the graph above is built locally).")
    elif row["state"] != "configured":
        st.warning(f"Neo4j sync unavailable: {sanitize_text(row['detail'], demo_mode=DEMO)}")
    elif st.button("Sync graph to Neo4j", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
        try:
            done = sync_neo4j(graph)
        except Exception as exc:  # report the type only: never the URI or credentials
            st.error(f"Neo4j sync failed ({type(exc).__name__}).")
        else:
            st.success(f"Synced {done['nodes']} nodes and {done['edges']} links to Neo4j.")


# ----- Sources ---------------------------------------------------------------------------------------
def page_sources() -> None:
    head("Sources", "Where your research evidence comes from, and every source cited in a report.")
    s = Settings()
    rows = source_rows(runs_cache)
    mode = effective_mode()
    providers = source_catalog(s, mode)
    badges = {"Active": "b-ok", "Disabled": "b-off", "Live mode": "b-off"}
    cells = "".join(
        f"<div class='cap{' dis' if p['state'] == 'Disabled' else ''}'><div class='sq {p['cls']}' style='width:34px;height:34px'>"
        f"{p['icon']}</div><div class='ct'>{e(p['name'])}</div><div class='cs'>{e(p['detail'])}<br>"
        f"<span class='badge {badges.get(p['state'], 'b-off')}'>{e(p['state'])}</span></div></div>"
        for p in providers
    )
    st.markdown(f"<div class='panel'><div class='ph'>Source types</div><div class='grid g6'>{cells}</div></div>", unsafe_allow_html=True)
    left, right = st.columns([1.6, 1], gap="medium")
    with left:
        k = st.radio("Type", SOURCE_FILTERS, horizontal=True, label_visibility="collapsed")
        show = [r for r in rows if k == "All Sources" or source_kind(r) == k]
        body = "".join(
            f"<div class='row'><div class='sq {KIND_ICONS.get(source_kind(r), KIND_ICONS['Other'])[1]}'>"
            f"{KIND_ICONS.get(source_kind(r), KIND_ICONS['Other'])[0]}</div>"
            f"<div class='tx'><div class='tt' title='{e(str(r['title']))}'>"
            + (
                f"<a href='{e(str(r['url']))}' target='_blank' style='color:#3b2a20'>{e(str(r['title']))}</a>"
                if r.get("url")
                else e(str(r["title"]))
            )
            + f"</div><div class='ts'>{e(source_kind(r))} · {e(r['domain'])} {cred_badge(r.get('credibility'))}</div></div><div class='rt'>used in {len(r['runs'])} run(s)"
            + (
                f"<br><span title='claims citing this source: supported / partial / unsupported / contradicted'>"
                f"{e(verdict_label(r.get('verdicts')))}</span>"
                if verdict_label(r.get("verdicts"))
                else ""
            )
            + "</div></div>"
            for r in show[:80]
        )
        st.markdown(
            f"<div class='panel'><div class='ph'>Fact check</div><div class='muted'>"
            f"{e(verification_line(knowledge(runs_cache)['verification']))}</div></div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f"<div class='panel'><div class='ph'>Cited sources ({len(show)})</div>"
            f"{body or '<div class=muted>No cited sources yet. Live runs cite real web pages, papers, videos, discussions and images.</div>'}</div>",
            unsafe_allow_html=True,
        )
    with right:
        kv = [
            (
                "Default search engine",
                {"auto": "Auto (Tavily → DuckDuckGo)", "duckduckgo": "DuckDuckGo", "tavily": "Tavily"}[s.search_provider],
            ),
            ("Search results per task", str(s.live_max_search_results)),
            ("Public source tools", ", ".join(s.enabled_source_tools()) or "none"),
            ("Pages fetched per task", str(s.live_max_fetch_pages)),
            ("File upload limit", "20 MB · up to 5 files"),
            ("Supported file types", "PDF, DOCX, PPTX, TXT, MD, PNG, JPG, WEBP, GIF"),
            ("Credibility scoring", "domain heuristic (gov/edu/journals high, blogs low)"),
        ]
        st.markdown(
            "<div class='panel'><div class='ph'>Source Settings</div>"
            + "".join(f"<div class='kv'><span>{e(a)}</span><span title='{e(b)}'>{e(b)}</span></div>" for a, b in kv)
            + "<div class='muted' style='margin-top:8px'>Change these in .env (DEEP_RESEARCH_*).</div></div>",
            unsafe_allow_html=True,
        )
        clipped_panel()


def clipped_panel() -> None:
    """Pages sent from the Chrome extension as sources (needs the control API)."""
    try:
        items = client().clips() if ok else None
    except ControlError:
        items = None
    if items is None:
        body = "<div class='muted'>Clipped pages are unavailable right now.</div>"
    else:
        body = (
            "".join(
                f"<div class='row'><div class='sq c5'>📎</div><div class='tx'><div class='tt'>"
                f"<a href='{e(c['url'])}' target='_blank' style='color:#3b2a20'>{e(c.get('title') or c['url'])}</a></div>"
                f"<div class='ts' style='white-space:normal'>{e(str(c.get('selection') or '')[:200])}</div></div>"
                f"<div class='rt'>{e(local_time(c.get('created_at')))}</div></div>"
                for c in items[:20]
            )
            or "<div class='muted'>Nothing clipped yet. Use the browser extension (extensions/agentic-deep-research-chrome) to send a page here.</div>"
        )
    st.markdown(f"<div class='panel'><div class='ph'>Clipped from browser</div>{body}</div>", unsafe_allow_html=True)


# ----- Tools & Integration -------------------------------------------------------------------------
def page_tools() -> None:
    head("Tools & Integration", "The engine's real tools and providers. Switches show live state; they change with mode and keys.")
    keys = keys_or_none()
    mode = effective_mode()
    server_mode = Settings().research_mode
    mode_label = f"default mode: {mode}" if mode == server_mode else f"dashboard default: {mode} · server: {server_mode}"
    left, right = st.columns([1.4, 1], gap="medium")
    with left, st.container(border=True):
        st.markdown(f"<div class='ph'>Available Tools <span class='muted'>{e(mode_label)}</span></div>", unsafe_allow_html=True)
        for t in tool_catalog(Settings(), keys, mode, prefs.load().get("enabled_tools") or None):
            a, b, c = st.columns([0.5, 4, 1.4], vertical_alignment="center")
            a.markdown(f"<div class='sq c1' style='width:36px;height:36px'>{t['icon']}</div>", unsafe_allow_html=True)
            b.markdown(
                f"<div style='min-width:0'><b>{e(t['name'])}</b><div class='muted ellipsis' title='{e(t['detail'])}'>"
                f"{e(t['detail'])}</div></div>",
                unsafe_allow_html=True,
            )
            c.toggle(t["state"].title(), value=t["state"] == "on", disabled=True, key=f"tool{t['name']}")
        st.markdown(
            "<div class='muted'>Web tools switch on with live mode (Settings → Research). "
            "Academic, YouTube, Reddit and image search run in live mode when the planner routes a task to them "
            "(DEEP_RESEARCH_LIVE_SOURCE_TOOLS). Coming-soon tools are not faked.</div>",
            unsafe_allow_html=True,
        )
    with right, st.container(border=True):
        st.markdown("<div class='ph'>Provider Health</div>", unsafe_allow_html=True)
        rows = provider_health(Settings(), keys, ok)
        st.markdown(
            "".join(
                f"<div class='row'><div class='tx'><div class='tt'>{e(r['name'])}</div><div class='ts' title='{e(r['detail'])}'>{e(r['detail'])}</div></div>"
                f"<div class='rt'><span class='badge {'b-ok' if r['state'] == 'ok' else 'b-off' if r['state'] == 'off' else 'b-bad'}'>"
                f"{e(r['state'])}</span></div></div>"
                for r in rows
            ),
            unsafe_allow_html=True,
        )
    with right, st.container(border=True):
        scale_backends_panel()


@st.cache_data(ttl=60, show_spinner=False)
def _backend_rows() -> list[dict[str, Any]]:
    from deep_research.scale import backend_status

    return backend_status(probe=True)


BACKEND_BADGE = {
    "ok": ("b-ok", "connected"),
    "configured": ("b-ok", "configured"),
    "off": ("b-off", "not configured"),
    "missing-dependency": ("b-bad", "unavailable"),
    "unreachable": ("b-bad", "unreachable"),
    "invalid": ("b-bad", "invalid config"),
}


def scale_backends_panel() -> None:
    """Optional scale backends (queue, database, object storage, tracing, A/B, graph). Real probes, cached 60 s."""
    st.markdown("<div class='ph'>Scale backends <span class='muted'>all optional</span></div>", unsafe_allow_html=True)
    rows = _backend_rows()
    st.markdown(
        "".join(
            f"<div class='row'><div class='tx'><div class='tt'>{e(r['name'])}</div><div class='ts' title='{e(r['detail'])}'>"
            f"{e(r['detail'])}</div></div><div class='rt'><span class='badge {BACKEND_BADGE.get(r['state'], ('b-bad', ''))[0]}'>"
            f"{e(BACKEND_BADGE.get(r['state'], ('', r['state']))[1])}</span></div></div>"
            for r in rows
        ),
        unsafe_allow_html=True,
    )
    down = [r["name"] for r in rows if r["state"] in ("missing-dependency", "unreachable", "invalid")]
    if rows and rows[0]["name"].startswith("Job queue") and rows[0]["state"] in ("missing-dependency", "unreachable"):
        st.info(
            "Job queue fallback active: new runs execute in-process in the control API until the queue is "
            "reachable again (each run's log notes the fallback)."
        )
    if down:
        st.warning("Unavailable: " + ", ".join(down) + ". Fix the setting, or unset it to use the built-in default (see docs/SCALE.md).")
    if st.button("Re-check backends", key="recheck_backends", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
        _backend_rows.clear()
        st.rerun()


# ----- Settings ------------------------------------------------------------------------------------------
def profile_form() -> None:
    """Saved topics, preferred/blocked sources, blocked domains and default depth (applied to every new run)."""
    p = load_profile(assistant())
    st.markdown("<div class='ph'>Profile &amp; research preferences</div>", unsafe_allow_html=True)
    tools = list(SOURCE_TOOLS)
    name = st.text_input("Display name", p.display_name, max_chars=80)
    topics = st.text_area("Saved topics (one per line)", "\n".join(p.saved_topics))
    a, b = st.columns(2)
    label = {t: f"{t.replace('_', ' ').title()} ({SOURCE_TOOLS[t][0]})" for t in tools}
    preferred = a.multiselect("Preferred sources (always consulted)", tools, p.preferred_sources, format_func=lambda t: label[t])
    blocked = b.multiselect("Blocked sources (never used)", tools, p.blocked_sources, format_func=lambda t: label[t])
    domains = st.text_input("Blocked domains (comma separated)", ", ".join(p.blocked_domains), placeholder="example.com, spam.net")
    depth = st.radio(
        "Default depth",
        list(DEPTHS),
        index=list(DEPTHS).index(p.default_depth),
        horizontal=True,
        format_func=lambda d: f"{d.title()} ({DEPTHS[d][0]} iteration{'s' if DEPTHS[d][0] > 1 else ''}, {DEPTHS[d][1]} results)",
    )
    st.markdown(
        "<div class='muted'>Applied by the planner to every new run: blocked sources are disabled, a preferred "
        "source is always planned, blocked domains are dropped from results.</div>",
        unsafe_allow_html=True,
    )
    if st.button("Save profile", type="primary", key="saveprofile", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
        act(
            lambda: save_profile(
                assistant(),
                UserProfile.model_validate(
                    dict(
                        display_name=name,
                        saved_topics=[x for x in topics.splitlines() if x.strip()],
                        preferred_sources=preferred,
                        blocked_sources=blocked,
                        blocked_domains=[d for d in domains.split(",") if d.strip()],
                        default_depth=depth,
                    )
                ),
            )
        )


def _bench_value(row: BenchmarkRow) -> str:
    """Measured rows show a real number; skipped rows say skipped and never a fake 0."""
    if row.status != "measured" or row.value is None:
        return "<span class='muted'>skipped</span>"
    return f"{e(str(row.value))} <span class='muted'>{e(row.unit)}</span>"


def _bench_row(row: BenchmarkRow) -> str:
    reason = sanitize_text(row.reason or "", demo_mode=DEMO)
    if row.status == "measured":
        status = "<span class='b-ok badge'>measured</span>"
    else:
        status = f"<span class='b-off badge'>skipped</span><div class='muted'>{e(reason)}</div>"
    style = " style='color:var(--mut)'" if row.status != "measured" else ""
    return (
        f"<tr{style}><td>{e(row.capability)}</td><td>{e(row.metric)}</td><td>{_bench_value(row)}</td>"
        f"<td>{e(sanitize_text(row.fixture, demo_mode=DEMO))}</td><td>{status}</td></tr>"
    )


def _runs_for_totals(selected: dict[str, Any] | None) -> list[dict[str, Any]]:
    runs = list(runs_cache)
    if not selected or not selected.get("run_id"):
        return runs
    run_id = str(selected["run_id"])
    if any(str(run.get("run_id")) == run_id for run in runs):
        return [selected if str(run.get("run_id")) == run_id else run for run in runs]
    return [selected, *runs]


def _render_trust(run: dict[str, Any] | None, *, key_prefix: str) -> None:
    """Trust panels for one run. The claim picker only changes which recorded claim is shown."""

    bundle = trust_bundle(
        run,
        _runs_for_totals(run),
        health=read_system_health(),
        test_counts=load_test_counts(default_test_counts_path(ROOT)),
    )
    claims_raw = bundle.get("claims")
    claims = claims_raw if isinstance(claims_raw, dict) else {}
    raw_items = claims.get("items")
    items = [item for item in raw_items if isinstance(item, dict)] if isinstance(raw_items, list) else []
    index = 0
    if items:
        index = int(
            st.selectbox(
                "Claim",
                list(range(len(items))),
                format_func=lambda i: str(items[i].get("picker") or "claim"),
                key=f"{key_prefix}_claim",
            )
        )
    st.markdown(render_trust_html(bundle, claim_index=index), unsafe_allow_html=True)


def _selected_trust_run() -> dict[str, Any] | None:
    runs = [run for run in runs_cache if run.get("run_id")]
    if not runs:
        return None
    labels = {str(run["run_id"]): title_of(run) for run in runs}
    ids = list(labels)
    requested = str(Q.get("run") or "")
    default = ids.index(requested) if requested in ids else 0
    chosen = st.selectbox("Run", ids, index=default, format_func=lambda run_id: f"{labels[run_id]} ({run_id})")
    return next(run for run in runs if str(run["run_id"]) == str(chosen))


def page_trust() -> None:
    head("Trust", "Why a saved report can be trusted, and how this process is configured. Nothing here is invented.")
    st.caption(
        "Publication, claims, timeline, cost, freshness and contradictions come from the selected run. "
        "System health is read from settings. Test counts come from a generated file. "
        "A missing figure stays 'not available'."
    )
    _render_trust(_selected_trust_run(), key_prefix="trust_page")


def page_audit() -> None:
    head("Audit", "Who approved, rejected or changed what, and when. Read from the control API with your token's tenant scope.")
    if not ok:
        st.warning("Control API is offline. Start it with scripts/start-dashboard.ps1.")
        return
    f1, f2, f3, f4 = st.columns([2, 2, 1, 1])
    run_filter = f1.text_input("Run id", key="audit_run", placeholder="full id or first characters")
    limit = f3.selectbox("Fetch latest", AUDIT_LIMITS, index=1, key="audit_limit", help="How many recent events to ask the API for.")
    size = f4.selectbox("Rows per page", AUDIT_PAGE_SIZES, index=0, key="audit_size")
    try:
        events = client().audit(int(limit))
    except ControlError as exc:
        safe_error(exc)
        st.caption("The audit log needs an admin-level token (provider.configure).")
        return
    actions = audit_actions(events)
    action = f2.selectbox("Action", ["All", *actions], key="audit_action")
    t_log, t_appr = st.tabs(["Audit log", "Approval history"])
    with t_log:
        shown = filter_audit(events, run_id=str(run_filter), action="" if action == "All" else str(action))
        rows = audit_rows(shown)
        if DEMO:
            rows = [{k: sanitize_text(v, demo_mode=True) for k, v in r.items()} for r in rows]
        pages = max(1, -(-len(rows) // int(size)))
        pg = st.number_input("Page", 1, pages, 1, key="audit_page") if pages > 1 else 1
        part, pg, pages = paginate(rows, int(pg), int(size))
        st.caption(f"{len(rows)} of {len(events)} events · page {pg}/{pages} · times in your display time zone (Settings → General)")
        if part:
            st.dataframe(part, width="stretch", hide_index=True)
        else:
            st.markdown("<div class='muted'>No audit events match these filters.</div>", unsafe_allow_html=True)
    with t_appr:
        try:
            decisions = client().approvals(None, int(limit))
        except ControlError as exc:
            safe_error(exc)
            decisions = []
        decisions = filter_audit(decisions, run_id=str(run_filter))
        arows = approval_rows(decisions)
        if DEMO:
            arows = [{k: sanitize_text(v, demo_mode=True) for k, v in r.items()} for r in arows]
        apages = max(1, -(-len(arows) // int(size)))
        apg = st.number_input("Page ", 1, apages, 1, key="appr_page") if apages > 1 else 1
        apart, apg, apages = paginate(arows, int(apg), int(size))
        st.caption(f"{len(arows)} step decisions · page {apg}/{apages} · auto = low-risk auto-approval, manual = a person")
        if apart:
            st.dataframe(apart, width="stretch", hide_index=True)
        else:
            st.markdown("<div class='muted'>No step decisions recorded yet.</div>", unsafe_allow_html=True)


def _artifact_viewer(item: dict[str, Any]) -> None:
    """View toggle + download button for one listed artifact (bytes come from the control API only)."""
    key = str(item["key"])
    ext = artifact_ext(key)
    c1, c2 = st.columns(2)
    viewable = artifact_viewable(item)
    want_view = c1.toggle(
        "👁 View",
        key=f"art_view_{key}",
        disabled=not viewable,
        help=None if viewable else "Only small text formats (md, json, html) can be shown here; download the file instead.",
    )
    if not artifact_downloadable(item):
        c2.caption("Too large to download here.")
        return
    try:
        data = client().download_artifact(key)
    except (ControlError, ValueError) as exc:
        safe_error(exc)
        return
    c2.download_button(
        "⤓ Download",
        data,
        file_name=key.rsplit("/", 1)[-1],
        mime=ARTIFACT_MIME.get(ext, "application/octet-stream"),
        key=f"art_dl_{key}",
        width="stretch",
    )
    if want_view:
        text = sanitize_text(decode_preview(data), demo_mode=DEMO)
        if ARTIFACT_TEXT_TYPES.get(ext) == "markdown":
            st.markdown(text)
        else:
            st.code(text, language="json" if ext == "json" else None)


def _artifact_save_form() -> None:
    st.markdown("<div class='ph'>Save a report to the artifact store</div>", unsafe_allow_html=True)
    candidates = runs_with_reports(runs_cache)
    if not candidates:
        st.markdown("<div class='muted'>No finished run with a report yet.</div>", unsafe_allow_html=True)
        return
    a, b = st.columns([3, 1])
    idx = a.selectbox(
        "Run",
        range(len(candidates)),
        key="art_save_run",
        format_func=lambda i: f"{str(candidates[i]['run_id'])[:8]} · {shorten(title_of(candidates[i]), 70)}",
    )
    out_fmt = b.selectbox("Format", ["md", "json", "html", "pdf", "docx", "pptx"], key="art_save_fmt")
    if st.button("Save to artifact store", type="primary", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
        act(lambda: client().save_artifact(str(candidates[int(idx)]["run_id"]), str(out_fmt)))


def page_artifacts() -> None:
    head("Artifacts", "Exported reports saved in the artifact store. Listed through the control API with your token's tenant scope.")
    if not ok:
        st.warning("Control API is offline. Start it with scripts/start-dashboard.ps1.")
        return
    try:
        items = client().list_artifacts()
    except ControlError as exc:
        safe_error(exc)
        st.caption("Listing artifacts needs an admin-level token (provider.configure) and a reachable artifact store.")
        return
    f1, f2 = st.columns([3, 1])
    run_filter = f1.text_input("Run id", key="art_run", placeholder="full id or first characters")
    formats = sorted({artifact_ext(str(i.get("key", ""))) for i in items if isinstance(i, dict)} - {""})
    fmt = f2.selectbox("Format", ["All", *formats], key="art_fmt")
    shown = filter_artifacts(items, run_id=str(run_filter), fmt="" if fmt == "All" else str(fmt))
    rows = artifact_rows(shown)
    st.caption(f"{len(rows)} of {len(items)} artifacts · newest first · times in your display time zone (Settings → General)")
    with st.container(border=True):
        st.markdown("<div class='ph'>Saved artifacts</div>", unsafe_allow_html=True)
        if not rows:
            st.markdown(
                "<div class='muted'>No artifacts yet. Save a finished report below, or use Export on a report page.</div>",
                unsafe_allow_html=True,
            )
        else:
            st.dataframe([{k: v for k, v in r.items() if k != "Key"} for r in rows], width="stretch", hide_index=True)
            labels = [f"{r['File']} · run {r['Run']} · {r['Size']}" for r in rows]
            pick = st.selectbox("Artifact", range(len(rows)), format_func=lambda i: labels[i], key="art_pick")
            _artifact_viewer(shown[int(pick)])
    with st.container(border=True):
        _artifact_save_form()


def _sched_flash(text: str, run_id: str = "") -> None:
    st.session_state["sched_flash"] = (text, run_id)


def _sched_do(fn: Any, ok_text: Any) -> bool:
    """Run one Schedules API call; remember a success note (shown after the rerun) or show the error."""
    try:
        result = fn()
    except (ControlError, ValueError, KeyError) as exc:
        if schedules_unavailable(exc):
            st.session_state["sched_flash"] = (SCHEDULES_UNAVAILABLE, "")
        else:
            safe_error(exc)
        return False
    run_id = str(result.get("run_id") or "") if isinstance(result, dict) else ""
    _sched_flash(ok_text(result) if callable(ok_text) else str(ok_text), run_id)
    return True


def _sched_toggle(schedule_id: str, name: str, key: str) -> None:
    """Enable/Disable switch callback: PATCH {enabled} and roll the switch back when the API refuses."""
    want = bool(st.session_state.get(key))
    try:
        client().update_schedule(schedule_id, enabled=want)
    except (ControlError, ValueError) as exc:
        st.session_state[key] = not want
        _sched_flash(f"Could not change '{shorten(name, 40)}': {sanitize_text(shorten(str(exc), 160), demo_mode=DEMO)}")
        return
    _sched_flash(f"'{shorten(name, 40)}' {'enabled' if want else 'disabled'}.")


def _sched_ask_delete(schedule_id: str) -> None:
    st.session_state["sched_del"] = schedule_id


def _sched_cancel_delete() -> None:
    st.session_state.pop("sched_del", None)


def _sched_confirm_delete(schedule_id: str, name: str) -> None:
    st.session_state.pop("sched_del", None)
    try:
        client().delete_schedule(schedule_id)
    except (ControlError, ValueError) as exc:
        _sched_flash(f"Could not delete '{shorten(name, 40)}': {sanitize_text(shorten(str(exc), 160), demo_mode=DEMO)}")
        return
    _sched_flash(f"Deleted '{shorten(name, 40)}'.")


def _schedule_form() -> None:
    st.markdown("<div class='ph'>New schedule</div>", unsafe_allow_html=True)
    a, b = st.columns([1, 2])
    name = a.text_input("Name", key="sched_name", max_chars=SCHEDULE_NAME_MAX, placeholder="Morning gold market news", disabled=DEMO)
    query = b.text_area(
        "Research question",
        key="sched_query",
        max_chars=SCHEDULE_QUERY_MAX,
        height=90,
        disabled=DEMO,
        placeholder="What changed in the gold market in the last 24 hours?",
    )
    c1, c2, c3, c4, c5 = st.columns([1.2, 1, 1, 1, 1.6])
    freq = c1.selectbox("Frequency", SCHEDULE_FREQUENCIES, index=1, key="sched_freq", format_func=str.capitalize, disabled=DEMO)
    weekday = (
        c2.selectbox("Weekday", range(7), key="sched_wd", format_func=lambda i: SCHEDULE_WEEKDAYS[i], disabled=DEMO)
        if freq == "weekly"
        else None
    )
    hour = c3.number_input("Hour (0-23)", 0, 23, 8, key="sched_hour", disabled=DEMO) if freq != "hourly" else None
    minute = c4.number_input("Minute (0-59)", 0, 59, 0, key="sched_min", disabled=DEMO)
    zone = c5.text_input("Time zone", DEFAULT_SCHEDULE_TZ, key="sched_tz", disabled=DEMO, help="IANA name, default Asia/Kolkata (IST).")
    enabled = st.toggle("Enabled", True, key="sched_enabled", disabled=DEMO)
    if freq == "hourly":
        st.caption(f"Runs every hour at :{int(minute):02d}.")
    if st.button("Create schedule", type="primary", key="sched_create", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
        try:
            payload = build_schedule_payload(
                name=name, query=query, frequency=freq, minute=minute, hour=hour, weekday=weekday, timezone=zone, enabled=enabled
            )
        except ValueError as exc:
            safe_error(exc)
            return
        if _sched_do(lambda: client().create_schedule(**payload), f"Created schedule '{shorten(payload['name'], 40)}'."):
            st.rerun()


def _schedule_manage(rows: list[dict[str, str]], shown: list[dict[str, Any]]) -> None:
    """One compact row per schedule: switch, Run now, Delete (with confirm)."""
    st.markdown("<div class='ph'>Manage</div>", unsafe_allow_html=True)
    for row, item in zip(rows, shown):
        sid, name = row["Id"], str(item.get("name") or "schedule")
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([5, 1.4, 1.2, 1.2], vertical_alignment="center")
            last = (
                f" \u00b7 <a target='_self' href='{link('researches', run=row['RunId'], view='live')}'>last run \u2192</a>"
                if row["RunId"] and not DEMO
                else ""
            )
            c1.markdown(
                f"<b>{e(sanitize_text(row['Name'], demo_mode=DEMO))}</b> \u00b7 {e(row['When'])}<br>"
                f"<span class='muted'>next {e(row['Next run'])} \u00b7 last {e(row['Last run'])} ({e(row['Last status'])})</span>{last}",
                unsafe_allow_html=True,
            )
            # The server state is part of the key, so the switch always reflects what the API reports.
            tkey = f"sched_on_{sid}_{int(bool(item.get('enabled')))}"
            c2.toggle(
                "Enabled",
                value=bool(item.get("enabled")),
                key=tkey,
                disabled=DEMO,
                help=DEMO_LOCK_HELP if DEMO else "Switch this schedule on or off.",
                on_change=_sched_toggle,
                args=(sid, name, tkey),
            )
            if c3.button(
                "\u25b6 Run now",
                key=f"sched_run_{sid}",
                disabled=DEMO,
                width="stretch",
                help=DEMO_LOCK_HELP if DEMO else "Start this research immediately.",
            ):
                if _sched_do(
                    lambda: client().run_schedule_now(sid),
                    lambda r: f"Started run {str(r.get('run_id') or '')[:12]} for '{shorten(name, 40)}'.",
                ):
                    st.rerun()
            c4.button(
                "\U0001f5d1 Delete",
                key=f"sched_del_{sid}",
                disabled=DEMO,
                width="stretch",
                help=DEMO_LOCK_HELP if DEMO else "Delete this schedule (asks to confirm).",
                on_click=_sched_ask_delete,
                args=(sid,),
            )
            if st.session_state.get("sched_del") == sid and not DEMO:
                st.warning(f"Delete '{shorten(name, 60)}'? Its past runs and reports are kept, but it will not run again.")
                y, n, _ = st.columns([1, 1, 4])
                y.button("Confirm delete", key=f"sched_yes_{sid}", type="primary", on_click=_sched_confirm_delete, args=(sid, name))
                n.button("Cancel", key=f"sched_no_{sid}", on_click=_sched_cancel_delete)


def page_schedules() -> None:
    head("Schedules", "Research that runs by itself at a set time. Times are shown in your display time zone (IST by default).")
    flash = st.session_state.pop("sched_flash", None)
    if flash:
        text, run_id = flash
        (st.info if text == SCHEDULES_UNAVAILABLE or text.startswith("Could not") else st.success)(sanitize_text(text, demo_mode=DEMO))
        if run_id and not DEMO:
            st.markdown(
                f"<a class='btn' target='_self' href='{link('researches', run=run_id, view='live')}'>Open run \u2192</a>",
                unsafe_allow_html=True,
            )
    if not ok:
        st.warning("Control API is offline. Start it with scripts/start-dashboard.ps1.")
        return
    try:
        items = client().list_schedules()
    except ControlError as exc:
        if schedules_unavailable(exc):
            st.info(SCHEDULES_UNAVAILABLE)
            st.caption("This control API has no /control/schedules routes yet. Update the server, then reload this page.")
        else:
            safe_error(exc)
            st.caption("Listing schedules needs a valid control token for your tenant.")
        return
    rows = schedule_rows(items)
    shown = [i for i in items if isinstance(i, dict)]
    if DEMO:
        rows = [{k: sanitize_text(v, demo_mode=True) for k, v in r.items()} for r in rows]
    on = sum(1 for i in shown if i.get("enabled"))
    st.caption(f"{len(rows)} schedules \u00b7 {on} enabled \u00b7 each run appears under My Researches and in Artifacts when finished")
    with st.container(border=True):
        st.markdown("<div class='ph'>Scheduled research</div>", unsafe_allow_html=True)
        if not rows:
            st.markdown("<div class='muted'>No schedules yet. Create one below.</div>", unsafe_allow_html=True)
        else:
            st.dataframe([{k: v for k, v in r.items() if k not in ("Id", "RunId")} for r in rows], width="stretch", hide_index=True)
    if rows:
        _schedule_manage(rows, shown)
    with st.container(border=True):
        _schedule_form()


def page_health() -> None:
    head("Health", "Live status of the research API and the control API (read-only checks).")
    c1, c2 = st.columns([1, 5], vertical_alignment="center")
    c1.button("↻ Refresh", type="primary", key="health_refresh")  # any click reruns the script, which re-checks
    report = health_report(None, client().base_url, os.environ.get("DEEP_RESEARCH_CONTROL_TOKEN", ""))
    up = sum(1 for r in report["rows"] if r["ok"])
    badge_cls = "b-ok" if report["ok"] else "b-wait"
    c2.markdown(
        f"<span class='badge {badge_cls}'>{'🟢 All systems up' if report['ok'] else '🔴 Attention needed'}</span> "
        f"<span class='muted'>{up}/{len(report['rows'])} checks passing · last checked {e(report['checked_at'])}</span>",
        unsafe_allow_html=True,
    )
    with st.container(border=True):
        st.markdown("<div class='ph'>Endpoints</div>", unsafe_allow_html=True)
        st.dataframe(health_table(report), width="stretch", hide_index=True)
        st.caption(
            f"Research API {sanitize_text(report['research_url'], demo_mode=DEMO)} · "
            f"Control API {sanitize_text(report['control_url'], demo_mode=DEMO)} · "
            "/ready is 200 only when PostgreSQL answers · /control/settings checks that this dashboard's token is accepted."
        )
        for r in report["rows"]:
            if not r["ok"]:
                st.markdown(f"<div class='muted'>🔴 {e(r['service'])} {e(r['path'])}: {e(r['detail'])}</div>", unsafe_allow_html=True)


def page_benchmarks() -> None:
    """Read-only view of every committed benchmark result file."""
    head(
        "Benchmarks",
        "Measured results committed under docs/benchmarks/results/. Read-only: this page never runs a benchmark or calls a database.",
    )
    st.caption("Synthetic fixtures, local laptop measurements; not production or real-world accuracy claims. Details: docs/benchmarks/*.md")
    data = load_benchmarks()
    for message in data.errors:
        st.warning(f"Benchmark results issue: {message}")
    if not data.suites:
        st.info("No benchmark result files could be read. Expected docs/benchmarks/results/*.json.")
        return
    for suite in data.suites:
        label = SUITE_LABELS.get(suite.suite, suite.suite)
        rows = "".join(_bench_row(row) for row in suite.results)
        st.markdown(
            "<div class='panel'>"
            f"<div class='ph'>{e(label)} <span class='muted'>generated {e(suite.generated_at)} · sha {e(suite.git_sha[:7])}</span></div>"
            "<table style='width:100%;border-collapse:collapse;font-size:.78rem'>"
            "<thead><tr><th align='left'>capability</th><th align='left'>metric</th><th align='left'>value</th>"
            "<th align='left'>fixture</th><th align='left'>status</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div>",
            unsafe_allow_html=True,
        )


SETTINGS_TABS = {
    "general": "General",
    "research": "Research",
    "profile": "Profile & Preferences",
    "reminders": "Reminders",
    "account": "Account",
}


def settings_default_tab(tab: str | None) -> str | None:
    """Label of the Settings tab to open for ``?tab=<slug>`` (e.g. the Reminders 'Manage' link); None = first tab."""
    return SETTINGS_TABS.get((tab or "").strip().lower())


def page_settings() -> None:
    head("Settings", "Customize defaults, research policy and API keys. Keys are write-only and never shown.")
    t = st.tabs(list(SETTINGS_TABS.values()), default=settings_default_tab(Q.get("tab")))
    p = prefs.load()
    s = Settings()
    with t[0], st.container(border=True):
        st.markdown("<div class='ph'>General Settings</div>", unsafe_allow_html=True)
        a, b = st.columns(2)
        themes = list(_THEMES)
        saved_theme = str(p.get("theme") or "Warm paper")
        theme = a.selectbox("Theme", themes, index=themes.index(saved_theme) if saved_theme in themes else 0)
        from zoneinfo import available_timezones

        zones = sorted(available_timezones())
        saved_zone = str(p.get("display_tz") or "Asia/Kolkata")
        zone = b.selectbox(
            "Time zone",
            zones,
            index=zones.index(saved_zone) if saved_zone in zones else zones.index("Asia/Kolkata"),
            help="Used for every timestamp shown in the dashboard.",
        )
        mode = a.selectbox(
            "Default research mode",
            ["offline", "live"],
            index=["offline", "live"].index(p["default_mode"]),
            format_func=lambda m: "Live (free web + models)" if m == "live" else "Offline demo (no network)",
            help="Offline = synthetic demo data; live = real web search.",
        )
        lim = b.number_input("Items in Recent Researches", 3, 15, int(p["list_limit"]))
        st.markdown("<div class='ph' style='margin-top:10px'>Enabled source tools</div>", unsafe_allow_html=True)
        saved_tools = p.get("enabled_tools") or [tool_id for tool_id, *_ in SOURCE_TOOL_ROWS]
        tool_cols = st.columns(2)
        chosen_tools: list[str] = []
        for index, (tool_id, name, _detail, icon, _label) in enumerate(SOURCE_TOOL_ROWS):
            if tool_cols[index % 2].checkbox(f"{icon} {name}", value=tool_id in saved_tools, key=f"tool_{tool_id}"):
                chosen_tools.append(tool_id)
        st.caption(
            "Default selection for New Research → 🔵 Pre-select (you can still change it per run). "
            "🟢 Auto and 🟡 Step-by-step runs use the tools configured on the server (LIVE_SOURCE_TOOLS); "
            "these boxes do not change them."
        )
        if st.button("Save Changes", type="primary", key="savegen"):
            act(
                lambda: prefs.save(
                    default_mode=mode, list_limit=int(lim), theme=theme, display_tz=zone, enabled_tools=chosen_tools, demo_mode=False
                )
            )
    with t[0], st.container(border=True, key="build_info_panel"):
        st.markdown("<div class='ph'>Version &amp; build</div>", unsafe_allow_html=True)
        info = cached_build_info()
        st.markdown(
            "".join(
                f"<div class='muted'><b>{e(label)}:</b> {e(info.get(field, ''))}</div>"
                for label, field in (
                    ("App", "app_name"),
                    ("Version", "version"),
                    ("Environment", "environment"),
                    ("Commit", "commit"),
                    ("Source", "source"),
                )
            ),
            unsafe_allow_html=True,
        )
    with t[1]:
        a, b = st.columns(2, gap="medium")
        with a, st.container(border=True):
            st.markdown("<div class='ph'>Approval policy</div>", unsafe_allow_html=True)
            if ok:
                cur = client().settings()
                am = st.toggle(STEP_LABEL, value=cur.get("approval_mode", False), help=STEP_HELP, key="set_step_approval")
                st.markdown(
                    "<div class='muted'>Default for new runs (saved, survives restarts). New Research can "
                    "change it for a single run.</div>",
                    unsafe_allow_html=True,
                )
                lo = st.toggle(
                    "Auto-approve low-risk steps",
                    value=cur.get("auto_approve_low_risk", False),
                    disabled=DEMO,
                    help=DEMO_LOCK_HELP if DEMO else None,
                )
                st.markdown(
                    "<div class='note'>Auto-approved: planning, analysis, evaluation and reporting. "
                    "Research tasks (they fetch external web pages) and high-risk or unknown steps "
                    "always wait for a human.</div>",
                    unsafe_allow_html=True,
                )
                if st.button("Save policy", type="primary", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
                    act(lambda: client().update_settings(approval_mode=am, auto_approve_low_risk=lo))
            else:
                st.warning("Control API is offline. Start it with scripts/start-dashboard.ps1.")
        with b, st.container(border=True):
            st.markdown("<div class='ph'>Engine limits</div>", unsafe_allow_html=True)
            kv = [
                ("Search provider", s.search_provider),
                ("Agent mode", s.agent_mode),
                ("Text model", s.openrouter_model),
                ("Vision model", s.openrouter_vision_model),
                ("Max iterations", str(s.max_research_iterations)),
                ("Tool / model calls", f"{s.max_tool_calls_total} / {s.max_model_calls_total}"),
                ("Time limit", f"{int(s.max_research_time_seconds)} s"),
            ]
            st.markdown(
                "".join(f"<div class='kv'><span>{e(x)}</span><span title='{e(y)}'>{e(y)}</span></div>" for x, y in kv)
                + "<div class='muted' style='margin-top:8px'>Change these in .env (DEEP_RESEARCH_*).</div>",
                unsafe_allow_html=True,
            )
    with t[2], st.container(border=True):
        profile_form()
    with t[3], st.container(border=True):
        st.markdown(
            "<div class='ph'>Reminders</div><div class='muted'>Local only: shown on the Dashboard, never sent by email or push.</div>",
            unsafe_allow_html=True,
        )
        reminder_rows(notes.list_reminders())
        reminder_form(None)
    with t[4], st.container(border=True):
        st.markdown("<div class='ph'>API keys</div>", unsafe_allow_html=True)
        if not ok:
            st.warning("Control API is offline.")
            return
        keys = client().keys().get("keys", {})
        st.markdown(
            "".join(
                f"<div class='kv'><span>{e(n)}</span><span><span class='badge {'b-ok' if i.get('configured') else 'b-off'}'>"
                f"{e(i.get('masked') or 'not set')}</span></span></div>"
                for n, i in keys.items()
            ),
            unsafe_allow_html=True,
        )
        st.write("")
        a, b = st.columns([1, 2])
        name = a.selectbox("Key to update", list(keys))
        value = b.text_input(
            "New value",
            type="password",
            placeholder="paste the key, it is never shown again",
            disabled=DEMO,
            help=DEMO_LOCK_HELP if DEMO else None,
        )
        if st.button("Save key", type="primary", disabled=DEMO, help=DEMO_LOCK_HELP if DEMO else None):
            act(lambda: client().set_key(name, value))
        st.markdown(
            "<div class='muted'>Saved to the local key store (file mode 0600). New keys apply on the next run.</div>",
            unsafe_allow_html=True,
        )


LOADER_HTML = (
    "<style>@keyframes adr-spin{to{transform:rotate(360deg)}}"
    ".adr-loader{position:fixed;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;"
    "z-index:9999;pointer-events:none}"
    ".adr-loader .ring{width:64px;height:64px;border:6px solid rgba(194,89,58,.18);border-top-color:#c2593a;"
    "border-radius:50%;animation:adr-spin .9s linear infinite}"
    ".adr-loader .lt{margin-top:14px;color:#5c4636;font-size:1.05rem}"
    "[data-testid='stStatusWidget']{visibility:hidden}</style>"
    "<div class='adr-loader'><div class='ring'></div><div class='lt'>Loading…</div></div>"
)

view, rid = Q.get("view"), Q.get("run")
_loader = st.empty()
_loader.markdown(LOADER_HTML, unsafe_allow_html=True)


def _is_client_disconnect(exc: BaseException) -> bool:
    """True for a browser/client disconnect (Windows WinError 10054) anywhere in the chain."""

    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(current, "winerror", None) == 10054 or getattr(current, "errno", None) == 10054:
            return True
        current = current.__cause__ or current.__context__
    return False


try:
    if view in ("live", "report") and rid:
        (live_view if view == "live" else report_view)(rid)
    else:
        {
            "dashboard": page_dashboard,
            "new": page_new,
            "researches": page_researches,
            "reports": page_reports,
            "knowledge": page_knowledge,
            "sources": page_sources,
            "tools": page_tools,
            "learning": page_learning,
            "benchmarks": page_benchmarks,
            "trust": page_trust,
            "audit": page_audit,
            "artifacts": page_artifacts,
            "schedules": page_schedules,
            "health": page_health,
            "settings": page_settings,
        }[page]()
except Exception as exc:  # noqa: BLE001 - a closed browser tab must not dump a traceback
    if _is_client_disconnect(exc):
        logger.warning("Client disconnected (WinError 10054) while rendering page=%s; aborting this rerun.", page)
    else:
        raise
finally:
    _loader.empty()
