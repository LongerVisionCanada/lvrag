from pathlib import Path
import re
import yaml


class PersonaError(Exception):
    pass


class PersonaLoader:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def load(self, role):
        if not isinstance(role, str):
            raise PersonaError("Invalid role type")

        if not re.fullmatch(r"[a-z][a-z0-9_]*", role):
            raise PersonaError("Invalid role identifier")

        path = (self.root / role / "persona.yaml").resolve()

        if not path.is_relative_to(self.root):
            raise PersonaError("Persona path escapes root")

        if not path.is_file():
            raise PersonaError("Persona not found")

        cfg = yaml.safe_load(path.read_text(encoding="utf-8"))

        if not isinstance(cfg, dict):
            raise PersonaError("Invalid Persona configuration")

        if cfg.get("id") != role:
            raise PersonaError("Persona role mismatch")

        prompt = cfg.get("prompt")

        if not isinstance(prompt, str) or not prompt.strip():
            raise PersonaError("Empty Persona prompt")

        if len(prompt) > 16000:
            raise PersonaError("Persona prompt too long")

        return prompt

    def normalize_query(self, role, query):
        if not isinstance(query, str):
            raise PersonaError("Invalid query")

        # Validate role against an existing Persona first.
        self.load(role)

        path = (self.root / role / "asr-normalization.yaml").resolve()

        if not path.is_relative_to(self.root):
            raise PersonaError("Normalization path escapes root")

        if not path.exists():
            return query

        if not path.is_file():
            raise PersonaError("Invalid normalization file")

        cfg = yaml.safe_load(path.read_text(encoding="utf-8"))

        if not isinstance(cfg, dict) or cfg.get("ip_id") != role:
            raise PersonaError("Normalization role mismatch")

        rules = cfg.get("replacements")
        if not isinstance(rules, dict) or len(rules) > 100:
            raise PersonaError("Invalid normalization rules")

        result = query

        for before, after in rules.items():
            if not isinstance(before, str) or not before:
                raise PersonaError("Invalid normalization source")
            if not isinstance(after, str) or not after:
                raise PersonaError("Invalid normalization target")
            if len(before) > 100 or len(after) > 100:
                raise PersonaError("Normalization rule too long")
            result = result.replace(before, after)

        return result
