import type { FileDetail, PhotoDetails } from "../api/client";

/** The moment on the camera's own clock. */
function taken(value: string): string {
  const at = new Date(value.replace(/^(\d{4}):(\d\d):(\d\d)/, "$1-$2-$3").replace(/^(\S+) /, "$1T").replace(/(Z|[+-]\d\d:?\d\d)$/, ""));
  return Number.isNaN(at.getTime()) ? value : at.toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}
const length = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
const where = (photo: PhotoDetails) => photo.place ? `Near ${photo.place}` : photo.latitude !== null && photo.longitude !== null ? `${photo.latitude.toFixed(3)}, ${photo.longitude.toFixed(3)}` : null;

/** When, where and with what a photo was taken, as far as it says. */
export function PhotoFacts({ file }: { file: FileDetail }) {
  const image = file.mime_type.startsWith("image/"), { photo } = file;
  if (!image && !file.mime_type.startsWith("video/")) return null;
  if (!photo || (image && !photo.place_read && !photo.taken)) return <p className="mt-2 text-xs text-soft">When and where this was taken hasn't been read yet. Press Full sync once.</p>;
  const facts: [string, string | null][] = [
    ["Taken", photo.taken ? taken(photo.taken) : image ? "The photo doesn't say" : "Google doesn't give this for videos"],
    ["Place", where(photo) ?? (!image ? null : photo.place_read ? "The photo doesn't say" : "Not read yet. Press Full sync once.")],
    ["Camera", photo.camera], ["Size", photo.width && photo.height ? `${photo.width} × ${photo.height}` : null], ["Length", photo.seconds ? length(photo.seconds) : null]];
  return <dl className="mt-2 grid grid-cols-[4rem_1fr] gap-x-2 gap-y-0.5 text-xs [overflow-wrap:anywhere]">{facts.map(([label, value]) => value && <div key={label} className="contents">
    <dt className="text-soft">{label}</dt><dd>{value}</dd></div>)}</dl>;
}
