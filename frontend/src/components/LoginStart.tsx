import { useEffect, useState } from "react";
import { api } from "../api/client";

interface Status { available: boolean; on: boolean; elsewhere: boolean }

/** Whether Drive Auditor starts when you log in to the Mac. */
export function LoginStart({ notify }: { notify: (text: string, isError?: boolean) => void }) {
  const [status, setStatus] = useState<Status>();
  useEffect(() => { api<Status>("/login-start").then(setStatus).catch(() => undefined); }, []);
  if (!status?.available) return null;
  const choose = async (on: boolean) => {
    try {
      setStatus(await api<Status>("/login-start", { method: "PUT", body: { on } }));
      notify(on ? "Drive Auditor will start, and open its page, when you next log in." : "Drive Auditor won't start by itself any more. It keeps running for now.");
    } catch (error) {
      notify((error as Error).message, true);
    }
  };
  return <div className="text-xs text-soft"><label className="flex items-center gap-2"><input type="checkbox" checked={status.on} onChange={(event) => void choose(event.target.checked)} />Start when I log in</label>
    {status.on && status.elsewhere && <p className="mt-1 rounded-md bg-mid-bg p-2 text-mid">This starts Drive Auditor from another folder.{" "}
      <button type="button" className="font-medium underline" onClick={() => void choose(true)}>Use this one</button></p>}</div>;
}
