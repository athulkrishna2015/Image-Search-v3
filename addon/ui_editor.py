# ui_editor.py

import re
import threading
from aqt import mw
from anki.hooks import addHook
from . import utils
from . import search
from .logger import log
from .text_clean import strip_anki_formatting

try:
    from aqt import gui_hooks
except Exception:
    gui_hooks = None

_HOOKS_INSTALLED = False
_MW_HOOK_FLAG = "_imgsearchv3_editor_hooks_installed"
_LAST_Q_ATTR = "_imgsearchv3_last_query"

# Small LRU mapping downloaded image URL -> Anki media filename so cycling
# Prev/Next across already-fetched images is instant and avoids duplicate files.
_MEDIA_BY_URL: dict[str, str] = {}
_MEDIA_CACHE_LOCK = threading.Lock()
_MAX_CACHED_MEDIA_URLS = 100
_MAX_CANDIDATE_ATTEMPTS = 4


def _cached_media_for_url(url: str) -> str | None:
    with _MEDIA_CACHE_LOCK:
        fname = _MEDIA_BY_URL.get(url)
        if not fname:
            return None
        _MEDIA_BY_URL[url] = _MEDIA_BY_URL.pop(url)
        return fname


def _remember_media_for_url(url: str, fname: str) -> None:
    if not url or not fname:
        return
    with _MEDIA_CACHE_LOCK:
        _MEDIA_BY_URL[url] = fname
        while len(_MEDIA_BY_URL) > _MAX_CACHED_MEDIA_URLS:
            _MEDIA_BY_URL.pop(next(iter(_MEDIA_BY_URL)), None)


def _note_identity(note):
    if note is None:
        return None
    return (getattr(note, "id", None), id(note))


def _get_last_query(editor):
    entry = getattr(editor, _LAST_Q_ATTR, None)
    if entry is None:
        return None
    # Backwards compatibility if a plain string was stored directly.
    if isinstance(entry, str):
        return entry
    if isinstance(entry, tuple) and len(entry) == 2:
        saved_ident, saved_query = entry
        current_ident = _note_identity(getattr(editor, "note", None))
        if saved_ident is not None and current_ident is not None and saved_ident != current_ident:
            return None
        return saved_query
    return None


def _set_last_query(editor, q, note=None):
    try:
        target_note = note if note is not None else getattr(editor, "note", None)
        setattr(editor, _LAST_Q_ATTR, (_note_identity(target_note), q))
    except Exception:
        pass


def _clean_display_query(q):
    if not q:
        return ""
    try:
        from anki.utils import strip_html_media
    except Exception:
        strip_html_media = None
    return strip_anki_formatting(q, html_stripper=strip_html_media)


def _clean_for_compare(q):
    return _clean_display_query(q).lower()


def _is_new_query(last, current):
    if not last:
        return True
    return _clean_for_compare(last) != _clean_for_compare(current)


def _replace_last_imgsearch_tag(html: str, new_img_tag: str):
    pattern = r"""(<img[^>]*\bclass=(?:"[^"]*\bimgsearch\b[^"]*"|'[^']*\bimgsearch\b[^']*')[^>]*>)"""
    matches = list(re.finditer(pattern, html, flags=re.IGNORECASE))
    if not matches:
        return None
    start, end = matches[-1].span(1)
    return html[:start] + new_img_tag + html[end:]


def display_image(editor, img_filename, image_dest_field_index, is_new_search=False):
    img_tag = utils.image_tag(img_filename)
    config = utils.get_config() or {}
    nt_id = str(editor.note.model()["id"])
    nt_configs = config.get("configs_by_notetype_id", {})
    nt_config = nt_configs.get(nt_id, {})
    placement = nt_config.get("image_placement", "replace")

    current = editor.note.fields[image_dest_field_index]
    full_reload = True  # append/prepend need to refresh the field
    new_value = current

    if placement == "append":
        sep = " " if current else ""
        new_value = current + sep + img_tag
    elif placement == "prepend":
        sep = " " if current else ""
        new_value = img_tag + sep + current
    else:
        # Replace mode: cycling the SAME query (next/prev, or re-search of
        # the same word) swaps the last add-on image in place, preserving
        # editor focus. A NEW query appends so multiple searches can coexist
        # on the same card without wiping the previous image.
        if is_new_search:
            sep = " " if current and current.strip() else ""
            new_value = (current + sep + img_tag) if current else img_tag
        elif current and current.strip():
            replaced = _replace_last_imgsearch_tag(current, img_tag)
            if replaced is not None:
                new_value = replaced
                full_reload = False
            else:
                new_value = current + (" " if current else "") + img_tag
        else:
            new_value = img_tag

    if new_value != current:
        editor.note.fields[image_dest_field_index] = new_value
    if full_reload:
        editor.loadNote()
    else:
        # Refresh the webview DOM while preserving editor focus so the swapped
        # image is immediately visible and not reverted on field blur.
        keep_focus = getattr(editor, "loadNoteKeepingFocus", None)
        if callable(keep_focus):
            keep_focus()
        else:
            editor.loadNote()


