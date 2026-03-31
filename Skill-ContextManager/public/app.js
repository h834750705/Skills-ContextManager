/* ═══════════════════════════════════════════════════════
   Skill Manager Web — Frontend Application Logic
   ═══════════════════════════════════════════════════════ */

// ── State ──
let librarySkills = [];
let libraryFavFilter = false;
let favorites = JSON.parse(localStorage.getItem("library-favorites") || "{}");
let librarySearchInDesc = false;
let creatingLibrarySkill = false;
let creatingLibraryFolder = false;
let renamingLibraryFolder = false;
let deletingLibraryFolder = false;
let libraryFolders = [];
let currentLibraryFolder = "";
let libraryAllSkills = [];
let libraryLoadSeq = 0;
let skillOrder = JSON.parse(localStorage.getItem("library-skill-order") || "{}");
let libraryTreeExpanded = new Set(
  JSON.parse(localStorage.getItem("library-folder-tree-expanded") || "[]"),
);
let uploadTargetFolder = "";
const UNGROUPED_FOLDER = "__ungrouped__";

// ── Editor State ──
let editorFiles = [];
let editorCurrentFile = null;
let editorDirty = false;
let editorExpandedFolders = new Set();

// ════════════════════════════════════════════ API HELPERS ══════════════════════════════

function resolveApiUrl(inputUrl) {
  if (!String(inputUrl || "").startsWith("/api/")) return inputUrl;
  if (
    typeof window !== "undefined" &&
    window.__SKILL_MANAGER_API_BASE__
  ) {
    return `${window.__SKILL_MANAGER_API_BASE__}${inputUrl}`;
  }
  if (window.location.protocol === "file:") {
    return `http://127.0.0.1:3000${inputUrl}`;
  }
  const isLocalHost =
    window.location.hostname === "127.0.0.1" ||
    window.location.hostname === "localhost";
  if (isLocalHost && window.location.port && window.location.port !== "3000") {
    return `http://127.0.0.1:3000${inputUrl}`;
  }
  return inputUrl;
}

async function api(url, method = "GET", body = null) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body) {
    if (body instanceof FormData) {
      delete opts.headers["Content-Type"]; // Let browser set boundary
      opts.body = body;
    } else {
      opts.body = JSON.stringify(body);
    }
  }
  let res;
  try {
    res = await fetch(resolveApiUrl(url), opts);
  } catch (_) {
    throw new Error(
      "无法连接后端服务。请用命令启动：npm --prefix /Users/admin/Documents/xiangmu/Skills-ContextManager/Skill-ContextManager start",
    );
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: res.statusText }));
    throw new Error(err.error || "API Error");
  }
  return res.json();
}

async function showGitSyncDialog() {
  try {
    const data = await api("/api/git/status");
    const changedPreview =
      data.changes.length === 0
        ? '<div style="font-size:12px;color:var(--overlay0);">当前没有检测到技能库变更。</div>'
        : `<div style="max-height:180px;overflow:auto;border:1px solid var(--surface0);border-radius:6px;padding:8px;font-size:12px;background:var(--mantle);">
            ${data.changes
              .map(
                (c) =>
                  `<div><code>${escapeHtml(c.status || "??")}</code> ${escapeHtml(c.file)}</div>`,
              )
              .join("")}
          </div>`;

    showDialog(`
      <h3>Git 提交与推送</h3>
      <p style="font-size:12px;color:var(--subtext0);margin-bottom:8px;">仓库：<code>${escapeHtml(data.repo_root)}</code></p>
      <p style="font-size:12px;color:var(--subtext0);margin-bottom:8px;">分支：<code>${escapeHtml(data.branch)}</code></p>
      <p style="font-size:12px;color:var(--subtext0);margin-bottom:12px;">远程：<code>${escapeHtml(data.remote || "未配置 origin")}</code></p>
      ${changedPreview}
      <input type="text" id="git-commit-message" placeholder="提交说明，例如：feat: 同步新技能" style="margin-top:12px;" />
      <input type="text" id="git-target-branch" placeholder="目标分支（默认当前分支）" value="${escapeAttr(data.branch || "")}" />
      <div class="dialog-actions">
        <button class="btn" onclick="closeDialog()">取消</button>
        <button class="btn" onclick="gitCommitAndMaybePush(false)">仅提交</button>
        <button class="btn btn-primary" onclick="gitCommitAndMaybePush(true)">提交并推送</button>
      </div>
    `);
  } catch (e) {
    showToast("获取 Git 状态失败：" + e.message, "error");
  }
}

async function gitCommitAndMaybePush(push) {
  const message = document.getElementById("git-commit-message")?.value?.trim();
  const branch = document.getElementById("git-target-branch")?.value?.trim();

  try {
    const result = await api("/api/git/commit-push", "POST", {
      message,
      push,
      branch,
    });

    closeDialog();

    if (result.committed && result.pushed) {
      showToast(
        `已提交并推送：${(result.commit_hash || "").slice(0, 8)} (${result.branch})`,
        "success",
      );
    } else if (result.committed) {
      showToast(
        `已提交：${(result.commit_hash || "").slice(0, 8)} (${result.branch})`,
        "success",
      );
    } else if (result.pushed) {
      showToast(`已推送分支：${result.branch}`, "success");
    } else {
      showToast("没有可提交的技能库变更", "info");
    }
  } catch (e) {
    showToast("Git 操作失败：" + e.message, "error");
  }
}

// ════════════════════════════════════════════ TOAST ══════════════════════════════

function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateX(40px)";
    toast.style.transition = "all 0.3s ease";
    setTimeout(() => toast.remove(), 300);
  }, 3000);
}

// ════════════════════════════════════════════ DIALOG SYSTEM ══════════════════════════════

function showDialog(html) {
  const overlay = document.getElementById("dialog-overlay");
  document.getElementById("dialog-content").innerHTML = html;
  overlay.classList.add("active");
}

function closeDialog() {
  document.getElementById("dialog-overlay").classList.remove("active");
}

document.getElementById("dialog-overlay").addEventListener("click", (e) => {
  if (e.target === e.currentTarget) closeDialog();
});

// ══════════════════════════════ LIBRARY PANEL ══════════════════════════════

function buildFolderQuery(folder = currentLibraryFolder) {
  return folder ? `?folder=${encodeURIComponent(folder)}` : "";
}

function skillFavoriteKey(name, folder = currentLibraryFolder) {
  const scope = folder || "__root__";
  return `skill-${scope}/${name}`;
}

function getSkillOrderScopeKey(folder = currentLibraryFolder) {
  return folder || "__root__";
}

function syncSkillOrderForFolder(folder = currentLibraryFolder, skills = []) {
  const key = getSkillOrderScopeKey(folder);
  const names = skills.map((s) => s.name);
  const current = Array.isArray(skillOrder[key]) ? skillOrder[key] : [];
  const kept = current.filter((name) => names.includes(name));
  const appended = names.filter((name) => !kept.includes(name));
  skillOrder[key] = [...kept, ...appended];
  localStorage.setItem("library-skill-order", JSON.stringify(skillOrder));
  return skillOrder[key];
}

function getDirectChildFolders(parent = currentLibraryFolder) {
  const base = parent ? `${parent}/` : "";
  return libraryFolders
    .filter((folder) => {
      if (!parent) return !folder.includes("/");
      if (!folder.startsWith(base)) return false;
      const rest = folder.slice(base.length);
      return !!rest && !rest.includes("/");
    })
    .map((fullPath) => ({
      fullPath,
      name: parent ? fullPath.slice(base.length) : fullPath,
    }))
    .sort((a, b) => {
      const aUngrouped = a.fullPath === UNGROUPED_FOLDER;
      const bUngrouped = b.fullPath === UNGROUPED_FOLDER;
      if (aUngrouped !== bUngrouped) return aUngrouped ? 1 : -1;
      return getFolderDisplayName(a.name).localeCompare(getFolderDisplayName(b.name));
    });
}

