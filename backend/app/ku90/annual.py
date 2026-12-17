"""Swedish KU90 schema 12 (income year 2026), domestic platform, personal services."""

import json
import subprocess
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

FIELDS = json.loads(Path(__file__).with_name("fields.json").read_text())
NS = "http://xmls.skatteverket.se/se/skatteverket/ai/"
ROOT = "{" + NS + "instans/infoForBeskattning/12.0}"
KU = "{" + NS + "komponent/infoForBeskattning/12.0}"
ET.register_namespace("", ROOT[1:-1])
ET.register_namespace("ku", KU[1:-1])


def fields(parent, group, values):
    for name, value in values.items():
        code = FIELDS[group][name]
        ET.SubElement(parent, KU + name, faltkod=code).text = str(value)


def plain(parent, values):
    for name, value in values.items():
        ET.SubElement(parent, KU + name).text = str(value)


def annual_xml(year, platform, reports, now):
    if year != 2026 or not reports:
        raise ValueError("unsupported year or empty annual report")
    root = ET.Element(ROOT + "Skatteverket", omrade="Kontrolluppgifter")
    sender = ET.SubElement(root, KU + "Avsandare")
    plain(
        sender,
        {"Programnamn": "Aveli KU90", "Organisationsnummer": platform["sender_id"]},
    )
    plain(
        ET.SubElement(sender, KU + "TekniskKontaktperson"),
        platform["technical_contact"],
    )
    plain(sender, {"Skapad": now.isoformat(timespec="seconds")})
    common = ET.SubElement(
        ET.SubElement(root, KU + "Blankettgemensamt"), KU + "Uppgiftslamnare"
    )
    issuer = platform["operator"]["UppgiftslamnarId"]
    plain(common, {"UppgiftslamnarePersOrgnr": issuer})
    plain(ET.SubElement(common, KU + "Kontaktperson"), platform["contact"])
    identities = set()
    for seller, entries in reports:
        values = seller["values"]
        # This release covers sellers identified by field 215.
        if values["Inkomsttagare"] in identities:
            raise ValueError("duplicate seller identity")
        identities.add(values["Inkomsttagare"])
        form = ET.SubElement(root, KU + "Blankett", nummer="2371")
        plain(
            ET.SubElement(form, KU + "Arendeinformation"),
            {"Arendeagare": issuer, "Period": year},
        )
        row = ET.SubElement(ET.SubElement(form, KU + "Blankettinnehall"), KU + "KU90")
        fields(
            row,
            "report",
            {"Inkomstar": year, "Specifikationsnummer": 1, **platform["platform"]},
        )
        fields(
            ET.SubElement(row, KU + "UppgiftslamnareKU90"),
            "operator",
            platform["operator"],
        )
        fields(ET.SubElement(row, KU + "InkomsttagareKU90"), "seller", values)
        sums = defaultdict(lambda: [0, 0, 0, 0])
        for entry in entries:
            for i, key in enumerate(("earnings", "count", "fee", "tax")):
                sums[entry["quarter"]][i] += entry[key]
        for quarter, (amount, count, fee, tax) in sorted(sums.items()):
            if min(amount, count, fee, tax) < 0:
                raise ValueError("quarter requires reconciliation")
            rates = dict(
                ErsattningBelopp=amount,
                AntalTransaktioner=count,
                AvgifterBelopp=fee,
                SkatterBelopp=tax,
                ValutakodErsattning="SEK",
                ValutakodAvgifter="SEK",
                ValutakodSkatter="SEK",
            )
            fields(
                row, "report", {f"{key}Q{quarter}": val for key, val in rates.items()}
            )
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        root, encoding="utf-8"
    )


def validate_xml(content, schema):
    """Avoid copying the working export to disk or disclosing validation input in logs."""
    result = subprocess.run(
        ["xmllint", "--nonet", "--noout", "--schema", str(schema), "-"],
        input=content,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )
    if result.returncode:
        raise ValueError("annual XML failed KU90 schema validation")
