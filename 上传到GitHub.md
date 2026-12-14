# 上传到 GitHub

文件夹已初始化为 Git 仓库并完成首次提交，直接 push 即可。

---

## 命令行推送（推荐，保留提交历史）

先在 GitHub 建一个空仓库（<https://github.com/new>），**不要勾选 README / .gitignore / License**，然后：

```bash
cd ~/Desktop/turkey-fund-monitor

git remote add origin https://github.com/你的用户名/turkey-fund-monitor.git
git branch -M main
git push -u origin main
```

GitHub 已不支持密码，推送时密码位置要粘贴 **Personal Access Token**：

1. 打开 <https://github.com/settings/tokens>
2. **Generate new token (classic)**，勾选 `repo`
3. 复制 token，粘贴到密码输入框

用 SSH 的话：

```bash
git remote add origin git@github.com:你的用户名/turkey-fund-monitor.git
git push -u origin main
```

---

## 网页上传（不用命令行）

1. <https://github.com/new> 建仓库，建议选 **Private**
2. 点 **uploading an existing file**
3. 把本文件夹里的**所有内容**（含 `.gitignore`）拖进去
   - 注意拖文件夹里的内容，不要把整个文件夹拖成子目录
4. 点 **Commit changes**

---

## 已经处理好的事情

| 项目 | 状态 |
|---|---|
| `.gitignore` | 排除 `.venv`、数据库、日志、缓存、备份 |
| 九支基金种子 | `seed_v31*.json` 入库，首次运行自动建出九支基金及 2132 条真实净值 |
| 数据库 `monitor.db` | 不入库（运行时重建） |
| `.command` 脚本路径 | 已改为自动识别所在目录 |
| `README_GITHUB.md` | 面向 GitHub 的完整说明 |
| 隐私 | 无硬编码本机绝对路径 |

建议选 **Private** 仓库——里面有真实采集的基金数据。

---

## 别人克隆后

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python run.py
```

打开 <http://127.0.0.1:8000/>，九支基金立即可见。