function getFolderDisplayName(folder) {
  return folder === UNGROUPED_FOLDER ? "未分组" : folder;
}

function persistLibraryTreeExpanded() {
  localStorage.setItem(
    "library-folder-tree-expanded",
    JSON.stringify(Array.from(libraryTreeExpanded)),
  );
}

function expandLibraryFolderAncestors(folderPath) {
  const parts = String(folderPath || "").split("/").filter(Boolean);
  let current = "";
  for (let i = 0; i < parts.length - 1; i += 1) {
    current = current ? `${current}/${parts[i]}` : parts[i];
    libraryTreeExpanded.add(current);
  }
}

function remapFolderScopedClientState(oldFolder, newFolder) {
  if (!oldFolder || !newFolder || oldFolder === newFolder) return;
  const oldPrefix = `${oldFolder}/`;

  const nextExpanded = new Set();
  Array.from(libraryTreeExpanded).forEach((folderPath) => {
    if (folderPath === oldFolder) {
      nextExpanded.add(newFolder);
      return;
    }
    if (folderPath.startsWith(oldPrefix)) {
      nextExpanded.add(`${newFolder}${folderPath.slice(oldFolder.length)}`);
      return;
    }
    nextExpanded.add(folderPath);
  });
  libraryTreeExpanded = nextExpanded;
  persistLibraryTreeExpanded();

  const nextOrder = {};
  Object.entries(skillOrder || {}).forEach(([scope, order]) => {
    if (scope === oldFolder) {
      nextOrder[newFolder] = order;
      return;
    }
    if (scope.startsWith(oldPrefix)) {
      nextOrder[`${newFolder}${scope.slice(oldFolder.length)}`] = order;
      return;
    }
    nextOrder[scope] = order;
  });
  skillOrder = nextOrder;
  localStorage.setItem("library-skill-order", JSON.stringify(skillOrder));

  const nextFav = {};
  Object.entries(favorites || {}).forEach(([key, value]) => {
    if (!key.startsWith("skill-")) {
      nextFav[key] = value;
      return;
    }
    const raw = key.slice(6);
    const splitAt = raw.lastIndexOf("/");
    if (splitAt < 0) {
      nextFav[key] = value;
      return;
    }
    const scope = raw.slice(0, splitAt);
    const name = raw.slice(splitAt + 1);
    if (scope === oldFolder) {
      nextFav[`skill-${newFolder}/${name}`] = value;
      return;
    }
    if (scope.startsWith(oldPrefix)) {
      const mappedScope = `${newFolder}${scope.slice(oldFolder.length)}`;
      nextFav[`skill-${mappedScope}/${name}`] = value;
      return;
    }
    nextFav[key] = value;
  });
  favorites = nextFav;
  localStorage.setItem("library-favorites", JSON.stringify(favorites));
}

function pruneFolderScopedClientState(folder) {
  if (!folder) return;
  const prefix = `${folder}/`;

  libraryTreeExpanded = new Set(
    Array.from(libraryTreeExpanded).filter(
      (folderPath) => folderPath !== folder && !folderPath.startsWith(prefix),
    ),
  );
  persistLibraryTreeExpanded();

  const nextOrder = {};
  Object.entries(skillOrder || {}).forEach(([scope, order]) => {
    if (scope === folder || scope.startsWith(prefix)) return;
    nextOrder[scope] = order;
  });
  skillOrder = nextOrder;
  localStorage.setItem("library-skill-order", JSON.stringify(skillOrder));

  const nextFav = {};
  Object.entries(favorites || {}).forEach(([key, value]) => {
    if (!key.startsWith("skill-")) {
      nextFav[key] = value;
      return;
    }
    const raw = key.slice(6);
    const splitAt = raw.lastIndexOf("/");
    if (splitAt < 0) {
      nextFav[key] = value;
      return;
    }
    const scope = raw.slice(0, splitAt);
    if (scope === folder || scope.startsWith(prefix)) return;
    nextFav[key] = value;
  });
  favorites = nextFav;
  localStorage.setItem("library-favorites", JSON.stringify(favorites));
}

function updateLibraryFolderLabel() {
  const text = currentLibraryFolder
    ? `当前目录：${getFolderDisplayName(currentLibraryFolder)}`
    : "当前目录：未选择";
  const topBadge = document.getElementById("top-current-folder-badge");
  if (topBadge) topBadge.textContent = text;
}

function showFolderUploadDialog(folderPath) {
  const folder = String(folderPath || "").trim();
  if (!folder) return;
  showDialog(`
    <h3>上传技能到目录</h3>
    <p style="font-size:12px;color:var(--overlay0);margin-bottom:10px;">目标目录：<code>${escapeHtml(folder)}</code></p>
    <div class="btn-group">
      <button class="btn btn-sm" onclick="startUploadToFolder('${escapeAttr(folder)}','folder')">📂 文件夹</button>
      <button class="btn btn-sm" onclick="startUploadToFolder('${escapeAttr(folder)}','zip')">📦 ZIP</button>
      <button class="btn btn-sm" onclick="startUploadToFolder('${escapeAttr(folder)}','github')">🐙 GitHub</button>
      <button class="btn btn-sm" onclick="startUploadToFolder('${escapeAttr(folder)}','skillssh')">⚡ Skills.sh</button>
    </div>
    <div class="dialog-actions">
      <button class="btn" onclick="closeDialog()">关闭</button>
    </div>
  `);
}

function startUploadToFolder(folderPath, action) {
  const folder = String(folderPath || "").trim();
  if (!folder) return;
  uploadTargetFolder = folder;
  closeDialog();
  changeLibraryFolder(folder);
  if (action === "folder") return triggerFolderImport(folder);
  if (action === "zip") return triggerZipImport(folder);
  if (action === "github") return showGithubImportDialog();
  if (action === "skillssh") return showSkillsShImportDialog();
}

