"""Versioned prompt templates."""

from app.lm.prompts import analyze, check, flow, grade, intro, opening

VERSIONS = {
    "check": check.PROMPT_VERSION,
    "check_text": check.PROMPT_VERSION_TEXT,
    "flow": flow.PROMPT_VERSION,
    "flow_text": flow.PROMPT_VERSION_TEXT,
    "flow_text_v3": flow.PROMPT_VERSION_TEXT_V3,
    "flow_v4": flow.PROMPT_VERSION_TEXT_V4,
    "flow_v41": flow.PROMPT_VERSION_TEXT_V41,
    "flow_v5": flow.PROMPT_VERSION_TEXT_V5,
    "check_v4": check.PROMPT_VERSION_V4,
    "check_text_v4": check.PROMPT_VERSION_TEXT_V4,
    "opening": opening.PROMPT_VERSION,
    "grade_categories": grade.PROMPT_VERSION_CATEGORIES,
    "check_v3": check.PROMPT_VERSION_V3,
    "check_text_v3": check.PROMPT_VERSION_TEXT_V3,
    "intro": intro.PROMPT_VERSION,
    "analyze_v2": analyze.PROMPT_VERSION_V2,
    "analyze_v3": analyze.PROMPT_VERSION_V3,
    "analyze_v4": analyze.PROMPT_VERSION_V4,
    "analyze_v5": analyze.PROMPT_VERSION_V5,
    "analyze_v6": analyze.PROMPT_VERSION_V6,
    "grade": grade.PROMPT_VERSION,
    "analyze": analyze.PROMPT_VERSION,
}

__all__ = ["VERSIONS", "analyze", "check", "flow", "grade", "intro", "opening"]
