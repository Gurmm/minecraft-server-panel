import codecs
import ctypes
import json
import locale
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QIcon
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QStyle, QSystemTrayIcon, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget, QDialog, QDialogButtonBox, QComboBox, QFormLayout, QGridLayout,
)


WINDOWS = sys.platform == "win32"
ENCODING = f"cp{ctypes.windll.kernel32.GetOEMCP()}" if WINDOWS else locale.getpreferredencoding(False)
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
PAUSE = re.compile(r"(?:Press any key to continue|請按任意鍵繼續|请按任意键继续)[.。…\s]*$", re.I)
STOP_COMMANDS = {
    "start_mcdr": "!!MCDR server stop_exit",
    "start_velocity": "shutdown",
}
NOT_RUNNING = QProcess.ProcessState.NotRunning
SCRIPT_FILTER = "Windows 批次檔 (*.bat *.cmd)" if WINDOWS else "Shell 啟動檔 (*.sh *.command)"


def launch_spec(path):
    if WINDOWS:
        if path.suffix.lower() not in {".bat", ".cmd"}:
            raise ValueError("Windows 請選擇 .bat 或 .cmd。")
        return os.environ.get("ComSpec", "cmd.exe"), [
            "/d", "/v:off", "/s", "/c", '""%MC_PANEL_TARGET%""'
        ]
    if path.suffix.lower() not in {".sh", ".command"}:
        raise ValueError("macOS 請選擇 .sh 或 .command。")
    return "/bin/bash", [str(path)]


def prepare_process(process, path):
    program, args = launch_spec(path)
    environment = QProcessEnvironment.systemEnvironment()
    environment.insert("PYTHONUNBUFFERED", "1")
    process.setWorkingDirectory(str(path.parent))
    if WINDOWS:
        environment.insert("MC_PANEL_TARGET", str(path))
        process.setNativeArguments(" ".join(args))
        args = []
    else:
        parameters = QProcess.UnixProcessParameters()
        parameters.flags = QProcess.UnixProcessFlag.CreateNewSession
        process.setUnixProcessParameters(parameters)
    process.setProcessEnvironment(environment)
    process.setProgram(program)
    process.setArguments(args)


class StopSettings(QDialog):
    def __init__(self, panel, path, rule):
        super().__init__(panel)
        self.path = path
        self.setWindowTitle("設定關閉方式 · " + path.stem)
        self.resize(510, 155)
        form = QFormLayout(self)
        self.mode = QComboBox()
        for name, key in (
            ("預設關閉指令", "default"), ("自訂主控台指令", "command"),
            ("執行關閉腳本", "script"), ("手動關閉", "manual"),
        ):
            self.mode.addItem(name, key)
        self.mode.setCurrentIndex(max(0, self.mode.findData(rule.get("mode"))))
        self.value = QLineEdit(rule.get("value", ""))
        self.browse = QPushButton("瀏覽")
        self.browse.clicked.connect(self.choose_script)
        row = QHBoxLayout()
        row.addWidget(self.value)
        row.addWidget(self.browse)
        form.addRow("方式", self.mode)
        form.addRow("指令或腳本", row)
        form.addRow("預設指令", QLabel(STOP_COMMANDS.get(path.stem.lower(), "stop")))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.mode.currentIndexChanged.connect(self.update_fields)
        self.update_fields()

    def update_fields(self):
        mode = self.mode.currentData()
        self.value.setEnabled(mode in {"command", "script"})
        self.browse.setEnabled(mode == "script")

    def choose_script(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "選擇關閉腳本", str(self.path.parent), SCRIPT_FILTER
        )
        if filename:
            self.value.setText(filename)

    @property
    def rule(self):
        mode = self.mode.currentData()
        return {"mode": mode, "value": self.value.text().strip() if mode in {"command", "script"} else ""}

    def accept(self):
        rule = self.rule
        try:
            if rule["mode"] == "command" and not rule["value"]:
                raise ValueError("請填寫主控台指令。")
            if rule["mode"] == "script":
                script = Path(rule["value"]).resolve()
                launch_spec(script)
                if not script.is_file() or script == self.path.resolve():
                    raise ValueError("請選擇存在且與啟動檔不同的關閉腳本。")
                self.value.setText(str(script))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        super().accept()


