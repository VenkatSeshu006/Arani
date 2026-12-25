"""Local-vs-cloud dollar and energy savings calculator (adapted from OpenJarvis, Apache-2.0)."""

from __future__ import annotations

from dataclasses import dataclass, field

CLOUD_PRICING: dict[str, dict[str, float | str]] = {
    "gpt-flagship": {
        "input_per_1m": 5.00,
        "output_per_1m": 30.00,
        "label": "Frontier GPT",
        "provider": "OpenAI",
        "energy_wh_per_1k_tokens": 0.4,
    },
    "claude-flagship": {
        "input_per_1m": 10.00,
        "output_per_1m": 50.00,
        "label": "Frontier Claude",
        "provider": "Anthropic",
        "energy_wh_per_1k_tokens": 0.5,
    },
    "gemini-pro": {
        "input_per_1m": 2.00,
        "output_per_1m": 12.00,
        "label": "Frontier Gemini",
        "provider": "Google",
        "energy_wh_per_1k_tokens": 0.35,
    },
}


@dataclass(slots=True)
class ProviderSavings:
    provider: str
    label: str
    input_cost: float
    output_cost: float
    total_cost: float
    energy_wh: float


@dataclass(slots=True)
class SavingsSummary:
    total_calls: int = 0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_tokens: int = 0
    local_cost: float = 0.0
    per_provider: list[ProviderSavings] = field(default_factory=list)


def compute_savings(
    prompt_tokens: int,
    completion_tokens: int,
    *,
    total_calls: int = 0,
    prompt_tokens_evaluated: int = 0,
) -> SavingsSummary:
    """Compare local inference cost against cloud pricing (KV-cache conservative energy)."""
    p_tok = max(0, int(prompt_tokens))
    c_tok = max(0, int(completion_tokens))
    eval_tok = max(0, int(prompt_tokens_evaluated)) + c_tok
    per_provider: list[ProviderSavings] = []
    for meta in CLOUD_PRICING.values():
        in_cost = round((p_tok / 1_000_000.0) * float(meta["input_per_1m"]), 6)
        out_cost = round((c_tok / 1_000_000.0) * float(meta["output_per_1m"]), 6)
        energy_wh = round((eval_tok / 1_000.0) * float(meta["energy_wh_per_1k_tokens"]), 6)
        per_provider.append(
            ProviderSavings(
                provider=str(meta["provider"]),
                label=str(meta["label"]),
                input_cost=in_cost,
                output_cost=out_cost,
                total_cost=round(in_cost + out_cost, 6),
                energy_wh=energy_wh,
            )
        )
    return SavingsSummary(
        total_calls=max(0, int(total_calls)),
        total_prompt_tokens=p_tok,
        total_completion_tokens=c_tok,
        total_tokens=p_tok + c_tok,
        local_cost=0.0,
        per_provider=per_provider,
    )
