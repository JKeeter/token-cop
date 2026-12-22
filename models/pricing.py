# Pricing per 1M tokens (USD) - update as prices change
# Source: provider pricing pages as of May 2026; Claude 5-era rows added Oct 2026
# from Anthropic list rates. Bedrock bills these at list rates on global
# cross-Region profiles; geo (us./eu./...) profiles run ~10% higher.
# Cache write pricing uses the 5-minute write rate. CloudWatch token metrics do
# not expose the cache TTL, so 1-hour cache writes need billing data for exacts.
PRICING_PER_MILLION = {
    # Anthropic models
    "claude-fable-5.2": {"input": 8.00, "output": 40.00, "cache_read": 0.20, "cache_write": 10.00},
    "claude-fable-5.1": {"input": 10.00, "output": 50.00, "cache_read": 0.25, "cache_write": 12.50},
    "claude-fable-5": {"input": 10.00, "output": 50.00, "cache_read": 1.00, "cache_write": 12.50},
    "claude-opus-5.6": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-opus-5.5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-opus-5": {"input": 5.00, "output": 25.00, "cache_read": 0.50, "cache_write": 6.25},
    "claude-opus-4.8": {"input": 5.00, "output": 25.00, "cache_read": 0.50, "cache_write": 6.25},
    "claude-sonnet-5.6": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-sonnet-5.5": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-sonnet-5": {"input": 2.00, "output": 10.00, "cache_read": 0.20, "cache_write": 2.50},
    "claude-opus-4.7": {"input": 5.00, "output": 25.00, "cache_read": 0.50, "cache_write": 6.25},
    "claude-opus-4.6": {"input": 5.00, "output": 25.00, "cache_read": 0.50, "cache_write": 6.25},
    "claude-sonnet-4.6": {"input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "claude-sonnet-4.5": {"input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "claude-haiku-5.5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
    "claude-haiku-4.5": {"input": 1.00, "output": 5.00, "cache_read": 0.10, "cache_write": 1.25},
    "claude-opus-4": {"input": 15.00, "output": 75.00, "cache_read": 1.50, "cache_write": 18.75},
    "claude-sonnet-4": {"input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "claude-3.5-sonnet": {"input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "claude-3.5-haiku": {"input": 0.80, "output": 4.00, "cache_read": 0.08, "cache_write": 1.00},
    "claude-3-opus": {"input": 15.00, "output": 75.00, "cache_read": 1.50, "cache_write": 18.75},
    # OpenAI models
    "gpt-6.2-astra": {"input": 8.00, "output": 40.00, "cache_read": 0.40, "cache_write": 10.00},
    "gpt-6.2-sol": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "gpt-4o": {"input": 2.50, "output": 10.00, "cache_read": 1.25, "cache_write": 2.50},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60, "cache_read": 0.075, "cache_write": 0.15},
    "gpt-4-turbo": {"input": 10.00, "output": 30.00, "cache_read": 5.00, "cache_write": 10.00},
    "o1": {"input": 15.00, "output": 60.00, "cache_read": 7.50, "cache_write": 15.00},
    "o1-mini": {"input": 3.00, "output": 12.00, "cache_read": 1.50, "cache_write": 3.00},
    "o3-mini": {"input": 1.10, "output": 4.40, "cache_read": 0.55, "cache_write": 1.10},
    # Amazon models
    "amazon-nova-pro": {"input": 0.80, "output": 3.20, "cache_read": 0.80, "cache_write": 0.80},
    "amazon-nova-lite": {"input": 0.06, "output": 0.24, "cache_read": 0.06, "cache_write": 0.06},
    "amazon-nova-micro": {"input": 0.035, "output": 0.14, "cache_read": 0.035, "cache_write": 0.035},
    # Meta models
    "llama-3.1-405b": {"input": 5.32, "output": 16.00, "cache_read": 5.32, "cache_write": 5.32},
    "llama-3.1-70b": {"input": 0.72, "output": 0.72, "cache_read": 0.72, "cache_write": 0.72},
    "llama-3.1-8b": {"input": 0.22, "output": 0.22, "cache_read": 0.22, "cache_write": 0.22},
}

# Second rate card for models that bill the WHOLE request at higher rates once its
# prompt (uncached + cache read + cache write tokens) exceeds ``threshold``.
# Source: Bedrock model cards and AWS Price List, Dec 2026.
LONG_CONTEXT_PRICING = {
    "claude-haiku-5.5": {"threshold": 100_000, "input": 0.50, "output": 2.50, "cache_read": 0.05, "cache_write": 0.625},
    "gpt-6.2-astra": {"threshold": 272_000, "input": 16.00, "output": 60.00, "cache_read": 0.80, "cache_write": 20.00},
    "gpt-6.2-sol": {"threshold": 272_000, "input": 4.00, "output": 15.00, "cache_read": 0.20, "cache_write": 5.00},
}

# Default fallback for unknown models
DEFAULT_PRICING = {"input": 1.00, "output": 3.00, "cache_read": 1.00, "cache_write": 1.00}


def estimate_cost(model: str, input_tokens: int, output_tokens: int,
                  cache_read_tokens: int = 0, cache_write_tokens: int = 0,
                  long_context: bool = False) -> float:
    """Estimate cost in USD for given token counts.

    Set ``long_context`` when the tokens come from requests over the model's
    LONG_CONTEXT_PRICING threshold; models without that rate card ignore it.
    """
    pricing = PRICING_PER_MILLION.get(model, DEFAULT_PRICING)
    if long_context:
        pricing = LONG_CONTEXT_PRICING.get(model, pricing)
    input_cost = (input_tokens / 1_000_000) * pricing["input"]
    output_cost = (output_tokens / 1_000_000) * pricing["output"]
    cache_read_cost = (cache_read_tokens / 1_000_000) * pricing["cache_read"]
    cache_write_cost = (cache_write_tokens / 1_000_000) * pricing["cache_write"]
    return round(input_cost + output_cost + cache_read_cost + cache_write_cost, 4)