class Console(QDialog):
    def closeEvent(self, event):
        event.ignore()
        self.hide()


class Session:
    def __init__(self, panel, path):
        self.panel = panel
        self.path = path
        self.process = QProcess(panel)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.error)
        self.process.stateChanged.connect(lambda _: panel.refresh_status())
        self.stop_script = None
        self.stopping = False
        self.stop_timer = QTimer(self.process)
        self.stop_timer.setSingleShot(True)
        self.stop_timer.timeout.connect(self.check_stop)
        self.paused = False
        self.tail = ""
        self.reader = None
        self.window = Console(panel)
        self.window.setWindowTitle(path.stem + " 主控台")
        self.window.resize(780, 420)
        layout = QVBoxLayout(self.window)
        self.output = QPlainTextEdit(readOnly=True)
        self.output.document().setMaximumBlockCount(4000)
        layout.addWidget(self.output)
        row = QHBoxLayout()
        self.command = QLineEdit()
        self.command.setPlaceholderText("輸入伺服器指令")
        send = QPushButton("送出")
        send.clicked.connect(self.send)
        self.command.returnPressed.connect(self.send)
        row.addWidget(self.command)
        row.addWidget(send)
        layout.addLayout(row)

    @property
    def running(self):
        return self.process.state() != NOT_RUNNING

    def start(self):
        self.reader = codecs.getincrementaldecoder(ENCODING)("replace")
        prepare_process(self.process, self.path)
        self.process.start()

    @property
    def busy(self):
        return self.running or self.stop_script is not None

    def force_close(self):
        if not self.running:
            return
        pid = self.process.processId()
        if pid <= 0:
            self.process.kill()
        elif WINDOWS:
            result = subprocess.run(
                [str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/taskkill.exe"),
                 "/PID", str(pid), "/T", "/F"],
                creationflags=subprocess.CREATE_NO_WINDOW,
                capture_output=True, timeout=5,
            )
            if result.returncode and self.running:
                raise RuntimeError(result.stderr.decode(ENCODING, errors="replace").strip()
                                   or "無法終止程序。")
        else:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                if self.running:
                    self.process.kill()

    def append(self, text):
        cursor = self.output.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)
        self.output.setTextCursor(cursor)
        self.output.ensureCursorVisible()

    def read_output(self):
        text = ANSI.sub("", self.reader.decode(bytes(self.process.readAllStandardOutput())))
        self.append(text)
        if WINDOWS:
            self.tail = (self.tail + text)[-256:]
            if PAUSE.search(self.tail):
                self.paused = True
                if self.stopping:
                    self.write("")
                    self.tail = ""
                    self.paused = False

    def write(self, command):
        if self.process.state() == QProcess.ProcessState.Running:
            return self.process.write((command + "\n").encode(ENCODING, errors="replace")) >= 0
        return False

    def send(self):
        if self.write(self.command.text()):
            self.command.clear()

    def stop(self, rule):
        worker = None
        if not self.running or self.stopping or self.stop_script:
            return
        if self.paused:
            if not self.write(""):
                return
        elif rule["mode"] == "manual":
            self.panel.statusBar().showMessage(f"{self.path.name} 已設定為手動關閉。", 6000)
            return
        elif rule["mode"] == "script":
            script = Path(rule["value"])
            if not script.is_file():
                raise ValueError(f"找不到關閉腳本：{script}")
            worker = QProcess(self.panel)
            worker.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            prepare_process(worker, script)
            self.stop_script = worker
            decoder = codecs.getincrementaldecoder(ENCODING)("replace")

            def read_script():
                output = decoder.decode(bytes(worker.readAllStandardOutput()))
                if output:
                    self.append(output)

            def finish_script(code, _status):
                read_script()
                self.append(decoder.decode(b"", final=True))
                self.append(f"\n[面板] 關閉腳本結束（代碼 {code}）。\n")
                if code:
                    self.stopping = False
                self.stop_script = None
                worker.deleteLater()
                self.panel.refresh_status()

            def script_error(error):
                self.append(f"\n[面板] 關閉腳本：{worker.errorString()}\n")
                if error == QProcess.ProcessError.FailedToStart:
                    self.stopping = False
                    self.stop_script = None
                    worker.deleteLater()
                    self.panel.refresh_status()

            worker.readyReadStandardOutput.connect(read_script)
            worker.finished.connect(finish_script)
            worker.errorOccurred.connect(script_error)
            worker.started.connect(worker.closeWriteChannel)
        else:
            command = rule["value"] if rule["mode"] == "command" else STOP_COMMANDS.get(self.path.stem.lower(), "stop")
            if not self.write(command):
                return
        self.stopping = True
        self.panel.refresh_status()
        self.stop_timer.start(30000)
        if worker is not None:
            worker.start()

    def check_stop(self):
        if self.running and self.stopping:
            self.stopping = False
            self.append("\n[面板] 仍在執行，請查看關閉指令的回應。\n")
            self.panel.refresh_status()

    def finished(self, code, _status):
        self.stop_timer.stop()
        self.read_output()
        self.append(self.reader.decode(b"", final=True))
        self.append(f"\n[面板] 批次程序已結束（代碼 {code}）。\n")
        self.panel.refresh_status()

    def error(self, _error):
        self.append(f"\n[面板] {self.process.errorString()}\n")
        self.panel.statusBar().showMessage(f"{self.path.name}：{self.process.errorString()}", 8000)


