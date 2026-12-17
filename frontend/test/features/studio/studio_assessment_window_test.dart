import 'package:dio/dio.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_async.dart';
import 'package:aveli/features/studio/presentation/studio_draft_bank_review.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_review_models.dart';
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_editor_row.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_window_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/theme/light_theme.dart';
import 'package:aveli/shared/widgets/brand_header.dart';


const Map<String, String> _texts = <String, String>{
  'assessment.studio.question.add': 'Lägg till fråga',
  'assessment.studio.question.kind.label': 'Frågetyp',
  'assessment.studio.question.kind.single': 'Ett rätt svar',
  'assessment.studio.question.kind.multi': 'Flera rätta svar',
  'assessment.studio.question.kind.boolean': 'Sant eller falskt',
  'assessment.studio.question.source.lesson.label': 'Källlektion',
  'assessment.studio.question.source.block.label': 'Källblock',
  'assessment.studio.question.source.block.help':
      'Välj avsnittet som frågans svar bygger på.',
  'assessment.studio.question.source.block.empty':
      'Lektionen saknar avsnitt att välja. Välj en annan lektion.',
  'assessment.studio.question.missing_prompt': 'Skriv en fråga.',
  'assessment.studio.loading': 'Hämtar prov och frågebanker…',
  'assessment.studio.load_failed':
      'Prov och frågebanker kunde inte hämtas. Försök igen.',
  'assessment.studio.save_failed':
      'Ändringen kunde inte bekräftas. Hämta det senaste läget innan du försöker igen.',
  'assessment.studio.retry': 'Försök igen',
  'assessment.studio.question.save_retry':
      'Frågan kunde inte sparas. Din text finns kvar. Försök spara igen.',
  'assessment.studio.question.save_check_failed':
      'Vi kunde inte kontrollera om frågan sparades. Din text finns kvar. Försök spara igen.',
  'assessment.studio.question.draft_changed':
      'Utkastet har ändrats och frågan kan inte sparas här. Din text finns kvar så att du kan kopiera den.',
  'assessment.studio.refresh': 'Hämta senaste läget',
  'assessment.studio.placement.lesson.label': 'Efter lektion',
  'assessment.studio.placement.draw.label': 'Antal frågor i provet',
  'assessment.studio.placement.create': 'Skapa provplacering',
  'assessment.studio.placement.scope.family': 'Diplomprov efter utbildningen',
  'assessment.studio.placement.scope.course': 'Delprov efter kursen',
  'assessment.studio.question.edit.title': 'Ändra fråga',
  'assessment.studio.question.prompt.label': 'Fråga',
  'assessment.studio.question.option.label': 'Svarsalternativ',
  'assessment.studio.question.correct.option': 'Markera som rätt svar',
  'assessment.studio.question.explanation.label': 'Förklaring',
  'assessment.studio.question.save': 'Spara frågan',
  'assessment.studio.question.cancel': 'Avbryt',
  'assessment.studio.title.label': 'Föreslagen diplomtitel',
  'assessment.studio.section.title': 'Delprov och diplomprov',
  'assessment.studio.bank.status': 'Frågebank: {n} frågor · {publicerade}',
  'assessment.studio.generate.cta': 'Skapa frågeförslag från kursmaterialet',
  'assessment.studio.generate.no_text': '{n} lektioner saknar text.',
  'assessment.studio.review.header': 'Frågeförslag · {n} st',
  'assessment.studio.review.source': 'Källa: {lektion}, {block}',
  'assessment.studio.review.approve': 'Godkänn',
  'assessment.studio.review.edit': 'Ändra',
  'assessment.studio.review.regenerate': 'Generera om',
  'assessment.studio.review.reject': 'Stryk',
  'assessment.studio.checklist.follows_text': 'Svaret följer av texten',
  'assessment.studio.checklist.one_answer': 'Bara ett svar är rätt',
  'assessment.studio.checklist.answer_key':
      'Facit stämmer med frågan och frågetypen',
  'assessment.studio.question.duplicate_subtest':
      'Diplomfrågan har samma formulering som en delprovsfråga. Skriv om frågan och granska den igen.',
  'assessment.studio.question.single.help':
      'Ange minst fyra alternativ och markera ett rätt svar.',
  'assessment.studio.question.multi.help':
      'Ange minst fyra alternativ och markera alla rätta svar.',
  'assessment.studio.question.boolean.help':
      'Sant/falskt har två alternativ och ett rätt svar. Frågetypen får bara användas i delprov.',
  'assessment.studio.question.invalid_key':
      'Facit saknas eller stämmer inte med frågetypen och alternativen.',
  'assessment.studio.question.invalid_options':
      'Svarsalternativen följer inte reglerna för frågetypen.',
  'assessment.studio.question.invalid_source':
      'Välj en källlektion och ett avsnitt som frågans svar bygger på.',
  'assessment.studio.question.missing_explanation':
      'Skriv en förklaring som hjälper eleven att förstå vad som behöver läsas om.',
  'assessment.studio.checklist.no_trick': 'Ingen kuggfråga',
  'assessment.studio.checklist.balanced': 'Alternativen är lika rimliga',
  'assessment.studio.publish.title': 'Publicera version {n}',
  'assessment.studio.publish.body':
      'Versionen ändras inte; ändringar blir version {nästa}.',
  'assessment.studio.publish.cta': 'Publicera',
  'assessment.studio.publish.refused.bank_too_small':
      'Banken är för liten: minst {krav} frågor krävs för {urval} serverade.',
  'assessment.studio.publish.refused.unapproved':
      '{n} frågor saknar ditt godkännande.',
  'assessment.studio.publish.refused.empty_lesson':
      'Lektionen {lektion} saknar innehåll.',
  'assessment.studio.publish.refused.operator_approval':
      'Diplomprovet väntar på Avelis godkännande.',
  'assessment.studio.publish.refused.qa_confirmation':
      'Bekräfta att kursen innehåller kvalitetsförsäkran.',
  'assessment.studio.signature.title': 'Examinatorns signatur',
  'assessment.studio.signature.label': 'Namn som det ska stå på diplomet',
  'assessment.studio.signature.save': 'Spara',
  'assessment.studio.title.title': 'Diplomets titel',
  'assessment.studio.title.body': 'Titeln är ett löfte utåt.',
  'assessment.studio.title.prefix': 'Diplomerad',
  'assessment.studio.title.submit': 'Skicka för godkännande',
  'assessment.studio.title.pending': 'Väntar på godkännande',
  'assessment.studio.title.approved': 'Godkänd',
  'assessment.studio.qa.checkbox': 'Kursen innehåller kvalitetsförsäkran',
  'assessment.studio.results.subtests': 'Godkända delprov',
  'assessment.studio.results.credentials': 'Utfärdade diplom',
  'assessment.studio.results.holders': 'Diplomerade elever',
  'assessment.studio.step.create_and_generate':
      'Skapa delprov och frågeförslag',
  'assessment.studio.placement.delete': 'Ta bort',
  'assessment.studio.placement.deleted': 'Provet är borttaget.',
  'assessment.studio.placement.refused.draw_locked.published':
      'Antalet frågor kan inte ändras efter att provet har publicerats.',
  'assessment.studio.placement.refused.draw_locked.operator_approved':
      'Antalet frågor är låst sedan Aveli godkände versionen.',
  'assessment.studio.version.new': 'Skapa ny version',
  'assessment.studio.review.reject_confirm':
      'Frågan stryks ur banken. Det går inte att ångra.',
  'assessment.studio.review.approved': 'Godkänd',
  'assessment.studio.signature.refused.signature_locked':
      'Signaturen kan inte ändras efter att ett diplom har utfärdats.',
};

final Map<String, String> _oldTexts = <String, String>{
  for (final entry in _texts.entries)
    if (!const {
      'assessment.studio.placement.scope.course',
      'assessment.studio.step.create_and_generate',
      'assessment.studio.placement.delete',
      'assessment.studio.placement.deleted',
      'assessment.studio.placement.refused.draw_locked.published',
      'assessment.studio.placement.refused.draw_locked.operator_approved',
      'assessment.studio.version.new',
      'assessment.studio.review.reject_confirm',
      'assessment.studio.review.approved',
      'assessment.studio.signature.refused.signature_locked',
    }.contains(entry.key))
      entry.key: entry.value,
};

List<Object?> _bundles([Map<String, String>? texts]) => <Object?>[
  <String, Object?>{
    'bundle_id': 'assessment.studio.v1',
    'locale': 'sv-SE',
    'version': '1',
    'hash': 'abc',
    'texts': texts ?? _texts,
  },
];

const _homeHint =
    'Diplomprovet, signaturen och titeln sköts i utbildningens sista kurs: Steg 2.';
const _createConfirm =
    'Delprovet läggs efter kursen: 5 frågor per försök ur en bank på minst 25. '
    'Placeringen går inte att flytta. Frågeförslag skapas för delprovet och för '
    'stegets andel av diplomprovet, 30 frågor.';
const _createConfirmNoDiploma =
    'Delprovet läggs efter kursen: 5 frågor per försök ur en bank på minst 25. '
    'Placeringen går inte att flytta. Frågeförslag skapas för delprovet.';
const _diplomaFirst =
    'Skapa diplomprovet i Steg 2 först. Antalet frågor per försök bestäms där.';
const _ineligible =
    'Utbildningen behöver minst två publika premiumkurser för att få ett diplomprov.';
const _shareSentence = 'Stegets andel av diplomprovet: 0 av 30 frågor godkända';
const _running = 'Frågeförslagen skapas.';
const _progress = 'Lektioner klara: 1 av 2 · Förslag hittills: 9';
const _completed = '9 nya frågeförslag från Steg 1 väntar på din granskning.';
const _completedNone = 'Inga frågeförslag skapades.';
const _aborted =
    'Genereringen avbröts efter 4 förslag från Steg 1. De väntar på din '
    'granskning. Tryck igen för att fylla resten.';
const _skipped =
    'Lektioner som inte gav några förslag: 1. Frågorna till dem skriver du själv.';
const _blockedFilled =
    'Frågebankerna är fyllda. Det finns inget att skapa. Stryk en fråga om du '
    'vill ha ett nytt förslag.';
const _blockedRunning =
    'En generering pågår redan i Steg 2. Vänta tills den är klar.';
const _deleteConfirm =
    'Provet och dess 12 frågeförslag tas bort. Det går inte att ångra.';
const _newVersionConfirm =
    'Den publicerade banken kopieras till version 2. Du godkänner frågorna på '
    'nytt. Aveli godkänner diplomprovets version innan den publiceras.';
const _versionCreated = 'Version 2 är skapad som utkast.';
const _subtestMissing =
    'Diplomprovet kan inte publiceras förrän varje steg har ett publicerat '
    'delprov. Steg utan: Steg 1, Steg 2.';
const _operatorApproved = 'Godkänt av Aveli';
const _approvalLost =
    'Avelis godkännande gäller inte längre, eftersom frågorna ändrades.';
const _drawCreateConfirm22 =
    'Diplomprovet skapas för hela utbildningen: 22 frågor per försök ur en bank '
    'på minst 66. Antalet låses när Aveli har godkänt versionen.';

Map<String, Object?> _assessment({
  String id = 'a-1',
  String scope = 'course',
  String? courseId = 'c-1',
}) => <String, Object?>{
  'id': id,
  'course_family_id': 'f-1',
  'scope': scope,
  'course_id': scope == 'family' ? null : courseId,
  'lesson_id': scope == 'lesson' ? 'l-1' : null,
  'title': scope == 'family' ? 'Diplomprov' : 'Delprov efter kursen',
  'served_question_count': scope == 'family' ? 20 : 5,
  'status': 'draft',
  'author_user_id': 't-1',
  'created_at': '2026-09-22T10:00:00+00:00',
  'updated_at': '2026-09-22T10:00:00+00:00',
};

Map<String, Object?> _version({
  String assessmentId = 'a-1',
  int version = 1,
  bool published = false,
  bool operatorApproved = false,
}) => <String, Object?>{
  'id': 'v-$assessmentId-$version',
  'assessment_id': assessmentId,
  'version': version,
  'published_at': published ? '2026-09-22T12:00:00+00:00' : null,
  'published_by': published ? 't-1' : null,
  'question_bank_hash': published ? 'ab' * 32 : null,
  'lesson_ids': <String>['l-1'],
  'operator_approved_by': operatorApproved ? 'o-1' : null,
  'operator_approved_at': operatorApproved ? '2026-09-22T11:00:00+00:00' : null,
  'created_at': '2026-09-22T10:00:00+00:00',
};

Map<String, Object?> _row({
  String id = 'a-1',
  String scope = 'course',
  bool draft = true,
  bool published = false,
  List<Map<String, Object?>> refusals = const [],
  bool canDelete = false,
  String? deleteConfirm,
  bool canNewVersion = false,
  String? newVersionConfirm,
  Map<String, Object?>? drawLocked,
  Map<String, Object?>? operatorApproval,
  String? operatorApprovalText,
  bool newFields = true,
}) => <String, Object?>{
  'presentation': <String, String>{
    'title': scope == 'family' ? 'Diplomprov' : 'Delprov efter kursen',
    'draw': scope == 'family' ? '20 frågor' : '5 frågor',
    if (draft) 'publish_title': 'Publicera version ${published ? 2 : 1}',
    if (draft) 'publish_body': 'Serverns publiceringsfakta.',
    if (deleteConfirm != null) 'delete_confirm': deleteConfirm,
    if (newVersionConfirm != null) 'new_version_confirm': newVersionConfirm,
    if (operatorApprovalText != null) 'operator_approval': operatorApprovalText,
  },
  'publication_refusal_details': refusals,
  'assessment': _assessment(id: id, scope: scope),
  'draft_version': draft
      ? _version(assessmentId: id, version: published ? 2 : 1)
      : null,
  'published_version': published
      ? _version(assessmentId: id, version: 1, published: true)
      : null,
  'bank_size': 12,
  'draw_size': scope == 'family' ? 20 : 5,
  'publication_refusals': <String>[
    for (final r in refusals) r['code']! as String,
  ],
  if (newFields) ...{
    'can_delete': canDelete,
    'draw_locked': drawLocked ?? {'locked': false, 'reason': null},
    'can_new_version': canNewVersion,
    if (scope == 'family') 'operator_approval': operatorApproval,
  },
};

Map<String, Object?> _refusal(String code, String message) => <String, Object?>{
  'code': code,
  'facts': <String, Object?>{},
  'message': message,
};

Map<String, Object?> _question({
  String id = 'q-1',
  bool approved = false,
  String prompt = 'Vad betyder Solen?',
}) => <String, Object?>{
  'presentation': <String, String>{
    'source': 'Källa: Serverns Solen, 2',
    'status': 'Frågan är sparad och behöver godkännas igen.',
  },
  'id': id,
  'version_id': 'v-a-1-1',
  'position': 1,
  'kind': 'single',
  'prompt': prompt,
  'options': <String>['Glädje', 'Sorg', 'Vila', 'Resa'],
  'explanation': 'Solen står för glädje.',
  'source_block_ref': <String, Object?>{'lesson_id': 'l-1', 'block': 2},
  'authored_by_authority': 'teacher',
  'source': <String, Object?>{'authored_by': 't-1'},
  'approved_by': approved ? 't-1' : null,
  'approved_at': approved ? '2026-09-23T10:00:00+00:00' : null,
  'created_at': '2026-09-22T10:30:00+00:00',
  'correct': <int>[0],
};

Map<String, Object?> _definition({
  bool approved = false,
  bool qa = false,
  bool? signatureLocked,
}) => <String, Object?>{
  'presentation': <String, String>{'title': 'Diplomerad Änglahealer'},
  'course_family_id': 'f-1',
  'title': 'Änglahealer',
  'title_status': approved ? 'approved' : 'proposed',
  'title_approved_by': approved ? 'o-1' : null,
  'title_approved_at': approved ? '2026-09-23T10:00:00+00:00' : null,
  'examiner_user_id': 't-1',
  'examiner_signature_name': 'Demo Lindqvist',
  'family_assessment_id': 'd-1',
  'quality_assurance_confirmed_by': qa ? 't-1' : null,
  'quality_assurance_confirmed_at': qa ? '2026-09-23T10:00:00+00:00' : null,
  'active': false,
  'created_at': '2026-09-23T10:00:00+00:00',
  'updated_at': '2026-09-23T10:00:00+00:00',
  if (signatureLocked != null) 'signature_locked': signatureLocked,
};

Map<String, Object?> _family({
  bool intro = false,
  bool step = true,
  bool last = false,
  bool eligible = true,
  bool diploma = true,
  Map<String, String>? presentation,
}) => <String, Object?>{
  'is_intro_course': intro,
  'is_step': step,
  'is_last_course': last,
  'diploma_eligible': eligible,
  'premium_step': step ? {'index': last ? 2 : 1, 'total': 2} : null,
  'last_course': {'id': 'c-2', 'title': 'Steg 2'},
  'diploma_assessment': diploma ? {'id': 'd-1', 'title': 'Diplomprov'} : null,
  'presentation':
      presentation ??
      (intro
          ? const <String, String>{}
          : last
          ? const <String, String>{'create_confirm': _createConfirm}
          : diploma
          ? const <String, String>{
              'home_hint': _homeHint,
              'create_confirm': _createConfirm,
            }
          : const <String, String>{
              'home_hint': _homeHint,
              'diploma_first': _diplomaFirst,
            }),
};

Map<String, Object?> _run({
  String id = 'r-1',
  String status = 'running',
  String statusText = _running,
  String? progress,
  String? skipped,
  int unapproved = 0,
  String? releaseReason,
  List<Object?> noTextLessons = const <Object?>[],
  String? noText,
  String courseTitle = 'Steg 1',
}) => <String, Object?>{
  'id': id,
  'course_id': 'c-1',
  'requested_by': 't-1',
  'model': 'gpt-6-astra',
  'register_row': 6,
  'status': status,
  'input_lesson_count': 1,
  'output_question_count': unapproved,
  'requested_at': '2026-09-23T10:00:00Z',
  'started_at': status == 'requested' ? null : '2026-09-23T10:00:01Z',
  'completed_at': status == 'completed' || status == 'failed'
      ? '2026-09-23T10:01:00Z'
      : null,
  'no_text_lessons': noTextLessons,
  'text_lesson_count': 2,
  'course_title': courseTitle,
  'unapproved_draft_count': unapproved,
  'progress': {
    'lessons_done': 1,
    'lessons_total': 2,
    'lessons_skipped': skipped == null ? 0 : 1,
    'drafts_so_far': unapproved,
  },
  'written': <Object?>[
    {'assessment_id': 'a-1', 'count': unapproved},
  ],
  'release_reason': releaseReason,
  'presentation': <String, String>{
    'status': statusText,
    if (progress != null) 'progress': progress,
    if (skipped != null) 'skipped': skipped,
    if (noText != null) 'no_text': noText,
  },
};

Map<String, Object?> _generation({
  bool canGenerate = true,
  Map<String, Object?>? activeRun,
  Map<String, Object?>? latestRun,
  String? blocked,
  Map<String, Object?>? familyShare,
}) => <String, Object?>{
  'can_generate': canGenerate,
  'needed': {'lessons': 0, 'subtest': 16, 'family_share': 30, 'total': 46},
  'targets': <Object?>[],
  'family_share': familyShare,
  'active_run': activeRun,
  'latest_run': latestRun,
  'presentation': <String, String>{
    'cta': 'Skapa frågeförslag från kursmaterialet',
    if (blocked != null) 'blocked': blocked,
  },
};

List<Object?> _drawOptions() => <Object?>[
  for (var draw = 20; draw <= 25; draw++)
    <String, Object?>{
      'draw': draw,
      'bank': 3 * draw,
      'default': draw == 20,
      'presentation': <String, String>{
        'label': '$draw frågor',
        'create_confirm': draw == 22
            ? _drawCreateConfirm22
            : 'Diplomprovet skapas för hela utbildningen: $draw frågor per '
                  'försök ur en bank på minst ${3 * draw}. Antalet låses när '
                  'Aveli har godkänt versionen.',
      },
    },
];

Map<String, Object?> _read({
  Map<String, Object?>? family,
  List<Map<String, Object?>> assessments = const [],
  Map<String, Object?>? familyAssessment,
  Map<String, Object?>? familyShare,
  List<Object?>? drawOptions,
  Map<String, Object?>? generation,
  Map<String, Object?>? definition,
  String courseId = 'c-1',
  Map<String, String>? texts,
}) => <String, Object?>{
  'course_id': courseId,
  'course_family_id': 'f-1',
  'assessments': assessments,
  'family': family ?? _family(),
  'family_assessment': familyAssessment,
  'family_share': familyShare,
  'diploma_draw_options': drawOptions,
  'generation': generation ?? _generation(),
  'credential_definition': definition,
  'lesson_options': <Object?>[
    {
      'lesson_id': 'l-1',
      'lesson_title': 'Solen',
      'position': 1,
      'presentation': {'label': 'Lektion 1: Serverns Solen'},
    },
    {
      'lesson_id': 'l-2',
      'lesson_title': 'Månen',
      'position': 2,
      'presentation': {'label': 'Lektion 2: Serverns Månen'},
    },
  ],
  'presentation': <String, String>{
    'bank_status': 'Serverns bankstatus utan lokal räkning',
  },
  'text_bundles': _bundles(texts),
};

Map<String, Object?> _share() => <String, Object?>{
  'quota': 30,
  'drafted': 0,
  'approved': 0,
  'presentation': <String, String>{'share': _shareSentence},
};

Map<String, Object?> _generationShare() => <String, Object?>{
  'quota': 30,
  'drafted': 0,
  'approved': 0,
  'need': 30,
};

Map<String, Object?> _lastCourseRead({required bool published}) => _read(
  family: _family(last: true),
  assessments: [_row()],
  familyAssessment: _row(
    id: 'd-1',
    scope: 'family',
    draft: !published,
    published: published,
    canNewVersion: published,
    newVersionConfirm: published ? _newVersionConfirm : null,
    drawLocked: published ? {'locked': true, 'reason': 'published'} : null,
    operatorApproval: published ? null : {'state': 'approved', 'reason': null},
    operatorApprovalText: published ? null : _operatorApproved,
  ),
  familyShare: _share(),
  drawOptions: _drawOptions(),
);

