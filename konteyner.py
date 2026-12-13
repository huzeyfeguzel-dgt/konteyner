#!/usr/bin/env python3
"""Konteyner: hafif, yerel görünümlü Docker yöneticisi (Linux/KDE, macOS, Windows).

Docker CLI'yı QProcess ile asenkron çağırır. Arayüz Qt Widgets olduğu için her
platformda o platformun stilini alır: Plasma'da Breeze, Windows 11'de Fluent,
macOS'ta Aqua. İkonlar Linux'ta sistem temasından, bulunamazsa uygulamayla
gelen tek renkli SVG setinden gelir.
"""
from __future__ import annotations

import html
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import (QLibraryInfo, QLocale, QObject, QProcess, QSettings, QSize,
                            QPointF, QStandardPaths, Qt, QTimer, QTranslator, QUrl, Signal)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFontDatabase, QIcon,
                           QKeySequence, QPainter, QPalette, QPixmap, QTextCursor)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QStackedWidget, QTabWidget, QToolBar, QToolButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget)

APP_ID = "konteyner"
APP_NAME = "Konteyner"
VERSION = "0.2.0"
IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"
IS_LINUX = not (IS_MAC or IS_WIN)
# PyInstaller paketinde veriler _MEIPASS altında; kaynaktan çalışırken betiğin yanında
RES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ICON_DIR = RES_DIR / "icons"
DOCKER = "docker"  # main() içinde tam yola çözülür ("docker" yoksa podman'a düşer)
IS_PODMAN = False  # main() içinde, bulunan CLI podman ise True olur
COMPOSE_LABELS = ("com.docker.compose.project", "io.podman.compose.project")
ID_ROLE = Qt.UserRole
STATE_ROLE = Qt.UserRole + 1
PORTS_ROLE = Qt.UserRole + 2
GROUP_ROLE = Qt.UserRole + 3
STATE_TEXT = {"running": "Çalışıyor", "exited": "Durdu", "paused": "Duraklatıldı",
              "created": "Oluşturuldu", "restarting": "Yeniden başlıyor",
              "removing": "Kaldırılıyor", "dead": "Ölü", "stopped": "Durdu"}
ACTIVE_STATES = ("running", "paused", "restarting")


STATE_COLORS = {"running": "#2da44e", "paused": "#d4a72c", "restarting": "#d4a72c",
                "dead": "#cf222e"}
STOPPED_COLOR = "#8c959f"
_dot_cache: dict[str, QIcon] = {}


def state_dot(state: str) -> QIcon:
    """Docker Desktop'taki gibi durum rengini gösteren küçük nokta ikonu."""
    color = STATE_COLORS.get(state, STOPPED_COLOR)
    if color not in _dot_cache:
        ic = QIcon()
        for size in (16, 32):
            pm = QPixmap(size, size)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            r = size * 0.28
            p.drawEllipse(QPointF(size / 2, size / 2), r, r)
            p.end()
            ic.addPixmap(pm)
        _dot_cache[color] = ic
    return _dot_cache[color]


def dim_color(widget: QWidget) -> str:
    """Soluk yazı rengi (rich text için opak hex)."""
    pal = widget.palette()
    a, b = pal.color(QPalette.WindowText), pal.color(QPalette.Window)
    mix = lambda x, y: round(x * 0.55 + y * 0.45)
    return QColor(mix(a.red(), b.red()), mix(a.green(), b.green()),
                  mix(a.blue(), b.blue())).name()


def state_text(state: str, exit_code=None) -> str:
    text = STATE_TEXT.get(state, state)
    return f"{text} ({exit_code})" if state == "exited" and exit_code is not None else text


def exit_code_from_status(status: str):
    """'Exited (137) 2 hours ago' → 137"""
    m = re.search(r"\((-?\d+)\)", status)
    return int(m.group(1)) if m else None


def fmt_time(stamp: str) -> str:
    """Docker'ın UTC zaman damgasını yerel saate çevirir; boş tarih için ''."""
    if not stamp or stamp.startswith("0001-"):
        return ""
    try:
        dt = datetime.fromisoformat(stamp[:19]).replace(tzinfo=timezone.utc).astimezone()
    except ValueError:
        return stamp
    return dt.strftime("%d.%m.%Y %H:%M:%S")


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
    """docker CLI'yı, yoksa podman'ı bulur. macOS'ta Finder'dan açılan uygulamalar
    kabuğun PATH'ini görmediği için bilinen kurulum yerlerine de bakılır."""
    return _find_cli("docker") or _find_cli("podman")


def _find_cli(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    home = Path.home()
    if name == "podman":
        exe = ".exe" if IS_WIN else ""
        cands = ["/usr/bin/podman", "/usr/local/bin/podman", "/opt/homebrew/bin/podman",
                 "/home/linuxbrew/.linuxbrew/bin/podman", home / ".linuxbrew/bin/podman",
                 "/opt/podman/bin/podman",
                 Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / f"RedHat/Podman/podman{exe}"]
        return next((str(c) for c in cands if Path(c).is_file() and os.access(c, os.X_OK)), None)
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


def _is_podman(exe: str) -> bool:
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "podman" in out.lower()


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


# --------------------------------------------------------------------------- #
# Docker / Podman çıktı farklarını gideren normalleştirme
# --------------------------------------------------------------------------- #
def _ago(ts) -> str:
    """Epoch saniyesi ya da ISO metninden 'N minutes ago' (docker'ın biçimi)."""
    try:
        if isinstance(ts, (int, float)):
            dt = datetime.fromtimestamp(ts, timezone.utc)
        else:
            dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return ""
    secs = int((datetime.now(timezone.utc) - dt).total_seconds())
    if secs < 0 or dt.year < 1971:
        return ""
    for unit, n in (("year", 31536000), ("month", 2592000), ("day", 86400),
                    ("hour", 3600), ("minute", 60)):
        if secs >= n:
            v = secs // n
            return f"{v} {unit}{'s' if v != 1 else ''} ago"
    return "Less than a minute ago" if secs < 60 else ""


def _human_size(n) -> str:
    if not isinstance(n, (int, float)):
        return str(n or "")
    n = float(n)
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.3g}{unit}"
        n /= 1000
    return ""


