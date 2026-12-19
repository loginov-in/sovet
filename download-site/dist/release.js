'use strict';

async function configureDownload() {
  const button = document.querySelector('#download');
  const label = document.querySelector('#download-label');
  const placeholder = document.querySelector('#not-available');
  const note = document.querySelector('#release-note');
  try {
    const response = await fetch('/release.json', { cache: 'no-store', credentials: 'same-origin' });
    if (!response.ok) return;
    const build = await response.json();
    if (!['stable', 'preview'].includes(build.channel) ||
        typeof build.version !== 'string' || !/^\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(build.version) ||
        typeof build.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(build.sha256) ||
        !Number.isSafeInteger(build.bytes) || build.bytes <= 0 ||
        typeof build.android !== 'string' || !/^\d{1,2}(\.\d)?$/.test(build.android)) return;
    const preview = build.channel === 'preview';
    const name = `sovet-android-${preview ? 'demo-' : ''}${build.version}.apk`;
    button.href = '/downloads/' + name;
    button.download = name;
    label.textContent = preview ? 'Скачать демо для Android' : 'Скачать для Android';
    note.textContent = `${preview ? 'Демо ' : 'Версия '}${build.version} · Android ${build.android}+ · ${(build.bytes / 1000000).toLocaleString('ru-RU', { maximumFractionDigits: 1 })} МБ`;
    if (preview) {
      note.append(' · без входа и синхронизации.');
      document.querySelector('#step-download').textContent = 'Нажми «Скачать демо для Android».';
      document.querySelector('#step-account').textContent = 'Для тестовой версии нажми «Открыть демо». Аккаунт не нужен.';
    }
    if (!preview) document.querySelector('#step-download').textContent = 'Нажми «Скачать для Android».';
    document.querySelector('#checksum').textContent = build.sha256;
    document.querySelector('#checksum-box').hidden = false;
    placeholder.hidden = true;
    button.hidden = false;
  } catch {
    // Network or malformed configuration must never present an invalid download link.
  }
}
configureDownload();