Map<String, Object?> _oldRead({
  List<Map<String, Object?>> assessments = const [],
  Map<String, Object?>? familyAssessment,
  Map<String, Object?>? definition,
}) => <String, Object?>{
  'course_id': 'c-1',
  'course_family_id': 'f-1',
  'assessments': assessments,
  'family_assessment': familyAssessment,
  'credential_definition': definition,
  'lesson_options': <Object?>[
    {
      'lesson_id': 'l-1',
      'lesson_title': 'Solen',
      'position': 1,
      'presentation': {'label': 'Lektion 1: Serverns Solen'},
    },
  ],
  'presentation': <String, String>{
    'bank_status': 'Serverns bankstatus utan lokal räkning',
  },
  'text_bundles': _bundles(_oldTexts),
};

Map<String, Object?> _stepReceipt({
  String status = 'requested',
  Map<String, Object?>? run,
  String runId = 'r-1',
  bool reused = false,
  String? reusedText,
}) {
  final runRead = run ?? _run(status: status, statusText: _running);
  final runPresentation = runRead['presentation'] as Map;
  return <String, Object?>{
    'assessment': _assessment(),
    'created': true,
    'run_id': runId,
    'status': status,
    'reused': reused,
    'run': runRead,
    'presentation': <String, String>{
      'status': runPresentation['status'] as String,
      if (reusedText != null) 'reused': reusedText,
    },
  };
}

class _Fake implements StudioAssessmentsRepository {
  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();

  _Fake(this.read);

  Map<String, Object?> read;
  int overviewReads = 0;

  @override
  Future<StudioDiplomaOverview> fetchDiplomaOverview(String familyId) async {
    overviewReads++;
    return StudioDiplomaOverview(familyId: familyId, title: 'Test', emptyText: '', entries: const []);
  }
  Map<String, Map<String, Object?>> readsByCourse = {};
  List<Map<String, Object?>> runReads = <Map<String, Object?>>[];
  Map<String, Object?>? stepReceipt;
  void Function()? afterStep;
  void Function()? afterDelete;
  void Function()? afterPublish;

  Completer<void>? pendingCourseRead;
  Completer<void>? pendingBankRead;
  Completer<void>? pendingRunRead;
  Completer<void>? pendingGenerationReceipt;
  int bankVersion = 1;
  Object? stepError;
  Object? deleteError;
  Object? versionError;
  Object? filteredBankError;
  Object? wholeBankError;
  Object? projectionError;
  Map<String, Object?>? bankReview;
  Object? loadError;
  Object? publishError;
  Object? putError;
  Object? definitionError;
  List<Map<String, Object?>> questionRows = [_question()];
  List<Object?>? sourceLessonOptions;
  List<Map<String, Object?>> filteredRows = [
    _question(id: 'q-d-1', prompt: 'Diplomfråga från steget'),
  ];
  Map<String, Object?>? definition;
  final calls = <String>[];
  final bankReads = <String>[];
  final definitions = <StudioCredentialDefinitionPutRequest>[];
  final placements = <StudioAssessmentPutRequest>[];
  int courseReads = 0;
  int runFetches = 0;

  List<StudioDraftQuestionInput>? added;
  StudioQuestionEditRequest? edited;
  Completer<void>? pendingWrite;
  Object? writeError;
  Object? questionActionError;
  bool commitOnError = false;
  VoidCallback? afterQuestionWrite;
  String? editReceiptId, editReceiptVersion;
  bool omitEditorRevision = false;
  final editRevisions = <String?>[];
  int writeCount = 0;

  @override
  Future<StudioCourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    courseReads += 1;
    if (pendingCourseRead case final pending?) await pending.future;
    if (loadError case final Object error) throw error;
    final source = readsByCourse[courseId] ?? read;
    return StudioCourseAssessmentsPayload.fromResponse(<String, Object?>{
      ...source,
      if (definition != null) 'credential_definition': definition,
    });
  }

  @override
  Future<StudioAssessmentStepReceipt> requestAssessmentStep(
    String courseId, {
    String? assessmentId,
  }) async {
    calls.add('step:$courseId');
    if (stepError case final Object error) throw error;
    afterStep?.call();
    return StudioAssessmentStepReceipt.fromResponse(
      stepReceipt ?? _stepReceipt(),
    );
  }

  @override
  Future<void> deleteAssessment(String assessmentId) async {
    calls.add('delete:$assessmentId');
    if (deleteError case final Object error) throw error;
    afterDelete?.call();
  }

  @override
  Future<StudioDraftBankPayload> createAssessmentVersion(
    String assessmentId,
  ) async {
    calls.add('version:$assessmentId');
    if (versionError case final Object error) throw error;
    return StudioDraftBankPayload.fromResponse(<String, Object?>{
      'assessment_id': assessmentId,
      'version': <String, Object?>{'id': 'v-a-1-2', 'version': 2},
      'questions': questionRows,
      'lesson_options': <Object?>[],
      'publication_refusals': <String>[],
      'publication_refusal_details': <Object?>[],
      'presentation': <String, String>{
        'review_header': 'Frågeförslag · 1 st · väntar på din granskning',
        'status': _versionCreated,
      },
      'text_bundles': _bundles(),
    });
  }

  @override
  Future<StudioDraftBankPayload> fetchDraftQuestions(
    String assessmentId, {
    String? courseId,
  }) async {
    bankReads.add('bank:$assessmentId:${courseId ?? '-'}');
    await pendingBankRead?.future;
    if (projectionError case final Object error) throw error;
    if (courseId != null) {
      if (filteredBankError case final Object error) throw error;
    } else {
      if (wholeBankError case final Object error) throw error;
    }
    return StudioDraftBankPayload.fromResponse(<String, Object?>{
      'assessment_id': assessmentId,
      'version': <String, Object?>{
        'id': 'v-$assessmentId-$bankVersion',
        'version': bankVersion,
      },
      'questions': courseId == null ? questionRows : filteredRows,
      if (bankReview != null && assessmentId == 'd-1') 'review': bankReview,
      'lesson_options':
          sourceLessonOptions ??
          <Object?>[
            {
              'lesson_id': 'l-1',
              'lesson_title': 'Solen',
              'position': 1,
              'presentation': {'label': 'Lektion 1: Serverns Solen'},
            },
          ],
      'publication_refusals': <String>[],
      'publication_refusal_details': <Object?>[],
      'presentation': <String, String>{
        'review_header': courseId == null
            ? 'Serverns granskningsrubrik'
            : 'Serverns filtrerade granskningsrubrik',
        'status': 'Frågan är sparad och behöver godkännas igen.',
      },
      'text_bundles': _bundles(),
    });
  }

  @override
  Future<StudioDraftQuestion> regenerateDraftQuestion(
    String assessmentId,
    String questionId,
  ) async {
    calls.add('regenerate:$questionId');
    if (questionActionError case final error?) throw error;
    return StudioDraftQuestion.fromResponse(_question(id: questionId));
  }

  @override
  Future<void> rejectDraftQuestion(
    String assessmentId,
    String questionId,
  ) async {
    calls.add('reject:$questionId');
  }

  @override
  Future<StudioDraftQuestion> approveDraftQuestion(
    String assessmentId,
    String questionId,
  ) async {
    calls.add('approve:$questionId');
    if (questionActionError case final error?) throw error;
    return StudioDraftQuestion.fromResponse(
      _question(id: questionId, approved: true),
    );
  }

  @override
  Future<StudioCredentialDefinitionPayload> putCredentialDefinition(
    String courseFamilyId,
    StudioCredentialDefinitionPutRequest request,
  ) async {
    definitions.add(request);
    if (definitionError case final Object error) throw error;
    definition = <String, Object?>{
      ..._definition(qa: request.qualityAssuranceConfirmed),
      'title': request.title,
      'examiner_signature_name': 'Demo Lindqvist',
    };
    return StudioCredentialDefinitionPayload.fromResponse(<String, Object?>{
      'definition': definition,
      'presentation': <String, String>{
        'status': 'Titelförslaget är sparat och väntar på Avelis godkännande.',
      },
      'text_bundles': _bundles(),
    });
  }

  @override
  Future<StudioCredentialResults> fetchCredentialResults(
    String courseFamilyId,
  ) async => StudioCredentialResults.fromResponse(<String, Object?>{
    'course_family_id': courseFamilyId,
    'passed_subtests': 7,
    'issued_credentials': 2,
    'holder_names': <String>['Anna', 'Bo'],
    'text_bundles': _bundles(),
  });

  @override
  Future<StudioAssessmentVersion> publishAssessment(
    String assessmentId, {
    AssessmentReviewState? review,
    String? commandId,
  }) async {
    calls.add('publish:$assessmentId');
    if (publishError case final Object error) throw error;
    afterPublish?.call();
    return StudioAssessmentVersion.fromResponse({
      ..._version(assessmentId: assessmentId),
      'presentation': {'status': 'Publicerad'},
    });
  }

  @override
  Future<StudioAssessmentPutResult> putAssessment(
    String assessmentId,
    StudioAssessmentPutRequest request,
  ) async {
    placements.add(request);
    calls.add('put:${request.scope.wire}:${request.servedQuestionCount}');
    if (putError case final Object error) throw error;
    return StudioAssessmentPutResult.fromResponse(<String, Object?>{
      'assessment': _assessment(id: assessmentId, scope: request.scope.wire),
      'created': true,
      'presentation': <String, String>{'status': 'Provplaceringen är sparad.'},
    });
  }

  @override
  Future<StudioDraftQuestionEditorState> fetchQuestionEditorState(
    String assessmentId,
  ) async {
    bankReads.add('editor:$assessmentId');
    await pendingBankRead?.future;
    if (wholeBankError case final Object error) throw error;
    return StudioDraftQuestionEditorState.fromResponse({
      'assessment_id': assessmentId,
      'version': {'id': 'v-$assessmentId-$bankVersion', 'version': bankVersion},
      'questions': [
        for (final question in questionRows)
          {
            ...question,
            'version_id': 'v-$assessmentId-$bankVersion',
            if (!omitEditorRevision)
              'editor_revision': question['editor_revision'] ?? '0' * 64,
          },
      ],
      'editable': bankReview?['editable'] != false,
    });
  }

  String? savedExpectedVersion;

  @override
  Future<StudioDraftQuestionsSaveReceipt> saveDraftQuestions(
    String assessmentId,
    List<StudioDraftQuestionInput> questions, {
    required String expectedVersionId,
  }) async {
    savedExpectedVersion = expectedVersionId;
    added = questions;
    calls.add('manual:$assessmentId');
    writeCount++;
    await pendingWrite?.future;
    if (writeError == null || commitOnError) {
      for (final question in questions) {
        if (!questionRows.any((q) => q['id'] == question.creationId)) {
          questionRows.add({
            ..._question(),
            ...question.toJson(),
            'id': question.creationId,
            'version_id': 'v-$assessmentId-$bankVersion',
            if (!omitEditorRevision)
              'editor_revision': writeCount.toString().padLeft(64, '0'),
          });
        }
      }
    }
    afterQuestionWrite?.call();
    if (writeError case final error?) throw error;
    return StudioDraftQuestionsSaveReceipt.fromResponse({
      'assessment_id': assessmentId,
      'version': {'id': 'v-$assessmentId-$bankVersion', 'version': bankVersion},
      'questions': questionRows
          .where((q) => questions.any((input) => input.creationId == q['id']))
          .toList(),
      'presentation': {
        'status': 'Frågan är sparad och behöver godkännas igen.',
      },
    });
  }

  @override
  Future<StudioDraftBankPayload> putDraftQuestions(
    String assessmentId,
    List<StudioDraftQuestionInput> questions,
  ) async {
    added = questions;
    calls.add('manual:$assessmentId');
    writeCount++;
    await pendingWrite?.future;
    if (writeError == null || commitOnError) {
      for (final question in questions) {
        questionRows.add({
          ..._question(),
          ...question.toJson(),
          'id': 'new-${question.position}',
        });
      }
    }
    afterQuestionWrite?.call();
    if (writeError case final error?) throw error;
    return fetchDraftQuestions(assessmentId);
  }

  @override
  Future<StudioDraftQuestion> editDraftQuestion(
    String assessmentId,
    String questionId,
    StudioQuestionEditRequest edit, {
    String? expectedVersionId,
  }) async {
    edited = edit;
    editRevisions.add(edit.expectedRevision);
    writeCount++;
    await pendingWrite?.future;
    if (writeError == null || commitOnError) {
      final index = questionRows.indexWhere((row) => row['id'] == questionId);
      questionRows[index] = {
        ...questionRows[index],
        ...edit.toJson(),
        'version_id': 'v-$assessmentId-$bankVersion',
        if (!omitEditorRevision)
          'editor_revision': writeCount.toString().padLeft(64, '0'),
        'approved_at': null,
        'approved_by': null,
      };
      final filteredIndex = filteredRows.indexWhere(
        (row) => row['id'] == questionId,
      );
      if (filteredIndex != -1) {
        filteredRows[filteredIndex] = questionRows[index];
      }
    }
    afterQuestionWrite?.call();
    if (writeError case final error?) throw error;
    return StudioDraftQuestion.fromResponse({
      ...questionRows.firstWhere((row) => row['id'] == questionId),
      if (editReceiptId != null) 'id': editReceiptId,
      if (editReceiptVersion != null) 'version_id': editReceiptVersion,
    });
  }

  @override
  Future<StudioGenerationRunReceipt> requestGenerationRun(
    String courseId,
  ) async {
    calls.add('run:$courseId');
    await pendingGenerationReceipt?.future;
    return StudioGenerationRunReceipt.fromResponse({
      'run_id': 'r-1',
      'status': 'requested',
      'presentation': {'status': _running},
    });
  }

  @override
  Future<StudioGenerationRun> fetchGenerationRun(String runId) async {
    runFetches += 1;
    final index = runFetches - 1 < runReads.length
        ? runFetches - 1
        : runReads.length - 1;
    final source = runReads.isEmpty
        ? _run(
            id: runId,
            status: 'failed',
            statusText: 'Frågeförslagen kunde inte skapas. Försök igen.',
          )
        : runReads[index];
    await pendingRunRead?.future;
    return StudioGenerationRun.fromResponse({...source, 'id': runId});
  }
}

Widget _app(
  _Fake repository, {
  String courseId = 'c-1',
  String? courseTitle,
  StudioAssessmentArea area = StudioAssessmentArea.combined,
  bool contrastHost = false,
  Map<String, String>? texts,
  Object? catalogError,
  AuthSessionScope session = const AuthSessionScope.authenticated(
    userId: 'teacher-test',
    generation: 1,
  ),
}) => ProviderScope(
  overrides: [
    assessmentPresentationTextsProvider.overrideWith((ref) async {
      if (catalogError != null) throw catalogError;
      return SurfaceTextBundle.parse(
        _bundles(texts),
        bundleIds: const {'assessment.studio.v1'},
      );
    }),
    authSessionScopeProvider.overrideWithValue(session),
    studioAssessmentsRepositoryProvider.overrideWithValue(repository),
  ],
  child: MaterialApp(
    theme: contrastHost
        ? buildLightTheme().copyWith(splashFactory: NoSplash.splashFactory)
        : ThemeData(splashFactory: NoSplash.splashFactory),
    home: Scaffold(
      backgroundColor: contrastHost ? Colors.black : null,
      body: SingleChildScrollView(
        child: StudioAssessmentWindow(
          area: area,
          courseId: courseId,
          courseTitle: courseTitle,
        ),
      ),
    ),
  ),
);

Future<void> _tap(WidgetTester tester, String key) async {
  final finder = find.byKey(ValueKey<String>(key));
  await tester.ensureVisible(finder);
  await tester.pump();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> _fillManualQuestion(WidgetTester tester) async {
  await tester.enterText(
    find.byKey(const ValueKey('assessment-edit-prompt')),
    'Min manuella fråga',
  );
  for (var i = 0; i < 4; i++) {
    await tester.enterText(
      find.byKey(ValueKey('assessment-edit-option-$i')),
      'Alternativ $i',
    );
  }
  await _tap(tester, 'assessment-edit-correct-0');
}

void _expectNoSourceControls() {
  for (final key in [
    'assessment-edit-use-source',
    'assessment-edit-source-lesson',
    'assessment-edit-source-block',
  ]) {
    expect(find.byKey(ValueKey(key)), findsNothing);
  }
  expect(
    find.descendant(
      of: find.byType(AlertDialog),
      matching: find.byType(DropdownButtonFormField<String>),
    ),
    findsNothing,
  );
}

Map<String, Object?> _sourceLesson({
  String id = 'l-1',
  bool empty = false,
  String? label,
}) => {
  'lesson_id': id,
  'lesson_title': 'Solen',
  'position': 1,
  'presentation': {
    'label': id == 'l-1' ? 'Lektion 1: Serverns Solen' : 'En annan lektion',
  },
  'source_blocks': [
    if (!empty)
      {
        'block': 7,
        'block_id': 'source-$id',
        'presentation': {'label': label ?? 'Avsnittet om solen i $id'},
      },
  ],
};

_Fake _filteredManualBank() {
  final first = _question(id: 'q-first');
  final last = _question(id: 'q-last', prompt: 'Fråga från ett senare steg')
    ..['position'] = 60
    ..['source_block_ref'] = {'lesson_id': 'l-other', 'block': 0};
  return _Fake(
      _read(
        familyShare: _share(),
        generation: _generation(familyShare: _generationShare()),
      ),
    )
    ..questionRows = [first, last]
    ..filteredRows = [first];
}

Future<void> _frames(WidgetTester tester, {int count = 4}) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 250));
  }
}

