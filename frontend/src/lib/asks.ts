import type { Wish } from "../api/client";

export const wishText = (wish: Wish, who: string | null) => wish === "close" ? "Close the link" : wish === "view" ? `Let ${who} only view` : `Remove ${who}`;

/** Hand a file to the browser, which saves it like any other download. */
export function download(name: string, data: string) {
  const bytes = Uint8Array.from(atob(data), (char) => char.charCodeAt(0));
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([bytes], { type: "application/octet-stream" }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
}

export async function readFile(file: File): Promise<string> {
  let text = "";
  for (const byte of new Uint8Array(await file.arrayBuffer())) text += String.fromCharCode(byte);
  return btoa(text);
}
