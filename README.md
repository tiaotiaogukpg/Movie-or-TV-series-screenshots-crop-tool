# 影视截图批量处理工具

基于 `Tkinter + Pillow` 的 Windows 桌面程序，支持：

- 自动检测黑边并裁剪
- 手动输入上下裁剪像素
- 仅缩放不裁剪
- 所有模式都会先统一缩放到指定分辨率，默认 `2560x1440`
- 自动/手动模式会在统一缩放后继续裁剪黑边
- 仅缩放模式只执行缩放，不做裁剪

## 安装依赖

```powershell
pip install -r requirements.txt
```

或：

```powershell
pip install Pillow
```

## Windows 运行方法

```powershell
python app.py
```

## 打包 EXE

先安装：

```powershell
pip install pyinstaller
```

再执行：

```powershell
pyinstaller --noconfirm --onefile --windowed --name SnapshotCropTool app.py
```

打包后的 EXE 会在 `dist\SnapshotCropTool.exe`。
