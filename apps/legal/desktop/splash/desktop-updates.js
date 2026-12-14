"use strict";
const el = (id) => document.getElementById(id);
const call = (command, args) => window.__TAURI_INTERNALS__.invoke(command, args);
const icons = { ok: "M5 12l5 5L20 7", error: "M12 5v9m0 4v.3", available: "M12 4v15m-6-6 6 6 6-6", busy: "" };
const phases = {
  checking: "Checking for updates…",
  confirming: "Confirming the selected release…",
  downloading: "Downloading the update…",
  verifying: "Verifying the signature…",
  backup: "Backing up this Mac…",
  installing: "Installing and restarting…",
};
let release;
let local = false;
let offline = false;
let busy = false;
let checkedAt = 0;

function display(state, title, message) {
  document.body.dataset.state = state;
  el("glyph").setAttribute("d", icons[state]);
  el("title").textContent = title;
  el("message").textContent = message;
  busy = state === "busy";
  el("check").disabled = busy;
  el("check").hidden = offline;
  el("choose").disabled = busy;
  el("install").disabled = busy || !release;
  el("transfer").hidden = true;
}

function failure(error) {
  release = undefined;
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
    if (offline) {
      display("available", "Update from a file", "Choose a signed .cortexmac file.");
      return;
    }
    if (!result.version) {
      display("ok", "You’re up to date", "This computer is running version " + result.current + ".");
      return;
    }
    release = result;
    el("version").textContent = result.version;
    el("notes").textContent = result.notes || "";
    el("notes").hidden = !result.notes;
    display("available", "Version " + result.version + " is available", "Save your work before installing.");
  } catch (error) { failure(error); }
}

async function choose() {
  if (busy) return;
  release = undefined;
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
    await installation;
  } catch (error) { failure(error); }
  finally { active = false; }
}

el("choose").hidden = !/Mac/.test(navigator.platform);
el("choose").onclick = choose;
el("check").onclick = check;
el("install").onclick = () => {
  if (!release || busy) return;
  el("question").textContent = "Install version " + release.version + " on this computer?";
  el("confirm").querySelector("p").textContent = local
    ? "Save changes and finish imports first. The app will verify the file, back up your data and restart."
    : "Save changes and finish imports first. The app will download and verify the update, then restart.";
  el("confirm").showModal();
};
el("cancel").onclick = () => el("confirm").close();
el("continue").onclick = () => { el("confirm").close(); void install(); };
window.addEventListener("focus", () => {
  if (!local && !el("confirm").open && checkedAt && Date.now() - checkedAt > 30000) void check();
});
if (window.openPackagePicker) void choose(); else void check();
