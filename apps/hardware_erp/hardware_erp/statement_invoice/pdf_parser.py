"""Coordinate-based purchase order extraction."""

import re
from decimal import Decimal
from io import BytesIO

from .models import Line, Order, money
from .profiles import po_tokens

AMOUNT = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}"
DISCOUNT = r"[+-]?\d+(?:\.\d+)?%"
MAX_PAGES = 80


def logical_rows(words, tolerance):
    rows = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if not rows or word["top"] - rows[-1][0]["top"] > tolerance:
            rows.append([])
        rows[-1].append(word)
    return [sorted(row, key=lambda w: w["x0"]) for row in rows]


def parse_lines(pages, rules):
    items = []
    current = None
    for words in pages:
        for row in logical_rows(words, rules["lineTolerancePt"]):
            text = " ".join(w["text"] for w in row)
            if re.search(rules["fallbackStopRegex"], text, re.I):
                current = None
                continue
            if re.search(rules["totalRegex"], text, re.I) or text.upper().startswith("TOTAL"):
                current = None
                continue
            if text.upper().startswith(tuple(x.upper() for x in rules["skipLinePrefixes"])):
                continue

            def between(lo, hi):
                return [word["text"] for word in row if lo <= word["x0"] < hi]

            if row[0]["x0"] <= rules["lineNoMaxX"] and re.fullmatch(rules["lineNoPattern"], row[0]["text"]):
                quantities = [v for v in between(rules["qtyMinX"], rules["qtyMaxX"]) if re.fullmatch(AMOUNT, v)]
                if not quantities:
                    # A right-aligned quantity can overlap the description column.
                    quantities = [w["text"] for w in row
                                  if rules["qtyMinX"] - 30 <= w["x0"] < rules["qtyMaxX"]
                                  and w["x1"] >= rules["qtyMinX"] and re.fullmatch(AMOUNT, w["text"])]
                desc = between(rules["descMinX"], rules["descFirstLineMaxX"])
                if quantities and desc and desc[-1] == quantities[-1]:
                    desc.pop()
                unit = between(rules["unitMinX"], rules["unitMaxX"])
                prices = between(rules["priceMinX"], rules["priceMaxX"])
                amounts = between(rules["amountMinX"], float("inf"))
                price = [v for v in prices if re.fullmatch(AMOUNT, v)]
                amount = [v for v in amounts if re.fullmatch(AMOUNT, v)]
                if not all((desc, quantities, unit, price, amount)):
                    raise ValueError("incomplete line item")
                discounts = [v for v in prices + amounts if re.fullmatch(DISCOUNT, v)]
                discount = abs(Decimal(discounts[-1][:-1])) / 100 if discounts else Decimal(0)
                current = [" ".join(desc)]
                items.append((row[0]["text"], current, money(quantities[-1]), " ".join(unit),
                              money(price[0]), money(amount[-1]), discount, discounts))
            elif current is not None:
                continuation = between(rules["descMinX"], rules["descContinuationMaxX"])
                if continuation:
                    current.append(" ".join(continuation))

    if not items:
        raise ValueError("no line items found")
    return tuple(Line(number, "\n".join(parts + ([rules["appendDiscountLabel"] + rates[-1]] if rates else [])),
                      qty, unit, price, amount, discount)
                 for number, parts, qty, unit, price, amount, discount, rates in items)


def parse_order(text, pages, filename, profile):
    rules = profile["pdfRules"]
    file_pos = po_tokens(filename, profile)
    body_pos = po_tokens(text, profile)
    if len(file_pos) != 1 or file_pos != body_pos:
        raise ValueError("PO_MISMATCH")
    flat = " ".join(text.split())
    vessel = re.search(rules["vesselRegex"], flat, re.I)
    if not vessel:
        raise ValueError("VESSEL_MISSING")
    total = re.search(rules["totalRegex"], flat, re.I)
    currency = re.search(rules["currencyAmountRegex"], flat, re.I)
    fallback = []
    if not (total and currency):
        prefix = re.split(rules["fallbackStopRegex"], flat, maxsplit=1, flags=re.I)[0]
        fallback = re.findall(AMOUNT, prefix)
        if len(fallback) < 2:
            raise ValueError("TOTAL_MISSING")
    return Order(file_pos[0], " ".join(vessel[1].split()), money(total[1] if total else fallback[-2]),
                 money(currency[1] if currency else fallback[-1]), parse_lines(pages, rules))


def parse_pdf(source, filename, profile):
    import pdfplumber

    if not source.startswith(b"%PDF-"):
        raise ValueError("INVALID_PDF")
    text, pages = [], []
    rules = profile["pdfRules"]
    with pdfplumber.open(BytesIO(source)) as pdf:
        if len(pdf.pages) > MAX_PAGES:
            raise ValueError("PAGE_LIMIT")
        for page in pdf.pages:
            words = page.extract_words(x_tolerance=1, y_tolerance=3, keep_blank_chars=False, use_text_flow=False)
            words = [w for w in words if w["top"] < page.height - rules["footerMarginPt"]]
            if len(words) > 12000:
                raise ValueError("PAGE_LIMIT")
            text.append("\n".join(" ".join(word["text"] for word in row)
                                  for row in logical_rows(words, rules["lineTolerancePt"])))
            pages.append(words)
            page.close()
    return parse_order("\n".join(text), pages, filename, profile)
