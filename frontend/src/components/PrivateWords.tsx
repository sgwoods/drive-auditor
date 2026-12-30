import { Plus, X } from "lucide-react";
import { useState } from "react";
import { useChange, useData } from "../lib/data";
import { count } from "../lib/format";
import { Button, Card, Loaded } from "./ui";

interface Words { words: { word: string; added: boolean; count: number }[]; removed: string[] }

function List({ words, removed }: Words) {
  const change = useChange();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const set = async (word: string, on: boolean) => {
    setBusy(true);
    const done = await change("/private-words", "PUT", { word, on }, on ? `Anything named "${word}" now counts as private.` : `"${word}" no longer counts as private.`);
    setBusy(false);
    return done;
  };
  const word = text.trim();
  return <>
    <form className="mt-3 flex flex-wrap items-center gap-2" onSubmit={(event) => { event.preventDefault(); if (word) set(word, true).then((done) => { if (done) setText(""); }); }}>
      <input aria-label="Word or phrase to add" placeholder="Add a word or phrase" maxLength={60} value={text} onChange={(event) => setText(event.target.value)}
        className="w-64 max-w-full rounded-md border border-line bg-card px-2 py-1.5" />
      <Button kind="main" type="submit" disabled={!word || busy}>Add</Button></form>
    <p className="mt-3 text-xs text-soft">The number is how many shared items a word finds. If a word finds mostly harmless things, remove it.</p>
    <ul className="mt-2 flex flex-wrap gap-2">{words.map((item) => <li key={item.word} className="inline-flex items-center gap-1.5 rounded-md border border-line py-0.5 pl-2.5 pr-1">
      <span className={item.count ? "" : "text-soft"}>{item.word}</span>{item.count > 0 && <span className="text-xs text-soft">{count(item.count)}</span>}
      <button type="button" disabled={busy} aria-label={`Remove ${item.word}`} className="rounded p-1 text-soft hover:text-ink" onClick={() => set(item.word, false)}><X size={14} aria-hidden /></button></li>)}</ul>
    {removed.length > 0 && <><h3 className="mt-4 font-medium">Removed</h3><ul className="mt-2 flex flex-wrap gap-2">{removed.map((item) => <li key={item} className="inline-flex items-center gap-1.5 rounded-md border border-line py-0.5 pl-2.5 pr-1 text-soft">
      {item}<button type="button" disabled={busy} aria-label={`Put back ${item}`} className="rounded p-1 hover:text-ink" onClick={() => set(item, true)}><Plus size={14} aria-hidden /></button></li>)}</ul></>}
  </>;
}

/** Which words in a file or folder name mark it as private. */
export function PrivateWords() {
  const [open, setOpen] = useState(false);
  const state = useData<Words>(open ? "/private-words" : null);
  return <Card className="mt-6 p-4"><div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-medium">What counts as private</h2>
    <Button kind="quiet" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide the words" : "Show or change the words"}</Button></div>
    <p className="mt-1 max-w-[75ch] text-soft">Drive Auditor goes by words in the names of files and folders, such as "tax", "insurance" or "passport". It never reads what's inside.</p>
    {open && <Loaded state={state}>{state.data && <List {...state.data} />}</Loaded>}</Card>;
}
