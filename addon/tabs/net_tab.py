# tabs/net_tab.py

from __future__ import annotations

from aqt.qt import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QAbstractItemView,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
    Qt,
)

from ..utils import safe_float, safe_int
from ._base import TabPage


class NetworkTab(TabPage):
    title = "Network"

    def __init__(self, config: dict, on_dirty, parent=None):
        super().__init__(config, on_dirty, parent)

        outer = QVBoxLayout()
        # We don't use self.body directly so the spinboxes/forms can keep
        # their own layout. Re-attach outer to body via a wrapper widget.
        wrapper = QWidget(self)
        wrapper.setLayout(outer)
        self.body.addWidget(wrapper)

        # --- Provider group ---
        prov_group = QGroupBox("Image provider", wrapper)
        prov_form = QFormLayout(prov_group)

        self.provider_combo = QComboBox(prov_group)
        self.provider_combo.addItem("Yandex", "yandex")
        self.provider_combo.addItem("Yandex (Official API)", "yandex_official")
        self.provider_combo.addItem("Bing", "bing")
        self.provider_combo.addItem("Brave (Search API)", "brave")
        self.provider_combo.addItem("DuckDuckGo (hidden API)", "duckduckgo")
        self.provider_combo.addItem("Google (Custom Search)", "google")
        self.provider_combo.currentIndexChanged.connect(self._on_dirty)
        self.provider_combo.setToolTip(
            "Provider used first for every image search."
        )
        cur_provider = (self.config.get("provider") or "yandex")
        if cur_provider == "ddg":
            cur_provider = "duckduckgo"
        idx = self.provider_combo.findData(cur_provider)
        if idx != -1:
            self.provider_combo.setCurrentIndex(idx)
        prov_form.addRow("Provider:", self.provider_combo)

        self.yandex_official_key_edit = QLineEdit(prov_group)
        self.yandex_official_key_edit.setPlaceholderText("Api-Key from AI Studio (yc.search-api.execute scope)")
        self.yandex_official_key_edit.setText(
            self.config.get("yandex_api_key", "")
        )
        self.yandex_official_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.yandex_official_key_edit.setToolTip(
            "Optional Yandex Cloud API key for the official Yandex provider."
        )
        self.yandex_official_key_edit.textChanged.connect(self._on_dirty)
        prov_form.addRow("Yandex Official API key:", self.yandex_official_key_edit)

        self.yandex_official_folder_edit = QLineEdit(prov_group)
        self.yandex_official_folder_edit.setPlaceholderText("b1gt6g8ht345********")
        self.yandex_official_folder_edit.setText(
            self.config.get("yandex_folder_id", "")
        )
        self.yandex_official_folder_edit.setToolTip(
            "Yandex Cloud folder ID used by the official API."
        )
        self.yandex_official_folder_edit.textChanged.connect(self._on_dirty)
        prov_form.addRow("Yandex Cloud folder ID:", self.yandex_official_folder_edit)

        self.brave_key_edit = QLineEdit(prov_group)
        self.brave_key_edit.setPlaceholderText("BSA... (Brave Subscription Token)")
        self.brave_key_edit.setText(self.config.get("brave_api_key", ""))
        self.brave_key_edit.setToolTip(
            "Brave Search API subscription token. Leave empty if unused."
        )
        self.brave_key_edit.textChanged.connect(self._on_dirty)
        prov_form.addRow("Brave API key:", self.brave_key_edit)

        self.google_key_edit = QLineEdit(prov_group)
        self.google_key_edit.setPlaceholderText("AIza... (API key)")
        self.google_key_edit.setText(self.config.get("google_api_key", ""))
        self.google_key_edit.setToolTip(
            "Google Custom Search JSON API key."
        )
        self.google_key_edit.textChanged.connect(self._on_dirty)
        prov_form.addRow("Google API key:", self.google_key_edit)

        self.google_cx_edit = QLineEdit(prov_group)
        self.google_cx_edit.setPlaceholderText("cx like: 000000000000000000000:abcdefghi")
        self.google_cx_edit.setText(self.config.get("google_cx", ""))
        self.google_cx_edit.setToolTip(
            "Google Programmable Search Engine ID (cx)."
        )
        self.google_cx_edit.textChanged.connect(self._on_dirty)
        prov_form.addRow("Google CSE ID (cx):", self.google_cx_edit)

        self.fallback_list = QListWidget(prov_group)
        self.fallback_list.setToolTip(
            "Checked providers are tried after the primary provider. "
            "Drag rows to change priority. Uncheck a provider to skip it."
        )
        self.fallback_list.setDragDropMode(
            QAbstractItemView.DragDropMode.InternalMove
        )
        self.fallback_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        configured = self.config.get("fallback_providers")
        if configured is None:
            configured = (
                "yandex", "yandex_official", "bing", "duckduckgo", "brave", "google"
            )
        if isinstance(configured, str):
            configured = [configured]
        fallback_options = (
            ("yandex", "Yandex"),
            ("yandex_official", "Yandex (Official API)"),
            ("bing", "Bing"),
            ("duckduckgo", "DuckDuckGo"),
            ("brave", "Brave"),
            ("google", "Google"),
        )
        labels = dict(fallback_options)
        valid_keys = set(labels)
        configured = [
            key if key in valid_keys else "duckduckgo" if key == "ddg" else key
            for key in configured
            if isinstance(key, str)
            and (key in valid_keys or key == "ddg")
        ]
        ordered_keys = list(dict.fromkeys(configured))
        ordered_keys.extend(key for key, _ in fallback_options if key not in ordered_keys)
        for key in ordered_keys:
            label = labels[key]
            item = QListWidgetItem(label, self.fallback_list)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if key in configured else Qt.CheckState.Unchecked
            )
        self.fallback_list.itemChanged.connect(self._on_dirty)
        self.fallback_list.model().rowsMoved.connect(self._on_dirty)
        prov_form.addRow("Fallback providers:", self.fallback_list)

        outer.addWidget(prov_group)

        # --- Network group ---
        net_group = QGroupBox("Request settings", wrapper)
        net_form = QFormLayout(net_group)

        self.timeout_spin = QDoubleSpinBox(net_group)
        self.timeout_spin.setRange(1.0, 120.0)
        self.timeout_spin.setSingleStep(0.25)
        self.timeout_spin.setDecimals(2)
        self.timeout_spin.setValue(
            safe_float(self.config.get("request_timeout_s", 10.0), 10.0)
        )
        self.timeout_spin.setToolTip(
            "Maximum seconds allowed for each provider request."
        )
        self.timeout_spin.valueChanged.connect(self._on_dirty)
        net_form.addRow("Request timeout (s):", self.timeout_spin)

        self.retries_spin = QSpinBox(net_group)
        self.retries_spin.setRange(0, 10)
        self.retries_spin.setValue(safe_int(self.config.get("max_retries", 5), 5))
        self.retries_spin.setToolTip(
            "Retries after the first failed provider request."
        )
        self.retries_spin.valueChanged.connect(self._on_dirty)
        net_form.addRow("Max retries:", self.retries_spin)

        self.backoff_spin = QDoubleSpinBox(net_group)
        self.backoff_spin.setRange(0.05, 10.0)
        self.backoff_spin.setSingleStep(0.05)
        self.backoff_spin.setDecimals(2)
        self.backoff_spin.setValue(
            safe_float(self.config.get("backoff_base_s", 0.75), 0.75)
        )
        self.backoff_spin.setToolTip(
            "Initial delay between retries; later delays grow exponentially."
        )
        self.backoff_spin.valueChanged.connect(self._on_dirty)
        net_form.addRow("Backoff base (s):", self.backoff_spin)

        outer.addWidget(net_group)

        # Reset button
        buttons_row = QHBoxLayout()
        reset_btn = QPushButton("Reset Network Defaults", wrapper)
        reset_btn.setToolTip("Restore the default provider and network settings.")
        reset_btn.clicked.connect(self.reset_to_default)
        buttons_row.addWidget(reset_btn)
        buttons_row.addStretch()
        outer.addLayout(buttons_row)

        outer.addStretch()

        # Enable/disable credential fields based on primary and checked fallbacks.
        self.provider_combo.currentIndexChanged.connect(self._refresh_google_enabled)
        self.fallback_list.itemChanged.connect(self._refresh_google_enabled)
        self._refresh_google_enabled()

    def _checked_fallbacks(self) -> set[str]:
        checked: set[str] = set()
        for i in range(self.fallback_list.count()):
            item = self.fallback_list.item(i)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                key = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(key, str):
                    checked.add(key)
        return checked

    def _refresh_google_enabled(self, *_):
        provider = self.provider_combo.currentData()
        active = {provider} | self._checked_fallbacks()
        use_google = "google" in active
        use_brave = "brave" in active
        use_yandex_official = "yandex_official" in active
        self.yandex_official_key_edit.setEnabled(use_yandex_official)
        self.yandex_official_folder_edit.setEnabled(use_yandex_official)
        self.brave_key_edit.setEnabled(use_brave)
        self.google_key_edit.setEnabled(use_google)
        self.google_cx_edit.setEnabled(use_google)
        self.fallback_list.setEnabled(True)

    def _on_dirty(self, *_):
        self.mark_dirty()

    def collect(self) -> dict:
        return {
            "provider": self.provider_combo.currentData(),
            "yandex_api_key": self.yandex_official_key_edit.text().strip(),
            "yandex_folder_id": self.yandex_official_folder_edit.text().strip(),
            "brave_api_key": self.brave_key_edit.text().strip(),
            "google_api_key": self.google_key_edit.text().strip(),
            "google_cx": self.google_cx_edit.text().strip(),
            "request_timeout_s": float(self.timeout_spin.value()),
            "max_retries": int(self.retries_spin.value()),
            "backoff_base_s": float(self.backoff_spin.value()),
            "fallback_providers": [
                self.fallback_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.fallback_list.count())
                if self.fallback_list.item(i).checkState() == Qt.CheckState.Checked
            ],
        }

    def reset_to_default(self):
        self.provider_combo.setCurrentIndex(self.provider_combo.findData("yandex"))
        self.yandex_official_key_edit.setText("")
        self.yandex_official_folder_edit.setText("")
        self.brave_key_edit.setText("")
        self.google_key_edit.setText("")
        self.google_cx_edit.setText("")
        self.timeout_spin.setValue(10.0)
        self.retries_spin.setValue(5)
        self.backoff_spin.setValue(0.75)
        for i in range(self.fallback_list.count()):
            self.fallback_list.item(i).setCheckState(Qt.CheckState.Checked)
        self._on_dirty()
