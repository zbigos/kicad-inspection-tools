"""What ports and DRAM pins are called, turned into one vocabulary.

A role is a tuple: ("DQ", byte, bit), ("DQS_P", byte), ("DQS_N", byte), ("DM", byte), ("A", 10), ("BA", 0), ("BG", 0), or a
name alone such as ("CK_P",) or ("RAS_N",). For a DRAM pin, byte is 0, or 1 for the upper half of an x16 chip.
"""
import re

Role = tuple[str | int, ...]

PORT = re.compile(r"(?:^|_)(dqs_[ptnc]|dq|dm_dbi_n|dm|ck_[ptnc]|addr|adr|ba|bg|ras_n|cas_n|we_n|act_n|reset_n|cs_n|cke|odt)"
                  r"(?:\[(\d+)\])?$")
POLARITY = {"p": "P", "t": "P", "n": "N", "c": "N"}
PLAIN = {"RAS", "CAS", "WE", "ACT", "RESET", "CS", "CKE", "ODT", "ZQ"}


def port_role(port: str) -> tuple[str, Role] | None:
    """(interface, role) of a ballout port: ddr3_dq[11] -> ("ddr3", ("DQ", 1, 3)). None if it is not a DRAM signal."""
    match = PORT.search(port)
    if not match:
        return None
    name, index = match[1], int(match[2] or 0)
    role: Role
    if name == "dq":
        role = ("DQ", index // 8, index % 8)
    elif name[:3] in ("dqs", "ck_"):
        kind = f"{name[:-2].upper()}_{POLARITY[name[-1]]}"
        role = (kind, index) if name[:3] == "dqs" else (kind,)
    elif name in ("dm", "dm_dbi_n"):
        role = ("DM", index)
    elif name in ("addr", "adr"):
        role = ("A", index)
    elif name in ("ba", "bg"):
        role = (name.upper(), index)
    else:
        role = (name.upper(),)
    return port[:match.start()], role


def pin_role(function: str) -> Role | None:
    """Role of a DRAM pin from its name in the symbol: DQ3, DQS#, ~{LDQS}, DQSL_t, A10/AP, WE_n/A14, DM_n/DBI_n."""
    roles = [role for part in function.replace("~{", "#").replace("}", "").split("/") if (role := _pin_role(part.strip()))]
    # DDR4 writes WE_n/A14, and ballout calls it adr[14]
    return next((role for role in roles if role[0] == "A"), roles[0] if roles else None)


def _pin_role(name: str) -> Role | None:
    name = name.upper()
    inverted = "#" in name or name.endswith(("_N", "_C", "_B"))
    name = re.sub(r"_[TCNB]$", "", name.replace("#", ""))
    if match := re.fullmatch(r"DQ([LU]?)(\d+)", name):
        bit = int(match[2]) + (8 if match[1] == "U" else 0)
        return "DQ", bit // 8, bit % 8
    if match := re.fullmatch(r"([LU]?)(DQS|DM)([LU]?)", name):
        byte = int("U" in (match[1], match[3]))
        return ("DM", byte) if match[2] == "DM" else (f"DQS_{'N' if inverted else 'P'}", byte)
    if name == "CK":
        return (f"CK_{'N' if inverted else 'P'}",)
    if match := re.fullmatch(r"(A|BA|BG)(\d+)", name):
        return match[1], int(match[2])
    if name in PLAIN:
        return (name if name in ("CKE", "ODT", "ZQ") else f"{name}_N",)
    return None


def label(role: Role) -> str:
    """How a role is written in messages: ("DQ", 1, 3) -> DQ11."""
    if role[0] == "DQ":
        return f"DQ{int(role[1]) * 8 + int(role[2])}"
    return "".join(map(str, role))