void _tall(WidgetTester tester) {
  tester.view.physicalSize = const Size(1000, 4000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Finder _dialogAccept(String keyPrefix) =>
    find.byKey(ValueKey<String>('$keyPrefix-confirm-accept'));

Finder _dialogCancel(String keyPrefix) =>
    find.byKey(ValueKey<String>('$keyPrefix-confirm-cancel'));

class _EditorHost extends StatefulWidget {
  const _EditorHost();

  @override
  State<_EditorHost> createState() => _EditorHostState();
}

class _EditorHostState extends State<_EditorHost> {
  int _edits = 0;

  @override
  Widget build(BuildContext context) => Scaffold(
    key: const ValueKey<String>('editor-host'),
    body: Column(
      children: [
        Text('edits $_edits', key: const ValueKey<String>('editor-edits')),
        TextButton(
          key: const ValueKey<String>('editor-edit'),
          onPressed: () => setState(() => _edits += 1),
          child: const Text('edit'),
        ),
        const StudioAssessmentEditorRow(
          courseId: 'c-1',
          familyTeacherId: 't-1',
          currentUserId: 't-1',
          courseTitle: 'Steg 1',
        ),
        TextButton(
          key: const ValueKey<String>('editor-open-c-2'),
          onPressed: () =>
              context.push(RoutePath.teacherEditorAssessmentsWithCourse('c-2')),
          child: const Text('open c-2'),
        ),
      ],
    ),
  );
}

GoRouter _router() => GoRouter(
  initialLocation: '/editor',
  routes: [
    GoRoute(path: '/editor', builder: (context, state) => const _EditorHost()),
    GoRoute(
      path: RoutePath.studioDiplomering,
      builder: (context, state) => StudioAssessmentWindowPage(courseId: state.uri.queryParameters['kurs']!),
    ),
    GoRoute(
      path: RoutePath.teacherEditorAssessments,
      builder: (context, state) => StudioAssessmentWindowPage(
        courseId: state.pathParameters['courseId']!,
      ),
    ),
  ],
);

Widget _routed(_Fake repository, GoRouter router) {
  final pendingLogo = Completer<BrandLogoRenderInput>();
  return ProviderScope(
    overrides: [
      brandLogoRenderInputProvider.overrideWith((_) => pendingLogo.future),
      assessmentPresentationTextsProvider.overrideWith(
        (ref) async => SurfaceTextBundle.parse(
          _bundles(),
          bundleIds: const {'assessment.studio.v1'},
        ),
      ),
      authSessionScopeProvider.overrideWithValue(
        const AuthSessionScope.authenticated(
          userId: 'teacher-test',
          generation: 1,
        ),
      ),
      studioAssessmentsRepositoryProvider.overrideWithValue(repository),
    ],
    child: MaterialApp.router(
      theme: ThemeData(splashFactory: NoSplash.splashFactory),
      routerConfig: router,
    ),
  );
}

Finder _headerBackButton() => find.descendant(
  of: find.byType(BrandHeader).last,
  matching: find.byWidgetPredicate(
    (widget) =>
        widget is IconButton &&
        widget.icon is Icon &&
        (widget.icon as Icon).icon == Icons.arrow_back_rounded,
  ),
);

typedef _RefusalCase = ({
  String code,
  String message,
  _Fake Function(StudioAssessmentRefusal refusal) subject,
  Future<void> Function(WidgetTester tester) act,
});

Future<void> _actStep(WidgetTester tester) async {
  await _tap(tester, 'assessment-step-create');
  await tester.tap(_dialogAccept('assessment-step'));
  await tester.pumpAndSettle();
}

Future<void> _actDelete(WidgetTester tester) async {
  await _tap(tester, 'assessment-delete-a-1');
  await tester.tap(_dialogAccept('assessment-delete-a-1'));
  await tester.pumpAndSettle();
}

Future<void> _actNewVersion(WidgetTester tester) async {
  await _tap(tester, 'assessment-new-version-a-1');
  await tester.tap(_dialogAccept('assessment-new-version-a-1'));
  await tester.pumpAndSettle();
}

Future<void> _actCreateDiploma(WidgetTester tester) async {
  await _tap(tester, 'assessment-new-family-placement-create');
  await tester.tap(_dialogAccept('assessment-diploma-create'));
  await tester.pumpAndSettle();
}

Future<void> _actChangeDiplomaDraw(WidgetTester tester) async {
  await _tap(tester, 'assessment-draw-d-1');
  await tester.tap(find.text('22 frågor').last);
  await tester.pumpAndSettle();
}

Future<void> _actPublishDiploma(WidgetTester tester) =>
    _tap(tester, 'assessment-publish-cta-d-1');

Future<void> _actSaveSignature(WidgetTester tester) async {

  await tester.enterText(
    find.byKey(const ValueKey<String>('credential-title-field')),
    'Änglahealer',
  );
  await tester.pump();
  await _tap(tester, 'credential-title-submit');
}

_Fake _stepSubject(StudioAssessmentRefusal refusal) =>
    _Fake(_read())..stepError = refusal;

_Fake _deleteSubject(StudioAssessmentRefusal refusal) => _Fake(
  _read(assessments: [_row(canDelete: true, deleteConfirm: _deleteConfirm)]),
)..deleteError = refusal;

_Fake _versionSubject(StudioAssessmentRefusal refusal) => _Fake(
  _read(
    assessments: [
      _row(
        draft: false,
        published: true,
        canNewVersion: true,
        newVersionConfirm: _newVersionConfirm,
        drawLocked: {'locked': true, 'reason': 'published'},
      ),
    ],
  ),
)..versionError = refusal;

_Fake _lastCourseSubject() => _Fake(
  _read(
    family: _family(last: true),
    familyAssessment: _row(id: 'd-1', scope: 'family'),
    drawOptions: _drawOptions(),
  ),
);

void _allowFamilyPublish(_Fake repository) {
  (repository.read['family_assessment'] as Map)['review'] = {
    'submission_id': 'submission',
    'state': 'approved',
    'review_revision': 'a' * 64,
    'editable': false,
    'actions': ['publish'],
    'presentation': <String, Object?>{},
  };
}

final List<_RefusalCase> _refusalCases = <_RefusalCase>[
  (
    code: 'family_not_diploma_eligible',
    message: _ineligible,
    subject: (refusal) =>
        _Fake(_read(family: _family(last: true), drawOptions: _drawOptions()))
          ..putError = refusal,
    act: _actCreateDiploma,
  ),
  (
    code: 'course_not_diploma_step',
    message: 'Delprov kan bara skapas i en publik premiumkurs.',
    subject: _stepSubject,
    act: _actStep,
  ),
  (
    code: 'placement_invalid',
    message: 'Lektionen hör inte till kursen.',
    subject: _stepSubject,
    act: _actStep,
  ),
  (
    code: 'draw_locked',
    message: 'Antalet frågor är låst sedan Aveli godkände versionen.',
    subject: (refusal) => _lastCourseSubject()..putError = refusal,
    act: _actChangeDiplomaDraw,
  ),
  (
    code: 'assessment_published',
    message: 'Ett prov med en publicerad version kan inte tas bort.',
    subject: _deleteSubject,
    act: _actDelete,
  ),
  (
    code: 'assessment_has_attempts',
    message: 'Provet har försök och kan inte tas bort.',
    subject: _deleteSubject,
    act: _actDelete,
  ),
  (
    code: 'family_assessment_missing',
    message: 'Skapa diplomprovet i utbildningens sista kurs först.',
    subject: _stepSubject,
    act: _actStep,
  ),
  (
    code: 'nothing_to_fill',
    message: _blockedFilled,
    subject: _stepSubject,
    act: _actStep,
  ),
  (
    code: 'generation_in_progress',
    message: _blockedRunning,
    subject: _deleteSubject,
    act: _actDelete,
  ),
  (
    code: 'subtest_missing',
    message: _subtestMissing,
    subject: (refusal) {
      final repository = _lastCourseSubject()..publishError = refusal;
      _allowFamilyPublish(repository);
      return repository;
    },
    act: _actPublishDiploma,
  ),
  (
    code: 'no_published_version',
    message: 'Det finns ingen publicerad version att utgå från.',
    subject: _versionSubject,
    act: _actNewVersion,
  ),
  (
    code: 'draft_exists',
    message:
        'Det finns redan ett utkast. Publicera eller ta bort det innan en ny '
        'version skapas.',
    subject: _versionSubject,
    act: _actNewVersion,
  ),
  (
    code: 'signature_locked',
    message: 'Signaturen kan inte ändras efter att ett diplom har utfärdats.',
    subject: (refusal) => _lastCourseSubject()..definitionError = refusal,
    act: _actSaveSignature,
  ),
];

void main() {
  testWidgets('family preparation is reachable before the long question bank', (
    tester,
  ) async {
    final repo = _Fake(
      _read(
        family: _family(last: true),
        familyAssessment: _row(id: 'd-1', scope: 'family'),
      ),
    )..questionRows = [_question()];
    await tester.pumpWidget(_app(repo, area: StudioAssessmentArea.family));
    await tester.pumpAndSettle();
    final preparation = find.byKey(const ValueKey('diploma-preparation'));
    final bank = find.byKey(const ValueKey('assessment-edit-q-1'));
    expect(preparation, findsOneWidget);
    expect(bank, findsOneWidget);
    expect(
      tester.getTopLeft(preparation).dy,
      lessThan(tester.getTopLeft(bank).dy),
    );
  });
  for (final area in [StudioAssessmentArea.step, StudioAssessmentArea.family]) {
    testWidgets('last course shows controls for the selected area: $area', (tester) async {
      final repo = _Fake(_read(family: _family(last: true), drawOptions: _drawOptions()));
      await tester.pumpWidget(_app(repo, area: area));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('assessment-diploma-draw')), area == StudioAssessmentArea.family ? findsOneWidget : findsNothing);
      expect(find.byKey(const ValueKey('assessment-step')), area == StudioAssessmentArea.step ? findsOneWidget : findsNothing);
    });
  }

  _dgrRecoveryTests();
  group('reformulation presentation', () {
    Map<String, Object?> diplomaRead() => _read(
      family: _family(last: true),
      familyAssessment: _row(id: 'd-1', scope: 'family'),
    );
    for (final checklist in [
      'Diplomfrågan är tydligt omformulerad jämfört med delprovens frågor. Samma kunskap får prövas.',
      'Det finns inga delprovsfrågor att jämföra med. Granska att diplomfrågan bygger på kursinnehållet.',
    ]) {
      testWidgets('server checklist keeps existing approval: $checklist', (
        tester,
      ) async {
        final question = _question();
        (question['presentation'] as Map)['checklist'] = checklist;
        final repository = _Fake(diplomaRead())..questionRows = [question];
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(find.text(checklist), findsOneWidget);
        expect(
          find.byKey(const ValueKey('assessment-rephrase-checklist-q-1')),
          findsOneWidget,
        );
        final approves = find.byKey(const ValueKey('assessment-approve-q-1'));
        expect(tester.widget<TextButton>(approves.last).onPressed, isNotNull);
        await tester.ensureVisible(approves.last);
        await tester.tap(approves.last);
        await tester.pumpAndSettle();
        expect(repository.calls, contains('approve:q-1'));
      });
    }

    testWidgets(
      'canonical duplicate marks only its question and preserves edit',
      (tester) async {
        final question = _question();
        final duplicate =
            _texts['assessment.studio.question.duplicate_subtest']!;
        (question['presentation'] as Map)['duplicate_subtest'] = duplicate;
        final repository = _Fake(diplomaRead())
          ..questionRows = [question, _question(id: 'q-valid')];
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('assessment-duplicate-subtest-q-1')),
          findsOneWidget,
        );
        expect(
          find.byKey(const ValueKey('assessment-duplicate-subtest-q-valid')),
          findsNothing,
        );
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-approve-q-1')),
              )
              .onPressed,
          isNull,
        );
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-edit-q-1')),
              )
              .onPressed,
          isNotNull,
        );
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-approve-q-valid')),
              )
              .onPressed,
          isNotNull,
        );
        expect(repository.calls, isEmpty);
      },
    );

    for (final action in ['approve', 'regenerate']) {
      testWidgets(
        '$action duplicate uses privileged target IDs until canonical reread',
        (tester) async {
          final repository = _Fake(diplomaRead())
            ..questionRows = [_question(), _question(id: 'q-other')]
            ..questionActionError = StudioAssessmentRefusal(
              code: 'diploma_duplicate_subtest',
              detail: const {
                'facts': {
                  'question_ids': ['q-1'],
                },
              },
              message: _texts['assessment.studio.question.duplicate_subtest']!,
            );
          await tester.pumpWidget(_app(repository));
          await tester.pumpAndSettle();
          await _tap(tester, 'assessment-$action-q-1');
          expect(
            find.byKey(const ValueKey('assessment-duplicate-subtest-q-1')),
            findsOneWidget,
          );
          expect(
            find.byKey(const ValueKey('assessment-duplicate-subtest-q-other')),
            findsNothing,
          );
          expect(repository.calls, ["$action:q-1"]);
          final refresh = find
              .widgetWithText(OutlinedButton, 'Hämta senaste läget')
              .first;
          await tester.ensureVisible(refresh);
          await tester.tap(refresh);
          await tester.pumpAndSettle();
          expect(
            find.byKey(const ValueKey('assessment-duplicate-subtest-q-1')),
            findsNothing,
          );
          expect(
            tester
                .widget<TextButton>(
                  find.byKey(const ValueKey('assessment-approve-q-1')),
                )
                .onPressed,
            isNotNull,
          );
          expect(
            find.byKey(const ValueKey('assessment-approved-q-1')),
            findsNothing,
          );
        },
      );
    }

    for (final hasRejected in [false, true]) {
      testWidgets(
        'generation renders backend rejection line present=$hasRejected',
        (tester) async {
          const message =
              '7 frågeförslag kunde inte användas eftersom de hade samma formulering som delprovsfrågor. Kvarvarande behov visas i frågebanken.';
          final run = _run(
            status: 'completed',
            statusText: _completedNone,
            unapproved: 0,
          )..['rephrase_rejected_count'] = hasRejected ? 7 : 0;
          if (hasRejected) {
            (run['presentation'] as Map)['rephrase_rejected'] = message;
          }
          await tester.pumpWidget(
            _app(_Fake(_read(generation: _generation(latestRun: run)))),
          );
          await tester.pumpAndSettle();
          expect(
            find.byKey(const ValueKey('assessment-run-rephrase-rejected')),
            hasRejected ? findsOneWidget : findsNothing,
          );
          expect(
            find.text(message),
            hasRejected ? findsOneWidget : findsNothing,
          );
          expect(find.text(_completedNone), findsOneWidget);
          expect(tester.takeException(), isNull);
        },
      );
    }
  });
  group('Studio lifecycle and authoring', () {
    testWidgets('a four second run GET finishes before another poll starts', (
      tester,
    ) async {
      final pending = Completer<void>();
      final repo =
          _Fake(
              _read(
                generation: _generation(activeRun: _run(status: 'running')),
              ),
            )
            ..pendingRunRead = pending
            ..runReads = [
              _run(status: 'completed', statusText: _completed, unapproved: 9),
            ];
      await tester.pumpWidget(_app(repo));
      await _frames(tester);
      expect(repo.runFetches, 1);
      await tester.pump(const Duration(seconds: 3));
      expect(repo.runFetches, 1);
      await tester.pump(const Duration(seconds: 1));
      repo.read = _read(
        generation: _generation(latestRun: repo.runReads.first),
      );
      pending.complete();
      await tester.pumpAndSettle();
      expect(repo.runFetches, 1);
      expect(find.text(_completed), findsOneWidget);
      await tester.pump(const Duration(seconds: 6));
      expect(repo.runFetches, 1);
    });

    for (final dispose in [false, true]) {
      testWidgets(
        'late run GET is ignored after ${dispose ? 'dispose' : 'course change'}',
        (tester) async {
          final pending = Completer<void>();
          final repo =
              _Fake(
                  _read(
                    generation: _generation(activeRun: _run(status: 'running')),
                  ),
                )
                ..pendingRunRead = pending
                ..runReads = [
                  _run(
                    status: 'completed',
                    statusText: _completed,
                    unapproved: 9,
                  ),
                ]
                ..readsByCourse['c-2'] = _read(courseId: 'c-2');
          await tester.pumpWidget(_app(repo));
          await _frames(tester);
          expect(repo.runFetches, 1);
          await tester.pumpWidget(
            dispose
                ? const MaterialApp(home: Text('Closed'))
                : _app(repo, courseId: 'c-2'),
          );
          await tester.pump();
          pending.complete();
          await tester.pumpAndSettle();
          await tester.pump(const Duration(seconds: 6));
          expect(repo.runFetches, 1);
          expect(find.text(_completed), findsNothing);
          expect(tester.takeException(), isNull);
        },
      );
    }

    testWidgets(
      'late generation command cannot start polling in another course',
      (tester) async {
        final pending = Completer<void>();
        final repo = _Fake(_read())
          ..pendingGenerationReceipt = pending
          ..readsByCourse['c-2'] = _read(courseId: 'c-2');
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await tester.ensureVisible(
          find.byKey(const ValueKey('assessment-generate')),
        );
        await tester.tap(find.byKey(const ValueKey('assessment-generate')));
        await tester.pump();
        expect(repo.calls, contains('run:c-1'));
        await tester.pumpWidget(_app(repo, courseId: 'c-2'));
        await tester.pumpAndSettle();
        pending.complete();
        await tester.pumpAndSettle();
        expect(repo.runFetches, 0);
        expect(find.text(_running), findsNothing);
        expect(
          tester
              .widget<FilledButton>(
                find.byKey(const ValueKey('assessment-generate')),
              )
              .onPressed,
          isNotNull,
        );
      },
    );

    for (final filtered in [false, true]) {
      testWidgets(
        '${filtered ? 'filtered' : 'whole'} no_draft retains its editor and refreshes parent once',
        (tester) async {
          final repo = filtered
              ? _filteredManualBank()
              : _Fake(_read(assessments: [_row()]));
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          final container = ProviderScope.containerOf(
            tester.element(find.byKey(const ValueKey('assessment-window'))),
          );
          await _tap(
            tester,
            filtered ? 'assessment-edit-q-first' : 'assessment-edit-q-1',
          );
          expect(find.byType(AlertDialog), findsOneWidget);
          await tester.enterText(
            find.byKey(const ValueKey('assessment-edit-prompt')),
            'Text survives no draft',
          );
          final before = repo.courseReads;
          const refusal = StudioAssessmentRefusal(
            code: 'no_draft',
            detail: {'code': 'no_draft'},
            message: 'Det finns inget utkast att granska.',
          );
          if (filtered) {
            repo.filteredBankError = refusal;
            repo.read = _read(familyShare: _share());
            container.invalidate(
              studioCourseDraftBankProvider((
                assessmentId: 'd-1',
                courseId: 'c-1',
              )),
            );
          } else {
            repo.wholeBankError = refusal;
            repo.read = _read(
              assessments: [_row(draft: false, published: true)],
            );
            container.invalidate(studioDraftBankProvider('a-1'));
          }
          await tester.pumpAndSettle();
          expect(find.byType(AlertDialog), findsOneWidget);
          expect(
            tester
                .widget<TextField>(
                  find.byKey(const ValueKey('assessment-edit-prompt')),
                )
                .controller!
                .text,
            'Text survives no draft',
          );
          expect(
            find.byKey(
              ValueKey(
                filtered ? 'assessment-edit-q-first' : 'assessment-edit-q-1',
              ),
            ),
            findsNothing,
          );
          expect(repo.courseReads, before + 1);
          await tester.pump(const Duration(seconds: 6));
          expect(repo.courseReads, before + 1);
          expect(repo.writeCount, 0);
          expect(tester.takeException(), isNull);
        },
      );
    }

    for (final transition in ['course', 'version', 'dispose']) {
      testWidgets(
        'late question save after $transition change never acknowledges the old editor',
        (tester) async {
          final pending = Completer<void>();
          final repo = _Fake(_read(assessments: [_row()]))
            ..pendingWrite = pending
            ..readsByCourse['c-2'] = _read(courseId: 'c-2');
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          final container = ProviderScope.containerOf(
            tester.element(find.byKey(const ValueKey('assessment-window'))),
          );
          await _tap(tester, 'assessment-edit-q-1');
          await tester.enterText(
            find.byKey(const ValueKey('assessment-edit-prompt')),
            'Delayed write',
          );
          await tester.ensureVisible(
            find.byKey(const ValueKey('assessment-edit-save')),
          );
          await tester.tap(find.byKey(const ValueKey('assessment-edit-save')));
          await tester.pump();
          expect(repo.writeCount, 1);
          if (transition == 'version') {
            repo.bankVersion = 2;
            repo.read = _read(assessments: [_row(published: true)]);
            container.invalidate(studioCourseAssessmentsProvider('c-1'));
            container.invalidate(studioDraftBankProvider('a-1'));
          } else {
            await tester.pumpWidget(
              transition == 'dispose'
                  ? const MaterialApp(home: Text('Closed'))
                  : _app(repo, courseId: 'c-2'),
            );
          }
          await tester.pumpAndSettle();
          expect(
            find.byType(AlertDialog),
            transition == 'dispose' ? findsNothing : findsOneWidget,
          );
          pending.complete();
          await tester.pumpAndSettle();
          expect(
            find.text('Frågan är sparad och behöver godkännas igen.'),
            findsNothing,
          );
          expect(repo.writeCount, 1);
          expect(tester.takeException(), isNull);
        },
      );
    }

    testWidgets(
      'a new placement version discards cached old bank and rereads once',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]));
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        final container = ProviderScope.containerOf(
          tester.element(find.byKey(const ValueKey('assessment-window'))),
        );
        await _tap(tester, 'assessment-edit-q-1');
        final readsBefore = repo.bankReads.length;
        repo.bankVersion = 2;
        repo.questionRows = [
          _question(id: 'q-new-version', prompt: 'Version 2 question'),
        ];
        repo.read = _read(assessments: [_row(published: true)]);
        container.invalidate(studioCourseAssessmentsProvider('c-1'));
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(find.byKey(const ValueKey('assessment-edit-q-1')), findsNothing);
        expect(
          find.byKey(const ValueKey('assessment-edit-q-new-version')),
          findsOneWidget,
        );
        expect(repo.bankReads.length, readsBefore + 1);
        expect(repo.writeCount, 0);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'a newly locked review retains its open editor without allowing a write',
      (tester) async {
        _tall(tester);
        final repo = _Fake(_lastCourseRead(published: false));
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        final container = ProviderScope.containerOf(
          tester.element(find.byKey(const ValueKey('assessment-window'))),
        );
        final edit = find.descendant(
          of: find.byKey(const ValueKey('assessment-review-d-1')),
          matching: find.byKey(const ValueKey('assessment-edit-q-1')),
        );
        await tester.ensureVisible(edit);
        await tester.tap(edit);
        await tester.pumpAndSettle();
        repo.bankReview = {
          'submission_id': 'submission',
          'state': 'requested',
          'review_revision': 'a' * 64,
          'editable': false,
          'actions': <String>[],
          'presentation': {'status': 'Version 1 väntar på granskning.'},
        };
        container.invalidate(studioDraftBankProvider('d-1'));
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsOneWidget);
        await _tap(tester, 'assessment-edit-save');
        expect(
          tester
              .widget<TextField>(
                find.byKey(const ValueKey('assessment-edit-prompt')),
              )
              .readOnly,
          isTrue,
        );
        expect(repo.writeCount, 0);
        expect(
          tester
              .widget<OutlinedButton>(
                find.byKey(const ValueKey('assessment-add-d-1')),
              )
              .onPressed,
          isNull,
        );
      },
    );

    testWidgets(
      'absent draft preserves its editor beneath an unrelated dialog',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]));
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        final container = ProviderScope.containerOf(
          tester.element(find.byKey(const ValueKey('assessment-window'))),
        );
        await _tap(tester, 'assessment-edit-q-1');
        unawaited(
          showDialog<void>(
            context: tester.element(find.byType(AlertDialog)),
            builder: (_) => const AlertDialog(title: Text('Unrelated dialog')),
          ),
        );
        await tester.pumpAndSettle();
        repo.wholeBankError = const StudioAssessmentRefusal(
          code: 'no_draft',
          detail: {'code': 'no_draft'},
          message: 'Det finns inget utkast att granska.',
        );
        repo.read = _read(assessments: [_row(draft: false, published: true)]);
        container.invalidate(studioDraftBankProvider('a-1'));
        await tester.pumpAndSettle();
        expect(find.text('Unrelated dialog'), findsOneWidget);
        expect(
          find.byKey(
            const ValueKey('assessment-edit-save'),
            skipOffstage: false,
          ),
          findsOneWidget,
        );
        expect(repo.writeCount, 0);
        Navigator.of(tester.element(find.text('Unrelated dialog'))).pop();
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsOneWidget);
      },
    );

    testWidgets(
      'no_draft on save recovery retains editor without claiming success',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]))
          ..writeError = StateError('lost response');
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        await _tap(tester, 'assessment-edit-save');
        expect(find.byType(AlertDialog), findsOneWidget);
        repo.wholeBankError = const StudioAssessmentRefusal(
          code: 'no_draft',
          detail: {'code': 'no_draft'},
          message: 'Det finns inget utkast att granska.',
        );
        repo.read = _read(assessments: [_row(draft: false, published: true)]);
        await _tap(tester, 'assessment-edit-save');
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(
          find.text('Frågan är sparad och behöver godkännas igen.'),
          findsNothing,
        );
        expect(repo.writeCount, 1);
      },
    );

    testWidgets(
      'one or several correct multi indexes keep the authoring help and valid save',
      (tester) async {
        for (final correct in [
          [0],
          [0, 2],
        ]) {
          final repo = _Fake(_read(assessments: [_row()]))
            ..questionRows = [
              _question()
                ..['kind'] = 'multi'
                ..['correct'] = correct,
            ];
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          expect(
            find.text('• ${_texts['assessment.studio.checklist.answer_key']}'),
            findsOneWidget,
          );
          expect(
            find.text('• ${_texts['assessment.studio.checklist.one_answer']}'),
            findsNothing,
          );
          await _tap(tester, 'assessment-edit-q-1');
          expect(
            find.text(_texts['assessment.studio.question.multi.help']!),
            findsOneWidget,
          );
          expect(
            tester
                .widget<TextButton>(
                  find.byKey(const ValueKey('assessment-edit-save')),
                )
                .onPressed,
            isNotNull,
          );
          await _tap(tester, 'assessment-edit-save');
          expect(repo.edited!.correct, correct);
          await tester.pumpWidget(const SizedBox.shrink());
          await tester.pump();
        }
      },
    );

    for (final invalid in ['key', 'options', 'explanation']) {
      testWidgets('invalid $invalid is explained and cannot be saved', (
        tester,
      ) async {
        final question = _question();
        if (invalid == 'key') question['correct'] = <int>[];
        if (invalid == 'options') question['options'] = [' ', 'B', 'C', 'D'];
        if (invalid == 'explanation') question['explanation'] = ' ';
        final repo = _Fake(_read(assessments: [_row()]))
          ..questionRows = [question];
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        final id = invalid == 'explanation'
            ? 'missing_explanation'
            : 'invalid_$invalid';
        expect(
          find.text(_texts['assessment.studio.question.$id']!),
          findsOneWidget,
        );
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-edit-save')),
              )
              .onPressed,
          isNull,
        );
        expect(repo.writeCount, 0);
      });
    }

    testWidgets(
      'missing new help catalog disables save without a local fallback',
      (tester) async {
        final texts = Map<String, String>.of(_texts)
          ..remove('assessment.studio.question.single.help');
        final repo = _Fake(_read(assessments: [_row()], texts: texts));
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-edit-save')),
              )
              .onPressed,
          isNull,
        );
        expect(
          find.text(_texts['assessment.studio.load_failed']!),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
      },
    );
  });

  testWidgets(
    'requested family disables every visible bank and definition writer',
    (tester) async {
      _tall(tester);
      final repository = _Fake(_lastCourseRead(published: false));
      final review = <String, Object?>{
        'submission_id': 'submission',
        'state': 'requested',
        'review_revision': 'a' * 64,
        'editable': false,
        'actions': <String>[],
        'presentation': {'status': 'Version 1 väntar på granskning.'},
      };
      (repository.read['family_assessment'] as Map)['review'] = review;
      repository.bankReview = review;
      repository.questionRows = [_question(id: 'q-draft')];
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('credential-signature-field')), findsNothing);
      expect(
        tester
            .widget<TextField>(
              find.byKey(const ValueKey('credential-title-field')),
            )
            .enabled,
        isFalse,
      );
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('assessment-publish-cta-d-1')),
            )
            .onPressed,
        isNull,
      );
      expect(
        tester
            .widget<OutlinedButton>(
              find.byKey(const ValueKey('assessment-add-d-1')),
            )
            .onPressed,
        isNull,
      );
      final familyBank = find.byKey(const ValueKey('assessment-review-d-1'));
      for (final button in tester.widgetList<ButtonStyleButton>(
        find.descendant(of: familyBank, matching: find.byType(TextButton)),
      )) {
        expect(button.onPressed, isNull);
      }
      expect(repository.calls, isEmpty);
    },
  );
  testWidgets(
    'lost publish response requires canonical read before any new command',
    (tester) async {
      _tall(tester);
      final repository = _Fake(_lastCourseRead(published: false));
      _allowFamilyPublish(repository);
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      repository.publishError = TimeoutException('response lost after commit');
      repository.pendingCourseRead = Completer();
      await tester.ensureVisible(
        find.byKey(const ValueKey('assessment-publish-cta-d-1')),
      );
      await tester.tap(
        find.byKey(const ValueKey('assessment-publish-cta-d-1')),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));
      expect(repository.calls.where((c) => c == 'publish:d-1'), hasLength(1));
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('assessment-publish-cta-d-1')),
            )
            .onPressed,
        isNull,
      );
      repository.read = _lastCourseRead(published: true);
      repository.pendingCourseRead!.complete();
      await tester.pumpAndSettle();
      expect(repository.calls.where((c) => c == 'publish:d-1'), hasLength(1));
    },
  );
  group('the window over the editor (KRAVSPEC 4.1, 4.2)', () {
    testWidgets(
      'The window opens above the editor and back restores it unchanged',
      (tester) async {
        final repository = _Fake(_read());
        final router = _router();
        addTearDown(router.dispose);
        await tester.pumpWidget(_routed(repository, router));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey<String>('editor-edit')));
        await tester.pumpAndSettle();
        expect(find.text('edits 1'), findsOneWidget);

        await tester.tap(
          find.byKey(const ValueKey<String>('assessment-window-open')),
        );
        await tester.pumpAndSettle();
        expect(router.state.uri.path, RoutePath.studioDiplomering);
        expect(router.state.uri.queryParameters['kurs'], 'c-1');
        expect(router.routerDelegate.currentConfiguration.uri.path, '/editor');
        expect(
          find.byKey(const ValueKey<String>('assessment-window')),
          findsOneWidget,
        );
        expect(find.text(_homeHint), findsOneWidget);
        expect(router.canPop(), isTrue);

        await tester.tap(_headerBackButton());
        await tester.pumpAndSettle();
        expect(router.canPop(), isFalse);
        expect(router.state.uri.path, '/editor');
        expect(
          find.byKey(const ValueKey<String>('editor-host')),
          findsOneWidget,
        );
        expect(find.text('edits 1'), findsOneWidget);
        expect(
          find.byKey(const ValueKey<String>('assessment-window')),
          findsNothing,
        );
      },
    );

    testWidgets('switching course rebuilds the window: no state follows', (
      tester,
    ) async {
      final repository = _Fake(
        _read(family: _family(last: true), drawOptions: _drawOptions()),
      );
      repository.readsByCourse['c-2'] = _read(
        courseId: 'c-2',
        family: _family(last: true),
        drawOptions: _drawOptions(),
      );
      final router = _router();
      addTearDown(router.dispose);
      await tester.pumpWidget(_routed(repository, router));
      await tester.pumpAndSettle();

      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-window-open')),
      );
      await tester.pumpAndSettle();
      await _tap(tester, 'assessment-diploma-draw');
      await tester.tap(find.text('22 frågor').last);
      await tester.pumpAndSettle();
      expect(find.text('22 frågor'), findsOneWidget);
      expect(find.text('20 frågor'), findsNothing);

      await tester.tap(_headerBackButton());
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey<String>('editor-open-c-2')));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('assessment-window-c-2')),
        findsOneWidget,
      );
      expect(find.text('20 frågor'), findsOneWidget);
      expect(find.text('22 frågor'), findsNothing);
    });

    testWidgets('the intro course has no window', (tester) async {
      await tester.pumpWidget(_app(_Fake(_read(family: _family(intro: true)))));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('assessment-window-absent')),
        findsOneWidget,
      );
      expect(find.text('Delprov och diplomprov'), findsNothing);
    });

    testWidgets('the window heading carries the course title as data', (
      tester,
    ) async {
      await tester.pumpWidget(_app(_Fake(_read()), courseTitle: 'Steg 1'));
      await tester.pumpAndSettle();
      expect(find.text('Delprov och diplomprov'), findsOneWidget);
      expect(find.text('Steg 1'), findsOneWidget);
      expect(
        find.text('Serverns bankstatus utan lokal räkning'),
        findsOneWidget,
      );
    });
  });

  group('the step button (KRAVSPEC 4.2 items 2-3; api basis §2)', () {
    testWidgets('the step button shows the server confirm sentence and posts', (
      tester,
    ) async {
      final repository = _Fake(_read());
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(find.text(_homeHint), findsOneWidget);
      await _tap(tester, 'assessment-step-create');
      expect(find.text(_createConfirm), findsOneWidget);
      expect(repository.calls, isNot(contains('step:c-1')));
      await tester.tap(_dialogAccept('assessment-step'));
      await tester.pumpAndSettle();
      expect(repository.calls, contains('step:c-1'));
      expect(find.text(_running), findsWidgets);
    });

    testWidgets('Avbryt in the step confirmation posts nothing', (
      tester,
    ) async {
      final repository = _Fake(_read());
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      await _tap(tester, 'assessment-step-create');
      await tester.tap(_dialogCancel('assessment-step'));
      await tester.pumpAndSettle();
      expect(repository.calls, isEmpty);
    });

    for (final last in [false, true]) {
      testWidgets(
        'a missing final draft can be prepared from the selected step (last=$last)',
        (tester) async {
          final repository = _Fake(
            _read(
              family: _family(
                last: last,
                diploma: false,
                presentation: const {'diploma_first': _diplomaFirst},
              ),
              drawOptions: _drawOptions(),
            ),
          );
          await tester.pumpWidget(
            _app(repository, area: StudioAssessmentArea.step),
          );
          await tester.pumpAndSettle();
          final container = ProviderScope.containerOf(tester.element(find.byType(StudioAssessmentWindow)));
          final overview = studioDiplomaOverviewProvider('f-1');
          final subscription = container.listen(overview, (_, _) {});
          addTearDown(subscription.close);
          await container.read(overview.future);
          expect(repository.overviewReads, 1);
          expect(find.text(_diplomaFirst), findsOneWidget);
          expect(
            find.byKey(const ValueKey<String>('assessment-diploma-draw')),
            findsOneWidget,
          );
          await _tap(tester, 'assessment-new-family-placement-create');
          expect(repository.calls, isEmpty);
          expect(
            find.textContaining(
              'Diplomprovet skapas för hela utbildningen: 20',
            ),
            findsOneWidget,
          );
          repository.read['family'] = _family(last: last);
          await tester.tap(_dialogAccept('assessment-diploma-create'));
          await tester.pumpAndSettle();
          expect(repository.calls, ['put:family:20']);
          expect(repository.overviewReads, 2);
          expect(repository.placements.single.courseFamilyId, 'f-1');
          expect(repository.placements.single.courseId, isNull);
          expect(find.byKey(const ValueKey<String>('assessment-new-family-placement-create')), findsNothing);
          await _tap(tester, 'assessment-step-create');
          expect(find.text(_createConfirm), findsOneWidget);
          await tester.tap(_dialogAccept('assessment-step'));
          await tester.pumpAndSettle();
          expect(repository.calls, ['put:family:20', 'step:c-1']);
          expect(repository.overviewReads, greaterThan(2));
        },
      );
    }

    testWidgets(
      'diploma_first keeps step generation disabled until the final draft is prepared',
      (tester) async {
        await tester.pumpWidget(
          _app(_Fake(_read(family: _family(diploma: false)))),
        );
        await tester.pumpAndSettle();
        expect(find.text(_diplomaFirst), findsOneWidget);
        expect(
          tester
              .widget<FilledButton>(
                find.byKey(const ValueKey<String>('assessment-step-create')),
              )
              .onPressed,
          isNull,
        );
      },
    );

    testWidgets(
      'the step button works in a family without diploma right and confirms without the diploma share',
      (tester) async {
        final repository = _Fake(
          _read(
            family: _family(
              last: true,
              eligible: false,
              diploma: false,
              presentation: const {
                'ineligible': _ineligible,
                'create_confirm': _createConfirmNoDiploma,
              },
            ),
            drawOptions: _drawOptions(),
          ),
        );
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(find.text(_ineligible), findsOneWidget);
        expect(
          find.byKey(
            const ValueKey<String>('assessment-new-family-placement-create'),
          ),
          findsNothing,
        );
        expect(
          tester
              .widget<FilledButton>(
                find.byKey(const ValueKey<String>('assessment-step-create')),
              )
              .onPressed,
          isNotNull,
        );
        await _tap(tester, 'assessment-step-create');
        expect(find.text(_createConfirmNoDiploma), findsOneWidget);
        expect(find.text(_createConfirm), findsNothing);
        await tester.tap(_dialogAccept('assessment-step'));
        await tester.pumpAndSettle();
        expect(repository.calls, contains('step:c-1'));
        expect(
          find.byKey(
            const ValueKey<String>('assessment-new-family-placement-create'),
          ),
          findsNothing,
        );
      },
    );

    testWidgets('the step button is gone once the course has its sub-test', (
      tester,
    ) async {
      await tester.pumpWidget(_app(_Fake(_read(assessments: [_row()]))));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('assessment-step-create')),
        findsNothing,
      );
      expect(find.text('Delprov efter kursen'), findsOneWidget);
    });

    testWidgets('a refused step shows the server sentence and re-reads', (
      tester,
    ) async {
      final repository = _Fake(_read())
        ..stepError = const StudioAssessmentRefusal(
          code: 'nothing_to_fill',
          detail: {'code': 'nothing_to_fill', 'facts': <String, Object?>{}},
          message: _blockedFilled,
        );
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      final readsBefore = repository.courseReads;
      await _tap(tester, 'assessment-step-create');
      await tester.tap(_dialogAccept('assessment-step'));
      await tester.pumpAndSettle();
      expect(find.text(_blockedFilled), findsOneWidget);
      expect(repository.courseReads, greaterThan(readsBefore));
    });
  });

  group('generation status (KRAVSPEC 4.2 items 6-7; api basis §3)', () {
    testWidgets(
      'a completed run shows the count sentence and reloads the list',
      (tester) async {
        final repository = _Fake(_read());
        repository.runReads = [
          _run(status: 'running', progress: _progress),
          _run(status: 'completed', statusText: _completed, unapproved: 9),
        ];
        repository.afterStep = () {
          repository.read = _read(
            assessments: [_row(canDelete: true, deleteConfirm: _deleteConfirm)],
            generation: _generation(
              latestRun: _run(
                status: 'completed',
                statusText: _completed,
                unapproved: 9,
              ),
            ),
          );
        };
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-step-create');
        await tester.tap(_dialogAccept('assessment-step'));
        await _frames(tester);
        expect(find.text(_progress), findsOneWidget);
        final bankReadsBefore = repository.bankReads
            .where((call) => call == 'bank:a-1:-')
            .length;
        expect(bankReadsBefore, 1);
        repository.questionRows = [
          _question(),
          _question(id: 'q-2', prompt: 'Ny fråga från körningen'),
        ];

        await tester.pump(const Duration(seconds: 3));
        await _frames(tester);
        await tester.pumpAndSettle();
        expect(find.text(_completed), findsOneWidget);
        expect(find.text(_progress), findsNothing);
        expect(
          repository.bankReads.where((call) => call == 'bank:a-1:-').length,
          2,
        );
        expect(find.text('Ny fråga från körningen'), findsOneWidget);
      },
    );

    testWidgets(
      'the count sentence goes once every draft of the run is reviewed',
      (tester) async {
        final repository = _Fake(_read());
        repository.runReads = [
          _run(status: 'running', progress: _progress),
          _run(status: 'completed', statusText: _completed, unapproved: 9),
        ];
        repository.afterStep = () {
          repository.read = _read(
            assessments: [_row(canDelete: true, deleteConfirm: _deleteConfirm)],
            generation: _generation(
              latestRun: _run(
                status: 'completed',
                statusText: _completed,
                unapproved: 9,
              ),
            ),
          );
        };
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-step-create');
        await tester.tap(_dialogAccept('assessment-step'));
        await _frames(tester);
        await tester.pump(const Duration(seconds: 3));
        await _frames(tester);
        await tester.pumpAndSettle();
        expect(find.text(_completed), findsOneWidget);

        repository.read = _read(
          assessments: [_row(canDelete: true, deleteConfirm: _deleteConfirm)],
          generation: _generation(latestRun: null),
        );
        await _tap(tester, 'assessment-approve-q-1');
        expect(repository.calls, contains('approve:q-1'));
        expect(find.text(_completed), findsNothing);
        expect(
          find.byKey(const ValueKey<String>('assessment-run-status')),
          findsNothing,
        );
      },
    );

    testWidgets(
      'completed_none is shown from the terminal poll and never from the course read',
      (tester) async {
        final repository = _Fake(_read());
        repository.runReads = [
          _run(status: 'completed', statusText: _completedNone, unapproved: 0),
        ];
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(find.text(_completedNone), findsNothing);
        await _tap(tester, 'assessment-step-create');
        await tester.tap(_dialogAccept('assessment-step'));
        await tester.pumpAndSettle();
        expect(find.text(_completedNone), findsOneWidget);
        expect(
          find.byKey(const ValueKey<String>('assessment-run-completed')),
          findsOneWidget,
        );
      },
    );

    testWidgets(
      'a released run is shown as aborted and the button is active after a plain GET',
      (tester) async {
        final repository = _Fake(
          _read(
            assessments: [_row()],
            generation: _generation(
              canGenerate: true,
              latestRun: _run(
                status: 'failed',
                statusText: _aborted,
                unapproved: 4,
                releaseReason: 'released_stale',
              ),
            ),
          ),
        );
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(find.text(_aborted), findsOneWidget);
        expect(
          tester
              .widget<FilledButton>(
                find.byKey(const ValueKey<String>('assessment-generate')),
              )
              .onPressed,
          isNotNull,
        );
        expect(repository.calls, isEmpty);
      },
    );

    testWidgets('the blocked button is grey with the server sentence', (
      tester,
    ) async {
      await tester.pumpWidget(
        _app(
          _Fake(
            _read(
              assessments: [_row()],
              generation: _generation(
                canGenerate: false,
                blocked: _blockedFilled,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey<String>('assessment-generate')),
            )
            .onPressed,
        isNull,
      );
      expect(find.text(_blockedFilled), findsOneWidget);
    });

    testWidgets(
      'an active run elsewhere in the family blocks the button and is polled',
      (tester) async {
        final active = _run(
          id: 'r-9',
          status: 'running',
          progress: _progress,
          courseTitle: 'Steg 2',
        );
        final repository = _Fake(
          _read(
            assessments: [_row()],
            generation: _generation(
              canGenerate: false,
              activeRun: active,
              latestRun: active,
              blocked: _blockedRunning,
            ),
          ),
        );
        repository.runReads = [
          active,
          _run(
            id: 'r-9',
            status: 'completed',
            statusText: _completed,
            unapproved: 9,
            courseTitle: 'Steg 2',
          ),
        ];
        await tester.pumpWidget(_app(repository));
        await _frames(tester);
        expect(find.text(_blockedRunning), findsOneWidget);
        expect(find.text(_progress), findsOneWidget);
        expect(
          tester
              .widget<FilledButton>(
                find.byKey(const ValueKey<String>('assessment-generate')),
              )
              .onPressed,
          isNull,
        );
        expect(repository.runFetches, 1);
        repository.read = _read(
          assessments: [_row()],
          generation: _generation(
            canGenerate: true,
            latestRun: repository.runReads.last,
          ),
        );
        await tester.pump(const Duration(seconds: 3));
        await _frames(tester);
        await tester.pumpAndSettle();
        expect(find.text(_completed), findsOneWidget);
        expect(find.text(_blockedRunning), findsNothing);
        expect(
          tester
              .widget<FilledButton>(
                find.byKey(const ValueKey<String>('assessment-generate')),
              )
              .onPressed,
          isNotNull,
        );
      },
    );

    testWidgets('a reused step answer shows which course is generating', (
      tester,
    ) async {
      const reusedReceipt =
          'Serverns kvitto: en generering pågår redan i Steg 2.';
      final active = _run(
        id: 'r-9',
        status: 'running',
        progress: _progress,
        courseTitle: 'Steg 2',
      );
      final repository = _Fake(_read())
        ..stepReceipt = _stepReceipt(
          run: active,
          runId: 'r-9',
          reused: true,
          reusedText: reusedReceipt,
        )
        ..runReads = [active];
      repository.afterStep = () {
        repository.read = _read(
          assessments: [_row()],
          generation: _generation(
            canGenerate: false,
            activeRun: active,
            latestRun: active,
            blocked: _blockedRunning,
          ),
        );
      };
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      await _tap(tester, 'assessment-step-create');
      await tester.tap(_dialogAccept('assessment-step'));
      await _frames(tester);
      expect(repository.calls, contains('step:c-1'));
      final snackBar = find.byType(SnackBar);
      expect(
        find.descendant(of: snackBar, matching: find.text(reusedReceipt)),
        findsOneWidget,
      );
      expect(
        find.descendant(of: snackBar, matching: find.text(_running)),
        findsNothing,
      );
      expect(find.text(_blockedRunning), findsOneWidget);
      expect(find.text(_progress), findsOneWidget);
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey<String>('assessment-generate')),
            )
            .onPressed,
        isNull,
      );
    });

    testWidgets('skipped lessons and lessons without text are named', (
      tester,
    ) async {
      await tester.pumpWidget(
        _app(
          _Fake(
            _read(
              assessments: [_row()],
              generation: _generation(
                latestRun: _run(
                  status: 'completed',
                  statusText: _completed,
                  unapproved: 9,
                  skipped: _skipped,
                  noText: 'Lektioner utan frågeunderlag: 1.',
                  noTextLessons: [
                    {
                      'lesson_id': 'l-2',
                      'lesson_title': 'Månen',
                      'text_length': 0,
                    },
                  ],
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text(_skipped), findsOneWidget);
      expect(find.text('Lektioner utan frågeunderlag: 1.'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('assessment-no-text-l-2')),
        findsOneWidget,
      );
    });

    testWidgets('a no_text sentence for zero lessons is not shown', (
      tester,
    ) async {
      await tester.pumpWidget(
        _app(
          _Fake(
            _read(
              assessments: [_row()],
              generation: _generation(
                latestRun: _run(
                  status: 'completed',
                  statusText: _completed,
                  unapproved: 9,
                  noText: 'Lektioner utan frågeunderlag: 0.',
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Lektioner utan frågeunderlag: 0.'), findsNothing);
    });

    testWidgets(
      'failed generation renders its finished status without provider details',
      (tester) async {
        final repository = _Fake(_read(assessments: [_row()]));
        repository.runReads = [
          {
            ..._run(
              status: 'failed',
              statusText: 'Frågeförslagen kunde inte skapas. Försök igen.',
            ),
            'error_code': 'raw-provider-diagnostic',
          },
        ];
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-generate');
        expect(
          find.text('Frågeförslagen kunde inte skapas. Försök igen.'),
          findsOneWidget,
        );
        expect(find.textContaining('raw-provider-diagnostic'), findsNothing);
      },
    );
  });

  group('the sub-test block (KRAVSPEC 4.2 items 4, 5, 10)', () {
    testWidgets(
      'Deletion shows the server prompt, sends DELETE and reloads',
      (tester) async {
        final repository = _Fake(
          _read(
            assessments: [_row(canDelete: true, deleteConfirm: _deleteConfirm)],
          ),
        );
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        final readsBefore = repository.courseReads;
        await _tap(tester, 'assessment-delete-a-1');
        expect(find.text(_deleteConfirm), findsOneWidget);
        expect(repository.calls, isEmpty);
        await tester.tap(_dialogAccept('assessment-delete-a-1'));
        await tester.pumpAndSettle();
        expect(repository.calls, ['delete:a-1']);
        expect(find.text('Provet är borttaget.'), findsOneWidget);
        expect(repository.courseReads, greaterThan(readsBefore));
      },
    );

    testWidgets('A deleted question bank is never fetched again', (
      tester,
    ) async {
      final repository = _Fake(
        _read(
          assessments: [_row(canDelete: true, deleteConfirm: _deleteConfirm)],
        ),
      );
      repository.afterDelete = () => repository.read = _read();
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(
        repository.bankReads.where((c) => c == 'bank:a-1:-'),
        hasLength(1),
      );
      await _tap(tester, 'assessment-delete-a-1');
      await tester.tap(_dialogAccept('assessment-delete-a-1'));
      await tester.pumpAndSettle();
      expect(repository.calls, ['delete:a-1']);
      expect(
        find.byKey(const ValueKey<String>('assessment-placement-a-1')),
        findsNothing,
      );
      expect(
        repository.bankReads.where((c) => c == 'bank:a-1:-'),
        hasLength(1),
      );
    });

    testWidgets('after Publicera the family draft is not read again', (
      tester,
    ) async {
      _tall(tester);
      final repository = _Fake(_lastCourseRead(published: false));
      _allowFamilyPublish(repository);
      repository.afterPublish = () =>
          repository.read = _lastCourseRead(published: true);
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(
        repository.bankReads.where((c) => c == 'bank:d-1:-'),
        hasLength(1),
      );
      await _tap(tester, 'assessment-publish-cta-d-1');
      await tester.pumpAndSettle();
      expect(repository.calls, contains('publish:d-1'));
      expect(find.text('Publicerad'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('assessment-new-version-d-1')),
        findsOneWidget,
      );
      expect(
        repository.bankReads.where((c) => c == 'bank:d-1:-'),
        hasLength(1),
      );
    });

    testWidgets(
      'a reload before the landed course read does not re-read a retired bank',
      (tester) async {
        final repository = _Fake(
          _read(
            assessments: [_row(canDelete: true, deleteConfirm: _deleteConfirm)],
          ),
        );
        repository.runReads = [
          _run(status: 'running', progress: _progress),
          _run(status: 'completed', statusText: _completed, unapproved: 9),
        ];
        final landing = Completer<void>();
        repository.afterDelete = () {
          repository.read = _read();
          repository.pendingCourseRead = landing;
        };
        int bankReads() =>
            repository.bankReads.where((c) => c == 'bank:a-1:-').length;
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        final generate = find.byKey(
          const ValueKey<String>('assessment-generate'),
        );
        await tester.ensureVisible(generate);
        await tester.pump();
        await tester.tap(generate);
        await _frames(tester, count: 2);
        expect(find.text(_progress), findsOneWidget);
        final before = bankReads();

        final delete = find.byKey(
          const ValueKey<String>('assessment-delete-a-1'),
        );
        await tester.ensureVisible(delete);
        await tester.pump();
        await tester.tap(delete);
        await _frames(tester, count: 2);
        await tester.tap(_dialogAccept('assessment-delete-a-1'));
        await _frames(tester, count: 2);
        expect(repository.calls, contains('delete:a-1'));
        expect(landing.isCompleted, isFalse);
        expect(bankReads(), before);

        await tester.pump(const Duration(seconds: 3));
        await _frames(tester, count: 2);
        expect(find.text(_completed), findsOneWidget);
        expect(bankReads(), before);

        landing.complete();
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey<String>('assessment-placement-a-1')),
          findsNothing,
        );
        expect(bankReads(), before);
      },
    );

    testWidgets('Deletion requires both the flag and the confirmation text', (
      tester,
    ) async {
      await tester.pumpWidget(
        _app(_Fake(_read(assessments: [_row(canDelete: true)]))),
      );
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('assessment-delete-a-1')),
        findsNothing,
      );
    });

    testWidgets('a refused delete shows the server sentence', (tester) async {
      final repository =
          _Fake(
              _read(
                assessments: [
                  _row(canDelete: true, deleteConfirm: _deleteConfirm),
                ],
              ),
            )
            ..deleteError = const StudioAssessmentRefusal(
              code: 'assessment_published',
              detail: {
                'code': 'assessment_published',
                'facts': <String, Object?>{},
              },
              message: 'Ett prov med en publicerad version kan inte tas bort.',
            );
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      await _tap(tester, 'assessment-delete-a-1');
      await tester.tap(_dialogAccept('assessment-delete-a-1'));
      await tester.pumpAndSettle();
      expect(
        find.text('Ett prov med en publicerad version kan inte tas bort.'),
        findsOneWidget,
      );
      expect(find.text('Provet är borttaget.'), findsNothing);
    });

    testWidgets(
      'Skapa ny version asks with the server sentence, then POST and the receipt',
      (tester) async {
        final repository = _Fake(
          _read(
            assessments: [
              _row(
                draft: false,
                published: true,
                canNewVersion: true,
                newVersionConfirm: _newVersionConfirm,
                drawLocked: {'locked': true, 'reason': 'published'},
              ),
            ],
          ),
        );
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-new-version-a-1');
        expect(find.text(_newVersionConfirm), findsOneWidget);
        expect(repository.calls, isEmpty);
        await tester.tap(_dialogAccept('assessment-new-version-a-1'));
        await tester.pumpAndSettle();
        expect(repository.calls, ['version:a-1']);
        expect(find.text(_versionCreated), findsOneWidget);
      },
    );

    testWidgets('the draw is locked with the fact-free locked-text', (
      tester,
    ) async {
      await tester.pumpWidget(
        _app(
          _Fake(
            _read(
              assessments: [
                _row(
                  draft: false,
                  published: true,
                  drawLocked: {'locked': true, 'reason': 'published'},
                ),
              ],
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text(
          'Antalet frågor kan inte ändras efter att provet har publicerats.',
        ),
        findsOneWidget,
      );
    });

    testWidgets('the step share sentence and the filtered diploma list', (
      tester,
    ) async {
      final repository = _Fake(
        _read(
          assessments: [_row()],
          familyShare: _share(),
          generation: _generation(familyShare: _generationShare()),
        ),
      );
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(find.text(_shareSentence), findsOneWidget);
      expect(repository.bankReads, contains('bank:d-1:c-1'));
      expect(find.text('Diplomfråga från steget'), findsOneWidget);
      expect(
        find.text('Serverns filtrerade granskningsrubrik'),
        findsOneWidget,
      );
      await _tap(tester, 'assessment-approve-q-d-1');
      expect(repository.calls, contains('approve:q-d-1'));
    });

    testWidgets(
      'a published family without a draft shows the share line and issues no filtered draft read',
      (tester) async {
        final repository = _Fake(
          _read(assessments: [_row()], familyShare: _share()),
        );
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(find.text(_shareSentence), findsOneWidget);
        expect(repository.bankReads, isNot(contains('bank:d-1:c-1')));
        expect(
          find.byKey(const ValueKey<String>('assessment-share-review')),
          findsNothing,
        );
        expect(
          find.byKey(const ValueKey<String>('assessment-share-review-absent')),
          findsNothing,
        );
      },
    );

    testWidgets(
      'a no_draft refusal on the filtered read hides the list without a message',
      (tester) async {
        final repository =
            _Fake(
                _read(
                  assessments: [_row()],
                  familyShare: _share(),
                  generation: _generation(familyShare: _generationShare()),
                ),
              )
              ..filteredBankError = const StudioAssessmentRefusal(
                code: 'no_draft',
                detail: {'code': 'no_draft', 'facts': <String, Object?>{}},
                message: 'Serverns neutrala vägran.',
              );
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(find.text(_shareSentence), findsOneWidget);
        expect(repository.bankReads, contains('bank:d-1:c-1'));
        expect(
          find.byKey(const ValueKey<String>('assessment-share-review-absent')),
          findsOneWidget,
        );
        expect(find.text('Serverns neutrala vägran.'), findsNothing);
      },
    );
  });

  group('the review list (KRAVSPEC 4.2 item 8)', () {
    testWidgets('Stryk asks first and strikes only after the confirmation', (
      tester,
    ) async {
      final repository = _Fake(_read(assessments: [_row()]));
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      await _tap(tester, 'assessment-reject-q-1');
      expect(
        find.text('Frågan stryks ur banken. Det går inte att ångra.'),
        findsOneWidget,
      );
      expect(repository.calls, isEmpty);
      await tester.tap(_dialogCancel('assessment-reject-q-1'));
      await tester.pumpAndSettle();
      expect(repository.calls, isEmpty);
      await _tap(tester, 'assessment-reject-q-1');
      await tester.tap(_dialogAccept('assessment-reject-q-1'));
      await tester.pumpAndSettle();
      expect(repository.calls, ['reject:q-1']);
    });

    testWidgets('Approved questions display the approval marker', (
      tester,
    ) async {
      final repository = _Fake(_read(assessments: [_row()]))
        ..questionRows = [
          _question(approved: true),
          _question(id: 'q-2', prompt: 'Ogodkänd fråga'),
        ];
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('assessment-approved-q-1')),
        findsOneWidget,
      );
      expect(find.text('Godkänd'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('assessment-approved-q-2')),
        findsNothing,
      );
    });

    testWidgets('the list has no lesson headings and no filter', (
      tester,
    ) async {
      final repository = _Fake(_read(assessments: [_row()]))
        ..questionRows = [
          _question(),
          _question(id: 'q-2', prompt: 'Fråga från Månen')
            ..['source_block_ref'] = {'lesson_id': 'l-2', 'block': 1},
        ];
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(find.text('Lektion 1: Serverns Solen'), findsNothing);
      expect(find.text('Lektion 2: Serverns Månen'), findsNothing);
      expect(find.byType(DropdownButton<String>), findsNothing);
      expect(find.text('Vad betyder Solen?'), findsOneWidget);
      expect(find.text('Fråga från Månen'), findsOneWidget);
    });
  });

  group('the diploma part (KRAVSPEC 4.3)', () {
    testWidgets('the diploma part is absent on a step that is not last', (
      tester,
    ) async {
      await tester.pumpWidget(_app(_Fake(_read(assessments: [_row()]))));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('assessment-new-family-placement')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('credential-definition-forms')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('credential-results')),
        findsNothing,
      );
    });

    testWidgets('the diploma part is present on the last course', (
      tester,
    ) async {
      final repository = _Fake(
        _read(
          family: _family(last: true),
          assessments: [_row()],
          familyAssessment: _row(
            id: 'd-1',
            scope: 'family',
            operatorApproval: {'state': 'missing', 'reason': null},
            refusals: [
              _refusal('subtest_missing', _subtestMissing),
              _refusal(
                'operator_approval',
                'Diplomprovet väntar på Avelis godkännande.',
              ),
            ],
          ),
          familyShare: _share(),
          drawOptions: _drawOptions(),
          definition: _definition(signatureLocked: false),
        ),
      );
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('assessment-placement-d-1')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('credential-definition-forms')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('credential-results')),
        findsOneWidget,
      );
      expect(find.text(_subtestMissing), findsOneWidget);
      expect(
        find.text('Diplomprovet väntar på Avelis godkännande.'),
        findsOneWidget,
      );
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey<String>('assessment-publish-cta-d-1')),
            )
            .onPressed,
        isNull,
      );
      expect(find.text(_shareSentence), findsOneWidget);
      expect(repository.bankReads, isNot(contains('bank:d-1:c-1')));
      expect(find.text(_homeHint), findsNothing);
    });

    testWidgets(
      'creating the diploma test confirms with the chosen option and sends its draw',
      (tester) async {
        final repository = _Fake(
          _read(family: _family(last: true), drawOptions: _drawOptions()),
        );
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(find.text('Diplomprov efter utbildningen'), findsOneWidget);
        await _tap(tester, 'assessment-diploma-draw');
        await tester.tap(find.text('22 frågor').last);
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-new-family-placement-create');
        expect(find.text(_drawCreateConfirm22), findsOneWidget);
        expect(repository.placements, isEmpty);
        await tester.tap(_dialogAccept('assessment-diploma-create'));
        await tester.pumpAndSettle();
        expect(repository.placements, hasLength(1));
        expect(repository.placements.single.servedQuestionCount, 22);
        expect(repository.placements.single.courseFamilyId, 'f-1');
        expect(
          repository.placements.single.title,
          'Diplomprov efter utbildningen',
        );
      },
    );

    testWidgets(
      'a family with fewer than two steps shows ineligible and no create button',
      (tester) async {
        await tester.pumpWidget(
          _app(
            _Fake(
              _read(
                family: _family(
                  last: true,
                  eligible: false,
                  diploma: false,
                  presentation: const {
                    'ineligible': _ineligible,
                    'create_confirm': _createConfirmNoDiploma,
                  },
                ),
                drawOptions: _drawOptions(),
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text(_ineligible), findsOneWidget);
        expect(
          find.byKey(
            const ValueKey<String>('assessment-new-family-placement-create'),
          ),
          findsNothing,
        );
      },
    );

    testWidgets('operator approval state rows come from the server', (
      tester,
    ) async {
      for (final (approval, sentence) in [
        ({'state': 'approved', 'reason': null}, _operatorApproved),
        (
          {'state': 'invalidated', 'reason': 'questions_changed'},
          _approvalLost,
        ),
      ]) {
        await tester.pumpWidget(
          _app(
            _Fake(
              _read(
                family: _family(last: true),
                familyAssessment: _row(
                  id: 'd-1',
                  scope: 'family',
                  operatorApproval: approval,
                  operatorApprovalText: sentence,
                ),
                drawOptions: _drawOptions(),
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text(sentence), findsOneWidget, reason: approval['state']);
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpAndSettle();
      }
    });

    testWidgets('the diploma draw is locked once Aveli approved the version', (
      tester,
    ) async {
      await tester.pumpWidget(
        _app(
          _Fake(
            _read(
              family: _family(last: true),
              familyAssessment: _row(
                id: 'd-1',
                scope: 'family',
                drawLocked: {'locked': true, 'reason': 'operator_approved'},
                operatorApproval: {'state': 'approved', 'reason': null},
                operatorApprovalText: _operatorApproved,
              ),
              drawOptions: _drawOptions(),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text('Antalet frågor är låst sedan Aveli godkände versionen.'),
        findsOneWidget,
      );
      final draw = find.byKey(const ValueKey<String>('assessment-draw-d-1'));
      expect(
        find.descendant(of: draw, matching: find.byType(DropdownButton<int>)),
        findsNothing,
      );
      expect(
        find.descendant(of: draw, matching: find.text('20 frågor')),
        findsOneWidget,
      );
    });

    testWidgets('the diploma row shows the draw with the server label', (
      tester,
    ) async {
      final repository = _Fake(
        _read(
          family: _family(last: true),
          familyAssessment: _row(id: 'd-1', scope: 'family'),
          drawOptions: _drawOptions(),
        ),
      );
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      final draw = find.byKey(const ValueKey<String>('assessment-draw-d-1'));
      expect(
        find.descendant(of: draw, matching: find.text('20 frågor')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: draw, matching: find.text('20')),
        findsNothing,
      );
      await _tap(tester, 'assessment-draw-d-1');
      expect(find.text('25 frågor'), findsOneWidget);
      expect(find.text('25'), findsNothing);
      await tester.tap(find.text('22 frågor').last);
      await tester.pumpAndSettle();
      expect(repository.calls, contains('put:family:22'));
    });

    testWidgets(
      'the account signature is always text and an issued signature stays locked',
      (tester) async {
        _tall(tester);
        final repository = _Fake(
          _read(
            family: _family(last: true),
            familyAssessment: _row(id: 'd-1', scope: 'family'),
            drawOptions: _drawOptions(),
            definition: _definition(signatureLocked: false),
          ),
        );
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        final field = find.byKey(
          const ValueKey<String>('credential-signature-field'),
        );
        expect(field, findsNothing);
        expect(find.text('Demo Lindqvist'), findsOneWidget);
        expect(find.byKey(const ValueKey('credential-signature-text')), findsOneWidget);
        expect(find.byKey(const ValueKey('credential-signature-locked')), findsNothing);

        repository.definition = <String, Object?>{
          ..._definition(signatureLocked: true),
          'examiner_signature_name': 'Demo Lindqvist-Berg',
        };
        await tester.pumpWidget(const SizedBox());
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(field, findsNothing);
        expect(
          find.byKey(const ValueKey<String>('credential-signature-text')),
          findsOneWidget,
        );
        expect(find.text('Demo Lindqvist-Berg'), findsOneWidget);
        expect(
          find.text(
            'Signaturen kan inte ändras efter att ett diplom har utfärdats.',
          ),
          findsOneWidget,
        );
      },
    );

    testWidgets('a locked signature carries the locked-text', (tester) async {
      await tester.pumpWidget(
        _app(
          _Fake(
            _read(
              family: _family(last: true),
              familyAssessment: _row(id: 'd-1', scope: 'family'),
              drawOptions: _drawOptions(),
              definition: _definition(signatureLocked: true),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text(
          'Signaturen kan inte ändras efter att ett diplom har utfärdats.',
        ),
        findsOneWidget,
      );
      expect(find.text('Demo Lindqvist'), findsOneWidget);
    });

    testWidgets('an unlocked signature carries no locked-text', (tester) async {
      await tester.pumpWidget(
        _app(
          _Fake(
            _read(
              family: _family(last: true),
              familyAssessment: _row(id: 'd-1', scope: 'family'),
              drawOptions: _drawOptions(),
              definition: _definition(signatureLocked: false),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('credential-signature-locked')),
        findsNothing,
      );
    });
  });

  group('the old server (KRAVSPEC 11.2)', () {
    testWidgets(
      'an old response without the new fields renders the window in today behaviour',
      (tester) async {
        final repository = _Fake(
          _oldRead(assessments: [_row(scope: 'lesson', newFields: false)]),
        );
        await tester.pumpWidget(_app(repository, texts: _oldTexts));
        await tester.pumpAndSettle();
        expect(
          find.text('Serverns bankstatus utan lokal räkning'),
          findsOneWidget,
        );
        expect(
          tester
              .widget<FilledButton>(
                find.byKey(const ValueKey<String>('assessment-generate')),
              )
              .onPressed,
          isNotNull,
        );
        expect(
          find.byKey(const ValueKey<String>('assessment-generate-blocked')),
          findsNothing,
        );
        expect(
          find.byKey(const ValueKey<String>('assessment-step')),
          findsNothing,
        );
        expect(
          find.byKey(const ValueKey<String>('assessment-family-share')),
          findsNothing,
        );
        expect(find.text('Delprov efter kursen'), findsOneWidget);
        expect(
          find.byKey(const ValueKey<String>('assessment-delete-a-1')),
          findsNothing,
        );
        expect(
          find.byKey(const ValueKey<String>('assessment-new-version-a-1')),
          findsNothing,
        );
        final draw = find.descendant(
          of: find.byKey(const ValueKey<String>('assessment-diploma-draw')),
          matching: find.byType(DropdownButton<int>),
        );
        expect(tester.widget<DropdownButton<int>>(draw).value, 20);
        expect(
          find.byKey(const ValueKey<String>('credential-definition-forms')),
          findsOneWidget,
        );
        await _tap(tester, 'assessment-reject-q-1');
        expect(repository.calls, contains('reject:q-1'));
        expect(find.byType(AlertDialog), findsNothing);
      },
    );

    testWidgets(
      'the old server creates the diploma test without a confirmation',
      (tester) async {
        final repository = _Fake(_oldRead());
        await tester.pumpWidget(_app(repository, texts: _oldTexts));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-new-family-placement-create');
        expect(find.byType(AlertDialog), findsNothing);
        expect(repository.placements.single.servedQuestionCount, 20);
      },
    );
  });

  group('the card tests of T-F02, re-pointed to the window', () {
    for (final sourced in [false, true]) {
      testWidgets('regeneration requires an original lesson: sourced=$sourced', (
        tester,
      ) async {
        final question = _question()
          ..['source'] = {'generation_run_id': 'r-original'};
        if (!sourced) question['source_block_ref'] = <String, Object?>{};
        final repo = _Fake(_read(assessments: [_row()]))
          ..questionRows = [question];
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        final regenerate = find.byKey(
          const ValueKey('assessment-regenerate-q-1'),
        );
        expect(regenerate, sourced ? findsOneWidget : findsNothing);
        for (final action in ['edit', 'approve']) {
          expect(
            tester
                .widget<TextButton>(
                  find.byKey(ValueKey('assessment-$action-q-1')),
                )
                .onPressed,
            isNotNull,
          );
        }
        if (sourced) {
          await _tap(tester, 'assessment-regenerate-q-1');
          expect(repo.calls, contains('regenerate:q-1'));
        } else {
          await _tap(tester, 'assessment-approve-q-1');
          expect(repo.calls, contains('approve:q-1'));
          await _tap(tester, 'assessment-edit-q-1');
          _expectNoSourceControls();
          expect(find.byType(AlertDialog), findsOneWidget);
          expect(repo.calls, isNot(contains('regenerate:q-1')));
        }
      });
    }

    for (final family in [false, true]) {
      for (final hasLessons in [false, true]) {
        testWidgets(
          'teacher saves an unsourced ${family ? 'diploma' : 'subtest'} question with lessons=$hasLessons',
          (tester) async {
            final assessmentId = family ? 'd-1' : 'a-1';
            final repo =
                _Fake(
                    family
                        ? _read(
                            family: _family(last: true),
                            familyAssessment: _row(id: 'd-1', scope: 'family'),
                          )
                        : _read(assessments: [_row()]),
                  )
                  ..questionRows = []
                  ..sourceLessonOptions = hasLessons ? [_sourceLesson()] : [];
            await tester.pumpWidget(_app(repo));
            await tester.pumpAndSettle();
            expect(
              find.text(
                '• ${_texts['assessment.studio.checklist.follows_text']}',
              ),
              findsNothing,
            );
            await _tap(tester, 'assessment-add-$assessmentId');
            await _fillManualQuestion(tester);
            if (!family) {
              await tester.enterText(
                find.byKey(const ValueKey('assessment-edit-explanation')),
                'En förklaring med lärarens egna ord.',
              );
            }
            await tester.pump();
            _expectNoSourceControls();
            await _tap(tester, 'assessment-edit-save');
            expect(repo.writeCount, 1);
            expect(repo.added!.single.sourceBlockRef, isEmpty);
            expect(
              repo.added!.single.toJson()['source_block_ref'],
              <String, Object?>{},
            );
            expect(repo.added!.single.prompt, 'Min manuella fråga');
            expect(find.byType(AlertDialog), findsNothing);
          },
        );
      }
    }

    for (final hasLessons in [false, true]) {
      testWidgets(
        'teacher edits despite an old source with lessons=$hasLessons',
        (tester) async {
          final repo = _Fake(_read(assessments: [_row()]))
            ..sourceLessonOptions = hasLessons ? [_sourceLesson()] : [];
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          await _tap(tester, 'assessment-edit-q-1');
          _expectNoSourceControls();
          await _tap(tester, 'assessment-edit-save');
          expect(repo.writeCount, 1);
          expect(repo.edited!.sourceBlockRef, isEmpty);
          expect(find.byType(AlertDialog), findsNothing);
        },
      );
    }

    testWidgets('an unsourced question stays editable without lesson options', (
      tester,
    ) async {
      final repo = _Fake(_read(assessments: [_row()]))
        ..questionRows = [
          _question()..['source_block_ref'] = <String, Object?>{},
        ]
        ..sourceLessonOptions = [];
      await tester.pumpWidget(_app(repo));
      await tester.pumpAndSettle();
      await _tap(tester, 'assessment-edit-q-1');
      await tester.enterText(
        find.byKey(const ValueKey('assessment-edit-prompt')),
        'En uppdaterad fråga utan källhänvisning',
      );
      await _tap(tester, 'assessment-edit-save');
      expect(repo.writeCount, 1);
      expect(repo.edited!.sourceBlockRef, isEmpty);
      expect(
        find.text('En uppdaterad fråga utan källhänvisning'),
        findsOneWidget,
      );
    });

    testWidgets(
      'a diploma question saves without source controls or an explanation',
      (tester) async {
        final repo = _filteredManualBank()..sourceLessonOptions = [];
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-add-d-1');
        await _fillManualQuestion(tester);
        _expectNoSourceControls();
        await _tap(tester, 'assessment-edit-save');
        expect(repo.writeCount, 1);
        expect(repo.added!.single.explanation, isEmpty);
        expect(repo.added!.single.position, 61);
        expect(repo.added!.single.sourceBlockRef, isEmpty);
        expect(find.byType(AlertDialog), findsNothing);
      },
    );

    for (final alias in ['block', 'block_index', 'block_id']) {
      testWidgets(
        'teacher edit discards a stale AI $alias reference and keeps provenance',
        (tester) async {
          final question = _question()
            ..['source_block_ref'] = {
              'lesson_id': 'removed-lesson',
              alias: alias == 'block_id' ? 'removed-block' : -1,
            }
            ..['source'] = {'generation_run_id': 'original-run'};
          final repo = _Fake(_read(assessments: [_row()]))
            ..questionRows = [question]
            ..sourceLessonOptions = [];
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          await _tap(tester, 'assessment-edit-q-1');
          _expectNoSourceControls();
          await tester.enterText(
            find.byKey(const ValueKey('assessment-edit-prompt')),
            'Lärarens egen formulering',
          );
          await _tap(tester, 'assessment-edit-save');
          expect(repo.writeCount, 1);
          expect(repo.edited!.sourceBlockRef, isEmpty);
          expect(repo.edited!.source?['generation_run_id'], 'original-run');
          expect(find.text('Lärarens egen formulering'), findsOneWidget);
        },
      );
    }

    testWidgets(
      'save recovery retains authored text when the former AI source disappears',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]))
          ..sourceLessonOptions = [_sourceLesson()]
          ..writeError = StateError('transport');
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-prompt')),
          'Min bevarade fråga',
        );
        await _tap(tester, 'assessment-edit-save');
        repo.sourceLessonOptions = [];
        repo.writeError = null;
        _expectNoSourceControls();
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-edit-save')),
              )
              .onPressed,
          isNotNull,
        );
        expect(
          tester
              .widget<TextField>(
                find.byKey(const ValueKey('assessment-edit-prompt')),
              )
              .controller!
              .text,
          'Min bevarade fråga',
        );
        await _tap(tester, 'assessment-edit-save');
        expect(repo.writeCount, 2);
        expect(repo.edited!.sourceBlockRef, isEmpty);
        expect(find.text('Min bevarade fråga'), findsOneWidget);
      },
    );

    testWidgets('a missing question is explained beside save', (tester) async {
      final repo = _Fake(_read(assessments: [_row()]));
      await tester.pumpWidget(_app(repo));
      await tester.pumpAndSettle();
      await _tap(tester, 'assessment-edit-q-1');
      await tester.enterText(
        find.byKey(const ValueKey('assessment-edit-prompt')),
        '',
      );
      await tester.pump();
      expect(find.text('Skriv en fråga.').hitTestable(), findsOneWidget);
      expect(
        tester
            .widget<TextButton>(
              find.byKey(const ValueKey('assessment-edit-save')),
            )
            .onPressed,
        isNull,
      );
    });

    for (final view in ['subtest', 'diploma', 'filtered diploma']) {
      testWidgets(
        'first question save shows confirmed edits during a delayed $view reread',
        (tester) async {
          final filtered = view == 'filtered diploma';
          final assessmentId = view == 'subtest' ? 'a-1' : 'd-1';
          final questionId = filtered ? 'q-first' : 'q-1';
          final question = _question(id: questionId, approved: true)
            ..['version_id'] = 'v-$assessmentId-1';
          final repo = filtered
              ? _filteredManualBank()
              : _Fake(
                  view == 'subtest'
                      ? _read(assessments: [_row()])
                      : _read(
                          family: _family(last: true),
                          familyAssessment: _row(id: 'd-1', scope: 'family'),
                        ),
                );
          repo.questionRows = [question];
          if (filtered) repo.filteredRows = [question];
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          await _tap(tester, 'assessment-edit-$questionId');
          for (final field in {
            'prompt': 'Frågan ändrad på första försöket',
            'option-0': 'Det nya svarsalternativet',
            'explanation': 'Den nya förklaringen',
          }.entries) {
            final input = find.byKey(ValueKey('assessment-edit-${field.key}'));
            await tester.ensureVisible(input);
            await tester.enterText(input, field.value);
          }
          final pending = Completer<void>();
          repo.afterQuestionWrite = () => repo.pendingBankRead = pending;
          await _tap(tester, 'assessment-edit-save');

          expect(repo.writeCount, 1);
          expect(find.byType(AlertDialog), findsNothing);
          expect(find.text('Frågan ändrad på första försöket'), findsOneWidget);
          expect(find.text('Det nya svarsalternativet'), findsOneWidget);
          expect(find.text('Den nya förklaringen'), findsOneWidget);
          expect(find.text('Vad betyder Solen?'), findsNothing);
          expect(
            find.byKey(ValueKey('assessment-approved-$questionId')),
            findsNothing,
          );
          final edit = find.byKey(ValueKey('assessment-edit-$questionId'));
          expect(tester.widget<TextButton>(edit).onPressed, isNull);

          pending.complete();
          await tester.pumpAndSettle();
          await _tap(tester, 'assessment-edit-$questionId');
          expect(
            tester
                .widget<TextField>(
                  find.byKey(const ValueKey('assessment-edit-prompt')),
                )
                .controller!
                .text,
            'Frågan ändrad på första försöket',
          );
          expect(repo.writeCount, 1);
          await tester.tap(find.widgetWithText(TextButton, 'Avbryt'));
          await tester.pumpAndSettle();

          repo.questionRows.single['prompt'] = 'Senare ändring från servern';
          final container = ProviderScope.containerOf(
            tester.element(find.byType(StudioAssessmentWindow)),
          );
          if (filtered) {
            container.invalidate(
              studioCourseDraftBankProvider((
                assessmentId: assessmentId,
                courseId: 'c-1',
              )),
            );
          } else {
            container.invalidate(studioDraftBankProvider(assessmentId));
          }
          await tester.pumpAndSettle();
          expect(find.text('Senare ändring från servern'), findsOneWidget);
          expect(find.text('Frågan ändrad på första försöket'), findsNothing);
        },
      );
    }

    testWidgets('studio bank text stays readable above a dark fallback', (
      tester,
    ) async {
      await tester.pumpWidget(
        _app(_Fake(_read(assessments: [_row()])), contrastHost: true),
      );
      await tester.pumpAndSettle();
      final heading = tester.widget<Text>(find.text('Delprov och diplomprov'));
      expect(
        (Colors.white.computeLuminance() + 0.05) /
            (heading.style!.color!.computeLuminance() + 0.05),
        greaterThanOrEqualTo(4.5),
      );
    });

    testWidgets(
      'studio first-read failure has its own opaque reading surface',
      (tester) async {
        final repo = _Fake(_read())..loadError = StateError('transport');
        await tester.pumpWidget(_app(repo, contrastHost: true));
        await tester.pumpAndSettle();
        final message = find.text(_texts['assessment.studio.load_failed']!);
        final context = tester.element(message);
        final surface = context.findAncestorWidgetOfExactType<Material>()!;
        final color = DefaultTextStyle.of(context).style.color!;
        expect(surface.color, Colors.white);
        expect(
          (surface.color!.computeLuminance() + 0.05) /
              (color.computeLuminance() + 0.05),
          greaterThanOrEqualTo(4.5),
        );
      },
    );

    testWidgets('five or six alternatives preserve their last correct index', (
      tester,
    ) async {
      for (final count in [5, 6]) {
        final question = _question()
          ..['options'] = [for (var i = 0; i < count; i++) 'Option $i']
          ..['correct'] = [count - 1];
        final repo = _Fake(_read(assessments: [_row()]))
          ..questionRows = [question];
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        expect(
          find.byKey(ValueKey('assessment-edit-option-${count - 1}')),
          findsOneWidget,
        );
        final save = find.byKey(const ValueKey('assessment-edit-save'));
        await tester.ensureVisible(save);
        await tester.tap(save);
        await tester.pumpAndSettle();
        expect(repo.edited!.options, question['options']);
        expect(repo.edited!.correct, [count - 1]);
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpAndSettle();
      }
    });

    testWidgets(
      'pending write keeps the form and excludes double save and cancel',
      (tester) async {
        final pending = Completer<void>();
        final repo = _Fake(_read(assessments: [_row()]))
          ..pendingWrite = pending;
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-prompt')),
          'Pending authored text',
        );
        final save = find.byKey(const ValueKey('assessment-edit-save'));
        await tester.ensureVisible(save);
        await tester.tap(save);
        await tester.tap(save);
        await tester.pump();
        expect(repo.writeCount, 1);
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(tester.widget<TextButton>(save).onPressed, isNull);
        expect(
          tester
              .widget<TextButton>(find.widgetWithText(TextButton, 'Avbryt'))
              .onPressed,
          isNull,
        );
        expect(
          tester
              .widget<FilledButton>(
                find.byKey(const ValueKey('assessment-generate')),
              )
              .onPressed,
          isNull,
        );
        pending.complete();
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 1);
      },
    );

    testWidgets(
      'manual multi question retains every field across provider disposal and saves once',
      (tester) async {
        final repo = _Fake(
          _read(
            family: _family(last: true),
            familyAssessment: _row(id: 'd-1', scope: 'family'),
          ),
        )..questionRows = [];
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        final container = ProviderScope.containerOf(
          tester.element(find.byType(StudioAssessmentWindow)),
        );
        await _tap(tester, 'assessment-add-d-1');
        await _fillManualQuestion(tester);
        await _tap(tester, 'assessment-edit-kind');
        await tester.tap(find.text('Flera rätta svar').last);
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-correct-0');
        await _tap(tester, 'assessment-edit-correct-2');
        final authored = <String, String>{
          'prompt': 'Vilka två alternativ stämmer?',
          for (var i = 0; i < 4; i++) 'option-$i': 'Mitt svar $i',
          'explanation': '',
        };
        for (final field in authored.entries) {
          final input = find.byKey(ValueKey('assessment-edit-${field.key}'));
          await tester.ensureVisible(input);
          await tester.enterText(input, field.value);
        }
        repo.wholeBankError = const StudioAssessmentRefusal(
          code: 'temporarily_unavailable',
          statusCode: 503,
          detail: {'code': 'temporarily_unavailable'},
          message: 'Tillfälligt otillgängligt.',
        );
        container.invalidate(studioDraftBankProvider('d-1'));
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(
          find.byKey(const ValueKey('assessment-review-d-1')),
          findsNothing,
        );
        for (final field in authored.entries) {
          expect(
            tester
                .widget<TextField>(
                  find.byKey(ValueKey('assessment-edit-${field.key}')),
                )
                .controller!
                .text,
            field.value,
          );
        }
        for (var i = 0; i < 4; i++) {
          expect(
            tester
                .widget<Checkbox>(
                  find.byKey(ValueKey('assessment-edit-correct-$i')),
                )
                .value,
            i == 0 || i == 2,
          );
        }
        repo.wholeBankError = null;
        await _tap(tester, 'assessment-edit-save');
        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 1);
        expect(repo.added!.single.kind.wire, 'multi');
        expect(repo.added!.single.correct, [0, 2]);
        expect(repo.added!.single.options, [
          'Mitt svar 0',
          'Mitt svar 1',
          'Mitt svar 2',
          'Mitt svar 3',
        ]);
        expect(repo.added!.single.explanation, isEmpty);
        expect(repo.added!.single.sourceBlockRef, isEmpty);
        expect(repo.savedExpectedVersion, 'v-d-1-1');
        expect(find.text('Vilka två alternativ stämmer?'), findsOneWidget);
      },
    );

    for (final committed in [false, true]) {
      testWidgets(
        'changed fields after uncertain creation committed=$committed update one stable question',
        (tester) async {
          final repo = _Fake(_read(assessments: [_row()]))
            ..questionRows = []
            ..writeError = StateError('lost response')
            ..commitOnError = committed;
          repo.afterQuestionWrite = () =>
              repo.wholeBankError = StateError('read unavailable');
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          await _tap(tester, 'assessment-add-a-1');
          await _fillManualQuestion(tester);
          await tester.enterText(
            find.byKey(const ValueKey('assessment-edit-explanation')),
            'Teacher explanation',
          );
          await _tap(tester, 'assessment-edit-save');
          expect(find.byType(AlertDialog), findsOneWidget);
          final creationId = repo.added!.single.creationId;
          expect(creationId, isNotNull);
          expect(repo.writeCount, 1);
          expect(
            find.byKey(const ValueKey('assessment-edit-refresh')),
            findsNothing,
          );
          await tester.enterText(
            find.byKey(const ValueKey('assessment-edit-prompt')),
            'Newer retained wording',
          );
          await tester.enterText(
            find.byKey(const ValueKey('assessment-edit-option-0')),
            'Newer correct answer',
          );
          repo.afterQuestionWrite = null;
          repo.wholeBankError = null;
          repo.writeError = null;
          await _tap(tester, 'assessment-edit-save');
          expect(find.byType(AlertDialog), findsNothing);
          expect(repo.questionRows, hasLength(1));
          expect(repo.questionRows.single['id'], creationId);
          expect(repo.questionRows.single['prompt'], 'Newer retained wording');
          expect(
            (repo.questionRows.single['options'] as List).first,
            'Newer correct answer',
          );
          expect(
            repo.calls.where((call) => call == 'manual:a-1'),
            hasLength(committed ? 1 : 2),
          );
          expect(repo.writeCount, committed ? 2 : 3);
          expect(
            repo.editRevisions.single,
            (committed ? '1' : '2').padLeft(64, '0'),
          );
        },
      );
    }

    testWidgets(
      'filtered version change preserves pending editor and rejects old-version acknowledgement',
      (tester) async {
        final pending = Completer<void>();
        final repo = _filteredManualBank()
          ..pendingWrite = pending
          ..editReceiptVersion = 'v-d-1-1';
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        final container = ProviderScope.containerOf(
          tester.element(find.byType(StudioAssessmentWindow)),
        );
        await _tap(tester, 'assessment-edit-q-first');
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-prompt')),
          'Keep pending filtered text',
        );
        await _tap(tester, 'assessment-edit-save');
        expect(repo.writeCount, 1);
        repo.bankVersion = 2;
        container.invalidate(
          studioCourseDraftBankProvider((assessmentId: 'd-1', courseId: 'c-1')),
        );
        await tester.pumpAndSettle();
        pending.complete();
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsOneWidget);
        final prompt = tester.widget<TextField>(
          find.byKey(const ValueKey('assessment-edit-prompt')),
        );
        expect(prompt.controller!.text, 'Keep pending filtered text');
        expect(prompt.readOnly, isTrue);
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-edit-save')),
              )
              .onPressed,
          isNull,
        );
        expect(
          find.text('Frågan är sparad och behöver godkännas igen.'),
          findsNothing,
        );
        expect(repo.writeCount, 1);
      },
    );

    testWidgets(
      'conflicting creation readback preserves authored fields without a retry loop',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]))
          ..questionRows = []
          ..writeError = StateError('lost response')
          ..commitOnError = true;
        repo.afterQuestionWrite = () =>
            repo.questionRows.single['prompt'] = 'Concurrent external change';
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-add-a-1');
        await _fillManualQuestion(tester);
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-explanation')),
          'My explanation',
        );
        await _tap(tester, 'assessment-edit-save');
        expect(find.byType(AlertDialog), findsOneWidget);
        final prompt = tester.widget<TextField>(
          find.byKey(const ValueKey('assessment-edit-prompt')),
        );
        expect(prompt.controller!.text, 'Min manuella fråga');
        expect(prompt.readOnly, isTrue);
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-edit-save')),
              )
              .onPressed,
          isNull,
        );
        expect(repo.writeCount, 1);
        expect(repo.questionRows, hasLength(1));
        expect(
          repo.questionRows.single['prompt'],
          'Concurrent external change',
        );
      },
    );

    testWidgets(
      'missing authoritative edit revision preserves text without a write',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]))
          ..omitEditorRevision = true;
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-prompt')),
          'Never lose this edit',
        );
        await _tap(tester, 'assessment-edit-save');
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(repo.writeCount, 0);
        final prompt = tester.widget<TextField>(
          find.byKey(const ValueKey('assessment-edit-prompt')),
        );
        expect(prompt.controller!.text, 'Never lose this edit');
        expect(prompt.readOnly, isTrue);
      },
    );

    testWidgets(
      'question revision conflict keeps authored text and never retries a write',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]))
          ..writeError = StudioAssessmentRefusal(
            statusCode: 409,
            code: 'question_changed',
            detail: const {'code': 'question_changed'},
            message: _texts['assessment.studio.question.draft_changed']!,
          );
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-prompt')),
          'Keep after a concurrent change',
        );
        final readsBefore = repo.bankReads.length;
        await _tap(tester, 'assessment-edit-save');
        expect(repo.writeCount, 1);
        expect(repo.bankReads.length, readsBefore + 1);
        expect(repo.edited!.expectedRevision, '0' * 64);
        expect(
          tester
              .widget<TextField>(
                find.byKey(const ValueKey('assessment-edit-prompt')),
              )
              .controller!
              .text,
          'Keep after a concurrent change',
        );
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-edit-save')),
              )
              .onPressed,
          isNull,
        );
        expect(
          find.text(_texts['assessment.studio.question.draft_changed']!),
          findsOneWidget,
        );
      },
    );

    for (final mismatch in ['id', 'version']) {
      testWidgets(
        'mismatched edit receipt $mismatch requires readback before acknowledgement',
        (tester) async {
          final repo = _Fake(_read(assessments: [_row()]));
          if (mismatch == 'id') {
            repo.editReceiptId = 'other-question';
          } else {
            repo.editReceiptVersion = 'other-version';
          }
          repo.afterQuestionWrite = () =>
              repo.wholeBankError = StateError('read unavailable');
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          await _tap(tester, 'assessment-edit-q-1');
          await tester.enterText(
            find.byKey(const ValueKey('assessment-edit-prompt')),
            'Retain until confirmed',
          );
          await _tap(tester, 'assessment-edit-save');
          expect(find.byType(AlertDialog), findsOneWidget);
          expect(repo.writeCount, 1);
          expect(
            tester
                .widget<TextField>(
                  find.byKey(const ValueKey('assessment-edit-prompt')),
                )
                .controller!
                .text,
            'Retain until confirmed',
          );
          repo.wholeBankError = null;
          await _tap(tester, 'assessment-edit-save');
          expect(find.byType(AlertDialog), findsNothing);
          expect(repo.writeCount, 1);
        },
      );
    }

    testWidgets(
      'recovered create stays visible when authoring read succeeds but projection refresh fails',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]))
          ..questionRows = []
          ..writeError = StateError('lost create acknowledgement')
          ..commitOnError = true;
        repo.afterQuestionWrite = () =>
            repo.projectionError = StateError('full projection unavailable');
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-add-a-1');
        await _fillManualQuestion(tester);
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-explanation')),
          'My recovered explanation',
        );
        await _tap(tester, 'assessment-edit-save');
        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 1);
        expect(repo.questionRows, hasLength(1));
        expect(find.text('Min manuella fråga'), findsOneWidget);
        expect(find.text('My recovered explanation'), findsOneWidget);
        expect(
          find.byKey(ValueKey('assessment-edit-${repo.added!.single.creationId}')),
          findsOneWidget,
        );
        expect(find.text(_texts['assessment.studio.load_failed']!), findsOneWidget);
        repo.projectionError = null;
        final container = ProviderScope.containerOf(
          tester.element(find.byType(StudioAssessmentWindow)),
        );
        container.invalidate(studioDraftBankProvider('a-1'));
        await tester.pumpAndSettle();
        expect(find.text('Min manuella fråga'), findsOneWidget);
        expect(repo.writeCount, 1);
      },
    );

    for (final failedRead in [false, true]) {
      testWidgets(
        'new question receipt stays visible through failed=$failedRead list reread',
        (tester) async {
          final repo = _Fake(_read(assessments: [_row()]))..questionRows = [];
          final pending = Completer<void>();
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          await _tap(tester, 'assessment-add-a-1');
          await _fillManualQuestion(tester);
          await tester.enterText(
            find.byKey(const ValueKey('assessment-edit-explanation')),
            'My explanation',
          );
          repo.afterQuestionWrite = () {
            if (failedRead) {
              repo.wholeBankError = StateError('read unavailable');
            } else {
              repo.pendingBankRead = pending;
            }
          };
          await _tap(tester, 'assessment-edit-save');
          expect(find.byType(AlertDialog), findsNothing);
          expect(repo.writeCount, 1);
          expect(find.text('Min manuella fråga'), findsOneWidget);
          final creationId = repo.added!.single.creationId;
          expect(
            find.byKey(ValueKey('assessment-edit-$creationId')),
            findsOneWidget,
          );
          repo.wholeBankError = null;
          if (!failedRead) {
            pending.complete();
          }
          final container = ProviderScope.containerOf(
            tester.element(find.byType(StudioAssessmentWindow)),
          );
          container.invalidate(studioDraftBankProvider('a-1'));
          await tester.pumpAndSettle();
          expect(find.text('Min manuella fråga'), findsOneWidget);
          expect(repo.writeCount, 1);
        },
      );
    }

    testWidgets(
      'definite refusal keeps fields editable without recovery requirement',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]))
          ..writeError = const StudioAssessmentRefusal(
            statusCode: 422,
            code: 'question_invalid',
            detail: {'code': 'question_invalid'},
            message: 'Kontrollera frågans svarsalternativ.',
          );
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        final before = repo.bankReads.length;
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-prompt')),
          'Retained after refusal',
        );
        await _tap(tester, 'assessment-edit-save');
        expect(repo.bankReads.length, before + 1);
        expect(
          find.text('Kontrollera frågans svarsalternativ.'),
          findsOneWidget,
        );
        expect(
          tester
              .widget<TextButton>(
                find.byKey(const ValueKey('assessment-edit-save')),
              )
              .onPressed,
          isNotNull,
        );
        expect(
          find.byKey(const ValueKey('assessment-edit-refresh')),
          findsNothing,
        );
        repo.writeError = null;
        await _tap(tester, 'assessment-edit-save');
        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 2);
        expect(find.text('Retained after refusal'), findsOneWidget);
      },
    );

    for (final transition in ['course', 'session']) {
      testWidgets(
        'unsaved editor stays copyable after $transition context change without writes',
        (tester) async {
          final repo = _Fake(_read(assessments: [_row()]))
            ..readsByCourse['c-2'] = _read(courseId: 'c-2');
          await tester.pumpWidget(_app(repo));
          await tester.pumpAndSettle();
          await _tap(tester, 'assessment-edit-q-1');
          await tester.enterText(
            find.byKey(const ValueKey('assessment-edit-prompt')),
            'Keep this text',
          );
          await tester.pumpWidget(
            _app(
              repo,
              courseId: transition == 'course' ? 'c-2' : 'c-1',
              session: AuthSessionScope.authenticated(
                userId: transition == 'session'
                    ? 'other-teacher'
                    : 'teacher-test',
                generation: 1,
              ),
            ),
          );
          await tester.pumpAndSettle();
          final prompt = tester.widget<TextField>(
            find.byKey(const ValueKey('assessment-edit-prompt')),
          );
          expect(prompt.controller!.text, 'Keep this text');
          expect(prompt.readOnly, isTrue);
          expect(prompt.enableInteractiveSelection, isNot(false));
          expect(
            tester
                .widget<TextButton>(
                  find.byKey(const ValueKey('assessment-edit-save')),
                )
                .onPressed,
            isNull,
          );
          expect(repo.writeCount, 0);
          expect(tester.takeException(), isNull);
        },
      );
    }

    testWidgets(
      'lost write response keeps authored text and authoritative read prevents another write',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]))
          ..writeError = StateError('lost response')
          ..commitOnError = true;
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        final prompt = find.byKey(const ValueKey('assessment-edit-prompt'));
        await tester.enterText(prompt, 'Retained authored text');
        final save = find.byKey(const ValueKey('assessment-edit-save'));
        await tester.ensureVisible(save);
        await tester.tap(save);
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 1);
        expect(find.text('Retained authored text'), findsOneWidget);
        expect(
          find.byKey(const ValueKey('assessment-edit-refresh')),
          findsNothing,
        );
      },
    );

    testWidgets(
      'cancelling or tapping the barrier never submits authored text',
      (tester) async {
        final repo = _Fake(_read(assessments: [_row()]));
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-1');
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-prompt')),
          'Cancelled text',
        );
        await tester.tapAt(const Offset(2, 2));
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(repo.writeCount, 0);
        final cancel = find.widgetWithText(TextButton, 'Avbryt');
        await tester.ensureVisible(cancel);
        await tester.tap(cancel);
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 0);
      },
    );

    testWidgets('teacher creates a manual question in an empty bank', (
      tester,
    ) async {
      for (final lostResponse in [false, true]) {
        final repo = _Fake(_read(assessments: [_row()]))..questionRows = [];
        if (lostResponse) {
          repo.writeError = StateError('lost response');
          repo.commitOnError = true;
        }
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-add-a-1');
        expect(find.byType(AlertDialog), findsOneWidget);
        await _fillManualQuestion(tester);
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-explanation')),
          'Läs om källblocket för att förstå svaret.',
        );
        await tester.pump();
        final save = find.byKey(const ValueKey('assessment-edit-save'));
        expect(tester.widget<TextButton>(save).onPressed, isNotNull);
        await tester.ensureVisible(save);
        await tester.tap(save);
        await tester.pumpAndSettle();
        expect(repo.writeCount, 1);
        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 1);
        expect(repo.questionRows.length, 1);
        final request = repo.added!.single.toJson();
        expect(request['position'], 1);
        expect(request.containsKey('id'), isFalse);
        expect(request['source_block_ref'], isEmpty);
        expect(request['kind'], 'single');
        expect(request['correct'], [0]);
        expect(request['prompt'], 'Min manuella fråga');
        expect(
          request['explanation'],
          'Läs om källblocket för att förstå svaret.',
        );
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpAndSettle();
      }
    });

    testWidgets(
      'manual addition from an earlier step uses the whole bank positions',
      (tester) async {
        final repo = _filteredManualBank();
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        expect(repo.bankReads, ['bank:d-1:c-1']);
        expect(find.text('Fråga från ett senare steg'), findsNothing);

        await _tap(tester, 'assessment-add-d-1');
        expect(repo.bankReads.last, 'editor:d-1');
        await _fillManualQuestion(tester);
        await _tap(tester, 'assessment-edit-save');

        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.added!.single.position, 61);
        expect(repo.added!.single.sourceBlockRef, isEmpty);
        expect(repo.writeCount, 1);
        expect(repo.questionRows.map((row) => row['position']), [1, 60, 61]);
        expect(repo.bankReads.last, 'bank:d-1:c-1');
      },
    );

    testWidgets(
      'manual addition retries after a concurrent insert using the refreshed whole bank',
      (tester) async {
        final repo = _filteredManualBank();
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-add-d-1');
        await _fillManualQuestion(tester);
        repo.questionRows.add(
          _question(id: 'q-concurrent', prompt: 'En annan lärares fråga')
            ..['position'] = 61
            ..['source_block_ref'] = {'lesson_id': 'l-other', 'block': 0},
        );
        repo.writeError = const StudioAssessmentRefusal(
          code: 'question_position_conflict',
          statusCode: 409,
          detail: {'code': 'question_position_conflict'},
          message: 'Hämta det senaste läget innan du försöker igen.',
        );
        await _tap(tester, 'assessment-edit-save');
        expect(repo.added!.single.position, 62);
        expect(repo.questionRows, hasLength(3));
        final save = find.byKey(const ValueKey('assessment-edit-save'));
        expect(tester.widget<TextButton>(save).onPressed, isNotNull);

        repo.writeError = null;
        expect(repo.bankReads.last, 'editor:d-1');
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(tester.widget<TextButton>(save).onPressed, isNotNull);
        expect(
          tester
              .widget<TextField>(
                find.byKey(const ValueKey('assessment-edit-prompt')),
              )
              .controller!
              .text,
          'Min manuella fråga',
        );
        await _tap(tester, 'assessment-edit-save');

        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.added!.single.position, 62);
        expect(repo.writeCount, 2);
        expect(repo.questionRows.map((row) => row['position']), [
          1,
          60,
          61,
          62,
        ]);
      },
    );

    testWidgets(
      'manual addition with a lost response reads the whole bank before allowing another write',
      (tester) async {
        final repo = _filteredManualBank()
          ..writeError = StateError('lost response')
          ..commitOnError = true;
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-add-d-1');
        await _fillManualQuestion(tester);
        repo.afterQuestionWrite = () =>
            repo.wholeBankError = StateError('read unavailable');
        await _tap(tester, 'assessment-edit-save');
        expect(repo.questionRows, hasLength(3));
        expect(repo.added!.single.position, 61);
        final save = find.byKey(const ValueKey('assessment-edit-save'));
        expect(tester.widget<TextButton>(save).onPressed, isNotNull);

        repo.wholeBankError = StateError('read unavailable');
        await _tap(tester, 'assessment-edit-save');
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(tester.widget<TextButton>(save).onPressed, isNotNull);
        expect(repo.writeCount, 1);
        repo.wholeBankError = null;
        await _tap(tester, 'assessment-edit-save');

        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 1);
        expect(repo.questionRows, hasLength(3));
        expect(
          repo.bankReads.where((read) => read == 'editor:d-1'),
          hasLength(5),
        );
      },
    );

    testWidgets(
      'manual addition stops when the whole bank cannot be read and can be reopened',
      (tester) async {
        final repo = _filteredManualBank()
          ..wholeBankError = StateError('read unavailable');
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-add-d-1');

        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 0);
        expect(repo.bankReads.last, 'editor:d-1');
        expect(
          find.text(_texts['assessment.studio.load_failed']!),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
        repo.wholeBankError = null;
        await _tap(tester, 'assessment-add-d-1');
        await _fillManualQuestion(tester);
        await _tap(tester, 'assessment-edit-save');

        expect(repo.writeCount, 1);
        expect(repo.added!.single.position, 61);
        expect(find.byType(AlertDialog), findsNothing);
      },
    );

    testWidgets(
      'manual addition refreshes the window when the whole bank no longer has a draft',
      (tester) async {
        final repo = _filteredManualBank();
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        final readsBefore = repo.courseReads;
        expect(
          find.byKey(const ValueKey('assessment-share-review')),
          findsOneWidget,
        );
        repo.read = _read(familyShare: _share());
        repo.wholeBankError = const StudioAssessmentRefusal(
          code: 'no_draft',
          detail: {'code': 'no_draft'},
          message: 'Det finns inget utkast att granska.',
        );
        await _tap(tester, 'assessment-add-d-1');

        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.writeCount, 0);
        expect(repo.courseReads, greaterThan(readsBefore));
        expect(
          find.byKey(const ValueKey('assessment-share-review')),
          findsNothing,
        );
        expect(find.byKey(const ValueKey('assessment-add-d-1')), findsNothing);
      },
    );

    testWidgets(
      'editing a filtered question preserves its real position after recovery',
      (tester) async {
        final repo = _filteredManualBank();
        repo.questionRows.first['position'] = 37;
        repo.writeError = StateError('write refused');
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-edit-q-first');
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-prompt')),
          'Ändrad fråga',
        );
        await _tap(tester, 'assessment-edit-save');
        expect(repo.edited!.position, 37);
        repo.writeError = null;
        expect(repo.bankReads.last, 'editor:d-1');
        await _tap(tester, 'assessment-edit-save');

        expect(find.byType(AlertDialog), findsNothing);
        expect(repo.edited!.position, 37);
        expect(repo.questionRows.map((row) => row['position']), [37, 60]);
        expect(repo.bankReads, isNot(contains('bank:d-1:-')));
      },
    );

    testWidgets(
      'boolean subtest can be read and edited without stringifying values',
      (tester) async {
        final question = _question()
          ..['kind'] = 'boolean'
          ..['options'] = [true, false];
        (question['presentation'] as Map)['label'] = 'Sant eller falskt';
        final repo = _Fake(_read(assessments: [_row()]))
          ..questionRows = [question];
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        expect(find.text('true'), findsNothing);
        expect(find.text('false'), findsNothing);
        await _tap(tester, 'assessment-edit-q-1');
        await tester.enterText(
          find.byKey(const ValueKey('assessment-edit-prompt')),
          'Ändrat sant/falskt',
        );
        final save = find.byKey(const ValueKey('assessment-edit-save'));
        await tester.ensureVisible(save);
        await tester.tap(save);
        await tester.pumpAndSettle();
        expect(repo.edited!.toJson()['options'], [true, false]);
        expect(repo.edited!.toJson()['position'], question['position']);
        expect(repo.edited!.toJson()['correct'], [0]);
        expect(repo.edited!.toJson()['source_block_ref'], <String, Object?>{});
      },
    );

    testWidgets('studio renders backend prose without composing local facts', (
      tester,
    ) async {
      await tester.pumpWidget(_app(_Fake(_read(assessments: [_row()]))));
      await tester.pumpAndSettle();
      expect(
        find.text('Serverns bankstatus utan lokal räkning'),
        findsOneWidget,
      );
      expect(find.text('Delprov efter kursen'), findsOneWidget);
      expect(find.text('Serverns granskningsrubrik'), findsOneWidget);
      expect(find.text('Serverns publiceringsfakta.'), findsOneWidget);
      expect(find.text('Källa: Serverns Solen, 2'), findsOneWidget);
      expect(find.text('Frågeförslag · 1 st'), findsNothing);
    });

    testWidgets(
      'first fetch failure has catalog recovery and retries the read',
      (tester) async {
        final repository = _Fake(_read(assessments: [_row()]))
          ..loadError = StateError('raw-load-code');
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(
          find.text(_texts['assessment.studio.load_failed']!),
          findsOneWidget,
        );
        expect(find.textContaining('raw-load-code'), findsNothing);
        repository.loadError = null;
        await tester.tap(find.text('Försök igen'));
        await tester.pumpAndSettle();
        expect(
          find.text('Serverns bankstatus utan lokal räkning'),
          findsOneWidget,
        );
      },
    );

    testWidgets(
      'uncertain publish uses neutral catalog error without false success',
      (tester) async {
        final repository = _Fake(_read(assessments: [_row()]))
          ..publishError = StateError('raw-publish-code');
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        await _tap(tester, 'assessment-publish-cta-a-1');
        expect(
          find.text(_texts['assessment.studio.save_failed']!),
          findsOneWidget,
        );
        expect(find.text('Publicerad'), findsNothing);
        expect(find.textContaining('raw-publish-code'), findsNothing);
        expect(
          repository.calls.where((call) => call == 'publish:a-1'),
          hasLength(1),
        );
      },
    );

    testWidgets(
      'the publish button is disabled with the backend reason in every refusal case',
      (tester) async {
        const cases = <String, String>{
          'bank_too_small':
              'Banken är för liten: minst 25 frågor krävs för 5 serverade.',
          'unapproved': 'Frågor som saknar ditt godkännande: 1.',
          'empty_lesson': 'Lektionen Solen saknar innehåll.',
          'operator_approval': 'Diplomprovet väntar på Avelis godkännande.',
          'qa_confirmation':
              'Bekräfta att kursen innehåller kvalitetsförsäkran.',
          'subtest_missing': _subtestMissing,
          'unknown_reason': 'Serverns färdiga vägransmeddelande.',
        };
        for (final entry in cases.entries) {
          await tester.pumpWidget(
            _app(
              _Fake(
                _read(
                  assessments: [
                    _row(refusals: [_refusal(entry.key, entry.value)]),
                  ],
                ),
              ),
              contrastHost: true,
            ),
          );
          await tester.pumpAndSettle();
          final cta = find.byKey(
            const ValueKey<String>('assessment-publish-cta-a-1'),
          );
          expect(
            tester.widget<FilledButton>(cta).onPressed,
            isNull,
            reason: entry.key,
          );
          expect(find.text(entry.value), findsOneWidget, reason: entry.key);
          final refusal = tester.widget<Text>(find.text(entry.value));
          expect(refusal.style!.color, Colors.black, reason: entry.key);
        }
        final repository = _Fake(_read(assessments: [_row()]));
        await tester.pumpWidget(_app(repository, contrastHost: true));
        await tester.pumpAndSettle();
        expect(find.text('Publicera version 1'), findsOneWidget);
        await _tap(tester, 'assessment-publish-cta-a-1');
        expect(repository.calls, contains('publish:a-1'));
      },
    );

    testWidgets('Regenerate and discard invoke the correct routes and display the key', (
      tester,
    ) async {
      final repository = _Fake(_read(assessments: [_row()]));
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(find.text('Vad betyder Solen?'), findsOneWidget);
      expect(find.text('Källa: Serverns Solen, 2'), findsOneWidget);
      await _tap(tester, 'assessment-regenerate-q-1');
      await _tap(tester, 'assessment-reject-q-1');
      await tester.tap(_dialogAccept('assessment-reject-q-1'));
      await tester.pumpAndSettle();
      expect(repository.calls, <String>['regenerate:q-1', 'reject:q-1']);
    });

    testWidgets(
      'the title waits for approval until the backend says approved, the '
      'account signature is read-only and the checkbox sends the confirmation once',
      (tester) async {
        _tall(tester);
        final repository = _Fake(
          _read(family: _family(last: true), drawOptions: _drawOptions()),
        );
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(find.byKey(const ValueKey('credential-signature-field')), findsNothing);
        await tester.ensureVisible(
          find.byKey(const ValueKey<String>('credential-title-field')),
        );
        await tester.enterText(
          find.byKey(const ValueKey<String>('credential-title-field')),
          'Änglahealer',
        );
        await tester.pump();
        await _tap(tester, 'credential-title-submit');
        expect(repository.definitions, hasLength(1));
        expect(
          repository.definitions.single.toJson().containsKey('examiner_signature_name'),
          isFalse,
        );
        expect(
          repository.definitions.single.qualityAssuranceConfirmed,
          isFalse,
        );
        expect(find.byKey(const ValueKey('credential-signature-field')), findsNothing);
        expect(find.byKey(const ValueKey('credential-signature-text')), findsOneWidget);
        expect(find.text('Demo Lindqvist'), findsOneWidget);
        expect(find.text('Väntar på godkännande'), findsOneWidget);

        await _tap(tester, 'credential-qa-checkbox');
        expect(repository.definitions, hasLength(2));
        expect(repository.definitions.last.qualityAssuranceConfirmed, isTrue);
        final checkbox = find.byKey(
          const ValueKey<String>('credential-qa-checkbox'),
        );
        expect(tester.widget<CheckboxListTile>(checkbox).onChanged, isNull);

        repository.definition = _definition(approved: true, qa: true);
        await tester.pumpWidget(const SizedBox());
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        expect(find.text('Godkänd'), findsOneWidget);
        expect(
          find.byKey(const ValueKey<String>('credential-title-field')),
          findsNothing,
        );
      },
    );
  });

  group(
    'refusal codes reach the teacher as the catalog sentence (DCTA02 §7)',
    () {
      for (final refusalCase in _refusalCases) {
        testWidgets(
          '${refusalCase.code} is shown as its server sentence, never as the code',
          (tester) async {
            final refusal = StudioAssessmentRefusal(
              code: refusalCase.code,
              detail: {
                'code': refusalCase.code,
                'facts': const <String, Object?>{},
              },
              message: refusalCase.message,
            );
            final repository = refusalCase.subject(refusal);
            await tester.pumpWidget(_app(repository));
            await tester.pumpAndSettle();
            await refusalCase.act(tester);
            expect(find.text(refusalCase.message), findsOneWidget);
            expect(find.textContaining(refusalCase.code), findsNothing);
            expect(
              find.text(_texts['assessment.studio.save_failed']!),
              findsNothing,
            );
          },
        );
      }
    },
  );
}

