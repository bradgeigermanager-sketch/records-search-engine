#!/usr/bin/env python3
"""Build a safe, source-linked static portal from a Git repository."""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import posixpath
import html
import json
import mimetypes
import os
import re
import subprocess
import sys
from html.parser import HTMLParser
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit, urlunsplit

GENERATOR_VERSION = "1.0.0"
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules",
             ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build", "_site"}
SENSITIVE_NAME = re.compile(r"(^|/)(\.env(\..*)?|id_rsa|id_ed25519|credentials?(\..*)?|secrets?(\..*)?|.*\.pem|.*\.key)$", re.I)
TEXT_SUFFIXES = {
    ".md", ".markdown", ".rst", ".txt", ".py", ".js", ".ts", ".tsx", ".jsx",
    ".html", ".css", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".sh", ".bash", ".ps1", ".sql", ".xml", ".svg", ".csv", ".tsv",
    ".ipynb", ".r", ".jl", ".java", ".go", ".rs", ".c", ".h", ".cpp", ".hpp",
    ".cs", ".php", ".rb", ".swift", ".kt", ".dart", ".dockerfile"
}
CATEGORY_RULES = [
    ("overview", ("readme.md", "index.md", "about.md")),
    ("changelog", ("changelog", "history", "release-notes")),
    ("test", ("test", "tests", "spec", "specs", "__tests__")),
    ("schema", ("schema", "schemas", "openapi", "json-schema")),
    ("workflow", ("workflow", "workflows", "pipeline", "orchestration")),
    ("procedure", ("procedure", "procedures", "runbook", "runbooks", "checklist")),
    ("process", ("process", "processes")),
    ("architecture", ("architecture", "design", "adr", "decisions")),
    ("specification", ("spec", "specs", "requirements", "rfc")),
    ("guide", ("guide", "guides", "tutorial", "tutorials", "how-to")),
    ("reference", ("reference", "references", "api")),
    ("example", ("example", "examples", "sample", "samples", "demo", "demos")),
    ("data", ("data", "dataset", "datasets", "fixtures")),
    ("asset", ("assets", "images", "figures", "media")),
    ("configuration", (".github", "config", "configuration")),
]
ALLOWED_HTML = {
    "a", "abbr", "b", "blockquote", "br", "caption", "code", "del", "details",
    "div", "em", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img",
    "li", "ol", "p", "pre", "s", "span", "strong", "sub", "summary", "sup",
    "table", "tbody", "td", "th", "thead", "tr", "ul"
}
ALLOWED_ATTRS = {
    "*": ["class", "id", "title"],
    "a": ["href", "title", "rel"],
    "img": ["src", "alt", "title", "width", "height"],
    "th": ["align"], "td": ["align"]
}
ALLOWED_PROTOCOLS = {"http", "https", "mailto"}


def run_git(root: Path, *args: str) -> str:
    try:
        return subprocess.check_output(["git", "-C", str(root), *args],
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def load_config(root: Path) -> dict:
    path = root / ".repository-portal.yml"
    if not path.exists():
        return {}
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("PyYAML is required when .repository-portal.yml exists") from exc
    value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(value, dict) or value.get("version", 1) != 1:
        raise ValueError(".repository-portal.yml must be a version 1 mapping")
    return value


def matches_any(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, p) or PurePosixPath(path).match(p) for p in patterns)


def classify(path: str, overrides: dict) -> tuple[str, list[str], str]:
    for pattern, meta in overrides.items():
        if matches_any(path, [pattern]):
            if isinstance(meta, str):
                return meta, [], "explicit_override"
            return meta.get("category", "other"), meta.get("tags", []), "explicit_override"
    lower = path.lower()
    parts = [p.lower() for p in PurePosixPath(lower).parts]
    name = parts[-1] if parts else lower
    for category, markers in CATEGORY_RULES:
        if name in markers or any(part in markers for part in parts[:-1]):
            return category, [], "path_or_filename_heuristic"
    if PurePosixPath(path).suffix.lower() in {".md", ".markdown", ".rst", ".txt"}:
        return "documentation", [], "file_type_heuristic"
    if PurePosixPath(path).suffix.lower() in TEXT_SUFFIXES:
        return "source_or_configuration", [], "file_type_heuristic"
    return "other", [], "unclassified"


