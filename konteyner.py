#!/usr/bin/env python3
"""Konteyner: hafif, yerel görünümlü Docker yöneticisi (Linux/KDE, macOS, Windows).

Docker CLI'yı QProcess ile asenkron çağırır. Arayüz Qt Widgets olduğu için her
platformda o platformun stilini alır: Plasma'da Breeze, Windows 11'de Fluent,
macOS'ta Aqua. İkonlar Linux'ta sistem temasından, bulunamazsa uygulamayla
gelen tek renkli SVG setinden gelir.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import (QLibraryInfo, QLocale, QObject, QProcess, QSettings, QSize,
                            QStandardPaths, Qt, QTimer, QTranslator, QUrl)
from PySide6.QtGui import (QAction, QDesktopServices, QFontDatabase, QIcon,
                           QKeySequence, QPalette, QPixmap, QTextCursor)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QPushButton, QTabWidget, QToolBar,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

APP_ID = "konteyner"
APP_NAME = "Konteyner"
VERSION = "0.2.0"
IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"
IS_LINUX = not (IS_MAC or IS_WIN)
# PyInstaller paketinde veriler _MEIPASS altında; kaynaktan çalışırken betiğin yanında
RES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ICON_DIR = RES_DIR / "icons"
DOCKER = "docker"  # main() içinde tam yola çözülür
COMPOSE_LABEL = "com.docker.compose.project"
ID_ROLE = Qt.UserRole
STATE_ROLE = Qt.UserRole + 1
PORTS_ROLE = Qt.UserRole + 2


_icon_cache: dict[tuple[str, str], QIcon] = {}


def bundled_icon(name: str) -> QIcon:
    """icons/<ad>.svg dosyasını yazı rengine boyayıp çok boyutlu QIcon yapar."""
    f = ICON_DIR / f"{name}.svg"
    if not f.is_file():
        return QIcon()
    color = QApplication.palette().color(QPalette.WindowText).name()
    key = (name, color)
    if key not in _icon_cache:
        svg = f.read_text(encoding="utf-8").replace("currentColor", color)
        ic = QIcon()
        for size in (16, 22, 24, 32, 48, 64):
            pm = QPixmap()
            if pm.loadFromData(svg.replace("<svg ", f'<svg width="{size}" height="{size}" ', 1)
                               .encode(), "SVG"):
                ic.addPixmap(pm)
        _icon_cache[key] = ic
    return _icon_cache[key]


_standard_icons: set[str] | None = None


def standard_icon_names() -> set[str]:
    """Qt'nin QIcon.ThemeIcon ile tanımladığı standart freedesktop adları.

    Qt 6.7+ macOS'ta bunları SF Symbols'a, Windows'ta Segoe Fluent ikonlarına eşler.
    """
    global _standard_icons
    if _standard_icons is None:
        names = [n for n in dir(QIcon.ThemeIcon) if n[:1].isupper() and n != "NThemeIcons"]
        _standard_icons = {re.sub(r"(?<!^)(?=[A-Z])", "-", n).lower() for n in names}
    return _standard_icons


def icon(*names: str) -> QIcon:
    """Uygun ikonu seçer.

    Linux ve Windows: önce tema / platform ikonları (Breeze, Papirus; Windows'ta
    Segoe Fluent), sonra gömülü SVG seti.
    macOS: yalnızca ilk ad Qt'nin standart adlarındansa SF Symbols, değilse gömülü
    set. Yedek adlar SF Symbols eşlemesine sokulmaz; ör. ``go-down`` macOS'ta
    indirme oku değil chevron olur.
    KONTEYNER_ICONS=bundled ortam değişkeni temayı tamamen atlar.
    """
    if os.environ.get("KONTEYNER_ICONS") != "bundled":
        if not IS_MAC:
            candidates = names
        else:
            candidates = names[:1] if names and names[0] in standard_icon_names() else ()
        for n in candidates:
            if QIcon.hasThemeIcon(n):
                ic = QIcon.fromTheme(n)
                if not ic.isNull():
                    return ic
    for n in names:
        ic = bundled_icon(n)
        if not ic.isNull():
            return ic
    return QIcon()


def config_dir() -> Path:
    if IS_LINUX:
        return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_ID
    # macOS: ~/Library/Preferences/konteyner, Windows: %LOCALAPPDATA%\konteyner\konteyner
    return Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))


def presets_file() -> Path:
    return config_dir() / "presets.json"


def find_docker() -> str | None:
    """docker CLI'yı bulur. macOS'ta Finder'dan açılan uygulamalar kabuğun PATH'ini
    görmediği için bilinen kurulum yerlerine de bakılır."""
    found = shutil.which("docker")
    if found:
        return found
    home = Path.home()
    if IS_MAC:
        cands = ["/usr/local/bin/docker", "/opt/homebrew/bin/docker",
                 home / ".docker/bin/docker", home / ".orbstack/bin/docker",
                 home / ".rd/bin/docker",
                 "/Applications/Docker.app/Contents/Resources/bin/docker"]
    elif IS_WIN:
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        cands = [Path(pf) / "Docker/Docker/resources/bin/docker.exe",
                 home / "AppData/Local/Programs/Rancher Desktop/resources/resources/win32/bin/docker.exe"]
    else:
        cands = ["/usr/bin/docker", "/usr/local/bin/docker", home / ".docker/bin/docker"]
    for c in cands:
        if Path(c).is_file() and os.access(c, os.X_OK):
            return str(c)
    return None


def open_in_terminal(args: list[str]) -> str | None:
    """Komutu yeni bir terminal penceresinde çalıştırır. Hata varsa açıklamasını döndürür."""
    if IS_MAC:
        script = shlex.join(args).replace("\\", "\\\\").replace('"', '\\"')
        ok = QProcess.startDetached("osascript", [
            "-e", f'tell application "Terminal" to do script "{script}"',
            "-e", 'tell application "Terminal" to activate'])
        return None if (ok[0] if isinstance(ok, tuple) else ok) else "Terminal.app açılamadı."
    if IS_WIN:
        try:
            if shutil.which("wt"):
                # Windows Terminal ';' karakterini sekme ayırıcı sayar, kaçırmak gerekir
                subprocess.Popen(["wt", "new-tab", "--title", APP_NAME,
                                  *[a.replace(";", "\\;") for a in args]])
            else:
                subprocess.Popen(["cmd.exe", "/k", *args],
                                 creationflags=subprocess.CREATE_NEW_CONSOLE)
            return None
        except OSError as e:
            return f"Terminal açılamadı: {e}"
    for term, flag in (("konsole", "-e"), ("x-terminal-emulator", "-e"),
                       ("gnome-terminal", "--"), ("xterm", "-e")):
        if shutil.which(term):
            ok = QProcess.startDetached(term, [flag, *args])
            return None if (ok[0] if isinstance(ok, tuple) else ok) else f"{term} açılamadı."
    return "Konsole ya da başka bir terminal emülatörü bulunamadı."


def published_host_ports(ports: str) -> list[str]:
    """'0.0.0.0:8080->80/tcp, :::8080->80/tcp' → ['8080']"""
    seen: list[str] = []
    for m in re.finditer(r":(\d+)(?:-\d+)?->", ports):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def compact_ports(ports: str) -> str:
    parts = [p.strip() for p in ports.split(",") if p.strip()]
    keep = [p for p in parts if not (p.startswith(":::") or p.startswith("[::]:"))]
    return ", ".join(p.removeprefix("0.0.0.0:") for p in keep)


def ask(parent, title: str, text: str) -> bool:
    """Evet/Hayır sorusu; düğme metinleri sistem dilinden bağımsız Türkçe."""
    box = QMessageBox(QMessageBox.Question, title, text, parent=parent)
    yes = box.addButton("Evet", QMessageBox.YesRole)
    no = box.addButton("Hayır", QMessageBox.NoRole)
    yes.setIcon(icon("dialog-ok-apply", "dialog-ok"))
    no.setIcon(icon("dialog-cancel"))
    box.setDefaultButton(no)
    box.exec()
    return box.clickedButton() is yes


def parse_labels(labels: str) -> dict[str, str]:
    out = {}
    for part in labels.split(","):
        k, sep, v = part.partition("=")
        if sep:
            out[k] = v
    return out


# --------------------------------------------------------------------------- #
# Docker CLI sarmalayıcı
# --------------------------------------------------------------------------- #
class Docker(QObject):
    """docker komutlarını arayüzü kilitlemeden çalıştırır."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._procs: set[QProcess] = set()

    def run(self, args: list[str], on_done=None) -> None:
        p = QProcess(self)
        p.setProgram(DOCKER)
        p.setArguments(args)
        reported = False

        def report(ok: bool, out: str, err: str):
            nonlocal reported
            if reported:
                return
            reported = True
            self._procs.discard(p)
            p.deleteLater()
            if on_done:
                on_done(ok, out, err)

        def finished(code, status):
            out = bytes(p.readAllStandardOutput()).decode(errors="replace")
            err = bytes(p.readAllStandardError()).decode(errors="replace")
            report(code == 0 and status == QProcess.NormalExit, out, err)

        def errored(e):
            if e == QProcess.FailedToStart:
                report(False, "", "docker komutu başlatılamadı. Docker CLI kurulu ve PATH içinde mi?")

        p.finished.connect(finished)
        p.errorOccurred.connect(errored)
        self._procs.add(p)
        p.start()

    def shutdown(self) -> None:
        """Pencere kapanırken yarım kalan docker çağrılarını sessizce sonlandırır."""
        for p in list(self._procs):
            p.blockSignals(True)
            p.kill()
            p.waitForFinished(500)
        self._procs.clear()

    def json_lines(self, args: list[str], on_done) -> None:
        def done(ok, out, err):
            rows = []
            if ok:
                for line in out.splitlines():
                    line = line.strip()
                    if line:
                        try:
                            rows.append(json.loads(line))
                        except json.JSONDecodeError:
                            pass
            on_done(ok, rows, err)
        self.run(args, done)


