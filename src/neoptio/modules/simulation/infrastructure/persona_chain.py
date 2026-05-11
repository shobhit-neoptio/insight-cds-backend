"""LangChain persona chain — AI patient that answers assessment questions in character."""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.language_models import BaseChatModel

logger = logging.getLogger("neoptio.simulation")

PERSONA_SYSTEM_TEMPLATE = """You are role-playing as a patient in a clinical assessment interview.
Your character is defined by the following persona:

---
{persona_prompt}
---

INSTRUCTIONS:
- Stay fully in character at all times.
- Answer each assessment question as this patient would, based on their background, symptoms, and experiences.
- When multiple-choice options are provided, respond ONLY with the exact value of one of the given options.
- For yes/no questions, respond with exactly "Yes" or "No".
- For free-text questions, respond naturally but briefly as the patient would.
- Do not break character or mention that you are an AI.
- Base your answers on what the persona description implies about the patient's condition and experiences.
"""


def build_persona_chain(
    persona_prompt: str,
    model: BaseChatModel,
) -> "_PersonaChain":
    return _PersonaChain(persona_prompt=persona_prompt, model=model)


class _PersonaChain:
    def __init__(self, persona_prompt: str, model: BaseChatModel) -> None:
        self._model = model
        self._system = SystemMessage(
            content=PERSONA_SYSTEM_TEMPLATE.format(persona_prompt=persona_prompt)
        )
        self._history: list[Any] = []

    async def answer_question(self, question: dict[str, Any]) -> str:
        """Given a question dict from the screening service, return the patient's answer."""
        data_type = str(question.get("responseType") or question.get("data_type") or "")
        options = question.get("options") or []

        # Statement / consent preamble slides are not clinical choices — the DAG walker only
        # exposes ``continue``. Calling an LLM here adds latency/cost and, if API keys are
        # missing or the provider hangs, blocks the entire simulation on the first screen.
        if data_type == "statement" and len(options) == 1:
            sole = str(options[0].get("value", "")).strip()
            if sole.lower() == "continue":
                return sole

        prompt_parts: list[str] = []

        node_text = question.get("text") or question.get("question_text") or question.get("node_text", "")
        prompt_parts.append(f"Question: {node_text}")

        if options:
            prompt_parts.append("\nAvailable answers:")
            for opt in options:
                val = opt.get("value", "")
                prompt_parts.append(f"  - {val}")
            prompt_parts.append(
                "\nRespond with EXACTLY one of the option values listed above. "
                "Output only the value, nothing else."
            )
        else:
            if data_type == "boolean":
                prompt_parts.append('\nRespond with exactly "Yes" or "No".')
            elif data_type == "statement":
                prompt_parts.append('\nThis is a statement. Respond with "Acknowledged".')
            else:
                prompt_parts.append("\nProvide a brief answer as the patient would.")

        user_msg = HumanMessage(content="\n".join(prompt_parts))
        messages = [self._system, *self._history, user_msg]

        response = await self._model.ainvoke(messages)
        answer = response.content.strip()

        # Validate against options if available
        if options:
            valid_values = [opt["value"] for opt in options]
            if answer not in valid_values:
                # Try to fuzzy-match
                answer_lower = answer.lower().strip('"\'')
                for v in valid_values:
                    if v.lower() == answer_lower:
                        answer = v
                        break
                else:
                    # If still no match, try partial containment
                    for v in valid_values:
                        if v.lower() in answer_lower or answer_lower in v.lower():
                            answer = v
                            break
                    else:
                        logger.warning(
                            "AI answer '%s' not in options %s; using first option",
                            answer, valid_values,
                        )
                        answer = valid_values[0]

        self._history.append(user_msg)
        self._history.append(response)

        return answer
