"""NDC normalization.

Medicaid publishes 11-digit NDCs. DailyMed and openFDA publish hyphenated
10-digit or 11-digit codes. The 5-3-2 form used for Rezdiffra (labeler,
product, package) is padded to 5-4-2.
"""

from __future__ import annotations

import re


class NdcError(ValueError):
    pass


def to_ndc11(ndc: str) -> str:
    text = (ndc or "").strip()
    if re.fullmatch(r"\d{11}", text):
        return text

    parts = text.split("-")
    if len(parts) == 3 and all(part.isdigit() for part in parts):
        labeler, product, package = parts
        shape = (len(labeler), len(product), len(package))
        if shape == (5, 4, 2):
            normalized = f"{labeler}{product}{package}"
        elif shape == (5, 3, 2):
            normalized = f"{labeler}{product.zfill(4)}{package}"
        elif shape == (4, 4, 2):
            normalized = f"{labeler.zfill(5)}{product}{package}"
        elif shape == (5, 4, 1):
            normalized = f"{labeler}{product}{package.zfill(2)}"
        else:
            raise NdcError(f"Unsupported NDC shape {shape}: {ndc}")
        if len(normalized) != 11:
            raise NdcError(f"NDC did not normalize to 11 digits: {ndc}")
        return normalized

    digits = re.sub(r"\D", "", text)
    if len(digits) == 11:
        return digits
    raise NdcError(f"Invalid NDC: {ndc}")


def labeler_code(ndc11: str) -> str:
    if not re.fullmatch(r"\d{11}", ndc11):
        raise NdcError(f"Expected 11-digit NDC, got {ndc11}")
    return ndc11[:5]
