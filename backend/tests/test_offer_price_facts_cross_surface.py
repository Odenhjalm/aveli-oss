from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from backend.tests.test_special_offer_discovery_projection import (
    _install_projection_fakes,
    _offer_course_rows,
    _offer_row,
)

ROOT = Path(__file__).resolve().parents[2]
AUTHORITY = ROOT / "backend/app/services/special_offer_price_comparison_service.py"


@dataclass(frozen=True)
class Case:
    name: str
    price_amount_cents: int
    months: int | None
    course_prices: tuple[int, ...]
    price_text: str
    calculation_text: str
    saving_text: str

    @property
    def comparison_text(self) -> str:
        return f"{self.calculation_text} {self.saving_text}"

    @property
    def email_price_text(self) -> str:
        return f"{self.price_text} {self.comparison_text}"

    @property
    def is_education(self) -> bool:
        return self.months is not None

    def terms(self) -> dict[str, Any]:
        if self.months is None:
            return {"terms_version": None, "education_duration_months": None, "included_membership_months": None}
        return {"terms_version": "education_package_v3", "education_duration_months": self.months,
                "included_membership_months": self.months}

    def courses(self) -> list[dict[str, Any]]:
        return [
            {"course_id": str(UUID(int=7000 + index)), "price_amount_cents": amount, "price_currency": "sek"}
            for index, amount in enumerate(self.course_prices)
        ]


CASES = (
    Case("Annual package", 399000, 12, (98000, 149900, 249900),
         "Paketpris: 3 990 kr.",
         "Separat kursköp: 4 978 kr. Medlemskap månadsvis: 12 × 130 kr = 1 560 kr. Totalt separat: 6 538 kr.",
         "Du sparar 2 548 kr med paketet."),
    Case("Annual discount", 390000, 12, (98000, 149900, 249900),
         "Paketpris: 3 900 kr.",
         "Separat kursköp: 4 978 kr. Medlemskap månadsvis: 12 × 130 kr = 1 560 kr. Totalt separat: 6 538 kr.",
         "Du sparar 2 638 kr med paketet."),
    Case("Parallel annual price", 390000, 12, (98000, 149900, 249900),
         "Paketpris: 3 900 kr.",
         "Separat kursköp: 4 978 kr. Medlemskap månadsvis: 12 × 130 kr = 1 560 kr. Totalt separat: 6 538 kr.",
         "Du sparar 2 638 kr med paketet."),
    Case("Nine-month pair", 420000, 9, (229000, 299000),
         "Paketpris: 4 200 kr.",
         "Separat kursköp: 5 280 kr. Medlemskap månadsvis: 9 × 130 kr = 1 170 kr. Totalt separat: 6 450 kr.",
         "Du sparar 2 250 kr med paketet."),
    Case("Nine-month introductory price", 230000, 9, (149900, 149900),
         "Paketpris: 2 300 kr.",
         "Separat kursköp: 2 998 kr. Medlemskap månadsvis: 9 × 130 kr = 1 170 kr. Totalt separat: 4 168 kr.",
         "Du sparar 1 868 kr med paketet."),
    Case("Courses only", 44900, None, (29900, 29900),
         "Paketpris: 449 kr.",
         "Kurserna kostar 598 kr vid separata köp.",
         "Du sparar 149 kr med paketet."),
)
EDUCATION_CASES = tuple(case for case in CASES if case.is_education)


def _snapshot(case: Case) -> dict[str, Any]:
    """`education_package_campaign_service.current_snapshot`'s shape."""
    return {**case.terms(), "price_amount_cents": case.price_amount_cents, "price_currency": "sek",
            "commerce_terms_hash": "c" * 64, "image_current": True, "image_changed_at": None,
            "courses": case.courses()}