def source_url(remote: str, branch: str, commit: str, path: str) -> str:
    base = remote.rstrip("/")
    if base.endswith(".git"):
        base = base[:-4]
    ref = commit or branch or "HEAD"
    return f"{base}/blob/{quote(ref, safe='')}/{quote(path, safe='/')}" if base else ""


def safe_title(path: str) -> str:
    name = PurePosixPath(path).name
    return re.sub(r"[-_]+", " ", Path(name).stem).strip().title() or path


def markdown_html(text: str) -> str:
    try:
        import markdown
        import bleach
    except ImportError as exc:
        raise RuntimeError("Install Markdown and bleach to render repository Markdown") from exc
    rendered = markdown.markdown(
        text, extensions=["tables", "fenced_code", "toc", "sane_lists"],
        output_format="html5"
    )
    return bleach.clean(rendered, tags=ALLOWED_HTML, attributes=ALLOWED_ATTRS,
                        protocols=ALLOWED_PROTOCOLS, strip=True)


def page(title: str, body: str, base: str = ".") -> str:
    safe_title_text = html.escape(title)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="Generated repository content portal">
<title>{safe_title_text} · Repository Portal</title>
<link rel="stylesheet" href="{base}/assets/portal.css"></head>
<body><a class="skip" href="#main">Skip to content</a>
<header><a class="brand" href="{base}/index.html">Repository Portal</a><nav><a href="{base}/index.html">Overview</a><a href="{base}/browse/index.html">Browse all content</a></nav></header>
<main id="main">{body}</main><footer>Generated view · source repository remains authoritative</footer>
<script src="{base}/assets/portal.js" defer></script></body></html>"""



class LocalReferenceRewriter(HTMLParser):
    """Rewrite local Markdown links/images to immutable GitHub source URLs."""

    def __init__(self, root: Path, source_path: str, remote: str, commit: str):
        super().__init__(convert_charrefs=False)
        self.root = root
        self.source_path = source_path
        self.remote = remote.rstrip("/")
        self.commit = commit
        self.parts: list[str] = []

    def _rewrite(self, value: str, attribute: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or value.startswith("#") or not parsed.path:
            return value
        if not self.remote.startswith("https://github.com/") or not self.commit:
            return value
        decoded = unquote(parsed.path)
        if decoded.startswith("/"):
            target = posixpath.normpath(decoded.lstrip("/"))
        else:
            target = posixpath.normpath(posixpath.join(posixpath.dirname(self.source_path), decoded))
        if target in {".", ".."} or target.startswith("../") or target.startswith("/"):
            return value
        candidate = self.root.joinpath(*PurePosixPath(target).parts)
        if not candidate.is_file():
            return value
        encoded = quote(target, safe="/")
        if attribute == "src":
            raw_base = self.remote.replace("https://github.com/", "https://raw.githubusercontent.com/", 1)
            rewritten = f"{raw_base}/{quote(self.commit, safe='')}/{encoded}"
        else:
            rewritten = f"{self.remote}/blob/{quote(self.commit, safe='')}/{encoded}"
        return urlunsplit((urlsplit(rewritten).scheme, urlsplit(rewritten).netloc,
                           urlsplit(rewritten).path, parsed.query, parsed.fragment))

    def handle_starttag(self, tag, attrs):
        rendered = []
        for name, value in attrs:
            if value is not None and name in {"href", "src"}:
                value = self._rewrite(value, name)
            rendered.append((name, value))
        self.parts.append("<" + tag + "".join(
            f' {name}="{html.escape(value, quote=True)}"' if value is not None else f" {name}"
            for name, value in rendered
        ) + ">")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.parts and self.parts[-1].endswith(">"):
            self.parts[-1] = self.parts[-1][:-1] + " />"

    def handle_endtag(self, tag):
        self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        self.parts.append(data)

    def handle_entityref(self, name):
        self.parts.append(f"&{name};")

    def handle_charref(self, name):
        self.parts.append(f"&#{name};")

    def handle_comment(self, data):
        self.parts.append(f"<!--{data}-->")

    def result(self) -> str:
        return "".join(self.parts)


def rewrite_local_references(rendered_html: str, root: Path, source_path: str,
                              remote: str, commit: str) -> str:
    """Pin repository-relative anchors and images to the source commit.

    External URLs, mail links, fragment-only links, missing targets and paths
    escaping the repository are left unchanged.
    """
    parser = LocalReferenceRewriter(root, source_path, remote, commit)
    parser.feed(rendered_html)
    parser.close()
    return parser.result()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=".")
    parser.add_argument("--output", default="_site")
    parser.add_argument("--max-file-bytes", type=int, default=1_000_000)
    args = parser.parse_args()
    root = Path(args.source).resolve()
    output = Path(args.output).resolve()
    if not root.is_dir() or output == root or root in output.parents:
        raise ValueError("Source must be a directory and output must be outside the source tree")
    config = load_config(root)
    explicit_excludes = config.get("exclude", [])
    overrides = config.get("overrides", {})
    titles = config.get("titles", {})
    if not isinstance(explicit_excludes, list) or not isinstance(overrides, dict) or not isinstance(titles, dict):
        raise ValueError("exclude must be a list; overrides and titles must be mappings")

    commit = run_git(root, "rev-parse", "HEAD")
    branch = run_git(root, "branch", "--show-current")
    remote = run_git(root, "config", "--get", "remote.origin.url")
    repository = config.get("repository", "")
    if not remote and repository:
        remote = f"https://github.com/{repository}"
    if remote.startswith("git@github.com:"):
        remote = "https://github.com/" + remote.split(":", 1)[1]
    if remote.endswith(".git"):
        remote = remote[:-4]
    generated_at = datetime.now(timezone.utc).isoformat()

    if output.exists():
        import shutil
        shutil.rmtree(output)
    (output / "content").mkdir(parents=True)
    (output / "browse").mkdir(parents=True)
    (output / "assets").mkdir(parents=True)

    records, exclusions, warnings = [], [], []
    for current, dirs, files in os.walk(root, followlinks=False):
        current_path = Path(current)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (current_path / d).is_symlink())
        for filename in sorted(files):
            source = current_path / filename
            if source.is_symlink():
                continue
            rel = source.relative_to(root).as_posix()
            if rel == ".repository-portal.yml":
                continue
            if matches_any(rel, explicit_excludes) or SENSITIVE_NAME.search(rel):
                exclusions.append({"path": rel, "reason": "explicit_exclusion" if matches_any(rel, explicit_excludes) else "sensitive_name_pattern"})
                continue
            try:
                size = source.stat().st_size
            except OSError:
                warnings.append({"path": rel, "reason": "stat_failed"})
                continue
            if size > args.max_file_bytes:
                exclusions.append({"path": rel, "reason": "file_exceeds_size_limit", "size_bytes": size})
                continue
            suffix = source.suffix.lower()
            if suffix not in TEXT_SUFFIXES and filename.lower() not in {"dockerfile", "makefile", "license"}:
                exclusions.append({"path": rel, "reason": "binary_or_unsupported"})
                continue
            try:
                raw = source.read_bytes()
                text = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                exclusions.append({"path": rel, "reason": "not_utf8_or_unreadable"})
                continue
            digest = hashlib.sha256(raw).hexdigest()
            category, tags, basis = classify(rel, overrides)
            display_title = titles.get(rel, safe_title(rel))
            if not isinstance(display_title, str) or not display_title.strip():
                raise ValueError(f"Portal title for {rel} must be a non-empty string")
            source_link = source_url(remote, branch, commit, rel)
            target_rel = "content/" + quote(rel, safe="/") + ".html"
            target = output / target_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            is_markdown = suffix in {".md", ".markdown"}
            if is_markdown:
                rendered = markdown_html(text)
                rendered = rewrite_local_references(rendered, root, rel, remote, commit)
                display = f'<article class="document">{rendered}</article>'
            else:
                language = suffix.lstrip(".") or "text"
                display = f'<pre class="source"><code class="language-{html.escape(language)}">{html.escape(text)}</code></pre>'
            source_anchor = f'<p class="source-link"><a href="{html.escape(source_link, quote=True)}">View original source at commit {html.escape(commit[:12] or "unknown")}</a></p>' if source_link else ""
            body = f"""<p class="eyebrow">{html.escape(category.replace("_", " ").title())}</p>
