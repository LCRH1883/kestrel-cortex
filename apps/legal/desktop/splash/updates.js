"use strict";
const el = (id) => document.getElementById(id);
const call = (action) => window.__TAURI_INTERNALS__.invoke("paired_update_panel", { action });
const labels = {
  check: "Checking for updates…", update: "Updating both installations…",
  backup: "Creating backups…", restart: "Restarting the server…",
};
const icons = {
  ok: "M5 12l5 5L20 7", error: "M12 5v9m0 4v.3",
  available: "M12 4v15m-6-6 6 6 6-6", busy: "",
};
let busy = false;
let release;
let pending;
let lastChecked = 0;
let installed;

function display(state, title, message) {
  document.body.dataset.state = state;
  el("glyph").setAttribute("d", icons[state]);
  el("title").textContent = title;
  el("message").textContent = message;
  busy = state === "busy";
  for (const id of ["check", "backup", "restart"]) el(id).disabled = busy;
  el("update").disabled = busy || !release;
}

function failure(error) {
  release = null;
  display("error", "Couldn’t complete the operation", String(error));
}

function versions(info) {
  for (const id of ["desktop","server","target"]) el(id).textContent = info[id] || "—";
  el("sync").textContent = info.sync === "synced" ? "Synced" : (info.sync || "").replaceAll("_"," ");
  el("health").textContent = info.stopped ? "Stopped" : info.server ? "Ready" : "";
  el("ci").textContent = info.ci === "success" ? "Checks passed" : info.ci || "";
}

async function refresh(initial = false) {
  try {
    const { running, result } = await call("read");
    if (running) {
      display("busy", labels[result?.action] || "Working…", result?.message || "Starting the updater…");
      if (result) {
        versions(result);
      }
      setTimeout(refresh, 700);
      return;
    }
    if (initial) return start("check");
    if (!result || result.status === "running") throw Error("Check update history before retrying.");
    versions(result);
    if (result.status === "failed") return failure(result.message);
    // After a relaunch, confirm the live versions from the new app itself.
    if (result.action === "update" && result.current) {
      installed = result.target;
      return start("check");
    }
    if (result.action === "check") lastChecked = Date.now();
    if (result.available) {
      release = result.target;
      display("available", "Version " + release + " is available", "Save your work and finish imports before updating.");
    } else if (result.current) {
      const version = result.desktop;
      display("ok", installed === version ? "Updated to " + version : "You’re up to date",
        "This Mac and TrueNAS are both running " + version + ". No newer version is available.");
    } else {
      display("ok", "Operation complete", result.message);
    }
  } catch (error) { failure(error); }
}

async function start(action) {
  release = null;
  display("busy", labels[action], "Checking this Mac and your TrueNAS server.");
  try {
    await call(action);
    await refresh();
  } catch (error) { failure(error); }
}

function confirmAction(action) {
  if (busy || (action === "update" && !release)) return;
  pending = action;
  el("question").textContent = action === "restart" ? "Restart the TrueNAS server app?" : "Install " + release + " on both systems?";
  el("explain").textContent = action === "restart"
    ? "The server will be unavailable briefly. Finish imports and save changes first."
    : "Save your work and keep this Mac awake. Cortex Case will close, back up the server, install both updates and reopen to verify sync.";
  el("continue").textContent = action === "restart" ? "Restart Server" : "Update Everything";
  el("confirm").showModal();
}

window.addEventListener("focus", () => {
  if (!busy && !el("confirm").open && !el("history").open && lastChecked &&
      Date.now() - lastChecked > 30000) start("check");
});

el("check").onclick = () => start("check");
el("backup").onclick = () => start("backup");
el("restart").onclick = () => confirmAction("restart");
el("update").onclick = () => confirmAction("update");
el("cancel").onclick = () => el("confirm").close();
el("continue").onclick = () => {
  el("confirm").close();
  if (!busy && pending) start(pending);
  pending = null;
};
el("logs").onclick = async () => {
  try {
    const { lines } = await call("history");
    el("lines").textContent = lines.join("\n\n") || "No history yet.";
  } catch {
    el("lines").textContent = "Could not read update history.";
  }
  el("history").showModal();
};
el("done").onclick = () => el("history").close();
display("busy", labels.check, "Checking this Mac and your TrueNAS server.");
refresh(true);
