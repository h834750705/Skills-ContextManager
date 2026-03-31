const express = require("express");
const path = require("path");
const fs = require("fs");
const os = require("os");
const { spawn } = require("child_process");
const multer = require("multer");

const app = express();
const port = 3000;

console.log("DEBUG: Server v3.0 started with debug logging");

// Middleware
app.use(express.json({ limit: "100mb" }));
// Increase limit for JSON (if needed) and URL encoded bodies
app.use(express.urlencoded({ extended: true, limit: "100mb" }));
app.use((req, res, next) => {
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader(
    "Access-Control-Allow-Methods",
    "GET,POST,PUT,PATCH,DELETE,OPTIONS",
  );
  res.setHeader("Access-Control-Allow-Headers", "Content-Type, Authorization");
  if (req.method === "OPTIONS") {
    return res.sendStatus(204);
  }
  return next();
});
app.use(express.static(path.join(__dirname, "public")));

// Multer setup for file uploads (temporarily store in /tmp or memory)
const upload = multer({ dest: os.tmpdir() });

// Storage paths
const REPO_ROOT = path.resolve(__dirname, "..");
const LIBRARY_BASE_PATH = path.join(REPO_ROOT, "MySkillsHUB");
const LIBRARY_SKILLS_PATH = path.join(LIBRARY_BASE_PATH, "skills");
const GIT_SYNC_TARGETS = ["MySkillsHUB/skills"];
const UNGROUPED_FOLDER = "__ungrouped__";

// Ensure directories exist
function ensureDirectories() {
  [LIBRARY_SKILLS_PATH].forEach((dir) => {
    if (!fs.existsSync(dir)) {
      fs.mkdirSync(dir, { recursive: true });
    }
  });
}

function runCommand(command, args, options = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd: options.cwd || REPO_ROOT,
      env: options.env || process.env,
      timeout: options.timeout,
    });

    let stdout = "";
    let stderr = "";

    child.stdout.on("data", (chunk) => {
      stdout += chunk.toString();
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk.toString();
    });
    child.on("error", (error) => {
      reject(error);
    });
    child.on("close", (code) => {
      const result = {
        code,
        stdout: stdout.trim(),
        stderr: stderr.trim(),
      };
      if (code === 0) {
        resolve(result);
      } else {
        const error = new Error(
          result.stderr || result.stdout || `${command} exited with code ${code}`,
        );
        error.result = result;
        reject(error);
      }
    });
  });
}

function sanitizeSkillName(input, fallback = "imported-skill") {
  const raw = String(input || "").trim();
  const cleaned = raw.replace(/[^a-zA-Z0-9_\-.]/g, "_");
  return cleaned || fallback;
}

function isPathInside(parentPath, targetPath) {
  const parent = path.resolve(parentPath);
  const target = path.resolve(targetPath);
  return target === parent || target.startsWith(`${parent}${path.sep}`);
}

function isValidRepoSegment(segment) {
  if (!/^[A-Za-z0-9_.-]+$/.test(segment)) return false;
  if (segment === "." || segment === "..") return false;
  return /[A-Za-z0-9]/.test(segment);
}

function resolveSkillPath(folderPath, rawSkillName) {
  const skillName = String(rawSkillName || "").trim();
  if (!skillName) {
    throw new Error("Skill name is required");
  }
  if (
    skillName === "." ||
    skillName === ".." ||
    skillName.includes("/") ||
    skillName.includes("\\")
  ) {
    throw new Error("Invalid skill name");
  }

  const skillDir = path.join(folderPath, skillName);
  if (!isPathInside(folderPath, skillDir)) {
    throw new Error("Invalid skill path");
  }

  return { skillName, skillDir };
}

function parseGitHubRepoUrl(input) {
  try {
    const parsed = new URL(String(input || "").trim());
    if (parsed.protocol !== "https:" || parsed.hostname !== "github.com") {
      return null;
    }
    const parts = parsed.pathname.split("/").filter(Boolean);
    if (parts.length < 2) return null;
    const owner = parts[0];
    const repo = parts[1].replace(/\.git$/i, "");
    if (!isValidRepoSegment(owner) || !isValidRepoSegment(repo)) {
      return null;
    }
    return { owner, repo, repoUrl: `https://github.com/${owner}/${repo}.git` };
  } catch (_) {
    return null;
  }
}

function parseSkillsSourceInput(input) {
  const text = String(input || "").trim();
  if (!text) return null;

  // https://skills.sh/owner/repo[/skill/path]
  if (/^https?:\/\//i.test(text)) {
    try {
      const parsed = new URL(text);
      if (
        parsed.hostname !== "skills.sh" &&
        parsed.hostname !== "www.skills.sh"
      ) {
        return null;
      }
      const parts = parsed.pathname.split("/").filter(Boolean);
      if (parts.length < 2) return null;
      const owner = parts[0];
      const repo = parts[1];
      const skill = parts.slice(2).join("/");
      if (!isValidRepoSegment(owner) || !isValidRepoSegment(repo)) {
        return null;
      }
      return {
        repoUrl: `https://github.com/${owner}/${repo}`,
        skill: skill || "",
      };
    } catch (_) {
      return null;
    }
  }

  // owner/repo[/skill/path]
  const parts = text.split("/").filter(Boolean);
  if (parts.length >= 2) {
    const owner = parts[0];
    const repo = parts[1];
    const skill = parts.slice(2).join("/");
    if (!isValidRepoSegment(owner) || !isValidRepoSegment(repo)) {
      return null;
    }
    return {
      repoUrl: `https://github.com/${owner}/${repo}`,
      skill: skill || "",
    };
  }

  return null;
}

