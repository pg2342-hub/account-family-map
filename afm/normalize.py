"""Name cleanup used for the safe tier and for blocking. Pure code, no model."""
import re

SUFFIXES = {
    "INC", "INCORPORATED", "LLC", "L", "C", "CORP", "CORPORATION", "CO", "COMPANY", "LTD",
    "LIMITED", "LP", "LLP", "PLLC", "PC", "PLC", "THE", "DBA", "INTL",
}
# words that say what a firm does, not who it is; never enough on their own to link two accounts
GENERIC = {
    "AND", "OF", "FOR", "SERVICES", "SERVICE", "SOLUTIONS", "SOLUTION", "TECHNOLOGIES", "TECHNOLOGY",
    "TECH", "SYSTEMS", "SYSTEM", "GROUP", "CONSULTING", "CONSULTANTS", "INTERNATIONAL", "GLOBAL",
    "FEDERAL", "GOVERNMENT", "AMERICA", "AMERICAN", "US", "USA", "NATIONAL", "ENTERPRISE", "ENTERPRISES",
    "ASSOCIATES", "PARTNERS", "HOLDINGS", "HOLDING", "MANAGEMENT", "INFORMATION", "DATA", "DIGITAL",
    "NETWORK", "NETWORKS", "SOFTWARE", "ENGINEERING", "RESEARCH", "SCIENCE", "SCIENCES", "STRATEGIC",
    "INNOVATIONS", "INNOVATION", "INTEGRATED", "INTEGRATION", "ANALYTICS", "SECURITY", "DEFENSE",
    "CYBER", "IT", "COMPUTER", "COMPUTING", "CLOUD", "CORPORATE", "BUSINESS", "PROFESSIONAL",
    "APPLIED", "ADVANCED", "GENERAL", "UNITED", "NEW", "JOINT", "VENTURE", "JV", "MISSION", "HEALTH",
}


def tokens(name: str) -> list[str]:
    s = (name or "").upper().replace("&", " AND ")
    s = re.sub(r"[^A-Z0-9 ]+", " ", s)
    return [t for t in s.split() if t not in SUFFIXES]


def norm(name: str) -> str:
    return " ".join(tokens(name))


def distinctive(name: str) -> set[str]:
    return {t for t in tokens(name) if t not in GENERIC and len(t) >= 3 and not t.isdigit()}