function renderLibraryFolderTree() {
  const container = document.getElementById("library-folder-tree");
  if (!container) return;

  const searchText = (document.getElementById("library-search")?.value || "").trim();
  const searching = !!searchText;
  const showGlobalResults = searching || libraryFavFilter;
  const filteredGlobalSkills = showGlobalResults
    ? applyFilters(libraryAllSkills, { globalMode: true })
    : [];
  const allSkillsByFolder = new Map();
  libraryAllSkills.forEach((skill) => {
    const folder = skill.folder || "";
    if (!allSkillsByFolder.has(folder)) allSkillsByFolder.set(folder, []);
    allSkillsByFolder.get(folder).push(skill);
  });
  const filteredSkillsByFolder = new Map();
  filteredGlobalSkills.forEach((skill) => {
    const folder = skill.folder || currentLibraryFolder || "";
    if (!filteredSkillsByFolder.has(folder)) filteredSkillsByFolder.set(folder, []);
    filteredSkillsByFolder.get(folder).push(skill);
  });
  const currentFolderFilteredSkills = applyFilters(librarySkills, {
    globalMode: false,
  });

  const matchedFolders = new Set();
  if (showGlobalResults) {
    for (const folder of filteredSkillsByFolder.keys()) {
      const parts = String(folder).split("/").filter(Boolean);
      let current = "";
      for (const part of parts) {
        current = current ? `${current}/${part}` : part;
        matchedFolders.add(current);
      }
    }
  }

  const renderSkillNode = (skill, activeFolder = false) => {
    const skillFolder = skill.folder || currentLibraryFolder;
    const hasDescription =
      skill.hasDescription !== undefined ? skill.hasDescription : true;
    const missingDescClass = hasDescription ? "" : "missing-description";
    const isFav = favorites[skillFavoriteKey(skill.name, skillFolder)];
    const canReorder = !showGlobalResults && activeFolder;
    const descriptionText = (skill.description || "").trim();
    const descHtml = descriptionText
      ? `<div class="library-tree-skill-desc">${escapeHtml(descriptionText)}</div>`
      : `<div class="library-tree-skill-desc missing">无描述</div>`;

    let canMoveUp = false;
    let canMoveDown = false;
    if (canReorder) {
      const order = syncSkillOrderForFolder(currentLibraryFolder, librarySkills);
      const idx = order.indexOf(skill.name);
      canMoveUp = idx > 0;
      canMoveDown = idx >= 0 && idx < order.length - 1;
    }

    return `
      <div class="library-tree-skill ${missingDescClass}"
           ondblclick="openSkillEditor('${escapeAttr(skill.name)}', '${escapeAttr(skillFolder)}')"
           title="${hasDescription ? "双击编辑技能" : "frontmatter 缺少 description"}">
        <div class="library-tree-skill-main">
          <span class="fav-star ${isFav ? 'active' : ''}" onclick="event.stopPropagation(); toggleFavorite('${escapeAttr(skill.name)}', '${escapeAttr(skillFolder)}')">${isFav ? '★' : '☆'}</span>
          <div class="library-tree-skill-actions library-tree-skill-actions-inline">
            ${
              canReorder
                ? `<button class="btn btn-icon btn-sm" onclick="event.stopPropagation(); moveSkillOrder('${escapeAttr(skill.name)}', -1)" title="上移" ${canMoveUp ? "" : "disabled"}>↑</button>
                   <button class="btn btn-icon btn-sm" onclick="event.stopPropagation(); moveSkillOrder('${escapeAttr(skill.name)}', 1)" title="下移" ${canMoveDown ? "" : "disabled"}>↓</button>`
                : ""
            }
            <button class="btn btn-icon btn-sm" onclick="event.stopPropagation(); downloadLibrarySkill('${escapeAttr(skill.name)}', '${escapeAttr(skillFolder)}')" title="下载 ZIP">⬇️</button>
            <button class="btn btn-icon btn-sm" onclick="event.stopPropagation(); deleteLibrarySkill('${escapeAttr(skill.name)}', '${escapeAttr(skillFolder)}')" title="删除技能">🗑</button>
          </div>
          <div class="library-tree-skill-content">
            <div class="library-tree-skill-line">
              <span class="library-tree-skill-name">🧩 ${escapeHtml(skill.name)}</span>
              ${
                showGlobalResults
                  ? `<span class="library-tree-skill-folder">${escapeHtml(getFolderDisplayName(skillFolder))}</span>`
                  : ""
              }
            </div>
            ${descHtml}
          </div>
        </div>
      </div>
    `;
  };

  if (libraryFolders.length === 0) {
    container.innerHTML = `
      <div class="library-tree-empty">
        <div>还没有目录</div>
        <button class="btn btn-sm btn-primary" onclick="showNewLibraryFolderDialog('')">+ 新建目录</button>
      </div>`;
    return;
  }

  if (showGlobalResults && filteredGlobalSkills.length === 0) {
    container.innerHTML = `
      <div class="library-tree-header">
        <span>目录树</span>
        <div class="library-tree-header-actions">
          <button class="btn btn-sm tree-root-add" onclick="showNewLibraryFolderDialog('')" title="新建顶级目录">+ 顶级目录</button>
        </div>
      </div>
      <div class="library-tree-empty">
        <div>没有匹配的技能</div>
      </div>`;
    return;
  }

  const renderNodes = (parent = "", depth = 0) => {
    const children = getDirectChildFolders(parent).filter((folder) => {
      if (!showGlobalResults) return true;
      return matchedFolders.has(folder.fullPath);
    });

    return children
      .map((folder) => {
        const subFolders = getDirectChildFolders(folder.fullPath);
        const subFoldersForView = showGlobalResults
          ? subFolders.filter((sub) => matchedFolders.has(sub.fullPath))
          : subFolders;
        const canManageFolder = folder.fullPath !== UNGROUPED_FOLDER;
        const hasChildren = subFoldersForView.length > 0;
        const active = folder.fullPath === currentLibraryFolder;
        let folderSkills = [];
        if (showGlobalResults) {
          folderSkills = filteredSkillsByFolder.get(folder.fullPath) || [];
        } else {
          folderSkills = active
            ? currentFolderFilteredSkills
            : (allSkillsByFolder.get(folder.fullPath) || []).slice();
          if (!active) folderSkills.sort((a, b) => a.name.localeCompare(b.name));
        }
        const hasExpandableContent = hasChildren || folderSkills.length > 0;
        const expanded = showGlobalResults
          ? true
          : hasExpandableContent && libraryTreeExpanded.has(folder.fullPath);
        const showSkills = folderSkills.length > 0 && expanded;

        return `
          <div class="library-tree-node ${active ? "active" : ""}" style="--depth:${depth};">
            <div class="library-tree-row" onclick="openLibraryFolder('${escapeAttr(folder.fullPath)}')" title="${escapeAttr(folder.fullPath)}">
              ${
                hasExpandableContent
                  ? `<button class="btn btn-icon btn-sm tree-toggle" onclick="event.stopPropagation(); toggleLibraryFolderExpand('${escapeAttr(folder.fullPath)}')" title="${expanded ? "折叠" : "展开"}">${expanded ? "▾" : "▸"}</button>`
                  : `<span class="tree-toggle-placeholder"></span>`
              }
              <span class="tree-folder-name">📁 ${escapeHtml(getFolderDisplayName(folder.name))}</span>
              <div class="tree-folder-actions">
                <button class="btn btn-icon btn-sm tree-add" onclick="event.stopPropagation(); showNewLibraryFolderDialog('${escapeAttr(folder.fullPath)}')" title="新增子目录">＋</button>
                ${
                  canManageFolder
                    ? `<button class="btn btn-icon btn-sm tree-rename" onclick="event.stopPropagation(); showRenameLibraryFolderDialog('${escapeAttr(folder.fullPath)}')" title="重命名目录">✏️</button>
                       <button class="btn btn-icon btn-sm tree-delete" onclick="event.stopPropagation(); showDeleteLibraryFolderDialog('${escapeAttr(folder.fullPath)}')" title="删除目录（含目录下技能）">🗑</button>`
                    : ""
                }
                <button class="btn btn-sm tree-create-skill" onclick="event.stopPropagation(); showNewSkillDialogForFolder('${escapeAttr(folder.fullPath)}')" title="在该目录新增技能">新技能</button>
                <button class="btn btn-sm tree-upload" onclick="event.stopPropagation(); showFolderUploadDialog('${escapeAttr(folder.fullPath)}')" title="上传技能到该目录">上传</button>
              </div>
            </div>
            ${
              expanded
                ? `<div class="library-tree-children">
                    ${
                      showSkills
                        ? `<div class="library-tree-skills">${folderSkills
                            .map((skill) => renderSkillNode(skill, active))
                            .join("")}</div>`
                        : ""
                    }
                    ${hasChildren ? renderNodes(folder.fullPath, depth + 1) : ""}
                  </div>`
                : ""
            }
          </div>
        `;
      })
      .join("");
  };

  container.innerHTML = `
    <div class="library-tree-header">
      <span>目录树</span>
      <div class="library-tree-header-actions">
        <button class="btn btn-sm tree-root-add" onclick="showNewLibraryFolderDialog('')" title="新建顶级目录">+ 顶级目录</button>
      </div>
    </div>
    <div class="library-tree-body">
      ${renderNodes("", 0)}
    </div>
  `;
}