def _podman_ports(ports) -> str:
    out = []
    for p in ports or []:
        cp, hp = p.get("container_port"), p.get("host_port")
        n, proto = p.get("range") or 1, p.get("protocol", "tcp")
        c = f"{cp}-{cp + n - 1}" if n > 1 else f"{cp}"
        if hp:
            h = f"{hp}-{hp + n - 1}" if n > 1 else f"{hp}"
            out.append(f"{p.get('host_ip') or '0.0.0.0'}:{h}->{c}/{proto}")
        else:
            out.append(f"{c}/{proto}")
    return ", ".join(out)


def norm_container(r: dict) -> dict:
    """`ps --format {{json .}}` satırını docker'ın alan adlarına çevirir (podman dahil)."""
    if isinstance(r.get("Names"), str) and isinstance(r.get("Ports", ""), str):
        return r  # docker
    names = r.get("Names")
    state = r.get("State", "")
    status = r.get("Status") or ""
    if not status:
        status = f"Exited ({r.get('ExitCode', 0)})" if state in ("exited", "stopped") \
            else state.capitalize()
    return {
        "ID": (r.get("ID") or r.get("Id") or "")[:12],
        "Names": ", ".join(names) if isinstance(names, list) else (names or ""),
        "Image": r.get("Image", ""),
        "State": state,
        "Status": status,
        "Labels": r.get("Labels") or {},
        "Ports": r["Ports"] if isinstance(r.get("Ports"), str) else _podman_ports(r.get("Ports")),
        "RunningFor": r.get("RunningFor") or _ago(r.get("Created", "")),
    }


def norm_image(r: dict) -> dict:
    """`images --format {{json .}}` satırını docker'ın alan adlarına çevirir (podman dahil)."""
    if "Repository" in r:
        return r  # docker
    cid = r.get("ID") or r.get("Id") or ""
    used = r.get("Containers")
    return {
        "Repository": r.get("repository") or "<none>",
        "Tag": r.get("tag") or "<none>",
        "ID": cid.removeprefix("sha256:")[:12],
        "Size": _human_size(r.get("Size")),
        "CreatedSince": _ago(r.get("Created", "")),
        "Containers": "" if used is None else str(used),
    }



def EVENTS_ARGS() -> list[str]:
    # podman'ın olay nesnesinde .Action yok, aynı bilgi .Status alanında
    return ["events", "--format", "{{.Type}} {{.%s}}" % ("Status" if IS_PODMAN else "Action")]


def tool_button(action: QAction, text=True) -> QToolButton:
    """Eyleme bağlı, kenarlıksız düğme."""
    b = QToolButton(autoRaise=True)
    b.setDefaultAction(action)
    b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if text else Qt.ToolButtonIconOnly)
    return b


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


def parse_labels(labels) -> dict[str, str]:
    if isinstance(labels, dict):  # podman: etiketler nesne olarak gelir
        return labels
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
# Onay kutulu liste (Docker Desktop tarzı çoklu seçim)
# --------------------------------------------------------------------------- #
class CheckTree(QTreeWidget):
    """İlk sütunda onay kutuları olan liste.

    Onaylı öğelerin kimlikleri (ID_ROLE) liste yeniden doldurulduğunda korunur.
    Kimliği olmayan öğeler (compose grupları) altlarındakileri toplu seçer.
    """
    checkedChanged = Signal()

    def __init__(self, headers: list[str]):
        super().__init__()
        self.checked: set[str] = set()
        self.filling = False
        self.setHeaderLabels(headers)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setUniformRowHeights(True)
        self.setSortingEnabled(True)
        self.sortByColumn(0, Qt.AscendingOrder)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.header().setStretchLastSection(True)
        self.itemChanged.connect(self._changed)

    def leaves(self, visible_only=False) -> list[QTreeWidgetItem]:
        out = []

        def walk(it):
            if visible_only and it.isHidden():
                return
            if it.data(0, ID_ROLE):
                out.append(it)
            for i in range(it.childCount()):
                walk(it.child(i))
        for i in range(self.topLevelItemCount()):
            walk(self.topLevelItem(i))
        return out

    def checked_items(self) -> list[QTreeWidgetItem]:
        return [it for it in self.leaves() if it.data(0, ID_ROLE) in self.checked]

    def prepare(self, it: QTreeWidgetItem, group=False):
        """Öğeyi onaylanabilir yapar; önceki onay durumunu geri yükler."""
        flags = it.flags() | Qt.ItemIsUserCheckable
        if group:
            flags |= Qt.ItemIsAutoTristate
        it.setFlags(flags)
        on = not group and it.data(0, ID_ROLE) in self.checked
        it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)

    def begin_fill(self):
        self.filling = True
        self.setSortingEnabled(False)
        self.clear()

    def end_fill(self):
        self.setSortingEnabled(True)
        self.checked &= {it.data(0, ID_ROLE) for it in self.leaves()}
        self.filling = False
        self.checkedChanged.emit()

    def set_all(self, on: bool, visible_only=True):
        self.filling = True
        for it in self.leaves(visible_only):
            it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self.filling = False
        self._changed(None, 0)

    def _changed(self, _it, col):
        if self.filling or col != 0:
            return
        new = {it.data(0, ID_ROLE) for it in self.leaves() if it.checkState(0) == Qt.Checked}
        if new != self.checked:
            self.checked = new
            self.checkedChanged.emit()


