import { useEffect, useState } from "react";

declare const __BUILD__: { version: string; built: string };
const time = new Date(__BUILD__.built).toLocaleString(undefined,
  { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

/** Which build this tab is showing, and a warning once a newer one has replaced it. */
export function BuildInfo() {
  const [stale, setStale] = useState(false);
  useEffect(() => {
    const check = () => {
      if (document.visibilityState !== "visible") return;
      fetch("/build.json", { cache: "no-store" }).then((response) => response.json())
        .then((live: { built?: string }) => setStale(Boolean(live.built) && live.built !== __BUILD__.built))
        .catch(() => undefined);  // Stopped, or running from the development server.
    };
    check();
    const timer = setInterval(check, 60_000);
    document.addEventListener("visibilitychange", check);
    window.addEventListener("focus", check);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
      window.removeEventListener("focus", check);
    };
  }, []);
  return <div className="text-xs text-soft">
    {stale && <p role="status" className="mb-2 rounded-md bg-mid-bg p-2 text-mid">This tab is out of date.{" "}
      <button type="button" className="font-medium underline" onClick={() => window.location.reload()}>Load the new build</button></p>}
    <p>Version {__BUILD__.version}<span className="block">{time}</span></p>
  </div>;
}
