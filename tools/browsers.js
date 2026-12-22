// Where the installed browsers are, for the tools that drive them.
const fs = require('fs');
const PATHS = {
  chrome: ['C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe'],
  edge: ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Microsoft/Edge/Application/msedge.exe'],
};
function browserPath(name) {
  const hit = (PATHS[name] || []).find((p) => fs.existsSync(p));
  if (!hit) throw new Error(`${name} not found`);
  return hit;
}
module.exports = { browserPath };
