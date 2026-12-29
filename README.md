# Minecraft 伺服器控制面板

同一份 Python 原始碼可在 macOS 和 Windows 使用。面板會保留新增的啟動檔清單。啟動檔及伺服器資料分開存放，兩個範例可以複製到各自的伺服器資料夾。

## Windows 下載

到儲存庫右側的 **Releases**，展開發行版本的 **Assets**，下載 **Minecraft_Server_Panel.exe**。EXE 已包含介面執行環境，可直接開啟。若要從原始碼執行，請參考下方的 Windows 小節。

## macOS

在解壓縮後的資料夾開啟終端機，使用 Python 3.11 或更新版本建立環境並啟動面板：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python minecraft_panel.py
```

1. 把 `Start_MCDR.sh` 放到 MCDR 資料夾，把 `Start_Velocity.sh` 放到含有 `velocity.jar` 的資料夾。
2. 透過「新增啟動檔」加入兩個檔案。macOS 也接受 `.command`。自訂啟動檔應以前景程序執行服務，讓面板能讀取輸出及送出指令。
3. 伺服器須能用 `python3 -m mcdreforged` 和 `java -jar velocity.jar` 啟動。如果 MCDR 安裝在另一個虛擬環境，請把 MCDR 範例中的 `python3` 換成該環境的 Python 絕對路徑。

## Windows

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pythonw.exe minecraft_panel.py
```

Windows 支援現有的 `.bat`、`.cmd`。首次開啟會嘗試載入舊版面板儲存的清單。

## 面板操作

- 按住 Command（macOS）或 Ctrl（Windows）逐一多選，也可用 Shift 選取連續項目。
- 「查看主控台」可看輸出和送出指令。關閉主控台視窗會將它收起。
- 選取一個項目，按「設定關閉方式」可選擇預設指令、自訂指令、關閉腳本或手動關閉。預設模式對 `Start_MCDR` 送出 `!!MCDR server stop_exit`，對 `Start_Velocity` 送出 `shutdown`，其他項目送出 `stop`。如果自訂服務使用不同指令，可以在主控台手動送出。
- 「強制關閉選取項目」會先提示確認，再終止面板啟動的程序樹（Windows）或程序群組（macOS）。它可能讓未儲存的資料遺失。請讓啟動腳本以前景方式執行服務。已脫離面板管理的程序可能需要從系統工具關閉。
- 最小化後可從 macOS 選單列或 Windows 通知區的圖示開啟面板。若系統沒有提供通知區，會使用一般最小化。

## 選用：打包 Windows EXE

在 Windows 的專案資料夾執行：

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --clean --onefile --windowed --icon panel.ico --add-data "panel.ico;." --name Minecraft_Server_Panel minecraft_panel.py
```

執行檔會出現在 `dist\Minecraft_Server_Panel.exe`。自行編譯的 EXE 仍須另外簽署，Windows 智慧型應用程式控制可能攔截未簽署的版本。macOS 請依上面的說明使用 Python 原始碼。
## 維護者發布 Windows 版本

將專案推送至 GitHub 的預設分支後，在 Actions 選擇 **Windows release** → **Run workflow**，輸入版本標籤（例如 v1.0.0）。工作流程先檢查 Python 與 Qt 介面能否初始化，再打包並將 EXE 附加到 GitHub Release。每次發布請使用新的版本標籤。