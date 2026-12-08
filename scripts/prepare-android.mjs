import { cp, mkdir, readFile, writeFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';

const javaRoot = 'android/app/src/main/java/com/cryptoai/pro';
if (!existsSync('android/app')) {
  throw new Error('Android platform missing. Run `npm run android:add` first.');
}
await mkdir(javaRoot, { recursive: true });
for (const source of ['MainActivity.java', 'SecureTradingBridge.java']) {
  await cp(`android-src/com/cryptoai/pro/${source}`, `${javaRoot}/${source}`);
}
const manifestPath = 'android/app/src/main/AndroidManifest.xml';
let manifest = await readFile(manifestPath, 'utf8');
manifest = manifest.replace('android:allowBackup="true"', 'android:allowBackup="false"');
if (!manifest.includes('android:usesCleartextTraffic=')) {
  manifest = manifest.replace('<application', '<application android:usesCleartextTraffic="false"');
}
if (!manifest.includes('android.permission.VIBRATE')) {
  manifest = manifest.replace('    <uses-permission android:name="android.permission.INTERNET" />', '    <uses-permission android:name="android.permission.INTERNET" />\n    <uses-permission android:name="android.permission.VIBRATE" />');
}
await writeFile(manifestPath, manifest);
console.log('Secure Android exchange bridge installed. Mainnet remains opt-in; bot stays paper-only.');
