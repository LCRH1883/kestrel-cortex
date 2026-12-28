import { ClockCircleOutlined } from "@caseorg/ui/icons";
import { onlineManager, useQueryClient } from "@tanstack/react-query";
import { Button, Modal } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, type Session } from "@caseorg/api-client/api";
import { onRefused, writing } from "@caseorg/api-client/sessionSignals";
import { LoginPage, type LoginPageProps } from "../LoginPage";
import { coverPage } from "./coverPage";
import { clock, nextStep, type SessionLimits, type Step } from "./sessionLimits";
import "./session.css";

const ACTIVE = "caseorg:lastActive"; // shared by every tab of this browser, which are one sign-in
const REPORT_MS = 60_000;
const RECHECK_MS = 5 * 60_000;
/** Time for a note that is saving itself to finish, once the screen is covered. The server allows two minutes. */
const SAVE_MS = 5_000;

const WHY = {
  idle: "You were signed out because nobody used the app for a while.",
  longest: "You were signed out because this sign-in reached its longest time.",
  server: "You are signed out.",
};
const KEPT = "Your screen is kept as it was. Sign in to go on.";

function readShared(): number {
  try {
    return Number(localStorage.getItem(ACTIVE)) || 0;
  } catch {
    return 0;
  }
}

function writeShared(at: number) {
  try {
    localStorage.setItem(ACTIVE, String(at));
  } catch {
    /* no storage: this tab counts for itself */
  }
}

/**
 * Automatic sign-out (Settings → Account): warns first, then covers the screen with the sign-in form. The screens stay
 * mounted behind the cover, so nothing typed is lost. The server keeps its own count and has the last word
 * (platform/session_limits.py). Also covers the screen when the server says this sign-in has ended.
 */