<h1>{html.escape(display_title)}</h1><p class="path">{html.escape(rel)}</p>{source_anchor}{display}
<p class="provenance">SHA-256: <code>{digest}</code> · {size:,} bytes · classification: {html.escape(basis)}</p>"""
            base_depth = len(PurePosixPath(target_rel).parts) - 1
            base_path = "/".join([".."] * base_depth) or "."
            target.write_text(page(display_title, body, base_path), encoding="utf-8")
            records.append({
                "path": rel, "title": display_title, "category": category,
                "tags": tags, "classification_basis": basis, "size_bytes": size,
                "sha256": digest, "rendered_as": "markdown" if is_markdown else "escaped_text",
                "portal_path": target_rel, "source_url": source_link
            })

    records.sort(key=lambda x: (x["category"], x["path"].lower()))
    manifest = {
        "schema_version": "1.0.0", "generator_version": GENERATOR_VERSION,
        "repository": repository or remote, "branch": branch or None,
        "commit": commit or None, "generated_at": generated_at,
        "included_count": len(records), "excluded_count": len(exclusions),
        "warning_count": len(warnings), "files": records,
        "exclusions": exclusions, "warnings": warnings
    }
    (output / "repository-portal-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    title = config.get("title") or root.name
    description = config.get("description") or "A generated, source-linked guide to this repository's contents."
    start_here = config.get("start_here", [])
    sections = config.get("sections", [])
    counts = {}
    for item in records:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    section_html = "".join(f'<li><a href="browse/index.html?category={quote(k)}">{html.escape(k.replace("_", " ").title())}</a><span>{v}</span></li>' for k, v in sorted(counts.items()))
    curated_html = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        patterns = section.get("include", [])
        matches = [r for r in records if matches_any(r["path"], patterns)] if patterns else []
        links = "".join(f'<li><a href="{r["portal_path"]}">{html.escape(r["title"])}</a></li>' for r in matches)
        curated_html.append(f'<section><h2>{html.escape(section.get("title", section.get("id", "Curated section")))}</h2><ul>{links or "<li>No matching files discovered.</li>"}</ul></section>')
    start_html = "".join(f'<li><a href="{next((r["portal_path"] for r in records if r["path"] == p), "browse/index.html")}">{html.escape(p)}</a></li>' for p in start_here)
    overview = f"""<p class="eyebrow">Repository overview</p><h1>{html.escape(title)}</h1>