function cleanupTempUploads(files = []) {
  for (const file of files) {
    if (file?.path && fs.existsSync(file.path)) {
      try {
        fs.unlinkSync(file.path);
      } catch (_) {}
    }
  }
}

function cleanupPath(targetPath) {
  if (!targetPath || !fs.existsSync(targetPath)) return;
  try {
    const stats = fs.statSync(targetPath);
    if (stats.isDirectory()) {
      fs.rmSync(targetPath, { recursive: true, force: true });
    } else {
      fs.unlinkSync(targetPath);
    }
  } catch (_) {}
}

function findPackageRoots(rootDir, markerFiles = []) {
  const roots = [];
  const markerSet = new Set(markerFiles);

  function walk(currentDir) {
    if (!fs.existsSync(currentDir)) return;
    const entries = fs.readdirSync(currentDir, { withFileTypes: true });
    const filenames = new Set(
      entries.filter((e) => e.isFile()).map((e) => e.name),
    );
    const hasMarker = [...markerSet].some((marker) => filenames.has(marker));
    if (hasMarker) {
      roots.push(currentDir);
      return;
    }

    for (const entry of entries) {
      if (!entry.isDirectory()) continue;
      if (entry.name === "__MACOSX" || entry.name.startsWith(".")) continue;
      walk(path.join(currentDir, entry.name));
    }
  }

  walk(rootDir);
  return roots;
}