def _show_download_error(code: str):
    if code == "offline":
        utils.report("No internet connection. Unable to download image. Please reconnect and try again.")
    elif code == "network":
        utils.report("Network error while downloading image. Please try again in a moment.")
    else:
        utils.report("Could not save image to media collection.")


_BUSY_ATTR = "_imgsearchv3_search_in_progress"

_IMAGE_SELECTION_MSG = (
    "The current selection is an image (or other non-text), not text. "
    "Select text to search for it, or use the arrow buttons to browse "
    "the last searched query."
)


def _is_busy(editor):
    return bool(getattr(editor, _BUSY_ATTR, False))


def _set_busy(editor, value):
    try:
        setattr(editor, _BUSY_ATTR, value)
    except Exception:
        pass


def _selected_text(editor):
    web = getattr(editor, "web", None)
    if not web:
        return ""
    try:
        return web.selectedText() or ""
    except Exception:
        return ""


def _has_selection(editor):
    web = getattr(editor, "web", None)
    fn = getattr(web, "hasSelection", None) if web else None
    if fn is None:
        return False
    try:
        return bool(fn())
    except Exception:
        return False


def _usable_selection(editor):
    sel = _selected_text(editor)
    return sel if sel and _clean_for_compare(sel) else ""


def _field_query(editor):
    if not getattr(editor, "note", None):
        return ""
    try:
        return utils.get_note_query(editor.note) or ""
    except Exception:
        return ""


def _resolve_new_query(editor):
    sel = _usable_selection(editor)
    if sel:
        return sel, None
    if _has_selection(editor):
        return None, _IMAGE_SELECTION_MSG
    query = _field_query(editor)
    if not query or not _clean_for_compare(query):
        return None, "No text selected and no query field content found."
    return query, None


def _resolve_browse_or_new(editor, direction):
    last = _get_last_query(editor)
    if last:
        return direction, last, None
    return None, None, "No image search yet in this editor. Press the search button first."


def _run_background(editor, fetch, on_done, on_failure, query):
    try:
        from aqt.operations import QueryOp
    except Exception:
        return False
    if mw is None:
        return False
    label = _clean_display_query(query)[:80] or "…"
    utils.notify(f"Searching images for “{label}”…", period_ms=3000)
    try:
        (
            QueryOp(parent=mw, op=lambda col: fetch(), success=on_done)
            .failure(on_failure)
            .without_collection()
            .run_in_background()
        )
        return True
    except Exception as exc:
        log.warning("QueryOp unavailable (%r); running search in-process", exc)
        return False


def _start_image_operation(editor, mode, query):
    if _is_busy(editor):
        utils.notify("Image Search v3: a search is already in progress.")
        return

    # Avoid re-downloading and duplicating the same media file when already at
    # the first or last cached result.
    if mode in ("next", "prev") and search.has_cached_results(query):
        idx, total = search.get_result_position(query)
        if total > 0:
            if mode == "next" and idx >= total - 1:
                utils.notify(f"Already at the last image ({total}/{total}).")
                return
            if mode == "prev" and idx <= 0:
                utils.notify(f"Already at the first image (1/{total}).")
                return

    start_note = getattr(editor, "note", None)
    note_id = getattr(start_note, "id", None) if start_note is not None else None
    is_new = _is_new_query(_get_last_query(editor), query) if mode == "new" else False
    log.info("image operation: mode=%s query=%r", mode, query)

    def fetch():
        if mode == "new":
            url = search.getresultbyquery(query)
        elif mode == "next":
            url = search.getnextresultbyquery(query)
            if url is None and not search.has_cached_results(query):
                url = search.getresultbyquery(query)
        else:
            url = search.getprevresultbyquery(query)
            if url is None and not search.has_cached_results(query):
                url = search.getresultbyquery(query)
        if not url:
            return (None, None, None, None)

        tried_urls = set()
        last_err = None
        for _ in range(_MAX_CANDIDATE_ATTEMPTS):
            if not url or url in tried_urls:
                break
            tried_urls.add(url)
            cached_fname = _cached_media_for_url(url)
            if cached_fname:
                log.debug("media cache hit: url=%s -> %s", url, cached_fname)
                return (url, None, None, cached_fname)
            data, err = utils.download_image_bytes(url)
            if err is None and data is not None:
                return (url, data, None, None)
            last_err = err
            if err == "offline":
                return (url, None, err, None)
            # Dead/hung/404 host: automatically advance to another candidate URL.
            if mode == "prev":
                next_url = search.getprevresultbyquery(query)
            else:
                next_url = search.getnextresultbyquery(query)
            if not next_url or next_url in tried_urls:
                break
            log.info("skipping failed image url=%s err=%s; trying next candidate", url, err)
            url = next_url

        return (url, None, last_err or "network", None)

    def on_done(result):
        _set_busy(editor, False)
        url, data, err, cached_fname = result or (None, None, None, None)
        current_note = getattr(editor, "note", None)
        current_id = getattr(current_note, "id", None) if current_note is not None else None
        if current_note is None or (
            start_note is not None and current_note is not start_note
        ) or (
            note_id is not None and current_id is not None and current_id != note_id
        ):
            utils.notify("Image Search v3: note changed while searching; image not inserted.")
            return
        if not url:
            if mode == "new":
                utils.report(
                    f"No images found for the query (provider: {search.get_provider_label(query)})."
                )
            elif mode == "next":
                utils.report("No next image available for this query.")
            else:
                utils.report("No previous image available for this query.")
            return
        idx = utils.get_note_image_field_index(editor.note)
        if idx is None:
            utils.report("No destination field found on this note type.")
            return
        if cached_fname:
            img_filename = cached_fname
        else:
            if err or data is None:
                _show_download_error(err or "unexpected")
                return
            img_filename, add_err = utils.add_bytes_to_library(editor, data, url)
            if add_err or not img_filename:
                _show_download_error(add_err or "unexpected")
                return
            _remember_media_for_url(url, img_filename)
        if mode == "new":
            _set_last_query(editor, query, note=current_note)
        utils.notify(f"Provider: {search.get_provider_label(query)}")
        display_image(editor, img_filename, idx, is_new_search=is_new)

    def on_failure(exc):
        _set_busy(editor, False)
        log.error("image operation failed: %r", exc)
        utils.report("Image search failed unexpectedly. See the add-on log for details.")

    _set_busy(editor, True)
    if _run_background(editor, fetch, on_done, on_failure, query):
        return
    try:
        on_done(fetch())
    except Exception as exc:
        on_failure(exc)


