from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import unicodedata
from urllib.parse import urlsplit
import zipfile

import pypdf
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject
import reportlab
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from app.services import swedish_time

RENDERER_VERSION = "aveli.credential.pdf.fixture-2026-10-30.1"
REGISTRY_SHA256 = "b91ceb1ac4c49edd457cd06238aeeee79c3ac6e3d81e08bebab0f903e6b777dd"
APPROVED_REGISTRY_SHA256 = "29a45a4a8677f5779d4aafb0e477d88e76bcac274a6f2f5fda64655243497e4a"
TRUSTED_REGISTRIES = {
    REGISTRY_SHA256: "2026-10-30.1",
    APPROVED_REGISTRY_SHA256: "2026-10-30.2",
}
TEXT_CATALOG_SHA256 = "a76de3d8c9bfa3422f9deecc67a8acc2ee23e0a3481917e9664381ee1f010c83"
FONT_NAME = "AveliCredentialVera"
FONT_PATH = Path(reportlab.__file__).resolve().parent / "fonts" / "Vera.ttf"
BIDI_CONTROLS = frozenset([0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)])


class DocumentRenderError(ValueError):
    """Structural/compatibility failure, without private values in its message."""


class NameReviewRequired(DocumentRenderError):
    """A valid name cannot be represented without loss in this renderer."""


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def normalize_name(value: str) -> str:
    if not isinstance(value, str):
        raise DocumentRenderError("invalid_name")
    name = unicodedata.normalize("NFC", value.strip())
    if not 1 <= len(name) <= 120:
        raise DocumentRenderError("invalid_name")
    if any(ord(c) < 32 or 0x7F <= ord(c) <= 0x9F or ord(c) in BIDI_CONTROLS
           or ord(c) in (0x2028, 0x2029) or 0xD800 <= ord(c) <= 0xDFFF for c in name):
        raise DocumentRenderError("invalid_name")
    return name


def _font() -> TTFont:
    if FONT_NAME not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT_NAME, str(FONT_PATH)))
    return pdfmetrics.getFont(FONT_NAME)


def _supported(value: str) -> str:
    value = normalize_name(value)
    font = _font()
    # This revision deliberately supports a measured Western character set.
    # Other scripts go to review; no replacement, transliteration or truncation.
    try:
        value.encode("cp1252")
    except UnicodeEncodeError as exc:
        raise NameReviewRequired("unsupported_glyph") from exc
    if any(ord(c) not in font.face.charToGlyph for c in value):
        raise NameReviewRequired("unsupported_glyph")
    return value


@dataclass(frozen=True)
class CredentialSnapshot:
    id: str
    user_id: str
    course_family_id: str
    title: str
    credential_number: str
    issued_at: datetime
    examiner_signature_name: str
    assessment_attempt_id: str
    assessment_version_id: str
    issued_by_authority: str = "Aveli"
    assessment_version: int = 1


@dataclass(frozen=True)
class DocumentRevision:
    revision: int
    student_name_snapshot: str
    template_id: str
    template_version: str
    place_snapshot: str | None = None
    verification_url: str = ""


@dataclass(frozen=True)
class RenderedDocument:
    content: bytes
    content_sha256: str
    filename: str
    issued_date: str
    student_name: str
    field_values: dict[str, str]
    field_font_sizes: dict[str, float]
    template_sha256: str
    renderer_binding: dict[str, str]
    fixture_only: bool


