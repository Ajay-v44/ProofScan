def token_count(value: object) -> int | None:
    return (
        value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**31 else None
    )


def model_controls(model: str) -> dict[str, object]:
    if model.startswith("kimi-k3"):
        return {"reasoning_effort": "low"}
    if model == "kimi-k2.6":
        return {"thinking": {"type": "disabled"}}
    return {}