<p class="lead">{html.escape(description)}</p><p>{html.escape(config.get("welcome", "Explore the repository through its source-linked content catalogue."))}</p>
<div class="stats"><div><strong>{len(records)}</strong><span>included files</span></div><div><strong>{len(exclusions)}</strong><span>excluded / skipped</span></div><div><strong>{html.escape(commit[:12] or "unknown")}</strong><span>source commit</span></div></div>
<div class="actions"><a class="primary" href="browse/index.html">Browse repository content</a><a href="repository-portal-manifest.json">View generated manifest</a></div>
<section><h2>Browse by content type</h2><ul class="category-list">{section_html}</ul></section>
{('<section><h2>Start here</h2><ul>'+start_html+'</ul></section>') if start_html else ""}
{''.join(curated_html)}
<p class="notice">This is a generated reading and discovery layer. The Git repository is authoritative; inclusion does not mean a file has been reviewed or approved.</p>"""
    (output / "index.html").write_text(page(title, overview), encoding="utf-8")

    cards = []
    for item in records:
        cards.append({
            "path": item["path"], "title": item["title"], "category": item["category"],
            "tags": item["tags"], "href": "../" + item["portal_path"],
            "source": item["source_url"], "size": item["size_bytes"]
        })
    (output / "browse/catalogue.json").write_text(json.dumps(cards, indent=2) + "\n", encoding="utf-8")
    browse_body = """<p class="eyebrow">Content catalogue</p><h1>Browse repository</h1>