class VerifiedTemplatePackage:
    """Reads the adopted artifact without extracting or modifying its members."""

    def __init__(self, registry: dict, manifest: dict, members: dict[str, bytes],
                 catalog: dict[str, str], registry_sha256: str):
        self.registry = registry
        self.manifest = manifest
        self.members = members
        self.catalog = catalog
        self.registry_sha256 = registry_sha256

    @classmethod
    def load(cls, registry_path: Path, archive_path: Path, package_dir: Path,
             catalog_path: Path, *, expected_registry_sha256: str = REGISTRY_SHA256) -> "VerifiedTemplatePackage":
        registry_bytes = Path(registry_path).read_bytes()
        if (expected_registry_sha256 not in TRUSTED_REGISTRIES
                or digest(registry_bytes) != expected_registry_sha256):
            raise DocumentRenderError("registry_digest_mismatch")
        registry = json.loads(registry_bytes)
        package_version = TRUSTED_REGISTRIES[expected_registry_sha256]
        if registry["package"]["package_version"] != package_version:
            raise DocumentRenderError("package_version_mismatch")
        archive = Path(archive_path).read_bytes()
        if digest(archive) != registry["package"]["archive_sha256"]:
            raise DocumentRenderError("archive_digest_mismatch")
        manifest_bytes = (Path(package_dir) / "manifest.json").read_bytes()
        if digest(manifest_bytes) != registry["package"]["manifest_sha256"]:
            raise DocumentRenderError("manifest_digest_mismatch")
        catalog_bytes = Path(catalog_path).read_bytes()
        if digest(catalog_bytes) != TEXT_CATALOG_SHA256:
            raise DocumentRenderError("catalog_digest_mismatch")
        catalog = {x["text_id"]: x["value"] for x in json.loads(catalog_bytes)["entries"]}
        manifest = json.loads(manifest_bytes)
        if manifest["package_version"] != package_version:
            raise DocumentRenderError("package_version_mismatch")
        members: dict[str, bytes] = {}
        with zipfile.ZipFile(BytesIO(archive)) as zipped:
            candidates = [n for n in zipped.namelist() if n.endswith("/manifest.json")]
            if len(candidates) != 1 or zipped.read(candidates[0]) != manifest_bytes:
                raise DocumentRenderError("archive_manifest_mismatch")
            prefix = candidates[0][:-len("manifest.json")]
            for binding in registry["family_bindings"]:
                relative = PurePosixPath(binding["member_path"])
                if relative.is_absolute() or ".." in relative.parts:
                    raise DocumentRenderError("invalid_member_path")
                member = zipped.read(prefix + str(relative))
                local = (Path(package_dir) / str(relative)).read_bytes()
                if member != local or digest(member) != binding["member_sha256"]:
                    raise DocumentRenderError("member_digest_mismatch")
                members[binding["family_id"]] = member
        if len(members) != 7:
            raise DocumentRenderError("incomplete_package")
        return cls(registry, manifest, members, catalog, expected_registry_sha256)

    def binding_for(self, family_id: str) -> tuple[dict, dict]:
        bindings = [b for b in self.registry["family_bindings"] if b["family_id"] == family_id]
        templates = [t for t in self.manifest["templates"] if t["family_id"] == family_id]
        if len(bindings) != 1 or len(templates) != 1:
            raise DocumentRenderError("unknown_family")
        binding, template = bindings[0], templates[0]
        if (template["sha256"] != binding["member_sha256"]
                or template["template_id"] != binding["template_id"]
                or template["template_version"] != binding["template_version"]
                or digest(self.members[family_id]) != binding["member_sha256"]):
            raise DocumentRenderError("member_binding_mismatch")
        return binding, template


def render_document(package: VerifiedTemplatePackage, credential: CredentialSnapshot,
                    revision: DocumentRevision) -> RenderedDocument:
    """Normal entrypoint stays closed for the currently adopted registry.

    No production definition/subject/education claim is inferred from artwork.
    A future approved compatibility implementation needs its own build act.
    """
    binding, _ = package.binding_for(credential.course_family_id)
    compatibility = binding["runtime_compatibility"]
    if not compatibility["enabled"] or not compatibility["allowed_frozen_titles"]:
        raise DocumentRenderError("compatibility_needs_review")
    # This local act does not implement the runtime evidence/authorization gate.
    raise DocumentRenderError("runtime_delivery_not_implemented")


def render_fixture_document(package: VerifiedTemplatePackage, credential: CredentialSnapshot,
                            revision: DocumentRevision) -> RenderedDocument:
    """Explicit local fixture path. It cannot silently accept a real snapshot."""
    for value in (credential.id, credential.user_id, credential.assessment_attempt_id, credential.assessment_version_id):
        if not isinstance(value, str) or not value.startswith("fixture-"):
            raise DocumentRenderError("fixture_identifiers_required")
    if not re.fullmatch(r"TEST-\d{4}-\d{3}", credential.credential_number):
        raise DocumentRenderError("fixture_number_required")
    if credential.issued_by_authority != "Aveli":
        raise DocumentRenderError("wrong_issuer")
    if (isinstance(credential.assessment_version, bool)
            or not isinstance(credential.assessment_version, int) or credential.assessment_version < 1):
        raise DocumentRenderError("invalid_assessment_version")
    binding, template = package.binding_for(credential.course_family_id)
    if credential.title != binding["candidate_credential_title"]:
        raise DocumentRenderError("fixture_title_mismatch")
    if revision.template_id != binding["template_id"] or revision.template_version != binding["template_version"]:
        raise DocumentRenderError("template_version_mismatch")
    if isinstance(revision.revision, bool) or not isinstance(revision.revision, int) or revision.revision < 1:
        raise DocumentRenderError("invalid_revision")
    if binding["fixed_signer_names"] and credential.examiner_signature_name not in binding["fixed_signer_names"]:
        raise DocumentRenderError("fixed_signer_mismatch")
    parsed_link = urlsplit(revision.verification_url)
    if (parsed_link.scheme or parsed_link.netloc
            or revision.verification_url != f"../index.html#verify/{credential.credential_number}"):
        raise DocumentRenderError("fixture_local_verification_required")
    return _render(package, credential, revision, binding, template)


