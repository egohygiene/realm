// Copy into the disposable harness described in ADR-0007. No Realm runtime imports.
import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";
import { TreeView } from "../packages/ui/src/components/TreeView";
import { table, trace } from "./trace-fixture.mjs";

const mount=document.getElementById("sample");
const mode=new URLSearchParams(location.search);
const spans=trace(Number(mode.get("count")));
const started=performance.now();
if(mode.get("view")==="tree") {
  const root=createRoot(mount);
  flushSync(()=>root.render(
    <TreeView spans={spans} expandedSpansIds={[]}
      onExpandSpansIdsChange={()=>{}}
      onSpanSelect={(span)=>{mount.dataset.selection=span.id;}}/>
  ));
} else {
  mount.append(table(spans));
}
window.probe={
  height:mount.offsetHeight,
  elapsedMs:performance.now()-started,
  nodes:mount.querySelectorAll("*").length,
  tabs:mount.querySelectorAll('[role=treeitem][tabindex="0"]').length,
};
