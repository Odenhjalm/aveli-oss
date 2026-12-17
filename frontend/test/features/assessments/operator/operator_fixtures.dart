const operatorTestTexts = <String, String>{
  'assessment.operator.list.title': 'Utbildningarnas diplomprov',
  'assessment.operator.list.family.label': 'Utbildning',
  'assessment.operator.list.empty': 'Det finns inga prov att visa.',
  'assessment.operator.back': 'Tillbaka',
  'assessment.operator.review_request.return': 'Lämna tillbaka med kommentar',
  'assessment.operator.review_request.reason': 'Vad behöver läraren ändra?',
  'assessment.operator.review_request.return.confirm':
      'Lämna tillbaka versionen',
  'assessment.operator.review_notice.open': 'Öppna granskningen',
  'assessment.operator.page.title': 'Diplomprov och kvalitetsförsäkran',
  'assessment.operator.review.qa_confirmed':
      'Läraren har bekräftat kvalitetsförsäkran.',
  'assessment.operator.review.qa_missing': 'Bekräftelse saknas.',
  'assessment.operator.review.questions': 'Frågor och källunderlag',
  'assessment.operator.review.explanation': 'Förklaring',
  'assessment.operator.approve.body':
      'Läs minst en femtedel av frågorna innan du godkänner.',
  'assessment.operator.approve.cta': 'Godkänn versionen',
  'assessment.operator.title.heading': 'Godkänn diplomtiteln',
  'assessment.operator.title.missing':
      'Läraren har inte lämnat något titelförslag.',
  'assessment.operator.title.body': 'Godkänn den föreslagna titeln.',
  'assessment.operator.title.approve': 'Godkänn titeln',
  'assessment.operator.title.approved': 'Titeln är godkänd av Aveli.',
  'assessment.operator.refresh': 'Hämta senaste läget',
  'assessment.operator.command_failed': 'Ändringen kunde inte bekräftas.',
  'assessment.operator.retry': 'Försök igen',
  'assessment.operator.loading': 'Hämtar granskningsunderlaget…',
  'assessment.operator.load_failed': 'Granskningsunderlaget kunde inte hämtas.',
  'assessment.operator.bank.title': 'Avelis kvalitetsförsäkransfrågor',
  'assessment.operator.bank.body': 'Frågorna skrivs och granskas av Aveli.',
  'assessment.operator.bank.empty': 'Utkastet innehåller inga frågor.',
  'assessment.operator.bank.add': 'Lägg till fråga',
  'assessment.operator.bank.question.label': 'Fråga',
  'assessment.operator.bank.kind.label': 'Frågetyp',
  'assessment.operator.bank.kind.single': 'Ett rätt svar',
  'assessment.operator.bank.kind.multi': 'Flera rätta svar',
  'assessment.operator.bank.single.help':
      'Ange minst fyra alternativ och markera ett rätt svar.',
  'assessment.operator.bank.multi.help':
      'Ange minst fyra alternativ och markera alla rätta svar.',
  'assessment.operator.bank.invalid_key':
      'Facit saknas eller stämmer inte med frågetypen och alternativen.',
  'assessment.operator.bank.invalid_options':
      'Svarsalternativen följer inte reglerna för frågetypen.',
  'assessment.operator.bank.option.label': 'Svarsalternativ',
  'assessment.operator.bank.correct.option': 'Markera som rätt svar',
  'assessment.operator.bank.explanation.label': 'Förklaring',
  'assessment.operator.bank.save': 'Spara frågorna',
  'assessment.operator.bank.publish.cta': 'Publicera Avelis bank',
  'assessment.operator.cancel': 'Avbryt',
};
List<Object?> operatorTestBundles() => [
  {
    'bundle_id': 'assessment.operator.v1',
    'locale': 'sv-SE',
    'version': '1',
    'hash': 'test',
    'texts': operatorTestTexts,
  },
];
Map<String, Object?> operatorTestDefinition() => {
  'course_family_id': 'family',
  'title': 'Etikhandledare',
  'title_status': 'proposed',
  'updated_at': '2026-09-23T12:00:00+00:00',
  'presentation': {
    'proposed_title': 'Föreslagen titel: Diplomerad Etikhandledare',
  },
};
Map<String, Object?> operatorTestReview({bool approvalAvailable = true}) => {
  'assessment': {'id': 'assessment'},
  'version': {
    'version': 2,
    'presentation': {'status': 'Utkast'},
  },
  'definition': operatorTestDefinition(),
  'questions': [
    for (var i = 0; i < 6; i++)
      {
        'id': 'q-$i',
        'prompt': 'Vad gäller för fråga $i?',
        'options': ['A', 'B', 'C', 'D'],
        'explanation': 'Förklaringen följer kursen.',
        'presentation': {'source': 'Källa: Etiska gränser, 2'},
        'source_text': 'Det refererade underlaget.',
      },
  ],
  'review': {
    'submission_id': 'submission',
    'state': 'requested',
    'review_revision': 'a' * 64,
    'editable': false,
    'actions': approvalAvailable ? ['approve', 'return'] : <String>[],
    'presentation': <String, Object?>{},
  },
  'review_revision': 'a' * 64,
  'review_required_count': 2,
  'approval_available': approvalAvailable,
  'quality_assurance_confirmed': true,
  'publication_refusal_details': <Object?>[],
  'presentation': {
    'title': 'Granska Etik · version 2',
    'bank': 'Frågor i lärarens bank: 6 · Frågor per diplomprov: 25',
    'review_minimum': 'Läs minst 2 av 6 frågor före godkännandet.',
    'approve_title': 'Godkänn diplomprovets version 2',
  },
  'text_bundles': operatorTestBundles(),
};
Map<String, Object?> operatorTestInventory() => {
  'items': <Object?>[],
  'next_cursor': null,
  'presentation': {'label': 'Nästa'},
  'text_bundles': operatorTestBundles(),
};
Map<String, Object?> operatorTestBank() => {
  'draft_version': 3,
  'questions': [
    {
      'id': 'aveli-q',
      'position': 1,
      'kind': 'single',
      'prompt': 'Vad får en diplomerad säga?',
      'options': ['A', 'B', 'C', 'D'],
      'explanation': 'Därför.',
      'correct': [0],
    },
  ],
  'presentation': {
    'status': 'Utkastversion 3 · Frågor: 1',
    'publish_title': 'Publicera Avelis bank, version 3',
    'publish_body':
        'Frågor i den här versionen: 1. Den publicerade versionen ändras inte.',
  },
  'text_bundles': operatorTestBundles(),
};