<p>Search titles, paths, categories and tags. Select a category to narrow the catalogue.</p>
<label for="search">Search content</label><input id="search" type="search" placeholder="Search files and topics">
<label for="category">Content type</label><select id="category"><option value="">All categories</option></select>
<p id="result-count" aria-live="polite"></p><div id="results" class="results"><p>Loading catalogue…</p></div>
<noscript><p>JavaScript is required for interactive search. Browse the <a href="../repository-portal-manifest.json">complete manifest</a> or repository source.</p></noscript>"""
    (output / "browse/index.html").write_text(page("Browse repository", browse_body, ".."), encoding="utf-8")
    css = """*{box-sizing:border-box}body{margin:0;background:#f6f7f9;color:#18212b;font:16px/1.6 system-ui,-apple-system,Segoe UI,sans-serif}header{display:flex;justify-content:space-between;gap:1rem;align-items:center;padding:1rem max(1rem,calc((100% - 1100px)/2));background:#172536;color:white}header a{color:white;text-decoration:none;margin-right:1rem}.brand{font-weight:700}main{max-width:1100px;margin:2rem auto;padding:0 1.25rem;min-height:70vh}.skip{position:absolute;left:-9999px}.skip:focus{left:1rem;top:1rem;background:white;padding:.5rem;z-index:2}.eyebrow{color:#526b85;text-transform:uppercase;letter-spacing:.08em;font-size:.8rem;font-weight:700}h1{font-size:clamp(2rem,5vw,3.4rem);line-height:1.1;margin:.3rem 0 1rem}.lead{font-size:1.25rem;max-width:70ch}.stats{display:flex;flex-wrap:wrap;gap:1rem;margin:2rem 0}.stats div,.results article{background:white;border:1px solid #dce2e8;border-radius:12px;padding:1rem}.stats strong,.stats span{display:block}.stats strong{font-size:1.5rem}.actions{display:flex;gap:1rem;flex-wrap:wrap;margin:1.5rem 0}.actions a,.primary{padding:.7rem 1rem;border:1px solid #9aa9b8;border-radius:8px;color:#153b63;text-decoration:none}.primary{background:#173f68;color:white}.category-list{columns:2;max-width:700px}.category-list li{display:flex;justify-content:space-between;break-inside:avoid;padding:.25rem}.category-list a,a{color:#155b91}.notice{padding:1rem;background:#eaf0f5;border-left:4px solid #557b9d}label{display:block;font-weight:650;margin-top:1rem}input,select{width:100%;max-width:650px;padding:.75rem;border:1px solid #8797a6;border-radius:7px;font:inherit}.results{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:1rem;margin:1rem 0}.results article h2{font-size:1.1rem;margin:0}.meta,.path,.provenance{color:#596979;font-size:.9rem;overflow-wrap:anywhere}.document,.source{background:white;border:1px solid #dce2e8;border-radius:12px;padding:clamp(1rem,3vw,2rem);overflow-wrap:anywhere}.document pre,.source{overflow:auto}.document img{max-width:100%;height:auto}.document table{border-collapse:collapse;display:block;overflow:auto}.document td,.document th{border:1px solid #ccd4dc;padding:.4rem}.source-link{margin:1rem 0}footer{padding:2rem;text-align:center;color:#586879;border-top:1px solid #dce2e8}@media(max-width:650px){header{display:block}.category-list{columns:1}main{margin:1rem auto}}:focus-visible{outline:3px solid #e0a526;outline-offset:3px}"""
    js = """(async()=>{const box=document.getElementById('results');if(!box)return;const search=document.getElementById('search'),category=document.getElementById('category'),count=document.getElementById('result-count');try{const data=await(await fetch('catalogue.json')).json();[...new Set(data.map(x=>x.category))].sort().forEach(c=>{const o=document.createElement('option');o.value=c;o.textContent=c.replaceAll('_',' ');category.append(o)});const params=new URLSearchParams(location.search);category.value=params.get('category')||'';function render(){const q=search.value.toLowerCase(),c=category.value;const rows=data.filter(x=>(!c||x.category===c)&&[x.title,x.path,x.category,...x.tags].join(' ').toLowerCase().includes(q));count.textContent=rows.length+' of '+data.length+' files';box.replaceChildren();for(const x of rows){const a=document.createElement('article'),h=document.createElement('h2'),link=document.createElement('a'),p=document.createElement('p'),m=document.createElement('p');link.href=x.href;link.textContent=x.title;h.append(link);p.textContent=x.path;m.className='meta';m.textContent=x.category+' · '+x.size.toLocaleString()+' bytes';a.append(h,p,m);if(x.source){const s=document.createElement('a');s.href=x.source;s.textContent='Original source';s.rel='noopener';a.append(s)}box.append(a)}if(!rows.length)box.textContent='No matching files.'}search.addEventListener('input',render);category.addEventListener('change',render);render()}catch(e){box.textContent='Catalogue could not be loaded. See the generated manifest.'}})();"""
    (output / "assets/portal.css").write_text(css + "\n", encoding="utf-8")
    (output / "assets/portal.js").write_text(js + "\n", encoding="utf-8")
    print(f"Built portal: {len(records)} included, {len(exclusions)} excluded, {len(warnings)} warnings")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Repository portal build failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