PANEL_STYLE = """
QWidget#panelSurface { background: #eef3f8; color: #203047; }
QWidget#panelHeader { background: #142840; border-radius: 12px; }
QLabel#panelTitle { color: #ffffff; font-size: 22px; font-weight: 700; }
QLabel#panelSummary { color: #d0deef; font-size: 13px; }
QLabel#panelHint { color: #4b5d73; }
QPushButton[panelAction="true"] {
    color: #203047; background: #ffffff; border: 1px solid #d5e0ec;
    border-radius: 7px; padding: 7px 8px; font-weight: 600;
}
QPushButton[panelAction="true"]:hover { background: #e3edf8; }
QPushButton[tone="start"] { background: #176348; border-color: #176348; color: #ffffff; }
QPushButton[tone="start"]:hover { background: #104f39; }
QPushButton[tone="stop"] { background: #fbe6e8; border-color: #ebc9cd; color: #812c37; }
QPushButton[tone="stop"]:hover { background: #f5d5da; }
QTreeWidget#panelList {
    background: #ffffff; alternate-background-color: #f6f9fc;
    color: #203047; border: 1px solid #d5e0ec; border-radius: 8px;
}
QTreeWidget#panelList::item { min-height: 29px; }
QTreeWidget#panelList::item:selected { background: #d9eafb; color: #132742; }
QHeaderView::section {
    background: #e5edf5; color: #364c66; border: none;
    border-bottom: 1px solid #d5e0ec; padding: 7px; font-weight: 700;
}
"""


def panel_icon():
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return QIcon(str(base / "panel.ico"))