function updateLibraryWriteActions() {
  const needsFolder = !currentLibraryFolder;
  const folderRequiredIds = [
    "library-new-btn",
    "library-folder-btn",
    "library-zip-btn",
    "library-github-btn",
    "library-skillssh-btn",
  ];

  folderRequiredIds.forEach((id) => {
    const btn = document.getElementById(id);
    if (!btn) return;
    btn.disabled = needsFolder;
  });
}

function ensureLibraryFolderSelectedForWrite(actionText = "操作") {
  if (currentLibraryFolder) return true;
  showToast(`请先进入一个目录再${actionText}`, "warning");
  return false;
}

function openLibraryFolder(folder) {
  changeLibraryFolder(folder || "");
}

function showNewSkillDialogForFolder(folderPath) {
  const folder = String(folderPath || "").trim();
  if (!folder) return;
  changeLibraryFolder(folder);
  showNewSkillDialog();
}

function toggleLibraryFolderExpand(folder) {
  if (!folder) return;
  if (libraryTreeExpanded.has(folder)) {
    libraryTreeExpanded.delete(folder);
  } else {
    libraryTreeExpanded.add(folder);
  }
  persistLibraryTreeExpanded();
  renderLibraryFolderTree();
}

async function loadLibraryFolders() {
  try {
    const data = await api("/api/skills/folders");
    libraryFolders = (data.folders || []).sort((a, b) => a.localeCompare(b));
    const previous = currentLibraryFolder;
    if (previous && libraryFolders.includes(previous)) {
      currentLibraryFolder = previous;
    } else if (libraryFolders.length > 0) {
      const firstBusinessFolder = libraryFolders.find(
        (folder) => folder !== UNGROUPED_FOLDER,
      );
      currentLibraryFolder = firstBusinessFolder || libraryFolders[0];
    } else {
      currentLibraryFolder = "";
    }

    expandLibraryFolderAncestors(currentLibraryFolder);
    persistLibraryTreeExpanded();
    updateLibraryFolderLabel();
    updateLibraryWriteActions();
    renderLibraryFolderTree();
  } catch (e) {
    showToast("加载目录失败：" + e.message, "error");
  }
}

function changeLibraryFolder(folder) {
  currentLibraryFolder = folder || "";
  // Clear previous folder skills immediately to avoid stale rows while loading.
  librarySkills = [];
  if (currentLibraryFolder) {
    libraryTreeExpanded.add(currentLibraryFolder);
  }
  expandLibraryFolderAncestors(currentLibraryFolder);
  persistLibraryTreeExpanded();
  updateLibraryFolderLabel();
  updateLibraryWriteActions();
  renderLibraryFolderTree();
  loadLibrary();
}

function showNewLibraryFolderDialog(parentFolder = currentLibraryFolder) {
  const rawParent = String(parentFolder || "");
  const parent = rawParent === UNGROUPED_FOLDER ? "" : rawParent;
  const parentHint = parent
    ? `<p style="font-size:12px;color:var(--overlay0);margin-bottom:10px;">父目录：<code>${escapeHtml(parent)}</code></p>`
    : `<p style="font-size:12px;color:var(--overlay0);margin-bottom:10px;">将创建顶级目录</p>`;
  showDialog(`
    <h3>新建技能目录</h3>
    ${parentHint}
    <input type="hidden" id="new-lib-folder-parent" value="${escapeAttr(parent)}">
    <input type="text" id="new-lib-folder-name" placeholder="例如：company-internal" autofocus
           onkeydown="if(event.key==='Enter') createLibraryFolder()">
    <div class="dialog-actions">
      <button class="btn" onclick="closeDialog()">取消</button>
      <button class="btn btn-primary" onclick="createLibraryFolder()">创建</button>
    </div>
  `);
  setTimeout(() => document.getElementById("new-lib-folder-name")?.focus(), 100);
}

async function createLibraryFolder() {
  if (creatingLibraryFolder) return;
  const input = document.getElementById("new-lib-folder-name");
  const parent = document.getElementById("new-lib-folder-parent")?.value || "";
  const folder = input?.value?.trim();
  if (!folder) return showToast("请输入目录名", "error");

  creatingLibraryFolder = true;
  try {
    const result = await api("/api/skills/folders", "POST", {
      folder,
      parent,
    });
    closeDialog();
    await loadLibraryFolders();
    currentLibraryFolder = result.folder || "";
    updateLibraryFolderLabel();
    updateLibraryWriteActions();
    renderLibraryFolderTree();
    showToast(`目录「${currentLibraryFolder}」已创建`, "success");
    await loadLibrary();
  } catch (e) {
    showToast("创建目录失败：" + e.message, "error");
  } finally {
    creatingLibraryFolder = false;
  }
}

function showRenameLibraryFolderDialog(folderPath) {
  const folder = String(folderPath || "").trim();
  if (!folder || folder === UNGROUPED_FOLDER) return;
  const currentName = folder.split("/").filter(Boolean).pop() || folder;
  showDialog(`
    <h3>重命名目录</h3>
    <p style="font-size:12px;color:var(--overlay0);margin-bottom:10px;">当前目录：<code>${escapeHtml(folder)}</code></p>
    <input type="hidden" id="rename-lib-folder-path" value="${escapeAttr(folder)}">
    <input type="text" id="rename-lib-folder-name" value="${escapeAttr(currentName)}" autofocus
           onkeydown="if(event.key==='Enter') renameLibraryFolder()">
    <div class="dialog-actions">
      <button class="btn" onclick="closeDialog()">取消</button>
      <button class="btn btn-primary" onclick="renameLibraryFolder()">保存</button>
    </div>
  `);
  setTimeout(() => {
    const input = document.getElementById("rename-lib-folder-name");
    input?.focus();
    input?.select();
  }, 100);
}

async function renameLibraryFolder() {
  if (renamingLibraryFolder) return;
  const folder = document.getElementById("rename-lib-folder-path")?.value?.trim();
  const newName = document.getElementById("rename-lib-folder-name")?.value?.trim();
  if (!folder) return;
  if (!newName) return showToast("请输入新的目录名", "error");

  renamingLibraryFolder = true;
  try {
    const result = await api("/api/skills/folders", "PATCH", {
      folder,
      newName,
    });
    const nextFolder = result.folder || folder;
    remapFolderScopedClientState(folder, nextFolder);
    if (currentLibraryFolder === folder || currentLibraryFolder.startsWith(`${folder}/`)) {
      currentLibraryFolder = `${nextFolder}${currentLibraryFolder.slice(folder.length)}`;
    }
    closeDialog();
    await loadLibraryFolders();
    await loadLibrary();
    showToast(`目录已重命名为「${getFolderDisplayName(nextFolder)}」`, "success");
  } catch (e) {
    showToast("重命名目录失败：" + e.message, "error");
  } finally {
    renamingLibraryFolder = false;
  }
}

function showDeleteLibraryFolderDialog(folderPath) {
  const folder = String(folderPath || "").trim();
  if (!folder || folder === UNGROUPED_FOLDER) return;
  showDialog(`
    <h3>删除目录</h3>
    <p style="font-size:12px;color:var(--overlay0);margin-bottom:10px;">目录：<code>${escapeHtml(folder)}</code></p>
    <p style="font-size:12px;color:var(--red);line-height:1.5;">
      将删除该目录及其所有子目录和技能文件，此操作不可恢复。
    </p>
    <input type="hidden" id="delete-lib-folder-path" value="${escapeAttr(folder)}">
    <div class="dialog-actions">
      <button class="btn" onclick="closeDialog()">取消</button>
      <button class="btn btn-danger" onclick="confirmDeleteLibraryFolder()">确认删除</button>
    </div>
  `);
}

