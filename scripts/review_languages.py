"""Conservative source-language evidence for ordinary standalone Git reviews."""

import ast
import json
import os
from pathlib import Path
import re
import stat
from html.parser import HTMLParser

import review_ledger as storage


FEATURE = "review-source-languages"
LIMIT = 256 * 1024
SCRIPT = {".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
          ".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "typescript"}
MARKUP = {".html", ".htm", ".vue", ".svelte"}
FILE_MODE = {**SCRIPT, ".py": "python", ".pyi": "python", ".json": "json",
             ".sh": "shell", ".bash": "shell"}
JS_TYPES = {"", "module", "text/javascript", "application/javascript", "text/ecmascript",
            "application/ecmascript"}
TS_TYPES = {"text/typescript", "application/typescript"}
SCRIPT_LANG = {"js": "javascript", "javascript": "javascript", "jsx": "javascript",
               "ts": "typescript", "typescript": "typescript", "tsx": "typescript"}
DATA_TYPES = {"application/json", "application/ld+json", "importmap", "speculationrules"}
FOREIGN_FORM = re.compile(r"(?m)^[ \t]*(?:(?:async[ \t]+)?def[ \t]+\w+[ \t]*\(|"
                          r"from[ \t]+\w+(?:\.\w+)*[ \t]+import\b|<\?php\b)")
TOKEN = re.compile(r"""//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|(["'`])(?:\\[\s\S]|(?!\1)[^\\])*?(?:\1|\Z)""")
JS_FORM = re.compile(
    r"(?m)^\s*(?:(?:export\s+(?:default\s+)?)?(?:async\s+)?function\b[^\n{]*\(|"
    r"(?:export\s+)?(?:const|let|var)\s+[\w$]+(?:\s*=|\s*:)|"
    r"(?:export\s+(?:default\s+)?)?class\s+[\w$]+[^{\n]*\{|"
    r"(?:import\s+.+\bfrom\s+|export\s*\{)|"
    r"(?:module\.exports|exports\.[\w$]+)\s*=|(?:console\.[\w$]+|require)\s*\()"
)
TS_FORM = re.compile(
    r"(?m)(?:^|[;{}])\s*(?:export\s+)?(?:declare\s+)?"
    r"(?:(?:interface|enum|namespace)\s+[\w$]+[^{;]*\{|type\s+[\w$]+(?:<[^>]*>)?\s*=|"
    r"import\s+type(?:\s*[\{*]|\s+[\w$]+\s+from\b)|"
    r"(?:const|let|var)\s+[\w$]+\s*[?!]?\s*:\s*[\w{[(]|"
    r"(?:async\s+)?function\s*[\w$]*\s*(?:<[^>]*>\s*)?\([^)]*:\s*[\w{[(])"
    r"|\)\s*:\s*[\w$][\w$<>\[\] |]*\s*(?:=>|\{)"
    r"|(?:^|[;{}])\s*export\s+type\s*(?:\{|\*)"
    r"|=\s*[^;\n]+\s+(?:as\s+const|satisfies\s+[\w$]+)\b"
)
JSX = re.compile(r"(?:\breturn\b|=>|=|^)\s*\(?\s*<(?:[A-Za-z][\w.:-]*(?:[ \t/>])|>)")
SHEBANG = re.compile(r"^#![ \t]*(?:/[^ \t\n]+/)?(?:env[ \t]+(?:-S[ \t]+)?)?"
                     r"(?:/[^ \t\n]+/)?(python(?:3(?:\.\d+)?)?|node(?:js)?|bash|sh)(?=[ \t\n]|$)")
ATTRIBUTE = re.compile(r"(?P<pattern>/?(?:[\w./-]+|\*\.[\w.-]+))[ \t]+"
                       r"(?:[^ \t]+[ \t]+)*linguist-language=(?P<language>[^ \t#]+)(?:[ \t]|$)")


def result(languages, evidence):
    return {"languages": sorted(set(languages)), "evidence": evidence}


def scrub_script(body):
    return TOKEN.sub(lambda match: "".join("\n" if char == "\n" else " " for char in match[0]), body)


def script_kind(body, declared, jsx=False):
    if not body.strip():
        return None, "empty script"
    code = scrub_script(body)
    if FOREIGN_FORM.search(code):
        return None, "source includes conflicting language syntax"
    typed, jsx_form = bool(TS_FORM.search(code)), bool(JSX.search(code))
    if typed and declared == "javascript":
        return None, "TypeScript syntax conflicts with JavaScript mode"
    if jsx_form and not jsx:
        return None, "JSX syntax outside a supported JSX/TSX mode"
    if typed or jsx_form or JS_FORM.search(code):
        return declared, "source syntax and declared script mode agree"
    return None, "no recognized script syntax"


def shebang(body):
    match = SHEBANG.match(body)
    if not match:
        return None
    interpreter = match[1]
    if interpreter.startswith("python"):
        return "python"
    return "javascript" if interpreter.startswith("node") else "shell"


def python_source(body):
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError, RecursionError):
        return False
    return any(isinstance(node, (ast.Assign, ast.AnnAssign, ast.Import, ast.ImportFrom, ast.FunctionDef,
                                 ast.AsyncFunctionDef, ast.ClassDef)) or
               isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) for node in tree.body)


