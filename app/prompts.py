from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

AGENTS_PERSONA = (PROMPTS_DIR / "AGENTS_PERSONA.md").read_text(encoding="utf-8")
AGENTS_MEMORY = (PROMPTS_DIR / "AGENTS_MEMORY.md").read_text(encoding="utf-8")
