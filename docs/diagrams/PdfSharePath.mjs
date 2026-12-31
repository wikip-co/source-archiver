export const state = ({stage}) => ({
  "start": "Check PDF",
  "no": "Sharing stopped",
  "yes": "Accept local hash",
  "work": "Upload snapshot",
  "check": "Verify downloaded hash",
  "done": "Request viewer link",
  "failed": "Check unsuccessful"
})[stage];
export const group = ({stage}) => stage === "done" ? "Complete" :
  ["no","failed"].includes(stage) ? "Other path" : "In progress";
export const colors = {"In progress":"blue","Other path":"orange",Complete:"teal"};
export const step = (action, from, to) => ({
  StorageError: "Upload failed",
  Gate: to.localHashValid ? "localHashValid" : "otherwise",
  Work: "proceed", Check: "check result",
  Finish: to.checked ? "pass" : "fail", Stop: "end",
})[action];
