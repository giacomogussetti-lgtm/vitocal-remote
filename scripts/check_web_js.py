"""
Pre-deploy static audit for Vitocal Remote PWA (web/index.html, web/sw.js, web/js/*.js).
Catches syntax errors, cross-file function arity mismatches (such as calling
classifyDefrostSample(s, prev) instead of (chronoFiltered, idx, blackoutFlags)),
missing HELP_CATALOG keys, forbidden terminology ("caldaia"), and SW/HTML ?v= drift.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
VENDOR_PREFIXES = ("chart.min.js", "chartjs-")


def _strip_js_noncode(src: str) -> str:
    """Replaces strings, templates (outside ${...}), regex literals, and comments with spaces while preserving lines."""
    out: list[str] = []
    n = len(src)

    def scan(pos: int, in_tmpl: bool = False) -> int:
        pairs = {"{": "}", "(": ")", "[": "]"}
        closing = {v: k for k, v in pairs.items()}
        st: list[str] = []
        quote: str | None = None
        esc = False
        prev_sig = ""
        while pos < n:
            ch = src[pos]
            nx = src[pos + 1] if pos + 1 < n else ""
            if quote in ("line", "block"):
                out.append("\n" if ch == "\n" else " ")
                if quote == "line" and ch == "\n":
                    quote = None
                elif quote == "block" and ch == "*" and nx == "/":
                    out.append(" ")
                    quote = None
                    pos += 1
                pos += 1
                continue
            if quote in ('"', "'"):
                out.append("\n" if ch == "\n" else " ")
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == quote:
                    out[-1] = "S"
                    quote = None
                pos += 1
                continue
            if quote == "`":
                if esc:
                    esc = False
                    out.append("\n" if ch == "\n" else " ")
                elif ch == "\\":
                    esc = True
                    out.append(" ")
                elif ch == "`":
                    quote = None
                    prev_sig = "`"
                    out.append("S")
                elif ch == "$" and nx == "{":
                    out.append("  ")
                    pos = scan(pos + 2, True)
                    continue
                else:
                    out.append("\n" if ch == "\n" else " ")
                pos += 1
                continue

            if ch == "/" and nx == "/":
                quote = "line"
                out.append("  ")
                pos += 2
                continue
            if ch == "/" and nx == "*":
                quote = "block"
                out.append("  ")
                pos += 2
                continue
            if ch in ('"', "'", "`"):
                quote = ch
                out.append(" ")
                pos += 1
                continue
            if ch == "/" and prev_sig in ("", "(", "[", "{", ",", ";", "=", ":", "!", "&", "|", "?", "+", "-", "*", "%", "~", "^", "<", ">", "\n"):
                j = pos + 1
                in_cls = False
                found_end = False
                while j < n and src[j] != "\n":
                    if src[j] == "\\":
                        j += 2
                        continue
                    if src[j] == "[":
                        in_cls = True
                    elif src[j] == "]" and in_cls:
                        in_cls = False
                    elif src[j] == "/" and not in_cls:
                        for k in range(pos, j + 1):
                            out.append("\n" if src[k] == "\n" else " ")
                        pos = j + 1
                        prev_sig = "R"
                        found_end = True
                        break
                    j += 1
                if found_end:
                    continue

            out.append(ch)
            if ch in pairs:
                st.append(ch)
                prev_sig = ch
            elif ch in closing:
                if in_tmpl and ch == "}" and not st:
                    return pos + 1
                if st:
                    st.pop()
                prev_sig = ch
            elif not ch.isspace():
                prev_sig = ch
            pos += 1
        return pos

    scan(0)
    return "".join(out)


def _check_balanced_js(path_str: str, src: str) -> list[str]:
    errors: list[str] = []
    n = len(src)
    pairs = {"{": "}", "(": ")", "[": "]"}
    closing = {v: k for k, v in pairs.items()}
    line = 1

    def scan(pos: int, in_template_expr: bool = False) -> int:
        nonlocal line
        st: list[tuple[str, int]] = []
        quote: str | None = None
        esc = False
        prev_sig = ""
        while pos < n:
            ch = src[pos]
            nx = src[pos + 1] if pos + 1 < n else ""
            if ch == "\n":
                line += 1
            if quote in ("line", "block"):
                if quote == "line" and ch == "\n":
                    quote = None
                elif quote == "block" and ch == "*" and nx == "/":
                    quote = None
                    pos += 1
                pos += 1
                continue
            if quote in ('"', "'"):
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == quote:
                    quote = None
                elif ch == "\n":
                    raise SyntaxError(f"{path_str}:{line} unclosed string {quote}")
                pos += 1
                continue
            if quote == "`":
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == "`":
                    quote = None
                    prev_sig = "`"
                elif ch == "$" and nx == "{":
                    pos = scan(pos + 2, True)
                    continue
                pos += 1
                continue
            if ch == "/" and nx == "/":
                quote = "line"
                pos += 2
                continue
            if ch == "/" and nx == "*":
                quote = "block"
                pos += 2
                continue
            if ch in ('"', "'", "`"):
                quote = ch
                pos += 1
                continue
            if ch == "/" and prev_sig in ("", "(", "[", "{", ",", ";", "=", ":", "!", "&", "|", "?", "+", "-", "*", "%", "~", "^", "<", ">", "\n"):
                j = pos + 1
                in_cls = False
                found_end = False
                while j < n and src[j] != "\n":
                    if src[j] == "\\":
                        j += 2
                        continue
                    if src[j] == "[":
                        in_cls = True
                    elif src[j] == "]" and in_cls:
                        in_cls = False
                    elif src[j] == "/" and not in_cls:
                        pos = j + 1
                        prev_sig = "R"
                        found_end = True
                        break
                    j += 1
                if found_end:
                    continue
            if ch in pairs:
                st.append((ch, line))
                prev_sig = ch
            elif ch in closing:
                if in_template_expr and ch == "}" and not st:
                    return pos + 1
                if not st or st[-1][0] != closing[ch]:
                    raise SyntaxError(f"{path_str}:{line} unmatched '{ch}'")
                st.pop()
                prev_sig = ch
            elif not ch.isspace():
                prev_sig = ch
            pos += 1
        if quote in ('"', "'", "`", "block"):
            raise SyntaxError(f"{path_str}: unclosed {quote} at EOF")
        if st:
            raise SyntaxError(f"{path_str}: unclosed delimiter at EOF: {st[-3:]}")
        return pos

    try:
        scan(0)
    except SyntaxError as exc:
        errors.append(str(exc))
    return errors


def _count_call_args(code: str, paren_open_idx: int) -> int:
    """Counts top-level comma-separated arguments inside (...) starting at paren_open_idx."""
    depth = 1
    pos = paren_open_idx + 1
    n = len(code)
    has_token = False
    commas = 0
    while pos < n and depth > 0:
        ch = code[pos]
        if ch in "([{":
            depth += 1
            has_token = True
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                break
            has_token = True
        elif ch == "," and depth == 1:
            commas += 1
        elif not ch.isspace():
            has_token = True
        pos += 1
    return 0 if (not has_token and commas == 0) else commas + 1


def run_web_checks(web_dir: Path | None = None) -> list[str]:
    web_root = web_dir or (BASE_DIR / "web")
    errors: list[str] = []

    index_path = web_root / "index.html"
    sw_path = web_root / "sw.js"
    help_path = web_root / "js" / "help.js"
    if not index_path.exists() or not sw_path.exists():
        return [f"Missing web/index.html or web/sw.js under {web_root}"]

    html_src = index_path.read_text(encoding="utf-8")
    sw_src = sw_path.read_text(encoding="utf-8")
    js_files = sorted(
        p for p in (web_root / "js").glob("*.js")
        if not any(p.name.startswith(pref) for pref in VENDOR_PREFIXES)
    )

    # 1. Syntax / delimiter check on all custom JS + sw.js
    stripped_map: dict[Path, str] = {}
    for jf in js_files + [sw_path]:
        raw = jf.read_text(encoding="utf-8")
        errors.extend(_check_balanced_js(str(jf.relative_to(BASE_DIR if BASE_DIR in jf.parents else web_root.parent)), raw))
        stripped_map[jf] = _strip_js_noncode(raw)

    # 2. Collect top-level global JS function signatures and validate cross-file call arity
    # Strictly checks window.<fn>(...) calls across all files and guarded signatures like classifyDefrostSample.
    top_funcs: dict[str, tuple[int, int, str]] = {}
    fn_decl_re = re.compile(r"(?m)^(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(([^)]*)\)")
    for jf in js_files:
        cleaned = stripped_map[jf]
        for m in fn_decl_re.finditer(cleaned):
            fname = m.group(1)
            params_raw = [p.strip() for p in m.group(2).split(",") if p.strip()]
            req_cnt = sum(1 for p in params_raw if "=" not in p and not p.startswith("..."))
            top_funcs[fname] = (req_cnt, len(params_raw), jf.name)

    for fname in ("classifyDefrostSample",):
        if fname in top_funcs:
            # Verify first argument check protects against non-array calls
            src_chart = (web_root / "js" / top_funcs[fname][2]).read_text(encoding="utf-8")
            if f"function {fname}" in src_chart and "Array.isArray" not in src_chart.split(f"function {fname}", 1)[1][:300]:
                errors.append(f"{top_funcs[fname][2]}: {fname} must guard chronoFiltered with Array.isArray")

    win_call_re = re.compile(r"window\.([A-Za-z_$][A-Za-z0-9_$]*)\s*\(")
    for jf in js_files:
        cleaned = stripped_map[jf]
        for m in win_call_re.finditer(cleaned):
            cname = m.group(1)
            if cname not in top_funcs:
                continue
            req_cnt, _, def_file = top_funcs[cname]
            arg_cnt = _count_call_args(cleaned, m.end() - 1)
            if arg_cnt < req_cnt:
                line_no = cleaned[: m.start()].count("\n") + 1
                errors.append(
                    f"{jf.name}:{line_no} calls window.{cname} with {arg_cnt} args, "
                    f"but {def_file} requires {req_cnt} args"
                )

    # 3. Forbidden terminology check ("caldaia") in web/index.html & custom JS
    caldaia_re = re.compile(r"\bcaldaia\b", re.IGNORECASE)
    for check_p in [index_path] + js_files:
        text = check_p.read_text(encoding="utf-8")
        for idx_line, line_txt in enumerate(text.splitlines(), start=1):
            if caldaia_re.search(line_txt):
                errors.append(f"{check_p.name}:{idx_line} uses forbidden term 'caldaia' (use 'pompa di calore (PdC)' / 'PdC')")

    # 4. HELP_CATALOG completeness for every data-help-key in index.html
    if help_path.exists():
        help_src = help_path.read_text(encoding="utf-8")
        cat_keys = set(re.findall(r"(?m)^\s{2}([a-zA-Z0-9_]+)\s*:\s*\{", help_src))
        used_keys = set(re.findall(r'data-help-key="([^"]+)"', html_src))
        missing_help = sorted(used_keys - cat_keys)
        if missing_help:
            errors.append(f"web/index.html references missing HELP_CATALOG keys: {missing_help}")

    # 5. Cache version consistency between sw.js CACHE_NAME and ?v=XX in index.html & sw.js
    m_sw = re.search(r"CACHE_NAME\s*=\s*['\"]vitocal-remote-v(\d+)['\"]", sw_src)
    if not m_sw:
        errors.append("web/sw.js: missing CACHE_NAME = 'vitocal-remote-vXX'")
    else:
        sw_ver = m_sw.group(1)
        html_vers = set(re.findall(r"\?v=(\d+)", html_src))
        sw_asset_vers = set(re.findall(r"\?v=(\d+)", sw_src))
        if html_vers != {sw_ver}:
            errors.append(f"web/index.html ?v={sorted(html_vers)} does not match sw.js CACHE_NAME v{sw_ver}")
        if sw_asset_vers and sw_asset_vers != {sw_ver}:
            errors.append(f"web/sw.js asset ?v={sorted(sw_asset_vers)} does not match CACHE_NAME v{sw_ver}")

    # 6. Prevent known wrong telemetry field aliases in JS (missing pdc_ prefix on JSONL telemetry records)
    bad_alias_re = re.compile(r"\b(?:s|ps|prevS|sample|prevSample)\.(supply_temp_c|return_temp_c)\b")
    for jf in js_files:
        cleaned = stripped_map[jf]
        for m in bad_alias_re.finditer(cleaned):
            line_no = cleaned[: m.start()].count("\n") + 1
            errors.append(f"{jf.name}:{line_no} accesses non-existent telemetry field '.{m.group(1)}' (use 'pdc_{m.group(1)}')")

    return errors


def main() -> int:
    errs = run_web_checks()
    if errs:
        print("[!] CHECK WEB JS FALLITO:")
        for e in errs:
            print(f"  • {e}")
        return 1
    print("[✓] CHECK WEB JS SUPERATO AL 100% (sintassi, arity, Help keys, terminologia, ?v= sync).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
