// Quick/improved transcript lifecycle strings are grouped here so all 15
// locale dictionaries receive the same contract in one reviewable block.
const feature = {
  en: {
    'error.invalidGlossaryMode': 'Choose a valid glossary option.',
    'error.invalidLiveSetting': 'Choose a valid live transcription setting.',
    'quick.title': 'Quick transcript is ready',
    'quick.desc': 'You can use it now or improve accuracy from the saved source audio.',
    'quick.noSource': 'Source audio is unavailable, so this transcript cannot be improved.',
    'quick.remoteCombined': 'Remote participants are combined as Them until diarized improvement.',
    'quick.improve': 'Improve',
    'improve.title': 'Improve transcript',
    'improve.subtitle': 'Reprocess the saved audio with the selected final engine.',
    'improve.finalEngine': 'Final transcription',
    'improve.cloudTitle': 'Audio will be sent to Groq',
    'improve.cloudDesc': 'Improvement uses your selected cloud transcription provider.',
    'improve.glossary': 'Glossary',
    'improve.glossaryNone': 'Without glossary',
    'improve.glossaryMeeting': 'Current meeting glossary',
    'improve.glossaryTemplate': 'Glossary template',
    'improve.diarization': 'Separate remote speakers',
    'improve.diarizationDesc': 'Use pyannote during the final pass.',
    'improve.diarizationUnavailable': 'Requires downloaded pyannote and a non-CPU Local Runtime.',
    'improve.start': 'Start improvement',
    'improve.started': 'Transcript improvement started',
    'settings.liveMethod': 'Live transcription method',
    'settings.liveMethodChunked': 'By chunks',
    'settings.postStop': 'After Stop',
    'settings.postStopAsk': 'Let me decide',
    'settings.postStopAskDesc': 'Keep the quick transcript and show the Improve action.',
    'settings.postStopAuto': 'Improve automatically',
    'settings.postStopAutoDesc': 'Immediately run the selected Whisper or Groq final pass.',
    'settings.postStopKeep': 'Keep quick',
    'settings.postStopKeepDesc': 'Finish without secondary processing; Improve remains available.',
  },
  ru: {
    'error.invalidGlossaryMode': 'Выберите допустимый вариант глоссария.',
    'error.invalidLiveSetting': 'Выберите допустимую настройку живой транскрипции.',
    'quick.title': 'Быстрый транскрипт готов',
    'quick.desc': 'Его уже можно использовать или улучшить по сохранённому аудио.',
    'quick.noSource': 'Исходное аудио недоступно, поэтому улучшение невозможно.',
    'quick.remoteCombined': 'До улучшения с диаризацией все удалённые участники объединены как «Они».',
    'quick.improve': 'Улучшить',
    'improve.title': 'Улучшить транскрипт',
    'improve.subtitle': 'Повторно обработать сохранённое аудио выбранным движком.',
    'improve.finalEngine': 'Финальная транскрипция',
    'improve.cloudTitle': 'Аудио будет отправлено в Groq',
    'improve.cloudDesc': 'Для улучшения используется выбранный облачный провайдер.',
    'improve.glossary': 'Глоссарий',
    'improve.glossaryNone': 'Без глоссария',
    'improve.glossaryMeeting': 'Глоссарий текущей встречи',
    'improve.glossaryTemplate': 'Шаблон глоссария',
    'improve.diarization': 'Разделить удалённых спикеров',
    'improve.diarizationDesc': 'Использовать pyannote при финальной обработке.',
    'improve.diarizationUnavailable': 'Нужны скачанный pyannote и Local Runtime не на CPU.',
    'improve.start': 'Начать улучшение',
    'improve.started': 'Улучшение транскрипта запущено',
    'settings.liveMethod': 'Метод живой транскрипции',
    'settings.liveMethodChunked': 'По чанкам',
    'settings.postStop': 'После Stop',
    'settings.postStopAsk': 'Спросить меня',
    'settings.postStopAskDesc': 'Оставить быстрый текст и показать кнопку «Улучшить».',
    'settings.postStopAuto': 'Улучшать автоматически',
    'settings.postStopAutoDesc': 'Сразу запустить финальную обработку Whisper или Groq.',
    'settings.postStopKeep': 'Оставить быстрый',
    'settings.postStopKeepDesc': 'Завершить без вторичной обработки; улучшить можно позже.',
  },
  de: {
    'error.invalidGlossaryMode': 'Wählen Sie eine gültige Glossaroption.', 'error.invalidLiveSetting': 'Wählen Sie eine gültige Live-Einstellung.',
    'quick.title': 'Schnelltranskript ist fertig', 'quick.desc': 'Sie können es jetzt verwenden oder aus dem gespeicherten Audio verbessern.', 'quick.noSource': 'Das Quellaudio fehlt; eine Verbesserung ist nicht möglich.', 'quick.remoteCombined': 'Entfernte Teilnehmer bleiben bis zur Sprechertrennung als „Sie“ zusammengefasst.', 'quick.improve': 'Verbessern',
    'improve.title': 'Transkript verbessern', 'improve.subtitle': 'Gespeichertes Audio erneut mit der gewählten Engine verarbeiten.', 'improve.finalEngine': 'Endgültige Transkription', 'improve.cloudTitle': 'Audio wird an Groq gesendet', 'improve.cloudDesc': 'Die Verbesserung nutzt den gewählten Cloud-Anbieter.', 'improve.glossary': 'Glossar', 'improve.glossaryNone': 'Ohne Glossar', 'improve.glossaryMeeting': 'Glossar dieses Meetings', 'improve.glossaryTemplate': 'Glossarvorlage', 'improve.diarization': 'Entfernte Sprecher trennen', 'improve.diarizationDesc': 'pyannote im Enddurchlauf verwenden.', 'improve.diarizationUnavailable': 'Erfordert pyannote und eine lokale Laufzeit ohne CPU.', 'improve.start': 'Verbesserung starten', 'improve.started': 'Transkriptverbesserung gestartet',
    'settings.liveMethod': 'Live-Transkriptionsmethode', 'settings.liveMethodChunked': 'In Abschnitten', 'settings.postStop': 'Nach Stop', 'settings.postStopAsk': 'Mich entscheiden lassen', 'settings.postStopAskDesc': 'Schnelltranskript behalten und Verbessern anbieten.', 'settings.postStopAuto': 'Automatisch verbessern', 'settings.postStopAutoDesc': 'Whisper- oder Groq-Enddurchlauf sofort starten.', 'settings.postStopKeep': 'Schnellversion behalten', 'settings.postStopKeepDesc': 'Ohne Zweitverarbeitung beenden; späteres Verbessern bleibt möglich.',
  },
  es: {
    'error.invalidGlossaryMode': 'Elige una opción de glosario válida.', 'error.invalidLiveSetting': 'Elige un ajuste de transcripción en vivo válido.',
    'quick.title': 'La transcripción rápida está lista', 'quick.desc': 'Ya puedes usarla o mejorarla desde el audio guardado.', 'quick.noSource': 'El audio original no está disponible; no se puede mejorar.', 'quick.remoteCombined': 'Los participantes remotos se agrupan como Ellos hasta la diarización.', 'quick.improve': 'Mejorar',
    'improve.title': 'Mejorar transcripción', 'improve.subtitle': 'Volver a procesar el audio guardado con el motor elegido.', 'improve.finalEngine': 'Transcripción final', 'improve.cloudTitle': 'El audio se enviará a Groq', 'improve.cloudDesc': 'La mejora usa el proveedor en la nube seleccionado.', 'improve.glossary': 'Glosario', 'improve.glossaryNone': 'Sin glosario', 'improve.glossaryMeeting': 'Glosario de la reunión', 'improve.glossaryTemplate': 'Plantilla de glosario', 'improve.diarization': 'Separar hablantes remotos', 'improve.diarizationDesc': 'Usar pyannote en el procesamiento final.', 'improve.diarizationUnavailable': 'Requiere pyannote y Local Runtime sin CPU.', 'improve.start': 'Iniciar mejora', 'improve.started': 'Mejora de transcripción iniciada',
    'settings.liveMethod': 'Método de transcripción en vivo', 'settings.liveMethodChunked': 'Por fragmentos', 'settings.postStop': 'Después de Stop', 'settings.postStopAsk': 'Dejarme decidir', 'settings.postStopAskDesc': 'Conservar el texto rápido y mostrar Mejorar.', 'settings.postStopAuto': 'Mejorar automáticamente', 'settings.postStopAutoDesc': 'Ejecutar enseguida la pasada final de Whisper o Groq.', 'settings.postStopKeep': 'Conservar rápida', 'settings.postStopKeepDesc': 'Terminar sin segundo proceso; Mejorar seguirá disponible.',
  },
  fr: {
    'error.invalidGlossaryMode': 'Choisissez une option de glossaire valide.', 'error.invalidLiveSetting': 'Choisissez un réglage de transcription en direct valide.',
    'quick.title': 'La transcription rapide est prête', 'quick.desc': 'Vous pouvez l’utiliser maintenant ou l’améliorer depuis l’audio conservé.', 'quick.noSource': 'L’audio source est indisponible ; aucune amélioration n’est possible.', 'quick.remoteCombined': 'Les participants distants restent regroupés sous « Eux » avant diarisation.', 'quick.improve': 'Améliorer',
    'improve.title': 'Améliorer la transcription', 'improve.subtitle': 'Retraiter l’audio enregistré avec le moteur choisi.', 'improve.finalEngine': 'Transcription finale', 'improve.cloudTitle': 'L’audio sera envoyé à Groq', 'improve.cloudDesc': 'L’amélioration utilise le fournisseur cloud sélectionné.', 'improve.glossary': 'Glossaire', 'improve.glossaryNone': 'Sans glossaire', 'improve.glossaryMeeting': 'Glossaire de la réunion', 'improve.glossaryTemplate': 'Modèle de glossaire', 'improve.diarization': 'Séparer les voix distantes', 'improve.diarizationDesc': 'Utiliser pyannote lors du traitement final.', 'improve.diarizationUnavailable': 'Nécessite pyannote et un Local Runtime hors CPU.', 'improve.start': 'Démarrer l’amélioration', 'improve.started': 'Amélioration de la transcription démarrée',
    'settings.liveMethod': 'Méthode de transcription en direct', 'settings.liveMethodChunked': 'Par blocs', 'settings.postStop': 'Après Stop', 'settings.postStopAsk': 'Me laisser choisir', 'settings.postStopAskDesc': 'Garder le texte rapide et proposer Améliorer.', 'settings.postStopAuto': 'Améliorer automatiquement', 'settings.postStopAutoDesc': 'Lancer immédiatement la passe finale Whisper ou Groq.', 'settings.postStopKeep': 'Garder la version rapide', 'settings.postStopKeepDesc': 'Terminer sans second traitement ; amélioration possible plus tard.',
  },
  pt: {
    'error.invalidGlossaryMode': 'Escolha uma opção de glossário válida.', 'error.invalidLiveSetting': 'Escolha uma configuração válida de transcrição ao vivo.',
    'quick.title': 'A transcrição rápida está pronta', 'quick.desc': 'Já pode usá-la ou melhorá-la a partir do áudio guardado.', 'quick.noSource': 'O áudio original não está disponível; não é possível melhorar.', 'quick.remoteCombined': 'Os participantes remotos ficam agrupados como Eles até à diarização.', 'quick.improve': 'Melhorar',
    'improve.title': 'Melhorar transcrição', 'improve.subtitle': 'Processar novamente o áudio guardado com o motor escolhido.', 'improve.finalEngine': 'Transcrição final', 'improve.cloudTitle': 'O áudio será enviado para a Groq', 'improve.cloudDesc': 'A melhoria usa o fornecedor de nuvem selecionado.', 'improve.glossary': 'Glossário', 'improve.glossaryNone': 'Sem glossário', 'improve.glossaryMeeting': 'Glossário da reunião', 'improve.glossaryTemplate': 'Modelo de glossário', 'improve.diarization': 'Separar oradores remotos', 'improve.diarizationDesc': 'Usar pyannote no processamento final.', 'improve.diarizationUnavailable': 'Requer pyannote e Local Runtime fora da CPU.', 'improve.start': 'Iniciar melhoria', 'improve.started': 'Melhoria da transcrição iniciada',
    'settings.liveMethod': 'Método de transcrição ao vivo', 'settings.liveMethodChunked': 'Por blocos', 'settings.postStop': 'Após Stop', 'settings.postStopAsk': 'Deixar-me decidir', 'settings.postStopAskDesc': 'Manter o texto rápido e mostrar Melhorar.', 'settings.postStopAuto': 'Melhorar automaticamente', 'settings.postStopAutoDesc': 'Executar logo a passagem final Whisper ou Groq.', 'settings.postStopKeep': 'Manter rápida', 'settings.postStopKeepDesc': 'Terminar sem segundo processamento; Melhorar continua disponível.',
  },
  zh: {
    'error.invalidGlossaryMode': '请选择有效的术语表选项。', 'error.invalidLiveSetting': '请选择有效的实时转录设置。',
    'quick.title': '快速转录已就绪', 'quick.desc': '现在即可使用，也可通过保存的源音频提高准确度。', 'quick.noSource': '源音频不可用，无法改进此转录。', 'quick.remoteCombined': '在说话人分离改进前，远程参与者合并显示为“对方”。', 'quick.improve': '改进',
    'improve.title': '改进转录', 'improve.subtitle': '使用所选最终引擎重新处理保存的音频。', 'improve.finalEngine': '最终转录', 'improve.cloudTitle': '音频将发送到 Groq', 'improve.cloudDesc': '改进过程使用所选云端转录服务。', 'improve.glossary': '术语表', 'improve.glossaryNone': '不使用术语表', 'improve.glossaryMeeting': '当前会议术语表', 'improve.glossaryTemplate': '术语表模板', 'improve.diarization': '分离远程说话人', 'improve.diarizationDesc': '在最终处理中使用 pyannote。', 'improve.diarizationUnavailable': '需要已下载的 pyannote 和非 CPU Local Runtime。', 'improve.start': '开始改进', 'improve.started': '已开始改进转录',
    'settings.liveMethod': '实时转录方式', 'settings.liveMethodChunked': '分块', 'settings.postStop': '停止后', 'settings.postStopAsk': '由我决定', 'settings.postStopAskDesc': '保留快速转录并显示“改进”。', 'settings.postStopAuto': '自动改进', 'settings.postStopAutoDesc': '立即运行所选 Whisper 或 Groq 最终处理。', 'settings.postStopKeep': '保留快速版', 'settings.postStopKeepDesc': '不进行二次处理；之后仍可改进。',
  },
  ja: {
    'error.invalidGlossaryMode': '有効な用語集オプションを選択してください。', 'error.invalidLiveSetting': '有効なライブ文字起こし設定を選択してください。',
    'quick.title': 'クイック文字起こしが完了しました', 'quick.desc': 'このまま使うか、保存した音声から精度を改善できます。', 'quick.noSource': '元の音声がないため改善できません。', 'quick.remoteCombined': '話者分離で改善するまで、リモート参加者は「相手」にまとめられます。', 'quick.improve': '改善',
    'improve.title': '文字起こしを改善', 'improve.subtitle': '保存した音声を選択した最終エンジンで再処理します。', 'improve.finalEngine': '最終文字起こし', 'improve.cloudTitle': '音声を Groq に送信します', 'improve.cloudDesc': '改善には選択したクラウド文字起こしサービスを使います。', 'improve.glossary': '用語集', 'improve.glossaryNone': '用語集なし', 'improve.glossaryMeeting': '現在の会議の用語集', 'improve.glossaryTemplate': '用語集テンプレート', 'improve.diarization': 'リモート話者を分離', 'improve.diarizationDesc': '最終処理で pyannote を使います。', 'improve.diarizationUnavailable': 'pyannote と CPU 以外の Local Runtime が必要です。', 'improve.start': '改善を開始', 'improve.started': '文字起こしの改善を開始しました',
    'settings.liveMethod': 'ライブ文字起こし方式', 'settings.liveMethodChunked': 'チャンク方式', 'settings.postStop': '停止後', 'settings.postStopAsk': '自分で決める', 'settings.postStopAskDesc': 'クイック版を残して「改善」を表示します。', 'settings.postStopAuto': '自動で改善', 'settings.postStopAutoDesc': 'Whisper または Groq の最終処理をすぐ実行します。', 'settings.postStopKeep': 'クイック版を保持', 'settings.postStopKeepDesc': '二次処理なしで終了し、後から改善できます。',
  },
  ko: {
    'error.invalidGlossaryMode': '올바른 용어집 옵션을 선택하세요.', 'error.invalidLiveSetting': '올바른 실시간 전사 설정을 선택하세요.',
    'quick.title': '빠른 전사가 준비되었습니다', 'quick.desc': '지금 사용하거나 저장된 원본 오디오로 정확도를 높일 수 있습니다.', 'quick.noSource': '원본 오디오가 없어 개선할 수 없습니다.', 'quick.remoteCombined': '화자 분리 개선 전에는 원격 참가자가 모두 상대방으로 표시됩니다.', 'quick.improve': '개선',
    'improve.title': '전사 개선', 'improve.subtitle': '저장된 오디오를 선택한 최종 엔진으로 다시 처리합니다.', 'improve.finalEngine': '최종 전사', 'improve.cloudTitle': '오디오가 Groq로 전송됩니다', 'improve.cloudDesc': '선택한 클라우드 전사 공급자로 개선합니다.', 'improve.glossary': '용어집', 'improve.glossaryNone': '용어집 없음', 'improve.glossaryMeeting': '현재 회의 용어집', 'improve.glossaryTemplate': '용어집 템플릿', 'improve.diarization': '원격 화자 분리', 'improve.diarizationDesc': '최종 처리에 pyannote를 사용합니다.', 'improve.diarizationUnavailable': 'pyannote와 CPU 이외의 Local Runtime이 필요합니다.', 'improve.start': '개선 시작', 'improve.started': '전사 개선을 시작했습니다',
    'settings.liveMethod': '실시간 전사 방식', 'settings.liveMethodChunked': '청크 방식', 'settings.postStop': '중지 후', 'settings.postStopAsk': '직접 결정', 'settings.postStopAskDesc': '빠른 전사를 유지하고 개선 버튼을 표시합니다.', 'settings.postStopAuto': '자동 개선', 'settings.postStopAutoDesc': 'Whisper 또는 Groq 최종 처리를 즉시 실행합니다.', 'settings.postStopKeep': '빠른 버전 유지', 'settings.postStopKeepDesc': '두 번째 처리 없이 끝내고 나중에 개선할 수 있습니다.',
  },
  tr: {
    'error.invalidGlossaryMode': 'Geçerli bir sözlük seçeneği seçin.', 'error.invalidLiveSetting': 'Geçerli bir canlı yazıya dökme ayarı seçin.',
    'quick.title': 'Hızlı döküm hazır', 'quick.desc': 'Şimdi kullanabilir veya kayıtlı kaynak sesten iyileştirebilirsiniz.', 'quick.noSource': 'Kaynak ses yok; bu döküm iyileştirilemez.', 'quick.remoteCombined': 'Konuşmacı ayrımı yapılana kadar uzaktaki katılımcılar “Onlar” olarak birleşir.', 'quick.improve': 'İyileştir',
    'improve.title': 'Dökümü iyileştir', 'improve.subtitle': 'Kayıtlı sesi seçilen son motorla yeniden işle.', 'improve.finalEngine': 'Son yazıya dökme', 'improve.cloudTitle': 'Ses Groq’a gönderilecek', 'improve.cloudDesc': 'İyileştirme seçilen bulut sağlayıcısını kullanır.', 'improve.glossary': 'Sözlük', 'improve.glossaryNone': 'Sözlüksüz', 'improve.glossaryMeeting': 'Geçerli toplantı sözlüğü', 'improve.glossaryTemplate': 'Sözlük şablonu', 'improve.diarization': 'Uzak konuşmacıları ayır', 'improve.diarizationDesc': 'Son işlemde pyannote kullan.', 'improve.diarizationUnavailable': 'pyannote ve CPU dışı Local Runtime gerekir.', 'improve.start': 'İyileştirmeyi başlat', 'improve.started': 'Döküm iyileştirmesi başladı',
    'settings.liveMethod': 'Canlı yazıya dökme yöntemi', 'settings.liveMethodChunked': 'Parçalarla', 'settings.postStop': 'Stop sonrasında', 'settings.postStopAsk': 'Bana sor', 'settings.postStopAskDesc': 'Hızlı metni tut ve İyileştir eylemini göster.', 'settings.postStopAuto': 'Otomatik iyileştir', 'settings.postStopAutoDesc': 'Whisper veya Groq son işlemini hemen çalıştır.', 'settings.postStopKeep': 'Hızlı sürümü tut', 'settings.postStopKeepDesc': 'İkinci işlem olmadan bitir; sonradan iyileştirilebilir.',
  },
  it: {
    'error.invalidGlossaryMode': 'Scegli un’opzione di glossario valida.', 'error.invalidLiveSetting': 'Scegli un’impostazione valida per la trascrizione live.',
    'quick.title': 'La trascrizione rapida è pronta', 'quick.desc': 'Puoi usarla subito o migliorarla dall’audio sorgente salvato.', 'quick.noSource': 'L’audio sorgente non è disponibile; non è possibile migliorarla.', 'quick.remoteCombined': 'I partecipanti remoti restano uniti come “Loro” fino alla diarizzazione.', 'quick.improve': 'Migliora',
    'improve.title': 'Migliora trascrizione', 'improve.subtitle': 'Rielabora l’audio salvato con il motore finale scelto.', 'improve.finalEngine': 'Trascrizione finale', 'improve.cloudTitle': 'L’audio verrà inviato a Groq', 'improve.cloudDesc': 'Il miglioramento usa il provider cloud selezionato.', 'improve.glossary': 'Glossario', 'improve.glossaryNone': 'Senza glossario', 'improve.glossaryMeeting': 'Glossario della riunione', 'improve.glossaryTemplate': 'Modello di glossario', 'improve.diarization': 'Separa interlocutori remoti', 'improve.diarizationDesc': 'Usa pyannote nell’elaborazione finale.', 'improve.diarizationUnavailable': 'Richiede pyannote e Local Runtime non CPU.', 'improve.start': 'Avvia miglioramento', 'improve.started': 'Miglioramento della trascrizione avviato',
    'settings.liveMethod': 'Metodo di trascrizione live', 'settings.liveMethodChunked': 'A blocchi', 'settings.postStop': 'Dopo Stop', 'settings.postStopAsk': 'Lascia decidere a me', 'settings.postStopAskDesc': 'Mantieni il testo rapido e mostra Migliora.', 'settings.postStopAuto': 'Migliora automaticamente', 'settings.postStopAutoDesc': 'Avvia subito il passaggio finale Whisper o Groq.', 'settings.postStopKeep': 'Mantieni rapida', 'settings.postStopKeepDesc': 'Termina senza seconda elaborazione; Migliora resta disponibile.',
  },
  pl: {
    'error.invalidGlossaryMode': 'Wybierz prawidłową opcję słownika.', 'error.invalidLiveSetting': 'Wybierz prawidłowe ustawienie transkrypcji na żywo.',
    'quick.title': 'Szybka transkrypcja jest gotowa', 'quick.desc': 'Możesz jej użyć lub poprawić ją z zapisanego dźwięku.', 'quick.noSource': 'Brak dźwięku źródłowego, więc nie można jej poprawić.', 'quick.remoteCombined': 'Do czasu diarizacji zdalni uczestnicy są połączeni jako „Oni”.', 'quick.improve': 'Ulepsz',
    'improve.title': 'Ulepsz transkrypcję', 'improve.subtitle': 'Przetwórz zapisany dźwięk wybranym silnikiem końcowym.', 'improve.finalEngine': 'Transkrypcja końcowa', 'improve.cloudTitle': 'Dźwięk zostanie wysłany do Groq', 'improve.cloudDesc': 'Ulepszanie używa wybranego dostawcy chmurowego.', 'improve.glossary': 'Słownik', 'improve.glossaryNone': 'Bez słownika', 'improve.glossaryMeeting': 'Słownik bieżącego spotkania', 'improve.glossaryTemplate': 'Szablon słownika', 'improve.diarization': 'Rozdziel zdalnych mówców', 'improve.diarizationDesc': 'Użyj pyannote w przebiegu końcowym.', 'improve.diarizationUnavailable': 'Wymaga pyannote i Local Runtime bez CPU.', 'improve.start': 'Rozpocznij ulepszanie', 'improve.started': 'Rozpoczęto ulepszanie transkrypcji',
    'settings.liveMethod': 'Metoda transkrypcji na żywo', 'settings.liveMethodChunked': 'Fragmentami', 'settings.postStop': 'Po Stop', 'settings.postStopAsk': 'Pozwól mi zdecydować', 'settings.postStopAskDesc': 'Zachowaj szybki tekst i pokaż Ulepsz.', 'settings.postStopAuto': 'Ulepsz automatycznie', 'settings.postStopAutoDesc': 'Od razu uruchom końcowy przebieg Whisper lub Groq.', 'settings.postStopKeep': 'Zachowaj szybką', 'settings.postStopKeepDesc': 'Zakończ bez drugiego przetwarzania; późniejsze ulepszanie pozostaje dostępne.',
  },
  uk: {
    'error.invalidGlossaryMode': 'Виберіть коректний варіант глосарія.', 'error.invalidLiveSetting': 'Виберіть коректне налаштування живої транскрипції.',
    'quick.title': 'Швидкий транскрипт готовий', 'quick.desc': 'Його вже можна використовувати або покращити зі збереженого аудіо.', 'quick.noSource': 'Початкове аудіо недоступне, тому покращення неможливе.', 'quick.remoteCombined': 'До покращення з діаризацією віддалені учасники об’єднані як «Вони».', 'quick.improve': 'Покращити',
    'improve.title': 'Покращити транскрипт', 'improve.subtitle': 'Повторно обробити збережене аудіо вибраним рушієм.', 'improve.finalEngine': 'Фінальна транскрипція', 'improve.cloudTitle': 'Аудіо буде надіслано до Groq', 'improve.cloudDesc': 'Для покращення використовується вибраний хмарний провайдер.', 'improve.glossary': 'Глосарій', 'improve.glossaryNone': 'Без глосарія', 'improve.glossaryMeeting': 'Глосарій поточної зустрічі', 'improve.glossaryTemplate': 'Шаблон глосарія', 'improve.diarization': 'Розділити віддалених спікерів', 'improve.diarizationDesc': 'Використати pyannote під час фінальної обробки.', 'improve.diarizationUnavailable': 'Потрібні pyannote і Local Runtime не на CPU.', 'improve.start': 'Почати покращення', 'improve.started': 'Покращення транскрипту розпочато',
    'settings.liveMethod': 'Метод живої транскрипції', 'settings.liveMethodChunked': 'Частинами', 'settings.postStop': 'Після Stop', 'settings.postStopAsk': 'Запитати мене', 'settings.postStopAskDesc': 'Залишити швидкий текст і показати «Покращити».', 'settings.postStopAuto': 'Покращувати автоматично', 'settings.postStopAutoDesc': 'Одразу запустити фінальну обробку Whisper або Groq.', 'settings.postStopKeep': 'Залишити швидкий', 'settings.postStopKeepDesc': 'Завершити без повторної обробки; покращити можна пізніше.',
  },
  id: {
    'error.invalidGlossaryMode': 'Pilih opsi glosarium yang valid.', 'error.invalidLiveSetting': 'Pilih pengaturan transkripsi langsung yang valid.',
    'quick.title': 'Transkrip cepat sudah siap', 'quick.desc': 'Gunakan sekarang atau tingkatkan dari audio sumber yang tersimpan.', 'quick.noSource': 'Audio sumber tidak tersedia, sehingga transkrip tidak dapat ditingkatkan.', 'quick.remoteCombined': 'Peserta jarak jauh digabung sebagai Mereka sampai pemisahan pembicara.', 'quick.improve': 'Tingkatkan',
    'improve.title': 'Tingkatkan transkrip', 'improve.subtitle': 'Proses ulang audio tersimpan dengan mesin akhir yang dipilih.', 'improve.finalEngine': 'Transkripsi akhir', 'improve.cloudTitle': 'Audio akan dikirim ke Groq', 'improve.cloudDesc': 'Peningkatan memakai penyedia transkripsi cloud yang dipilih.', 'improve.glossary': 'Glosarium', 'improve.glossaryNone': 'Tanpa glosarium', 'improve.glossaryMeeting': 'Glosarium rapat saat ini', 'improve.glossaryTemplate': 'Templat glosarium', 'improve.diarization': 'Pisahkan pembicara jarak jauh', 'improve.diarizationDesc': 'Gunakan pyannote pada pemrosesan akhir.', 'improve.diarizationUnavailable': 'Memerlukan pyannote dan Local Runtime non-CPU.', 'improve.start': 'Mulai peningkatan', 'improve.started': 'Peningkatan transkrip dimulai',
    'settings.liveMethod': 'Metode transkripsi langsung', 'settings.liveMethodChunked': 'Per potongan', 'settings.postStop': 'Setelah Stop', 'settings.postStopAsk': 'Biarkan saya memilih', 'settings.postStopAskDesc': 'Simpan transkrip cepat dan tampilkan Tingkatkan.', 'settings.postStopAuto': 'Tingkatkan otomatis', 'settings.postStopAutoDesc': 'Segera jalankan pemrosesan akhir Whisper atau Groq.', 'settings.postStopKeep': 'Simpan versi cepat', 'settings.postStopKeepDesc': 'Selesai tanpa pemrosesan kedua; peningkatan tetap tersedia.',
  },
  vi: {
    'error.invalidGlossaryMode': 'Chọn tùy chọn bảng thuật ngữ hợp lệ.', 'error.invalidLiveSetting': 'Chọn cài đặt chép lời trực tiếp hợp lệ.',
    'quick.title': 'Bản chép nhanh đã sẵn sàng', 'quick.desc': 'Bạn có thể dùng ngay hoặc cải thiện từ âm thanh nguồn đã lưu.', 'quick.noSource': 'Không có âm thanh nguồn nên không thể cải thiện.', 'quick.remoteCombined': 'Người tham gia từ xa được gộp thành “Họ” cho đến khi tách người nói.', 'quick.improve': 'Cải thiện',
    'improve.title': 'Cải thiện bản chép', 'improve.subtitle': 'Xử lý lại âm thanh đã lưu bằng bộ máy cuối đã chọn.', 'improve.finalEngine': 'Chép lời cuối', 'improve.cloudTitle': 'Âm thanh sẽ được gửi tới Groq', 'improve.cloudDesc': 'Quá trình cải thiện dùng nhà cung cấp đám mây đã chọn.', 'improve.glossary': 'Bảng thuật ngữ', 'improve.glossaryNone': 'Không dùng bảng thuật ngữ', 'improve.glossaryMeeting': 'Thuật ngữ cuộc họp hiện tại', 'improve.glossaryTemplate': 'Mẫu bảng thuật ngữ', 'improve.diarization': 'Tách người nói từ xa', 'improve.diarizationDesc': 'Dùng pyannote trong xử lý cuối.', 'improve.diarizationUnavailable': 'Cần pyannote và Local Runtime không chạy CPU.', 'improve.start': 'Bắt đầu cải thiện', 'improve.started': 'Đã bắt đầu cải thiện bản chép',
    'settings.liveMethod': 'Phương thức chép lời trực tiếp', 'settings.liveMethodChunked': 'Theo đoạn', 'settings.postStop': 'Sau Stop', 'settings.postStopAsk': 'Để tôi quyết định', 'settings.postStopAskDesc': 'Giữ bản nhanh và hiển thị Cải thiện.', 'settings.postStopAuto': 'Tự động cải thiện', 'settings.postStopAutoDesc': 'Chạy ngay lượt cuối Whisper hoặc Groq.', 'settings.postStopKeep': 'Giữ bản nhanh', 'settings.postStopKeepDesc': 'Kết thúc không xử lý lần hai; vẫn có thể cải thiện sau.',
  },
};

