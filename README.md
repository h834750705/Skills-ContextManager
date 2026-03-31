# 技能管理中心（Skills-ContextManager）

一个本地自托管的技能仓库管理项目。
当前版本是 **skills-only**：只保留技能库管理与 Git 同步，不再包含 Context Cells / Workflows 页面模块。

![最新版界面截图](Skill-Contextmanager-screenshot.png)

## 当前版本功能（2026-03-31）

### 1. 技能目录树管理
- 树形目录浏览（支持多级目录）
- 在目录节点上直接操作：新增子目录、新建技能、上传技能
- `未分组` 目录支持展示与管理

### 2. 技能管理
- 新建技能（自动生成 `skill.md` 模板）
- 删除技能
- 下载技能为 `.zip`
- 双击技能进入文件编辑器（文件/文件夹增删改）

### 3. 技能导入
- 从本地文件夹导入
- 直接上传 `.zip` 导入
- 从 GitHub 仓库/子路径导入
- 从 Skills.sh 源导入

### 4. 检索与排序
- 名称/目录/描述搜索
- 收藏与仅看收藏
- 时间筛选（今天/本周/本月）
- 手动排序（目录内技能上下移动）

### 5. Git 提交与推送
- 页面顶部 `提交/推送` 按钮
- 支持查看变更、填写提交信息、提交并推送
- 若无推送权限，按团队流程提交 PR 即可

## 目录约定

- 代码仓库根目录：`Skills-ContextManager/`
- Web 服务：`Skill-ContextManager/`
- 技能真实存储目录：`MySkillsHUB/skills/`

页面中的新增、删除、导入、编辑，都会直接修改 `MySkillsHUB/skills/` 下的真实文件。

## 快速启动

```bash
cd /Users/admin/Documents/xiangmu/Skills-ContextManager

# 首次执行（安装依赖、生成 mcp_settings）
chmod +x setup.sh
./setup.sh

# 启动 Web 服务
npm --prefix /Users/admin/Documents/xiangmu/Skills-ContextManager/Skill-ContextManager start
```

访问：`http://127.0.0.1:3000`

## 团队协作推荐流程

1. 在页面管理技能（或直接改 `MySkillsHUB/skills/`）
2. 页面点 `提交/推送`（或终端 `git add/commit/push`）
3. 团队成员 `git pull` 获取最新技能库

## MCP 接入

`setup.sh` 会生成 `mcp_settings.json`。把它配置到你的 Agent MCP 客户端中即可。

同时建议把 [`MCP_instructions.md`](MCP_instructions.md) 作为系统提示词规则文件。

## 常见问题

### 页面改动会不会改到代码仓库？
会。改的是 `MySkillsHUB/skills/` 的真实文件。

### 上传后代码里能看到吗？
能。上传成功后会落盘到仓库目录，可直接提交。

### 为什么 `npm start` 报找不到 `package.json`？
你需要在 `Skill-ContextManager/` 子目录启动，或者使用上面的 `npm --prefix ... start` 命令。

## License

MIT
