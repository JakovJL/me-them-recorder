// Opening another meeting while the previous recording is finalizing
// (REC-007): the post-Stop pass continues in the background, and History
// says why when a meeting cannot be opened. One reviewable block for all 15
// locales.
const feature = {
  en: {
    'notice.passInBackground': 'The previous meeting’s transcription continues in the background; its text updates when it is done.',
    'activity.deferredQueuedOpen': 'Continues in the background: “{{name}}”',
    'history.deferredHintOpen': 'Another meeting was opened while this one was being transcribed; the transcription finishes on its own in the background.',
    'history.openLocked': 'Meetings cannot be opened right now.',
  },
  ru: {
    'notice.passInBackground': 'Расшифровка прошлой встречи доделается в фоне, её текст обновится сам.',
    'activity.deferredQueuedOpen': 'Продолжится в фоне: «{{name}}»',
    'history.deferredHintOpen': 'Пока шла расшифровка, открыли другую встречу; расшифровка закончится сама в фоне.',
    'history.openLocked': 'Открыть встречу сейчас нельзя.',
  },
  de: {
    'notice.passInBackground': 'Die Transkription des vorherigen Meetings läuft im Hintergrund weiter; sein Text wird aktualisiert, sobald sie fertig ist.',
    'activity.deferredQueuedOpen': 'Läuft im Hintergrund weiter: „{{name}}“',
    'history.deferredHintOpen': 'Während dieses Meeting transkribiert wurde, wurde ein anderes geöffnet; die Transkription wird im Hintergrund von selbst fertig.',
    'history.openLocked': 'Meetings können gerade nicht geöffnet werden.',
  },
  es: {
    'notice.passInBackground': 'La transcripción de la reunión anterior continúa en segundo plano; su texto se actualizará al terminar.',
    'activity.deferredQueuedOpen': 'Continúa en segundo plano: «{{name}}»',
    'history.deferredHintOpen': 'Se abrió otra reunión mientras esta se transcribía; la transcripción terminará sola en segundo plano.',
    'history.openLocked': 'Ahora no se pueden abrir reuniones.',
  },
  fr: {
    'notice.passInBackground': 'La transcription de la réunion précédente se poursuit en arrière-plan ; son texte sera mis à jour une fois terminée.',
    'activity.deferredQueuedOpen': 'Se poursuit en arrière-plan : « {{name}} »',
    'history.deferredHintOpen': 'Une autre réunion a été ouverte pendant la transcription de celle-ci ; la transcription se terminera seule en arrière-plan.',
    'history.openLocked': 'Impossible d’ouvrir une réunion pour le moment.',
  },
  pt: {
    'notice.passInBackground': 'A transcrição da reunião anterior continua em segundo plano; o texto dela é atualizado quando terminar.',
    'activity.deferredQueuedOpen': 'Continua em segundo plano: “{{name}}”',
    'history.deferredHintOpen': 'Outra reunião foi aberta enquanto esta era transcrita; a transcrição termina sozinha em segundo plano.',
    'history.openLocked': 'Não é possível abrir reuniões agora.',
  },
  zh: {
    'notice.passInBackground': '上一场会议的转录会在后台继续；完成后其文本会自动更新。',
    'activity.deferredQueuedOpen': '在后台继续：“{{name}}”',
    'history.deferredHintOpen': '转录进行时打开了另一场会议；转录会在后台自动完成。',
    'history.openLocked': '现在无法打开会议。',
  },
  ja: {
    'notice.passInBackground': '前の会議の文字起こしはバックグラウンドで続きます。完了するとテキストが更新されます。',
    'activity.deferredQueuedOpen': 'バックグラウンドで続行:「{{name}}」',
    'history.deferredHintOpen': '文字起こし中に別の会議が開かれました。文字起こしはバックグラウンドで自動的に完了します。',
    'history.openLocked': '今は会議を開けません。',
  },
  ko: {
    'notice.passInBackground': '이전 회의의 전사는 백그라운드에서 계속됩니다. 끝나면 텍스트가 업데이트됩니다.',
    'activity.deferredQueuedOpen': '백그라운드에서 계속: “{{name}}”',
    'history.deferredHintOpen': '전사 중에 다른 회의를 열었습니다. 전사는 백그라운드에서 자동으로 마무리됩니다.',
    'history.openLocked': '지금은 회의를 열 수 없습니다.',
  },
  tr: {
    'notice.passInBackground': 'Önceki toplantının dökümü arka planda sürüyor; bitince metni güncellenir.',
    'activity.deferredQueuedOpen': 'Arka planda sürüyor: “{{name}}”',
    'history.deferredHintOpen': 'Bu toplantının dökümü sürerken başka bir toplantı açıldı; döküm arka planda kendiliğinden tamamlanır.',
    'history.openLocked': 'Şu anda toplantı açılamıyor.',
  },
  it: {
    'notice.passInBackground': 'La trascrizione della riunione precedente prosegue in background; il suo testo si aggiorna al termine.',
    'activity.deferredQueuedOpen': 'Prosegue in background: «{{name}}»',
    'history.deferredHintOpen': 'Mentre questa riunione veniva trascritta ne è stata aperta un’altra; la trascrizione si completa da sola in background.',
    'history.openLocked': 'Al momento non è possibile aprire le riunioni.',
  },
  pl: {
    'notice.passInBackground': 'Transkrypcja poprzedniego spotkania trwa w tle; jego tekst zaktualizuje się po zakończeniu.',
    'activity.deferredQueuedOpen': 'Trwa w tle: „{{name}}”',
    'history.deferredHintOpen': 'Podczas transkrypcji otwarto inne spotkanie; transkrypcja dokończy się sama w tle.',
    'history.openLocked': 'Teraz nie można otworzyć spotkania.',
  },
  uk: {
    'notice.passInBackground': 'Розшифрування попередньої зустрічі завершиться у фоні, її текст оновиться сам.',
    'activity.deferredQueuedOpen': 'Продовжиться у фоні: «{{name}}»',
    'history.deferredHintOpen': 'Поки тривало розшифрування, відкрили іншу зустріч; розшифрування завершиться саме у фоні.',
    'history.openLocked': 'Відкрити зустріч зараз не можна.',
  },
  id: {
    'notice.passInBackground': 'Transkripsi rapat sebelumnya berlanjut di latar belakang; teksnya diperbarui setelah selesai.',
    'activity.deferredQueuedOpen': 'Berlanjut di latar belakang: “{{name}}”',
    'history.deferredHintOpen': 'Rapat lain dibuka saat rapat ini sedang ditranskripsi; transkripsi selesai sendiri di latar belakang.',
    'history.openLocked': 'Rapat tidak dapat dibuka saat ini.',
  },
  vi: {
    'notice.passInBackground': 'Phần chép lời của cuộc họp trước tiếp tục chạy nền; văn bản sẽ cập nhật khi xong.',
    'activity.deferredQueuedOpen': 'Tiếp tục chạy nền: “{{name}}”',
    'history.deferredHintOpen': 'Đã mở một cuộc họp khác trong khi cuộc họp này đang được chép lời; phần chép lời sẽ tự hoàn tất ở chế độ nền.',
    'history.openLocked': 'Hiện không thể mở cuộc họp.',
  },
};

export function installOpenDuringPassFeature(locales) {
  if (!locales || typeof locales !== 'object') return locales;
  for (const [code, table] of Object.entries(feature)) {
    const target = locales[code];
    if (target && typeof target === 'object') Object.assign(target, table);
  }
  return locales;
}

export default feature;