const resources = {
  en: {
    'live.behind': 'Live text is {{seconds}} s behind',
    'live.behindHint': 'Live transcription is falling behind the call. The recording is safe, and the final transcript will still cover everything.',
    'error.liveSetupRequired': 'Install the Live Runtime and selected streaming model first.',
    'error.liveDownloadFailed': 'Live component download failed: {{message}}',
    'warn.liveStreamingError': 'Streaming transcription stopped. Recording continues and saved audio is safe.',
    'settings.liveRuntime': 'Live Runtime',
    'settings.liveModelsHint': 'Choose one; models are downloaded separately.',
    'sidebar.liveOff': 'Off',
    'sidebar.liveSettings': 'Live settings…',
  },
  ru: {
    'live.behind': 'Живой текст отстаёт на {{seconds}} с',
    'live.behindHint': 'Живая транскрипция отстаёт от разговора. Запись в безопасности, итоговый транскрипт всё равно будет полным.',
    'error.liveSetupRequired': 'Сначала установите Live Runtime и выбранную потоковую модель.',
    'error.liveDownloadFailed': 'Не удалось скачать потоковый компонент: {{message}}',
    'warn.liveStreamingError': 'Потоковая транскрипция остановилась. Запись продолжается, сохранённое аудио не пострадало.',
    'settings.liveRuntime': 'Live Runtime',
    'settings.liveModelsHint': 'Выберите одну; модели скачиваются отдельно.',
    'sidebar.liveOff': 'Выкл',
    'sidebar.liveSettings': 'Настройки…',
  },
  de: {
    'live.behind': 'Live-Text hinkt {{seconds}} s hinterher', 'live.behindHint': 'Die Live-Transkription fällt hinter das Gespräch zurück. Die Aufnahme ist sicher, das finale Transkript bleibt vollständig.',
    'error.liveSetupRequired': 'Installieren Sie zuerst Live Runtime und das Streaming-Modell.', 'error.liveDownloadFailed': 'Live-Komponente konnte nicht geladen werden: {{message}}', 'warn.liveStreamingError': 'Streaming wurde beendet. Die Aufnahme läuft weiter und das Audio ist sicher.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Wählen Sie eines; Modelle werden separat geladen.', 'sidebar.liveOff': 'Aus', 'sidebar.liveSettings': 'Live-Einstellungen…',
  },
  es: {
    'live.behind': 'El texto en vivo va {{seconds}} s por detrás', 'live.behindHint': 'La transcripción en vivo se está quedando atrás. La grabación está a salvo y la transcripción final será completa.',
    'error.liveSetupRequired': 'Instala primero Live Runtime y el modelo de streaming.', 'error.liveDownloadFailed': 'Falló la descarga del componente en vivo: {{message}}', 'warn.liveStreamingError': 'El streaming se detuvo. La grabación continúa y el audio está seguro.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Elige uno; se descargan por separado.', 'sidebar.liveOff': 'Apagado', 'sidebar.liveSettings': 'Ajustes en vivo…',
  },
  fr: {
    'live.behind': 'Le texte en direct a {{seconds}} s de retard', 'live.behindHint': 'La transcription en direct prend du retard. L’enregistrement est sûr et la transcription finale restera complète.',
    'error.liveSetupRequired': 'Installez d’abord Live Runtime et le modèle de streaming.', 'error.liveDownloadFailed': 'Échec du téléchargement du composant live : {{message}}', 'warn.liveStreamingError': 'Le streaming s’est arrêté. L’enregistrement continue et l’audio reste sûr.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Choisissez-en un ; chaque modèle se télécharge séparément.', 'sidebar.liveOff': 'Désactivé', 'sidebar.liveSettings': 'Paramètres du direct…',
  },
  pt: {
    'live.behind': 'O texto em direto está {{seconds}} s atrasado', 'live.behindHint': 'A transcrição em direto está a ficar para trás. A gravação está segura e a transcrição final continuará completa.',
    'error.liveSetupRequired': 'Instale primeiro o Live Runtime e o modelo de streaming.', 'error.liveDownloadFailed': 'Falha ao descarregar componente em direto: {{message}}', 'warn.liveStreamingError': 'O streaming parou. A gravação continua e o áudio está seguro.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Escolha um; os modelos são descarregados separadamente.', 'sidebar.liveOff': 'Desligado', 'sidebar.liveSettings': 'Definições ao vivo…',
  },
  zh: {
    'live.behind': '实时文本落后 {{seconds}} 秒', 'live.behindHint': '实时转录正在落后于通话。录音是安全的，最终转录仍会完整。',
    'error.liveSetupRequired': '请先安装 Live Runtime 和所选流式模型。', 'error.liveDownloadFailed': '实时组件下载失败：{{message}}', 'warn.liveStreamingError': '流式转录已停止。录音仍在继续，已保存音频不受影响。', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': '请选择一个；模型单独下载。', 'sidebar.liveOff': '关闭', 'sidebar.liveSettings': '实时设置…',
  },
  ja: {
    'live.behind': 'ライブテキストが {{seconds}} 秒遅れています', 'live.behindHint': 'ライブ文字起こしが通話に追いついていません。録音は安全で、最終的な文字起こしは完全なままです。',
    'error.liveSetupRequired': '先に Live Runtime とストリーミングモデルをインストールしてください。', 'error.liveDownloadFailed': 'ライブコンポーネントのダウンロードに失敗しました：{{message}}', 'warn.liveStreamingError': 'ストリーミング文字起こしが停止しました。録音は続き、保存音声は安全です。', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': '1つ選択します。モデルは個別にダウンロードされます。', 'sidebar.liveOff': 'オフ', 'sidebar.liveSettings': 'ライブ設定…',
  },
  ko: {
    'live.behind': '실시간 텍스트가 {{seconds}}초 뒤처져 있습니다', 'live.behindHint': '실시간 전사가 통화보다 뒤처지고 있습니다. 녹음은 안전하며 최종 전사는 그대로 완전합니다.',
    'error.liveSetupRequired': '먼저 Live Runtime과 스트리밍 모델을 설치하세요.', 'error.liveDownloadFailed': '라이브 구성 요소 다운로드 실패: {{message}}', 'warn.liveStreamingError': '스트리밍 전사가 중지되었습니다. 녹음은 계속되며 저장된 오디오는 안전합니다.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': '하나를 선택하세요. 모델은 별도로 다운로드됩니다.', 'sidebar.liveOff': '끔', 'sidebar.liveSettings': '라이브 설정…',
  },
  tr: {
    'live.behind': 'Canlı metin {{seconds}} sn geride', 'live.behindHint': 'Canlı yazıya dökme görüşmenin gerisinde kalıyor. Kayıt güvende ve nihai döküm yine eksiksiz olacak.',
    'error.liveSetupRequired': 'Önce Live Runtime ve akış modelini yükleyin.', 'error.liveDownloadFailed': 'Canlı bileşen indirilemedi: {{message}}', 'warn.liveStreamingError': 'Akış durdu. Kayıt devam ediyor ve kaydedilen ses güvende.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Birini seçin; modeller ayrı indirilir.', 'sidebar.liveOff': 'Kapalı', 'sidebar.liveSettings': 'Canlı ayarları…',
  },
  it: {
    'live.behind': 'Il testo live è indietro di {{seconds}} s', 'live.behindHint': 'La trascrizione live sta perdendo terreno rispetto alla chiamata. La registrazione è al sicuro e la trascrizione finale resterà completa.',
    'error.liveSetupRequired': 'Installa prima Live Runtime e il modello streaming.', 'error.liveDownloadFailed': 'Download del componente live non riuscito: {{message}}', 'warn.liveStreamingError': 'Lo streaming si è fermato. La registrazione continua e l’audio salvato è al sicuro.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Scegline uno; i modelli si scaricano separatamente.', 'sidebar.liveOff': 'Spento', 'sidebar.liveSettings': 'Impostazioni live…',
  },
  pl: {
    'live.behind': 'Tekst na żywo jest {{seconds}} s z tyłu', 'live.behindHint': 'Transkrypcja na żywo zostaje w tyle za rozmową. Nagranie jest bezpieczne, a końcowa transkrypcja pozostanie pełna.',
    'error.liveSetupRequired': 'Najpierw zainstaluj Live Runtime i model strumieniowy.', 'error.liveDownloadFailed': 'Nie udało się pobrać składnika live: {{message}}', 'warn.liveStreamingError': 'Transkrypcja strumieniowa zatrzymała się. Nagrywanie trwa, a zapisany dźwięk jest bezpieczny.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Wybierz jeden; modele pobierane są osobno.', 'sidebar.liveOff': 'Wył.', 'sidebar.liveSettings': 'Ustawienia na żywo…',
  },
  uk: {
    'live.behind': 'Живий текст відстає на {{seconds}} с', 'live.behindHint': 'Жива транскрипція відстає від розмови. Запис у безпеці, підсумковий транскрипт усе одно буде повним.',
    'error.liveSetupRequired': 'Спочатку встановіть Live Runtime і потокову модель.', 'error.liveDownloadFailed': 'Не вдалося завантажити live-компонент: {{message}}', 'warn.liveStreamingError': 'Потокова транскрипція зупинилася. Запис триває, збережене аудіо в безпеці.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Оберіть одну; моделі завантажуються окремо.', 'sidebar.liveOff': 'Вимк', 'sidebar.liveSettings': 'Налаштування…',
  },
  id: {
    'live.behind': 'Teks langsung tertinggal {{seconds}} dtk', 'live.behindHint': 'Transkripsi langsung tertinggal dari panggilan. Rekaman aman dan transkrip akhir tetap lengkap.',
    'error.liveSetupRequired': 'Instal Live Runtime dan model streaming terlebih dahulu.', 'error.liveDownloadFailed': 'Unduhan komponen live gagal: {{message}}', 'warn.liveStreamingError': 'Streaming berhenti. Perekaman tetap berjalan dan audio tersimpan aman.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Pilih satu; model diunduh terpisah.', 'sidebar.liveOff': 'Mati', 'sidebar.liveSettings': 'Pengaturan live…',
  },
  vi: {
    'live.behind': 'Văn bản trực tiếp chậm {{seconds}} giây', 'live.behindHint': 'Chép lời trực tiếp đang tụt lại so với cuộc gọi. Bản ghi vẫn an toàn và bản chép cuối vẫn đầy đủ.',
    'error.liveSetupRequired': 'Hãy cài Live Runtime và mô hình streaming trước.', 'error.liveDownloadFailed': 'Tải thành phần trực tiếp thất bại: {{message}}', 'warn.liveStreamingError': 'Streaming đã dừng. Ghi âm vẫn tiếp tục và âm thanh đã lưu an toàn.', 'settings.liveRuntime': 'Live Runtime', 'settings.liveModelsHint': 'Chọn một; mô hình được tải riêng.', 'sidebar.liveOff': 'Tắt', 'sidebar.liveSettings': 'Cài đặt trực tiếp…',
  },
};

const languageLabels = {
  'language.en': 'English',
  'language.ru': 'Русский',
  'language.es': 'Español',
  'language.de': 'Deutsch',
  'language.fr': 'Français',
  'language.pt': 'Português',
  'language.ja': '日本語 · beta',
  'language.zh': '简体中文 · beta',
};

const autoLabels = {
  en: 'Auto detect', ru: 'Автоопределение', de: 'Automatisch erkennen',
  es: 'Detección automática', fr: 'Détection automatique', pt: 'Deteção automática',
  zh: '自动检测', ja: '自動検出', ko: '자동 감지', tr: 'Otomatik algıla',
  it: 'Rilevamento automatico', pl: 'Wykryj automatycznie', uk: 'Автовизначення',
  id: 'Deteksi otomatis', vi: 'Tự động nhận diện',
};

for (const [locale, values] of Object.entries(resources)) {
  Object.assign(feature[locale], languageLabels, {
    'language.auto': autoLabels[locale],
  }, values);
}

export default feature;
