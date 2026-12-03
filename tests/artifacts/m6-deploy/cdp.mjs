// node cdp.mjs "<js expression>" → evaluates in the relay tab over Chrome's devtools socket
const tabs = await (await fetch("http://localhost:9222/json")).json();
const tab = tabs.find(t => t.url.startsWith("http://192.168.1.50:8790"));
const ws = new WebSocket(tab.webSocketDebuggerUrl);
ws.onopen = () => ws.send(JSON.stringify({id: 1, method: "Runtime.evaluate", params: {expression: process.argv[2], returnByValue: true}}));
ws.onmessage = e => { console.log(JSON.stringify(JSON.parse(e.data).result?.result?.value)); ws.close(); };
