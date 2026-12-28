import { ShareList } from "../components/ShareList";
import { Heading, Tabs, Toggle } from "../components/ui";
import { useRoute } from "../lib/route";

export function Links() {
  const { params, update } = useRoute();
  const type = params.type === "domain" ? "domain" : "anyone";
  const set = (changes: Record<string, string | undefined>) => update({ ...changes, offset: undefined }, true);
  return <>
    <Heading title="Links">Each row is the folder or file where the sharing starts. Items inside that have the same access are
      counted, not listed.</Heading>
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <Tabs label="Link type" value={type} options={[["anyone", "Anyone with the link"], ["domain", "Whole organizations"]]}
        onChange={(value) => set({ type: value === "domain" ? value : undefined })} />
      <Toggle on={params.role === "writer"} onChange={(on) => set({ role: on ? "writer" : undefined })}>Can edit</Toggle>
      <Toggle on={params.mine === "1"} onChange={(on) => set({ mine: on ? "1" : undefined })}>Owned by me</Toggle>
    </div>
    <ShareList path="/links" query={{ type, role: params.role, owned_only: params.mine === "1" }} offset={Number(params.offset) || 0}
      onPage={(offset) => update({ offset: String(offset) })} empty="No links like this." />
  </>;
}
