"""Check the translation files: python tools/check_locales.py

Fails (exit code 1) when:

* a key is in one of locales/en.json, fr.json, ar-TN.json but not in another;
* a plural key lacks a form its language needs (CLDR categories:
  en one/other, fr one/many/other, ar zero/one/two/few/many/other);
* the {{parameters}} of a key differ between languages (a plural form may
  leave out {{count}}, e.g. Arabic "one" and "two" often spell the number);
* a text is empty or holds a control character;
* a French text lacks the narrow no-break space (U+202F) before ! ? : ;
* the code uses a key that en.json does not have: _('…') in templates,
  t('…') / {key: '…'} in scripts, error codes the server sends.

Keys built at run time ('mode.label.' ~ g.mode, 'errors.' + code …) cannot be
seen here; the server sends only codes listed in the source, which are checked.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCALES = ("en", "fr", "ar-TN")
PLURAL_FORMS = {
    "en": ("one", "other"),
    "fr": ("one", "many", "other"),
    "ar-TN": ("zero", "one", "two", "few", "many", "other"),
}
SUFFIXES = ("zero", "one", "two", "few", "many", "other")
PARAM = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
# French: ! ? : ; take a narrow no-break space (U+202F) before them ("://" aside).
FR_MISSING_SPACE = re.compile(r"(?<! )(?:[!?;]|:(?!//))")

# Keys used by the code.
USES = [
    (("ui/templates",), "*.html", re.compile(r"""_\(\s*['"]([a-z0-9_.]+)['"]""")),
    (("ui/templates", "ui/static/js"), "*.*", re.compile(r"""\bt\(\s*['"]([a-z0-9_.]+)['"]""")),
    (("ui/templates", "ui/static/js"), "*.*", re.compile(r"""\bkey\s*:\s*['"]([a-z0-9_.]+)['"]""")),
    (("ui",), "*.py", re.compile(r"""["']key["']\s*:\s*["']([a-z0-9_]+\.[a-z0-9_.]+)["']""")),
]
# Error codes: each must have errors.<code>.
CODES = [
    (("ui/templates", "ui/static/js"), "*.*", re.compile(r"""ChkI18n\.err\(\s*(?:[^'")]*\|\|\s*)?['"]([a-z0-9_]+)['"]""")),
    (("ui", "models", "services"), "*.py", re.compile(r"""["'](?:error|code)["']\s*:\s*["']([a-z0-9_]+)["']""")),
    (("ui",), "*.py", re.compile(r"""\bflash\(\s*["']([a-z0-9_]+)["']""")),
]
IGNORE_DIRS = ("vendor",)


def flatten(tree: dict, prefix: str = "") -> dict:
    out: dict[str, str] = {}
    for k, v in tree.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out.update(flatten(v, path))
        else:
            out[path] = v
    return out


def split_plural(key: str) -> tuple[str, str | None]:
    base, _, suffix = key.rpartition("_")
    if base and suffix in SUFFIXES:
        return base, suffix
    return key, None


def load(lang: str) -> dict:
    path = ROOT / "locales" / f"{lang}.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        return flatten(json.load(fh))


def group(flat: dict) -> dict:
    """base key -> {form or None: text}"""
    groups: dict[str, dict] = {}
    for key, text in flat.items():
        base, form = split_plural(key)
        groups.setdefault(base, {})[form] = text
    return groups


# The admin area is English only (its texts are not in locales/*.json).
ADMIN_ONLY = ("ui/admin.py", "ui/templates/admin/", "ui/static/js/admin.js")


def files(dirs, pattern):
    for d in dirs:
        for p in (ROOT / d).rglob(pattern):
            rel = p.relative_to(ROOT).as_posix()
            if rel.startswith(ADMIN_ONLY):
                continue
            if p.is_file() and not any(part in IGNORE_DIRS for part in p.parts):
                yield p


def used(specs) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for dirs, pattern, rx in specs:
        for p in files(dirs, pattern):
            if p.suffix not in (".html", ".js", ".py"):
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            for m in rx.finditer(text):
                if m.group(1).endswith("."):     # a prefix: 'mode.label.' ~ mode
                    continue
                found.setdefault(m.group(1), set()).add(str(p.relative_to(ROOT)))
    return found


def check() -> list[str]:
    errors: list[str] = []
    data = {lang: load(lang) for lang in LOCALES}
    for lang in LOCALES:
        if not data[lang]:
            errors.append(f"locales/{lang}.json is missing or empty")
    groups = {lang: group(data[lang]) for lang in LOCALES}
    all_bases = set().union(*(g.keys() for g in groups.values()))

    for base in sorted(all_bases):
        plural = any(set(groups[l].get(base, {})) - {None} for l in LOCALES)
        params = {}
        for lang in LOCALES:
            forms = groups[lang].get(base)
            if forms is None:
                errors.append(f"{lang}: missing key {base}")
                continue
            if plural:
                need = set(PLURAL_FORMS[lang])
                have = set(forms) - {None}
                if None in forms:
                    errors.append(f"{lang}: {base} is plural elsewhere but a plain key here")
                for miss in sorted(need - have, key=SUFFIXES.index):
                    errors.append(f"{lang}: missing plural form {base}_{miss}")
                for extra in sorted(have - need, key=SUFFIXES.index):
                    errors.append(f"{lang}: {base}_{extra} is not a plural form of {lang}")
                ps = set()
                for text in forms.values():
                    ps |= set(PARAM.findall(text))
                params[lang] = ps - {"count"}
            else:
                if set(forms) != {None}:
                    errors.append(f"{lang}: {base} has plural forms here but not in every language")
                params[lang] = set(PARAM.findall(forms.get(None, "")))
            for form, text in forms.items():
                if not isinstance(text, str) or not text.strip():
                    errors.append(f"{lang}: {base}{'_' + form if form else ''} is empty")
                elif re.search(r"[\x00-\x1f\x7f]", text):
                    errors.append(f"{lang}: {base}{'_' + form if form else ''} has a control character")
                elif lang == "fr" and FR_MISSING_SPACE.search(text):
                    errors.append(f"fr: {base}{'_' + form if form else ''} needs a narrow no-break "
                                  "space (U+202F) before ! ? : ;")
        langs = [l for l in LOCALES if l in params]
        for lang in langs[1:]:
            if params[lang] != params[langs[0]]:
                errors.append(f"{lang}: {base} parameters {sorted(params[lang])} differ from "
                              f"{langs[0]} {sorted(params[langs[0]])}")

    en = groups["en"]
    for key, where in sorted(used(USES).items()):
        if key not in en:
            errors.append(f"code uses missing key {key} ({', '.join(sorted(where))})")
    for code, where in sorted(used(CODES).items()):
        if f"errors.{code}" not in en:
            errors.append(f"code sends error {code} without errors.{code} ({', '.join(sorted(where))})")
    return errors


def main() -> int:
    errors = check()
    for e in errors:
        print(e)
    n = len(group(load("en")))
    if errors:
        print(f"\n{len(errors)} problem(s) in the translations ({n} keys).")
        return 1
    print(f"Translations OK: {n} keys in {', '.join(LOCALES)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
