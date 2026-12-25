"""Read-only inventory of RTL and supporting specifications."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path, PureWindowsPath
import re
from typing import NamedTuple
from xml.etree import ElementTree
import zipfile


RTL = {".v", ".sv", ".vh", ".svh"}
FILELIST = {".f", ".flist", ".lst", ".filelist", ".vf", ".vlist"}
PLAIN_SPEC = {".md", ".txt", ".csv", ".tsv", ".rst", ".adoc"}
SPEC = PLAIN_SPEC | {".docx", ".xlsx", ".pdf"}
IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*|\\\S+")
TOKEN = re.compile(
    r'//[^\r\n]*|/\*[\s\S]*?(?:\*/|$)|"(?:\\.|[^"\\])*"'
    r'|\\\S+|[A-Za-z_$][\w$]*|[^\s]'
)
DIRECTIVE = re.compile(r"(?m)^[ \t]*\x60([a-zA-Z_]\w*)(?:\\\r?\n|[^\r\n])*")
INCLUDE = re.compile(r'^[ \t]*\x60include[ \t]+"([^"\r\n]+)"')
OPEN = {"(": ")", "[": "]", "{": "}"}
MAX_EXCERPT = 24000


class Token(NamedTuple):
    text: str
    start: int
    end: int
    line: int


def _gap(gaps, target, reason, next_step):
    entry = {"target": target, "reason": reason, "next": next_step}
    if entry not in gaps:
        gaps.append(entry)


def _blank(text):
    return re.sub(r"[^\r\n]", " ", text)


def _clean(source):
    return TOKEN.sub(
        lambda match: _blank(match[0]) if match[0].startswith(("//", "/*")) else match[0],
        source,
    )


def _path(root, name, bases):
    if not name or any(char in name for char in ("$", "*", "?", "%", "\x00")):
        raise ValueError(f"Unexpanded or invalid path: {name!r}")
    path = Path(name.replace("\\", "/"))
    windows = PureWindowsPath(name)
    if (windows.drive or windows.root) and not path.is_absolute():
        raise ValueError(f"Unsupported path: {name!r}")
    candidates = []
    for base in bases:
        candidate = (base / path).resolve()
        if candidate.is_relative_to(root):
            candidates.append(candidate)
    if not candidates:
        raise ValueError(f"Path leaves project root: {name}")
    return next((item for item in candidates if item.exists()), candidates[0])


def _words(source):
    for line in source.splitlines():
        for match in re.finditer(r'''(?:"[^"]*"|'[^']*'|[^\s"'])+''', line):
            word = match[0]
            if word.startswith(("#", "//")):
                break
            yield word.replace('"', "").replace("'", "")


def _xml(archive, name):
    if archive.getinfo(name).file_size > 8_000_000:
        raise ValueError(f"XML member exceeds 8 MB: {name}")
    return ElementTree.fromstring(archive.read(name))


def _xml_text(node):
    return "".join(item.text or "" for item in node.findall(".//{*}t"))


def _spec(data, suffix):
    if suffix in PLAIN_SPEC:
        return data.decode("utf-8-sig")
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n".join(f"[page {n}] {page.extract_text() or ''}"
                         for n, page in enumerate(reader.pages[:20], 1))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if suffix == ".docx":
            text = _xml(archive, "word/document.xml")
            return "\n".join(_xml_text(node) for node in text.findall(".//{*}p"))
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = _xml(archive, "xl/sharedStrings.xml")
            strings = [_xml_text(node) for node in shared.findall(".//{*}si")]
        rows = []
        for name in sorted(archive.namelist()):
            if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name):
                continue
            rows.append(name)
            for row in _xml(archive, name).findall(".//{*}row"):
                cells = []
                for cell in row.findall("{*}c"):
                    value = cell.findtext("{*}v") or _xml_text(cell)
                    if cell.get("t") == "s" and value.isdigit() and int(value) < len(strings):
                        value = strings[int(value)]
                    cells.append(f"{cell.get('r', '?')}={value}")
                rows.append("\t".join(cells))
        return "\n".join(rows)


def _inventory(root, paths, result):
    sources = {}
    gaps = result["gaps"]
    directories = []
    seen = set()
    includes_scanned = set()
    pending = []

    def enqueue(name, bases, location, kind=None):
        try:
            pending.append((_path(root, name, bases), location, kind))
        except (ValueError, OSError, RuntimeError) as exc:
            _gap(gaps, location, f"{name}: {exc}", "Provide a literal project-local path.")

    for name in paths:
        try:
            pending.append((_path(root, name, (root,)), name, None))
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"Cannot resolve input path: {name}") from exc

    index = 0
    while index < len(pending):
        while index < len(pending):
            path, location, kind = pending[index]
            index += 1
            relative = path.relative_to(root).as_posix()
            suffix = path.suffix.lower()
            kind = kind or ("list" if suffix in FILELIST else "spec" if suffix in SPEC else "rtl")
            if (path, kind) in seen:
                continue
            seen.add((path, kind))
            try:
                if path.is_dir():
                    for item in sorted(path.rglob("*")):
                        if {".git", ".rtl-precheck", ".agents", ".codex", ".claude", ".dsh"} & set(item.relative_to(path).parts):
                            continue
                        if item.suffix.lower() in RTL | FILELIST and item.is_file():
                            enqueue(item.as_posix(), (root,), relative)
                    continue
                if not path.is_file():
                    _gap(gaps, location, f"Missing input {relative}", "Provide the file or correct its path.")
                    continue
                data = path.read_bytes()
                result["files"][relative] = hashlib.sha256(data).hexdigest()
                if kind == "spec":
                    try:
                        excerpt = _spec(data, suffix)
                    except Exception as exc:
                        _gap(gaps, relative, f"Specification extraction failed ({type(exc).__name__}).",
                             "Provide a UTF-8 export or make an offline PDF parser available.")
                    else:
                        result["documents"].append({
                            "source": relative, "text": excerpt[:MAX_EXCERPT],
                            "excerpt": len(excerpt) > MAX_EXCERPT or suffix == ".pdf",
                        })
                    continue
                source = data.decode("utf-8-sig")
            except (OSError, UnicodeError) as exc:
                _gap(gaps, relative, f"Could not read input ({type(exc).__name__}).",
                     "Provide a readable UTF-8 file.")
                continue
            if kind == "rtl":
                sources[relative] = _clean(source)
                continue

            words = iter(_words(source))
            bases = (path.parent, root)
            for word in words:
                if word in {"-f", "-F", "-v", "-I", "-y", "-D"}:
                    value = next(words, "")
                    if word in {"-f", "-F", "-v"} and value:
                        enqueue(value, bases, relative, "rtl" if word == "-v" else "list")
                        continue
                    if word == "-I" and value:
                        word = f"+incdir+{value}"
                    else:
                        _gap(gaps, relative, f"Unresolved filelist option {word} {value}".strip(),
                             "Provide the configured RTL source manifest.")
                        continue
                if word.startswith("-I") and len(word) > 2:
                    word = f"+incdir+{word[2:]}"
                if word.startswith("+incdir+"):
                    for value in word.removeprefix("+incdir+").split("+"):
                        try:
                            directory = _path(root, value, bases)
                            if not directory.is_dir():
                                raise ValueError(f"Missing include directory {value}")
                            directories.append(directory)
                        except (OSError, RuntimeError, ValueError) as exc:
                            _gap(gaps, relative, str(exc), "Supply a project-local include directory.")
                elif word.startswith(("+", "-")):
                    _gap(gaps, relative, f"Unapplied filelist option {word}",
                         "Review the selected configuration with the elaboration settings.")
                else:
                    enqueue(word, bases, relative)

        for filename, source in sources.items():
            if filename in includes_scanned:
                continue
            includes_scanned.add(filename)
            for match in DIRECTIVE.finditer(source):
                if match[1] != "include":
                    continue
                location = f"{filename}:{source.count(chr(10), 0, match.start()) + 1}"
                include = INCLUDE.match(match[0])
                if include:
                    enqueue(include[1], ((root / filename).parent, *directories, root), location, "rtl")
                    _gap(gaps, location, f"Include {include[1]} is indexed in its own source file.",
                         "Verify the include contents in their preprocessed scope.")
                else:
                    _gap(gaps, location, "Unexpanded include expression.",
                         "Provide the selected preprocessed source.")
    return sources


def _tokens(source):
    line = 1
    previous = 0
    for match in TOKEN.finditer(source):
        line += source.count("\n", previous, match.start())
        yield Token(match[0], match.start(), match.end(), line)
        line += match[0].count("\n")
        previous = match.end()


def _groups(tokens):
    pairs = {}
    stack = []
    for index, token in enumerate(tokens):
        if token.text in OPEN:
            stack.append((token.text, index))
        elif stack and token.text == OPEN[stack[-1][0]]:
            _, start = stack.pop()
            pairs[start] = index
    return pairs


def _slice(source, tokens, start, end):
    if end <= start:
        return ""
    return source[tokens[start].start:tokens[end - 1].end].strip()


def _statement_end(tokens, pairs, start, limit):
    while start < limit and tokens[start].text != ";":
        start = pairs.get(start, start) + 1
    return start


SCOPES = {
    "generate": {"endgenerate"}, "begin": {"end"}, "fork": {"join", "join_any", "join_none"},
    "case": {"endcase"}, "casex": {"endcase"}, "casez": {"endcase"}, "randcase": {"endcase"},
    "task": {"endtask"}, "function": {"endfunction"}, "class": {"endclass"},
    "property": {"endproperty"}, "sequence": {"endsequence"},
}
NON_MODULES = set("""
    and assign assume assert always always_comb always_ff always_latch bind buf bufif0 bufif1
    cover deassign disable else expect final for force foreach if initial inout input localparam
    logic nand nor not notif0 notif1 or output parameter pmos nmos pullup pulldown reg release
    repeat return rnmos rpmos rtran rtranif0 rtranif1 tran tranif0 tranif1 typedef unique unique0
    priority wait while wire xnor xor
