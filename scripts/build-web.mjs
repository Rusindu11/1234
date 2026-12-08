import { cp, mkdir, rm } from 'node:fs/promises';

const files = ['index.html', 'agent-engine.js', 'execution-engine.js', 'research-engine.js', 'manifest.webmanifest', 'service-worker.js', 'assets'];
await rm('www', { recursive: true, force: true });
await mkdir('www', { recursive: true });
for (const file of files) await cp(file, `www/${file}`, { recursive: true });
console.log('Web app prepared in ./www');
