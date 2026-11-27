// "Interrupt and start" (REC-006): a new Start while the previous meeting's
// final transcription still runs. One reviewable block for all 15 locales.
const feature = {
  en: {
    'interrupt.newRecording': 'New recording',
    'interrupt.title': 'Start a new recording now?',
    'interrupt.message': 'The previous meeting is still being transcribed. Stop that and start recording? Its quick text stays in history, and you can improve it later.',
    'interrupt.confirm': 'Stop and record',
    'interrupt.discTitle': 'The previous meeting is being transcribed. Press to stop that and record.',
    'error.passStillStopping': 'The previous transcription is still stopping. Try again in a few seconds.',
  },
  ru: {
    'interrupt.newRecording': 'Новая запись',
    'interrupt.title': 'Начать новую запись сейчас?',
    'interrupt.message': 'Прошлая встреча ещё расшифровывается. Прервать это и начать запись? Её быстрый текст останется в истории, улучшить его можно позже.',
    'interrupt.confirm': 'Прервать и записать',
    'interrupt.discTitle': 'Прошлая встреча ещё расшифровывается. Нажмите, чтобы прервать это и начать запись.',
    'error.passStillStopping': 'Прошлая расшифровка ещё останавливается. Попробуйте через несколько секунд.',
  },
  de: {
    'interrupt.newRecording': 'Neue Aufnahme',
    'interrupt.title': 'Jetzt eine neue Aufnahme starten?',
    'interrupt.message': 'Das vorherige Meeting wird noch transkribiert. Das abbrechen und die Aufnahme starten? Der Schnelltext bleibt im Verlauf und lässt sich später verbessern.',
    'interrupt.confirm': 'Abbrechen und aufnehmen',
    'interrupt.discTitle': 'Das vorherige Meeting wird noch transkribiert. Drücken, um das abzubrechen und aufzunehmen.',
    'error.passStillStopping': 'Die vorherige Transkription wird noch beendet. Versuchen Sie es in ein paar Sekunden erneut.',
  },
  es: {
    'interrupt.newRecording': 'Nueva grabación',
    'interrupt.title': '¿Empezar una nueva grabación ahora?',
    'interrupt.message': 'La reunión anterior aún se está transcribiendo. ¿Detenerlo y empezar a grabar? Su texto rápido se queda en el historial y podrás mejorarlo después.',
    'interrupt.confirm': 'Detener y grabar',
    'interrupt.discTitle': 'La reunión anterior aún se está transcribiendo. Pulsa para detenerlo y grabar.',
    'error.passStillStopping': 'La transcripción anterior aún se está deteniendo. Inténtalo de nuevo en unos segundos.',
  },
  fr: {
    'interrupt.newRecording': 'Nouvel enregistrement',
    'interrupt.title': 'Démarrer un nouvel enregistrement maintenant ?',
    'interrupt.message': 'La réunion précédente est encore en cours de transcription. L’interrompre et démarrer l’enregistrement ? Son texte rapide reste dans l’historique et pourra être amélioré plus tard.',
    'interrupt.confirm': 'Interrompre et enregistrer',
    'interrupt.discTitle': 'La réunion précédente est encore en cours de transcription. Appuyez pour l’interrompre et enregistrer.',
    'error.passStillStopping': 'La transcription précédente est encore en train de s’arrêter. Réessayez dans quelques secondes.',
  },
  pt: {
    'interrupt.newRecording': 'Nova gravação',
    'interrupt.title': 'Começar uma nova gravação agora?',
    'interrupt.message': 'A reunião anterior ainda está sendo transcrita. Interromper isso e começar a gravar? O texto rápido dela fica no histórico e pode ser melhorado depois.',
    'interrupt.confirm': 'Interromper e gravar',
    'interrupt.discTitle': 'A reunião anterior ainda está sendo transcrita. Pressione para interromper e gravar.',
    'error.passStillStopping': 'A transcrição anterior ainda está parando. Tente novamente em alguns segundos.',
  },
  zh: {
    'interrupt.newRecording': '新录制',
    'interrupt.title': '现在开始新的录制？',
    'interrupt.message': '上一场会议仍在转录。要停止转录并开始录制吗？它的快速文本会保留在历史记录中，之后可以再改进。',
    'interrupt.confirm': '停止并录制',
    'interrupt.discTitle': '上一场会议仍在转录。按下即可停止转录并开始录制。',
    'error.passStillStopping': '上一次转录仍在停止中。请几秒后再试。',
  },
  ja: {
    'interrupt.newRecording': '新しい録音',
    'interrupt.title': '今すぐ新しい録音を始めますか？',
    'interrupt.message': '前の会議はまだ文字起こし中です。それを中止して録音を始めますか？ その速報テキストは履歴に残り、あとで改善できます。',
    'interrupt.confirm': '中止して録音',
    'interrupt.discTitle': '前の会議はまだ文字起こし中です。押すと中止して録音を始めます。',
    'error.passStillStopping': '前の文字起こしはまだ停止処理中です。数秒後にもう一度お試しください。',
  },
  ko: {
    'interrupt.newRecording': '새 녹음',
    'interrupt.title': '지금 새 녹음을 시작할까요?',
    'interrupt.message': '이전 회의를 아직 전사하고 있습니다. 전사를 멈추고 녹음을 시작할까요? 빠른 텍스트는 기록에 남고 나중에 개선할 수 있습니다.',
    'interrupt.confirm': '멈추고 녹음',
    'interrupt.discTitle': '이전 회의를 아직 전사하고 있습니다. 누르면 전사를 멈추고 녹음합니다.',
    'error.passStillStopping': '이전 전사가 아직 멈추는 중입니다. 몇 초 후에 다시 시도하세요.',
  },
  tr: {
    'interrupt.newRecording': 'Yeni kayıt',
    'interrupt.title': 'Şimdi yeni bir kayıt başlatılsın mı?',
    'interrupt.message': 'Önceki toplantı hâlâ yazıya dökülüyor. Bunu durdurup kayda başlansın mı? Hızlı metni geçmişte kalır, daha sonra iyileştirebilirsiniz.',
    'interrupt.confirm': 'Durdur ve kaydet',
    'interrupt.discTitle': 'Önceki toplantı hâlâ yazıya dökülüyor. Durdurup kaydetmek için basın.',
    'error.passStillStopping': 'Önceki döküm hâlâ duruyor. Birkaç saniye sonra yeniden deneyin.',
  },
  it: {
    'interrupt.newRecording': 'Nuova registrazione',
    'interrupt.title': 'Avviare subito una nuova registrazione?',
    'interrupt.message': 'La riunione precedente è ancora in trascrizione. Interromperla e avviare la registrazione? Il suo testo rapido resta nella cronologia e potrai migliorarlo in seguito.',
    'interrupt.confirm': 'Interrompi e registra',
    'interrupt.discTitle': 'La riunione precedente è ancora in trascrizione. Premi per interromperla e registrare.',
    'error.passStillStopping': 'La trascrizione precedente si sta ancora fermando. Riprova tra qualche secondo.',
  },
  pl: {
    'interrupt.newRecording': 'Nowe nagranie',
    'interrupt.title': 'Rozpocząć teraz nowe nagranie?',
    'interrupt.message': 'Poprzednie spotkanie jest jeszcze transkrybowane. Przerwać to i zacząć nagrywanie? Jego szybki tekst zostanie w historii i można go później poprawić.',
    'interrupt.confirm': 'Przerwij i nagrywaj',
    'interrupt.discTitle': 'Poprzednie spotkanie jest jeszcze transkrybowane. Naciśnij, aby to przerwać i nagrywać.',
    'error.passStillStopping': 'Poprzednia transkrypcja jeszcze się zatrzymuje. Spróbuj ponownie za kilka sekund.',
  },
  uk: {
    'interrupt.newRecording': 'Новий запис',
    'interrupt.title': 'Почати новий запис зараз?',
    'interrupt.message': 'Попередня зустріч ще розшифровується. Перервати це й почати запис? Її швидкий текст залишиться в історії, покращити його можна пізніше.',
    'interrupt.confirm': 'Перервати й записати',
    'interrupt.discTitle': 'Попередня зустріч ще розшифровується. Натисніть, щоб перервати це й почати запис.',
    'error.passStillStopping': 'Попереднє розшифрування ще зупиняється. Спробуйте за кілька секунд.',
  },
  id: {
    'interrupt.newRecording': 'Rekaman baru',
    'interrupt.title': 'Mulai rekaman baru sekarang?',
    'interrupt.message': 'Rapat sebelumnya masih ditranskripsi. Hentikan itu dan mulai merekam? Teks cepatnya tetap ada di riwayat dan bisa ditingkatkan nanti.',
    'interrupt.confirm': 'Hentikan dan rekam',
    'interrupt.discTitle': 'Rapat sebelumnya masih ditranskripsi. Tekan untuk menghentikannya dan merekam.',
    'error.passStillStopping': 'Transkripsi sebelumnya masih berhenti. Coba lagi dalam beberapa detik.',
  },
  vi: {
    'interrupt.newRecording': 'Bản ghi mới',
    'interrupt.title': 'Bắt đầu bản ghi mới ngay bây giờ?',
    'interrupt.message': 'Cuộc họp trước vẫn đang được chép lời. Dừng việc đó và bắt đầu ghi âm? Văn bản nhanh của nó vẫn ở trong lịch sử và bạn có thể cải thiện sau.',
    'interrupt.confirm': 'Dừng và ghi',
    'interrupt.discTitle': 'Cuộc họp trước vẫn đang được chép lời. Nhấn để dừng việc đó và ghi âm.',
    'error.passStillStopping': 'Lần chép lời trước vẫn đang dừng. Hãy thử lại sau vài giây.',
  },
};

export function installInterruptFeature(locales) {
  if (!locales || typeof locales !== 'object') return locales;
  for (const [code, table] of Object.entries(feature)) {
    const target = locales[code];
    if (target && typeof target === 'object') Object.assign(target, table);
  }
  return locales;
}

export default feature;