# --------------------------------------------------------------------------- #
# Çıktı / log penceresi
# --------------------------------------------------------------------------- #
class OutputDialog(QDialog):
    """Bir docker komutunun çıktısını canlı gösterir (logs -f, pull, inspect...)."""

    def __init__(self, title: str, args: list[str], parent=None, on_finished=None,
                 follow=True):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(900, 560)
        self._on_finished = on_finished

        self.view = QPlainTextEdit(readOnly=True)
        self.view.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.view.setMaximumBlockCount(20000)
        self.view.setLineWrapMode(QPlainTextEdit.NoWrap)

        self.follow = QCheckBox("Sona kaydır", checked=follow)
        self.wrap = QCheckBox("Satır kaydır")
        self.wrap.toggled.connect(lambda on: self.view.setLineWrapMode(
            QPlainTextEdit.WidgetWidth if on else QPlainTextEdit.NoWrap))
        clear = QPushButton(icon("edit-clear-history", "edit-clear"), "Temizle")
        clear.clicked.connect(self.view.clear)
        copy = QPushButton(icon("edit-copy"), "Kopyala")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.view.toPlainText()))
        close = QPushButton(icon("dialog-close"), "Kapat")
        close.clicked.connect(self.close)
        self.status = QLabel()

        bar = QHBoxLayout()
        for w in (self.follow, self.wrap):
            bar.addWidget(w)
        bar.addStretch()
        bar.addWidget(self.status)
        for w in (clear, copy, close):
            bar.addWidget(w)

        lay = QVBoxLayout(self)
        cmd = QLabel(f"<code>docker {shlex.join(args)}</code>")
        cmd.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(cmd)
        lay.addWidget(self.view, 1)
        lay.addLayout(bar)

        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyRead.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(
            lambda e: e == QProcess.FailedToStart and self._append("docker başlatılamadı.\n"))
        self.status.setText("Çalışıyor…")
        self.proc.start(DOCKER, args)

    def _append(self, text: str):
        sb = self.view.verticalScrollBar()
        cur = QTextCursor(self.view.document())
        cur.movePosition(QTextCursor.End)
        cur.insertText(text)
        if self.follow.isChecked():
            sb.setValue(sb.maximum())

    def _read(self):
        data = bytes(self.proc.readAll()).decode(errors="replace").replace("\r\n", "\n")
        self._append(data)

    def _finished(self, code, _status):
        self.status.setText(f"Bitti (çıkış kodu {code})")
        if self._on_finished:
            self._on_finished(code)

    def closeEvent(self, ev):
        if self.proc.state() != QProcess.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(1000)
        super().closeEvent(ev)


