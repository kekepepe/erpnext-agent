"""Keep secrets and business values out of policy history."""

import re

_SECRET = re.compile(r"cookie|csrf|api[-_ ]?key|authorization|password|secret|token|\bsid\s*=|\bsk-[\w-]{8,}", re.I)


def sanitized(value, blocked=()):
    if isinstance(value, dict):
        return {k: sanitized(v, blocked) for k, v in value.items()
                if k not in blocked and not k.startswith("_") and not _SECRET.search(k)}
    if isinstance(value, (list, tuple)):
        return [sanitized(item, blocked) for item in value]
    if isinstance(value, str) and _SECRET.search(value):
        return "[已脱敏]"
    return value


def model_request(text):
    """Keep personal contact details and commercially sensitive values out of BYOK prompts."""
    text = re.sub(r"[\w.+-]+@[\w.-]+|\b1[3-9]\d{9}\b", "[已隐藏]", sanitized(text))
    return re.sub(r"(?:联系人|电话|手机|地址|成本|底价|采购价|进价)[^，,；。\n]*", "[已隐藏]", text)


def policy_change(actor, target, version, before, after, note, timestamp):
    diff = [{"field": key, "before": before[key], "after": value}
            for key, value in after.items() if before[key] != value]
    return sanitized({
        "id": version, "policyVersion": version, "operator": actor["operator"], "role": actor["role"],
        "targetRole": target, "summary": note or "调整岗位权限 " + "、".join(item["field"] for item in diff),
        "before": before, "after": after, "diff": diff, "createdAt": timestamp,
    })
