// Serves the app over HTTPS too, on port 3443, once the owner made a certificate for that (`backend/media/offline.py`). Until then nothing listens there.
// It only takes the encryption off and passes everything on to Next on this computer.
import { readFileSync, unwatchFile, watchFile } from "node:fs";
import net from "node:net";
import path from "node:path";
import tls from "node:tls";

const [host = "127.0.0.1", port = 3443, to = 3000] = process.argv.slice(2);
const file = path.join(process.env.SORTER_DATA ?? path.join(import.meta.dirname, "../data"), "https/server.pem");
let server;
let serving = "";

function follow() {
  let pem = "";
  try {
    pem = readFileSync(file, "utf8");
  } catch {
    // Not turned on, or off again.
  }
  if (pem === serving) return;
  serving = pem;
  server?.close();
  server = undefined;
  if (!pem) return;
  server = tls.createServer({ key: pem, cert: pem, minVersion: "TLSv1.2" }, (phone) => {
    const app = net.connect(Number(to), "127.0.0.1");
    phone.pipe(app).pipe(phone);
    // One that hangs up takes the other along.
    for (const [one, other] of [
      [phone, app],
      [app, phone],
    ])
      one.on("error", () => other.destroy()).on("close", () => other.destroy());
  });
  server.on("error", (e) => {
    console.error(`Phones can't open the app over HTTPS: ${e.message}`);
    serving = "";
  });
  server.listen(Number(port), host);
}

watchFile(file, { interval: 2000 }, follow);
follow();
process.on("SIGTERM", () => {
  unwatchFile(file);
  process.exit();
});
