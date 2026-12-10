# Disk Cleaner — 轻量 C 盘清理小工具

先找到 C 盘爆满的原因，再清理。单文件 Python，标准库 only，不联网、不上传数据、不装任何依赖。

![界面预览](界面预览.png)

## 适用

- **仅限 Windows**。清理（删除进回收站）依赖 Windows 的回收站机制；在其他系统上只能看分析结果，点清理会被拒绝，不会真删文件。
- Python 3.10+，安装时勾上 `Add Python to PATH`。

## 怎么用

1. 下载或克隆本仓库
2. 双击 `启动.bat`，或直接运行 `python disk_cleaner.py`
3. 想打成一个 exe（不用装 Python 也能用）：

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name DiskCleaner disk_cleaner.py
```

生成的 exe 在 `dist/DiskCleaner.exe`。

如果双击闪退，用 `调试-看报错.bat` 启动，报错会留在窗口里，也可以看同目录生成的 `run.log` / `error.log`。注意：两个 `.bat` 都是纯英文内容，Windows cmd 默认 GBK 编码下也不会乱码。

## 三步流程

### ① 分析：谁占了 C 盘

- 点「扫描 C 盘顶层文件夹」：看 Users / Program Files / Windows 各占多少
- 点「扫描常见元凶」：直接列出最可疑的几个：
  - `hiberfil.sys` 休眠文件
  - `pagefile.sys` 虚拟内存
  - 微信 `WeChat Files`（图片视频缓存经常几十 GB）
  - Steam 游戏库 + shadercache
  - 用户临时文件

双击一行可以直接打开那个文件夹自己看。

### ② 清理：安全的缓存

点「① 先算能清多少」，再点「② 清理已勾选的」。

默认只勾安全的：

- Windows 临时文件、Windows 更新缓存、传递优化文件
- 缩略图缓存、DirectX / GPU 着色器缓存
- Chrome / Edge 缓存（不清书签、密码、历史）

默认不勾、要手动确认的：

- 回收站（清空是真删，不可恢复）
- 微信缓存（只清 Cache，不删聊天数据库，清之前要先退微信）

所有删除默认进回收站，可恢复。清理前请关掉 Chrome / Edge / 微信 / Steam，不然正在用的缓存删不掉。

### ③ 大文件：>100MB

默认只扫 `C:\Users`。游戏安装包、录屏、旧备份、虚拟机文件都在这里。选中后点删除，也是进回收站。

## C 盘经常爆满，最可能的原因

1. **微信缓存** — `C:\Users\你\Documents\WeChat Files`，图片视频不清理能到几十 GB
2. **Steam** — 游戏本体在 `steamapps`，加上 `shadercache`，一个 3A 就几十 GB
3. **休眠 + 虚拟内存** — `hiberfil.sys` + `pagefile.sys` 加起来能占 30GB 左右
4. **Windows 更新缓存** — `SoftwareDistribution\Download`，更新完就没用了
5. **临时文件** — `%TEMP%` 和 `C:\Windows\Temp`，装软件、解压都会堆

关休眠省空间（管理员 CMD）：

```
powercfg -h off
```

想开回来就 `powercfg -h on`。不建议直接删 `pagefile.sys`，可以改到别的盘。

## 安全说明

- 绝不碰 文档 / 桌面 / 图片 / 下载 里的个人文件
- 绝不删聊天数据库、书签、密码
- 不清注册表，不做所谓“优化加速”
- 删之前先算大小、二次确认，默认进回收站
- `hiberfil.sys` / `pagefile.sys` 只显示大小、不直接删