export function SessionGuard({ session, signedOut }: { session: Session; signedOut: boolean }) {
  const client = useQueryClient();
  const username = session.username ?? "";
  const [cover, setCover] = useState<keyof typeof WHY | null>(null);
  const [step, setStep] = useState<Step>({ kind: "none" });
  const covered = cover !== null || signedOut;
  const at = useRef({ active: 0, shared: 0, reported: 0, idle: null as number | null, ends: Infinity });
  const asked = useRef(false);
  /** Set while this tab still has to end the old sign-in: done before a new one is tried. */
  const endNow = useRef<(() => Promise<void>) | null>(null);

  const take = useCallback((limits: SessionLimits | null | undefined) => {
    at.current.idle = limits?.idle_seconds ? limits.idle_seconds * 1000 : null;
    at.current.ends = limits ? Date.now() + limits.ends_in * 1000 : Infinity;
  }, []);
  useEffect(() => take(session.limits), [session, take]);

  /** Ask the server; cover the screen when it says nobody is signed in. */
  const recheck = useCallback(async () => {
    try {
      const now = await api<Session>("auth/session");
      if (!now.authenticated) setCover((c) => c ?? "server");
      else if (now.username !== username) window.location.assign("/"); // another account signed in, in another tab
      else take(now.limits);
      return now;
    } catch {
      return null; // no answer: the reconnect banner takes care of that
    }
  }, [take, username]);

  // Activity: typing, clicking, scrolling, and changes still being sent.
  useEffect(() => {
    if (covered) return;
    const s = at.current;
    s.active = Date.now();
    writeShared(s.active);
    const report = () => {
      s.reported = Date.now();
      api<{ limits: SessionLimits | null }>("auth/activity", { method: "POST" }).then((r) => take(r.limits), () => {});
    };
    const used = () => {
      // Once the question is on the screen, only its button (or another tab) answers it.
      if (!asked.current) s.active = Date.now();
    };
    const tick = async () => {
      const now = Date.now();
      if (writing()) s.active = now;
      if (s.active > s.shared + 1000) writeShared((s.shared = s.active));
      s.active = Math.max(s.active, Math.min(readShared(), now));
      if (s.idle !== null && s.active > s.reported && now - s.reported >= REPORT_MS) report();
      const next = nextStep(now, s.active, s.idle, s.ends);
      asked.current = next.kind === "idle";
      if (next.kind !== "over") {
        setStep((prev) => (prev.kind === "none" && next.kind === "none" ? prev : next));
        return;
      }
      // Another tab may have signed in again since: its new end counts.
      if (next.why === "longest") {
        const fresh = await recheck();
        if (fresh?.authenticated && (fresh.limits?.ends_in ?? 1) > 0) return;
      }
      setCover((c) => c ?? next.why);
    };
    const events = ["pointerdown", "keydown", "wheel", "touchstart", "input"] as const;
    events.forEach((e) => window.addEventListener(e, used, { capture: true, passive: true }));
    const timer = window.setInterval(() => void tick(), 1000);
    const again = window.setInterval(() => void recheck(), RECHECK_MS);
    return () => {
      asked.current = false;
      events.forEach((e) => window.removeEventListener(e, used, { capture: true }));
      window.clearInterval(timer);
      window.clearInterval(again);
    };
  }, [covered, recheck, take]);

  // A refused request may mean the sign-in ended meanwhile (many answers mean something else): ask, not too often.
  useEffect(() => {
    if (covered) return;
    let last = 0;
    return onRefused(() => {
      if (Date.now() - last < 10_000) return;
      last = Date.now();
      void recheck();
    });
  }, [covered, recheck]);

  const why = cover ?? "server";
  useEffect(() => {
    if (!covered) return;
    setStep({ kind: "none" });
    const pause = () => onlineManager.setOnline(false); // the hidden screens stop asking the server
    if (why === "server") {
      pause();
      return;
    }
    const since = Date.now();
    const end = async () => {
      window.clearTimeout(timer);
      endNow.current = null;
      pause();
      // Someone went on, or signed in again, in another tab since: that sign-in is not ours to end.
      if (readShared() <= since) await api("auth/logout", { method: "POST" }).catch(() => {});
    };
    const timer = window.setTimeout(() => void end(), SAVE_MS);
    endNow.current = end;
    return () => {
      window.clearTimeout(timer);
      endNow.current = null;
    };
  }, [covered, why]);
  useEffect(() => () => onlineManager.setOnline(navigator.onLine), []);

  /** Someone signed in, here or in another tab. */
  const back = useCallback(async () => {
    const now = await api<Session>("auth/session");
    if (!now.authenticated) return;
    if (now.username !== username) {
      window.location.assign("/");
      return;
    }
    onlineManager.setOnline(true);
    at.current.active = Date.now();
    writeShared(at.current.active);
    take(now.limits);
    client.setQueryData(["session"], now);
    setCover(null);
    void client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "session" });
  }, [client, take, username]);

  // Signed in again in another tab: this one opens too, when it is looked at. Not while its own sign-out is pending.
  useEffect(() => {
    if (!covered) return;
    const since = Date.now();
    const look = () => {
      if (document.visibilityState === "visible" && Date.now() - since > 2 * SAVE_MS) void back().catch(() => {});
    };
    window.addEventListener("focus", look);
    document.addEventListener("visibilitychange", look);
    return () => {
      window.removeEventListener("focus", look);
      document.removeEventListener("visibilitychange", look);
    };
  }, [covered, back]);

  const stay = () => {
    const s = at.current;
    asked.current = false;
    s.active = Date.now();
    writeShared((s.shared = s.active));
    s.reported = 0;
    setStep({ kind: "none" });
  };

  if (covered) return <Cover username={username} notice={`${WHY[why]} ${KEPT}`} onSignIn={async () => endNow.current?.()} onSignedIn={back} />;
  return (
    <>
      <Modal
        open={step.kind === "idle"}
        title="Are you still there?"
        closable={false}
        mask={{ closable: false }}
        onCancel={stay}
        footer={[
          <Button key="out" onClick={() => setCover("idle")}>Sign out now</Button>,
          <Button key="stay" type="primary" autoFocus onClick={stay}>Stay signed in</Button>,
        ]}
      >
        <p>Nobody has used the app for a while, so you will be signed out soon. Anything you typed stays on the screen.</p>
        {step.kind === "idle" && <p aria-live="off">Signing out in {clock(step.left)}</p>}
      </Modal>
      {step.kind === "ending" && (
        <div className="session-ending" role="status">
          <ClockCircleOutlined aria-hidden />
          <span>
            You have been signed in for nearly the longest time allowed. You will need to sign in again in{" "}
            <span aria-live="off">{clock(step.left)}</span>. Anything you typed stays on the screen.
          </span>
          <Button size="small" onClick={() => setCover("longest")}>Sign in again now</Button>
        </div>
      )}
    </>
  );
}

type CoverProps = Pick<LoginPageProps, "username" | "notice" | "onSignIn" | "onSignedIn">;

function Cover(props: CoverProps) {
  const [box] = useState(() => {
    const el = document.createElement("div");
    el.className = "session-cover";
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-modal", "true");
    el.setAttribute("aria-label", "Sign in again");
    el.tabIndex = -1;
    return el;
  });
  useEffect(() => coverPage(box), [box]);
  return createPortal(<LoginPage {...props} />, box);
}