Object _readHttpError(int status) => AppFailure.from(
  DioException(
    requestOptions: RequestOptions(path: '/synthetic-assessment-read'),
    response: Response(
      statusCode: status,
      requestOptions: RequestOptions(path: '/synthetic-assessment-read'),
    ),
    type: DioExceptionType.badResponse,
  ),
);

class _RecoveryFake extends _Fake {
  _RecoveryFake() : super(_read(assessments: [_row()])) {
    runReads = [_run(status: 'running', statusText: _running)];
  }
  final starts = <String, int>{};
  final inFlight = <String, int>{};
  final maxInFlight = <String, int>{};
  final gates = <String, Completer<void>>{};
  final failures = <String, List<Object>>{};
  final bankVersions = <String, int>{};
  final observedRunIds = <String>[];
  Object? generationError;
  void Function()? accepted;
  Future<T> observed<T>(
    String key,
    Future<T> Function() act, {
    String? identity,
  }) async {
    final identityKey = identity ?? key;
    starts[key] = (starts[key] ?? 0) + 1;
    inFlight[identityKey] = (inFlight[identityKey] ?? 0) + 1;
    if ((inFlight[identityKey] ?? 0) > (maxInFlight[identityKey] ?? 0)) {
      maxInFlight[identityKey] = inFlight[identityKey]!;
    }
    try {
      final response = act();
      await gates[key]?.future;
      final errors = failures[key];
      if (errors != null && errors.isNotEmpty) {
        await response;
        throw errors.removeAt(0);
      }
      return await response;
    } finally {
      inFlight[identityKey] = inFlight[identityKey]! - 1;
    }
  }

