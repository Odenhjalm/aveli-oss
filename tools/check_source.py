"""Check a source checkout offline. Run only on code you trust."""

import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import warnings

ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return sha(
        json.dumps(
            obj,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    )


def read(path):
    return json.loads((ROOT / path).read_bytes())


def check_distribution():
    """Catch common distribution mistakes without logging suspicious values."""
    paths = []
    if (ROOT / ".git").exists():
        names = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        paths = [ROOT / f.decode("utf-8") for f in names.split(b"\0") if f]
    else:
        paths = [f for f in ROOT.rglob("*") if f.is_file()]

    prohibited = re.compile(
        r"(?i)(?:^|/)(?:\.env(?:\..*)?|\.ssh|id_(?:rsa|ed25519)|"
        r"GoogleService-Info\.plist|google-services\.json|"
        r"key\.properties|credentials\.json|.*\.(?:pem|p8|p12|pfx|key|"
        r"mobileprovision|keystore|jks|dump|sqlite3?|log|zip))$"
    )
    signals = re.compile(
        rb"-----BEGIN (?:OPENSSH |RSA |EC |DSA |ENCRYPTED )?PRIVATE KEY-----"
        rb"|(?:sk_live_|rk_live_|github_pat_|ghp_|sk-proj-)[a-zA-Z0-9_-]{18,}"
        rb"|AKIA[A-Z0-9]{16}\b|AIza[A-Za-z0-9_-]{35}\b"
    )
    require(bool(paths), "Source inventory is empty")
    for f in paths:
        rel = f.relative_to(ROOT).as_posix()
        require(
            not f.is_symlink() and f.resolve().is_relative_to(ROOT),
            "A file points outside the distribution or uses a symbolic link",
        )
        require(not prohibited.search(rel), "Unexpected configuration, key or archive")
        if f.suffix not in {".png", ".ico"}:
            data = f.read_bytes()
            require(b"\x00" not in data, "Unexpected binary content")
            require(not signals.search(data), "Potential credential detected")
    print(f"Checked {len(paths)} files for common packaging mistakes.")


def check_sql():
    path = "backend/supabase/baseline_v2_slots.lock.json"
    db = read(path)
    require(
        db["status"] == "SOURCE_ONLY" and db["lock_file"] == path,
        "Unexpected baseline status or path",
    )
    directory = "backend/supabase/baseline_v2_slots"
    slots = db["slots"]
    require(
        [entry["slot"] for entry in slots] == list(range(1, 232)),
        "Slots must be contiguous and ordered",
    )
    listed = set()
    for entry in slots:
        name = entry["filename"]
        require(
            re.fullmatch(rf"V2_{entry['slot']:04d}_[a-zA-Z0-9_]+\.sql", name)
            and entry["path"] == f"{directory}/{name}",
            "Unexpected SQL path",
        )
        listed.add(name)
    require(
        listed == {p.name for p in (ROOT / directory).glob("*.sql")},
        "SQL files differ from inventory",
    )
    substrates = db["local_dev_substrate_files"]
    require(
        len(substrates) == 2
        and {q["path"] for q in substrates}
        == {
            "ops/sql/minimal_storage_substrate.sql",
            "ops/sql/minimal_auth_substrate.sql",
        },
        "Unexpected substrate list",
    )
    for item in slots + substrates:
        data = (ROOT / item["path"]).read_text(encoding="utf-8").encode()
        require(sha(data) == item["sha256"], f"SQL mismatch in {item['filename']}")
    print(
        "SQL inventory matches all 231 slots and two substrates. No database was started."
    )


def constant(file, name):
    tree = ast.parse((ROOT / file).read_bytes())
    node = next(
        n
        for n in tree.body
        if isinstance(n, ast.Assign)
        and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id == name
    )
    return ast.literal_eval(node.value)


def check_forms():
    registry = "backend/app/services/practice_reflection_registry.py"
    bundles = constant(
        "backend/app/services/diploma_practice_text_catalog.py", "FIXED_BUNDLES"
    )
    sources = constant(registry, "SOURCES")
    require(
        len(sources) == 3
        and {item[0] for item in sources}
        == {
            f"examples/reflections/{name}.json"
            for name in ("individual", "guided", "guided_access")
        },
        "Unexpected form set",
    )
    count = 0
    for path, digest, _ in sources:
        require(sha((ROOT / path).read_bytes()) == digest, f"Source mismatch in {path}")
        package = read(path)
        bundle = package.get("text_bundle")
        if bundle:
            require(
                bundle == bundles[bundle["bundle_id"]]
                and canonical(bundle["texts"]) == bundle["hash"],
                "Invalid text bundle",
            )
        require(package["families"], "Missing form")
        for record in package["families"]:
            form = record["definition"]
            h = canonical(form)
            require(
                h == record["definition_sha256"]
                and record["template_ref"]
                == f"c3-reflection:{form['family_id']}:sha256:{h}",
                "Form identity mismatch",
            )
            if bundle:
                require(
                    all(
                        form["presentation_binding"][k] == bundle[k]
                        for k in ("bundle_id", "locale", "version", "hash")
                    ),
                    "Invalid form binding",
                )
            count += 1
    print(f"Checked {count} synthetic form definitions and their source bindings.")


def check_python():
    count = 0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        for directory in ("aveli_os", "backend", "examples", "ops", "tools"):
            for file in (ROOT / directory).rglob("*.py"):
                if any(
                    t in file.parts
                    for t in (".venv", "node_modules", "__pycache__", "build")
                ):
                    continue
                compile(file.read_bytes(), str(file.relative_to(ROOT)), "exec")
                count += 1
    print(f"Compiled {count} Python sources in memory.")


def check_lab_navigation(html, observations):
    """Match the selector, source links and scenario URLs to measured cases."""
    reviews = json.loads(html.split("const reviews = ", 1)[1].split(";\nconst labels =", 1)[0])
    labels = json.loads(html.split("const labels = ", 1)[1].split(";\nconst publishedCommit", 1)[0])
    cases = observations["cases"]
    keys = {(item["group"], item["case"]) for item in cases}
    require(len(keys) == len(cases) == len(labels) == 21, "Unexpected review case count")
    require({case for _, case in keys} == set(labels), "Scenario labels differ")
    require({group for group, _ in keys} == set(reviews), "Review groups differ")
    for item in cases:
        result = item["observed"]
        count = len(result) if isinstance(result, list) else 1
        require(count == len(reviews[item["group"]]["fields"]), "Missing result label")
    for group, review in reviews.items():
        require((group, review["initial"]) in keys, "Missing default scenario")
        path = "backend/app/services/" + review["file"]
        segments = observations["files"][path]["segments"]
        require(bool(review["functions"]), "Missing source links")
        for name in review["functions"]:
            require(name in segments, "Source link refers to an unmeasured function")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    links = set(re.findall(r"https://odenhjalm\.github\.io/aveli-oss/#([\w/-]+)", readme))
    require(
        links == {f"{group}/{entry['initial']}" for group, entry in reviews.items()},
        "README links differ from Review Lab defaults",
    )



def check_docs():
    for path in [
        *ROOT.glob("*.md"),
        *(ROOT / "docs").rglob("*.md"),
        *(ROOT / "aveli_os").rglob("*.md"),
        ROOT / "backend/README.md",
        ROOT / "frontend/README.md",
    ]:
        for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            if "://" in link:
                continue
            name, _, fragment = link.partition("#")
            dest = (path.parent / name).resolve() if name else path
            require(
                dest.is_relative_to(ROOT) and dest.exists(),
                f"Broken link in {path.name}",
            )
            if fragment:
                headings = re.findall(
                    r"^#+ (.+)$", dest.read_text(encoding="utf-8"), re.M
                )
                anchors = {
                    re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-")
                    for h in headings
                }
                require(fragment in anchors, f"Broken heading link in {path.name}")
    html = (ROOT / "examples/index.html").read_text(encoding="utf-8")
    measured = html.split("const measured=", 1)[1].split(", el=id=>", 1)[0]
    require(
        json.loads(measured) == read("examples/observations.json"),
        "The review page and the recorded results disagree",
    )
    check_lab_navigation(html, json.loads(measured))
    for link in re.findall(r'href="([^"]+)"', html):
        dest = (ROOT / "examples" / link).resolve()
        require(
            dest.is_relative_to(ROOT) and dest.is_file(), "Broken local review link"
        )
    for path in read("examples/observations.json")["files"]:
        require(
            Path(path).name in html and (ROOT / path).is_file(),
            "Missing service reference",
        )
    print("Guide links and embedded observations match.")


if __name__ == "__main__":
    require(sys.version_info >= (3, 11), "Use Python 3.11 or later")
    check_distribution()
    check_sql()
    check_forms()
    check_docs()
    check_python()
    subprocess.run(
        [sys.executable, "-IB", "examples/review_lab.py", "--check"],
        cwd=ROOT,
        check=True,
    )