async function confirmDeleteLibraryFolder() {
  if (deletingLibraryFolder) return;
  const folder = document.getElementById("delete-lib-folder-path")?.value?.trim();
  if (!folder) return;

  deletingLibraryFolder = true;
  try {
    const result = await api(
      `/api/skills/folders?folder=${encodeURIComponent(folder)}`,
      "DELETE",
    );
    pruneFolderScopedClientState(folder);
    if (currentLibraryFolder === folder || currentLibraryFolder.startsWith(`${folder}/`)) {
      currentLibraryFolder = "";
    }
    closeDialog();
    await loadLibraryFolders();
    await loadLibrary();
    const deletedCount = Number(result.deletedSkills || 0);
    const deletedHint = deletedCount > 0 ? `，共删除 ${deletedCount} 个技能` : "";
    showToast(`目录「${folder}」已删除${deletedHint}`, "success");
  } catch (e) {
    showToast("删除目录失败：" + e.message, "error");
  } finally {
    deletingLibraryFolder = false;
  }
}

async function loadLibrary() {
  const loadSeq = ++libraryLoadSeq;
  const targetFolder = currentLibraryFolder;
  try {
    if (!targetFolder) {
      librarySkills = [];
      libraryAllSkills = [];
      if (loadSeq !== libraryLoadSeq) return;
      renderLibrary();
      return;
    }
    const [currentSkills, allSkills] = await Promise.all([
      api(`/api/skills${buildFolderQuery(targetFolder)}`),
      api("/api/skills/all"),
    ]);
    if (loadSeq !== libraryLoadSeq) return;
    if (targetFolder !== currentLibraryFolder) return;
    librarySkills = currentSkills;
    libraryAllSkills = allSkills;
    renderLibrary();
  } catch (e) {
    if (loadSeq !== libraryLoadSeq) return;
    showToast("加载技能库失败：" + e.message, "error");
  }
}

function getLibraryFilters() {
  const sort = document.getElementById("library-sort")?.value || "date-desc";
  const time = document.getElementById("library-time")?.value || "all";
  return { sort, time };
}

function resetFiltersToNewest() {
  const sortSelect = document.getElementById("library-sort");
  const timeSelect = document.getElementById("library-time");
  
  if (sortSelect) sortSelect.value = "date-desc";
  if (timeSelect) timeSelect.value = "all";
  
  libraryFavFilter = false;
  
  const favBtn = document.getElementById("library-fav-btn");
  
  if (favBtn) {
    favBtn.textContent = '☆';
    favBtn.classList.remove('btn-primary');
  }
}

async function refreshLibraryWithNewest() {
  resetFiltersToNewest();
  await loadLibrary();
}

function smartMatch(text, searchTerms) {
  if (!searchTerms.length) return true;
  const normalizedText = text.toLowerCase().replace(/[-_]/g, ' ');
  return searchTerms.every(term => {
    const normalizedTerm = term.toLowerCase().replace(/[-_]/g, ' ');
    return normalizedText.includes(normalizedTerm);
  });
}

function toggleLibrarySearchMode() {
  librarySearchInDesc = !librarySearchInDesc;
  const btn = document.getElementById("library-search-mode");
  if (librarySearchInDesc) {
    btn.classList.add('active');
    btn.title = '描述搜索已开启（点击关闭）';
  } else {
    btn.classList.remove('active');
    btn.title = '在描述中搜索（点击开启）';
  }
  filterLibrary();
}

function applyFilters(items, options = {}) {
  const { globalMode = false } = options;
  const { sort, time } = getLibraryFilters();
  const searchInput = document.getElementById("library-search")?.value?.trim() || "";
  const searchTerms = searchInput ? searchInput.split(/\s+/).filter(Boolean) : [];
  
  // Smart search filter
  let filtered = items.filter((item) => {
    const nameMatch = smartMatch(item.name, searchTerms);
    const folderMatch = smartMatch(item.folder || "", searchTerms);
    const descMatch = librarySearchInDesc && smartMatch(item.description || '', searchTerms);
    return !searchTerms.length || nameMatch || folderMatch || descMatch;
  });
  
  // Time filter
  if (time !== 'all') {
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const weekAgo = new Date(today.getTime() - 7 * 24 * 60 * 60 * 1000);
    const monthAgo = new Date(today.getTime() - 30 * 24 * 60 * 60 * 1000);
    
    filtered = filtered.filter(item => {
      const date = new Date(item.created || item.modified || 0);
      if (time === 'today') return date >= today;
      if (time === 'week') return date >= weekAgo;
      if (time === 'month') return date >= monthAgo;
      return true;
    });
  }
  
  // Favorites filter
  if (libraryFavFilter) {
    filtered = filtered.filter((item) =>
      favorites[skillFavoriteKey(item.name, item.folder || currentLibraryFolder)],
    );
  }
  
  // Sort
  if (sort === "manual" && !globalMode) {
    const order = syncSkillOrderForFolder(currentLibraryFolder, librarySkills);
    const rank = new Map(order.map((name, index) => [name, index]));
    filtered.sort((a, b) => {
      const rankA = rank.has(a.name) ? rank.get(a.name) : Number.MAX_SAFE_INTEGER;
      const rankB = rank.has(b.name) ? rank.get(b.name) : Number.MAX_SAFE_INTEGER;
      if (rankA !== rankB) return rankA - rankB;
      return a.name.localeCompare(b.name);
    });
  } else {
    filtered.sort((a, b) => {
      switch (sort) {
        case 'name-asc':
          return a.name.localeCompare(b.name);
        case 'name-desc':
          return b.name.localeCompare(a.name);
        case 'date-desc':
          return new Date(b.created || b.modified || 0) - new Date(a.created || a.modified || 0);
        case 'date-asc':
          return new Date(a.created || a.modified || 0) - new Date(b.created || b.modified || 0);
        default:
          return 0;
      }
    });
  }
  
  return filtered;
}

function toggleFavorite(name, folder = currentLibraryFolder) {
  const key = skillFavoriteKey(name, folder);
  favorites[key] = !favorites[key];
  localStorage.setItem('library-favorites', JSON.stringify(favorites));
  filterLibrary();
}

function toggleFavFilter() {
  libraryFavFilter = !libraryFavFilter;
  const btn = document.getElementById("library-fav-btn");
  btn.textContent = libraryFavFilter ? '★' : '☆';
  btn.classList.toggle('btn-primary', libraryFavFilter);
  filterLibrary();
}

function renderLibrary() {
  const status = document.getElementById("library-status");
  const searchText = (document.getElementById("library-search")?.value || "")
    .trim();
  const searching = !!searchText;
  const showGlobalResults = searching || libraryFavFilter;

  renderLibraryFolderTree();

  if (!currentLibraryFolder && !showGlobalResults) {
    status.textContent = "0 个目录，0 个技能";
    return;
  }

  if (showGlobalResults) {
    const filtered = applyFilters(libraryAllSkills, { globalMode: true });
    const label = searching ? "搜索结果" : "收藏结果";
    status.textContent = `${label}：${filtered.length} / ${libraryAllSkills.length} 个技能`;
  } else {
    const filteredCurrent = applyFilters(librarySkills, { globalMode: false });
    const currentSort = document.getElementById("library-sort")?.value || "date-desc";
    const manualHint = currentSort === "manual" ? "（自定义顺序）" : "";
    status.textContent = `当前目录：${getFolderDisplayName(currentLibraryFolder)}，${filteredCurrent.length} / ${librarySkills.length} 个技能${manualHint}`;
  }
}

function moveSkillOrder(name, direction) {
  if (!currentLibraryFolder || librarySkills.length < 2) return;
  const key = getSkillOrderScopeKey(currentLibraryFolder);
  const order = syncSkillOrderForFolder(currentLibraryFolder, librarySkills);
  const index = order.indexOf(name);
  const target = index + direction;
  if (index < 0 || target < 0 || target >= order.length) return;

  [order[index], order[target]] = [order[target], order[index]];
  skillOrder[key] = order;
  localStorage.setItem("library-skill-order", JSON.stringify(skillOrder));

  const sortSelect = document.getElementById("library-sort");
  if (sortSelect && sortSelect.value !== "manual") sortSelect.value = "manual";
  renderLibrary();
}

