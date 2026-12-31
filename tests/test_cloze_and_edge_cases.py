import io
import sys
import types
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class TextCleanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_utils import _load_module
        cls.tc = _load_module("addon.text_clean", REPO_ROOT / "addon" / "text_clean.py")

    def clean(self, text, **kwargs):
        return self.tc.strip_anki_formatting(text, **kwargs)

    def test_simple_cloze(self):
        self.assertEqual(self.clean("{{c1::mitochondria}}"), "mitochondria")

    def test_cloze_with_hint(self):
        self.assertEqual(
            self.clean("{{c1::mitochondria::powerhouse of the cell}}"),
            "mitochondria",
        )

    def test_multiple_clozes_and_case_insensitive(self):
        self.assertEqual(
            self.clean("The {{c1::heart}} pumps {{C2::blood::red fluid}}."),
            "The heart pumps blood.",
        )

    def test_nested_clozes(self):
        raw = "{{c1::The {{c2::mitochondria::organelle}} produces {{c3::ATP::energy}}::cell bio}}"
        self.assertEqual(self.clean(raw), "The mitochondria produces ATP")

    def test_cloze_with_colon_in_answer(self):
        self.assertEqual(self.clean("{{c1::12:30::time}}"), "12:30")
        self.assertEqual(self.clean("{{c1::ratio 1:2}}"), "ratio 1:2")

    def test_empty_cloze_with_hint_only(self):
        self.assertEqual(self.clean("{{c1::::only a hint}}"), "")
        self.assertEqual(self.clean("{{c1::}}"), "")

    def test_multiline_cloze(self):
        self.assertEqual(
            self.clean("{{c1::golden\nretriever::dog\nbreed}}"),
            "golden retriever",
        )

    def test_partial_cloze_selections(self):
        self.assertEqual(self.clean("{{c1::mitochondria::organelle"), "mitochondria")
        self.assertEqual(self.clean("{{c1::mitochondria"), "mitochondria")
        self.assertEqual(self.clean("mitochondria::organelle}}"), "mitochondria")
        self.assertEqual(self.clean("mitochondria}}"), "mitochondria")

    def test_html_blocks_do_not_fuse_words(self):
        self.assertEqual(self.clean("<div>apple</div><div>tree</div>"), "apple tree")
        self.assertEqual(self.clean("golden<br>retriever"), "golden retriever")
        self.assertEqual(
            self.clean("<b>{{c1::<i>heart</i>::organ}}</b><br>anatomy"),
            "heart anatomy",
        )

    def test_style_script_comments_and_ruby_stripped(self):
        raw = (
            "<style>.cloze { color: blue; }</style>"
            "<script>alert(1)</script>"
            "<!-- secret comment -->"
            "<ruby>猫<rt>ねこ</rt><rp>(</rp><rp>)</rp></ruby>"
        )
        self.assertEqual(self.clean(raw), "猫")

    def test_sound_and_mustache_tags_stripped(self):
        raw = "[sound:cat.mp3] {{type:Word}} {{#Hint}} {{c1::Siamese cat::breed}} {{/Hint}}"
        self.assertEqual(self.clean(raw), "Siamese cat")

    def test_latex_and_mathjax_unwrapped(self):
        self.assertEqual(self.clean("[$]H_2O[/$]"), "H2O")
        self.assertEqual(self.clean("[latex]\\text{Glucose}[/latex]"), "Glucose")
        self.assertEqual(self.clean(r"\(\ce{CO2}\)"), "CO2")
        self.assertEqual(self.clean(r"\[E = mc^2\]"), "E = mc^2")
        # Real-world queries from user logs:
        self.assertEqual(
            self.clean("{{c3::120° (equatorial)}} and {{c4::90° (axial)}}."),
            "120° (equatorial) and 90° (axial).",
        )
        self.assertEqual(
            self.clean(
                r"VSEPR type \(AB_3E_2\) (e.g., \(ClF_3\)) has electron geometry "
                r"{{c1::Trigonal Bipyramidal}} and molecular shape {{c2::T-shape}}."
            ),
            "VSEPR type AB3E2 (e.g., ClF3) has electron geometry Trigonal Bipyramidal and molecular shape T-shape.",
        )
        self.assertEqual(
            self.clean("{{c2::Square Pyramidal (സമചതുര സ്തൂപിക)}}"),
            "Square Pyramidal (സമചതുര സ്തൂപിക)",
        )
        # Underscores outside math remain untouched:
        self.assertEqual(self.clean("snake_case_name"), "snake_case_name")

    def test_cjk_furigana_stripped_english_brackets_preserved(self):
        self.assertEqual(self.clean("日本語[にほんご]の勉強[べんきょう]"), "日本語の勉強")
        self.assertEqual(self.clean("食[た]べる"), "食べる")
        self.assertEqual(self.clean("Vitamin B [12]"), "Vitamin B [12]")

    def test_entities_zero_width_and_none(self):
        self.assertEqual(self.clean("&nbsp;\u200b  {{c1::Tom &amp; Jerry}} \ufeff "), "Tom & Jerry")
        self.assertEqual(self.clean(None), "")
        self.assertEqual(self.clean(""), "")


