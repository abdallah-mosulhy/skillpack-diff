import io
import json
import random
import tempfile
import unittest
import warnings
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from skillpack_diff import ROOT, compare, demo, describe, main
from skillpack_report import render


def by_name(result):
    return {item["path"]: item for item in result["files"]}


class ComparisonTests(unittest.TestCase):
    def test_demo(self):
        x = compare(*demo())
        self.assertEqual(x["source_files"], 7)
        self.assertEqual(x["differences"], 4)
        self.assertEqual(
            x["counts"],
            {
                "case": 1,
                "changed": 1,
                "missing": 1,
                "same": 3,
                "broken": 0,
                "unlinked": 1,
            },
        )
        self.assertEqual(len(x["source_warnings"]), 1)
        self.assertEqual(
            by_name(x)["assets/review.csv"]["chain"],
            [ROOT, "references/plan.md", "references/proofs.md", "assets/review.csv"],
        )

    def test_cyclic_graph_shortest_route(self):
        a = {
            ROOT: b"[a](a.md) [z](z.md)",
            "a.md": b"[b](b.md)",
            "b.md": b"[a](a.md) [z](z.md)",
            "z.md": b"[root](SKILL.md) [image](pixel.gif)",
            "pixel.gif": b"001",
        }
        r = compare(a, a)
        self.assertEqual(by_name(r)["pixel.gif"]["chain"], [ROOT, "z.md", "pixel.gif"])
        self.assertEqual(r["counts"]["same"], 5)

    def test_alternate_route_preserves_reachability(self):
        a = {
            ROOT: b"[a](a.md) [b](b.md)",
            "a.md": b"[i](i)",
            "b.md": b"[i](i)",
            "i": b"1",
        }
        b = dict(a)
        del b["a.md"]
        self.assertEqual(by_name(compare(a, b))["i"]["status"], "same")

    def test_reference_images_unicode_and_parent_links(self):
        a = {
            ROOT: b"[see][a]\n\n[a]: doc/how.md?mode=1#go\n",
            "doc/how.md": "![Alt](../img/صورة%20(1).png) [also](#topic)".encode(),
            "img/صورة (1).png": b"\xff",
        }
        self.assertEqual(compare(a, a)["counts"]["same"], 3)

    def test_code_spans_and_unresolved_sample_names(self):
        q = chr(96)
        a = {
            ROOT: b"[go](refs/start.md)",
            "refs/start.md": f"{q}assets/a.svg{q} {q}sample.csv{q} {q}python not-a-file.py{q}".encode(),
            "assets/a.svg": b"x",
        }
        b = dict(a)
        del b["assets/a.svg"]
        r = compare(a, b)
        self.assertEqual((r["source_warnings"], r["counts"]["missing"]), ([], 1))

    def test_ignored_content(self):
        a = {
            ROOT: b"---\nexample: [link](old.md)\n---\n\n~~~bash\n[demo](example.md)\n~~~\n"
            b"[external](https://example.test/a.png) [root](/path.md) [net](//example.test)\n\n"
            b"<!-- [omitted](ignore.md) -->\n",
            "unused.md": b"\xff",
        }
        r = compare(a, {ROOT: a[ROOT]})
        self.assertEqual((r["differences"], r["source_warnings"]), (0, []))

    def test_package_only_dead_target(self):
        a = {ROOT: b"[old](missing.md)"}
        b = {ROOT: a[ROOT] + b" [x](nowhere.csv) [y](nowhere.csv)"}
        r = compare(a, b)
        self.assertEqual(r["differences"], 2)
        self.assertEqual(r["counts"]["broken"], 1)
        self.assertEqual(r["source_warnings"][0]["path"], "missing.md")

    def test_case_variants_are_not_portable(self):
        a = {ROOT: b"[a](foo.txt)", "foo.txt": b"1"}
        b = {ROOT: a[ROOT], "Foo.txt": b"1", "FOO.txt": b"1"}
        self.assertEqual(
            by_name(compare(a, b))["foo.txt"]["candidates"], ["FOO.txt", "Foo.txt"]
        )

    def test_root_absent(self):
        a = {ROOT: b"[a](x)", "x": b"x"}
        r = compare(a, {"x": b"x"})
        self.assertEqual((r["counts"]["missing"], r["counts"]["unlinked"]), (1, 1))
        with self.assertRaisesRegex(ValueError, "source must"):
            compare({}, a)

    def test_file_both_changed_and_unlinked(self):
        a = {ROOT: b"[a](a.txt)", "a.txt": b"hello"}
        b = {ROOT: b"updated", "a.txt": b"different"}
        item = by_name(compare(a, b))["a.txt"]
        self.assertTrue(item["changed"])
        self.assertEqual(item["status"], "unlinked")

    def test_no_contents_embedded_and_html_escapes_paths(self):
        a = {
            ROOT: b"Secret body\n\n[link](%3Chello%3E.txt)",
            "<hello>.txt": b"private data",
        }
        r = compare(a, {ROOT: a[ROOT]})
        page = render(r)
        self.assertIn("&lt;hello&gt;.txt", page)
        self.assertNotIn("<hello>", page)
        self.assertNotIn("<script", page)
        for output in [describe(r), page, json.dumps(r)]:
            self.assertNotIn("Secret body", output)
            self.assertNotIn("private data", output)

    def test_parent_destinations_not_opened(self):
        a = {ROOT: b"[outside](../../large.md) [inside](./go.md)", "go.md": b"hello"}
        self.assertEqual(compare(a, a)["source_warnings"][0]["path"], "../../large.md")

    def test_budget(self):
        with patch("skillpack_diff.MAX_TOTAL", 5), self.assertRaises(ValueError):
            compare(*demo())

    def test_graph_oracle(self):
        rng = random.Random(705)
        for _ in range(60):
            paths = [ROOT] + [f"page{i}.md" for i in range(15)]
            edges = {n: rng.sample(paths, rng.randrange(6)) for n in paths}
            source = {
                k: " ".join(f"[page]({n})" for n in v).encode()
                for k, v in edges.items()
            }
            package = {
                k: b for k, b in source.items() if k == ROOT or rng.random() > 0.3
            }

            def distances(files, links):
                d = {ROOT: 0}
                for _ in files:
                    for p in files:
                        for n in links[p]:
                            if p in d and n in files and d[p] + 1 < d.get(n, 100):
                                d[n] = d[p] + 1
                return d

            left, right = distances(source, edges), distances(package, edges)
            result = by_name(compare(source, package))
            self.assertEqual(set(result), set(left))
            for n, dist in left.items():
                self.assertEqual(len(result[n]["chain"]) - 1, dist)
                expected = (
                    "missing"
                    if n not in package
                    else "same"
                    if n in right
                    else "unlinked"
                )
                self.assertEqual(result[n]["status"], expected)


class FileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.folder = self.base / "src"
        self.folder.mkdir()
        self.zip = self.base / "product.zip"
        for key, data in demo()[0].items():
            p = self.folder / key
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(data)

    def test_wrapped_zip(self):
        with zipfile.ZipFile(self.zip, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for key, data in demo()[1].items():
                z.writestr("package-1.0/" + key, data)
        self.assertEqual(compare(self.folder, self.zip), compare(*demo()))
        self.assertFalse((self.base / "package-1.0").exists())

    def test_zip_prefix_collision(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("A/SKILL.md", "")
            z.writestr("B/SKILL.md", "")
        self.assertEqual(compare(self.folder, self.zip)["counts"]["missing"], 7)

    def test_prefix_is_exact(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("repo/a/SKILL.md", "[x](image.png)")
            z.writestr("repo/a/image.png", b"test")
            z.writestr("repo/aa/SKILL.md", "[x](image.png)")
        result = compare(
            self.zip, self.zip, source_prefix="repo/a", package_prefix="repo/aa/"
        )
        self.assertEqual(result["counts"]["missing"], 1)
        with self.assertRaisesRegex(ValueError, "no files"):
            compare(self.folder, self.zip, package_prefix="other")

    def test_exclusive_output(self):
        page = self.base / "report.html"
        page.write_text("existing", encoding="utf-8")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--demo", "--html", str(page)]), 2)
        self.assertEqual(page.read_text(encoding="utf-8"), "existing")

    def test_skip_zip_symlink(self):
        a = {ROOT: b"[check](name.txt)", "name.txt": b"test"}
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr(ROOT, a[ROOT])
            info = zipfile.ZipInfo("name.txt")
            info.create_system = 3
            info.external_attr = 0o120777 << 16
            z.writestr(info, "test")
        self.assertEqual(compare(a, self.zip)["counts"]["missing"], 1)

    def test_reject_ambiguous(self):
        for name in ["../x", "a/../b", "a//b", "/prefix", ROOT]:
            with self.subTest(name=name), warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with zipfile.ZipFile(self.zip, "w") as z:
                    z.writestr(ROOT, b"")
                    z.writestr(name, b"")
                with self.assertRaisesRegex(ValueError, "ambiguous"):
                    compare(self.folder, self.zip)

    def test_cli(self):
        out = self.base / "page.html"
        with redirect_stdout(io.StringIO()) as f:
            self.assertEqual(
                main(["--demo", "--html", str(out), "--json", "--check"]), 1
            )
        self.assertEqual(json.loads(f.getvalue()), compare(*demo()))
        self.assertEqual(out.read_text(encoding="utf-8"), render(compare(*demo())))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([str(self.folder)] * 2 + ["--check"]), 0)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--demo", "--html", str(out)]), 2)
            self.assertEqual(main([str(self.folder), str(out)]), 2)


if __name__ == "__main__":
    unittest.main()
