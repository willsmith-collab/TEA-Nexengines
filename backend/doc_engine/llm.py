"""Claude-powered draft generation with TEA org identity + program rules in the system prompt."""
import os
import uuid

from emergentintegrations.llm.chat import LlmChat, StreamDone, TextDelta, UserMessage
from fastapi import HTTPException

from .common import LEADERSHIP, ORG, PARTNERS, PROGRAM_RULES

MODEL = ("anthropic", "claude-sonnet-5-5")


def system_prompt() -> str:
    org = "\n".join(f"- {k.replace('_', ' ').title()}: {v}" for k, v in ORG.items())
    return (
        "You draft formal documents for The Exchange Alliance (TEA). Write clear, professional, legally careful prose.\n"
        f"ORGANIZATION IDENTITY (embed accurately where relevant):\n{org}\n"
        "PMC LEADERSHIP:\n" + "\n".join(f"- {x}" for x in LEADERSHIP) + "\n"
        "STANDARD PROGRAM RULES (reference only when relevant to the document):\n"
        + "\n".join(f"- {x}" for x in PROGRAM_RULES) + "\n"
        "PARTNER ENTITIES: " + "; ".join(PARTNERS) + "\n"
        "OUTPUT RULES: Return only the document body in plain text. Use '## ' for section headings, '- ' for bullets "
        "and **bold** sparingly. Do not include a letterhead block (it is added automatically). Do not invent facts "
        "that were not provided; use a clear [placeholder] when information is missing. End with signature lines "
        "when the document type normally requires them."
    )


def user_prompt(template: dict, title: str, values: dict) -> str:
    fields = "\n".join(f"- {f['label']}: {values.get(f['field_name']) or '[not provided]'}"
                       for f in template.get("variable_fields") or [])
    return (f"DOCUMENT TYPE: {template['document_type']}\nTITLE: {title}\n"
            f"TEMPLATE INSTRUCTIONS:\n{template['base_prompt']}\n\nFIELD VALUES:\n{fields or '- (none)'}")


async def generate(template: dict, title: str, values: dict) -> str:
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"doc-{uuid.uuid4().hex}",
                   system_message=system_prompt()).with_model(*MODEL)
    parts = []
    try:
        async for ev in chat.stream_message(UserMessage(text=user_prompt(template, title, values))):
            if isinstance(ev, TextDelta):
                parts.append(ev.content)
            elif isinstance(ev, StreamDone):
                break
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"AI generation failed: {e}") from e
    text = "".join(parts).strip()
    if not text:
        raise HTTPException(status_code=502, detail="AI returned an empty draft")
    return text