function filterLibrary() {
  renderLibrary();
}

function showNewSkillDialog() {
  if (!ensureLibraryFolderSelectedForWrite("新建技能")) return;
  showDialog(`
    <h3>新建技能库技能</h3>
    <input type="text" id="new-lib-skill-name" placeholder="技能名称..." autofocus
           onkeydown="if(event.key==='Enter') createLibrarySkill()">
    <div class="dialog-actions">
      <button class="btn" onclick="closeDialog()">取消</button>
      <button class="btn btn-primary" onclick="createLibrarySkill()">创建</button>
    </div>
  `);
  setTimeout(() => document.getElementById("new-lib-skill-name")?.focus(), 100);
}

async function createLibrarySkill() {
  if (creatingLibrarySkill) return;
  if (!ensureLibraryFolderSelectedForWrite("新建技能")) return;

  const input = document.getElementById("new-lib-skill-name");
  const name = input?.value?.trim();
  if (!name) return showToast("请输入名称", "error");

  creatingLibrarySkill = true;
  try {
    await api("/api/skills", "POST", { name, folder: currentLibraryFolder });
    closeDialog();
    showToast(`技能「${name}」已创建`, "success");
    await refreshLibraryWithNewest();
  } catch (e) {
    showToast(e.message, "error");
  } finally {
    creatingLibrarySkill = false;
  }
}

async function deleteLibrarySkill(name, folder = currentLibraryFolder) {
  if (
    !confirm(
      `确认从技能库删除「${name}」吗？此操作不可恢复。`,
    )
  )
    return;
  try {
    const query = buildFolderQuery(folder);
    await api(
      `/api/skills/${encodeURIComponent(name)}${query}`,
      "DELETE",
    );
    showToast(`技能「${name}」已删除`, "success");
    await refreshLibraryWithNewest();
  } catch (e) {
    showToast(e.message, "error");
  }
}

