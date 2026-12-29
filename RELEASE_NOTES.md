## v1.0.3

- 第一排按鈕：啟動選取項目、全部啟動、關閉選取項目、強制關閉選取項目。
- 第二排按鈕：查看主控台、設定關閉方式、新增啟動檔、從清單移除。
- 刪除專案內的 Start_MCDR.sh、Start_Velocity.sh。
- 保留既有面板介面與 panel.ico 圖示。

## 面板外觀

- 恢復 v1.0.0 的視窗、按鈕及清單外觀。
- 保留原創伺服器圖示，顯示於視窗標題列、工作列、通知區及 EXE 檔案。

## Windows 版

下載 Assets 裡的 Minecraft_Server_Panel.exe。此版本使用 Python＋PySide6，並已把執行所需的 Python 和 Qt 元件打包進 EXE。

- 可新增與多選啟停批次檔，並在面板內查看主控台。
- 每個項目可設定正常關閉方式，也可確認後強制關閉所選項目。
- 最小化後可從 Windows 通知區還原。清單支援捲動。

此執行檔未簽署，Windows 智慧型應用程式控制可能會攔截。Mac 可使用儲存庫內的 Python 原始碼。伺服器本身及其 Java 或 MCDReforged 環境需另行準備。