class Panel(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Minecraft 伺服器控制面板")
        self.resize(900, 500)
        self.setWindowIcon(panel_icon())
        self.sessions = {}
        self.settings = QSettings("MinecraftBatPanel", "PortablePanel")
        self.rules = json.loads(self.settings.value("stop_rules", "{}"))
        self.entries = self.load_entries()
        central = QWidget()
        central.setObjectName("panelSurface")
        central.setStyleSheet(PANEL_STYLE)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)
        header = QWidget()
        header.setObjectName("panelHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(16, 12, 16, 12)
        emblem = QLabel()
        emblem.setPixmap(self.windowIcon().pixmap(40, 40))
        header_layout.addWidget(emblem)
        headings = QVBoxLayout()
        title = QLabel("Minecraft 伺服器控制面板")
        title.setObjectName("panelTitle")
        self.summary = QLabel()
        self.summary.setObjectName("panelSummary")
        headings.addWidget(title)
        headings.addWidget(self.summary)
        header_layout.addLayout(headings, 1)
        layout.addWidget(header)
        toolbar = QGridLayout()
        toolbar.setSpacing(8)
        for column in range(4):
            toolbar.setColumnStretch(column, 1)
        for index, (caption, action) in enumerate((
            ("啟動選取項目", self.start_selected), ("全部啟動", self.start_all),
            ("關閉選取項目", self.stop_selected), ("強制關閉選取項目", self.force_selected),
            ("查看主控台", self.open_console), ("設定關閉方式", self.edit_stop),
            ("新增啟動檔", self.add_entries), ("從清單移除", self.remove_entries),
        )):
            button = QPushButton(caption)
            button.setProperty("panelAction", True)
            if action in (self.start_selected, self.start_all):
                button.setProperty("tone", "start")
            elif action in (self.stop_selected, self.force_selected):
                button.setProperty("tone", "stop")
            button.setMinimumHeight(36)
            button.clicked.connect(action)
            toolbar.addWidget(button, index // 4, index % 4)
        layout.addLayout(toolbar)
        self.setMinimumSize(620, 420)
        self.items = QTreeWidget()
        self.items.setHeaderLabels(["名稱", "狀態", "啟動檔路徑"])
        self.items.setObjectName("panelList")
        self.items.setRootIsDecorated(False)
        self.items.setAlternatingRowColors(True)
        self.items.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.items.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.items.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.items.itemDoubleClicked.connect(lambda row, _: self.start(self.path_of(row)))
        layout.addWidget(self.items)
        hint = QLabel("按住 Ctrl／Command 或 Shift 多選")
        hint.setObjectName("panelHint")
        layout.addWidget(hint)
        self.restoring = False
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            icon = self.windowIcon()
            if icon.isNull():
                icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
            self.tray = QSystemTrayIcon(icon, self)
            self.tray.setToolTip(self.windowTitle())
            menu = QMenu(self)
            menu.addAction("開啟面板", self.restore)
            menu.addAction("結束面板", self.quit)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self.activate_tray)
        self.refresh_list()

    def load_entries(self):
        saved = self.settings.value("entries")
        if saved is not None:
            return [Path(item) for item in json.loads(saved)]
        if WINDOWS:
            old_config = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MinecraftBatPanel.json"
            try:
                old_items = json.loads(old_config.read_text(encoding="utf-8-sig"))
                modes = {"Command": "command", "Script": "script", "Manual": "manual"}
                for item in old_items:
                    mode = modes.get(item.get("StopMode"))
                    if mode:
                        self.rules.setdefault(item["Path"], {"mode": mode, "value": item.get("StopValue", "")})
                return [Path(item["Path"]) for item in old_items]
            except (OSError, ValueError, TypeError, KeyError):
                base = Path.home() / "OneDrive/Desktop/Minecraft_Server"
                return [base / name for name in (
                    "MCDR_1.21.0/Start_MCDR.bat", "Velocity/Start_Velocity.bat"
                )]
        return []

    def save(self):
        self.settings.setValue("entries", json.dumps([str(path) for path in self.entries]))
        self.settings.setValue("stop_rules", json.dumps(self.rules))
        self.settings.sync()
        self.refresh_list()

    def refresh_list(self):
        self.items.clear()
        for path in self.entries:
            row = QTreeWidgetItem([path.stem, "", str(path)])
            row.setToolTip(2, str(path))
            self.items.addTopLevelItem(row)
        self.refresh_status()

    @staticmethod
    def path_of(row):
        return Path(row.text(2))

    def selected(self):
        return [self.path_of(row) for row in self.items.selectedItems()]

    def refresh_status(self):
        running = 0
        for index in range(self.items.topLevelItemCount()):
            row = self.items.topLevelItem(index)
            path = self.path_of(row)
            session = self.sessions.get(path)
            if session and session.busy:
                running += 1
                status = "正在關閉" if session.stopping else "執行中"
            else:
                status = "可啟動" if path.is_file() else "找不到檔案"
            row.setText(1, status)
            tone = {"執行中": "#126046", "正在關閉": "#895000",
                    "找不到檔案": "#A03640"}.get(status, "#205F9B")
            row.setForeground(1, QBrush(QColor(tone)))
        self.summary.setText(f"{running} 個執行中  ·  共 {self.items.topLevelItemCount()} 個項目")

    def start(self, path):
        old = self.sessions.get(path)
        if old and old.busy:
            return
        if not path.is_file():
            self.statusBar().showMessage(f"找不到 {path.name}", 8000)
            return
        if old:
            old.window.deleteLater()
            old.process.deleteLater()
        session = Session(self, path)
        self.sessions[path] = session
        try:
            session.start()
        except ValueError as error:
            self.statusBar().showMessage(str(error), 8000)

    def start_all(self):
        for path in self.entries:
            self.start(path)

    def start_selected(self):
        for path in self.selected():
            self.start(path)

    def stop_selected(self):
        for path in self.selected():
            session = self.sessions.get(path)
            if session:
                try:
                    session.stop(self.rules.get(str(path), {"mode": "default"}))
                except (OSError, ValueError) as error:
                    self.statusBar().showMessage(str(error), 8000)

    def edit_stop(self):
        selected = self.selected()
        if len(selected) != 1:
            self.statusBar().showMessage("請先選取一個項目。", 5000)
            return
        path = selected[0]
        dialog = StopSettings(self, path, self.rules.get(str(path), {}))
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.rules[str(path)] = dialog.rule
                self.save()
        finally:
            dialog.deleteLater()

    def force_selected(self):
        targets = [self.sessions[path] for path in self.selected()
                   if path in self.sessions and self.sessions[path].running]
        if not targets:
            return
        names = "、".join(session.path.stem for session in targets)
        answer = QMessageBox.warning(
            self, "強制關閉選取項目",
            f"將強制關閉：{names}\n未儲存的資料可能遺失。確定繼續？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        for session in targets:
            try:
                session.force_close()
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                QMessageBox.warning(self, self.windowTitle(), f"{session.path.name}：{error}")

    def open_console(self):
        selected = self.selected()
        if not selected:
            return
        row = self.items.currentItem()
        path = self.path_of(row) if row and row.isSelected() else selected[0]
        session = self.sessions.get(path)
        if session:
            session.window.show()
            session.window.raise_()
            session.window.activateWindow()
        else:
            self.statusBar().showMessage("請先啟動選取的項目。", 5000)

    def add_entries(self):
        selector = SCRIPT_FILTER
        files, _ = QFileDialog.getOpenFileNames(self, "新增啟動檔", str(Path.home()), selector)
        for name in files:
            path = Path(name)
            try:
                launch_spec(path)
            except ValueError:
                continue
            if path not in self.entries:
                self.entries.append(path)
        if files:
            self.save()

    def remove_entries(self):
        selected = set(self.selected())
        if any(path in self.sessions and self.sessions[path].busy for path in selected):
            QMessageBox.information(self, self.windowTitle(), "請先關閉選取項目中仍在執行的程序。")
            return
        self.entries = [path for path in self.entries if path not in selected]
        for path in selected:
            self.rules.pop(str(path), None)
        self.save()

    def activate_tray(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore()

    def restore(self):
        self.restoring = True
        try:
            self.showNormal()
            self.raise_()
            self.activateWindow()
            if self.tray:
                self.tray.hide()
        finally:
            self.restoring = False

    def hide_to_tray(self):
        if self.tray:
            self.tray.show()
            self.hide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if getattr(self, "tray", None) and not self.restoring and self.isVisible() and self.isMinimized():
            self.hide_to_tray()

    def quit(self):
        if any(session.busy for session in self.sessions.values()):
            self.restore()
            QMessageBox.information(self, self.windowTitle(), "請先關閉執行中的項目，再結束面板。")
        else:
            self.close()

    def closeEvent(self, event):
        if any(session.busy for session in self.sessions.values()):
            event.ignore()
            if self.tray:
                self.hide_to_tray()
            else:
                self.showMinimized()
        else:
            if self.tray:
                self.tray.hide()
            QApplication.quit()


if __name__ == "__main__":
    if WINDOWS:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Gurmm.MinecraftServerPanel")
    app = QApplication(sys.argv)
    app.setWindowIcon(panel_icon())
    app.setQuitOnLastWindowClosed(False)
    panel = Panel()
    panel.show()
    sys.exit(app.exec())
