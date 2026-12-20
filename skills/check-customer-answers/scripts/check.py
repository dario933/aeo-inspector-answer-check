"""Compare client-approved answers with local page copy using only the standard library."""
import argparse
import json
import re
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

MAX_BYTES = 1024 * 1024
MAX_BLOCKS = 20000
MAX_HITS = 1000
PREVIEW = 200
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6", "dt", "summary", "th"}
BLOCKS = HEADINGS | set(
    "address article aside blockquote body caption dd details div dl fieldset "
    "figcaption figure footer form header hr li main nav ol p pre section table td tr ul".split()
)
SKIP = {"head", "script", "style", "template", "noscript", "svg", "iframe", "title"}
VOID = set("area base br col embed hr img input link meta param source track wbr".split())


def clean(text):
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", text):
        raise ValueError("Unexpected control character or broken Unicode in input.")
    return " ".join(text.split())


@dataclass(frozen=True)
class Block:
    line: int
    text: str
    heading: bool = False
    wrapped: bool = False


class Page(HTMLParser):
    """Group adjacent inline text and keep source line numbers without running a browser."""

    def __init__(self):
        super().__init__()
        self.blocks = []
        self.fragments = []
        self.line = None
        self.heading = False
        self.wrapped = False
        self.skip = None
        self.depth = 0

    def flush(self, *, line_break=False):
        text = clean("".join(self.fragments))
        if text:
            self.blocks.append(Block(self.line, text, self.heading, self.wrapped))
        self.wrapped = line_break and bool(text or self.wrapped)
        self.fragments.clear()
        self.line = None

    def handle_starttag(self, tag, attrs):
        if self.skip:
            if self.skip == tag:
                self.depth += 1
            return
        if tag == "br":
            self.flush(line_break=True)
            return
        if tag in BLOCKS:
            self.flush()
        if tag in VOID:
            return
        attrs = dict(attrs)
        if tag in SKIP or "hidden" in attrs or (attrs.get("aria-hidden") or "").lower() == "true":
            self.skip, self.depth = tag, 1
        elif tag in HEADINGS:
            self.heading = True

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip:
                self.depth -= 1
                if not self.depth:
                    self.skip = None
            return
        if tag in BLOCKS:
            self.flush()
        if tag in HEADINGS:
            self.heading = False

    def handle_data(self, data):
        if self.skip:
            return
        if self.line is None and data.strip():
            self.line = self.getpos()[0] + data[:len(data) - len(data.lstrip())].count("\n")
        self.fragments.append(data)


def page_blocks(text, html):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if html:
        parser = Page()
        parser.feed(text)
        parser.close()
        if parser.skip:
            raise ValueError("Unclosed hidden or non-content element. Check the source HTML.")
        parser.flush()
        blocks = parser.blocks
    else:
        blocks = [Block(i, clean(line)) for i, line in enumerate(text.splitlines(), 1) if line.strip()]
    if not blocks or len(blocks) > MAX_BLOCKS:
        raise ValueError(f"Supply a page with 1 to {MAX_BLOCKS} text blocks.")
    return blocks


def approved_records(text):
    rows = json.loads(text)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError("Approved input must be a JSON list of 1 to 100 records.")
    ids, labels = set(), set()
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != {"id", "label", "answer"}:
            raise ValueError(f"Record {number} must contain only id, label and answer.")
        for key, limit in (("id", 64), ("label", 180), ("answer", 500)):
            value = row[key]
            if not isinstance(value, str) or not 1 <= len(clean(value)) <= limit:
                raise ValueError(f"Record {number} needs a {key} of 1 to {limit} characters.")
            row[key] = clean(value)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", row["id"]):
            raise ValueError(f"Record {number} needs a short ID using letters, digits, - or _.")
        label = row["label"].rstrip(":").strip().casefold()
        if not label or label in labels or row["id"].lower() in ids:
            raise ValueError(f"Record {number} needs a unique ID and a unique, nonempty label.")
        ids.add(row["id"].lower())
        labels.add(label)
    return rows


def join_wrapped_lines(blocks, patterns):
    """A line break is space within an answer unless another known label starts."""
    first, parts = blocks[0], [blocks[0].text]
    for block in blocks[1:]:
        if block.wrapped and not any(pattern.match(block.text) for pattern, _ in patterns):
            parts.append(block.text)
        else:
            yield Block(first.line, " ".join(parts), first.heading)
            first, parts = block, [block.text]
    yield Block(first.line, " ".join(parts), first.heading)