def _render(package: VerifiedTemplatePackage, credential: CredentialSnapshot,
            revision: DocumentRevision, binding: dict, template: dict) -> RenderedDocument:
    name = _supported(revision.student_name_snapshot)
    examiner = _supported(credential.examiner_signature_name)
    issued_date = swedish_time.format_swedish_date_with_year(credential.issued_at)
    _supported(credential.title)
    fields = {f["name"] for f in template["fields"]}
    values = {"student_name": name}
    if "place_and_date" in fields:
        values["place_and_date"] = issued_date if revision.place_snapshot is None else _supported(revision.place_snapshot) + ", " + issued_date
    else:
        if revision.place_snapshot is not None:
            raise DocumentRenderError("template_has_no_place_field")
        values.update(issued_date=issued_date, teacher_name=examiner)
    original = PdfReader(BytesIO(package.members[credential.course_family_id]))
    if len(original.pages) != 1 or set(original.get_fields() or {}) != fields:
        raise DocumentRenderError("template_fields_mismatch")
    page = original.pages[0]
    width, height = float(page.mediabox.width), float(page.mediabox.height)
    if any(abs(actual - expected) > 0.01 for actual, expected in zip((width, height), template["page_size_points"])):
        raise DocumentRenderError("template_geometry_mismatch")
    overlay_data = BytesIO()
    overlay = canvas.Canvas(overlay_data, pagesize=(width, height), invariant=1, pageCompression=1)
    sizes: dict[str, float] = {}
    for field in template["fields"]:
        value = values[field["name"]]
        _supported(value)
        x0, y0, x1, y1 = field["rect_pdf_points"]
        nominal = field["font_size_max"]
        size = min(nominal, nominal * (x1 - x0 - 6) / max(pdfmetrics.stringWidth(value, FONT_NAME, nominal), 1))
        size = int(size * 100) / 100  # Never round a just-fitting value upward.
        if size < field["font_size_min"]:
            raise NameReviewRequired("text_does_not_fit")
        sizes[field["name"]] = size
        overlay.setFillColorRGB(*field["text_color_rgb"])
        if template["key"] == "anglar":
            overlay.setStrokeColorRGB(1, 1, 1)
            overlay.setLineWidth(0.6)
            # Paint the halo behind solid dark glyphs; stroke-after-fill would
            # erase thin stems and make the letters look hollow.
            text = overlay.beginText(x0 + 2, y0 + 4)
            text.setFont(FONT_NAME, size)
            text.setTextRenderMode(1)
            text.textOut(value)
            text.setTextOrigin(x0 + 2, y0 + 4)
            text.setTextRenderMode(0)
            text.textOut(value)
            overlay.drawText(text)
        else:
            overlay.setFont(FONT_NAME, size)
            overlay.drawString(x0 + 2, y0 + 4, value)
    overlay.save()
    writer = PdfWriter()
    writer.add_page(page)
    # Original empty form appearances are not reused or allowed to remain editable.
    writer.pages[0].pop(NameObject("/Annots"), None)
    writer.pages[0].pop(NameObject("/AA"), None)
    writer.pages[0].merge_page(PdfReader(BytesIO(overlay_data.getvalue())).pages[0])
    writer.add_page(PdfReader(BytesIO(_fact_page(package, credential, revision, name, issued_date))).pages[0])
    for key in ("/AcroForm", "/OpenAction", "/AA", "/Names", "/Metadata"):
        writer.root_object.pop(NameObject(key), None)
    if writer._info is not None:
        writer._info.get_object().clear()
    writer.add_metadata({"/Producer": RENDERER_VERSION, "/Title": "Lokalt diplomexempel med testdata"})
    target = BytesIO()
    writer.write(target)
    data = target.getvalue()
    check = PdfReader(BytesIO(data))
    if len(check.pages) != 2 or check.get_fields() or any(a.get_object().get("/Subtype") == "/Widget" for p in check.pages for a in p.get("/Annots", [])):
        raise DocumentRenderError("flattening_failed")
    source_hash = digest(Path(__file__).read_bytes())
    renderer_binding = {"version": RENDERER_VERSION, "source_sha256": source_hash,
                        "pypdf_version": pypdf.__version__, "reportlab_version": reportlab.Version,
                        "font_name": FONT_NAME, "font_sha256": digest(FONT_PATH.read_bytes()),
                        "swedish_time_sha256": digest(Path(swedish_time.__file__).read_bytes())}
    return RenderedDocument(data, digest(data), f"{credential.credential_number}-r{revision.revision}.pdf",
                            issued_date, name, values, sizes, binding["member_sha256"], renderer_binding, True)


