# Skillpack Diff · Agent Skill ZIP and installation checks

**Did your agent skill survive installation?** Compare the files linked from `SKILL.md` with the actual contents of a ZIP or installed directory. See how a missing page can leave an otherwise intact file unreachable.

[**Try the browser example ↗**](https://abdallah-mosulhy.github.io/kitfold-html/examples.html#skillpack-diff) · [Downloads](https://github.com/abdallah-mosulhy/skillpack-diff/releases/latest) · No sign-in

[العربية](README_AR.md) · [Download a sample HTML report](https://github.com/abdallah-mosulhy/skillpack-diff/releases/latest/download/sample-report.html) · [Install from the release](https://github.com/abdallah-mosulhy/skillpack-diff/releases/latest)

[![SKILL.md > plan.md → Remove proofs.md → CSV unreachable](walkthrough.gif)](https://abdallah-mosulhy.github.io/kitfold-html/examples.html#skillpack-diff)

```text
Source                                  Installed
SKILL.md                                ✓ same
└─ references/plan.md                   ✓ same
   ├─ references/proofs.md              ✗ missing
   │  └─ assets/review.csv              • present, now unreachable
   └─ assets/notes.txt                  ≠ found as assets/Notes.txt
```

A source linter can confirm that the checklist exists. A directory diff can confirm that the installer copied it. Both checks can pass when the installer omits the **only page that points to the checklist**. Skillpack Diff follows the links on both sides and prints a shortest route to each affected file.

## Try it

Use Python 3.10+ in a virtual environment. The demo runs entirely in memory and creates a report only if you request one.

```sh
python -m pip install https://github.com/abdallah-mosulhy/skillpack-diff/releases/download/v1.0.0/skillpack_diff-1.0.0-py3-none-any.whl
skillpack-diff --demo --html sample.html
```

Open `sample.html` locally. Expect **seven** reachable source files, **four** differences and one pre-existing source warning. The HTML never overwrites an existing file.

## Compare a real skill

```sh
# A directory against a release ZIP
skillpack-diff ./skills/notes ./dist/notes.zip --html report.html

# The same directory against an installed copy
skillpack-diff ./skills/notes ./installed/notes --check

# Select a specific folder inside a larger ZIP
skillpack-diff ./skills/notes bundle.zip --package-prefix project-main/skills/notes --json
```

Either input can be a directory or ZIP. Choose the directory containing the skill's own `SKILL.md`. A ZIP may also have one enclosing folder holding that file. For deeper layouts, use `--source-prefix` or `--package-prefix` with the exact, case-sensitive folder inside the archive, including any wrapper. A source without `SKILL.md` is an input error. A package without it is a finding.

| Result | Interpretation |
| --- | --- |
| Missing | The source path is absent from the package. |
| Case | Only a case-insensitive match exists. The report lists the actual spelling. |
| Unlinked | The path exists but is unreachable from the packaged entry point. JSON also records whether its bytes changed. |
| Changed | The file is still reachable but its bytes differ, including line ending changes. |
| Broken | The package introduces an unresolved destination. Its route comes from the package. |
| Source | A destination was already unresolved in the source. It appears separately, outside the difference count. |

With `--check`, differences exit **1**. A completed comparison otherwise exits **0**. Invalid input or a report creation error exits **2**. Add `--json` for a structured summary and exact paths. A byte difference can be intentional, so use the check when you expect an unchanged copy of the skill.

### Python

```python
from skillpack_diff import compare

report = compare("skills/notes", "dist/notes.zip")
for item in report["files"]:
    if item["status"] == "unlinked":
        print(" → ".join(item["chain"]))
```

## Scope

- Starts at `SKILL.md` and follows CommonMark links, reference links and images in reachable UTF-8 `.md` and `.markdown` documents. Links resolve relative to the referring document. Queries and anchors are removed. Cycles are allowed.
- A single filename with an extension inside inline code also counts if it resolves to a file. It tries the document directory, then the skill root. A filename can be illustrative, so review these matches. Commands, fenced samples, plain prose, frontmatter fields, raw HTML, absolute paths and remote URLs are outside the check.
- Compares reachable **source** paths. Additional valid package files are allowed. Broken destinations are deduplicated by normalized path. Unresolved links outside the root are reported without opening those files.
- Reads files locally. No extraction or execution of skill code. It ignores symlinks, Windows reparse points and `.git`. Use the actual directory when the installation root is a symlink. Reports contain relative paths and omit file bodies. Check names before sharing.
- For ordinary development packages. Limits per input are 12,000 indexed entries, 128 MiB ZIP size, 128 MiB of inspected content, 2 MiB per Markdown file, 25,000 references and depth 64. ZIP entries read by the tool must be stored or deflated. Use local snapshots that are stable during comparison.
- This checks file delivery. It cannot predict whether a particular model will read or use a file, validate the skill's behavior, or judge the safety of its scripts.

## Why this exists

Maintainers have documented [missing sibling directories after installation](https://github.com/vercel-labs/skills/issues/1517) and [links inside nested reference documents](https://github.com/addyosmani/agent-skills/issues/585). These closed reports illustrate the failure modes. Test the artifact you actually ship.

## Develop

```sh
git clone https://github.com/abdallah-mosulhy/skillpack-diff.git
cd skillpack-diff
python -m pip install .
python -m unittest
```

The tests include 60 seeded cyclic graphs compared with an independent shortest-path calculation, ZIP fixtures, multiple routes and report rendering.

[MIT license](LICENSE) · [Agent Skills specification](https://agentskills.io/specification)

## Related tools

- [Skill Eval Rescue](https://github.com/abdallah-mosulhy/skill-eval-rescue) — Catch missed skill requests and regressions hidden by averages.
- [Marketing Skills Literals](https://github.com/abdallah-mosulhy/marketingskills-literals) — Protect dollar amounts in skill instructions during packaging.
