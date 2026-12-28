import { Eye } from "lucide-react";
import { useState } from "react";
import type { DriveFile } from "../api/client";
import { useShared } from "../lib/data";
import { opensQuietly, previewUrl } from "../lib/preview";
import { Button } from "./ui";

export function Preview({ file, className }: { file: DriveFile; className: string }) {
  const { account } = useShared();
  const [asked, setAsked] = useState(false);
  const url = previewUrl(file, account);
  if (!url) return null;
  if (!asked && !opensQuietly(file)) return <div className="rounded-md bg-hover p-3 text-soft">
    <Button onClick={() => setAsked(true)}><Eye size={15} />Show preview</Button>
    <p className="mt-2 text-xs">{file.owner_email ? `${file.owner_email} owns this file.` : "This file is in a shared drive."}{" "}
      Their organization may be able to see that you viewed it.</p></div>;
  return <iframe src={url} title={`Preview of ${file.name}`} allow="fullscreen" loading="lazy"
    className={`w-full rounded-md border border-line bg-hover ${className}`} />;
}