def _wrapped_lines(text: str, width: float, size: float) -> list[str]:
    """Wrap with character fallback; concatenation reproduces every character."""
    lines: list[str] = []
    while text:
        end = 0
        while end < len(text) and pdfmetrics.stringWidth(text[:end + 1], FONT_NAME, size) <= width:
            end += 1
        if not end:
            raise NameReviewRequired("facts_text_does_not_fit")
        if end < len(text):
            space = text.rfind(" ", 0, end)
            if space > 0:
                end = space + 1
        lines.append(text[:end])
        text = text[end:]
    return lines or [""]


def _fact_page(package: VerifiedTemplatePackage, credential: CredentialSnapshot,
               revision: DocumentRevision, name: str, issued_date: str) -> bytes:
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=A4, invariant=1, pageCompression=1)
    width, height = A4
    page.setFillColorRGB(0.14, 0.25, 0.21)
    page.setFont(FONT_NAME, 23)
    page.drawString(44, height - 68, package.catalog["credential.document.fact.title"])
    page.setStrokeColorRGB(0.75, 0.79, 0.72)
    page.line(44, height - 86, width - 44, height - 86)
    lines = [name, credential.title,
             package.catalog["credential.document.fact.number"].format(credential_number=credential.credential_number),
             package.catalog["credential.document.fact.issued"].format(issued_date=issued_date, assessment_version=credential.assessment_version),
             package.catalog["credential.document.fact.examiner"].format(examiner_signature_name=credential.examiner_signature_name),
             package.catalog["credential.document.fact.revision"].format(revision=revision.revision),
             package.catalog["credential.document.fact.verify"]]
    y = height - 124
    for index, line in enumerate(lines):
        size = 16 if index < 2 else 11
        for wrapped in _wrapped_lines(line, width - 88, size):
            if y < 260:
                raise NameReviewRequired("facts_page_does_not_fit")
            page.setFont(FONT_NAME, size)
            page.drawString(44, y, wrapped)
            y -= size + 7
        y -= 17
    page.setFont(FONT_NAME, 10)
    label = "Öppna lokal statusvisning för " + credential.credential_number
    page.drawString(44, y, label)
    page.linkURL(revision.verification_url, (44, y - 3, width - 44, y + 12), relative=1, thickness=0)
    page.setFillColorRGB(0.96, 0.93, 0.85)
    page.roundRect(36, 84, width - 72, 126, 9, fill=1, stroke=0)
    page.setFillColorRGB(0.28, 0.22, 0.10)
    page.setFont(FONT_NAME, 12)
    page.drawString(50, 181, "GRANSKNINGSEXEMPLAR - FIKTIVA UPPGIFTER")
    page.setFont(FONT_NAME, 10)
    for j, text in enumerate(("Det här dokumentet demonstrerar originalmallen och appens ifyllnad.",
                              "Det är inget utfärdat elevdiplom och styrker ingen utbildning.",
                              "Originalets fasta text och tryckta namn är bevarade för granskning.",
                              "Verklig leverans kräver en godkänd diplomdefinition och rätt mallversion.")):
        page.drawString(50, 157 - j * 16, text)
    page.setFillColorRGB(0.35, 0.42, 0.38)
    page.setFont(FONT_NAME, 9)
    page.drawString(44, 45, "Sida 2 av 2 · Lokal granskning · Ingen produktionsaktivering")
    page.save()
    return stream.getvalue()