class SelectAllBox(QCheckBox):
    """Listenin üstündeki 'tümünü seç' kutusu; görünür öğelere göre üç durumlu."""

    def __init__(self, tree: CheckTree):
        super().__init__()
        self.tree = tree
        self.setTristate(True)
        self.setToolTip("Tümünü seç")
        self.clicked.connect(self._clicked)
        tree.checkedChanged.connect(self.sync)

    def _clicked(self):
        vis = self.tree.leaves(visible_only=True)
        all_on = bool(vis) and all(it.data(0, ID_ROLE) in self.tree.checked for it in vis)
        self.tree.set_all(not all_on)
        self.sync()

    def sync(self):
        vis = self.tree.leaves(visible_only=True)
        n = sum(it.data(0, ID_ROLE) in self.tree.checked for it in vis)
        self.setCheckState(Qt.Unchecked if n == 0 else
                           Qt.Checked if n == len(vis) else Qt.PartiallyChecked)


# --------------------------------------------------------------------------- #
# Konteyner ayrıntı paneli
# --------------------------------------------------------------------------- #
class ElidedLabel(QLabel):
    """Sığmayan düz metni '…' ile kısaltan etiket.

    En küçük genişliği metnin uzunluğuna bağlı değildir; böylece uzun bir konteyner
    ya da imaj adı ayrıntı panelini genişlemeye zorlamaz. Tam metin ipucunda görünür.
    """

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text: str):
        self._full = text
        self.setToolTip(text)
        self._elide()

    def text(self) -> str:
        return self._full

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._elide()

    def _elide(self):
        super().setText(self.fontMetrics().elidedText(self._full, Qt.ElideRight,
                                                      max(self.width(), 0)))