class SearchClozeAndEdgeCaseTests(unittest.TestCase):
    def test_cloze_cleaned_before_provider_search(self):
        from tests.test_search import _load_search

        search, calls = _load_search({"provider": "ddg"}, ddg_results=["https://img/1.jpg"])
        url = search.getresultbyquery("<b>{{c1::mitochondria::organelle}}</b> [sound:a.mp3]")
        self.assertEqual(url, "https://img/1.jpg")
        self.assertEqual(calls.get("ddg"), "mitochondria")
        # Subsequent lookup with plain text hits the same cache entry.
        self.assertTrue(search.has_cached_results("mitochondria"))
        self.assertEqual(search.get_result_position("{{c1::mitochondria::hint}}"), (0, 1))

    def test_hint_only_cloze_skips_provider(self):
        from tests.test_search import _load_search

        search, calls = _load_search({"provider": "ddg"}, ddg_results=["u1"])
        self.assertIsNone(search.getresultbyquery("{{c1::::only hint}}"))
        self.assertEqual(calls, {})

    def test_has_cached_results_false_when_empty(self):
        from tests.test_search import _load_search

        search, _ = _load_search({"provider": "ddg", "fallback_providers": []}, ddg_results=[])
        self.assertIsNone(search.getresultbyquery("nothing"))
        self.assertFalse(search.has_cached_results("nothing"))
        self.assertEqual(search.get_result_position("nothing"), (-1, 0))

    def test_fallback_dedup_case_and_legacy_google_false(self):
        from tests.test_search import _load_search

        search, _ = _load_search({"provider": "google"})
        self.assertEqual(
            search._resolve_fallbacks(
                {"fallback_providers": ["Bing", "BING", "DDG", "bing"]},
                "yandex",
            ),
            ["yandex", "bing", "duckduckgo"],
        )
        self.assertEqual(
            search._resolve_fallbacks({"google_fallback_to_yandex": False}, "google"),
            ["google"],
        )


class UtilsEdgeCaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_utils import _load_utils
        cls.utils = _load_utils()

    def test_safe_float_rejects_nan_and_inf(self):
        self.assertEqual(self.utils.safe_float("nan", 5.0, minimum=1.0, maximum=10.0), 5.0)
        self.assertEqual(self.utils.safe_float("inf", 5.0, minimum=1.0, maximum=10.0), 5.0)
        self.assertEqual(self.utils.safe_float("-inf", 5.0, minimum=1.0, maximum=10.0), 5.0)

    def test_get_note_query_combines_multiple_configured_fields(self):
        note = types.SimpleNamespace(
            fields=["[sound:only.mp3]", "{{c1::Golden::color}}", "Retriever"],
            model=lambda: {"id": 42, "name": "Basic"},
        )
        self.utils.mw = types.SimpleNamespace(
            col=types.SimpleNamespace(
                models=types.SimpleNamespace(
                    fieldNames=lambda _m: ["Audio", "Word", "Context"]
                )
            ),
            addonManager=types.SimpleNamespace(
                getConfig=lambda _n: {
                    "configs_by_notetype_id": {
                        "42": {"query_fields": ["Audio", "Word", "Context"]}
                    }
                }
            ),
        )
        q = self.utils.get_note_query(note)
        self.assertEqual(q, "{{c1::Golden::color}} Retriever")

    def test_get_note_image_field_index_case_insensitive(self):
        note = types.SimpleNamespace(
            fields=["front", "img"],
            model=lambda: {"id": 7, "name": "Basic"},
        )
        self.utils.mw = types.SimpleNamespace(
            col=types.SimpleNamespace(
                models=types.SimpleNamespace(fieldNames=lambda _m: ["Front", "Picture"])
            ),
            addonManager=types.SimpleNamespace(
                getConfig=lambda _n: {
                    "configs_by_notetype_id": {"7": {"image_field": "picture"}}
                }
            ),
        )
        self.assertEqual(self.utils.get_note_image_field_index(note), 1)

    def test_infer_suffix_from_bytes(self):
        self.assertEqual(self.utils._infer_suffix_from_bytes(b"\x89PNG\r\n\x1a\nrest"), ".png")
        self.assertEqual(self.utils._infer_suffix_from_bytes(b"\xff\xd8\xff\xe0rest"), ".jpg")
        self.assertEqual(self.utils._infer_suffix_from_bytes(b"GIF89arest"), ".gif")
        self.assertEqual(self.utils._infer_suffix_from_bytes(b"RIFF1234WEBPrest"), ".webp")
        self.assertEqual(self.utils._infer_suffix_from_bytes(b"BM1234"), ".bmp")
        self.assertIsNone(self.utils._infer_suffix_from_bytes(b"randombytes"))
        self.assertEqual(self.utils._infer_suffix_from_url("https://x/ring.svg"), ".svg")
        self.assertEqual(self.utils._infer_suffix_from_url("https://x/pic.avif"), ".avif")
        self.assertEqual(self.utils._infer_suffix_from_bytes(b"<svg xmlns='...'>"), ".svg")

    def test_download_bytes_fails_fast_on_404_and_rejects_html(self):
        err_404 = urllib.error.HTTPError(
            "https://example.com/missing.jpg", 404, "Not Found", {}, io.BytesIO(b"")
        )
        with patch.object(self.utils.urllib.request, "urlopen", side_effect=err_404) as mock_open:
            with self.assertRaises(urllib.error.HTTPError):
                self.utils._download_bytes("https://example.com/missing.jpg", max_retries=5, backoff_base_s=0.01)
            # Must NOT retry permanent 404
            self.assertEqual(mock_open.call_count, 1)

        html_resp = MagicMock()
        html_resp.__enter__.return_value = html_resp
        html_resp.__exit__.return_value = False
        html_resp.headers = {"Content-Type": "text/html; charset=utf-8"}
        html_resp.read.return_value = b"<!DOCTYPE html><html><body>Blocked</body></html>"
        with patch.object(self.utils.urllib.request, "urlopen", return_value=html_resp):
            with self.assertRaises(urllib.error.URLError):
                self.utils._download_bytes("https://example.com/blocked.jpg", max_retries=0)


class UiEditorEdgeCaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_utils import _load_utils, _load_ui_editor
        _load_utils()
        cls.ed_mod = _load_ui_editor()

    def test_clean_for_compare_strips_cloze(self):
        self.assertFalse(
            self.ed_mod._is_new_query("{{c1::Mitosis::division}}", "mitosis")
        )

    def test_replace_last_imgsearch_single_quotes(self):
        html = "<img src='a.jpg' class='imgsearch'> text"
        out = self.ed_mod._replace_last_imgsearch_tag(html, '<img src="b.jpg" class="imgsearch">')
        self.assertEqual(out, '<img src="b.jpg" class="imgsearch"> text')

    def test_display_image_handles_none_config_and_reloads_in_place(self):
        note = types.SimpleNamespace(
            fields=['<img src="old.jpg" class="imgsearch">'],
            model=lambda: {"id": 1},
        )
        keep_focus = MagicMock()
        load_note = MagicMock()
        editor = types.SimpleNamespace(
            note=note,
            loadNote=load_note,
            loadNoteKeepingFocus=keep_focus,
        )
        with patch.object(self.ed_mod.utils, "get_config", return_value=None):
            self.ed_mod.display_image(editor, "new.jpg", 0, is_new_search=False)
        self.assertIn('src="new.jpg"', note.fields[0])
        keep_focus.assert_called_once()
        load_note.assert_not_called()

    def test_last_query_resets_across_distinct_unsaved_notes(self):
        note_a = types.SimpleNamespace(id=0)
        note_b = types.SimpleNamespace(id=0)
        editor = types.SimpleNamespace(note=note_a)
        self.ed_mod._set_last_query(editor, "apple", note=note_a)
        self.assertEqual(self.ed_mod._get_last_query(editor), "apple")
        editor.note = note_b
        self.assertIsNone(self.ed_mod._get_last_query(editor))

    def test_context_menu_label_strips_cloze(self):
        editor = types.SimpleNamespace(
            web=types.SimpleNamespace(selectedText=lambda: "{{c1::Photosynthesis::plant process}}")
        )
        self.assertEqual(
            self.ed_mod._context_menu_label(editor),
            "Search image for: 'Photosynthesis'",
        )

    def test_failed_candidate_url_skips_to_next_working_result(self):
        self.ed_mod._MEDIA_BY_URL.clear()
        note = types.SimpleNamespace(id=101, fields=["front", ""], model=lambda: {"id": 1})
        editor = types.SimpleNamespace(
            note=note,
            loadNote=MagicMock(),
            loadNoteKeepingFocus=MagicMock(),
        )
        urls = ["https://dead.example/1.jpg", "https://good.example/2.png"]
        idx_box = {"i": 0}

        def fake_get(_q):
            idx_box["i"] = 0
            return urls[0]

        def fake_next(_q):
            idx_box["i"] += 1
            return urls[idx_box["i"]] if idx_box["i"] < len(urls) else urls[-1]

        def fake_download(url):
            if "dead.example" in url:
                return (None, "network")
            return (b"\x89PNG\r\n\x1a\nbytes", None)

        with (
            patch.object(self.ed_mod, "_run_background", return_value=False),
            patch.object(self.ed_mod.search, "getresultbyquery", side_effect=fake_get),
            patch.object(self.ed_mod.search, "getnextresultbyquery", side_effect=fake_next),
            patch.object(self.ed_mod.search, "get_provider_label", return_value="Google"),
            patch.object(self.ed_mod.utils, "download_image_bytes", side_effect=fake_download) as mock_dl,
            patch.object(self.ed_mod.utils, "get_note_image_field_index", return_value=1),
            patch.object(self.ed_mod.utils, "add_bytes_to_library", return_value=("img_ok.png", None)) as mock_add,
            patch.object(self.ed_mod.utils, "notify"),
            patch.object(self.ed_mod.utils, "report") as mock_report,
            patch.object(self.ed_mod.utils, "get_config", return_value={}),
        ):
            self.ed_mod._start_image_operation(editor, "new", "Octahedral")

        self.assertEqual(mock_dl.call_count, 2)
        mock_add.assert_called_once()
        mock_report.assert_not_called()
        self.assertIn('src="img_ok.png"', note.fields[1])

    def test_prev_next_reuses_media_cache_without_redownloading(self):
        self.ed_mod._MEDIA_BY_URL.clear()
        self.ed_mod._remember_media_for_url("https://good.example/cached.png", "img_cached.png")
        note = types.SimpleNamespace(
            id=102,
            fields=["front", '<img src="img_other.png" class="imgsearch">'],
            model=lambda: {"id": 1},
        )
        editor = types.SimpleNamespace(
            note=note,
            loadNote=MagicMock(),
            loadNoteKeepingFocus=MagicMock(),
        )
        with (
            patch.object(self.ed_mod, "_run_background", return_value=False),
            patch.object(self.ed_mod.search, "has_cached_results", return_value=True),
            patch.object(self.ed_mod.search, "get_result_position", return_value=(1, 3)),
            patch.object(self.ed_mod.search, "getprevresultbyquery", return_value="https://good.example/cached.png"),
            patch.object(self.ed_mod.search, "get_provider_label", return_value="Google"),
            patch.object(self.ed_mod.utils, "download_image_bytes") as mock_dl,
            patch.object(self.ed_mod.utils, "get_note_image_field_index", return_value=1),
            patch.object(self.ed_mod.utils, "add_bytes_to_library") as mock_add,
            patch.object(self.ed_mod.utils, "notify"),
            patch.object(self.ed_mod.utils, "get_config", return_value={}),
        ):
            self.ed_mod._start_image_operation(editor, "prev", "Octahedral")

        mock_dl.assert_not_called()
        mock_add.assert_not_called()
        self.assertIn('src="img_cached.png"', note.fields[1])
        editor.loadNoteKeepingFocus.assert_called_once()


