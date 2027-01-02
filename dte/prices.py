"""What a request costs at Anthropic's list price (https://platform.claude.com/docs/en/about-claude/pricing, read on
2026-12-29). An estimate to keep a budget, not a bill: a subscription is not charged like this."""
KINDS = ("input", "write_5m", "write_1h", "cache_read", "output")           # USD per million tokens, in this order
PRICES = {"fable-5-2": (8, 10, 16, .20, 40), "mythos-5-2": (8, 10, 16, .20, 40),
          "fable-5-1": (10, 12.5, 20, .25, 50), "mythos-5-1": (10, 12.5, 20, .25, 50),
          "fable-5": (10, 12.5, 20, 1, 50), "mythos-5": (10, 12.5, 20, 1, 50),
          "opus-5-6": (4, 5, 8, .20, 20), "opus-5-5": (4, 5, 8, .20, 20), "opus-5": (5, 6.25, 10, .50, 25),
          **{f"opus-4-{n}": (5, 6.25, 10, .50, 25) for n in (5, 6, 7, 8)},
          "sonnet-5-6": (2, 2.5, 4, .10, 10), "sonnet-5-5": (2, 2.5, 4, .10, 10), "sonnet-5": (2, 2.5, 4, .20, 10),
          "sonnet-4-6": (3, 3.75, 6, .30, 15), "sonnet-4-5": (3, 3.75, 6, .30, 15),
          "haiku-5-5": (.10, .125, .20, .01, .50), "haiku-4-5": (1, 1.25, 2, .10, 5)}
UNKNOWN = (15, 18.75, 30, 1.5, 75)                      # the dearest ever listed: a budget must not underestimate
LONG = {"haiku-5-5": (100_000, 5)}                      # above this prompt every price is multiplied


def _name(model):
    return max((k for k in PRICES if k in str(model)), key=len, default="")


def long_prompt(model):
    """The prompt size above which this model costs more, or None. The CLI's own alias counts as the current model."""
    name = "haiku-5-5" if str(model) == "haiku" else _name(model)
    return LONG[name][0] if name in LONG else None


def cost(model, used, fast=False, us=False):
    """`used`: the usage fields of one response. Cache writes of unstated duration are priced as the dearer hour."""
    name, get = _name(model), lambda k: used.get(k, 0)
    written, short = get("cache_creation_input_tokens"), get("ephemeral_5m_input_tokens")
    short = min(short, written)
    counts = (get("input_tokens"), short, written - short, get("cache_read_input_tokens"), get("output_tokens"))
    limit, factor = LONG.get(name, (0, 1))
    factor = factor if limit and sum(counts[:4]) > limit else 1
    return sum(n * p for n, p in zip(counts, PRICES.get(name, UNKNOWN))) * factor * (2 if fast else 1) * (1.1 if us else 1) / 1e6


def describe(used, priced=False):
    """One line about api-usage.json. `priced`: for a project that still has a ceiling in dollars, set before subscriptions came first."""
    if "usd" not in used:
        return f"{used.get('requests', '-')} requests, {used.get('tokens', '-')} tokens"
    read = f", {used['cache_read'] / used['tokens']:.0%} read from cache" if used["tokens"] and used.get("cache_read") else ""
    partial = " or more (older requests were not priced)" if used.get("unpriced") else ""
    if not priced:
        return f"{used['requests']} requests, {used['tokens']} tokens{read}"
    return f"{used['requests']} requests, {used['tokens']} tokens{read}, US$ {used['usd']:.4f}{partial} at list price"
