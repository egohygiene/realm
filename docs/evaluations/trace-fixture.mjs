// Fixed synthetic trace for a disposable evaluation. No real trace importer.
export function trace(count) {
  if (![10, 100, 1000].includes(count)) throw new RangeError("Unsupported sample");
  return Array.from({length:count},(_,index)=>({
    id:"span-"+index, title:"Step "+(index+1),
    type:index%2 ? "tool_execution" : "retrieval",
    startTime:new Date(1000+index*20), endTime:new Date(1010+index*20),
    status:index%10===9 ? "error" : "success", raw:[],
  }));
}

// Text control for identical rows. The summary remains usable without color.
export function table(spans) {
  const result=document.createElement("table");
  result.createCaption().textContent="Synthetic steps and elapsed time";
  const header=result.createTHead().insertRow();
  for(const name of ["Step","Type","Status","Milliseconds"]) {
    const th=document.createElement("th");
    th.scope="col";
    th.textContent=name;
    header.append(th);
  }
  const body=result.createTBody();
  for(const span of spans) {
    const row=body.insertRow();
    for(const field of [span.title,span.type,span.status,span.endTime-span.startTime]) {
      row.insertCell().textContent=String(field);
    }
  }
  return result;
}