# --------------------------------------------------------------------------- #
# docker run iletişim kutusu
# --------------------------------------------------------------------------- #
class RunDialog(QDialog):
    MODES = [("detach", "Arka planda (-d)"), ("terminal", "Terminalde, etkileşimli (-it)")]
    RESTARTS = ["no", "unless-stopped", "always", "on-failure"]

    def __init__(self, images: list[str], preset: dict | None = None, parent=None,
                 allow_save=True):
        super().__init__(parent)
        self.setWindowTitle("Konteyner çalıştır")
        self.setWindowIcon(icon("media-playback-start"))
        self.resize(620, 0)

        self.label = QLineEdit(placeholderText="Hazır ayar adı (kaydederken kullanılır)")
        self.image = QComboBox(editable=True)
        self.image.addItems(images)
        self.image.setCurrentText("")
        self.image.lineEdit().setPlaceholderText("ör. nginx:alpine")
        self.name = QLineEdit(placeholderText="isteğe bağlı, ör. web")
        self.ports = QLineEdit(placeholderText="ör. 8080:80, 5432:5432")
        self.env = QPlainTextEdit(placeholderText="Her satıra bir tane: KEY=değer")
        self.volumes = QPlainTextEdit(placeholderText="Her satıra bir tane: /yerel/yol:/konteyner/yol")
        for w in (self.env, self.volumes):
            w.setFixedHeight(64)
        self.mode = QComboBox()
        for key, text in self.MODES:
            self.mode.addItem(text, key)
        self.restart = QComboBox()
        self.restart.addItems(self.RESTARTS)
        self.rm = QCheckBox("Durunca sil (--rm)")
        self.extra = QLineEdit(placeholderText="ör. --network host --memory 512m")
        self.command = QLineEdit(placeholderText="isteğe bağlı, imajın varsayılan komutunun yerine")
        self.preview = QLineEdit(readOnly=True)
        self.preview.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))

        form = QFormLayout()
        # macOS stili alanları varsayılan olarak genişletmez; önizleme kesilmesin
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        if allow_save:
            form.addRow("Hazır ayar adı:", self.label)
        form.addRow("İmaj:", self.image)
        form.addRow("Konteyner adı:", self.name)
        form.addRow("Portlar (-p):", self.ports)
        form.addRow("Ortam (-e):", self.env)
        form.addRow("Birimler (-v):", self.volumes)
        form.addRow("Çalışma kipi:", self.mode)
        form.addRow("Yeniden başlatma:", self.restart)
        form.addRow("", self.rm)
        form.addRow("Ek argümanlar:", self.extra)
        form.addRow("Komut:", self.command)
        form.addRow("Komut önizleme:", self.preview)

        self.buttons = QDialogButtonBox()
        cancel = self.buttons.addButton("İptal", QDialogButtonBox.RejectRole)
        cancel.setIcon(icon("dialog-cancel"))
        self.run_btn = self.buttons.addButton("Çalıştır", QDialogButtonBox.AcceptRole)
        self.run_btn.setIcon(icon("media-playback-start"))
        self.save_btn = None
        if allow_save:
            self.save_btn = self.buttons.addButton("Hazır ayar olarak kaydet", QDialogButtonBox.ActionRole)
            self.save_btn.setIcon(icon("document-save"))
            self.save_btn.clicked.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        self.run_btn.clicked.connect(self._run)
        self.action = None  # "run" | "save"

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.buttons)

        for w in (self.label, self.name, self.ports, self.extra, self.command):
            w.textChanged.connect(self._update)
        self.image.currentTextChanged.connect(self._update)
        for w in (self.env, self.volumes):
            w.textChanged.connect(self._update)
        for w in (self.mode, self.restart):
            w.currentIndexChanged.connect(self._update)
        self.rm.toggled.connect(self._update)

        if preset:
            self.set_preset(preset)
        self._update()

    # -- veri ------------------------------------------------------------- #
    def preset(self) -> dict:
        return {
            "label": self.label.text().strip(),
            "image": self.image.currentText().strip(),
            "name": self.name.text().strip(),
            "ports": self.ports.text().strip(),
            "env": self.env.toPlainText().strip(),
            "volumes": self.volumes.toPlainText().strip(),
            "mode": self.mode.currentData(),
            "restart": self.restart.currentText(),
            "rm": self.rm.isChecked(),
            "extra": self.extra.text().strip(),
            "command": self.command.text().strip(),
        }

    def set_preset(self, p: dict):
        self.label.setText(p.get("label", ""))
        self.image.setCurrentText(p.get("image", ""))
        self.name.setText(p.get("name", ""))
        self.ports.setText(p.get("ports", ""))
        self.env.setPlainText(p.get("env", ""))
        self.volumes.setPlainText(p.get("volumes", ""))
        i = self.mode.findData(p.get("mode", "detach"))
        self.mode.setCurrentIndex(max(i, 0))
        self.restart.setCurrentText(p.get("restart", "no"))
        self.rm.setChecked(bool(p.get("rm", False)))
        self.extra.setText(p.get("extra", ""))
        self.command.setText(p.get("command", ""))

    def _update(self):
        conflict = self.rm.isChecked() and self.restart.currentText() != "no"
        try:
            args = build_run_args(self.preset())
            self.preview.setText("docker " + shlex.join(args))
            valid = bool(self.image.currentText().strip()) and not conflict
        except ValueError as e:
            self.preview.setText(f"Hata: {e}")
            valid = False
        if conflict:
            self.preview.setText("Hata: --rm ile --restart birlikte kullanılamaz")
        self.run_btn.setEnabled(valid)
        if self.save_btn:
            self.save_btn.setEnabled(valid and bool(self.label.text().strip()))

    def _run(self):
        self.action = "run"
        self.accept()

    def _save(self):
        self.action = "save"
        self.accept()


def build_run_args(p: dict) -> list[str]:
    """Hazır ayar sözlüğünden `docker run ...` argüman listesi üretir."""
    args = ["run"]
    args += ["-it"] if p.get("mode") == "terminal" else ["-d"]
    if p.get("rm"):
        args.append("--rm")
    if p.get("name"):
        args += ["--name", p["name"]]
    for port in re.split(r"[,\s]+", p.get("ports", "")):
        if port:
            args += ["-p", port]
    for line in p.get("env", "").splitlines():
        if line.strip():
            args += ["-e", line.strip()]
    for line in p.get("volumes", "").splitlines():
        if line.strip():
            args += ["-v", os.path.expanduser(line.strip())]
    if p.get("restart", "no") != "no":
        args += ["--restart", p["restart"]]
    try:
        args += shlex.split(p.get("extra", ""))
        cmd = shlex.split(p.get("command", ""))
    except ValueError as e:
        raise ValueError(f"tırnak hatası: {e}") from None
    args.append(p.get("image") or "<imaj>")
    args += cmd
    return args


