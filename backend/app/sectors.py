"""Sector groups for stocks: "AI", "Chips", "Software & cloud", ...

These are investing themes, not official industry codes, and a company can belong to several
(NVIDIA is both "AI" and "Chips"). NASDAQ publishes only a coarse sector and industry for each
company, which has no "AI" at all, so the groups for the companies below are assigned by hand.
Edit CURATED to change one. A stock that isn't listed falls back to a guess from NASDAQ's own
sector and industry (see from_nasdaq).
"""

THEMES = [
    "AI",
    "Chips",
    "Software & cloud",
    "Cybersecurity",
    "Internet & e-commerce",
    "Hardware",
    "Health care",
    "Consumer & leisure",
    "Media & telecom",
    "Energy & power",
    "Industrials & services",
    "Finance & payments",
    "Defense & space",
    "Autos & mobility",
]

# "AI" means artificial intelligence is central to the company's story today: the chips, the
# cloud platforms, and the model makers. It is a judgement, not a classification standard.
CURATED: dict[str, list[str]] = {
    # chips
    "NVDA": ["AI", "Chips"],
    "AMD": ["AI", "Chips"],
    "AVGO": ["AI", "Chips"],
    "MRVL": ["AI", "Chips"],
    "ARM": ["AI", "Chips"],
    "ALAB": ["AI", "Chips"],
    "MU": ["AI", "Chips"],
    "QCOM": ["Chips"],
    "TXN": ["Chips"],
    "INTC": ["Chips"],
    "ADI": ["Chips"],
    "NXPI": ["Chips"],
    "MCHP": ["Chips"],
    "MPWR": ["Chips"],
    "ASML": ["Chips"],
    "AMAT": ["Chips"],
    "LRCX": ["Chips"],
    "KLAC": ["Chips"],
    "TER": ["Chips"],
    # AI platforms, cloud and software
    "MSFT": ["AI", "Software & cloud"],
    "AMZN": ["AI", "Internet & e-commerce", "Software & cloud"],
    "GOOGL": ["AI", "Internet & e-commerce"],
    "GOOG": ["AI", "Internet & e-commerce"],
    "META": ["AI", "Internet & e-commerce"],
    "PLTR": ["AI", "Software & cloud"],
    "CRWV": ["AI", "Software & cloud"],
    "NBIS": ["AI", "Software & cloud"],
    "APP": ["AI", "Software & cloud"],
    "ANT": ["AI", "Software & cloud"],
    "ADBE": ["Software & cloud"],
    "INTU": ["Software & cloud"],
    "ADSK": ["Software & cloud"],
    "SNPS": ["Software & cloud"],
    "CDNS": ["Software & cloud"],
    "WDAY": ["Software & cloud"],
    "DDOG": ["Software & cloud"],
    "ROP": ["Software & cloud"],
    "SHOP": ["Internet & e-commerce", "Software & cloud"],
    # cybersecurity
    "PANW": ["Cybersecurity"],
    "CRWD": ["Cybersecurity"],
    "FTNT": ["Cybersecurity"],
    # internet and travel platforms
    "BKNG": ["Internet & e-commerce"],
    "MELI": ["Internet & e-commerce"],
    "PDD": ["Internet & e-commerce"],
    "ABNB": ["Internet & e-commerce"],
    "DASH": ["Internet & e-commerce"],
    # hardware and storage
    "AAPL": ["Hardware"],
    "CSCO": ["Hardware"],
    "WDC": ["Hardware"],
    "STX": ["Hardware"],
    "SNDK": ["Hardware"],
    "LITE": ["AI", "Hardware"],
    # health care
    "AMGN": ["Health care"],
    "GILD": ["Health care"],
    "REGN": ["Health care"],
    "VRTX": ["Health care"],
    "ALNY": ["Health care"],
    "MRNA": ["Health care"],
    "ISRG": ["Health care"],
    "IDXX": ["Health care"],
    "DXCM": ["Health care"],
    "GEHC": ["Health care"],
    # consumer
    "COST": ["Consumer & leisure"],
    "WMT": ["Consumer & leisure"],
    "PEP": ["Consumer & leisure"],
    "MDLZ": ["Consumer & leisure"],
    "KDP": ["Consumer & leisure"],
    "MNST": ["Consumer & leisure"],
    "CCEP": ["Consumer & leisure"],
    "SBUX": ["Consumer & leisure"],
    "ROST": ["Consumer & leisure"],
    "ORLY": ["Consumer & leisure"],
    "MAR": ["Consumer & leisure"],
    # media and telecom
    "NFLX": ["Media & telecom"],
    "CMCSA": ["Media & telecom"],
    "TMUS": ["Media & telecom"],
    "TTWO": ["Media & telecom"],
    # energy and power
    "CEG": ["Energy & power"],
    "AEP": ["Energy & power"],
    "XEL": ["Energy & power"],
    "EXC": ["Energy & power"],
    "FANG": ["Energy & power"],
    "BKR": ["Energy & power"],
    # industrials and business services
    "HON": ["Industrials & services"],
    "CTAS": ["Industrials & services"],
    "FAST": ["Industrials & services"],
    "CPRT": ["Industrials & services"],
    "ODFL": ["Industrials & services"],
    "CSX": ["Industrials & services"],
    "PAYX": ["Industrials & services"],
    "ADP": ["Industrials & services"],
    "LIN": ["Industrials & services"],
    "TRI": ["Industrials & services"],
    "FER": ["Industrials & services"],
    # finance and payments
    "PYPL": ["Finance & payments"],
    "MSTR": ["Finance & payments"],
    # defence and space
    "AXON": ["Defense & space"],
    "RKLB": ["Defense & space"],
    "SPCX": ["Defense & space"],
    # autos
    "TSLA": ["Autos & mobility"],
    "PCAR": ["Autos & mobility", "Industrials & services"],
}


def from_nasdaq(sector: str | None, industry: str | None) -> list[str]:
    """A best guess from NASDAQ's own sector and industry text, for stocks not in CURATED."""
    s, i = (sector or "").lower(), (industry or "").lower()
    if "semiconductor" in i:
        return ["Chips"]
    if any(w in i for w in ("software", "data processing", "computer services", "internet services")):
        return ["Software & cloud"]
    if any(w in i for w in ("computer manufacturing", "computer peripheral", "electronic components", "telecommunications equipment")):
        return ["Hardware"]
    if "biotech" in i or "pharma" in i or "medical" in i or s == "health care":
        return ["Health care"]
    if "catalog" in i or "internet" in i or "e-commerce" in i:
        return ["Internet & e-commerce"]
    if "auto" in i:
        return ["Autos & mobility"]
    if "aerospace" in i or "military" in i:
        return ["Defense & space"]
    by_sector = {
        "technology": "Software & cloud",
        "telecommunications": "Media & telecom",
        "consumer discretionary": "Consumer & leisure",
        "consumer staples": "Consumer & leisure",
        "energy": "Energy & power",
        "utilities": "Energy & power",
        "industrials": "Industrials & services",
        "basic materials": "Industrials & services",
        "finance": "Finance & payments",
    }
    return [by_sector[s]] if s in by_sector else []


def tags_for(symbol: str, sector: str | None = None, industry: str | None = None) -> list[str]:
    """The sector groups of a stock, in the order they are listed in THEMES."""
    tags = CURATED.get(symbol.upper()) or from_nasdaq(sector, industry)
    return sorted(set(tags), key=THEMES.index)
