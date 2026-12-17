# MakuWeave · B站直播弹幕姬

面向主播的 B 站直播弹幕姬：实时弹幕 + 大小表情 + 自定义字体 + 气泡 / 图片皮肤，通过「浏览器源」一键接入 OBS、直播姬等推流软件，无需任何前端配置。

A Bilibili live danmaku overlay for streamers — realtime comments, emoticons, custom fonts & image skins, drops into OBS as a browser source.

## ✨ 功能特性

- 🚀 **实时弹幕**：基于 [blivedm](https://github.com/xfgryujk/blivedm) 稳定接收滚动弹幕，支持 Cookie / 扫码登录显示完整用户名与头像。
- 😀 **表情包完整支持**：自动渲染大表情（表情弹幕）与文本内小表情（如 `[藏狐]`），直读服务端下发图片并本地缓存。
- 🔤 **自定义字体**：导入 TTF/OTF，自动子集化并转为 WOFF2 内嵌页面，保证 OBS 中字体统一。
- 🎨 **丰富样式**：发光 / 阴影 / 描边、多套布局、入场动画、气泡皮肤（阴影、毛玻璃、自定义 PNG）。
- 🖼️ **九宫格皮肤**：自定义气泡图片四角不变形、中间自适应拉伸。
- 🧩 **易用性**：现代化配置界面、扫码登录、系统托盘、滚轮防误触、任务栏 / 托盘图标。
- 🌐 **零前端成本**：内置 HTTP + WebSocket 服务，粘贴地址即可用。

## 📦 安装

```bash
# Python 3.9+
git clone https://github.com/sunshineKira/MakuWeave.git
cd MakuWeave
pip install -r requirements.txt
```

## 🚀 使用

1. 运行：

   ```bash
   python danmaku.py
   ```

2. 首次运行会弹出设置窗口，填入直播间号（可选：点击「扫码登录」登录 B 站以显示完整用户名）。
3. 复制设置页顶部的「浏览器源地址」（形如 `http://127.0.0.1:12450`）。
4. 打开 OBS / 直播姬 → 添加「浏览器源」→ 粘贴该地址 → 完成。

## 🔧 打包为 exe（可选）

```bash
pip install pyinstaller
pyinstaller MakuWeave.spec
```

生成的可执行文件位于 `dist/` 目录。

```

## 📄 License

[MIT](LICENSE)
许可证：GPL-3.0
