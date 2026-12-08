import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';

const capacitorConfig = JSON.parse(await readFile('capacitor.config.json', 'utf8'));
const appId = String(capacitorConfig.appId || '');
if (!/^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$/.test(appId)) throw new Error('Invalid Android application ID in capacitor.config.json.');
const javaRoot = `android/app/src/main/java/${appId.replaceAll('.', '/')}`;
if (!existsSync('android/app')) {
  throw new Error('Android platform missing. Run `npm run android:add` first.');
}
await mkdir(javaRoot, { recursive: true });
for (const source of ['MainActivity.java', 'SecureTradingBridge.java']) {
  const sourcePath = `android-src/com/cryptoai/pro/${source}`;
  let java = await readFile(sourcePath, 'utf8');
  java = java.replace(/^package\s+[\w.]+;/m, `package ${appId};`);
  if (!java.startsWith(`package ${appId};`)) throw new Error(`Could not set Java package for ${source}.`);
  await writeFile(`${javaRoot}/${source}`, java);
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
const gradlePath = 'android/app/build.gradle';
let gradle = await readFile(gradlePath, 'utf8');
const requestedVersionCode = Number(process.env.ANDROID_VERSION_CODE || 1);
if (!Number.isSafeInteger(requestedVersionCode) || requestedVersionCode < 1) {
  throw new Error('ANDROID_VERSION_CODE must be a positive integer.');
}
gradle = gradle.replace(/namespace\s+"[^"]+"/, `namespace "${appId}"`);
gradle = gradle.replace(/applicationId\s+"[^"]+"/, `applicationId "${appId}"`);
if (!/versionCode\s+\d+/.test(gradle)) throw new Error('Could not find Android versionCode in app/build.gradle.');
gradle = gradle.replace(/versionCode\s+\d+/, `versionCode ${requestedVersionCode}`);
gradle = gradle.replace(/versionName\s+"[^"]*"/, `versionName "1.0.${requestedVersionCode}"`);
await writeFile(gradlePath, gradle);
console.log(`Secure Android exchange bridge installed. App versionCode ${requestedVersionCode}; Mainnet remains opt-in; bot stays paper-only.`);