def _campaign_row(case: Case) -> dict[str, Any]:
    return {**case.terms(), "special_offer_id": str(UUID(int=22)), "campaign_id": str(UUID(int=33)),
            "letter_subject": "1 dag kvar – Utbilda dig", "letter_heading": "Utbilda dig",
            "letter_body": "Fördjupa dig i ämnet.\n\nTre delar.",
            "letter_paragraph_secondary": "Tillgängliga betalningsalternativ visas i kassan.",
            "letter_cta_label": "Se erbjudandet", "price_amount_cents": case.price_amount_cents,
            "price_currency": "sek", "commerce_terms_hash": "c" * 64}


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
async def test_package_page_and_catalogue(case, monkeypatch):
    from app.services.special_offer_price_comparison_service import format_amount
    from app.services import discovery_projection_service as discovery

    row = _offer_row(checkout_available=True)
    row.update(case.terms(), price_amount_cents=case.price_amount_cents, price_currency="sek",
               package_description_source_kind="selected_package_description_binding",
               usable_package_description=True, usable_package_description_text="En godkänd svensk paketberättelse.")
    courses = _offer_course_rows()[: len(case.course_prices)]
    for course, amount in zip(courses, case.course_prices):
        course.update(price_amount_cents=amount, price_currency="sek")
    await _install_projection_fakes(monkeypatch, offer_row=row, offer_course_rows=courses)
    monkeypatch.setattr(discovery.special_offer_checkout_availability, "is_special_offer_checkout_available",
                        lambda row: True)

    page = (await discovery.read_special_offer_package_view(row["special_offer_id"])).model_dump(mode="json")["item"]
    catalogue = (await discovery.read_course_catalog_featured_packages()).model_dump(mode="json")["items"]
    assert len(catalogue) == 1
    for item in (page, catalogue[0]):
        assert item["price_comparison_text"] == case.comparison_text
        if case.is_education:
            member_value = case.months * 13000
            unit_value = sum(case.course_prices) + member_value
            discount = 3 * unit_value - 2 * case.price_amount_cents
            assert item["value_summary"] == {
                "gift_trio_saving_text": (
                    f"Med tre för två sparar du {format_amount(discount, 'sek')} "
                    "jämfört med att köpa kurser och medlemskap styckvis för tre personer."
                ),
                "course_prices_cents": {str(c["course_id"]): c["price_amount_cents"] for c in courses},
                "membership_value_cents": member_value,
                "separate_total_cents": unit_value,
                "package_price_text": case.price_text,
                "calculation_text": case.calculation_text,
                "saving_text": case.saving_text,
            }
        else:
            assert item["value_summary"] is None


class _PriceCursor:
    """`read_offer_price_facts`'s one statement, answered from the case."""

    def __init__(self, case: Case):
        self.rows = [
            {"offer_amount": case.price_amount_cents, "currency": "sek", **case.terms(), **course}
            for course in case.courses()
        ]

    async def execute(self, sql, params):
        assert "o.terms_version" in sql and "o.included_membership_months" in sql

    async def fetchall(self):
        return self.rows


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
async def test_campaign_letter(case, monkeypatch):
    from app.services import education_package_campaign_service as education
    from app.services import teacher_offer_campaign_email_service as mail
    from app.services.email_renderer import render_teacher_offer_campaign_email

    async def snapshot(cur, row):
        return _snapshot(case)

    monkeypatch.setattr(education, "current_snapshot", snapshot)
    current, price_text = await mail._current_commercial_letter(_PriceCursor(case), _campaign_row(case))
    assert price_text == case.email_price_text
    if case.is_education:
        assert current["price_breakdown"] == {"headline": case.price_text, "calculation": case.calculation_text,
                                              "saving": case.saving_text}
    def render(**hero: Any):
        return render_teacher_offer_campaign_email(
            subject=current["letter_subject"], heading=current["letter_heading"], body=current["letter_body"],
            paragraph_secondary=current["letter_paragraph_secondary"], cta_label=current["letter_cta_label"],
            footer_note="Du får brevet eftersom du har valt erbjudandemejl.",
            footer_signature="Vänliga hälsningar\nAveli",
            offer_url="https://app.aveli.example/#/offers/x", logo_url="https://media.aveli.example/logo.png",
            price_text=price_text, education_text=current.get("education_text"),
            price_breakdown=current.get("price_breakdown"), **hero,
        )

    # The fallback letter (no image, or the key art without a strip).
    rendered = render()
    for content in (rendered.text_body, rendered.html_body):
        for sentence in (case.price_text, case.calculation_text, case.saving_text):
            assert sentence in content
        assert len(re.findall(r"Du sparar ", content)) == 1

    # A3: an education letter with its verified crop carries the live strip
    # under the image, read from the same `price_breakdown` as the price
    # block: line 1 the education sentence, line 2 this case's saving. The
    # saving then stands twice in HTML (strip and price block, as on the
    # package page) and still once in text, and the text is the same letter.
    lines = mail.letter_hero_facts_lines(current)
    if not case.is_education:
        assert lines is None
        return
    education_sentence = (
        "Ettårig utbildning. Medlemskap i Aveli ingår under hela utbildningsåret." if case.months == 12
        else "Utbildning i 9 månader. Medlemskap i Aveli ingår under hela utbildningen."
    )
    assert lines == (education_sentence, case.saving_text)
    with_strip = render(hero_image_url="https://media.aveli.example/crop.jpg", hero_facts_lines=lines,
                        hero_image_size=(1600, 912))
    assert len(re.findall(r"Du sparar ", with_strip.html_body)) == 2
    assert len(re.findall(r"Du sparar ", with_strip.text_body)) == 1
    assert with_strip.html_body.count(case.saving_text) == 2
    # Text: the same letter as the key-art fallback (the image note depends
    # only on there being an image, never on the strip).
    key_art = render(hero_image_url="https://media.aveli.example/art.jpg")
    assert with_strip.text_body == key_art.text_body
    strip = with_strip.html_body.index(education_sentence)
    assert strip < with_strip.html_body.index(case.saving_text) < with_strip.html_body.index(case.price_text)


