"""Recover the plain endpoint paths the site hides behind its string table.

The bundle keeps its API paths in a rotated string table and decodes them
through two helpers.  This script lifts the two tables and the two decoders
out of the downloaded chunks, runs them in Node, and prints the paths.

Usage::

    python scripts\\bs_endpoints.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "bsjs"


def grab(text: str, start_pat: str, end_pat: str) -> str:
    m = re.search(start_pat, text)
    if not m:
        raise SystemExit(f"pattern not found: {start_pat}")
    start = m.start()
    e = re.search(end_pat, text[start:])
    if not e:
        raise SystemExit(f"end pattern not found for {start_pat}")
    return text[start : start + e.end()]


def main() -> int:
    main_chunk = (ROOT / "MtXC3los.js").read_text(encoding="utf-8", errors="replace")
    route_chunk = (ROOT / "BnVl8l6v.js").read_text(encoding="utf-8", errors="replace")

    # The string table and the decoder in the main chunk.
    table_or = grab(main_chunk, r"function OR\(\)\{", r"\nreturn OR=function\(\)\{return \w+\},OR\(\)\}")
    decoder = grab(main_chunk, r"function Dn\(", r"\nfunction Dn\(e,t\)")
    # The shift IIFE that rotates the table to its working position.
    shift = grab(main_chunk, r"\(function\(\w+,\w+\)\{const \w+=\w+;const \w+=\w+\(\);", r"\}\)\(OR,")
    shift = shift + re.search(r"\}\)\(OR,\d+\);", main_chunk).group(0)

    # The route chunk's own table and decoder.
    table_un = grab(route_chunk, r"function Un\(\)\{", r"\nreturn Un=function\(\)\{return \w+\},Un\(\)\}")
    decoder_jt = grab(route_chunk, r"function Jt\(e,t\)\{", r"\nfunction Jt\(e,t\)")
    shift_un = re.search(
        r"\(function\(\w+,\w+\)\{const \w+=\w+;const \w+=\w+\(\);.*?\}\)\(Un,\d+\);",
        route_chunk,
        re.S,
    ).group(0)

    # The route map itself, plus the two helpers that decode its keys.
    oe_src = re.search(r"const ee=.*?const oe=\{.*?\};", route_chunk, re.S).group(0)
    helpers = re.search(r"const \w+=\w+,\w+=\w+;\(function.*?\}\)\(Un,\d+\);", route_chunk, re.S)
    prefix = helpers.group(0) if helpers else ""

    program = f"""
{table_or}
{decoder}
{shift}
{table_un}
{decoder_jt}
{shift_un}
{prefix}
{oe_src}
console.log(JSON.stringify(oe, null, 2));
"""
    script = ROOT.parent / "_endpoints.js"
    script.write_text(program, encoding="utf-8")
    result = subprocess.run(
        ["node", str(script)], capture_output=True, text=True, encoding="utf-8"
    )
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
