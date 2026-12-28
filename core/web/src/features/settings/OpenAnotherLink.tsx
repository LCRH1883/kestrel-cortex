import { Button, Modal, Spin } from "antd";
import { lazy, Suspense, useState } from "react";
import { isDesktopApp } from "./desktopBridge";

const OpenAnotherComputer = lazy(() => import("./OpenAnotherComputer").then((m) => ({ default: m.OpenAnotherComputer })));

/** On the first-run screen of the desktop app: someone who only opens another computer needs no account here. */
export function OpenAnotherLink() {
  const [open, setOpen] = useState(false);
  if (!isDesktopApp()) return null;
  return (
    <>
      <Button className="sign-in-back" type="link" block onClick={() => setOpen(true)}>Connect to another computer instead</Button>
      <Modal open={open} title="Connect to another computer" onCancel={() => setOpen(false)} destroyOnHidden
        footer={<Button onClick={() => setOpen(false)}>Close</Button>}>
        <p className="settings-note">You need no account here. Only files you download are kept here.</p>
        <Suspense fallback={<Spin />}><OpenAnotherComputer /></Suspense>
      </Modal>
    </>
  );
}