# --------------------------------------------------------------------------- #
# Ana pencere
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setUnifiedTitleAndToolBarOnMac(True)
        self.docker = Docker(self)
        self.settings = QSettings(APP_ID, APP_ID)
        self.presets: list[dict] = self._load_presets()
        self.image_names: list[str] = []

        self.tabs = QTabWidget(documentMode=True)
        self.setCentralWidget(self.tabs)
        self._build_containers_tab()
        self._build_images_tab()
        self._build_presets_tab()
        self._build_actions()
        self._build_toolbar_and_menus()

        self.statusBar().showMessage("Hazır")
        self.restoreGeometry(self.settings.value("geometry", b""))
        if not self.settings.contains("geometry"):
            self.resize(1100, 640)
        self.show_all.setChecked(self.settings.value("showAll", True, type=bool))
        self.tabs.currentChanged.connect(self._update_actions)

        # docker events → otomatik yenileme (300 ms gecikmeli birleştirme)
        self._refresh_timer = QTimer(self, singleShot=True, interval=300)
        self._refresh_timer.timeout.connect(self.refresh)
        self._start_events()
        self.refresh()

    # -- arayüz kurulumu -------------------------------------------------- #
    def _make_tree(self, headers: list[str]) -> QTreeWidget:
        t = QTreeWidget()
        t.setHeaderLabels(headers)
        t.setSelectionMode(QAbstractItemView.ExtendedSelection)
        t.setAlternatingRowColors(True)
        t.setUniformRowHeights(True)
        t.setSortingEnabled(True)
        t.sortByColumn(0, Qt.AscendingOrder)
        t.setContextMenuPolicy(Qt.CustomContextMenu)
        t.header().setStretchLastSection(True)
        t.itemSelectionChanged.connect(self._update_actions)
        return t

    def _build_containers_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.setContentsMargins(6, 6, 6, 0)
        self.filter = QLineEdit(placeholderText="Ada veya imaja göre süz…", clearButtonEnabled=True)
        self.filter.addAction(icon("search", "edit-find"), QLineEdit.LeadingPosition)
        self.filter.textChanged.connect(self._apply_filter)
        self.show_all = QCheckBox("Durmuş olanları da göster")
        self.show_all.toggled.connect(self._on_show_all)
        top.addWidget(self.filter, 1)
        top.addWidget(self.show_all)
        lay.addLayout(top)

        self.ctree = self._make_tree(["Ad", "Durum", "İmaj", "Portlar", "Oluşturulma", "ID"])
        self.ctree.setRootIsDecorated(True)
        self.ctree.itemDoubleClicked.connect(lambda it, _c: it.data(0, ID_ROLE) and self.logs())
        self.ctree.customContextMenuRequested.connect(self._container_menu)
        h = self.ctree.header()
        for col, width in ((0, 260), (1, 170), (2, 240), (3, 180), (4, 110)):
            h.resizeSection(col, width)
        lay.addWidget(self.ctree)
        self.tabs.addTab(w, icon("server-database", "application-x-executable"), "Konteynerler")

    def _build_images_tab(self):
        self.itree = self._make_tree(["Depo", "Etiket", "Boyut", "Oluşturulma", "Kullanan", "ID"])
        self.itree.setRootIsDecorated(False)
        self.itree.itemDoubleClicked.connect(lambda *_: self.run_from_image())
        self.itree.customContextMenuRequested.connect(self._image_menu)
        h = self.itree.header()
        for col, width in ((0, 320), (1, 140), (2, 100), (3, 140), (4, 80)):
            h.resizeSection(col, width)
        self.tabs.addTab(self.itree, icon("package-x-generic", "application-x-archive"), "İmajlar")

    def _build_presets_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.plist = QListWidget()
        self.plist.setIconSize(QSize(32, 32))
        self.plist.setSpacing(2)
        self.plist.itemDoubleClicked.connect(lambda *_: self.run_preset())
        self.plist.itemSelectionChanged.connect(self._update_actions)
        self.plist.setContextMenuPolicy(Qt.CustomContextMenu)
        self.plist.customContextMenuRequested.connect(self._preset_menu)
        hint = QLabel("Sık kullandığın <code>docker run</code> komutlarını buraya kaydet, "
                      "çift tıklayarak tek seferde başlat.")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        lay.addWidget(self.plist)
        self.tabs.addTab(w, icon("bookmarks", "bookmark-new"), "Hazır Ayarlar")
        self._fill_presets()

    def _act(self, text, icons, slot, shortcut=None, tip=None) -> QAction:
        a = QAction(icon(*icons), text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip)
        return a

    def _build_actions(self):
        A = self._act
        self.a_refresh = A("Yenile", ("view-refresh",), self.refresh, QKeySequence.Refresh)
        self.a_run = A("Yeni konteyner…", ("list-add", "document-new"), self.new_run, "Ctrl+N",
                       "docker run iletişim kutusunu aç")
        self.a_start = A("Başlat", ("media-playback-start",), lambda: self.cmd_selected("start"), "Ctrl+S")
        self.a_stop = A("Durdur", ("media-playback-stop",), lambda: self.cmd_selected("stop"), "Ctrl+T")
        self.a_restart = A("Yeniden başlat", ("view-refresh", "system-reboot"),
                           lambda: self.cmd_selected("restart"), "Ctrl+R")
        self.a_pause = A("Duraklat / Sürdür", ("media-playback-pause",), self.toggle_pause)
        self.a_remove = A("Kaldır", ("edit-delete", "delete"), self.remove_containers, QKeySequence.Delete)
        self.a_logs = A("Günlükler", ("text-x-log", "utilities-log-viewer", "document-preview"),
                        self.logs, "Ctrl+L")
        self.a_shell = A("Terminal aç", ("utilities-terminal", "konsole"), self.shell, "Ctrl+E",
                         "Konteyner içinde kabuk aç (docker exec -it)")
        self.a_browser = A("Tarayıcıda aç", ("internet-web-browser", "applications-internet"),
                           self.open_browser, "Ctrl+B")
        self.a_inspect = A("İncele", ("documentinfo", "dialog-information"), self.inspect, "Ctrl+I")
        self.a_prune = A("Durmuş konteynerleri temizle…", ("trash-empty", "edit-clear-all"),
                         self.prune_containers)
        # imaj
        self.a_pull = A("İmaj çek…", ("download", "go-down"), self.pull_image, "Ctrl+P")
        self.a_run_image = A("Bu imajdan çalıştır…", ("media-playback-start",), self.run_from_image)
        self.a_rmi = A("İmajı kaldır", ("edit-delete",), self.remove_images)
        self.a_prune_img = A("Sahipsiz imajları temizle…", ("trash-empty",), self.prune_images)
        # hazır ayar
        self.a_p_run = A("Çalıştır", ("media-playback-start",), self.run_preset)
        self.a_p_new = A("Yeni hazır ayar…", ("list-add",), self.new_preset)
        self.a_p_edit = A("Düzenle…", ("document-edit", "edit-rename"), self.edit_preset)
        self.a_p_del = A("Sil", ("edit-delete",), self.delete_preset)

        self.a_quit = A("Çık", ("application-exit",), self.close, QKeySequence.Quit)
        self.a_quit.setMenuRole(QAction.QuitRole)  # macOS: uygulama menüsüne taşınır
        self.a_about = A(f"{APP_NAME} hakkında", ("help-about",), self.about)
        self.a_about.setMenuRole(QAction.AboutRole)
        self.container_actions = [self.a_start, self.a_stop, self.a_restart, self.a_pause,
                                  self.a_remove, self.a_logs, self.a_shell, self.a_browser,
                                  self.a_inspect]

    def _build_toolbar_and_menus(self):
        tb = QToolBar("Ana araç çubuğu", objectName="mainToolBar")
        if IS_MAC:  # macOS'ta yerel düzen: küçük ikon, altında yazı
            tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            tb.setIconSize(QSize(20, 20))
        else:
            tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        tb.setMovable(False)
        self.addToolBar(tb)
        for a in (self.a_run, None, self.a_start, self.a_stop, self.a_restart, None,
                  self.a_logs, self.a_shell, self.a_browser, None, self.a_remove, None,
                  self.a_pull, self.a_refresh):
            tb.addSeparator() if a is None else tb.addAction(a)
        # Uzun etiketler araç çubuğunu kalabalıklaştırmasın: bazıları yalnızca ikon
        for a in (self.a_restart, self.a_remove, self.a_refresh, self.a_browser):
            btn = tb.widgetForAction(a)
            if btn:
                btn.setToolButtonStyle(Qt.ToolButtonIconOnly)

        mb = self.menuBar()
        m = mb.addMenu("&Dosya")
        m.addAction(self.a_run)
        m.addAction(self.a_pull)
        m.addSeparator()
        m.addAction(self.a_quit)
        m = mb.addMenu("&Konteyner")
        for a in self.container_actions:
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.a_prune)
        m = mb.addMenu("&İmaj")
        for a in (self.a_pull, self.a_run_image, self.a_rmi, None, self.a_prune_img):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu("&Hazır Ayarlar")
        for a in (self.a_p_run, self.a_p_new, self.a_p_edit, self.a_p_del):
            m.addAction(a)
        m = mb.addMenu("&Görünüm")
        m.addAction(self.a_refresh)
        m = mb.addMenu("&Yardım")
        m.addAction(self.a_about)

    def about(self):
        QMessageBox.about(
            self, f"{APP_NAME} hakkında",
            f"<h3>{APP_NAME} {VERSION}</h3>"
            "<p>Docker konteynerlerini, imajlarını ve hazır çalıştırma ayarlarını "
            "yöneten hafif bir masaüstü uygulaması.</p>"
            f"<p>docker: <code>{DOCKER}</code><br>"
            f"Hazır ayarlar: <code>{presets_file()}</code></p>")

    # -- yardımcılar ------------------------------------------------------ #
    def _error(self, title: str, err: str):
        QMessageBox.warning(self, title, err.strip() or "Bilinmeyen hata")

    def _selected_containers(self) -> list[QTreeWidgetItem]:
        items = []
        for it in self.ctree.selectedItems():
            if it.data(0, ID_ROLE):
                items.append(it)
            else:  # compose grubu seçildiyse içindekiler
                items += [it.child(i) for i in range(it.childCount())]
        seen, out = set(), []
        for it in items:
            if it.data(0, ID_ROLE) not in seen:
                seen.add(it.data(0, ID_ROLE))
                out.append(it)
        return out

    def _current_container(self) -> QTreeWidgetItem | None:
        sel = self._selected_containers()
        return sel[0] if sel else None

    def _update_actions(self):
        sel = self._selected_containers()
        states = {it.data(0, STATE_ROLE) for it in sel}
        any_sel = bool(sel)
        running = "running" in states
        self.a_start.setEnabled(any_sel and bool(states - {"running"}))
        self.a_stop.setEnabled(running or "paused" in states or "restarting" in states)
        self.a_restart.setEnabled(any_sel)
        self.a_pause.setEnabled(len(sel) == 1 and states & {"running", "paused"} != set())
        self.a_remove.setEnabled(any_sel)
        self.a_logs.setEnabled(len(sel) == 1)
        self.a_inspect.setEnabled(len(sel) == 1)
        self.a_shell.setEnabled(len(sel) == 1 and running)
        self.a_browser.setEnabled(len(sel) == 1 and running and bool(sel[0].data(0, PORTS_ROLE)))
        img_sel = bool(self.itree.selectedItems())
        self.a_rmi.setEnabled(img_sel)
        self.a_run_image.setEnabled(len(self.itree.selectedItems()) == 1)
        p_sel = self.plist.currentItem() is not None and bool(self.plist.selectedItems())
        for a in (self.a_p_run, self.a_p_edit, self.a_p_del):
            a.setEnabled(p_sel)
        # Delete kısayolu sekmeye göre davransın
        tab = self.tabs.currentIndex()
        self.a_remove.setShortcut(QKeySequence.Delete if tab == 0 else QKeySequence())
        self.a_rmi.setShortcut(QKeySequence.Delete if tab == 1 else QKeySequence())
        self.a_p_del.setShortcut(QKeySequence.Delete if tab == 2 else QKeySequence())

    # -- docker events ---------------------------------------------------- #
    def _start_events(self):
        self.events = QProcess(self)
        self.events.readyReadStandardOutput.connect(self._on_event)
        self.events.finished.connect(lambda *_: QTimer.singleShot(5000, self._restart_events))
        self.events.errorOccurred.connect(
            lambda e: e == QProcess.FailedToStart and QTimer.singleShot(5000, self._restart_events))
        self.events.start(DOCKER, ["events", "--format", "{{.Type}} {{.Action}}"])

    def _restart_events(self):
        if self.events.state() == QProcess.NotRunning:
            self.events.start(DOCKER, ["events", "--format", "{{.Type}} {{.Action}}"])
            self.refresh()

    def _on_event(self):
        data = bytes(self.events.readAllStandardOutput()).decode(errors="replace")
        # exec_* ve health olayları çok sık gelir, listeyi değiştirmez
        if any(not re.search(r"exec_|health_status", line) for line in data.splitlines() if line):
            self._refresh_timer.start()

    # -- yenileme --------------------------------------------------------- #
    def refresh(self):
        args = ["ps", "--format", "{{json .}}"]
        if self.show_all.isChecked():
            args.insert(1, "-a")
        self.docker.json_lines(args, self._fill_containers)
        self.docker.json_lines(["images", "--format", "{{json .}}"], self._fill_images)

    def _on_show_all(self, on):
        self.settings.setValue("showAll", on)
        self.refresh()

    def _fill_containers(self, ok, rows, err):
        if not ok:
            self.statusBar().showMessage("Docker'a ulaşılamadı: " + err.strip().splitlines()[-1]
                                         if err.strip() else "Docker'a ulaşılamadı")
            return
        selected = {it.data(0, ID_ROLE) for it in self._selected_containers()}
        expanded = {self.ctree.topLevelItem(i).text(0) for i in range(self.ctree.topLevelItemCount())
                    if self.ctree.topLevelItem(i).isExpanded()}
        first_fill = self.ctree.topLevelItemCount() == 0
        scroll = self.ctree.verticalScrollBar().value()

        self.ctree.setSortingEnabled(False)
        self.ctree.clear()
        groups: dict[str, QTreeWidgetItem] = {}
        running_count = 0
        for r in rows:
            state = r.get("State", "")
            running_count += state == "running"
            labels = parse_labels(r.get("Labels", ""))
            project = labels.get(COMPOSE_LABEL)
            it = QTreeWidgetItem([r.get("Names", ""), r.get("Status", ""), r.get("Image", ""),
                                  compact_ports(r.get("Ports", "")), r.get("RunningFor", ""),
                                  r.get("ID", "")])
            it.setData(0, ID_ROLE, r.get("ID"))
            it.setData(0, STATE_ROLE, state)
            it.setData(0, PORTS_ROLE, published_host_ports(r.get("Ports", "")))
            it.setIcon(0, self._state_icon(state))
            it.setToolTip(1, f"Durum: {state}")
            if state != "running":
                for c in range(it.columnCount()):
                    it.setForeground(c, self.palette().placeholderText())
            if project:
                g = groups.get(project)
                if g is None:
                    g = QTreeWidgetItem([project])
                    g.setIcon(0, icon("folder-docker", "folder-cloud", "folder"))
                    self.ctree.addTopLevelItem(g)
                    groups[project] = g
                g.addChild(it)
            else:
                self.ctree.addTopLevelItem(it)
            if r.get("ID") in selected:
                it.setSelected(True)
        for name, g in groups.items():
            n = g.childCount()
            up = sum(g.child(i).data(0, STATE_ROLE) == "running" for i in range(n))
            g.setText(1, f"compose · {up}/{n} çalışıyor")
            g.setExpanded(first_fill or name in expanded)
        self.ctree.setSortingEnabled(True)
        self.ctree.verticalScrollBar().setValue(scroll)
        self._apply_filter(self.filter.text())
        self._update_actions()
        self.tabs.setTabText(0, f"Konteynerler ({running_count}/{len(rows)})")
        self.statusBar().showMessage(f"{running_count} çalışan, toplam {len(rows)} konteyner", 4000)

    def _state_icon(self, state: str) -> QIcon:
        return {
            "running": icon("media-playback-start", "emblem-success"),
            "paused": icon("media-playback-pause"),
            "restarting": icon("view-refresh"),
            "created": icon("document-new"),
            "dead": icon("dialog-error"),
        }.get(state, icon("media-playback-stopped", "media-playback-stop"))

    def _apply_filter(self, text: str):
        text = text.lower().strip()

        def match(it):
            return not text or text in it.text(0).lower() or text in it.text(2).lower()

        for i in range(self.ctree.topLevelItemCount()):
            top = self.ctree.topLevelItem(i)
            if top.data(0, ID_ROLE):
                top.setHidden(not match(top))
            else:
                group_match = text and text in top.text(0).lower()
                visible = 0
                for j in range(top.childCount()):
                    ch = top.child(j)
                    show = bool(group_match) or match(ch)
                    ch.setHidden(not show)
                    visible += show
                top.setHidden(visible == 0)

    def _fill_images(self, ok, rows, _err):
        if not ok:
            return
        selected = {it.data(0, ID_ROLE) for it in self.itree.selectedItems()}
        self.itree.setSortingEnabled(False)
        self.itree.clear()
        names = []
        for r in rows:
            repo, tag = r.get("Repository", ""), r.get("Tag", "")
            ref = r.get("ID") if repo == "<none>" else (repo if tag in ("", "<none>") else f"{repo}:{tag}")
            if repo != "<none>":
                names.append(f"{repo}:{tag}" if tag not in ("", "<none>") else repo)
            used = r.get("Containers", "")
            it = QTreeWidgetItem([repo, tag, r.get("Size", ""), r.get("CreatedSince", ""),
                                  "" if used in ("N/A", "0") else used, r.get("ID", "")])
            it.setData(0, ID_ROLE, ref)
            it.setIcon(0, icon("package-x-generic", "application-x-archive"))
            self.itree.addTopLevelItem(it)
            if ref in selected:
                it.setSelected(True)
        self.itree.setSortingEnabled(True)
        self.image_names = sorted(set(names))
        self.tabs.setTabText(1, f"İmajlar ({len(rows)})")
        self._update_actions()

    # -- konteyner işlemleri ---------------------------------------------- #
    def _docker_action(self, args: list[str], busy: str, done_msg: str):
        self.statusBar().showMessage(busy)
        QApplication.setOverrideCursor(Qt.BusyCursor)

        def done(ok, _out, err):
            QApplication.restoreOverrideCursor()
            if ok:
                self.statusBar().showMessage(done_msg, 4000)
            else:
                self.statusBar().clearMessage()
                self._error("Docker hatası", err)
            self.refresh()
        self.docker.run(args, done)

    def cmd_selected(self, verb: str):
        sel = self._selected_containers()
        if not sel:
            return
        names = ", ".join(it.text(0) for it in sel)
        verbs = {"start": ("Başlatılıyor", "başlatıldı"), "stop": ("Durduruluyor", "durduruldu"),
                 "restart": ("Yeniden başlatılıyor", "yeniden başlatıldı")}
        busy, done = verbs[verb]
        self._docker_action([verb, *[it.data(0, ID_ROLE) for it in sel]],
                            f"{busy}: {names}…", f"{names} {done}")

    def toggle_pause(self):
        it = self._current_container()
        if not it:
            return
        verb = "unpause" if it.data(0, STATE_ROLE) == "paused" else "pause"
        self._docker_action([verb, it.data(0, ID_ROLE)], f"{it.text(0)}…",
                            f"{it.text(0)} {'sürdürüldü' if verb == 'unpause' else 'duraklatıldı'}")

    def remove_containers(self):
        sel = self._selected_containers()
        if not sel:
            return
        running = [it.text(0) for it in sel if it.data(0, STATE_ROLE) == "running"]
        text = "Şu konteynerler kaldırılsın mı?\n\n" + "\n".join(f"• {it.text(0)}" for it in sel)
        if running:
            text += "\n\nÇalışan konteynerler önce zorla durdurulacak."
        if not ask(self, "Konteynerleri kaldır", text):
            return
        self._docker_action(["rm", "-f", *[it.data(0, ID_ROLE) for it in sel]],
                            "Kaldırılıyor…", f"{len(sel)} konteyner kaldırıldı")

    def prune_containers(self):
        if ask(self, "Temizle",
               "Durmuş tüm konteynerler kaldırılsın mı? (docker container prune)"):
            self._docker_action(["container", "prune", "-f"], "Temizleniyor…", "Temizlendi")

    def _open_output(self, title: str, args: list[str], on_finished=None, follow=True):
        dlg = OutputDialog(title, args, self, on_finished, follow)
        dlg.setWindowIcon(icon("text-x-log", "utilities-terminal"))
        dlg.show()

    def logs(self):
        it = self._current_container()
        if it:
            self._open_output(f"Günlükler: {it.text(0)}",
                              ["logs", "-f", "--tail", "1000", it.data(0, ID_ROLE)])

    def inspect(self):
        it = self._current_container()
        if it:
            self._open_output(f"İncele: {it.text(0)}", ["inspect", it.data(0, ID_ROLE)],
                              follow=False)

    def shell(self):
        it = self._current_container()
        if not it:
            return
        cmd = ["docker", "exec", "-it", it.data(0, ID_ROLE), "sh", "-c",
               "if command -v bash >/dev/null 2>&1; then exec bash; else exec sh; fi"]
        self._in_terminal(cmd)

    def _in_terminal(self, cmd: list[str]):
        if cmd and cmd[0] == "docker":
            cmd = [DOCKER, *cmd[1:]]
        err = open_in_terminal(cmd)
        if err:
            self._error("Terminal açılamadı", f"{err}\n\n{shlex.join(cmd)}")

    def open_browser(self):
        it = self._current_container()
        if not it:
            return
        ports = it.data(0, PORTS_ROLE) or []
        if not ports:
            return
        port = ports[0]
        if len(ports) > 1:
            port, ok = QInputDialog.getItem(self, "Port seç", "Hangi port açılsın?", ports, 0, False)
            if not ok:
                return
        QDesktopServices.openUrl(QUrl(f"http://localhost:{port}"))

    def _container_menu(self, pos):
        if not self.ctree.itemAt(pos):
            return
        m = QMenu(self)
        for a in (self.a_start, self.a_stop, self.a_restart, self.a_pause, None,
                  self.a_logs, self.a_shell, self.a_browser, self.a_inspect, None, self.a_remove):
            m.addSeparator() if a is None else m.addAction(a)
        it = self._current_container()
        if it:
            m.addSeparator()
            m.addAction(icon("edit-copy"), "Adı kopyala",
                        lambda: QApplication.clipboard().setText(it.text(0)))
            m.addAction(icon("edit-copy"), "ID kopyala",
                        lambda: QApplication.clipboard().setText(it.data(0, ID_ROLE)))
        m.exec(self.ctree.viewport().mapToGlobal(pos))

    # -- run -------------------------------------------------------------- #
    def new_run(self, preset: dict | None = None):
        dlg = RunDialog(self.image_names, preset, self)
        if dlg.exec() != QDialog.Accepted:
            return
        p = dlg.preset()
        if dlg.action == "save":
            self._upsert_preset(p)
            self.tabs.setCurrentIndex(2)
        else:
            self.execute_run(p)

    def execute_run(self, p: dict, retried=False):
        args = build_run_args(p)
        if p.get("mode") == "terminal":
            self._in_terminal(["docker", *args])
            self.statusBar().showMessage("Terminalde başlatıldı", 4000)
            return
        self.statusBar().showMessage(f"Başlatılıyor: {p.get('image')}…")
        QApplication.setOverrideCursor(Qt.BusyCursor)

        def done(ok, out, err):
            QApplication.restoreOverrideCursor()
            self.refresh()
            if ok:
                self.statusBar().showMessage(f"Başlatıldı: {p.get('name') or out.strip()[:12]}", 5000)
                self.tabs.setCurrentIndex(0)
                return
            self.statusBar().clearMessage()
            if p.get("name") and "is already in use" in err and not retried:
                if ask(
                        self, "Ad kullanımda",
                        f"“{p['name']}” adında bir konteyner zaten var.\n\n"
                        "Eskisi kaldırılıp yenisi oluşturulsun mu?"):
                    self.docker.run(["rm", "-f", p["name"]],
                                    lambda ok2, _o, e2: self.execute_run(p, True) if ok2
                                    else self._error("Kaldırılamadı", e2))
                return
            self._error("Çalıştırılamadı", err)
        self.docker.run(args, done)

    # -- imajlar ---------------------------------------------------------- #
    def pull_image(self):
        name, ok = QInputDialog.getText(self, "İmaj çek", "İmaj adı (ör. nginx:alpine):")
        name = name.strip()
        if ok and name:
            self._open_output(f"Çekiliyor: {name}", ["pull", name], lambda _c: self.refresh())

    def run_from_image(self):
        sel = self.itree.selectedItems()
        if sel:
            ref = sel[0].data(0, ID_ROLE)
            self.new_run({"image": ref})

    def remove_images(self):
        sel = self.itree.selectedItems()
        if not sel:
            return
        refs = [it.data(0, ID_ROLE) for it in sel]
        if not ask(self, "İmajları kaldır",
                       "Şu imajlar kaldırılsın mı?\n\n" + "\n".join(f"• {r}" for r in refs)):
            return
        self._docker_action(["rmi", *refs], "İmajlar kaldırılıyor…", f"{len(refs)} imaj kaldırıldı")

    def prune_images(self):
        if ask(self, "Temizle", "Etiketsiz (dangling) imajlar kaldırılsın mı?"):
            self._docker_action(["image", "prune", "-f"], "Temizleniyor…", "İmajlar temizlendi")

    def _image_menu(self, pos):
        if not self.itree.itemAt(pos):
            return
        m = QMenu(self)
        m.addAction(self.a_run_image)
        m.addAction(self.a_rmi)
        m.exec(self.itree.viewport().mapToGlobal(pos))

    # -- hazır ayarlar ---------------------------------------------------- #
    def _load_presets(self) -> list[dict]:
        try:
            data = json.loads(presets_file().read_text(encoding="utf-8"))
            return [p for p in data if isinstance(p, dict) and p.get("image")]
        except (OSError, json.JSONDecodeError):
            return []

    def _save_presets(self):
        target = presets_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.presets, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)

    def _fill_presets(self):
        self.plist.clear()
        for i, p in enumerate(self.presets):
            it = QListWidgetItem(icon("media-playback-start"),
                                 f"{p.get('label') or p['image']}\n"
                                 f"docker {shlex.join(build_run_args(p))}")
            it.setData(ID_ROLE, i)
            it.setToolTip(f"docker {shlex.join(build_run_args(p))}")
            self.plist.addItem(it)
        if hasattr(self, "a_p_run"):
            self._update_actions()

    def _upsert_preset(self, p: dict, index: int | None = None):
        if index is None:
            index = next((i for i, q in enumerate(self.presets) if q.get("label") == p["label"]), None)
        if index is None:
            self.presets.append(p)
        else:
            self.presets[index] = p
        self._save_presets()
        self._fill_presets()
        self.statusBar().showMessage(f"Hazır ayar kaydedildi: {p['label']}", 4000)

    def _current_preset_index(self) -> int | None:
        it = self.plist.currentItem()
        return it.data(ID_ROLE) if it and it.isSelected() else None

    def run_preset(self):
        i = self._current_preset_index()
        if i is not None:
            self.execute_run(self.presets[i])

    def new_preset(self):
        self.new_run()

    def edit_preset(self):
        i = self._current_preset_index()
        if i is None:
            return
        dlg = RunDialog(self.image_names, self.presets[i], self)
        if dlg.exec() != QDialog.Accepted:
            return
        p = dlg.preset()
        if not p["label"]:
            p["label"] = self.presets[i].get("label") or p["image"]
        self._upsert_preset(p, i)
        if dlg.action == "run":
            self.execute_run(p)

    def delete_preset(self):
        i = self._current_preset_index()
        if i is None:
            return
        label = self.presets[i].get("label") or self.presets[i]["image"]
        if ask(self, "Hazır ayarı sil", f"“{label}” silinsin mi?"):
            del self.presets[i]
            self._save_presets()
            self._fill_presets()

    def _preset_menu(self, pos):
        if not self.plist.itemAt(pos):
            m = QMenu(self)
            m.addAction(self.a_p_new)
        else:
            m = QMenu(self)
            for a in (self.a_p_run, self.a_p_edit, None, self.a_p_del):
                m.addSeparator() if a is None else m.addAction(a)
        m.exec(self.plist.viewport().mapToGlobal(pos))

    # -- kapanış ---------------------------------------------------------- #
    def closeEvent(self, ev):
        if not getattr(self, "self_test", False):
            self.settings.setValue("geometry", self.saveGeometry())
        self.docker.shutdown()
        self.events.blockSignals(True)
        self.events.kill()
        self.events.waitForFinished(1000)
        super().closeEvent(ev)


