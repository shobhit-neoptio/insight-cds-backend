"""LangChain persona generator — synthesises structured fields into a persona prompt via streaming."""

from __future__ import annotations

import logging
from typing import Any, AsyncIterator

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.language_models import BaseChatModel

logger = logging.getLogger("neoptio.simulation")

GENERATOR_SYSTEM_PROMPT = """\
You are a clinical simulation persona writer. Your job is to synthesise structured \
patient data into a rich, cohesive, first-person persona description that can be \
used to drive an AI patient in a clinical assessment interview.

RULES:
- Write in second person ("You are …").
- Weave ALL provided fields naturally into a flowing narrative — do NOT use bullet lists or headings.
- Include specific details: age, background, symptom descriptions, emotional patterns, \
  communication style, treatment history.
- The persona must be detailed enough that an AI reading it can convincingly role-play \
  this patient during a clinical screening assessment.
- Capture nuance: how the patient feels about treatment, their level of insight, \
  defensive tendencies, speech patterns, and behavioural cues.
- Keep the output between 200-500 words.
- Do NOT add any preamble or meta-commentary — output the persona text directly.
"""


def _format_section(label: str, data: dict[str, Any] | None) -> str:
    if not data:
        return ""
    parts = [f"**{label}**:"]
    for key, value in data.items():
        if value is None or value == "" or value == []:
            continue
        nice_key = key.replace("_", " ").title()
        if isinstance(value, list):
            parts.append(f"  {nice_key}: {', '.join(str(v) for v in value)}")
        else:
            parts.append(f"  {nice_key}: {value}")
    return "\n".join(parts) if len(parts) > 1 else ""


def _build_user_prompt(
    demographics: dict[str, Any] | None = None,
    clinical_profile: dict[str, Any] | None = None,
    psychosocial: dict[str, Any] | None = None,
    treatment_history: dict[str, Any] | None = None,
    presentation_style: dict[str, Any] | None = None,
    behavioral_cues: dict[str, Any] | None = None,
    custom_notes: str | None = None,
) -> str:
    sections = [
        _format_section("Demographics", demographics),
        _format_section("Clinical Profile", clinical_profile),
        _format_section("Psychosocial", psychosocial),
        _format_section("Treatment History", treatment_history),
        _format_section("Presentation Style", presentation_style),
        _format_section("Behavioural Cues", behavioral_cues),
    ]
    body = "\n\n".join(s for s in sections if s)

    if custom_notes and custom_notes.strip():
        body += f"\n\n**Additional Notes**:\n{custom_notes.strip()}"

    return (
        "Generate a detailed patient persona from the following structured data:\n\n"
        + body
    )


def get_llm(
    model_name: str = "claude-3.5-sonnet",
    *,
    temperature: float = 0.7,
    top_p: float = 1.0,
) -> BaseChatModel:
    if model_name.startswith("claude"):
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            model=model_name,
            temperature=temperature,
            top_p=top_p,
            max_tokens=2048,
        )
    else:
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=model_name,
            temperature=temperature,
            top_p=top_p,
            max_tokens=2048,
        )


async def stream_persona(
    llm: BaseChatModel,
    *,
    demographics: dict[str, Any] | None = None,
    clinical_profile: dict[str, Any] | None = None,
    psychosocial: dict[str, Any] | None = None,
    treatment_history: dict[str, Any] | None = None,
    presentation_style: dict[str, Any] | None = None,
    behavioral_cues: dict[str, Any] | None = None,
    custom_notes: str | None = None,
) -> AsyncIterator[str]:
    """Stream persona text tokens from the LLM."""
    user_prompt = _build_user_prompt(
        demographics=demographics,
        clinical_profile=clinical_profile,
        psychosocial=psychosocial,
        treatment_history=treatment_history,
        presentation_style=presentation_style,
        behavioral_cues=behavioral_cues,
        custom_notes=custom_notes,
    )

    messages = [
        SystemMessage(content=GENERATOR_SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ]

    async for chunk in llm.astream(messages):
        text = chunk.content
        if text:
            yield text
