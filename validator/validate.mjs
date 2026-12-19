// Checks a Strudel pattern (read from stdin) with Strudel's own transpiler: JavaScript syntax
// via acorn and every mini-notation string via the mini parser. It only parses; the code is
// never run. Prints {"ok": true} or {"ok": false, "error": "..."} and exits 0 either way.
import { transpiler } from '@strudel/transpiler';

let code = '';
process.stdin.setEncoding('utf8');
for await (const chunk of process.stdin) code += chunk;
const warn = console.warn;
console.warn = () => {};
try {
  transpiler(code, { wrapAsync: false, addReturn: true, emitMiniLocations: true, emitWidgets: false });
  console.log(JSON.stringify({ ok: true }));
} catch (e) {
  console.log(JSON.stringify({ ok: false, error: String(e && e.message || e).slice(0, 500) }));
}
console.warn = warn;