  @override
  Future<StudioCourseAssessmentsPayload> fetchCourseAssessments(String id) =>
      observed(
        'course',
        () => super.fetchCourseAssessments(id),
        identity: 'course:$id',
      );
  @override
  Future<StudioGenerationRun> fetchGenerationRun(String id) {
    observedRunIds.add(id);
    return observed('run', () => super.fetchGenerationRun(id));
  }

  @override
  Future<StudioDraftBankPayload> fetchDraftQuestions(
    String id, {
    String? courseId,
  }) => observed('bank:$id:${courseId ?? '-'}', () {
    final previous = bankVersion;
    bankVersion = bankVersions[id] ?? previous;
    final response = super.fetchDraftQuestions(id, courseId: courseId);
    bankVersion = previous;
    return response;
  });
  @override
  Future<StudioGenerationRunReceipt> requestGenerationRun(String id) async {
    final receipt = await super.requestGenerationRun(id);
    accepted?.call();
    if (generationError case final error?) throw error;
    return receipt;
  }

  void finish({List<Map<String, Object?>>? rows}) {
    final done = _run(
      status: 'completed',
      statusText: _completed,
      unapproved: 9,
    );
    runReads = [done];
    read = _read(
      assessments: rows ?? [_row()],
      generation: _generation(latestRun: done),
    );
  }
}

