from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path

from loguru import logger


@dataclass
class ProviderPreset:
    name: str
    provider: str
    category: str
    id: str = ""
    base_url: str = ""
    default_model: str = ""
    website_url: str = ""
    api_key_url: str | None = None
    description: str = ""
    icon_color: str = ""


def _cache_dir() -> Path:
    return Path(__file__).parent.parent.parent / "external" / "cc-switch"


def _preset_id(protocol: str, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug:
        slug = f"preset-{sha1(name.encode('utf-8')).hexdigest()[:8]}"
    return f"{protocol}-{slug}"


def _strip_ts_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    source = re.sub(r"(?<!:)//[^\n]*", "", source)
    return source


def _extract_ts_string(ts: str, key: str) -> str | None:
    m = re.search(rf'{key}\s*:\s*["\']([^"\']*)["\']', ts)
    return m.group(1) if m else None


def _extract_ts_env(ts: str, key: str) -> str | None:
    m = re.search(rf'{key}\s*:\s*"([^"]*)"', ts)
    if m and m.group(1):
        return m.group(1)
    return None


def _split_ts_objects(text: str) -> list[str]:
    objects: list[str] = []
    depth = 0
    start = -1
    in_string = False
    string_char = ""

    for i, ch in enumerate(text):
        if ch in ('"', "'") and (i == 0 or text[i - 1] != "\\"):
            if not in_string:
                in_string = True
                string_char = ch
            elif ch == string_char:
                in_string = False
            continue

        if in_string:
            continue

        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                objects.append(text[start : i + 1])

    return objects


def _parse_claude_presets(filepath: Path) -> list[ProviderPreset]:
    if not filepath.exists():
        return []

    content = filepath.read_text(encoding="utf-8")
    clean = _strip_ts_comments(content)

    presets: list[ProviderPreset] = []

    for pattern in [r"export const providerPresets[^=]*=\s*\[", r"export const universalProviderPresets[^=]*=\s*\["]:
        m = re.search(pattern, clean)
        if m:
            start = m.end()
            depth = 1
            end = start
            in_string = False
            sc = ""
            for i in range(start, len(clean)):
                ch = clean[i]
                if ch in ('"', "'") and (i == 0 or clean[i - 1] != "\\"):
                    if not in_string:
                        in_string = True
                        sc = ch
                    elif ch == sc:
                        in_string = False
                    continue
                if in_string:
                    continue
                if ch == "[":
                    depth += 1
                elif ch == "]":
                    depth -= 1
                    if depth == 0:
                        end = i
                        break

            array_body = clean[start:end]
            blocks = _split_ts_objects(array_body)

            for block in blocks:
                name = _extract_ts_string(block, "name")
                if not name:
                    continue

                base_url = _extract_ts_env(block, "ANTHROPIC_BASE_URL") or _extract_ts_env(block, "CLAUDE_CODE_BASE_URL") or ""
                base_url = re.sub(r"\$\{[^}]+\}", "", base_url).rstrip("/")

                default_model = _extract_ts_env(block, "ANTHROPIC_MODEL") or _extract_ts_env(block, "ANTHROPIC_DEFAULT_SONNET_MODEL") or ""

                category = _extract_ts_string(block, "category") or "third_party"
                website_url = _extract_ts_string(block, "websiteUrl") or ""
                api_key_url = _extract_ts_string(block, "apiKeyUrl")
                icon_color = _extract_ts_string(block, "iconColor") or ""

                provider = "anthropic"

                presets.append(ProviderPreset(name=name, provider=provider, category=category, id=_preset_id(provider, name), base_url=base_url, default_model=default_model, website_url=website_url, api_key_url=api_key_url, icon_color=icon_color))

            break

    return presets


_BUILTIN_PRESETS_TABLE = [
    ("Xiaomi MiMo API (China)", "openai", "cn_official", "openai-xiaomi-mimo-api-china", "https://api.xiaomimimo.com/v1", "mimo-v2.5-pro", "https://mimo.mi.com", "Xiaomi MiMo ordinary pay-as-you-go API", "#FF6900", None),
    ("Xiaomi MiMo Token Plan (China)", "anthropic", "cn_official", "anthropic-xiaomi-mimo-token-plan-china", "https://token-plan-cn.xiaomimimo.com/anthropic", "mimo-v2.5-pro", "https://xiaomimimo.com", "Xiaomi MiMo Token Plan (coding tools only)", "#FF6900", None),
    ("DeepSeek", "openai", "domestic", "openai-deepseek", "https://api.deepseek.com", "deepseek-chat", "https://www.deepseek.com", "DeepSeek 深度求索", "#0E6CFF", None),
    ("Kimi（月之暗面）", "openai", "domestic", "openai-kimi", "https://api.moonshot.cn/v1", "moonshot-v1-8k", "https://kimi.moonshot.cn", "Kimi AI 助手", "#00D4FF", None),
    ("通义千问", "openai", "domestic", "openai-qwen", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-turbo", "https://tongyi.aliyun.com", "阿里云通义千问", "#FF6A00", None),
    ("智谱AI（GLM）", "openai", "domestic", "openai-zhipu-glm", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash", "https://bigmodel.cn", "智谱AI ChatGLM", "#3370FF", None),
    ("Anthropic (Official)", "anthropic", "official", "anthropic-official", "https://api.anthropic.com", "claude-sonnet-4-20250514", "https://www.anthropic.com", "Claude 系列模型", "#D4915D", None),
    ("OpenAI (Official)", "openai", "official", "openai-official", "https://api.openai.com/v1", "gpt-4o", "https://platform.openai.com", "GPT 系列模型", "#74AA9C", None),
    ("Google Gemini", "openai", "official", "openai-google-gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.0-flash-exp", "https://ai.google.dev", "Gemini 系列模型", "#4285F4", None),
    ("OpenRouter", "openai", "aggregator", "openai-openrouter", "https://openrouter.ai/api/v1", "anthropic/claude-sonnet-4.6", "https://openrouter.ai", "多模型聚合平台", "#9945FF", None),
    ("Groq", "openai", "aggregator", "openai-groq", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile", "https://groq.com", "Groq 快速推理平台", "#F5505B", None),
    ("Custom / Local", "openai", "custom", "openai-custom-local", "http://localhost:11434/v1", "", "", "自建服务 (vLLM, Ollama 等)", "", None),
]


def _builtin_presets() -> list[ProviderPreset]:
    return [ProviderPreset(name=row[0], provider=row[1], category=row[2], id=row[3], base_url=row[4], default_model=row[5], website_url=row[6], description=row[7], icon_color=row[8], api_key_url=row[9]) for row in _BUILTIN_PRESETS_TABLE]


def load_presets() -> list[ProviderPreset]:
    all_presets: list[ProviderPreset] = []
    seen_names: set[str] = set()
    seen_ids: set[str] = set()

    cache = _cache_dir()
    config_dir = cache / "src" / "config"

    claude_file = config_dir / "claudeProviderPresets.ts"
    if claude_file.exists():
        try:
            cc_presets = _parse_claude_presets(claude_file)
            for p in cc_presets:
                if "xiaomi" in p.name.lower() or "mimo" in p.name.lower():
                    if "token plan" not in p.name.lower():
                        continue

                key = p.name.lower()
                if key not in seen_names and p.id not in seen_ids:
                    seen_names.add(key)
                    seen_ids.add(p.id)
                    all_presets.append(p)
            logger.info("Loaded {} presets from cc-switch", len(cc_presets))
        except Exception as e:
            logger.warning("Failed to parse cc-switch presets: {}", e)

    for p in _builtin_presets():
        key = p.name.lower()
        if key not in seen_names and p.id not in seen_ids:
            seen_names.add(key)
            seen_ids.add(p.id)
            all_presets.append(p)

    return all_presets


def get_presets_by_category() -> dict[str, list[ProviderPreset]]:
    presets = load_presets()
    groups: dict[str, list[ProviderPreset]] = {}
    order = ["custom", "official", "cn_official", "domestic", "aggregator", "third_party", "cloud_provider", "builtin"]

    for p in presets:
        cat = p.category if p.category in order else "builtin"
        groups.setdefault(cat, []).append(p)

    for cat in groups:
        groups[cat].sort(key=lambda p: p.name)

    return {k: groups[k] for k in order if k in groups}