def script_mode(attrs, vue):
    raw = (attrs.get("type") or "").strip().lower()
    lang = (attrs.get("lang") or "").strip().lower()
    kind = "javascript" if raw in JS_TYPES else "typescript" if raw in TS_TYPES else None
    if raw in DATA_TYPES and not lang:
        return "json"
    if lang:
        override = SCRIPT_LANG.get(lang)
        if override is None or raw and override != kind or not vue and lang in ("jsx", "tsx"):
            return None
        return override
    return kind


class Scripts(HTMLParser):
    def __init__(self, component):
        super().__init__(convert_charrefs=False)
        self.component = component
        self.active = None
        self.closed = []
        self.uncertain = False
        self.has_style = False

    def handle_starttag(self, tag, attrs):
        if tag == "style" or any(name == "style" and value and value.strip() for name, value in attrs):
            self.has_style = True
        if tag != "script":
            return
        values = dict(attrs)
        if len(values) != len(attrs) or self.active is not None:
            self.uncertain = True
        self.active = (values, [])

    def handle_startendtag(self, tag, attrs):
        if tag != "script":
            self.handle_starttag(tag, attrs)
        else:
            if not self.component:
                self.uncertain = True
            else:
                self.handle_starttag(tag, attrs)
                self.handle_endtag(tag)

    def handle_data(self, data):
        if self.active is not None:
            self.active[1].append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.active is not None:
            self.closed.append(self.active)
            self.active = None


def embedded(body, suffix):
    if "<?" in body or "<%" in body:
        return None, "unsupported server-side template syntax"
    parser = Scripts(suffix in (".vue", ".svelte"))
    parser.feed(body)
    parser.close()
    if parser.has_style:
        return None, "embedded style source was not classified"
    if parser.uncertain or parser.active is not None or not parser.closed:
        return None, "no complete, unambiguous script blocks"
    languages = {"html" if suffix in (".html", ".htm") else suffix[1:]}
    for attrs, lines in parser.closed:
        mode = script_mode(attrs, suffix == ".vue")
        if mode is None:
            return None, "unsupported or conflicting embedded script mode"
        source = "".join(lines)
        if not source.strip():
            continue
        if "src" in attrs:
            return None, "script contains both external and inline source"
        if mode == "json":
            if not json_source(source):
                return None, "invalid embedded JSON"
        else:
            mode, reason = script_kind(source, mode, jsx=(attrs.get("lang") or "").strip().lower() in ("jsx", "tsx"))
            if mode is None:
                return None, reason
        languages.add(mode)
    return result(languages, "complete script blocks with compatible type/lang and source syntax"), None


def json_source(body):
    try:
        json.loads(body)
    except (ValueError, RecursionError):
        return False
    return True


