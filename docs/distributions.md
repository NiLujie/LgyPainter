# 三端发行与分支维护

## 长期分支

| 分支 | 用途 | 启动方式 |
| --- | --- | --- |
| `main` | 本地部署与共享产品基线 | `python app.py` |
| `codex/desktop-v5.3` | Windows 桌面发行；分支名保留以兼容原拉取路径 | `python desktop_launcher.py` 或安装包 |
| `creative-agent` | 云端实验发行；后续账号/OSS 改动先在此验证 | systemd / Uvicorn 单进程 |

当前代码版本为 `5.10.1`，正式发行范围是本地与 Windows 桌面；不代表多用户云端正式上线。
三条分支在本次同步点采用相同源代码树，共享后端、模型目录、静态 UI、
助手方法文件、测试和打包入口。部署脚本存在于仓库，不会被普通本地启动自动执行。

`version.py` 是运行时与安装包的版本来源，前端缓存版本由测试校验。
桌面打包同时包含 `static/` 与 `creative_skills/`，不可只打包 Python 模块。

## 允许的平台差异

- 桌面：首次启动 YAML Key 配置、系统文件夹选择、Windows 用户数据目录与安装器。
- 本地：浏览器访问，本地磁盘存储；有 Tk 图形环境时支持原生文件夹窗口。
- 云端：服务器数据目录、服务进程与较低并发；设置 `APP_DEPLOYMENT_MODE=cloud` 禁用服务器原生窗口。

本地与桌面输出路径不再要求手工输入，选择后只读回填；取消选择不改变原路径。
原生目录窗口仅接受回环地址、同源请求，在独立 GUI 进程主线程运行。
关闭网页后的云端直存需要本地常驻执行端，本轮按用户决定延期，不包含在正式发行承诺中。

这些差异由环境与启动入口决定，不能复制三份前端或模型表分别维护。
账号、OSS、配额等云端特性以后通过明确的平台开关接入，不削减共享创作能力。
当前仍是单用户/共享 Key 模式，不能当成已完成用户隔离的公共服务。

## 同步与验证

1. 运行 `python -m unittest discover -s tests -v`。
2. 发布同一共享版本到三条分支；禁止强推覆盖历史。
3. 运行 `python scripts/check_branch_parity.py`；也可指定三个远程 ref。
4. 共享文件、资源或方法文件有差异时，检查返回非零并列出文件。
5. Windows 安装包使用 `scripts/build_windows.ps1`；GitHub Actions 手动运行
   **Build Windows desktop** 可构建安装包 artifact。自动化构建通过不替代真实 Windows 桌面交互验收。
6. **Verify shared product** 工作流运行单元测试与分支一致性检查。

三端冒烟测试使用临时数据库和空 Key，不调用真实模型 API。
本次同步不覆盖云服务器上已安装的旧 release；升级应另行备份后执行。

## 历史归档

整理前快照保存为 `archive/2026-10-26-*` 标签：
`main`、`desktop`、`creative-agent`、`ecs-trial`、`prompt-assistant`、`ui-goose`。
旧 desktop 历史保留在合并提交的父链中，平台文件迁入共享树，而不是用旧模型和 UI 覆盖新版本。

- `codex/ui-goose-hallmark`：设计已进入共享基线，不再作为活跃分支。
- `codex/prompt-assistant-v5.2`：早期独立原型归档，不直接合入，避免回退较新功能。
- `codex/ecs-trial`：私密部署模板与设置界面整合后，退出活跃分支。

长期分支和归档标签推送核验成功后才清理临时分支。标签可恢复历史，不删除任务或生成文件。