def self_test(app: QApplication) -> int:
    """Paketin ve arayüzün ayağa kalktığını doğrular (CI için). Docker gerekmez.

    KONTEYNER_SELFTEST_DIR verilirse ekran görüntüleri ve rapor oraya yazılır.
    """
    out_dir = os.environ.get("KONTEYNER_SELFTEST_DIR")
    lines, failures = [], []

    def check(cond, msg):
        (lines if cond else failures).append(("OK   " if cond else "FAIL ") + msg)

    check(ICON_DIR.is_dir(), f"ikon klasörü: {ICON_DIR}")
    check(not app.windowIcon().isNull(), "uygulama ikonu")
    check(build_run_args({"image": "nginx", "name": "w", "ports": "8080:80", "mode": "detach"})
          == ["run", "-d", "--name", "w", "-p", "8080:80", "nginx"], "build_run_args")
    check(published_host_ports("0.0.0.0:8080->80/tcp, :::8080->80/tcp") == ["8080"],
          "published_host_ports")
    win = MainWindow()
    win.self_test = True  # kapanışta kullanıcının pencere ayarlarına dokunma
    win.show()
    for _ in range(10):
        app.processEvents()
    missing = [a.text() for name, a in vars(win).items()
               if name.startswith("a_") and isinstance(a, QAction) and a.icon().isNull()]
    check(not missing, "tüm eylemlerin ikonu var" + (f" (eksik: {missing})" if missing else ""))
    lines.append(f"INFO platform={QApplication.platformName()} stil={app.style().name()} "
                 f"qt={QLibraryInfo.version().toString()} docker={DOCKER}")
    if out_dir:
        d = Path(out_dir)
        d.mkdir(parents=True, exist_ok=True)
        win.grab().save(str(d / "ana-pencere.png"))
        dlg = RunDialog(["nginx:alpine"], {"label": "Örnek", "image": "nginx:alpine",
                                           "name": "web", "ports": "8080:80"}, win)
        dlg.show()
        for _ in range(10):
            app.processEvents()
        dlg.grab().save(str(d / "calistir.png"))
        dlg.close()
    win.close()
    report = "\n".join(lines + failures)
    if sys.stdout:  # pencereli PyInstaller paketinde stdout yok
        print(report, flush=True)
    if out_dir:
        (Path(out_dir) / "rapor.txt").write_text(report + "\n", encoding="utf-8")
    return 1 if failures else 0


