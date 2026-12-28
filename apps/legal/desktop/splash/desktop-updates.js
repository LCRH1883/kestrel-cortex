"use strict";
const el = (id) => document.getElementById(id);
const call = (command, args) => window.__TAURI_INTERNALS__.invoke(command, args);
const icons = { ok: "M5 12l5 5L20 7", error: "M12 5v9m0 4v.3", available: "M12 4v15m-6-6 6 6 6-6", busy: "" };
// How this copy was installed: "mac", "windows", "appimage" or "deb". Set by the app before this page loads.
const kind = window.installedAs;
const updateFile = { mac: ".cortexmac", windows: ".cortexwin", appimage: ".cortexlinux", deb: ".cortexlinux" }[kind];
const phases = {
  checking: "Checking for updates…",
  confirming: "Confirming the selected release…",
  downloading: "Downloading the update…",
  verifying: "Verifying the signature…",
  backup: kind === "mac" ? "Backing up this Mac…" : "Backing up this computer…",
  installing: "Installing and restarting…",
};
/** What happens after the person confirms an update from a file. */
const fileSteps = {
  mac: "Save changes and finish imports first. The app will verify the file, back up your data and restart.",
  windows: "Save changes and finish imports first. The app will back up your data and close. The Windows installer then "
    + "opens the new version. Until it has started, the current version is kept in updates\\previous in your data folder.",
  appimage: "Save changes and finish imports first. The app will back up your data, replace its own file and restart. "
    + "The current version is kept beside it until the new one has started.",
  deb: "Save changes and finish imports first. The app will back up your data and save the checked package. "
    + "You then install it with your computer's own software installer.",
};
let release;
let local = false;
let offline = false;
let busy = false;
let checkedAt = 0;
let handedOver = false;

function display(state, title, message) {
  document.body.dataset.state = state;
  el("glyph").setAttribute("d", icons[state]);
  el("title").textContent = title;
  el("message").textContent = message;
  busy = state === "busy";
  el("check").disabled = busy;
  el("check").hidden = offline;
  el("choose").disabled = busy;
  el("install").disabled = busy || (!release && !handedOver);
  el("transfer").hidden = true;
}

function failure(error) {
  release = undefined;
  handedOver = false;
  el("install").textContent = "Install update";
  display("error", "Couldn’t update this computer", String(error));
}

function showProgress({ phase, bytes, total }) {
  if (!phase) return;
  display("busy", phases[phase] || "Working…",
    phase === "installing" ? "Keep this window open while the app restarts." : "Your local services are still running.");
  if (phase !== "downloading") return;
  el("transfer").hidden = false;
  const bar = el("progress");
  const soFar = (bytes / 1048576).toFixed(1);
  if (total) {
    bar.max = total;
    bar.value = bytes;
    el("bytes").textContent = soFar + " of " + (total / 1048576).toFixed(1) + " MiB";
  } else {
    bar.removeAttribute("value");
    el("bytes").textContent = soFar + " MiB downloaded";
  }
}

async function check() {
  if (busy) return;
  release = undefined;
  handedOver = false;
  el("install").textContent = "Install update";
  el("notes").hidden = true;
  el("version").textContent = "—";
  display("busy", phases.checking, "Looking for a signed desktop release.");
  try {
    // A reopened window can follow an already-running download.
    let progress = await call("update_progress");
    while (progress.phase) {
      showProgress(progress);
      await new Promise((done) => setTimeout(done, 450));
      progress = await call("update_progress");
    }
    const result = await call("check_for_update");
    offline = result.offline;
    el("choose").hidden = !result.picker;
    local = false;
    checkedAt = Date.now();
    el("current").textContent = result.current;
    if (result.notice) {
      el("notes").textContent = result.notice;
      el("notes").hidden = false;
    }
    if (offline) {
      display("available", "Update from a file", "Choose a signed " + updateFile + " file.");
      return;
    }
    if (!result.version) {
      display("ok", "You’re up to date", "This computer is running version " + result.current + ".");
      return;
    }
    release = result;
    el("version").textContent = result.version;
    el("notes").textContent = [result.notice, result.notes].filter(Boolean).join("\n\n");
    el("notes").hidden = !el("notes").textContent;
    display("available", "Version " + result.version + " is available", "Save your work before installing.");
  } catch (error) { failure(error); }
}

async function choose() {
  if (busy) return;
  release = undefined;
  handedOver = false;
  el("install").textContent = "Install update";
  el("version").textContent = "—";
  el("notes").hidden = true;
  display("busy", "Choose an update package", "The selected file and its signature will be checked before installation.");
  try {
    const checked = await call("choose_update");
    if (!checked) {
      busy = false;
      return check();
    }
    local = true;
    release = checked;
    el("current").textContent = checked.current;
    el("version").textContent = checked.version;
    display("available", "Verified version " + checked.version, "The package signature matches. Save your work before installing.");
  } catch (error) { failure(error); }
}

/** A .deb: the app has checked and saved it, and only the person can install it. */
function handOver({ version, path }) {
  handedOver = true;
  local = true;
  el("notes").textContent = "The checked package is here:\n" + path
    + "\n\nOr close Cortex Case and run this in a terminal:\nsudo apt install '" + path.replaceAll("'", "'\\''") + "'";
  el("notes").hidden = false;
  el("install").textContent = "Close and open installer";
  display("available", "Version " + version + " is ready to install",
    "Your data is backed up. Linux asks for an administrator's password to install programs, so the last step is yours: "
    + "choose Install or Update in the window that opens, then open Cortex Case again.");
}

async function openInstaller() {
  display("busy", "Opening your software installer…", "Cortex Case closes when it has opened.");
  try { await call("open_checked_package"); }
  catch (error) {
    display("error", "Couldn’t open the installer", String(error));
  }
}

async function install() {
  if (!release || busy) return;
  const generation = release.generation;
  release = undefined;
  el("notes").hidden = true;
  display("busy", phases.confirming, "Checking the release before download.");
  let active = true;
  const poll = async () => {
    try {
      const progress = await call("update_progress");
      if (active) showProgress(progress);
    } catch { /* The installer reports its own result, including errors. */ }
    if (active) setTimeout(poll, 450);
  };
  try {
    const installation = call("install_update", { generation });
    void poll();
    const handover = await installation;
    active = false;
    if (handover) handOver(handover);
  } catch (error) { failure(error); }
  finally { active = false; }
}

el("choose").hidden = !updateFile;
el("choose").onclick = choose;
el("check").onclick = check;
el("install").onclick = () => {
  if (handedOver && !busy) return void openInstaller();
  if (!release || busy) return;
  el("question").textContent = "Install version " + release.version + " on this computer?";
  el("confirm").querySelector("p").textContent = local
    ? fileSteps[kind]
    : "Save changes and finish imports first. The app will download and verify the update, then restart.";
  el("confirm").showModal();
};
el("cancel").onclick = () => el("confirm").close();
el("continue").onclick = () => { el("confirm").close(); void install(); };
window.addEventListener("focus", () => {
  if (!local && !el("confirm").open && checkedAt && Date.now() - checkedAt > 30000) void check();
});
if (window.openPackagePicker) void choose(); else void check();