def on_search(editor):
    if _is_busy(editor):
        utils.notify("Image Search v3: a search is already in progress.")
        return
    query, err = _resolve_new_query(editor)
    if err:
        utils.report(err)
        return
    _start_image_operation(editor, "new", query)


def on_previous(editor):
    if _is_busy(editor):
        utils.notify("Image Search v3: a search is already in progress.")
        return
    mode, query, err = _resolve_browse_or_new(editor, "prev")
    if err:
        utils.report(err)
        return
    _start_image_operation(editor, mode, query)


def on_next(editor):
    if _is_busy(editor):
        utils.notify("Image Search v3: a search is already in progress.")
        return
    mode, query, err = _resolve_browse_or_new(editor, "next")
    if err:
        utils.report(err)
        return
    _start_image_operation(editor, mode, query)


def add_editor_buttons(buttons, editor):
    b_search = editor.addButton(
        "",
        "imgsearch.search",
        lambda ed=editor: on_search(ed),
        "Search image",
        "🖼",
    )
    buttons.append(b_search)

    b_prev = editor.addButton(
        "",
        "imgsearch.prev",
        lambda ed=editor: on_previous(ed),
        "Previous image",
        "⬅",
    )
    buttons.append(b_prev)

    b_next = editor.addButton(
        "",
        "imgsearch.next",
        lambda ed=editor: on_next(ed),
        "Next image",
        "➡",
    )
    buttons.append(b_next)

    return buttons


def _context_menu_label(editor) -> str:
    sel = _usable_selection(editor)
    if not sel:
        return "Search image"
    cleaned = _clean_display_query(sel)
    if len(cleaned) > 40:
        cleaned = cleaned[:39].rstrip() + "…"
    return f"Search image for: '{cleaned}'"


def _install_context_menu_modern():
    def on_ctx_menu(editor_webview, menu):
        editor = getattr(editor_webview, "editor", None)
        if editor is None:
            return
        action = menu.addAction(_context_menu_label(editor))
        action.triggered.connect(lambda _checked=False, ed=editor: on_search(ed))

    gui_hooks.editor_will_show_context_menu.append(on_ctx_menu)


def _install_context_menu_legacy():
    def on_ctx_menu_legacy(webview, menu):
        editor = getattr(webview, "editor", None)
        if editor is None:
            return
        action = menu.addAction(_context_menu_label(editor))
        action.triggered.connect(lambda _checked=False, ed=editor: on_search(ed))

    addHook("EditorWebView.contextMenuEvent", on_ctx_menu_legacy)


def add_editor_context_menu_install():
    if gui_hooks:
        _install_context_menu_modern()
    else:
        _install_context_menu_legacy()


def init_editor():
    global _HOOKS_INSTALLED
    if _HOOKS_INSTALLED or (mw and getattr(mw, _MW_HOOK_FLAG, False)):
        return
    addHook("setupEditorButtons", add_editor_buttons)
    add_editor_context_menu_install()
    _HOOKS_INSTALLED = True
    if mw:
        setattr(mw, _MW_HOOK_FLAG, True)
    # Apply log level from config (so a user setting takes effect immediately
    # after they change it in the Logs tab and reopen the editor).
    try:
        cfg = utils.get_config() or {}
        level = cfg.get("log_level")
        if level:
            log.set_level(level)
    except Exception:
        pass
    log.info("init_editor: hooks installed")