Future<void> _recoveryStart(
  WidgetTester tester,
  _RecoveryFake repo, {
  Object? catalogError,
}) async {
  _tall(tester);
  await tester.pumpWidget(_app(repo, catalogError: catalogError));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const ValueKey('assessment-generate')));
  await _frames(tester);
}

Future<void> _recoveryAdvance(WidgetTester tester, Duration duration) async {
  await tester.pump(duration);
  await tester.pump();
  await tester.pump();
}

Future<void> _recoveryClick(WidgetTester tester) async {
  final state = find
      .byWidgetPredicate(
        (widget) => widget is StudioAsyncState && !widget.loading,
      )
      .first;
  expect(state, findsOneWidget);
  final button = find
      .descendant(
        of: state,
        matching: find.byWidgetPredicate(
          (widget) => widget is FilledButton || widget is IconButton,
        ),
      )
      .first;
  expect(button, findsOneWidget);
  await tester.ensureVisible(button);
  await tester.tap(button);
}

Future<void> _recoveryEnd(WidgetTester tester, _RecoveryFake repo) async {
  expect(repo.calls.where((v) => v.startsWith('run:')).length, 1);
  expect(repo.maxInFlight.values, everyElement(lessThanOrEqualTo(1)));
  await tester.pumpWidget(const SizedBox.shrink());
  final requests = Map<String, int>.from(repo.starts);
  await _recoveryAdvance(tester, const Duration(seconds: 40));
  expect(repo.starts, requests);
  expect(tester.takeException(), isNull);
}