def classify(body, name, mode):
    suffix = Path(name).suffix.lower()
    interpreter = shebang(body)
    declared = FILE_MODE.get(suffix)
    if declared and interpreter and declared != interpreter:
        return None, "interpreter conflicts with the file mode"
    if suffix in MARKUP and interpreter is None:
        return embedded(body, suffix)
    if not declared and interpreter and (not suffix or mode == "100755"):
        declared = interpreter
    if declared in ("javascript", "typescript"):
        kind, evidence = script_kind(body, declared, suffix in (".jsx", ".tsx"))
        if kind:
            return result([kind], evidence), None
        return None, evidence
    if declared == "python" and python_source(body):
        return result(["python"], "Python grammar and top-level source syntax"), None
    if declared == "json" and json_source(body):
        return result(["json"], "parsed JSON data"), None
    if declared == "shell" and interpreter == "shell":
        return result(["shell"], "explicit shell interpreter"), None
    return None, "unsupported suffix or insufficient content evidence"


def regular_blob(root, name):
    path = storage.safe_path(root, name)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            return None
        return stream.read(LIMIT + 1)


def captured_text(root, base, name, entry):
    if entry["mode"] == "120000":
        return None
    if entry["mode"] == "deleted":
        size = storage.git(root, ["cat-file", "-s", f"{base}:{name}"])
        if int(size) > LIMIT:
            return None
        body = storage.git(root, ["show", f"{base}:{name}"])
    else:
        body = regular_blob(root, name)
    if body is None or len(body) > LIMIT:
        return None
    storage.require(storage.digest(body) == entry["blob"], f"Source changed during language detection: {name}")
    try:
        return body.decode("utf-8-sig") if b"\0" not in body else None
    except UnicodeError:
        return None


def attributes(scope, root, current_entry):
    name = ".gitattributes"
    current = captured_text(root, scope["base"], name, current_entry) if current_entry else None
    baseline = None
    if any(item["mode"] == "deleted" for item in scope["files"].values()):
        matches = storage.git(root, ["ls-tree", scope["base"], "--", name])
        if matches.startswith((b"100644 blob ", b"100755 blob ")):
            object_id = matches.split()[2].decode("ascii")
            size = storage.git(root, ["cat-file", "-s", object_id])
            if int(size) <= LIMIT:
                baseline = storage.git(root, ["cat-file", "blob", object_id]).decode("utf-8", errors="replace")
    return current or "", baseline or ""


def attribute_rules(body):
    rules = []
    for line in reversed(body.splitlines()):
        match = ATTRIBUTE.match(line)
        if match:
            hint = match["language"].lower().replace("+", " ")
            normalized = {"jsx": "javascript", "tsx": "typescript", "shell script": "shell"}.get(hint, hint)
            rules.append((match["pattern"], normalized))
    return rules


def language_hint(name, rules):
    for pattern, hint in rules:
        if pattern.startswith("*.") and name.endswith(pattern[1:]) or name == pattern.lstrip("/"):
            return hint
    return None


def detect(scope, current_attributes):
    root = Path(scope["root"])
    detected, unknown = {}, {}
    current, baseline = map(attribute_rules, attributes(scope, root, current_attributes))
    for name, entry in scope["files"].items():
        suffix = Path(name).suffix.lower()
        if suffix and suffix not in FILE_MODE and suffix not in MARKUP and entry["mode"] != "100755":
            unknown[name] = "unsupported file mode"
            continue
        content = captured_text(root, scope["base"], name, entry)
        if content is None:
            unknown[name] = "not bounded UTF-8 regular source"
            continue
        record, reason = classify(content, name, entry["mode"])
        hint = language_hint(name, baseline if entry["mode"] == "deleted" else current)
        if record is not None and hint and hint not in record["languages"]:
            record, reason = None, "root .gitattributes language conflicts with source evidence"
        if record is None:
            unknown[name] = reason
            continue
        evidence = record["evidence"]
        if hint:
            evidence += f"; matching root .gitattributes linguist-language={hint}"
        origin = "comparison" if entry["mode"] == "deleted" else "snapshot"
        detected[name] = {**record, "evidence": f"{evidence}; {origin} blob {entry['blob']}"}
    return {"records": detected, "unknown": unknown}
