// The shortcut capture field (Settings → Recording hotkeys and the Ghost
// hotkeys): the prompt while listening, the empty state, the tooltip and the
// two refusals. One reviewable block for all 15 locales.
const feature = {
  en: {
    'hotkey.press': 'Press keys…',
    'hotkey.none': 'Not set',
    'hotkey.changeHint': 'Click, then press the new shortcut. Esc cancels, Backspace clears.',
    'hotkey.unsupported': 'This key cannot be a shortcut. Use a letter, a digit, F1–F12, Space or Enter.',
    'hotkey.needsModifier': 'Add Ctrl, Alt or Win so the shortcut does not catch normal typing.',
  },
  ru: {
    'hotkey.press': 'Нажмите клавиши…',
    'hotkey.none': 'Не задано',
    'hotkey.changeHint': 'Нажмите на поле, затем новое сочетание. Esc — отмена, Backspace — очистить.',
    'hotkey.unsupported': 'Эту клавишу нельзя назначить. Подойдут буква, цифра, F1–F12, пробел или Enter.',
    'hotkey.needsModifier': 'Добавьте Ctrl, Alt или Win, чтобы сочетание не перехватывало обычный ввод.',
  },
  de: {
    'hotkey.press': 'Tasten drücken…',
    'hotkey.none': 'Nicht festgelegt',
    'hotkey.changeHint': 'Klicken und dann die neue Tastenkombination drücken. Esc bricht ab, Rücktaste löscht.',
    'hotkey.unsupported': 'Diese Taste kann kein Kürzel sein. Verwenden Sie einen Buchstaben, eine Ziffer, F1–F12, Leertaste oder Enter.',
    'hotkey.needsModifier': 'Fügen Sie Strg, Alt oder Win hinzu, damit das Kürzel normales Tippen nicht abfängt.',
  },
  es: {
    'hotkey.press': 'Pulsa las teclas…',
    'hotkey.none': 'Sin asignar',
    'hotkey.changeHint': 'Haz clic y pulsa el nuevo atajo. Esc cancela, Retroceso lo borra.',
    'hotkey.unsupported': 'Esta tecla no puede ser un atajo. Usa una letra, un número, F1–F12, Espacio o Intro.',
    'hotkey.needsModifier': 'Añade Ctrl, Alt o Win para que el atajo no capture la escritura normal.',
  },
  fr: {
    'hotkey.press': 'Appuyez sur les touches…',
    'hotkey.none': 'Non défini',
    'hotkey.changeHint': 'Cliquez, puis appuyez sur le nouveau raccourci. Échap annule, Retour arrière efface.',
    'hotkey.unsupported': 'Cette touche ne peut pas servir de raccourci. Utilisez une lettre, un chiffre, F1–F12, Espace ou Entrée.',
    'hotkey.needsModifier': 'Ajoutez Ctrl, Alt ou Win pour que le raccourci n’intercepte pas la saisie normale.',
  },
  pt: {
    'hotkey.press': 'Pressione as teclas…',
    'hotkey.none': 'Não definido',
    'hotkey.changeHint': 'Clique e pressione o novo atalho. Esc cancela, Backspace limpa.',
    'hotkey.unsupported': 'Esta tecla não pode ser um atalho. Use uma letra, um número, F1–F12, Espaço ou Enter.',
    'hotkey.needsModifier': 'Adicione Ctrl, Alt ou Win para que o atalho não capture a digitação normal.',
  },
  zh: {
    'hotkey.press': '请按下按键…',
    'hotkey.none': '未设置',
    'hotkey.changeHint': '点击后按下新的快捷键。Esc 取消，Backspace 清除。',
    'hotkey.unsupported': '此键不能用作快捷键。请使用字母、数字、F1–F12、空格或 Enter。',
    'hotkey.needsModifier': '请加上 Ctrl、Alt 或 Win，以免快捷键拦截正常输入。',
  },
  ja: {
    'hotkey.press': 'キーを押してください…',
    'hotkey.none': '未設定',
    'hotkey.changeHint': 'クリックしてから新しいショートカットを押します。Esc でキャンセル、Backspace でクリア。',
    'hotkey.unsupported': 'このキーはショートカットにできません。文字、数字、F1–F12、Space、Enter を使ってください。',
    'hotkey.needsModifier': '通常の入力を妨げないよう、Ctrl、Alt、Win のいずれかを加えてください。',
  },
  ko: {
    'hotkey.press': '키를 누르세요…',
    'hotkey.none': '설정 안 됨',
    'hotkey.changeHint': '클릭한 뒤 새 단축키를 누르세요. Esc는 취소, Backspace는 지우기입니다.',
    'hotkey.unsupported': '이 키는 단축키로 쓸 수 없습니다. 문자, 숫자, F1–F12, Space 또는 Enter를 사용하세요.',
    'hotkey.needsModifier': '일반 입력을 가로채지 않도록 Ctrl, Alt 또는 Win을 함께 누르세요.',
  },
  tr: {
    'hotkey.press': 'Tuşlara basın…',
    'hotkey.none': 'Ayarlanmadı',
    'hotkey.changeHint': 'Tıklayın, ardından yeni kısayola basın. Esc iptal eder, Geri silme temizler.',
    'hotkey.unsupported': 'Bu tuş kısayol olamaz. Harf, rakam, F1–F12, Boşluk veya Enter kullanın.',
    'hotkey.needsModifier': 'Kısayolun normal yazmayı yakalamaması için Ctrl, Alt veya Win ekleyin.',
  },
  it: {
    'hotkey.press': 'Premi i tasti…',
    'hotkey.none': 'Non impostato',
    'hotkey.changeHint': 'Fai clic, poi premi la nuova scorciatoia. Esc annulla, Backspace cancella.',
    'hotkey.unsupported': 'Questo tasto non può essere una scorciatoia. Usa una lettera, una cifra, F1–F12, Spazio o Invio.',
    'hotkey.needsModifier': 'Aggiungi Ctrl, Alt o Win perché la scorciatoia non intercetti la normale digitazione.',
  },
  pl: {
    'hotkey.press': 'Naciśnij klawisze…',
    'hotkey.none': 'Nie ustawiono',
    'hotkey.changeHint': 'Kliknij, a potem naciśnij nowy skrót. Esc anuluje, Backspace czyści.',
    'hotkey.unsupported': 'Ten klawisz nie może być skrótem. Użyj litery, cyfry, F1–F12, spacji lub Enter.',
    'hotkey.needsModifier': 'Dodaj Ctrl, Alt lub Win, aby skrót nie przechwytywał zwykłego pisania.',
  },
  uk: {
    'hotkey.press': 'Натисніть клавіші…',
    'hotkey.none': 'Не задано',
    'hotkey.changeHint': 'Натисніть на поле, потім нове сполучення. Esc — скасувати, Backspace — очистити.',
    'hotkey.unsupported': 'Цю клавішу не можна призначити. Підійдуть літера, цифра, F1–F12, пробіл або Enter.',
    'hotkey.needsModifier': 'Додайте Ctrl, Alt або Win, щоб сполучення не перехоплювало звичайне введення.',
  },
  id: {
    'hotkey.press': 'Tekan tombol…',
    'hotkey.none': 'Belum diatur',
    'hotkey.changeHint': 'Klik, lalu tekan pintasan baru. Esc membatalkan, Backspace menghapus.',
    'hotkey.unsupported': 'Tombol ini tidak bisa menjadi pintasan. Gunakan huruf, angka, F1–F12, Spasi, atau Enter.',
    'hotkey.needsModifier': 'Tambahkan Ctrl, Alt, atau Win agar pintasan tidak menangkap ketikan biasa.',
  },
  vi: {
    'hotkey.press': 'Nhấn phím…',
    'hotkey.none': 'Chưa đặt',
    'hotkey.changeHint': 'Nhấp vào, rồi nhấn phím tắt mới. Esc để hủy, Backspace để xóa.',
    'hotkey.unsupported': 'Phím này không thể làm phím tắt. Hãy dùng chữ cái, chữ số, F1–F12, Space hoặc Enter.',
    'hotkey.needsModifier': 'Thêm Ctrl, Alt hoặc Win để phím tắt không chặn việc gõ thông thường.',
  },
};

export function installHotkeyFeature(locales) {
  if (!locales || typeof locales !== 'object') return locales;
  for (const [code, table] of Object.entries(feature)) {
    const target = locales[code];
    if (target && typeof target === 'object') Object.assign(target, table);
  }
  return locales;
}

export default feature;