void _dgrRecoveryTests() {
  group('DGR recovery', () {
    testWidgets('F10 shared refusal view retains its default without retry', (
      tester,
    ) async {
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            assessmentPresentationTextsProvider.overrideWith(
              (ref) async => SurfaceTextBundle.parse(
                _bundles(),
                bundleIds: const {'assessment.studio.v1'},
              ),
            ),
          ],
          child: MaterialApp(
            home: StudioAsyncState(
              loading: false,
              error: StudioAssessmentRefusal(
                code: 'read_forbidden',
                detail: const {},
                message: 'Serverns läsning nekades.',
              ),
              onRetry: () =>
                  fail('Default refusal must not add a retry action'),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Serverns läsning nekades.'), findsOneWidget);
      expect(find.byType(FilledButton), findsNothing);
      expect(find.byType(IconButton), findsNothing);
    });

    testWidgets('F01 healthy generation exposes new questions with one POST', (
      tester,
    ) async {
      final repo = _RecoveryFake();
      await _recoveryStart(tester, repo);
      final before = repo.courseReads;
      repo.questionRows = [_question(prompt: 'Nytt sparat frågeförslag')];
      repo.finish();
      await _recoveryAdvance(tester, const Duration(seconds: 3));
      await tester.pumpAndSettle();
      expect(repo.courseReads, greaterThan(before));
      expect(find.text(_completed), findsOneWidget);
      expect(find.text('Nytt sparat frågeförslag'), findsOneWidget);
      await _recoveryEnd(tester, repo);
    });

    testWidgets('F02 overview failure cannot disconnect terminal observation', (
      tester,
    ) async {
      final repo = _RecoveryFake();
      _tall(tester);
      await tester.pumpWidget(_app(repo));
      await tester.pumpAndSettle();
      repo.gates['course'] = Completer<void>();
      await tester.tap(find.byKey(const ValueKey('assessment-generate')));
      await _frames(tester);
      repo.failures['course'] = [_readHttpError(500)];
      repo.gates.remove('course')!.complete();
      await _frames(tester);
      expect(find.byIcon(Icons.cloud_off_outlined), findsOneWidget);
      repo.finish();
      await _recoveryAdvance(tester, const Duration(seconds: 3));
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
      expect(find.text(_completed), findsOneWidget);
      await _recoveryEnd(tester, repo);
    });

    testWidgets(
      'F03 terminal result reread retries without reverting to running',
      (tester) async {
        final repo = _RecoveryFake();
        await _recoveryStart(tester, repo);
        repo.finish();
        repo.failures['course'] = [_readHttpError(503)];
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        expect(find.byIcon(Icons.cloud_off_outlined), findsOneWidget);
        final runReads = repo.runFetches;
        await _recoveryAdvance(tester, const Duration(seconds: 1));
        await tester.pumpAndSettle();
        expect(repo.runFetches, runReads);
        expect(find.text(_completed), findsOneWidget);
        expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
        await _recoveryEnd(tester, repo);
      },
    );

    testWidgets(
      'F04 cached and repeated terminal values have one lifecycle owner',
      (tester) async {
        final repo = _RecoveryFake()..finish();
        _tall(tester);
        await tester.pumpWidget(_app(repo));
        await tester.pumpAndSettle();
        final container = ProviderScope.containerOf(
          tester.element(find.byType(StudioAssessmentWindow)),
        );
        final hold = container.listen(
          studioGenerationRunProvider('r-1'),
          (_, _) {},
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('assessment-generate')));
        await tester.pumpAndSettle();
        final courses = repo.courseReads;
        final runs = repo.runFetches;
        await _recoveryAdvance(tester, const Duration(seconds: 30));
        expect(repo.runFetches, runs);
        container.invalidate(studioGenerationRunProvider('r-1'));
        await tester.pumpAndSettle();
        expect(repo.courseReads, courses);
        expect(find.text(_completed), findsOneWidget);
        hold.close();
        await _recoveryEnd(tester, repo);
      },
    );

    testWidgets('F05 initial slow course read is joined on open', (
      tester,
    ) async {
      final repo = _RecoveryFake();
      _tall(tester);
      repo.gates['course'] = Completer<void>();
      await tester.pumpWidget(_app(repo));
      await _recoveryAdvance(tester, const Duration(seconds: 15));
      expect(repo.starts['course'], 1);
      repo.gates.remove('course')!.complete();
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('assessment-generate')));
      await _frames(tester);
      repo.finish();
      await _recoveryAdvance(tester, const Duration(seconds: 3));
      await tester.pumpAndSettle();
      await _recoveryEnd(tester, repo);
    });

    for (final resource in ['run', 'course', 'bank:a-1:-']) {
      testWidgets('F05 slow $resource is never overlapped or discarded', (
        tester,
      ) async {
        final repo = _RecoveryFake();
        if (resource == 'run') {
          repo.gates[resource] = Completer<void>();
          await _recoveryStart(tester, repo);
        } else {
          await _recoveryStart(tester, repo);
          repo.gates[resource] = Completer<void>();
          repo.finish();
          await _recoveryAdvance(tester, const Duration(seconds: 3));
        }
        final started = repo.starts[resource];
        await _recoveryAdvance(tester, const Duration(seconds: 15));
        expect(repo.starts[resource], started);
        if (find.byType(StudioAsyncState).evaluate().isNotEmpty) {
          tester
              .widget<StudioAsyncState>(find.byType(StudioAsyncState).first)
              .onRetry();
          tester
              .widget<StudioAsyncState>(find.byType(StudioAsyncState).first)
              .onRetry();
          await tester.pump();
          expect(repo.starts[resource], started);
        }
        repo.gates.remove(resource)!.complete();
        if (resource == 'run') {
          await _frames(tester);
          repo.finish();
          await _recoveryAdvance(tester, const Duration(seconds: 3));
        }
        await tester.pumpAndSettle();
        expect(find.text(_completed), findsOneWidget);
        await _recoveryEnd(tester, repo);
      });
    }

    testWidgets(
      'F06 four failed status reads stop; double retry resumes known run',
      (tester) async {
        final repo = _RecoveryFake()
          ..failures['run'] = List.filled(
            4,
            _readHttpError(500),
            growable: true,
          );
        await _recoveryStart(tester, repo);
        for (final seconds in [1, 3, 10]) {
          await _recoveryAdvance(tester, Duration(seconds: seconds));
        }
        expect(repo.runFetches, 4);
        await _recoveryAdvance(tester, const Duration(seconds: 60));
        expect(repo.runFetches, 4);
        repo.finish();
        await _recoveryClick(tester);
        await _recoveryClick(tester);
        await tester.pumpAndSettle();
        expect(repo.runFetches, 5);
        expect(find.text(_completed), findsOneWidget);
        await _recoveryEnd(tester, repo);
      },
    );

    for (final resource in ['course', 'bank:a-1:-']) {
      testWidgets(
        'F06 $resource budget and expedited double retry remain bounded',
        (tester) async {
          final repo = _RecoveryFake();
          await _recoveryStart(tester, repo);
          repo.failures[resource] = List.filled(
            4,
            _readHttpError(502),
            growable: true,
          );
          repo.finish();
          await _recoveryAdvance(tester, const Duration(seconds: 3));
          final first = repo.starts[resource]!;
          repo.gates[resource] = Completer<void>();
          await _recoveryClick(tester);
          await _recoveryClick(tester);
          repo.gates.remove(resource)!.complete();
          await tester.pump();
          await tester.pump();
          expect(repo.starts[resource], first + 1);
          await _recoveryAdvance(tester, const Duration(seconds: 3));
          await _recoveryAdvance(tester, const Duration(seconds: 10));
          expect(repo.starts[resource], first + 3);
          await _recoveryAdvance(tester, const Duration(seconds: 60));
          expect(repo.starts[resource], first + 3);
          repo.gates[resource] = Completer<void>();
          await _recoveryClick(tester);
          await _recoveryClick(tester);
          repo.gates.remove(resource)!.complete();
          await tester.pumpAndSettle();
          expect(repo.starts[resource], first + 4);
          expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
          await _recoveryEnd(tester, repo);
        },
      );
    }

    for (final transition in ['course', 'session', 'logout', 'dispose']) {
      for (final resource in ['run', 'course', 'bank:a-1:-']) {
        testWidgets(
          'F07 $transition ignores late $resource and cancels timers',
          (tester) async {
            final repo = _RecoveryFake();
            await _recoveryStart(tester, repo);
            repo.gates[resource] = Completer<void>();
            if (resource == 'run') {
              await _recoveryAdvance(tester, const Duration(seconds: 3));
            } else {
              repo.finish();
              await _recoveryAdvance(tester, const Duration(seconds: 3));
            }
            repo.read = _read();
            repo.readsByCourse['c-2'] = _read(courseId: 'c-2');
            if (transition == 'dispose') {
              await tester.pumpWidget(const SizedBox.shrink());
            } else {
              await tester.pumpWidget(
                _app(
                  repo,
                  courseId: transition == 'course' ? 'c-2' : 'c-1',
                  session: transition == 'logout'
                      ? const AuthSessionScope.anonymous()
                      : AuthSessionScope.authenticated(
                          userId: transition == 'session'
                              ? 'teacher-new'
                              : 'teacher-test',
                          generation: 1,
                        ),
                ),
              );
            }
            await tester.pump();
            repo.gates.remove(resource)!.complete();
            await tester.pumpAndSettle();
            final runs = repo.runFetches;
            await _recoveryAdvance(tester, const Duration(seconds: 40));
            expect(repo.runFetches, runs);
            expect(find.text(_completed), findsNothing);
            expect(tester.takeException(), isNull);
            await _recoveryEnd(tester, repo);
          },
        );
      }
    }

    testWidgets('F07 auth failure leaves a visible manual retry', (
      tester,
    ) async {
      final repo = _RecoveryFake();
      await _recoveryStart(tester, repo);
      repo.failures['course'] = [_readHttpError(403)];
      await tester.pumpWidget(
        _app(
          repo,
          session: const AuthSessionScope.authenticated(
            userId: 'teacher-new',
            generation: 2,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byType(CircularProgressIndicator), findsNothing);
      expect(find.text('Vad betyder Solen?'), findsNothing);
      final before = repo.courseReads;
      await _recoveryAdvance(tester, const Duration(seconds: 60));
      expect(repo.courseReads, before);
      await _recoveryClick(tester);
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
      await _recoveryEnd(tester, repo);
    });

    testWidgets('F07 course switch during auth read can finish new identity', (
      tester,
    ) async {
      final repo = _RecoveryFake();
      await _recoveryStart(tester, repo);
      repo.gates['course'] = Completer<void>();
      const session = AuthSessionScope.authenticated(
        userId: 'teacher-new',
        generation: 2,
      );
      await tester.pumpWidget(_app(repo, session: session));
      await tester.pump();
      repo.readsByCourse['c-2'] = _read(courseId: 'c-2');
      await tester.pumpWidget(_app(repo, courseId: 'c-2', session: session));
      await tester.pump();
      repo.gates.remove('course')!.complete();
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
      expect(find.byKey(const ValueKey('assessment-window')), findsOneWidget);
      await _recoveryEnd(tester, repo);
    });

    testWidgets(
      'F08 newer version retires recovery while old bank is pending',
      (tester) async {
        final repo = _RecoveryFake();
        await _recoveryStart(tester, repo);
        repo.gates['bank:a-1:-'] = Completer<void>();
        repo.finish();
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        final container = ProviderScope.containerOf(
          tester.element(find.byType(StudioAssessmentWindow)),
        );
        repo.bankVersion = 2;
        repo.finish(rows: [_row(published: true)]);
        repo.questionRows = [_question(prompt: 'Nya versionens fråga')];
        container.invalidate(studioCourseAssessmentsProvider('c-1'));
        await _recoveryAdvance(tester, Duration.zero);
        repo.gates.remove('bank:a-1:-')!.complete();
        await tester.pumpAndSettle();
        expect(find.text('Nya versionens fråga'), findsOneWidget);
        expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
        final question = tester.widget<StudioDraftBankReview>(
          find.byType(StudioDraftBankReview).first,
        );
        expect(question.busy, isFalse);
        await _recoveryEnd(tester, repo);
      },
    );

    testWidgets(
      'F08 inconsistent bank version stops automatic reconciliation',
      (tester) async {
        final repo = _RecoveryFake();
        await _recoveryStart(tester, repo);
        repo.bankVersion = 2;
        repo.finish();
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        await tester.pumpAndSettle();
        final reads = Map<String, int>.from(repo.starts);
        await _recoveryAdvance(tester, const Duration(seconds: 60));
        expect(repo.starts, reads);
        expect(find.byIcon(Icons.cloud_off_outlined), findsOneWidget);
        repo.finish(rows: [_row(published: true)]);
        await _recoveryClick(tester);
        await tester.pumpAndSettle();
        expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
        await _recoveryEnd(tester, repo);
      },
    );

    testWidgets(
      'F06 another bank version race preserves budgets and successful reads',
      (tester) async {
        final repo = _RecoveryFake();
        repo.read = _read(
          assessments: [
            _row(),
            _row(id: 'a-2'),
            _row(id: 'a-3'),
          ],
        );
        await _recoveryStart(tester, repo);
        repo.failures['bank:a-1:-'] = List.filled(
          4,
          _readHttpError(500),
          growable: true,
        );
        repo.gates['bank:a-2:-'] = Completer<void>();
        repo.bankVersions['a-2'] = 2;
        final before = repo.starts['bank:a-1:-']!;
        repo.finish(
          rows: [
            _row(),
            _row(id: 'a-2'),
            _row(id: 'a-3'),
          ],
        );
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        await _recoveryAdvance(tester, const Duration(seconds: 1));
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        expect(repo.starts['bank:a-1:-'], before + 3);
        final successful = repo.starts['bank:a-3:-'];
        repo.finish(
          rows: [
            _row(),
            _row(id: 'a-2', published: true),
            _row(id: 'a-3'),
          ],
        );
        repo.gates.remove('bank:a-2:-')!.complete();
        await _recoveryAdvance(tester, Duration.zero);
        await _recoveryAdvance(tester, const Duration(seconds: 10));
        await _recoveryAdvance(tester, const Duration(seconds: 60));
        expect(repo.starts['bank:a-1:-'], before + 4);
        expect(repo.starts['bank:a-3:-'], successful);
        await _recoveryClick(tester);
        await tester.pumpAndSettle();
        expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
        await _recoveryEnd(tester, repo);
      },
    );

    for (final state in ['published', 'deleted', 'replaced', 'new']) {
      testWidgets('F08 fresh course chooses $state draft targets', (
        tester,
      ) async {
        final repo = _RecoveryFake();
        await _recoveryStart(tester, repo);
        final before = List<String>.from(repo.bankReads);
        final rows = switch (state) {
          'published' => [_row(draft: false, published: true)],
          'deleted' => <Map<String, Object?>>[],
          'replaced' => [_row(published: true)],
          _ => [_row(), _row(id: 'a-new')],
        };
        if (state == 'replaced') repo.bankVersion = 2;
        repo.finish(rows: rows);
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        await tester.pumpAndSettle();
        final fresh = repo.bankReads.skip(before.length).toList();
        if (state == 'published' || state == 'deleted') expect(fresh, isEmpty);
        if (state == 'replaced') expect(fresh, contains('bank:a-1:-'));
        if (state == 'new') expect(fresh, contains('bank:a-new:-'));
        expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
        await _recoveryEnd(tester, repo);
      });
    }

    testWidgets(
      'F09 closing and reopening the active window resumes the same run',
      (tester) async {
        _tall(tester);
        final repo = _RecoveryFake();
        repo.accepted = () {
          final active = _run(status: 'running', statusText: _running);
          repo.read = _read(
            assessments: [_row()],
            generation: _generation(
              canGenerate: false,
              activeRun: active,
              latestRun: active,
            ),
          );
        };
        final router = _router();
        addTearDown(router.dispose);
        await tester.pumpWidget(_routed(repo, router));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('assessment-window-open')));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('assessment-generate')));
        await _frames(tester);
        expect(repo.observedRunIds, isNotEmpty);
        expect(repo.observedRunIds.toSet(), {'r-1'});

        await tester.tap(_headerBackButton());
        await tester.pumpAndSettle();
        expect(router.state.uri.path, '/editor');
        expect(find.byType(StudioAssessmentWindow), findsNothing);
        final closedRuns = repo.runFetches;
        await _recoveryAdvance(tester, const Duration(seconds: 15));
        expect(repo.runFetches, closedRuns);

        final beforeReopen = repo.courseReads;
        await tester.tap(find.byKey(const ValueKey('assessment-window-open')));
        await _frames(tester);
        expect(router.state.uri.path, RoutePath.studioDiplomering);
        expect(router.state.uri.queryParameters['kurs'], 'c-1');
        expect(repo.courseReads, greaterThan(beforeReopen));
        expect(repo.runFetches, greaterThan(closedRuns));
        expect(repo.observedRunIds.toSet(), {'r-1'});
        expect(find.text(_running), findsOneWidget);

        repo.questionRows = [
          _question(prompt: 'Sparad medan fönstret var stängt'),
        ];
        repo.finish();
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        await tester.pumpAndSettle();
        expect(find.text(_completed), findsOneWidget);
        expect(find.text('Sparad medan fönstret var stängt'), findsOneWidget);
        await _recoveryEnd(tester, repo);
      },
    );

    testWidgets(
      'F09 lost generation receipt reconciles the committed run without POST retry',
      (tester) async {
        final repo = _RecoveryFake();
        repo.generationError = _readHttpError(503);
        repo.accepted = () {
          final run = _run(status: 'running', statusText: _running);
          repo.read = _read(
            assessments: [_row()],
            generation: _generation(
              canGenerate: false,
              activeRun: run,
              latestRun: run,
            ),
          );
        };
        await _recoveryStart(tester, repo);
        expect(repo.runFetches, greaterThan(0));
        repo.finish();
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        await tester.pumpAndSettle();
        expect(find.text(_completed), findsOneWidget);
        await _recoveryEnd(tester, repo);
      },
    );

    testWidgets(
      'F10 catalog bootstrap failure keeps icon retry without local text',
      (tester) async {
        final repo = _RecoveryFake();
        await _recoveryStart(
          tester,
          repo,
          catalogError: StateError('synthetic catalog unavailable'),
        );
        repo.finish();
        repo.failures['course'] = [_readHttpError(403)];
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('assessment-neutral-retry')),
          findsOneWidget,
        );
        expect(
          find.text(_texts[StudioAssessmentTextIds.loadFailed]!),
          findsNothing,
        );
        final reads = repo.courseReads;
        await _recoveryAdvance(tester, const Duration(seconds: 60));
        expect(repo.courseReads, reads);
        await tester.pumpWidget(_app(repo));
        await _recoveryClick(tester);
        await tester.pumpAndSettle();
        expect(find.text(_completed), findsOneWidget);
        await _recoveryEnd(tester, repo);
      },
    );

    final transient = <String, Object>{
      for (final code in [500, 502, 503, 504])
        'http$code': _readHttpError(code),
      'timeout': AppFailure.from(TimeoutException('synthetic')),
      for (final type in [
        DioExceptionType.connectionTimeout,
        DioExceptionType.receiveTimeout,
        DioExceptionType.sendTimeout,
        DioExceptionType.connectionError,
      ])
        type.name: AppFailure.from(
          DioException(
            requestOptions: RequestOptions(path: '/synthetic'),
            type: type,
          ),
        ),
    };
    for (final entry in transient.entries) {
      testWidgets('F10 ${entry.key} admits bounded status recovery', (
        tester,
      ) async {
        final repo = _RecoveryFake()..failures['run'] = [entry.value];
        await _recoveryStart(tester, repo);
        repo.finish();
        await _recoveryAdvance(tester, const Duration(seconds: 1));
        await _recoveryAdvance(tester, const Duration(seconds: 3));
        await tester.pumpAndSettle();
        expect(find.text(_completed), findsOneWidget);
        await _recoveryEnd(tester, repo);
      });
    }

    for (final resource in ['course', 'bank:a-1:-']) {
      testWidgets(
        'F10 structured $resource refusal offers manual recovery only',
        (tester) async {
          final repo = _RecoveryFake();
          await _recoveryStart(tester, repo);
          repo.failures[resource] = [
            StudioAssessmentRefusal(
              code: 'read_forbidden',
              detail: const {
                'code': 'read_forbidden',
                'facts': <String, Object?>{},
              },
              message: 'Serverns läsning nekades.',
            ),
          ];
          repo.finish();
          await _recoveryAdvance(tester, const Duration(seconds: 3));
          expect(find.text('Serverns läsning nekades.'), findsOneWidget);
          final before = repo.starts[resource];
          await _recoveryAdvance(tester, const Duration(seconds: 60));
          expect(repo.starts[resource], before);
          await _recoveryClick(tester);
          await tester.pumpAndSettle();
          expect(find.text('Serverns läsning nekades.'), findsNothing);
          await _recoveryEnd(tester, repo);
        },
      );
    }

    final permanent = <String, Object>{
      'structured_not_found': StudioAssessmentRefusal(
        code: 'generation_run_not_found',
        detail: const {
          'code': 'generation_run_not_found',
          'facts': <String, Object?>{},
        },
        message: 'Serverns körning saknas.',
      ),
      for (final code in [401, 403, 404, 408, 409, 429])
        'http$code': _readHttpError(code),
      'parsing': StateError('synthetic invalid payload'),
      'configuration': ConfigurationFailure(message: 'synthetic'),
      'network_without_cause': NetworkFailure(message: 'synthetic'),
      for (final type in [
        DioExceptionType.cancel,
        DioExceptionType.badCertificate,
        DioExceptionType.unknown,
      ])
        type.name: AppFailure.from(
          DioException(
            requestOptions: RequestOptions(path: '/synthetic'),
            type: type,
          ),
        ),
    };
    for (final entry in permanent.entries) {
      testWidgets('F10 ${entry.key} cannot enter automatic status retry', (
        tester,
      ) async {
        final repo = _RecoveryFake()..failures['run'] = [entry.value];
        await _recoveryStart(tester, repo);
        await _recoveryAdvance(tester, const Duration(seconds: 60));
        expect(repo.runFetches, 1);
        repo.finish();
        await _recoveryClick(tester);
        await tester.pumpAndSettle();
        expect(find.text(_completed), findsOneWidget);
        await _recoveryEnd(tester, repo);
      });
    }
  });
}