def collect_matches(rows, blocks):
    keys = {row["label"].rstrip(":").strip(): row["id"] for row in rows}
    ordered = sorted(keys, key=len, reverse=True)
    patterns = [(re.compile(re.escape(key) + r"(?=$|[ :])", re.I), keys[key]) for key in ordered]
    blocks = list(join_wrapped_lines(blocks, patterns))
    locations = {}
    for index, block in enumerate(blocks):
        for pattern, record_id in patterns:
            match = pattern.match(block.text)
            if not match:
                continue
            tail = block.text[match.end():]
            locations[index] = (record_id, tail.lstrip().removeprefix(":").strip())
            if len(locations) > MAX_HITS:
                raise ValueError(f"More than {MAX_HITS} occurrences. Check a shorter excerpt.")
            break

    hits = {row["id"]: [] for row in rows}
    for index, (record_id, answer) in locations.items():
        label_line = blocks[index].line
        answer_line = label_line if answer else None
        next_index = index + 1
        if not answer and next_index < len(blocks) and next_index not in locations:
            following = blocks[next_index]
            if not following.heading:
                answer_line, answer = following.line, following.text
        hits[record_id].append((label_line, answer_line, answer))
    return hits


def check(approved, page, html=True):
    rows = approved_records(approved)
    blocks = page_blocks(page, html)
    hits = collect_matches(rows, blocks)
    results = []
    for row in rows:
        observations = hits[row["id"]]
        distinct = {answer.casefold() for _, _, answer in observations}
        if len(distinct) > 1:
            status = "conflict"
        elif not distinct or distinct == {""}:
            status = "missing"
        elif row["answer"].casefold() in distinct:
            status = "matched"
        else:
            status = "changed"
        evidence = [
            {"label_line": label, "answer_line": line,
             "excerpt": answer[:PREVIEW], "truncated": len(answer) > PREVIEW}
            for label, line, answer in observations
        ]
        results.append({**row, "status": status, "evidence": evidence})
    review_count = sum(row["status"] != "matched" for row in results)
    return {"checked": len(results), "needs_review": review_count, "results": results}


def read_input(path, allowed):
    if path.suffix.lower() not in allowed:
        raise ValueError("Expected a file ending in " + " or ".join(sorted(allowed)) + ".")
    if str(path).startswith(("//", "\\\\")) or ":" in str(path)[len(path.drive):]:
        raise ValueError("Only select ordinary local files.")
    if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_file():
        raise ValueError("Select regular files without symbolic links.")
    with path.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Maximum size is 1 MiB per file.")
    text = data.decode("utf-8-sig")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", text):
        raise ValueError("Unexpected control character. Supply a clean UTF-8 text file.")
    return text


def render(report):
    lines = [f"{report['needs_review']} of {report['checked']} answers need review."]
    for row in report["results"]:
        lines.append(f"\n[{row['status'].upper()}] {row['id']}  {row['label']}")
        lines.append(f"  Approved  {row['answer']}")
        if not row["evidence"]:
            lines.append("  Label not found. Check for a renamed heading or an omitted answer.")
        for hit in row["evidence"]:
            if hit["answer_line"] is None:
                lines.append(f"  Label on line {hit['label_line']} has no answer.")
            else:
                suffix = " [excerpt]" if hit["truncated"] else ""
                lines.append(f"  Line {hit['answer_line']}  {hit['excerpt']}{suffix}")
    return "\n".join(lines)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("approved", nargs="?", type=Path, help="Approved JSON records")
    cli.add_argument("page", nargs="?", type=Path, help="One local .html, .htm or .txt page")
    cli.add_argument("--demo", action="store_true", help="Read the two fictional sample files")
    cli.add_argument("--json", action="store_true", help="Print the structured comparison")
    cli.add_argument("--strict", action="store_true", help="Exit 1 if a review is needed")
    args = cli.parse_args()
    if args.demo:
        if args.approved or args.page:
            cli.error("Choose the demo or two input files.")
        examples = Path(__file__).resolve().parent.parent / "examples"
        args.approved, args.page = examples / "approved.json", examples / "redesign.html"
    if not args.approved or not args.page:
        cli.error("Supply both local input files or use --demo.")
    try:
        approved = read_input(args.approved, {".json"})
        page = read_input(args.page, {".html", ".htm", ".txt"})
        report = check(approved, page, html=args.page.suffix.lower() != ".txt")
    except (OSError, UnicodeError, RecursionError):
        cli.error("Could not read the inputs. Check access, UTF-8 encoding and file structure.")
    except ValueError as error:
        cli.error(str(error))
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 1 if args.strict and report["needs_review"] else 0


if __name__ == "__main__":
    sys.exit(main())