class ContainerDetails(QWidget):
    """Seçili konteynerin özeti, canlı günlükleri ve ham inspect çıktısı."""
    requested = Signal(str)  # start | stop | restart | remove | shell | browser | logs_window
    TAB_INFO, TAB_LOGS, TAB_RAW = range(3)

    def __init__(self, docker: Docker, parent=None):
        super().__init__(parent)
        self.docker = docker
        self.cid: str | None = None
        self._log_cid: str | None = None
        self._running = False
        self._toggle_verb = "start"
        self.log_proc: QProcess | None = None

        self.title = ElidedLabel()
        f = self.title.font()
        f.setPointSizeF(f.pointSizeF() * 1.3)
        f.setBold(True)
        self.title.setFont(f)
        # Alt başlık: kısa durum metni + kısaltılabilir imaj adı
        self.status_label = QLabel()
        self.subtitle = ElidedLabel()
        self.subtitle.setForegroundRole(QPalette.PlaceholderText)

        def btn(verb, icons, tip):
            b = QToolButton(autoRaise=True)
            b.setIcon(icon(*icons))
            b.setToolTip(tip)
            b.setIconSize(QSize(18, 18))
            b.clicked.connect(lambda: self.requested.emit(
                self._toggle_verb if verb == "toggle" else verb))
            return b
        self.b_toggle = btn("toggle", ("media-playback-start",), "Başlat")
        self.b_restart = btn("restart", ("view-refresh", "system-reboot"), "Yeniden başlat")
        self.b_shell = btn("shell", ("utilities-terminal", "konsole"), "Terminal aç")
        self.b_browser = btn("browser", ("internet-web-browser", "applications-internet"),
                             "Tarayıcıda aç")
        self.b_remove = btn("remove", ("edit-delete", "delete"), "Kaldır")

        head = QHBoxLayout()
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addWidget(self.title)
        sub = QHBoxLayout()
        sub.setSpacing(6)
        sub.addWidget(self.status_label)
        sub.addWidget(self.subtitle, 1)
        names.addLayout(sub)
        head.addLayout(names, 1)
        for b in (self.b_toggle, self.b_restart, self.b_shell, self.b_browser, self.b_remove):
            head.addWidget(b, 0, Qt.AlignTop)

        # Genel
        self.info = QLabel()
        self.info.setTextFormat(Qt.RichText)
        self.info.setWordWrap(True)
        self.info.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.info.setOpenExternalLinks(True)
        self.info.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.info.setContentsMargins(8, 8, 8, 8)
        self.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(self.info)

        # Günlükler
        mono = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setFont(mono)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.follow = QCheckBox("Sona kaydır", checked=True)
        wrap = QCheckBox("Satır kaydır")
        wrap.toggled.connect(lambda on: self.log_view.setLineWrapMode(
            QPlainTextEdit.WidgetWidth if on else QPlainTextEdit.NoWrap))
        detach = QPushButton(icon("text-x-log", "document-preview"), "Ayrı pencerede aç")
        detach.clicked.connect(lambda: self.requested.emit("logs_window"))
        logs = QWidget()
        ll = QVBoxLayout(logs)
        ll.setContentsMargins(0, 4, 0, 0)
        ll.addWidget(self.log_view, 1)
        bar = QHBoxLayout()
        bar.addWidget(self.follow)
        bar.addWidget(wrap)
        bar.addStretch()
        bar.addWidget(detach)
        ll.addLayout(bar)

        # İncele
        self.raw = QPlainTextEdit(readOnly=True)
        self.raw.setFont(mono)
        self.raw.setLineWrapMode(QPlainTextEdit.NoWrap)

        self.tabs = QTabWidget(documentMode=True)
        self.tabs.addTab(scroll, "Genel")
        self.tabs.addTab(logs, "Günlükler")
        self.tabs.addTab(self.raw, "İncele")
        self.tabs.currentChanged.connect(lambda _i: self._sync_logs())

        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(10, 8, 6, 0)
        cl.addLayout(head)
        cl.addWidget(self.tabs, 1)

        placeholder = QLabel("Ayrıntılarını görmek için listeden bir konteyner seç.")
        placeholder.setAlignment(Qt.AlignCenter)
        placeholder.setWordWrap(True)
        placeholder.setForegroundRole(QPalette.PlaceholderText)

        self.stack = QStackedWidget()
        self.stack.addWidget(placeholder)
        self.stack.addWidget(content)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)

    # -- gösterim --------------------------------------------------------- #
    def clear(self):
        self.cid = None
        self._stop_logs()
        self._log_cid = None
        self.stack.setCurrentIndex(0)

    def show_container(self, cid: str, name: str):
        if cid != self.cid:
            self.cid = cid
            self._running = False
            self._stop_logs()
            self._log_cid = None
            self.log_view.clear()
            self.raw.clear()
            self.title.setText(name)
            self.status_label.clear()
            self.subtitle.setText("")
            self.info.clear()
            for i in (self.TAB_LOGS, self.TAB_RAW):
                self.tabs.setTabEnabled(i, True)
            self.stack.setCurrentIndex(1)
            self._sync_logs()
        self.docker.run(["inspect", cid],
                        lambda ok, out, _err, cid=cid: self._inspected(cid, ok, out))

    def show_group(self, name: str, members: list[tuple[str, str, str]]):
        """members: (ad, durum, imaj)"""
        self.clear()
        self.stack.setCurrentIndex(1)
        self.tabs.setCurrentIndex(self.TAB_INFO)
        for i in (self.TAB_LOGS, self.TAB_RAW):
            self.tabs.setTabEnabled(i, False)
        up = sum(s == "running" for _n, s, _i in members)
        self.title.setText(name)
        self.status_label.setText(f"Compose projesi · {up}/{len(members)} çalışıyor")
        self.subtitle.setText("")
        rows = "".join(
            f"<tr><td>{self._dot(s)} {html.escape(n)}</td>"
            f"<td style='color:{self._dim()}'>{html.escape(state_text(s))}</td>"
            f"<td style='color:{self._dim()}'>{html.escape(i)}</td></tr>"
            for n, s, i in sorted(members))
        self.info.setText(f"<table cellspacing=0 cellpadding=4>{rows}</table>")
        self._set_buttons(any(s in ACTIVE_STATES for _n, s, _i in members), False, group=True)

    def show_logs(self):
        if self.cid:
            self.tabs.setCurrentIndex(self.TAB_LOGS)

    def _dim(self) -> str:
        return dim_color(self)

    @staticmethod
    def _dot(state: str) -> str:
        return f"<span style='color:{STATE_COLORS.get(state, STOPPED_COLOR)}'>●</span>"

    def _set_buttons(self, active: bool, has_ports: bool, group=False):
        self._toggle_verb = "stop" if active else "start"
        self.b_toggle.setIcon(icon("media-playback-stop" if active else "media-playback-start"))
        self.b_toggle.setToolTip("Durdur" if active else "Başlat")
        self.b_shell.setVisible(not group)
        self.b_browser.setVisible(not group)
        self.b_shell.setEnabled(self._running)
        self.b_browser.setEnabled(self._running and has_ports)

    def _inspected(self, cid: str, ok: bool, out: str):
        if cid != self.cid or not ok:
            return
        try:
            d = json.loads(out)[0]
        except (json.JSONDecodeError, IndexError, TypeError):
            return
        raw = json.dumps(d, indent=2, ensure_ascii=False)
        if raw != self.raw.toPlainText():
            pos = self.raw.verticalScrollBar().value()
            self.raw.setPlainText(raw)
            self.raw.verticalScrollBar().setValue(pos)
        self._render(d)

    def _render(self, d: dict):
        e = html.escape
        dim = self._dim()
        cfg = d.get("Config") or {}
        st = d.get("State") or {}
        hc = d.get("HostConfig") or {}
        ns = d.get("NetworkSettings") or {}
        state = st.get("Status", "")
        running = state == "running"
        if running and not self._running and self._log_cid == self.cid:
            self._log_cid = None  # durmuş konteyner yeniden başladı: günlüğü yeniden bağla
        self._running = running

        self.title.setText(d.get("Name", "").lstrip("/"))
        self.status_label.setText(f"{self._dot(state)} {e(state_text(state, st.get('ExitCode')))} ·")
        self.subtitle.setText(cfg.get("Image", ""))

        rows: list[tuple[str, str]] = []

        def row(key, value):
            if value:
                rows.append((key, value))

        when = ""
        if running or state == "paused":
            when = f"başladı: {fmt_time(st.get('StartedAt', ''))}"
        elif fmt_time(st.get("FinishedAt", "")):
            when = f"durdu: {fmt_time(st.get('FinishedAt', ''))}"
        row("Durum", e(state_text(state, st.get("ExitCode")))
            + (f" <span style='color:{dim}'>· {e(when)}</span>" if when else ""))
        health = (st.get("Health") or {}).get("Status")
        row("Sağlık", e(health or ""))
        row("İmaj", e(cfg.get("Image", "")))
        row("ID", f"<code>{e(d.get('Id', '')[:12])}</code>")
        row("Oluşturulma", e(fmt_time(d.get("Created", ""))))

        ports, host_ports = [], []
        live = ns.get("Ports") or {}
        for cport, binds in sorted((live or hc.get("PortBindings") or {}).items()):
            hps = sorted({b.get("HostPort") for b in binds or [] if b.get("HostPort")}, key=int)
            for hp in hps:
                if running:
                    host_ports.append(hp)
                    ports.append(f"<a href='http://localhost:{hp}'>localhost:{hp}</a>"
                                 f" → {e(cport)}")
                else:
                    ports.append(f"{hp} → {e(cport)}")
            if not hps:
                ports.append(f"{e(cport)} <span style='color:{dim}'>(yayınlanmamış)</span>")
        row("Portlar", "<br>".join(ports))

        cmd = [*(cfg.get("Entrypoint") or []), *(cfg.get("Cmd") or [])]
        row("Komut", f"<code>{e(shlex.join(cmd))}</code>" if cmd else "")
        policy = (hc.get("RestartPolicy") or {}).get("Name") or "no"
        row("Yeniden başlatma", e(policy))
        labels = cfg.get("Labels") or {}
        proj_key = next((k for k in COMPOSE_LABELS if labels.get(k)), None)
        if proj_key:
            svc = labels.get("com.docker.compose.service") or labels.get("io.podman.compose.service", "")
            row("Compose", e(labels[proj_key]) + (f" / {e(svc)}" if svc else ""))
        nets = []
        for name, n in (ns.get("Networks") or {}).items():
            ip = (n or {}).get("IPAddress")
            nets.append(e(name) + (f" <span style='color:{dim}'>({e(ip)})</span>" if ip else ""))
        row("Ağlar", ", ".join(nets))
        mounts = []
        for m in d.get("Mounts") or []:
            src = m.get("Name") if m.get("Type") == "volume" else m.get("Source")
            ro = "" if m.get("RW", True) else f" <span style='color:{dim}'>(salt okunur)</span>"
            mounts.append(f"<code>{e(src or '')}</code> → <code>{e(m.get('Destination', ''))}</code>{ro}")
        row("Birimler", "<br>".join(mounts))
        row("Ortam", "<br>".join(f"<code>{e(v)}</code>" for v in cfg.get("Env") or []))

        body = "".join(
            f"<tr><td style='color:{dim}; white-space:nowrap; padding-right:14px'>{k}</td>"
            f"<td>{v}</td></tr>" for k, v in rows)
        self.info.setText(f"<table cellspacing=0 cellpadding=4>{body}</table>")
        self._set_buttons(state in ACTIVE_STATES, bool(host_ports))
        self._sync_logs()

    # -- günlükler -------------------------------------------------------- #
    def _sync_logs(self):
        want = self.cid is not None and self.tabs.currentIndex() == self.TAB_LOGS
        if not want:
            self._stop_logs()
            self._log_cid = None
            return
        if self._log_cid == self.cid:
            return  # akış sürüyor ya da durmuş konteynerin günlüğü zaten gösterildi
        self._stop_logs()
        self.log_view.clear()
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.readyRead.connect(lambda: self._append_logs(p))
        p.start(DOCKER, ["logs", "-f", "--tail", "500", self.cid])
        self.log_proc = p
        self._log_cid = self.cid

    def _append_logs(self, p: QProcess):
        if p is not self.log_proc:
            return
        text = bytes(p.readAll()).decode(errors="replace").replace("\r\n", "\n")
        cur = QTextCursor(self.log_view.document())
        cur.movePosition(QTextCursor.End)
        cur.insertText(text)
        if self.follow.isChecked():
            sb = self.log_view.verticalScrollBar()
            sb.setValue(sb.maximum())

    def _stop_logs(self):
        p, self.log_proc = self.log_proc, None
        if p is not None:
            p.blockSignals(True)
            p.kill()
            p.waitForFinished(500)
            p.deleteLater()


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
        self._build_actions()
        self._build_containers_tab()
        self._build_images_tab()
        self._build_presets_tab()
        self._build_toolbar_and_menus()

        self.statusBar().showMessage("Hazır")
        self.restoreGeometry(self.settings.value("geometry", b""))
        if not self.settings.contains("geometry"):
            self.resize(1200, 700)
        if self.settings.contains("splitter"):
            self.splitter.restoreState(self.settings.value("splitter"))
        else:
            self.splitter.setSizes([700, 500])
        self.only_running.setChecked(not self.settings.value("showAll", True, type=bool))
        self.only_running.toggled.connect(self._on_only_running)
        self.tabs.currentChanged.connect(self._update_actions)

        # docker events → otomatik yenileme (300 ms gecikmeli birleştirme)
        self._refresh_timer = QTimer(self, singleShot=True, interval=300)
        self._refresh_timer.timeout.connect(self.refresh)
        self._start_events()
        self.refresh()

    # -- arayüz kurulumu -------------------------------------------------- #
    def _selection_bar(self, tree: CheckTree, bulk_actions: list[QAction],
                       extra: list[QWidget]) -> tuple[QVBoxLayout, SelectAllBox]:
        """Üstte [☐ tümü] [süzgeç…]; bir şey seçilince altında
        [N seçili · toplu işlemler · seçimi kaldır] satırı belirir."""
        top = QVBoxLayout()
        top.setContentsMargins(8, 6, 6, 2)
        top.setSpacing(4)
        row = QHBoxLayout()
        sel_all = SelectAllBox(tree)
        bulk = QWidget()
        bl = QHBoxLayout(bulk)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(2)
        count = QLabel()
        bl.addWidget(count)
        bl.addSpacing(6)
        for a in bulk_actions:
            bl.addWidget(tool_button(a))
        clear = QToolButton(autoRaise=True, text="Seçimi kaldır")
        clear.setIcon(icon("edit-clear"))
        clear.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        clear.clicked.connect(lambda: tree.set_all(False, visible_only=False))
        bl.addWidget(clear)
        bulk.setVisible(False)

        def sync():
            n = len(tree.checked)
            count.setText(f"<b>{n}</b> seçili")
            bulk.setVisible(n > 0)
            self._update_actions()
        tree.checkedChanged.connect(sync)
        bl.addStretch()
        row.addWidget(sel_all)
        for w in extra:
            row.addWidget(w, 1 if isinstance(w, QLineEdit) else 0)
        top.addLayout(row)
        top.addWidget(bulk)
        return top, sel_all

    def _build_containers_tab(self):
        self.ctree = CheckTree(["Ad", "İmaj", "Durum", "Portlar", "Oluşturulma", ""])
        self.ctree.setRootIsDecorated(True)
        self.ctree.itemDoubleClicked.connect(self._container_double_clicked)
        self.ctree.itemClicked.connect(self._container_clicked)
        self.ctree.customContextMenuRequested.connect(self._container_menu)
        self.ctree.currentItemChanged.connect(self._on_current_container)
        self.ctree.itemSelectionChanged.connect(self._update_actions)
        h = self.ctree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, width in ((1, 160), (2, 110), (3, 95), (4, 115), (5, 56)):
            h.resizeSection(col, width)
        h.setSectionResizeMode(5, QHeaderView.Fixed)
        h.setMinimumSectionSize(40)

        self.filter = QLineEdit(placeholderText="Ara…", clearButtonEnabled=True)
        self.filter.addAction(icon("search", "edit-find"), QLineEdit.LeadingPosition)
        self.filter.textChanged.connect(self._apply_filter)
        self.only_running = QCheckBox("Yalnızca çalışanlar")
        top, self.c_selall = self._selection_bar(
            self.ctree, [self.a_start, self.a_stop, self.a_restart, self.a_remove],
            [self.filter, self.only_running])

        left = QWidget()
        lay = QVBoxLayout(left)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.ctree)

        self.details = ContainerDetails(self.docker)
        self.details.requested.connect(self._details_action)
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.addWidget(left)
        self.splitter.addWidget(self.details)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        self.splitter.setChildrenCollapsible(False)
        self.tabs.addTab(self.splitter, icon("server-database", "application-x-executable"),
                         "Konteynerler")

    def _build_images_tab(self):
        self.itree = CheckTree(["Depo", "Etiket", "Boyut", "Oluşturulma", "Kullanımda", "ID"])
        self.itree.setRootIsDecorated(False)
        self.itree.itemDoubleClicked.connect(lambda *_: self.run_from_image())
        self.itree.customContextMenuRequested.connect(self._image_menu)
        self.itree.itemSelectionChanged.connect(self._update_actions)
        h = self.itree.header()
        for col, width in ((0, 320), (1, 140), (2, 100), (3, 140), (4, 90)):
            h.resizeSection(col, width)
        self.ifilter = QLineEdit(placeholderText="Ara…", clearButtonEnabled=True)
        self.ifilter.addAction(icon("search", "edit-find"), QLineEdit.LeadingPosition)
        self.ifilter.textChanged.connect(self._apply_image_filter)
        top, self.i_selall = self._selection_bar(self.itree, [self.a_rmi], [self.ifilter])
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.itree)
        self.tabs.addTab(w, icon("package-x-generic", "application-x-archive"), "İmajlar")

    def _build_presets_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        bar = QHBoxLayout()
        for a in (self.a_p_new, self.a_p_run, self.a_p_edit, self.a_p_del):
            bar.addWidget(tool_button(a))
        bar.addStretch()
        lay.addLayout(bar)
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
        tb.addAction(self.a_run)
        tb.addAction(self.a_pull)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        tb.addAction(self.a_refresh)
        btn = tb.widgetForAction(self.a_refresh)
        if btn:
            btn.setToolButtonStyle(Qt.ToolButtonIconOnly)

        # Kısayollar menü çubuğu olmadan da çalışsın
        self.addActions([a for name, a in vars(self).items()
                         if name.startswith("a_") and isinstance(a, QAction)])
        if not IS_MAC:
            # Sade görünüm: menü çubuğu yerine sağ üstte tek bir menü düğmesi
            self.menuBar().hide()
            menu = QMenu(self)
            for a in (self.a_run, self.a_pull, None, self.a_prune, self.a_prune_img, None,
                      self.a_about, self.a_quit):
                menu.addSeparator() if a is None else menu.addAction(a)
            more = QToolButton(autoRaise=True, toolTip="Menü")
            more.setIcon(icon("application-menu", "open-menu"))
            more.setPopupMode(QToolButton.InstantPopup)
            more.setMenu(menu)
            tb.addWidget(more)
            return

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

    def _target_containers(self) -> list[QTreeWidgetItem]:
        """Toplu işlemlerin hedefi: onaylı konteynerler, yoksa listedeki geçerli satır."""
        checked = self.ctree.checked_items()
        if checked:
            return checked
        it = self.ctree.currentItem()
        if it is None or not it.isSelected():
            return []
        if it.data(0, ID_ROLE):
            return [it]
        return [it.child(i) for i in range(it.childCount())]  # compose grubu

    def _current_container(self) -> QTreeWidgetItem | None:
        """Ayrıntı panelinde gösterilen konteyner (tekil işlemler için)."""
        it = self.ctree.currentItem()
        if it is not None and it.data(0, ID_ROLE):
            return it
        checked = self.ctree.checked_items()
        return checked[0] if len(checked) == 1 else None

    def _target_images(self) -> list[QTreeWidgetItem]:
        checked = self.itree.checked_items()
        if checked:
            return checked
        it = self.itree.currentItem()
        return [it] if it is not None and it.isSelected() else []

    def _update_actions(self):
        if not hasattr(self, "plist"):
            return  # kurulum sürüyor
        sel = self._target_containers()
        states = {it.data(0, STATE_ROLE) for it in sel}
        any_sel = bool(sel)
        self.a_start.setEnabled(any_sel and bool(states - {"running"}))
        self.a_stop.setEnabled(bool(states & set(ACTIVE_STATES)))
        self.a_restart.setEnabled(any_sel)
        self.a_remove.setEnabled(any_sel)
        cur = self._current_container()
        cur_state = cur.data(0, STATE_ROLE) if cur else None
        self.a_pause.setEnabled(cur_state in ("running", "paused"))
        self.a_logs.setEnabled(cur is not None)
        self.a_inspect.setEnabled(cur is not None)
        self.a_shell.setEnabled(cur_state == "running")
        self.a_browser.setEnabled(cur_state == "running" and bool(cur.data(0, PORTS_ROLE)))
        self.a_rmi.setEnabled(bool(self._target_images()))
        self.a_run_image.setEnabled(self.itree.currentItem() is not None)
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
        self.events.start(DOCKER, EVENTS_ARGS())

    def _restart_events(self):
        if self.events.state() == QProcess.NotRunning:
            self.events.start(DOCKER, EVENTS_ARGS())
            self.refresh()

    def _on_event(self):
        data = bytes(self.events.readAllStandardOutput()).decode(errors="replace")
        # exec_* ve health olayları çok sık gelir, listeyi değiştirmez
        if any(not re.search(r"exec_|health_status", line) for line in data.splitlines() if line):
            self._refresh_timer.start()

    # -- yenileme --------------------------------------------------------- #
    def refresh(self):
        args = ["ps", "--format", "{{json .}}"]
        if not self.only_running.isChecked():
            args.insert(1, "-a")
        self.docker.json_lines(args, lambda ok, rows, err:
                               self._fill_containers(ok, [norm_container(r) for r in rows], err))
        self.docker.json_lines(["images", "--format", "{{json .}}"], lambda ok, rows, err:
                               self._fill_images(ok, [norm_image(r) for r in rows], err))

    def _on_only_running(self, on):
        self.settings.setValue("showAll", not on)
        self.refresh()

    def _row_buttons(self, items_fn, active: bool) -> QWidget:
        """Satır sonundaki başlat/durdur ve kaldır düğmeleri."""
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        toggle = QToolButton(autoRaise=True)
        toggle.setIcon(icon("media-playback-stop" if active else "media-playback-start"))
        toggle.setToolTip("Durdur" if active else "Başlat")
        verb = "stop" if active else "start"
        toggle.clicked.connect(lambda: self.cmd_selected(verb, items_fn()))
        delete = QToolButton(autoRaise=True, toolTip="Kaldır")
        delete.setIcon(icon("edit-delete", "delete"))
        delete.clicked.connect(lambda: self.remove_containers(items_fn()))
        for b in (toggle, delete):
            b.setIconSize(QSize(16, 16))
            lay.addWidget(b)
        lay.addStretch()
        return w

    def _fill_containers(self, ok, rows, err):
        if not ok:
            self.statusBar().showMessage("Docker'a ulaşılamadı: " + err.strip().splitlines()[-1]
                                         if err.strip() else "Docker'a ulaşılamadı")
            return
        t = self.ctree
        cur = t.currentItem()
        cur_key = (cur.data(0, ID_ROLE) or cur.data(0, GROUP_ROLE)) if cur else None
        expanded = {t.topLevelItem(i).data(0, GROUP_ROLE) for i in range(t.topLevelItemCount())
                    if t.topLevelItem(i).isExpanded()}
        first_fill = t.topLevelItemCount() == 0
        scroll = t.verticalScrollBar().value()
        dim = self.palette().placeholderText()
        link = self.palette().link()

        t.begin_fill()
        groups: dict[str, QTreeWidgetItem] = {}
        new_current = None
        running_count = 0
        for r in rows:
            state = r.get("State", "")
            cid = r.get("ID")
            running_count += state == "running"
            labels = parse_labels(r.get("Labels", ""))
            project = next((labels[k] for k in COMPOSE_LABELS if labels.get(k)), None)
            status = r.get("Status", "")
            ports = published_host_ports(r.get("Ports", ""))
            it = QTreeWidgetItem([r.get("Names", ""), r.get("Image", ""),
                                  state_text(state, exit_code_from_status(status)),
                                  ", ".join(ports) if ports else compact_ports(r.get("Ports", "")),
                                  r.get("RunningFor", ""), ""])
            it.setData(0, ID_ROLE, cid)
            it.setData(0, STATE_ROLE, state)
            it.setData(0, PORTS_ROLE, ports)
            it.setIcon(0, state_dot(state))
            it.setToolTip(2, status)
            it.setToolTip(3, r.get("Ports", ""))
            t.prepare(it)
            if state != "running":
                for c in range(it.columnCount()):
                    it.setForeground(c, dim)
            elif ports:  # Docker Desktop gibi: port tıklanınca tarayıcıda açılır
                it.setForeground(3, link)
                f = it.font(3)
                f.setUnderline(True)
                it.setFont(3, f)
                it.setToolTip(3, "Tarayıcıda aç: " + ", ".join(f"localhost:{p}" for p in ports))
            if project:
                g = groups.get(project)
                if g is None:
                    g = QTreeWidgetItem([project, "compose"])
                    g.setData(0, GROUP_ROLE, project)
                    g.setIcon(0, icon("folder-docker", "folder-cloud", "folder"))
                    t.prepare(g, group=True)
                    t.addTopLevelItem(g)
                    groups[project] = g
                g.addChild(it)
            else:
                t.addTopLevelItem(it)
            t.setItemWidget(it, 5, self._row_buttons(lambda it=it: [it], state in ACTIVE_STATES))
            if cid == cur_key:
                new_current = it
        for name, g in groups.items():
            children = [g.child(i) for i in range(g.childCount())]
            up = sum(c.data(0, STATE_ROLE) == "running" for c in children)
            g.setText(2, f"{up}/{len(children)} çalışıyor")
            g.setExpanded(first_fill or name in expanded)
            active = any(c.data(0, STATE_ROLE) in ACTIVE_STATES for c in children)
            t.setItemWidget(g, 5, self._row_buttons(
                lambda g=g: [g.child(i) for i in range(g.childCount())], active))
            if name == cur_key:
                new_current = g
        t.end_fill()
        if new_current is not None:
            t.blockSignals(True)
            t.setCurrentItem(new_current)
            t.blockSignals(False)
        t.verticalScrollBar().setValue(scroll)
        self._apply_filter(self.filter.text())
        self._on_current_container()
        self.tabs.setTabText(0, f"Konteynerler ({running_count}/{len(rows)})")
        self.statusBar().showMessage(f"{running_count} çalışan, toplam {len(rows)} konteyner", 4000)

    def _on_current_container(self, *_):
        if self.ctree.filling:
            return
        it = self.ctree.currentItem()
        if it is None:
            self.details.clear()
        elif it.data(0, ID_ROLE):
            self.details.show_container(it.data(0, ID_ROLE), it.text(0))
        else:
            self.details.show_group(it.text(0), [
                (c.text(0), c.data(0, STATE_ROLE), c.text(1))
                for c in (it.child(i) for i in range(it.childCount()))])
        self._update_actions()

    def _container_clicked(self, it: QTreeWidgetItem, col: int):
        ports = it.data(0, PORTS_ROLE)
        if col == 3 and ports and it.data(0, STATE_ROLE) == "running":
            self.open_browser()

    def _container_double_clicked(self, it: QTreeWidgetItem, col: int):
        if it.data(0, ID_ROLE) and col != 3:
            self.details.show_logs()

    def _details_action(self, verb: str):
        it = self.ctree.currentItem()
        if it is None:
            return
        items = [it] if it.data(0, ID_ROLE) else [it.child(i) for i in range(it.childCount())]
        if verb in ("start", "stop", "restart"):
            self.cmd_selected(verb, items)
        elif verb == "remove":
            self.remove_containers(items)
        elif verb == "shell":
            self.shell()
        elif verb == "browser":
            self.open_browser()
        elif verb == "logs_window":
            self.logs()

    def _apply_filter(self, text: str):
        text = text.lower().strip()

        def match(it):
            return not text or text in it.text(0).lower() or text in it.text(1).lower()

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
        self.c_selall.sync()

    def _apply_image_filter(self, text: str):
        text = text.lower().strip()
        for it in self.itree.leaves():
            it.setHidden(bool(text) and text not in f"{it.text(0)}:{it.text(1)}".lower())
        self.i_selall.sync()

    def _fill_images(self, ok, rows, _err):
        if not ok:
            return
        cur = self.itree.currentItem()
        cur_ref = cur.data(0, ID_ROLE) if cur else None
        self.itree.begin_fill()
        new_current = None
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
            self.itree.prepare(it)
            self.itree.addTopLevelItem(it)
            if ref == cur_ref:
                new_current = it
        self.itree.end_fill()
        if new_current is not None:
            self.itree.setCurrentItem(new_current)
        self._apply_image_filter(self.ifilter.text())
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

    def cmd_selected(self, verb: str, items=None):
        sel = items or self._target_containers()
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

    def remove_containers(self, items=None):
        sel = items or self._target_containers()
        if not sel:
            return
        # Soru açıkken liste yenilenebilir; öğelerin bilgisini önceden al
        ids = [it.data(0, ID_ROLE) for it in sel]
        names = [it.text(0) for it in sel]
        running = [it.text(0) for it in sel if it.data(0, STATE_ROLE) == "running"]
        text = "Şu konteynerler kaldırılsın mı?\n\n" + "\n".join(f"• {n}" for n in names)
        if running:
            text += "\n\nÇalışan konteynerler önce zorla durdurulacak."
        if not ask(self, "Konteynerleri kaldır", text):
            return
        self._docker_action(["rm", "-f", *ids], "Kaldırılıyor…", f"{len(ids)} konteyner kaldırıldı")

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
            # Menü açıkken liste yenilenebilir; değerleri şimdiden al
            name, cid = it.text(0), it.data(0, ID_ROLE)
            m.addSeparator()
            m.addAction(icon("edit-copy"), "Adı kopyala",
                        lambda: QApplication.clipboard().setText(name))
            m.addAction(icon("edit-copy"), "ID kopyala",
                        lambda: QApplication.clipboard().setText(cid))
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
        it = self.itree.currentItem()
        if it is not None:
            self.new_run({"image": it.data(0, ID_ROLE)})

    def remove_images(self, items=None):
        sel = items or self._target_images()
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
            self.settings.setValue("splitter", self.splitter.saveState())
        self.details.clear()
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
    global DOCKER, IS_PODMAN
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
        # `docker` podman'a bağlı bir kısayol/sembolik bağ da olabilir
        IS_PODMAN = "podman" in Path(os.path.realpath(found)).name.lower() or _is_podman(found)
        # docker'ın yanındaki yardımcılar (credential helper vb.) da bulunabilsin
        os.environ["PATH"] = os.pathsep.join([str(Path(found).parent),
                                              os.environ.get("PATH", "")])
    if "--self-test" in sys.argv[1:]:
        return self_test(app)
    if not found:
        QMessageBox.critical(None, APP_NAME, "docker ya da podman komutu bulunamadı.\n\n"
                             "Docker Desktop, OrbStack, Docker Engine ya da Podman kurulu olmalı.")
        return 1
    win = MainWindow()
    win.show()
    if "--run" in sys.argv[1:]:
        QTimer.singleShot(0, win.new_run)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