class ProviderEdgeCaseTests(unittest.TestCase):
    def test_bing_murl_preserves_query_params_with_amp(self):
        from tests.test_utils import _load_module
        bing = _load_module("addon.bing_images", REPO_ROOT / "addon" / "bing_images.py")
        html = (
            '&quot;murl&quot;:&quot;https://cdn.example.com/pic.jpg?w=800&amp;q=90&quot;'
        )
        fake_resp = types.SimpleNamespace(text=html, raise_for_status=lambda: None)
        with patch("requests.get", return_value=fake_resp):
            urls = bing.get_bing_images("cat")
        self.assertEqual(urls, ["https://cdn.example.com/pic.jpg?w=800&q=90"])

    def test_yimages_unescapes_html_entities_and_dedups(self):
        from tests.test_utils import _load_module
        yimg = _load_module("addon.yimages", REPO_ROOT / "addon" / "yimages.py")
        payload = {
            "blocks": [{
                "html": (
                    '<div data-bem="{&quot;serp-item&quot;:{&quot;thumb&quot;:{&quot;url&quot;:&quot;//a.test/1.jpg&quot;}}}"></div>'
                    '<div data-bem="{&quot;serp-item&quot;:{&quot;thumb&quot;:{&quot;url&quot;:&quot;//a.test/1.jpg&quot;}}}"></div>'
                )
            }]
        }
        self.assertEqual(yimg.parse_yimages_response(payload), ["https://a.test/1.jpg"])

    def test_ddg_vqd_regex_stops_at_ampersand(self):
        from tests.test_utils import _load_module
        ddg = _load_module("addon.ddg_hidden_test", REPO_ROOT / "addon" / "ddg_hidden_test.py")
        m = ddg._VQD_RE.search("https://links.duckduckgo.com/d.js?q=cat&vqd=4-1234567890&kl=wt-wt")
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1) or m.group(2), "4-1234567890")


if __name__ == "__main__":
    unittest.main()