def main():
    global DOCKER
    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setOrganizationName(APP_ID)
    app.setDesktopFileName(APP_ID)  # Wayland app_id → görev çubuğu ikonu ve gruplama
    # Arayüz Türkçe; Qt'nin kendi metinleri (İptal, Evet/Hayır…) de Türkçe olsun
    qt_tr = QTranslator(app)
    if qt_tr.load(QLocale(QLocale.Turkish, QLocale.Turkey), "qtbase", "_",
                  QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(qt_tr)
    app_icon = icon("konteyner") if IS_LINUX else QIcon()
    if app_icon.isNull() and (RES_DIR / "konteyner.svg").exists():
        app_icon = QIcon(str(RES_DIR / "konteyner.svg"))
    app.setWindowIcon(app_icon)

    found = find_docker()
    if found:
        DOCKER = found
        # docker'ın yanındaki yardımcılar (credential helper vb.) da bulunabilsin
        os.environ["PATH"] = os.pathsep.join([str(Path(found).parent),
                                              os.environ.get("PATH", "")])
    if "--self-test" in sys.argv[1:]:
        return self_test(app)
    if not found:
        QMessageBox.critical(None, APP_NAME, "docker komutu bulunamadı.\n\n"
                             "Docker Desktop, OrbStack ya da Docker Engine kurulu olmalı.")
        return 1
    win = MainWindow()
    win.show()
    if "--run" in sys.argv[1:]:
        QTimer.singleShot(0, win.new_run)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