function downloadLibrarySkill(name, folder = currentLibraryFolder) {
  const query = buildFolderQuery(folder);
  const url = resolveApiUrl(
    `/api/skills/${encodeURIComponent(name)}/download${query}`,
  );
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${name}.zip`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  showToast(`开始下载：${name}.zip`, "info");
}

// ── Imports (UI) ──

function isArchiveFile(path) {
  return /\.zip$/i.test(path || "");
}

function resolveUploadTarget(file, type) {
  const parts = (file.webkitRelativePath || "").split("/").filter(Boolean);
  if (parts.length < 2) {
    return null;
  }

  if (type === "skill" && parts[0].toLowerCase() === "skills" && parts.length >= 3) {
    return { name: parts[1], relativePath: parts.slice(2).join("/") };
  }

  return { name: parts[0], relativePath: parts.slice(1).join("/") };
}

function sanitizeUploadNameFromFile(filename) {
  const base = (filename || "").replace(/\.zip$/i, "");
  const normalized = base.replace(/[^a-zA-Z0-9_\-.]/g, "_");
  return normalized || "imported-package";
}

async function importZipArchives(files, targetFolder = currentLibraryFolder) {
  const list = Array.from(files || []);
  if (list.length === 0) return;
  if (!targetFolder) {
    showToast("请先选择目录再上传 ZIP", "warning");
    return;
  }

  const endpoint = "/api/skills/import/zip";
  const label = "技能";

  closeDialog();
  showToast(`正在导入 ${list.length} 个${label} ZIP...`, "info");

  let successCount = 0;
  const failures = [];

  for (const file of list) {
    if (!isArchiveFile(file.name)) {
      failures.push(`${file.name}：不是 ZIP 文件`);
      continue;
    }

    const formData = new FormData();
    formData.append("file", file);
    formData.append("name", sanitizeUploadNameFromFile(file.name));
    formData.append("folder", targetFolder);

    try {
      await api(endpoint, "POST", formData);
      successCount += 1;
    } catch (e) {
      failures.push(`${file.name}：${e.message}`);
    }
  }

  if (successCount > 0) {
    showToast(`成功导入 ${successCount} 个${label}`, "success");
    await refreshLibraryWithNewest();
  }

  if (failures.length > 0) {
    const preview = failures.slice(0, 2).join("；");
    const more = failures.length > 2 ? ` 等 ${failures.length} 个失败` : "";
    showToast(`导入失败：${preview}${more}`, "error");
  }
}

// Hidden file input for folders
const folderInput = document.createElement("input");
folderInput.type = "file";
folderInput.webkitdirectory = true;
folderInput.multiple = true;
folderInput.style.display = "none";
document.body.appendChild(folderInput);

const zipInput = document.createElement("input");
zipInput.type = "file";
zipInput.accept = ".zip,application/zip";
zipInput.multiple = true;
zipInput.style.display = "none";
document.body.appendChild(zipInput);

zipInput.addEventListener("change", async (e) => {
  const files = e.target.files;
  if (!files || files.length === 0) return;
  const targetFolder = uploadTargetFolder || currentLibraryFolder;
  await importZipArchives(files, targetFolder);
  uploadTargetFolder = "";
  zipInput.value = "";
});

folderInput.addEventListener("change", async (e) => {
  const files = e.target.files;
  if (!files || files.length === 0) return;
  const targetFolder = uploadTargetFolder || currentLibraryFolder;
  if (!targetFolder) {
    showToast("请先选择目录再上传文件夹", "warning");
    folderInput.value = "";
    uploadTargetFolder = "";
    return;
  }

  const skills = {};
  const skippedArchives = [];

  for (const file of files) {
    const target = resolveUploadTarget(file, "skill");
    if (!target || !target.relativePath) continue;

    if (isArchiveFile(file.name) || isArchiveFile(target.relativePath)) {
      skippedArchives.push(file.name);
      continue;
    }

    if (!skills[target.name]) skills[target.name] = [];
    skills[target.name].push({ file, relativePath: target.relativePath });
  }

  if (skippedArchives.length > 0) {
    showToast(
      `已跳过 ${skippedArchives.length} 个 zip 文件，请先解压后再上传`,
      "warning",
    );
  }

  if (Object.keys(skills).length === 0) {
    showToast("未检测到可导入的技能文件，请选择解压后的技能目录", "error");
    folderInput.value = "";
    return;
  }

  closeDialog();
  showToast(`正在上传 ${Object.keys(skills).length} 个技能...`, "info");

  for (const [skillName, skillFiles] of Object.entries(skills)) {
    const formData = new FormData();
    formData.append("skillName", skillName);
    formData.append("folder", targetFolder);

    const paths = [];
    skillFiles.forEach((entry) => {
      paths.push(entry.relativePath);
    });
    formData.append("paths", JSON.stringify(paths));

    skillFiles.forEach((entry) => {
      formData.append("files", entry.file);
    });

    try {
      await api("/api/skills/import/files", "POST", formData);
    } catch (err) {
      console.error(err);
      showToast(`导入 ${skillName} 失败`, "error");
    }
  }

  showToast("导入完成", "success");
  folderInput.value = "";
  uploadTargetFolder = "";
  await refreshLibraryWithNewest();
});

function triggerFolderImport(folder = currentLibraryFolder) {
  const targetFolder = String(folder || "").trim();
  if (!targetFolder) {
    showToast("请先进入一个目录再上传文件夹", "warning");
    return;
  }
  uploadTargetFolder = targetFolder;
  folderInput.click();
}

function triggerZipImport(folder = currentLibraryFolder) {
  const targetFolder = String(folder || "").trim();
  if (!targetFolder) {
    showToast("请先进入一个目录再上传 ZIP", "warning");
    return;
  }
  uploadTargetFolder = targetFolder;
  zipInput.click();
}

function showGithubImportDialog() {
  if (!ensureLibraryFolderSelectedForWrite("导入 GitHub 技能")) return;
  showDialog(`
    <h3>从 GitHub 导入技能</h3>
    <input type="text" id="github-url" placeholder="https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/tree/main/.claude/skills/ui-ux-pro-max" autofocus
           onkeydown="if(event.key==='Enter') importFromGithub()">
    <input type="text" id="github-name" placeholder="可选：自定义名称">
    <div class="dialog-actions">
      <button class="btn" onclick="closeDialog()">取消</button>
      <button class="btn btn-primary" onclick="importFromGithub()">导入</button>
    </div>
  `);
  setTimeout(() => document.getElementById("github-url")?.focus(), 100);
}

async function importFromGithub() {
  if (!ensureLibraryFolderSelectedForWrite("导入 GitHub 技能")) return;
  const url = document.getElementById("github-url")?.value?.trim();
  const name = document.getElementById("github-name")?.value?.trim();

  if (!url) return showToast("请输入 GitHub URL", "error");

  closeDialog();
  showToast("正在克隆仓库...", "info");

  try {
    await api("/api/skills/import/github", "POST", {
      url,
      name,
      folder: currentLibraryFolder,
    });
    showToast("仓库导入成功", "success");
    await refreshLibraryWithNewest();
  } catch (e) {
    showToast("导入失败：" + e.message, "error");
  }
}

function showSkillsShImportDialog() {
  if (!ensureLibraryFolderSelectedForWrite("导入 Skills.sh 技能")) return;
  showDialog(`
    <h3>从 Skills.sh 导入</h3>
    <p style="font-size: 12px; color: var(--overlay0); margin-bottom: 12px;">
      粘贴 Skills.sh URL，或输入 owner/repo
    </p>
    <input type="text" id="skillssh-name" placeholder="https://skills.sh/owner/repo/skill-name" autofocus autocomplete="off"
           onkeydown="if(event.key==='Enter') importFromSkillsSh()">
    <div class="dialog-actions">
      <button class="btn" onclick="closeDialog()">取消</button>
      <button class="btn btn-primary" onclick="importFromSkillsSh()">导入</button>
    </div>
  `);
  setTimeout(() => document.getElementById("skillssh-name")?.focus(), 100);
}

async function importFromSkillsSh() {
  if (!ensureLibraryFolderSelectedForWrite("导入 Skills.sh 技能")) return;
  const input = document.getElementById("skillssh-name")?.value?.trim();

  if (!input) return showToast("请输入 Skill URL 或路径", "error");

  closeDialog();
  showToast("正在从 Skills.sh 下载技能...", "info");

  try {
    const result = await api("/api/skills/import/skillssh", "POST", {
      skillPath: input,
      folder: currentLibraryFolder,
    });
    if (result.skills && result.skills.length > 1) {
      showToast(result.message, "success");
    } else {
      showToast(`技能「${result.name}」导入成功`, "success");
    }
    await refreshLibraryWithNewest();
  } catch (e) {
    showToast("导入失败：" + e.message, "error");
  }
}

// ══════════════════════════════ SKILL EDITOR MODAL ══════════════════════════════

async function openSkillEditor(skillName, skillFolderOverride = null) {
  editorCurrentFile = null;
  editorDirty = false;
  editorExpandedFolders.clear();
  editorExpandedFolders.add("");
  const effectiveFolder =
    skillFolderOverride !== null && skillFolderOverride !== undefined
      ? skillFolderOverride
      : currentLibraryFolder;

  document.getElementById("editor-skill-title").innerHTML =
    escapeHtml(skillName);

  document.getElementById("skill-editor-modal").dataset.skillName = skillName;
  document.getElementById("skill-editor-modal").dataset.sourceType = "skill";
  document.getElementById("skill-editor-modal").dataset.skillFolder =
    effectiveFolder;

  try {
    const url = `/api/skills/${encodeURIComponent(skillName)}/files${buildFolderQuery(effectiveFolder)}`;
    editorFiles = await api(url);
    renderEditorFiles();
  } catch (e) {
    editorFiles = [];
    renderEditorFiles();
  }

  resetEditorContent();
  document.getElementById("skill-editor-modal").classList.add("active");
}

function closeSkillEditor() {
  if (editorDirty) {
    if (!confirm("有未保存内容，仍然关闭吗？")) return;
  }
  document.getElementById("skill-editor-modal").classList.remove("active");
  editorCurrentFile = null;
  editorDirty = false;
}

document.getElementById("skill-editor-modal").addEventListener("click", (e) => {
  if (e.target === e.currentTarget) closeSkillEditor();
});

// ── Tree View Logic ──

function buildFileTree(files) {
  const root = { name: "root", path: "", type: "directory", children: {} };

  files.forEach((file) => {
    const parts = file.path.split("/");
    let current = root;

    parts.forEach((part, index) => {
      const isLast = index === parts.length - 1;
      const pathSoFar = parts.slice(0, index + 1).join("/");

      if (!current.children[part]) {
        if (isLast && file.type === "file") {
          current.children[part] = {
            name: part,
            path: file.path,
            type: "file",
          };
        } else {
          current.children[part] = {
            name: part,
            path: pathSoFar,
            type: "directory",
            children: {},
          };
        }
      }
      current = current.children[part];
    });
  });
  return root;
}

function renderTree(node, container) {
  const ul = document.createElement("ul");
  ul.className = "tree-list";

  const sortedKeys = Object.keys(node.children || {}).sort((a, b) => {
    const itemA = node.children[a];
    const itemB = node.children[b];
    if (itemA.type !== itemB.type) return itemA.type === "directory" ? -1 : 1;
    return a.localeCompare(b);
  });

  sortedKeys.forEach((key) => {
    const item = node.children[key];
    const li = document.createElement("li");
    li.className = `tree-node ${item.type === "file" ? "leaf" : ""}`;

    if (item.type === "directory") {
      const isExpanded = editorExpandedFolders.has(item.path);
      if (!isExpanded) li.classList.add("collapsed");
    }

    const content = document.createElement("div");
    content.className = `tree-item ${editorCurrentFile === item.path ? "active" : ""}`;
    content.innerHTML = `
            <span class="tree-toggler">▼</span>
            <span class="file-icon">${item.type === "directory" ? "📁" : getFileIcon(item.name)}</span>
            <span class="file-name" title="${escapeAttr(item.path)}">${escapeHtml(item.name)}</span>
            <span class="file-actions-menu">
                <span class="btn-icon btn-sm" onclick="event.stopPropagation(); editorDeleteFileByPath('${escapeAttr(item.path)}')" title="删除">🗑</span>
            </span>
        `;

    content.onclick = (e) => {
      e.stopPropagation();
      if (item.type === "directory") {
        li.classList.toggle("collapsed");
        if (li.classList.contains("collapsed")) {
          editorExpandedFolders.delete(item.path);
        } else {
          editorExpandedFolders.add(item.path);
        }
      } else {
        editorSelectFile(item.path);
      }
    };

    li.appendChild(content);

    if (item.type === "directory") {
      const childrenContainer = document.createElement("div");
      childrenContainer.className = "tree-children";
      renderTree(item, childrenContainer);
      li.appendChild(childrenContainer);
    }

    ul.appendChild(li);
  });

  container.appendChild(ul);
}

function renderEditorFiles() {
  const container = document.getElementById("editor-file-list");
  container.innerHTML = "";

  if (editorFiles.length === 0) {
    container.innerHTML =
      '<div style="padding:12px; color:var(--overlay0); font-size:12px;">暂无文件。</div>';
    return;
  }

  const treeRoot = buildFileTree(editorFiles);
  renderTree(treeRoot, container);
}

function resetEditorContent() {
  document.getElementById("editor-header").style.display = "none";
  document.getElementById("editor-textarea").style.display = "none";
  document.getElementById("editor-empty").style.display = "flex";
  editorCurrentFile = null;
}

async function editorSelectFile(filePath) {
  if (editorDirty) {
    if (!confirm("有未保存内容，仍然切换文件吗？")) return;
  }

  const skillName =
    document.getElementById("skill-editor-modal").dataset.skillName;
  const skillFolder =
    document.getElementById("skill-editor-modal").dataset.skillFolder || "";
  const url = `/api/skills/${encodeURIComponent(skillName)}/file/${encodeURIComponent(filePath)}${buildFolderQuery(skillFolder)}`;

  try {
    const data = await api(url);
    editorCurrentFile = filePath;
    editorDirty = false;

    document.getElementById("editor-filename").textContent = filePath;
    document.getElementById("editor-header").style.display = "flex";
    document.getElementById("editor-empty").style.display = "none";

    const textarea = document.getElementById("editor-textarea");
    textarea.style.display = "block";
    textarea.value = data.content;

    renderEditorFiles();
  } catch (e) {
    showToast("加载文件失败：" + e.message, "error");
  }
}

document.getElementById("editor-textarea").addEventListener("input", () => {
  editorDirty = true;
});

async function editorSaveFile() {
  if (!editorCurrentFile) return;

  const skillName =
    document.getElementById("skill-editor-modal").dataset.skillName;
  const skillFolder =
    document.getElementById("skill-editor-modal").dataset.skillFolder || "";
  const content = document.getElementById("editor-textarea").value;

  const url = `/api/skills/${encodeURIComponent(skillName)}/file/${encodeURIComponent(editorCurrentFile)}${buildFolderQuery(skillFolder)}`;

  try {
    await api(url, "PUT", { content });
    editorDirty = false;
    showToast("文件已保存 ✓", "success");
  } catch (e) {
    showToast("保存失败：" + e.message, "error");
  }
}

function editorNewFile() {
  showDialog(`
    <h3>新建文件</h3>
    <input type="text" id="new-file-path" placeholder="filename.md" autofocus
           onkeydown="if(event.key==='Enter') editorCreateFile()">
    <div class="dialog-actions">
      <button class="btn" onclick="closeDialog()">取消</button>
      <button class="btn btn-primary" onclick="editorCreateFile()">创建</button>
    </div>
  `);
  setTimeout(() => document.getElementById("new-file-path")?.focus(), 100);
}

async function editorCreateFile() {
  const input = document.getElementById("new-file-path");
  const filePath = input?.value?.trim();
  if (!filePath) return showToast("请输入文件名", "error");

  const skillName =
    document.getElementById("skill-editor-modal").dataset.skillName;
  const skillFolder =
    document.getElementById("skill-editor-modal").dataset.skillFolder || "";
  const url = `/api/skills/${encodeURIComponent(skillName)}/file/${encodeURIComponent(filePath)}${buildFolderQuery(skillFolder)}`;

  try {
    await api(url, "PUT", { content: "" });
    closeDialog();
    showToast(`文件「${filePath}」已创建`, "success");
    await reloadEditorFiles();
    editorSelectFile(filePath);
  } catch (e) {
    showToast(e.message, "error");
  }
}

function editorNewFolder() {
  showDialog(`
    <h3>新建文件夹</h3>
    <input type="text" id="new-folder-name" placeholder="folder-name" autofocus
           onkeydown="if(event.key==='Enter') editorCreateFolder()">
    <div class="dialog-actions">
      <button class="btn" onclick="closeDialog()">取消</button>
      <button class="btn btn-primary" onclick="editorCreateFolder()">创建</button>
    </div>
  `);
  setTimeout(() => document.getElementById("new-folder-name")?.focus(), 100);
}

async function editorCreateFolder() {
  const input = document.getElementById("new-folder-name");
  const folderName = input?.value?.trim();
  if (!folderName) return showToast("请输入文件夹名称", "error");

  const skillName =
    document.getElementById("skill-editor-modal").dataset.skillName;
  const skillFolder =
    document.getElementById("skill-editor-modal").dataset.skillFolder || "";
  const filePath = `${folderName}/.gitkeep`;
  const url = `/api/skills/${encodeURIComponent(skillName)}/file/${encodeURIComponent(filePath)}${buildFolderQuery(skillFolder)}`;

  try {
    await api(url, "PUT", { content: "" });
    closeDialog();
    showToast(`文件夹「${folderName}」已创建`, "success");
    editorExpandedFolders.add(folderName);
    await reloadEditorFiles();
  } catch (e) {
    showToast(e.message, "error");
  }
}

async function editorDeleteFileByPath(filePath) {
  if (!confirm(`确认删除「${filePath}」吗？`)) return;
  const skillName =
    document.getElementById("skill-editor-modal").dataset.skillName;
  const skillFolder =
    document.getElementById("skill-editor-modal").dataset.skillFolder || "";
  const url = `/api/skills/${encodeURIComponent(skillName)}/file/${encodeURIComponent(filePath)}${buildFolderQuery(skillFolder)}`;

  try {
    await api(url, "DELETE");
    showToast(`已删除「${filePath}」`, "success");
    if (editorCurrentFile === filePath) resetEditorContent();
    await reloadEditorFiles();
  } catch (e) {
    showToast("删除失败：" + e.message, "error");
  }
}

async function reloadEditorFiles() {
  const skillName =
    document.getElementById("skill-editor-modal").dataset.skillName;
  const skillFolder =
    document.getElementById("skill-editor-modal").dataset.skillFolder || "";
  const url = `/api/skills/${encodeURIComponent(skillName)}/files${buildFolderQuery(skillFolder)}`;
  try {
    editorFiles = await api(url);
  } catch (e) {
    editorFiles = [];
  }
  renderEditorFiles();
}

async function editorDeleteFile() {
  if (!editorCurrentFile) return;
  await editorDeleteFileByPath(editorCurrentFile);
}

// ══════════════════════════════ KEYBOARD SHORTCUTS ══════════════════════════════

document.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.key === "s") {
    e.preventDefault();
    if (
      document.getElementById("skill-editor-modal").classList.contains("active")
    ) {
      editorSaveFile();
    }
  }
  if (e.key === "Escape") {
    if (
      document.getElementById("dialog-overlay").classList.contains("active")
    ) {
      closeDialog();
    } else if (
      document.getElementById("skill-editor-modal").classList.contains("active")
    ) {
      closeSkillEditor();
    }
  }
});

// ══════════════════════════════ UTILITIES ══════════════════════════════

function escapeHtml(str) {
  if (!str) return "";
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

function escapeAttr(str) {
  if (!str) return "";
  return str.replace(/'/g, "\\'").replace(/"/g, "&quot;");
}

function truncate(str, len) {
  if (!str) return "";
  return str.length > len ? str.substring(0, len) + "…" : str;
}

function getFileIcon(filename) {
  const ext = filename.split(".").pop()?.toLowerCase();
  const icons = {
    md: "📝",
    txt: "📄",
    py: "🐍",
    js: "📜",
    json: "📋",
    yaml: "⚙️",
    yml: "⚙️",
    toml: "⚙️",
    sh: "🖥️",
    html: "🌐",
    css: "🎨",
    rs: "🦀",
    ts: "📜",
    gitkeep: "📁",
  };
  return icons[ext] || "📄";
}

async function refreshAll() {
  await loadLibraryFolders();
  await loadLibrary();
  showToast("刷新完成 ✓", "success");
}

// Boot
(async () => {
  await loadLibraryFolders();
  await loadLibrary();
})();