""".split())


def _instance_statement(source, filename, tokens, pairs, position, end):
    module = tokens[position].text
    if module in NON_MODULES or not IDENTIFIER.fullmatch(module):
        return [], position + 1
    index = position + 1
    parameters = ""
    if index + 1 < end and tokens[index].text == "#" and tokens[index + 1].text == "(":
        close = pairs.get(index + 1)
        if close is None:
            return [], position + 1
        parameters = _slice(source, tokens, index + 2, close)
        index = close + 1
    entries = []
    while index + 1 < end and IDENTIFIER.fullmatch(tokens[index].text):
        cursor = index + 1
        while cursor in pairs and tokens[cursor].text == "[":
            cursor = pairs[cursor] + 1
        if cursor not in pairs or tokens[cursor].text != "(":
            break
        close = pairs[cursor]
        if close + 1 >= end or tokens[close + 1].text not in {",", ";"}:
            break
        entries.append({
            "module": module, "name": tokens[index].text,
            "source": f"{filename}:{tokens[index].line}",
            "ports": _slice(source, tokens, cursor + 1, close),
            "array": _slice(source, tokens, index + 1, cursor), "parameters": parameters,
        })
        index = close + 2
        if tokens[close + 1].text == ";":
            return entries, index
    return [], position + 1


def _children(source, filename, tokens, pairs, start, end, gaps):
    children = []
    scopes = []
    position = start
    while position < end:
        value = tokens[position].text
        if scopes and value in scopes[-1]:
            scopes.pop()
        elif value in SCOPES:
            scopes.append(SCOPES[value])
            if value == "generate":
                _gap(gaps, f"{filename}:{tokens[position].line}", "Generate scope requires elaboration.",
                     "Provide the elaborated hierarchy for the selected configuration.")
        elif not scopes and tokens[position - 1].text in {";", "end", "endgenerate", "endcase", "endfunction", "endtask"}:
            if value in {"if", "for", "case", "casez", "casex", "genvar", "bind"}:
                _gap(gaps, f"{filename}:{tokens[position].line}", "Structural construct may affect hierarchy.",
                     "Provide the elaborated hierarchy for the selected configuration.")
            entries, next_position = _instance_statement(source, filename, tokens, pairs, position, end)
            if entries:
                children.extend(entries)
                position = next_position
                continue
        position = pairs.get(position, position) + 1
    return children


def _branches(source, filename, tokens, pairs, start, end, name, output):
    controls = {"if", "case", "casez", "casex", "for", "while", "repeat", "foreach"}
    for index in range(start, end):
        token = tokens[index]
        if token.text in controls and index + 1 in pairs and tokens[index + 1].text == "(":
            condition = _slice(source, tokens, index, pairs[index + 1] + 1)
        elif token.text in {"else", "default", "randcase"}:
            condition = token.text
        else:
            continue
        location = f"{filename}:{token.line}"
        output.append({
            "id": f"{location}:{token.start}", "source": location,
            "condition": condition, "status": "open", "module": name,
        })


def _modules(sources, result):
    modules = {}
    gaps = result["gaps"]
    for filename, source in sources.items():
        configured = False
        for directive in DIRECTIVE.finditer(source):
            name = directive[1]
            if name in {"include", "timescale", "default_nettype", "resetall", "celldefine", "endcelldefine"}:
                continue
            configured = configured or name in {"ifdef", "ifndef", "elsif", "else", "endif"}
            _gap(gaps, f"{filename}:{source.count(chr(10), 0, directive.start()) + 1}",
                 f"Preprocessor directive {name} is unresolved.",
                 "Provide the selected preprocessed source.")
        source = DIRECTIVE.sub(lambda directive: _blank(directive[0]), source)
        tokens = list(_tokens(source))
        if any(token.text == chr(96) for token in tokens):
            _gap(gaps, filename, "Source contains unexpanded macro references.",
                 "Provide the selected preprocessed source.")
        pairs = _groups(tokens)
        boundaries = [
            index for index, token in enumerate(tokens)
            if token.text in {"module", "macromodule", "endmodule"}
        ]
        for start, end in zip(boundaries, boundaries[1:] + [len(tokens)]):
            if tokens[start].text == "endmodule":
                continue
            location = f"{filename}:{tokens[start].line}"
            name_at = start + 1
            if name_at < end and tokens[name_at].text in {"static", "automatic"}:
                name_at += 1
            if (end == len(tokens) or tokens[end].text != "endmodule" or name_at >= end
                    or not IDENTIFIER.fullmatch(tokens[name_at].text)):
                _gap(gaps, location, "Incomplete or unsupported module declaration.",
                     "Check module boundaries in the selected RTL.")
                continue
            name = tokens[name_at].text
            if name in modules:
                _gap(gaps, name, f"Multiple module definitions, including {location}",
                     "Select one definition in the source manifest.")
                modules[name]["ambiguous"] = True
                continue
            header_end = _statement_end(tokens, pairs, name_at + 1, end)
            if header_end >= end:
                _gap(gaps, location, "Missing module header terminator.",
                     "Provide the complete selected module declaration.")
                continue
            ports_at = name_at + 1
            parameters = []
            if tokens[ports_at].text == "#" and ports_at + 1 in pairs:
                close = pairs[ports_at + 1]
                parameters.append(_slice(source, tokens, ports_at + 2, close))
                ports_at = close + 1
            ports = ""
            if ports_at in pairs and tokens[ports_at].text == "(":
                ports = _slice(source, tokens, ports_at + 1, pairs[ports_at])
            for index in range(header_end + 1, end):
                if tokens[index].text in {"parameter", "localparam"}:
                    stop = _statement_end(tokens, pairs, index, end)
                    parameters.append(_slice(source, tokens, index, stop))
            modules[name] = {
                "source": location, "ports": ports, "parameters": parameters,
                "children": [] if configured else _children(source, filename, tokens, pairs, header_end + 1, end, gaps),
                "ambiguous": configured,
            }
            _branches(source, filename, tokens, pairs, header_end + 1, end, name, result["branches"])
    result["modules"] = {
        name: {key: value for key, value in definition.items() if key not in {"children", "ambiguous"}}
        for name, definition in modules.items()
    }
    return modules


def _hierarchy(top, modules, result):
    gaps = result["gaps"]
    instances = result["instances"]
    if top not in modules or modules[top]["ambiguous"]:
        _gap(gaps, top, "Top module is missing or ambiguous.",
             "Provide one top definition from the selected configuration.")
        return
    instances.append({
        "path": top, "module": top, "source": modules[top]["source"],
        "ports": modules[top]["ports"], "parameters": "",
    })
    pending = [(top, top, (top,))]
    paths = {top}
    while pending:
        parent, name, lineage = pending.pop()
        for child in modules[name]["children"]:
            path = f"{parent}.{child['name']}"
            module = child["module"]
            if child["array"] or path in paths or module not in modules or modules[module]["ambiguous"]:
                _gap(gaps, path, f"Unresolved instance of {module} at {child['source']}",
                     "Supply the instance definition or selected elaborated hierarchy.")
                continue
            if module in lineage:
                _gap(gaps, path, f"Recursive module reference at {child['source']}",
                     "Check generate conditions and report the elaborated hierarchy.")
                continue
            paths.add(path)
            instances.append({
                "path": path, "module": module, "source": child["source"],
                "ports": child["ports"], "parameters": child["parameters"],
            })
            result["links"].append({"from": parent, "to": path, "label": child["ports"] or child["name"]})
            pending.append((path, module, (*lineage, module)))


def _pyslang(sources, result):
    try:
        import pyslang

        syntax_tree = getattr(pyslang, "syntax", pyslang).SyntaxTree
    except (ImportError, AttributeError, OSError):
        _gap(result["gaps"], "pyslang", "Optional Python parser is unavailable.",
             "Make pyslang available offline or use the static index.")
        return
    diagnostics, trees = {}, []
    for source_path, source in sources.items():
        # Only parse in memory. A source with directives could open external files.
        if chr(96) in source:
            continue
        try:
            tree = syntax_tree.fromText(source)
            trees.append(tree)
            diagnostics[source_path] = [str(item.code) for item in tree.diagnostics]
        except Exception as exc:
            _gap(result["gaps"], source_path, f"Optional syntax parsing failed ({type(exc).__name__}).",
                 "Check parser compatibility or use the static index.")
    if diagnostics:
        result["mode"] = "static + pyslang syntax"
        result["syntax_diagnostics"] = diagnostics
    else:
        _gap(result["gaps"], "pyslang", "No source available for isolated in-memory syntax parsing.",
             "Provide preprocessed UTF-8 SystemVerilog source.")
        return
    if len(trees) != len(sources):
        _gap(result["gaps"], "pyslang", "部分输入含未展开的预处理指令，未进行层次展开。", "提供配置匹配的预处理结果。")
        return
    try:
        options = pyslang.ast.CompilationOptions()
        options.topModules = {result["top"]}
        options.paramOverrides = result["overrides"]
        compilation = pyslang.ast.Compilation(pyslang.Bag([options]))
        for tree in trees:
            compilation.addSyntaxTree(tree)
        tops = compilation.getRoot().topInstances
        diagnostics = list(compilation.getAllDiagnostics())
        result["elaboration_diagnostics"] = [str(item.code) for item in diagnostics]
        if len(tops) != 1 or any(item.isError() for item in diagnostics):
            _gap(result["gaps"], "pyslang", "静态展开失败，保留文本索引。", "核查 elaboration_diagnostics 和 Top 参数。")
            return
        previous = {i["path"]:i for i in result["instances"]}
        instances, links = [], []
        active = set()

        def visit(symbol):
            if not isinstance(symbol, pyslang.ast.InstanceSymbol) or symbol.body.isUninstantiated:
                return
            path = symbol.hierarchicalPath
            module = symbol.definition.name
            widths = {p.name:p.type.bitWidth for p in symbol.body.portList}
            params = {p.name:str(p.value) for p in symbol.body.parameters if hasattr(p,"value")}
            old = previous.get(path, {})
            location = old.get("source") or result["modules"][module]["source"]
            ports = ", ".join(f"{name} [{width} bit]" for name,width in widths.items())
            instances.append(dict(path=path, module=module, source=location, ports=ports,
                                  parameters=params, widths=widths))
            parent = path.rpartition(".")[0]
            while parent and parent not in active:
                parent = parent.rpartition(".")[0]
            if parent:
                links.append({"from":parent, "to":path, "label":old.get("ports") or module})
            active.add(path)

        tops[0].visit(visit)
        if instances:
            result.update(mode="pyslang elaborated", instances=instances, links=links)
    except Exception as exc:
        _gap(result["gaps"], "pyslang", f"静态层次不可用 ({type(exc).__name__})。", "核查解析器版本和编译选项。")


def build(root: Path, paths: list[str], top: str, config: str, enhanced: bool = False, overrides=()) -> dict:
    """Index source files and optionally elaborate in memory without running a DUT."""
    try:
        root = Path(root).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError("Project root must be a readable directory.") from exc
    if not root.is_dir() or not paths or not config.strip():
        raise ValueError("A project root, input paths, top module, and configuration are required.")
    result = {
        "top": top, "config": config, "overrides":list(overrides), "mode": "static", "files": {}, "instances": [],
        "links": [], "branches": [], "gaps": [], "documents": [],
        "limitations": [
            "Hierarchy represents identifiable source declarations. Configuration, macros, "
            "generate scopes and parameter values require elaboration.",
            "Connections and branch conditions are source excerpts. Coverage and connectivity "
            "require independent verification.",
        ],
    }
    sources = _inventory(root, paths, result)
    modules = _modules(sources, result)
    if not top.strip():
        roots = set(modules) - {i["module"] for m in modules.values() for i in m["children"]}
        if len(roots) != 1:
            raise ValueError("Specify --top. Candidates: " + ", ".join(sorted(roots)))
        result["top"] = top = roots.pop()
    _hierarchy(top, modules, result)
    if enhanced:
        _pyslang(sources, result)
    return result