function sanitizeSkillFolder(folder) {
  const clean = String(folder || "").trim();
  if (!clean) return "";
  const parts = clean
    .split(/[\\/]+/)
    .filter(Boolean)
    .map((seg) => seg.trim())
    .map((seg) => seg.replace(/[<>:"|?*\x00-\x1f]/g, "_"))
    .filter((seg) => seg !== "." && seg !== "..")
    .filter(Boolean);
  return parts.join("/");
}

function hasSkillMarker(dirPath) {
  return (
    fs.existsSync(path.join(dirPath, "skill.md")) ||
    fs.existsSync(path.join(dirPath, "SKILL.md"))
  );
}

function resolveLibraryFolderPath(folderInput = "") {
  const folder = sanitizeSkillFolder(folderInput);
  const folderPath =
    folder === UNGROUPED_FOLDER
      ? LIBRARY_SKILLS_PATH
      : folder
        ? path.join(LIBRARY_SKILLS_PATH, folder)
        : LIBRARY_SKILLS_PATH;

  if (!isPathInside(LIBRARY_SKILLS_PATH, folderPath)) {
    throw new Error("Invalid folder");
  }

  return { folder, folderPath };
}

function listSkillFoldersRecursive(basePath, prefix = "") {
  if (!fs.existsSync(basePath)) return [];

  const folders = [];
  const entries = fs.readdirSync(basePath, { withFileTypes: true });
  for (const entry of entries) {
    if (!entry.isDirectory()) continue;
    if (entry.name.startsWith(".")) continue;
    const fullPath = path.join(basePath, entry.name);
    if (hasSkillMarker(fullPath)) continue;
    const relative = prefix ? `${prefix}/${entry.name}` : entry.name;
    folders.push(relative);
    folders.push(...listSkillFoldersRecursive(fullPath, relative));
  }
  return folders;
}

function countSkillDirsRecursive(basePath) {
  if (!fs.existsSync(basePath)) return 0;
  let total = 0;
  const entries = fs.readdirSync(basePath, { withFileTypes: true });
  for (const entry of entries) {
    if (!entry.isDirectory()) continue;
    if (entry.name.startsWith(".")) continue;
    const fullPath = path.join(basePath, entry.name);
    if (hasSkillMarker(fullPath)) {
      total += 1;
      continue;
    }
    total += countSkillDirsRecursive(fullPath);
  }
  return total;
}

function listLibrarySkillsInFolder(folder) {
  const { folderPath, folder: normalizedFolder } = resolveLibraryFolderPath(
    folder,
  );
  if (!fs.existsSync(folderPath)) return [];

  const entries = fs.readdirSync(folderPath, { withFileTypes: true });
  const scanEntries =
    normalizedFolder === UNGROUPED_FOLDER
      ? entries.filter(
          (e) =>
            e.isDirectory() && hasSkillMarker(path.join(folderPath, e.name)),
        )
      : entries.filter((e) => e.isDirectory());

  return scanEntries
    .filter((e) => hasSkillMarker(path.join(folderPath, e.name)))
    .map((e) => {
      const skillPath = path.join(folderPath, e.name);
      const { description, hasDescription } = extractSkillDescription(skillPath);
      const stats = fs.statSync(skillPath);

      return {
        name: e.name,
        folder,
        description,
        tokens: calculateTokensRecursive(skillPath),
        hasDescription,
        created: stats.birthtime,
        modified: stats.mtime,
      };
    });
}

function canWriteToLibraryFolder(folder) {
  return !!folder;
}

function extractSkillDescription(skillDir) {
  const skillMdPath = path.join(skillDir, "skill.md");
  const SKILLMdPath = path.join(skillDir, "SKILL.md");
  const skillFile = fs.existsSync(skillMdPath) ? skillMdPath : (fs.existsSync(SKILLMdPath) ? SKILLMdPath : null);
  
  if (!skillFile) {
    return { description: "", hasDescription: false };
  }
  try {
    const content = fs.readFileSync(skillFile, "utf-8");
    const frontmatterMatch = content.match(/^---\n([\s\S]*?)\n---/);
    if (frontmatterMatch) {
      const frontmatter = frontmatterMatch[1];
      const descLineMatch = frontmatter.match(/^description:\s*(.*)$/m);
      if (descLineMatch) {
        let descValue = descLineMatch[1].trim();
        const remainingStart = frontmatter.indexOf(descLineMatch[0]) + descLineMatch[0].length;
        const remaining = frontmatter.slice(remainingStart);
        
        if (descValue.startsWith('"')) {
          let fullDesc = descValue.slice(1);
          const endMatch = fullDesc.match(/"\s*$/);
          if (endMatch) {
            fullDesc = fullDesc.slice(0, endMatch.index);
          } else {
            for (const line of remaining.split('\n')) {
              const lineEndMatch = line.match(/"\s*$/);
              if (lineEndMatch) {
                fullDesc += '\n' + line.slice(0, lineEndMatch.index);
                break;
              }
              fullDesc += '\n' + line;
            }
          }
          fullDesc = fullDesc.replace(/\\"/g, '"').replace(/\\'/g, "'");
          return { description: fullDesc.replace(/\s+/g, ' ').trim(), hasDescription: true };
        } else if (descValue.startsWith("'")) {
          let fullDesc = descValue.slice(1);
          const endMatch = fullDesc.match(/'\s*$/);
          if (endMatch) {
            fullDesc = fullDesc.slice(0, endMatch.index);
          } else {
            for (const line of remaining.split('\n')) {
              const lineEndMatch = line.match(/'\s*$/);
              if (lineEndMatch) {
                fullDesc += '\n' + line.slice(0, lineEndMatch.index);
                break;
              }
              fullDesc += '\n' + line;
            }
          }
          fullDesc = fullDesc.replace(/\\"/g, '"').replace(/\\'/g, "'");
          return { description: fullDesc.replace(/\s+/g, ' ').trim(), hasDescription: true };
        } else {
          return { description: descValue, hasDescription: true };
        }
      }
    }
    return { description: "", hasDescription: false };
  } catch (_) {
    return { description: "", hasDescription: false };
  }
}

// Helper: list files recursively
function listFilesRecursive(dirPath, basePath) {
  const results = [];
  if (!fs.existsSync(dirPath)) return results;

  const entries = fs.readdirSync(dirPath, { withFileTypes: true });
  for (const entry of entries) {
    const fullPath = path.join(dirPath, entry.name);
    const relativePath = path.relative(basePath, fullPath);
    if (entry.isDirectory()) {
      results.push({ name: entry.name, path: relativePath, type: "directory" });
      results.push(...listFilesRecursive(fullPath, basePath));
    } else {
      try {
        const stats = fs.statSync(fullPath);
        results.push({
          name: entry.name,
          path: relativePath,
          type: "file",
          size: stats.size,
          modified: stats.mtime.toISOString(),
        });
      } catch (e) {
        // Skip files that can't be accessed (broken symlinks, permissions, etc.)
        console.log(
          `DEBUG: Skipping file that cannot be accessed: ${fullPath} - ${e.message}`,
        );
      }
    }
  }
  return results;
}

// Helper: Calculate approx tokens (4 chars = 1 token) recursively
function calculateTokensRecursive(dirPath) {
  let count = 0;
  if (!fs.existsSync(dirPath)) return 0;

  const entries = fs.readdirSync(dirPath, { withFileTypes: true });
  for (const entry of entries) {
    const fullPath = path.join(dirPath, entry.name);
    if (entry.isDirectory()) {
      count += calculateTokensRecursive(fullPath);
    } else {
      // Basic text file check
      const ext = path.extname(entry.name).toLowerCase();
      const textExts = [
        ".md",
        ".txt",
        ".js",
        ".ts",
        ".py",
        ".json",
        ".html",
        ".css",
        ".c",
        ".cpp",
        ".h",
        ".java",
        ".go",
        ".rs",
        ".sh",
        ".yaml",
        ".yml",
      ];
      if (textExts.includes(ext) || entry.name === ".gitkeep") {
        try {
          const content = fs.readFileSync(fullPath, "utf-8");
          count += Math.ceil(content.length / 4);
        } catch (_) {}
      }
    }
  }
  return count;
}

// ──────────────────────── LIBRARY SKILL ENDPOINTS ────────────────────────

// GET /api/skills/folders – list all skill folders (recursive)
app.get("/api/skills/folders", (req, res) => {
  if (!fs.existsSync(LIBRARY_SKILLS_PATH)) {
    return res.json({ folders: [] });
  }

  const folders = listSkillFoldersRecursive(LIBRARY_SKILLS_PATH);
  if (listLibrarySkillsInFolder(UNGROUPED_FOLDER).length > 0) {
    folders.unshift(UNGROUPED_FOLDER);
  }
  folders.sort((a, b) => a.localeCompare(b));

  res.json({ folders });
});

// POST /api/skills/folders – create folder (supports parent folder)
app.post("/api/skills/folders", (req, res) => {
  const rawFolder = String(req.body?.folder || "").trim();
  const folderName = sanitizeSkillFolder(rawFolder);
  let parent = sanitizeSkillFolder(req.body?.parent);
  if (parent === UNGROUPED_FOLDER) {
    parent = "";
  }

  if (!folderName) {
    return res.status(400).json({ error: "Folder is required" });
  }
  if (folderName.includes("/")) {
    return res
      .status(400)
      .json({ error: "Folder name must be a single segment" });
  }

  const { folderPath: parentPath } = resolveLibraryFolderPath(parent);
  if (parent && !fs.existsSync(parentPath)) {
    return res.status(404).json({ error: "Parent folder not found" });
  }

  const folder = parent ? `${parent}/${folderName}` : folderName;
  const { folderPath } = resolveLibraryFolderPath(folder);
  if (fs.existsSync(folderPath)) {
    return res.status(409).json({ error: "Folder already exists" });
  }

  fs.mkdirSync(folderPath, { recursive: true });
  res.status(201).json({ success: true, folder });
});

// PATCH /api/skills/folders – rename folder (keeps parent, changes leaf name)
app.patch("/api/skills/folders", (req, res) => {
  const folder = sanitizeSkillFolder(req.body?.folder);
  const newName = sanitizeSkillFolder(req.body?.newName);

  if (!folder || folder === UNGROUPED_FOLDER) {
    return res.status(400).json({ error: "Folder is required" });
  }
  if (!newName) {
    return res.status(400).json({ error: "New folder name is required" });
  }
  if (newName.includes("/")) {
    return res
      .status(400)
      .json({ error: "New folder name must be a single segment" });
  }
  if (newName === UNGROUPED_FOLDER) {
    return res.status(400).json({ error: "Invalid folder name" });
  }

  const { folderPath: sourcePath } = resolveLibraryFolderPath(folder);
  if (!fs.existsSync(sourcePath)) {
    return res.status(404).json({ error: "Folder not found" });
  }

  const segments = folder.split("/").filter(Boolean);
  const parent = segments.slice(0, -1).join("/");
  const targetFolder = parent ? `${parent}/${newName}` : newName;
  if (targetFolder === folder) {
    return res.json({ success: true, folder, oldFolder: folder });
  }

  const { folderPath: targetPath } = resolveLibraryFolderPath(targetFolder);
  if (fs.existsSync(targetPath)) {
    return res.status(409).json({ error: "Target folder already exists" });
  }

  fs.renameSync(sourcePath, targetPath);
  return res.json({ success: true, folder: targetFolder, oldFolder: folder });
});

// DELETE /api/skills/folders – delete folder recursively (including all skills)
app.delete("/api/skills/folders", (req, res) => {
  const folder = sanitizeSkillFolder(req.query?.folder || req.body?.folder);

  if (!folder || folder === UNGROUPED_FOLDER) {
    return res.status(400).json({ error: "Folder is required" });
  }

  const { folderPath } = resolveLibraryFolderPath(folder);
  if (!fs.existsSync(folderPath)) {
    return res.status(404).json({ error: "Folder not found" });
  }
  if (!fs.statSync(folderPath).isDirectory()) {
    return res.status(400).json({ error: "Folder path is not a directory" });
  }

  const deletedSkills = countSkillDirsRecursive(folderPath);
  fs.rmSync(folderPath, { recursive: true, force: true });
  return res.json({ success: true, folder, deletedSkills });
});

// GET /api/skills – list all library skills (supports ?folder=xxx)
app.get("/api/skills", (req, res) => {
  const { folder, folderPath } = resolveLibraryFolderPath(req.query.folder);
  if (!folder) return res.json([]);
  if (!fs.existsSync(folderPath)) return res.json([]);
  res.json(listLibrarySkillsInFolder(folder));
});

// GET /api/skills/all – list all skills with folder info (for global search/sort)
app.get("/api/skills/all", (req, res) => {
  if (!fs.existsSync(LIBRARY_SKILLS_PATH)) return res.json([]);
  const folders = listSkillFoldersRecursive(LIBRARY_SKILLS_PATH);
  const skills = [
    ...listLibrarySkillsInFolder(UNGROUPED_FOLDER),
    ...folders.flatMap((folder) => listLibrarySkillsInFolder(folder)),
  ];
  res.json(skills);
});

// GET /api/skills/:name/files – list files in a skill
app.get("/api/skills/:name/files", (req, res) => {
  const { folderPath } = resolveLibraryFolderPath(req.query.folder);
  let skillDir;
  try {
    ({ skillDir } = resolveSkillPath(folderPath, req.params.name));
  } catch (e) {
    return res.status(400).json({ error: e.message });
  }
  if (!fs.existsSync(skillDir))
    return res.status(404).json({ error: "Skill not found" });
  res.json(listFilesRecursive(skillDir, skillDir));
});

// GET /api/skills/:name/files/* – read a specific skill file
app.get("/api/skills/:name/file/*", (req, res) => {
  const { folderPath } = resolveLibraryFolderPath(req.query.folder);
  const relativePath = req.params[0];
  let skillDir;
  try {
    ({ skillDir } = resolveSkillPath(folderPath, req.params.name));
  } catch (e) {
    return res.status(400).json({ error: e.message });
  }
  const filePath = path.join(skillDir, relativePath);
  if (!isPathInside(skillDir, filePath)) {
    return res.status(403).json({ error: "Invalid path" });
  }

  if (!fs.existsSync(filePath))
    return res.status(404).json({ error: "File not found" });

  try {
    const content = fs.readFileSync(filePath, "utf-8");
    res.json({ path: relativePath, content });
  } catch (e) {
    res.status(500).json({ error: "Error reading file" });
  }
});

// PUT /api/skills/:name/file/* – write/update a skill file
app.put("/api/skills/:name/file/*", (req, res) => {
  const { folderPath } = resolveLibraryFolderPath(req.query.folder);
  const relativePath = req.params[0];
  let skillDir;
  try {
    ({ skillDir } = resolveSkillPath(folderPath, req.params.name));
  } catch (e) {
    return res.status(400).json({ error: e.message });
  }
  const filePath = path.join(skillDir, relativePath);
  if (!isPathInside(skillDir, filePath)) {
    return res.status(403).json({ error: "Invalid path" });
  }

  // Ensure parent directory exists
  const parentDir = path.dirname(filePath);
  fs.mkdirSync(parentDir, { recursive: true });

  try {
    fs.writeFileSync(filePath, req.body.content || "", "utf-8");
    res.json({ success: true, path: relativePath });
  } catch (e) {
    res.status(500).json({ error: "Error writing file" });
  }
});

// DELETE /api/skills/:name/file/* – delete a skill file
app.delete("/api/skills/:name/file/*", (req, res) => {
  const { folderPath } = resolveLibraryFolderPath(req.query.folder);
  const relativePath = req.params[0];
  let skillDir;
  try {
    ({ skillDir } = resolveSkillPath(folderPath, req.params.name));
  } catch (e) {
    return res.status(400).json({ error: e.message });
  }
  const filePath = path.join(skillDir, relativePath);
  if (!isPathInside(skillDir, filePath)) {
    return res.status(403).json({ error: "Invalid path" });
  }

  if (!fs.existsSync(filePath))
    return res.status(404).json({ error: "File not found" });

  try {
    const stats = fs.statSync(filePath);
    if (stats.isDirectory()) {
      fs.rmSync(filePath, { recursive: true, force: true });
    } else {
      fs.unlinkSync(filePath);
    }
    res.json({ success: true });
  } catch (e) {
    res.status(500).json({ error: "Error deleting file" });
  }
});

// POST /api/skills – create a new skill folder
app.post("/api/skills", (req, res) => {
  const { name } = req.body;
  if (!name) return res.status(400).json({ error: "Name is required" });

  const { folder, folderPath } = resolveLibraryFolderPath(req.body?.folder);
  if (!canWriteToLibraryFolder(folder)) {
    return res.status(400).json({ error: "Folder is required" });
  }
  if (!fs.existsSync(folderPath)) fs.mkdirSync(folderPath, { recursive: true });

  let skillName;
  let skillDir;
  try {
    ({ skillName, skillDir } = resolveSkillPath(folderPath, name));
  } catch (e) {
    return res.status(400).json({ error: e.message });
  }
  if (fs.existsSync(skillDir)) {
    return res.status(409).json({ error: "Skill already exists" });
  }

  try {
    fs.mkdirSync(skillDir);
  } catch (e) {
    if (e.code === "EEXIST") {
      return res.status(409).json({ error: "Skill already exists" });
    }
    return res.status(500).json({ error: "Failed to create skill folder" });
  }

  fs.writeFileSync(
    path.join(skillDir, "skill.md"),
    `---\nname: ${skillName}\ndescription: Description of the ${skillName} skill.\n---\n\n# ${skillName}\n\nMain skill instructions go here.`,
    "utf-8",
  );

  res.status(201).json({
    name: skillName,
    folder,
    description: `Description of the ${skillName} skill.`,
  });
});

// DELETE /api/skills/:name – delete a skill
app.delete("/api/skills/:name", (req, res) => {
  const { folderPath } = resolveLibraryFolderPath(req.query.folder);
  let skillDir;
  try {
    ({ skillDir } = resolveSkillPath(folderPath, req.params.name));
  } catch (e) {
    return res.status(400).json({ error: e.message });
  }
  if (!fs.existsSync(skillDir))
    return res.status(404).json({ error: "Skill not found" });

  fs.rmSync(skillDir, { recursive: true, force: true });
  res.json({ success: true });
});

// GET /api/skills/:name/download – download a skill as zip
app.get("/api/skills/:name/download", async (req, res) => {
  const { folderPath } = resolveLibraryFolderPath(req.query.folder);
  let skillName;
  let skillDir;
  try {
    ({ skillName, skillDir } = resolveSkillPath(folderPath, req.params.name));
  } catch (e) {
    return res.status(400).json({ error: e.message });
  }

  if (!isPathInside(folderPath, skillDir)) {
    return res.status(403).json({ error: "Invalid path" });
  }
  if (!fs.existsSync(skillDir)) {
    return res.status(404).json({ error: "Skill not found" });
  }

  const safeName = String(skillName || "skill").replace(/[^a-zA-Z0-9_.-]/g, "_");
  const tempZipPath = path.join(
    os.tmpdir(),
    `skill-download-${Date.now()}-${Math.random().toString(36).slice(2, 10)}.zip`,
  );

  try {
    await runCommand("zip", ["-r", "-q", tempZipPath, skillName], {
      cwd: folderPath,
    });
  } catch (e) {
    cleanupPath(tempZipPath);
    return res.status(500).json({
      error: "Failed to create zip archive",
      detail: e.message,
    });
  }

  return res.download(tempZipPath, `${safeName}.zip`, () => {
    cleanupPath(tempZipPath);
  });
});

// POST /api/skills/import/github – import from GitHub
app.post("/api/skills/import/github", async (req, res) => {
  const { url, name } = req.body || {};
  const { folder, folderPath: skillFolderPath } = resolveLibraryFolderPath(
    req.body?.folder,
  );
  if (!canWriteToLibraryFolder(folder)) {
    return res.status(400).json({ error: "Folder is required" });
  }
  if (!fs.existsSync(skillFolderPath)) {
    fs.mkdirSync(skillFolderPath, { recursive: true });
  }
  if (!url) return res.status(400).json({ error: "URL is required" });
  console.log(`DEBUG: GitHub import request: URL=${url}, Name=${name}`);

  const githubTreeRegex =
    /^https:\/\/github\.com\/([^\/]+)\/([^\/]+)\/tree\/([^\/]+)\/(.+)$/;
  const treeMatch = String(url).trim().match(githubTreeRegex);

  if (treeMatch) {
    const [, owner, repo, branch, repoFolderPath] = treeMatch;
    const cleanName = sanitizeSkillName(
      name || path.basename(repoFolderPath),
      "imported-skill",
    );
    const skillDir = path.join(skillFolderPath, cleanName);
    if (fs.existsSync(skillDir)) {
      return res.status(409).json({ error: `Skill "${cleanName}" already exists` });
    }

    const tempDir = path.join(
      os.tmpdir(),
      `github-download-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`,
    );
    const zipPath = `${tempDir}.zip`;
    const archiveUrl = `https://api.github.com/repos/${owner}/${repo}/zipball/${branch}`;

    try {
      await runCommand("curl", ["-L", archiveUrl, "-o", zipPath], {
        timeout: 120000,
      });
      await runCommand("unzip", ["-q", zipPath, "-d", tempDir], {
        timeout: 120000,
      });

      const extractedDirs = fs
        .readdirSync(tempDir, { withFileTypes: true })
        .filter((dirent) => dirent.isDirectory());
      if (extractedDirs.length === 0) {
        return res.status(500).json({ error: "No directories found in archive" });
      }

      const extractedRepoDir = path.join(tempDir, extractedDirs[0].name);
      const sourcePath = path.join(extractedRepoDir, repoFolderPath);
      if (!fs.existsSync(sourcePath)) {
        return res.status(500).json({
          error: `Path does not exist in repository: ${repoFolderPath}`,
        });
      }

      fs.cpSync(sourcePath, skillDir, { recursive: true });
      return res.json({ success: true, name: cleanName, folder });
    } catch (e) {
      cleanupPath(skillDir);
      return res.status(500).json({
        error: "GitHub tree import failed: " + e.message,
      });
    } finally {
      cleanupPath(zipPath);
      cleanupPath(tempDir);
    }
  }

  const repoInfo = parseGitHubRepoUrl(url);
  if (!repoInfo) {
    return res.status(400).json({
      error: "Invalid GitHub repository URL (must be https://github.com/owner/repo)",
    });
  }

  const cleanName = sanitizeSkillName(name || repoInfo.repo, "imported-skill");
  const skillDir = path.join(skillFolderPath, cleanName);
  if (fs.existsSync(skillDir)) {
    return res.status(409).json({ error: `Skill "${cleanName}" already exists` });
  }

  try {
    console.log(`DEBUG: Cloning ${repoInfo.repoUrl} to ${skillDir}`);
    await runCommand("git", ["clone", repoInfo.repoUrl, skillDir], {
      timeout: 180000,
    });
    cleanupPath(path.join(skillDir, ".git"));
    return res.json({ success: true, name: cleanName, folder });
  } catch (e) {
    cleanupPath(skillDir);
    return res.status(500).json({ error: "Git clone failed: " + e.message });
  }
});

// POST /api/skills/import/skillssh – import from Skills.sh
app.post("/api/skills/import/skillssh", async (req, res) => {
  let { skillPath } = req.body;
  const { folder, folderPath } = resolveLibraryFolderPath(req.body?.folder);
  if (!canWriteToLibraryFolder(folder)) {
    return res.status(400).json({ error: "Folder is required" });
  }
  if (!fs.existsSync(folderPath)) fs.mkdirSync(folderPath, { recursive: true });
  console.log(`DEBUG: Skills.sh import request (raw): skillPath=${skillPath}`);
  if (!skillPath)
    return res.status(400).json({ error: "Skill path is required" });

  // Clean up the URL - handle duplicates from browser autofill
  skillPath = skillPath.trim();

  // If URL appears multiple times, take only the first occurrence
  if (skillPath.includes("https://skills.sh/")) {
    const matches = skillPath.match(/https:\/\/skills\.sh\/[^\s]+/g);
    if (matches && matches.length > 0) {
      skillPath = matches[0].replace(/\/+$/, "");
    }
  }

  console.log(
    `DEBUG: Skills.sh import request (cleaned): skillPath=${skillPath}`,
  );

  const parsedSource = parseSkillsSourceInput(skillPath);
  if (!parsedSource) {
    return res.status(400).json({
      error: "Invalid skill path format. Use skills.sh URL or owner/repo",
    });
  }

  const tempDir = path.join(
    os.tmpdir(),
    `skillssh-download-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`,
  );
  fs.mkdirSync(tempDir, { recursive: true });

  const npxArgs = ["skills", "add", parsedSource.repoUrl];
  if (parsedSource.skill) {
    npxArgs.push("--skill", parsedSource.skill);
  }
  npxArgs.push("--all");

  try {
    const result = await runCommand("npx", npxArgs, {
      cwd: tempDir,
      timeout: 180000,
      env: {
        ...process.env,
        DISABLE_TELEMETRY: "1",
      },
    });
    console.log(`DEBUG: npx skills output:\n${result.stdout}`);

    let skillsDir = path.join(tempDir, ".agents", "skills");
    if (!fs.existsSync(skillsDir)) {
      const altDirs = [
        path.join(tempDir, ".skills"),
        path.join(tempDir, ".claude", "skills"),
      ];
      const foundAlt = altDirs.find((dir) => fs.existsSync(dir));
      if (foundAlt) {
        skillsDir = foundAlt;
        console.log(`DEBUG: Found skills at alternative location: ${foundAlt}`);
      }
    }

    if (!fs.existsSync(skillsDir)) {
      const output = `${result.stdout}\n${result.stderr || ""}`;
      const errorMsg = output.includes("No valid skills found")
        ? "No valid skills found. The package may not contain properly formatted skills."
        : "Failed to install skills";
      return res.status(500).json({ error: errorMsg });
    }

    const skillDirs = fs
      .readdirSync(skillsDir, { withFileTypes: true })
      .filter((e) => e.isDirectory())
      .map((e) => e.name);
    console.log(`DEBUG: Installed skills: ${skillDirs.join(", ")}`);

    if (skillDirs.length === 0) {
      return res.status(500).json({ error: "No skills were installed" });
    }

    const importedSkills = [];
    for (const skillName of skillDirs) {
      const sourceDir = path.join(skillsDir, skillName);
      const destDir = path.join(folderPath, skillName);

      if (fs.existsSync(destDir)) {
        console.log(`DEBUG: Skill "${skillName}" already exists, skipping`);
        continue;
      }

      fs.cpSync(sourceDir, destDir, { recursive: true });
      importedSkills.push(skillName);
      console.log(`DEBUG: Imported skill: ${skillName}`);
    }

    if (importedSkills.length === 0) {
      return res.status(409).json({ error: "All skills already exist in library" });
    }

    return res.json({
      success: true,
      name: importedSkills[0],
      folder,
      skills: importedSkills,
      message:
        importedSkills.length > 1
          ? `Imported ${importedSkills.length} skills: ${importedSkills.join(", ")}`
          : `Imported skill: ${importedSkills[0]}`,
    });
  } catch (e) {
    return res.status(500).json({
      error: "Failed to install skills: " + e.message,
    });
  } finally {
    cleanupPath(tempDir);
  }
});

// POST /api/skills/import/files – upload folder contents
app.post("/api/skills/import/files", upload.array("files"), (req, res) => {
  console.log(
    `DEBUG: File import request. Body keys: ${Object.keys(req.body)}`,
  );

  const { skillName } = req.body; // paths is JSON string array
  const { folder, folderPath } = resolveLibraryFolderPath(req.body?.folder);
  if (!canWriteToLibraryFolder(folder)) {
    cleanupTempUploads(req.files);
    return res.status(400).json({ error: "Folder is required" });
  }
  if (!fs.existsSync(folderPath)) fs.mkdirSync(folderPath, { recursive: true });
  let filePaths = [];
  try {
    filePaths = JSON.parse(req.body.paths || "[]");
  } catch (e) {
    console.error(`DEBUG: Failed to parse paths: ${req.body.paths}`, e);
  }

  console.log(
    `DEBUG: Importing skill "${skillName}". Files: ${req.files?.length}, Paths: ${filePaths.length}`,
  );

  if (!skillName || !req.files || req.files.length === 0) {
    console.log("DEBUG: Missing skillName or files");
    cleanupTempUploads(req.files);
    return res.status(400).json({ error: "Missing skill name or files" });
  }

  const cleanName = skillName.replace(/[^a-zA-Z0-9_\-\.]/g, "_");
  const skillDir = path.join(folderPath, cleanName);

  if (fs.existsSync(skillDir)) {
    // Allow overwriting/merging? For now, if "new skill", check conflict. If generic import, maybe merge.
    // Let's assume this is "Create new skill from folder".
    cleanupTempUploads(req.files);
    return res
      .status(409)
      .json({ error: `Skill "${cleanName}" already exists` });
  }

  fs.mkdirSync(skillDir, { recursive: true });

  try {
    const resolvedPaths = req.files.map((file, index) =>
      (filePaths[index] || file.originalname).replace(/^[/\\]+/, ""),
    );

    if (resolvedPaths.some((p) => p.toLowerCase().endsWith(".zip"))) {
      cleanupTempUploads(req.files);
      fs.rmSync(skillDir, { recursive: true, force: true });
      return res.status(400).json({
        error:
          "Zip archives are not supported in folder import. Please extract them first.",
      });
    }

    for (let index = 0; index < req.files.length; index += 1) {
      const file = req.files[index];
      const relativePath = resolvedPaths[index];
      const destPath = path.join(skillDir, relativePath);

      console.log(
        `DEBUG: Processing file ${index}: tmp=${file.path}, dest=${destPath}`,
      );

      // Security check
      if (!isPathInside(skillDir, destPath)) {
        console.warn(`DEBUG: Path traversal detected: ${destPath}`);
        cleanupTempUploads(req.files.slice(index));
        fs.rmSync(skillDir, { recursive: true, force: true });
        return res.status(403).json({ error: "Invalid path" });
      }

      const parentDir = path.dirname(destPath);
      if (!fs.existsSync(parentDir))
        fs.mkdirSync(parentDir, { recursive: true });

      // Move file (handle cross-device EXDEV)
      try {
        fs.renameSync(file.path, destPath);
      } catch (e) {
        if (e.code === "EXDEV") {
          console.log(
            `DEBUG: EXDEV detected for ${file.path} -> ${destPath}. Using copy+unlink.`,
          );
          fs.copyFileSync(file.path, destPath);
          fs.unlinkSync(file.path);
        } else {
          console.error(`DEBUG: Rename failed for ${file.path}:`, e);
          throw e;
        }
      }
    }

    console.log(`DEBUG: Import successful for ${cleanName}`);
    res.json({ success: true, name: cleanName, folder });
  } catch (error) {
    cleanupTempUploads(req.files);
    fs.rmSync(skillDir, { recursive: true, force: true });
    console.error(`DEBUG: Error during file import:`, error);
    res.status(500).json({ error: "File import failed: " + error.message });
  }
});

// POST /api/skills/import/zip – import a skill from zip archive
app.post("/api/skills/import/zip", upload.single("file"), async (req, res) => {
  const file = req.file;
  const requestedName = (req.body?.name || "").trim();
  const { folder, folderPath } = resolveLibraryFolderPath(req.body?.folder);
  if (!canWriteToLibraryFolder(folder)) {
    cleanupTempUploads(file ? [file] : []);
    return res.status(400).json({ error: "Folder is required" });
  }
  if (!fs.existsSync(folderPath)) fs.mkdirSync(folderPath, { recursive: true });

  if (!file) {
    return res.status(400).json({ error: "Zip file is required" });
  }
  if (path.extname(file.originalname || "").toLowerCase() !== ".zip") {
    cleanupTempUploads([file]);
    return res.status(400).json({ error: "Only .zip files are supported" });
  }

  const tempDir = path.join(
    os.tmpdir(),
    `skills-zip-import-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`,
  );
  fs.mkdirSync(tempDir, { recursive: true });
  try {
    await runCommand("unzip", ["-q", file.path, "-d", tempDir], {
      timeout: 120000,
    });

    const roots = findPackageRoots(tempDir, ["skill.md", "SKILL.md"]);
    if (roots.length === 0) {
      return res.status(400).json({
        error: "No valid skill found in zip (missing skill.md/SKILL.md)",
      });
    }
    if (roots.length > 1) {
      return res.status(400).json({
        error:
          "Multiple skills found in zip. Please upload one skill archive at a time.",
      });
    }

    const sourceDir = roots[0];
    const zipBaseName = path.basename(
      file.originalname || "imported-skill.zip",
      path.extname(file.originalname || ""),
    );
    const defaultName = sourceDir === tempDir ? zipBaseName : path.basename(sourceDir);
    const resolvedName = sanitizeSkillName(
      requestedName || defaultName || zipBaseName,
      "imported-skill",
    );

    const targetDir = path.join(folderPath, resolvedName);
    if (fs.existsSync(targetDir)) {
      return res
        .status(409)
        .json({ error: `Skill "${resolvedName}" already exists` });
    }

    fs.cpSync(sourceDir, targetDir, { recursive: true });
    return res.json({ success: true, name: resolvedName, folder });
  } catch (e) {
    return res.status(500).json({ error: "Zip import failed: " + e.message });
  } finally {
    cleanupTempUploads(file ? [file] : []);
    cleanupPath(tempDir);
  }
});

// ──────────────────────── GIT ENDPOINTS ────────────────────────

// GET /api/git/status – inspect repo status for skills library changes
app.get("/api/git/status", async (req, res) => {
  try {
    await runCommand("git", ["rev-parse", "--is-inside-work-tree"]);
    const branch = (
      await runCommand("git", ["rev-parse", "--abbrev-ref", "HEAD"])
    ).stdout;
    const remote = (
      await runCommand("git", ["remote", "get-url", "origin"]).catch(() => ({
        stdout: "",
      }))
    ).stdout;
    const statusOutput = (
      await runCommand("git", ["status", "--short", "--", ...GIT_SYNC_TARGETS])
    ).stdout;

    const changes = statusOutput
      ? statusOutput.split("\n").map((line) => {
          const parsed = line.match(/^(.{1,2})\s+(.*)$/);
          if (!parsed) {
            return { status: "", file: line.trim() };
          }
          return {
            status: parsed[1].trim(),
            file: parsed[2].trim(),
          };
        })
      : [];

    res.json({
      repo_root: REPO_ROOT,
      branch,
      remote,
      changed_count: changes.length,
      changes,
      sync_targets: GIT_SYNC_TARGETS,
    });
  } catch (e) {
    res.status(500).json({
      error: "Git status check failed: " + e.message,
    });
  }
});

// POST /api/git/commit-push – stage, commit and optionally push skills changes
app.post("/api/git/commit-push", async (req, res) => {
  const { message, push = true, branch } = req.body || {};
  const commitMessage =
    (message || "").trim() || "chore: sync skills";

  if (branch && !/^[A-Za-z0-9._/-]+$/.test(branch)) {
    return res.status(400).json({ error: "Invalid branch name" });
  }

  try {
    await runCommand("git", ["rev-parse", "--is-inside-work-tree"]);
    await runCommand("git", ["add", "--", ...GIT_SYNC_TARGETS]);

    const stagedFilesOutput = (
      await runCommand("git", [
        "diff",
        "--cached",
        "--name-only",
        "--",
        ...GIT_SYNC_TARGETS,
      ])
    ).stdout;
    const stagedFiles = stagedFilesOutput
      ? stagedFilesOutput.split("\n").filter(Boolean)
      : [];

    let committed = false;
    let commitHash = null;
    if (stagedFiles.length > 0) {
      await runCommand("git", ["commit", "-m", commitMessage]);
      committed = true;
      commitHash = (await runCommand("git", ["rev-parse", "HEAD"])).stdout;
    }

    const currentBranch =
      (branch || "").trim() ||
      (await runCommand("git", ["rev-parse", "--abbrev-ref", "HEAD"])).stdout;

    let pushed = false;
    if (push) {
      await runCommand("git", ["push", "origin", currentBranch]);
      pushed = true;
    }

    res.json({
      success: true,
      committed,
      pushed,
      branch: currentBranch,
      commit_hash: commitHash,
      staged_files: stagedFiles,
      message:
        committed || pushed
          ? "Git operation completed"
          : "No changes to commit or push",
    });
  } catch (e) {
    const stderr = e?.result?.stderr || "";
    const stdout = e?.result?.stdout || "";
    res.status(500).json({
      error: e.message,
      stdout,
      stderr,
    });
  }
});

// ──────────────────────── START SERVER ────────────────────────

app.listen(port, () => {
  console.log(`Skill Manager Web running at http://localhost:${port}`);
  console.log(`Library skills path: ${LIBRARY_SKILLS_PATH}`);
  ensureDirectories();
});
