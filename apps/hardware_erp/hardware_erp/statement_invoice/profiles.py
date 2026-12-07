"""Configuration, shared role policy and safe output naming."""

import json
import re
from pathlib import Path
from string import Formatter

ALLOWED_ROLES = frozenset({
    "System Manager", "R1财务经办", "R1财务复核", "R1业务负责人", "R1采购经理", "R1销售经理",
})
REVIEW_ROLES = ALLOWED_ROLES - {"R1财务经办"}
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,139}")
SAFE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
DEFAULT = json.loads(Path(__file__).with_name("default_profile.json").read_text())


def normalize_po(po, profile):
    value = po.strip().lower()
    suffix = profile["stripBaseRevisionSuffix"]
    return value.removesuffix(suffix) if suffix else value


def po_tokens(value, profile, key="poPattern"):
    tokens = (normalize_po(match.group(), profile)
              for match in re.finditer(profile[key], value, re.I))
    return list(dict.fromkeys(tokens))


def output_names(entry, profile, prefix, batch_tag):
    rules = profile["namingRules"]
    file_key, number_key = ("multiPoFilePattern", "multiPoInvoiceNoPattern") if entry.sub else (
        "filePattern", "invoiceNoPattern")
    values = dict(prefix=prefix, batch_tag=batch_tag, month=batch_tag, seq=entry.sequence, sub=entry.sub)
    name, number = (rules[key].format(**values) for key in (file_key, number_key))
    if not SAFE_NAME.fullmatch(name) or not name.endswith(".xlsx") or not SAFE_NAME.fullmatch(number) or len(number) > 64:
        raise ValueError("invalid output name")
    return name, number


def validate_profile(config):
    from .models import Entry

    def check_shape(reference, value):
        if type(value) is not type(reference) and not (isinstance(reference, float) and type(value) is int):
            raise ValueError("invalid profile field type")
        if isinstance(reference, dict):
            if reference.keys() != value.keys():
                raise ValueError("invalid profile fields")
            for key in reference:
                check_shape(reference[key], value[key])
        if isinstance(value, str) and len(value) > 500:
            raise ValueError("profile field too long")

    check_shape(DEFAULT, config)
    if not SAFE_ID.fullmatch(config["profileId"]) or config["stripBaseRevisionSuffix"] not in ("", "-1"):
        raise ValueError("invalid profile identifier or revision")
    if not config["name"] or not config["nameEn"] or max(len(config[k]) for k in ("name", "nameEn")) > 140:
        raise ValueError("invalid profile names")
    if re.search("[A-Za-z]", config["name"]) or re.search("[\u4e00-\u9fff]", config["nameEn"]):
        raise ValueError("invalid profile name language")
    pdf = config["pdfRules"]
    patterns = [config["poPattern"], config["statementPoTokenPattern"], pdf["lineNoPattern"], pdf["fallbackStopRegex"]]
    for key in ("vesselRegex", "totalRegex", "currencyAmountRegex"):
        if re.compile(pdf[key]).groups < 1:
            raise ValueError("missing capture group")
    for pattern in patterns:
        if not pattern or re.compile(pattern).match(""):
            raise ValueError("invalid pattern")
    if any(not isinstance(x, str) or len(x) > 100 for x in pdf["skipLinePrefixes"]):
        raise ValueError("invalid line prefixes")
    if any(not 1 <= v <= 5000 for v in pdf.values() if isinstance(v, (int, float))):
        raise ValueError("invalid PDF coordinates")
    if not (pdf["lineNoMaxX"] < pdf["descMinX"] <= pdf["descFirstLineMaxX"] <= pdf["qtyMinX"]
            < pdf["qtyMaxX"] <= pdf["unitMinX"] < pdf["unitMaxX"] <= pdf["priceMinX"]
            < pdf["priceMaxX"] <= pdf["amountMinX"] < pdf["descContinuationMaxX"]):
        raise ValueError("invalid PDF column order")
    for key, column in config["statementRules"].items():
        if not (0 if key.startswith("breakdown") else 1) <= column <= 256:
            raise ValueError("invalid statement column")
    t = config["templateRules"]
    if not 1 <= t["headerRow"] < t["firstItemRow"] < t["insertAtRow"] <= 500:
        raise ValueError("invalid template rows")
    if not 1 <= t["totalLabelCol"] <= 6 or not 1 <= t["totalAmountCol"] <= 6 or t["totalLabelCol"] == t["totalAmountCol"]:
        raise ValueError("invalid total columns")
    if not 1 <= t["descriptionWrapWidth"] <= 255 or any(not 1 <= width <= 255 for width in t["columnWidths"].values()):
        raise ValueError("invalid column widths")
    for key in ("dateCell", "invoiceNoCell", "vesselCell", "poCell"):
        match = re.fullmatch(r"[A-F]([1-9][0-9]{0,2})", t[key])
        if not match or int(match[1]) >= t["firstItemRow"]:
            raise ValueError("invalid template cell")
    if len({t[k] for k in ("dateCell", "invoiceNoCell", "vesselCell", "poCell")}) != 4:
        raise ValueError("overlapping template cells")
    if not re.fullmatch(r"[1-9]\d{0,2}:[1-9]\d{0,2}", t["printTitleRows"]):
        raise ValueError("invalid print rows")
    for pattern in config["namingRules"].values():
        for _, field, spec, conversion in Formatter().parse(pattern):
            if field is not None and (field not in {"prefix", "batch_tag", "month", "seq", "sub"}
                                      or conversion or not re.fullmatch(r"(?:0?[1-9]?d)?", spec)):
                raise ValueError("invalid naming field")
    for sub in (0, 1, 2):
        output_names(Entry(1, "", "", None, sub), config, "209901", "01")
    return config