@pytest.mark.parametrize("case", EDUCATION_CASES, ids=lambda case: case.name)
def test_intro_offer_letter(case):
    from app.services import intro_offer_email_service as intro

    price_line, education_text = intro.education_price_lines(_snapshot(case))
    assert price_line == case.email_price_text
    assert education_text == "\n".join((
        "Ettårig utbildning. Medlemskap i Aveli ingår under hela utbildningsåret." if case.months == 12
        else "Utbildning i 9 månader. Medlemskap i Aveli ingår under hela utbildningen.",
        "Utan ett löpande abonnemang: Engångsköp. Inget löpande abonnemang startas.",
        f"För befintlig betalmedlem: {case.months} månader läggs till efter din befintliga medlemstid. "
        "Ditt abonnemang fortsätter därefter om det inte är uppsagt.",
    ))


def test_intro_offer_letter_texts_use_no_minimising_or_discount_words():
    from app.services import text_catalog_service as catalog

    templates = {text_id: str(catalog._INTRO_OFFER_EMAIL_TEXTS_BY_ID[text_id]["template"])
                 for text_id in catalog.INTRO_OFFER_EMAIL_TEXT_IDS}
    assert len(templates) == 10
    for text_id, template in templates.items():
        assert not re.search(r"\b(?:bara|rabatt\w*|ordinarie)\b", template, re.IGNORECASE), text_id
    assert templates["intro_offer_email.two_days_left.paragraph_primary"] == (
        "Ditt erbjudande i {kursfamilj} gäller till den {slutdatum}. Sedan stängs det."
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_studio_preview(case):
    from app.services.education_offer_preview_service import preview_payload

    courses = case.courses()
    payload = preview_payload(ids=[c["course_id"] for c in courses], courses=courses,
                              price_amount_cents=case.price_amount_cents, education_duration_months=case.months)
    assert payload["price_text"] == case.price_text
    assert payload["comparison_text"] == case.comparison_text


@pytest.mark.parametrize("case", EDUCATION_CASES, ids=lambda case: case.name)
def test_composite_strip_carries_no_amount(case):
    from app.services import special_offer_hybrid_composite_service as hybrid

    lines = hybrid.education_commercial_lines(case.terms())
    assert lines
    assert not any(re.search(r"\d\s*kr\b|sparar|separat", line, re.IGNORECASE) for line in lines)



# Match a comparison or savings claim within a single literal.
_CLAIM = re.compile(
    r"Separat kursköp|Separata köp|vid separata köp|Totalt separat|Medlemskap månadsvis"
    r"|\bbesparing"
    r"|\bsparar?\s*(?:\{|\$|\d|%|['\"]\s*(?:\+|\|\|))"
    r"|\bsparar?\s+$"
    r"|^\s*sparar\s*$",
    re.IGNORECASE,
)

#: String literals in Dart, TypeScript and JSON-like text, one line at a time.
_TEXT_LITERAL = re.compile(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`((?:[^`\\\n]|\\.)*)`")

# Exclude comparisons between monthly and annual membership prices.
_OTHER_DOMAIN = {"frontend/lib/features/payments/presentation/membership_tier_election_offers.dart"}

#: Where a sentence could be built outside backend/app.
_TEXT_SURFACES = (
    "frontend/lib/**/*.dart",
    "frontend/lib/**/*.arb",
    "backend/app/email_templates/**/*",
    "frontend/landing/**/*.ts",
    "frontend/landing/**/*.tsx",
    "frontend/landing/**/*.js",
    "frontend/netlify/edge-functions/**/*.ts",
)


def _python_literals(path: Path) -> list[tuple[int, str]]:
    """Every string literal in a Python file that can reach output.

    F-string parts are joined with "{}" for their placeholders. Bare string
    statements (docstrings) are skipped: they document, they never render.
    Multi-line literals are checked line by line, so "$" means end of line.
    """
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    documentation = {
        id(node.value) for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }
    found = []
    for node in ast.walk(tree):
        if id(node) in documentation:
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
        elif isinstance(node, ast.JoinedStr):
            value = "".join(part.value if isinstance(part, ast.Constant) else "{}" for part in node.values)
        else:
            continue
        found.extend((node.lineno, line) for line in (value.splitlines() or [value]))
    return found


def _text_literals(path: Path) -> list[tuple[int, str]]:
    found = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
        found.extend((number, next(g for g in match.groups() if g is not None))
                     for match in _TEXT_LITERAL.finditer(line))
    return found


def _claim_offenders() -> list[str]:
    offenders = []
    for path in sorted((ROOT / "backend/app").rglob("*.py")):
        if path == AUTHORITY or "__pycache__" in path.parts:
            continue
        offenders += [f"{path.relative_to(ROOT)}:{line}" for line, value in _python_literals(path)
                      if _CLAIM.search(value)]
    for pattern in _TEXT_SURFACES:
        for path in sorted(ROOT.glob(pattern)):
            relative = path.relative_to(ROOT).as_posix()
            if not path.is_file() or relative in _OTHER_DOMAIN or "node_modules" in path.parts:
                continue
            offenders += [f"{relative}:{line}" for line, value in _text_literals(path) if _CLAIM.search(value)]
    for path in sorted((ROOT / "backend/supabase").rglob("*.sql")):
        for number, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
            if _CLAIM.search(line.split("--", 1)[0]):
                offenders.append(f"{path.relative_to(ROOT).as_posix()}:{number}")
    return offenders


def test_only_the_price_facts_authority_builds_comparison_sentences():
    assert _claim_offenders() == []
    # The authority itself still owns them, so the guard is not vacuous.
    assert any(_CLAIM.search(value) for _, value in _python_literals(AUTHORITY))


@pytest.mark.parametrize("shape", [
    'f"Du sparar {saving}"',
    '"Du sparar " + format_amount(saving, "sek")',
    '"Du sparar %s" % amount',
    '"Spara " + amount',
    'f"Kurserna kostar {x} separat. Besparing: {y}."',
    '" ".join(["Du", "sparar", amount])',
    "\"select 'Du sparar ' || amount\"",
    '"Separata köp: " + total',
])
def test_the_claim_guard_catches_every_sentence_shape(shape, tmp_path):
    module = tmp_path / "surface.py"
    module.write_text(f"def text(saving, amount, x, y, total):\n    return {shape}\n", encoding="utf-8")
    assert any(_CLAIM.search(value) for _, value in _python_literals(module)), shape


@pytest.mark.parametrize("shape", [
    "'Du sparar ' + amount",
    "'Du sparar $amount'",
    "'Du sparar '",
])
def test_the_claim_guard_catches_dart_sentence_shapes(shape, tmp_path):
    module = tmp_path / "surface.dart"
    module.write_text(f"String text(String amount) => {shape};\n", encoding="utf-8")
    assert any(_CLAIM.search(value) for _, value in _text_literals(module)), shape


@pytest.mark.parametrize("text", ["Spara", "Spara ändringar", "innan du sparar", "Sparar …", "Sparat"])
def test_the_claim_guard_leaves_the_ui_verb_alone(text):
    assert not _CLAIM.search(text)


#: Every call of the authority under backend/app, by file, enclosing function
#: and callee, with the behaviour test above that pins its output. A new call
#: fails `test_every_authority_call_is_pinned_by_a_surface_test` until it is
#: listed here AND covered by a behaviour test.
_AUTHORITY_CALLS = {
    ("backend/app/services/discovery_projection_service.py", "_special_offer_discovery_item",
     "offer_price_facts"): "test_package_page_and_catalogue",
    ("backend/app/services/education_package_campaign_service.py", "render_fields",
     "offer_price_facts"): "test_campaign_letter",
    ("backend/app/services/teacher_offer_campaign_email_service.py", "_current_commercial_letter",
     "read_offer_price_facts"): "test_campaign_letter",
    ("backend/app/services/special_offer_price_comparison_service.py", "read_offer_price_facts",
     "offer_price_facts"): "test_campaign_letter",
    ("backend/app/services/intro_offer_email_service.py", "education_price_lines",
     "offer_price_facts"): "test_intro_offer_letter",
    ("backend/app/services/education_offer_preview_service.py", "preview_payload",
     "offer_price_facts"): "test_studio_preview",
}

#: The one place a literal "no terms" mapping is right: the studio preview of
#: a package saved without a duration, which by definition is not an
#: education package.
_NO_TERMS_LITERAL_ALLOWED = {("backend/app/services/education_offer_preview_service.py", "preview_terms")}
_TERMS_KEYS = {"terms_version", "education_duration_months", "included_membership_months"}


def _callee(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _walk_with_function(tree: ast.AST):
    """(enclosing function name or "<module>", node) for every node."""
    stack = [("<module>", tree)]
    while stack:
        function, node = stack.pop()
        yield function, node
        inner = node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else function
        stack.extend((inner, child) for child in ast.iter_child_nodes(node))


def _authority_calls() -> tuple[dict[tuple[str, str, str], list[ast.Call]], list[str]]:
    calls: dict[tuple[str, str, str], list[ast.Call]] = {}
    hand_built_terms = []
    for path in sorted((ROOT / "backend/app").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for function, node in _walk_with_function(tree):
            if isinstance(node, ast.Call):
                name = _callee(node)
                if name in {"offer_price_facts", "read_offer_price_facts"}:
                    calls.setdefault((relative, function, name), []).append(node)
                if name == "fromkeys" and any("OFFER_TERMS_KEYS" in ast.unparse(arg) for arg in node.args):
                    hand_built_terms.append(f"{relative}:{node.lineno} fromkeys(OFFER_TERMS_KEYS)")
            if (
                isinstance(node, ast.Dict)
                and {k.value for k in node.keys if isinstance(k, ast.Constant)} == _TERMS_KEYS
                and all(isinstance(v, ast.Constant) and v.value is None for v in node.values)
                and (relative, function) not in _NO_TERMS_LITERAL_ALLOWED
            ):
                hand_built_terms.append(f"{relative}:{node.lineno} literal no-terms mapping")
    return calls, hand_built_terms


def test_every_authority_call_is_pinned_by_a_surface_test():
    calls, _ = _authority_calls()
    assert set(calls) == set(_AUTHORITY_CALLS)
    for site, test_name in _AUTHORITY_CALLS.items():
        assert callable(globals().get(test_name)), (site, test_name)


def test_no_call_prices_an_offer_with_hand_built_terms():
    calls, hand_built_terms = _authority_calls()
    assert hand_built_terms == []
    for site, nodes in calls.items():
        if site[2] != "offer_price_facts":
            continue
        for node in nodes:
            terms = [keyword.value for keyword in node.keywords if keyword.arg == "terms"]
            assert len(terms) == 1, site
            # The terms come from a stored row or snapshot, never a literal.
            assert not isinstance(terms[0], (ast.Constant, ast.Dict, ast.Call, ast.DictComp)), (
                site, ast.unparse(terms[0]))


def test_the_intro_letter_delivery_uses_the_shared_price_line():
    """The helper is pinned above; this pins that delivery uses it."""
    path = ROOT / "backend/app/services/intro_offer_email_service.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    delivery = next(node for node in ast.walk(tree)
                    if isinstance(node, ast.AsyncFunctionDef) and node.name == "deliver_email_for_notification")
    assignments = [node for node in ast.walk(delivery)
                   if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                   and _callee(node.value) == "education_price_lines"]
    assert len(assignments) == 1
    assert ast.unparse(assignments[0].targets[0]) == "(price_line, education_text)"


def test_old_optional_membership_api_is_gone():
    from app.services import special_offer_price_comparison_service as authority

    assert not hasattr(authority, "compare_prices")
    assert not hasattr(authority, "read_comparison")
    with pytest.raises(ValueError, match="offer_terms_required"):
        authority.offer_price_facts(offer_amount=399000, currency="sek", courses=CASES[0].courses(), terms={})
