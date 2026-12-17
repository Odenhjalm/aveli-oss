import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/application/studio_diploma_requirements_provider.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_diploma_requirements.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_window_page.dart';
import 'package:aveli/features/studio/presentation/studio_diploma_requirements_panel.dart';

final fixture =
    jsonDecode(
          File(
            'test/features/studio/m02_backend_fixture.json',
          ).readAsStringSync(),
        )
        as Map<String, dynamic>;
final bundles = fixture['text_bundles'] as List;
final text = SurfaceTextBundle.parseRequired(
  bundles,
  bundleIds: const {'assessment.studio.v1', 'practice.material.v1'},
);
String t(String key) => text.text(key);
String rt(String key) => t('assessment.studio.requirements.$key');
String mt(String key) => t('practice.material.$key');
Map<String, Object?> option(String ref, String label) => {
  'ref': ref,
  'presentation': {'label': label},
};

Map<String, Object?> catalog(
  String family, {
  bool empty = false,
  bool registered = false,
}) => {
  'pdf_template_options': [
    if (registered) option('pdf-$family', 'PDF för $family'),
  ],
  'reflection_template_options': [
    if (!empty) option('template-$family', 'Reflektionsmall för $family'),
  ],
  'registration_actions': [
    {
      'kind': 'register_pdf_template',
      'target': {'course_family_id': family},
      'presentation': {'label': mt('register.action')},
    },
  ],
};

Map<String, Object?> version(
  String family,
  String ref, {
  bool draft = true,
  bool legacy = false,
  String method = 'Familjens metod',
  bool pdf = false,
}) => {
  if (draft) 'revision': ref else 'requirements_version_ref': ref,
  if (!draft) 'practice_content_ref': ref,
  'requirements': <Map<String, Object?>>[
    {
      'requirement_type': 'subtests',
      'presentation': {'title': rt('row.subtests')},
    },
    {
      'requirement_type': 'final_exam',
      'presentation': {'title': rt('row.final_exam')},
    },
    {
      'requirement_type': 'practice',
      'qualification_policy': {
        'kind': legacy
            ? 'legacy_recipient_count_v1'
            : 'qualified_recipients_or_teacher_v1',
        if (legacy) 'minimum_unique_recipients': 7,
      },
      'required_duration_minutes': 45,
      'method_text': method,
      'pdf_template_refs': [if (pdf) 'pdf-$family'],
      'reflection_template_ref': 'template-$family',
      'presentation': {
        'title': rt('row.practice'),
        'qualification_policy_body': legacy
            ? rt('qualification_policy_legacy').replaceAll('{krav}', '7')
            : rt('qualification_policy_qualified'),
      },
    },
  ],
  'reference_presentation': {
    'pdf_templates': [if (pdf) option('pdf-$family', 'PDF för $family')],
    'reflection_template': option(
      'template-$family',
      'Reflektionsmall för $family',
    ),
  },
};

Map<String, Object?> read(
  String family, {
  Map<String, Object?>? draft,
  Map<String, Object?>? published,
  bool empty = false,
  bool registered = false,
  bool actions = true,
}) => {
  'course_family_id': family,
  'draft': draft,
  'published': published,
  'actions': [
    if (actions)
      {
        'kind': 'save_requirements_draft',
        'target': {'course_family_id': family},
        'presentation': {'label': rt('save')},
      },
    if (actions && draft != null)
      {
        'kind': 'publish_requirements',
        'target': {
          'course_family_id': family,
          'expected_draft_revision': draft['revision'],
        },
        'presentation': {'label': rt('publish')},
      },
  ],
  'material_reference_catalog': catalog(
    family,
    empty: empty,
    registered: registered,
  ),
  'status_presentation': {
    'body': rt(
      draft != null
          ? 'state.draft_unpublished'
          : published != null
          ? 'state.published'
          : 'state.none',
    ),
  },
  'field_presentation': {
    for (final entry in {
      'qualification_policy': 'qualification_policy',
      'required_duration_minutes': 'duration',
      'method_text': 'method',
      'pdf_template_refs': 'pdf_templates',
      'reflection_template_ref': 'reflection_template',
    }.entries)
      entry.key: {'label': rt(entry.value)},
  },
  'presentation': {'title': rt('title'), 'body': rt('body')},
  'text_bundles': bundles,
};

Map<String, Object?> materials(String family) => {
  'course_family_id': family,
  'material_reference_catalog': catalog(family),
  'presentation': {'title': mt('catalog.title'), 'body': mt('catalog.body')},
  'field_presentation': {
    'filename': {'label': mt('filename.label')},
    'label': {'label': mt('label.label')},
  },
  'text_bundles': bundles,
};

Map<String, Object?> receipt(
  String family,
  Map<String, Object?> body, {
  bool publish = false,
}) {
  final v = version(family, publish ? 'version-2' : 'draft-2', draft: !publish);
  if (!publish) {
    final submitted = (body['requirements'] as List)[2] as Map;
    (v['requirements'] as List)[2] = <String, Object?>{
      ...(v['requirements'] as List)[2] as Map,
      ...submitted,
    };
  }
  final result = read(
    family,
    draft: publish ? null : v,
    published: publish ? v : null,
  );
  result['presentation'] = {
    'title': rt('title'),
    'body': rt('body'),
    'status': rt(publish ? 'published' : 'saved'),
  };
  result['command'] = {
    'id': body['command_id'],
    'action': publish ? 'publish' : 'save',
    'resolution': publish ? 'published' : 'saved',
    'replayed': false,
    'original_http_status': publish ? 201 : 200,
    'draft_revision': publish ? body['expected_draft_revision'] : 'draft-2',
    'requirements_version_ref': publish ? 'version-2' : null,
  };
  return result;
}

Map<String, Object?> upload(String family, String state, {String? command}) {
  final base = '/studio/course-families/$family/practice-materials';
  final here = '$base/pdf-uploads/pdf-$family';
  Map<String, Object?> action(
    String kind,
    String method,
    String href,
    String label,
  ) => {
    'kind': kind,
    'target': {'method': method, 'href': href},
    'presentation': {'label': mt(label)},
  };
  return {
    'course_family_id': family,
    'media_asset_id': 'pdf-$family',
    'asset_state': state,
    'upload_session_id': 'session-$family',
    'transport': state != 'pending_upload'
        ? null
        : {
            'protocol': 'aveli_backend_put',
            'upload_endpoint': '$here/bytes',
            'upload_method': 'PUT',
            'upload_headers': {'Content-Type': 'application/pdf'},
            'expires_at': '2099-01-01T00:00:00Z',
            'completion_endpoint': '$here/complete',
          },
    'actions': [
      if (state == 'pending_upload') ...[
        action('upload_bytes', 'PUT', '$here/bytes', 'upload.action'),
        action('complete_upload', 'POST', '$here/complete', 'complete.action'),
      ],
      action('read_upload_status', 'GET', here, 'status.action'),
      if (state == 'ready')
        action(
          'register_ready_pdf',
          'POST',
          '$base/pdf-revisions',
          'save.action',
        ),
    ],
    'presentation': {
      'title': mt('catalog.title'),
      'body': mt(
        state == 'pending_upload' ? 'upload.pending' : 'upload.$state',
      ),
    },
    if (command != null)
      'command': {
        'id': command,
        'action': 'initialize_pdf_upload',
        'replayed': false,
      },
    'text_bundles': bundles,
  };
}

class Harness {
  Harness(this.answer) {
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (request, handler) async {
          requests.add(request);
          try {
            final (data, status) = await answer(request);
            final response = Response<Object?>(
              requestOptions: request,
              data: data,
              statusCode: status,
            );
            if (status >= 400) {
              handler.reject(
                DioException(
                  requestOptions: request,
                  response: response,
                  type: DioExceptionType.badResponse,
                ),
              );
            } else {
              handler.resolve(response);
            }
          } catch (error) {
            handler.reject(DioException(requestOptions: request, error: error));
          }
        },
      ),
    );
  }
  final FutureOr<(Object?, int)> Function(RequestOptions) answer;
  final Dio dio = Dio(BaseOptions(baseUrl: 'https://synthetic.invalid'));
  final List<RequestOptions> requests = [];
  StudioDiplomaRequirementsRepository get repository =>
      StudioDiplomaRequirementsRepository(client: dio);
}

Future<void> mount(
  WidgetTester tester,
  Harness harness, {
  String family = 'family-a',
  Future<StudioPdfCandidate?> Function()? choose,
  bool window = false,
  bool settle = true,
  int sessionGeneration = 1,
  VoidCallback? onCommitted,
  VoidCallback? onCourseRead,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authSessionScopeProvider.overrideWithValue(
          AuthSessionScope.authenticated(
            userId: 'synthetic-teacher',
            generation: sessionGeneration,
          ),
        ),
        assessmentPresentationTextsProvider.overrideWith((ref) async => text),
        studioDiplomaRequirementsRepositoryProvider.overrideWithValue(
          harness.repository,
        ),
        if (window)
          studioCourseAssessmentsProvider('course-a').overrideWith((ref) async {
            onCourseRead?.call();
            return StudioCourseAssessmentsPayload(
              courseId: 'course-a',
              presentation: SurfacePresentation.fromResponse({
                'bank_status': t('assessment.studio.bank.status')
                    .replaceAll('{n}', '0')
                    .replaceAll('{publicerade}', '0')
                    .replaceAll('{antal}', '0'),
              }),
              courseFamilyId: family,
              assessments: const [],
              familyAssessment: null,
              credentialDefinition: null,
              text: text,
            );
          }),
        if (window)
          studioCredentialResultsProvider(family).overrideWith(
            (ref) async => StudioCredentialResults(
              courseFamilyId: family,
              passedSubtests: 0,
              issuedCredentials: 0,
              holderNames: const [],
              text: text,
            ),
          ),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: window
                ? const StudioAssessmentWindow(courseId: 'course-a')
                : StudioDiplomaRequirementsPanel(
                    familyId: family,
                    bootstrapText: text,
                    choosePdf: choose ?? () async => null,
                    onCommitted: onCommitted,
                  ),
          ),
        ),
      ),
    ),
  );
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
  }
}

Future<void> tap(WidgetTester tester, String key) async {
  final finder = find.byKey(ValueKey(key));
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets(
    'unfinished practice explains each missing input without writing',
    (tester) async {
      final h = Harness(
        (r) => (
          r.path.endsWith('/practice-materials')
              ? materials('family-a')
              : read('family-a'),
          200,
        ),
      );
      await mount(tester, h);
      final missing = find.byKey(const ValueKey('requirements-missing-fields'));
      for (final key in ['duration', 'method', 'reflection']) {
        expect(
          find.descendant(of: missing, matching: find.text(rt('help.$key'))),
          findsOneWidget,
        );
      }
      await tester.enterText(
        find.byKey(const ValueKey('requirements-duration')),
        '17',
      );
      await tester.pump();
      expect(
        tester
            .widget<TextField>(
              find.byKey(const ValueKey('requirements-duration')),
            )
            .decoration!
            .errorText,
        rt('help.duration'),
      );
      await tester.enterText(
        find.byKey(const ValueKey('requirements-duration')),
        '45',
      );
      await tester.enterText(
        find.byKey(const ValueKey('requirements-method')),
        'Träna samtalet',
      );
      await tester.pump();
      expect(
        find.descendant(of: missing, matching: find.text(rt('help.duration'))),
        findsNothing,
      );
      expect(
        find.descendant(of: missing, matching: find.text(rt('help.method'))),
        findsNothing,
      );
      expect(
        find.descendant(
          of: missing,
          matching: find.text(rt('help.reflection')),
        ),
        findsOneWidget,
      );
      expect(h.requests.every((r) => r.method == 'GET'), isTrue);
    },
  );

  testWidgets('requirements commit refreshes parent only after success', (
    tester,
  ) async {
    var commits = 0;
    var fail = false;
    var current = read('family-a', draft: version('family-a', 'draft-1'));
    final h = Harness((r) {
      if (r.path.endsWith('/practice-materials')) {
        return (materials('family-a'), 200);
      }
      if (r.method == 'PUT' || r.method == 'POST') {
        if (fail) return ({'detail': 'synthetic failure'}, 500);
        current = receipt(
          'family-a',
          Map<String, Object?>.from(r.data as Map),
          publish: r.method == 'POST',
        );
      }
      return (current, 200);
    });
    await mount(tester, h, onCommitted: () => commits++);
    await tap(tester, 'requirements-save');
    expect(commits, 1);
    await tap(tester, 'requirements-publish');
    expect(commits, 2);
    fail = true;
    await tester.enterText(
      find.byKey(const ValueKey('requirements-method')),
      'Ny metod',
    );
    await tap(tester, 'requirements-save');
    expect(commits, 2);
  });

  testWidgets('embedded requirements reread exam readiness after publication', (
    tester,
  ) async {
    var reads = 0;
    var current = read('family-a', draft: version('family-a', 'draft-1'));
    final h = Harness((r) {
      if (r.path.endsWith('/practice-materials')) {
        return (materials('family-a'), 200);
      }
      if (r.method == 'POST') {
        current = receipt(
          'family-a',
          Map<String, Object?>.from(r.data as Map),
          publish: true,
        );
      }
      return (current, 200);
    });
    await mount(tester, h, window: true, onCourseRead: () => reads++);
    expect(reads, 1);
    await tap(tester, 'requirements-publish');
    expect(reads, 2);
    expect(
      find.byKey(const ValueKey('requirements-published-version-2')),
      findsOneWidget,
    );
  });

  test(
    'C2 parses exact original version, references and completed policy text',
    () {
      final result = StudioRequirementsRead.fromResponse(
        read(
          'family-a',
          draft: version('family-a', 'draft-1'),
          published: version(
            'family-a',
            'original',
            draft: false,
            legacy: true,
          ),
        ),
        'family-a',
      );
      expect(result.draft!.ref, 'draft-1');
      expect(result.published!.ref, 'original');
      expect(result.published!.policyBody, contains('7'));
      expect(result.draft!.policyBody, rt('qualification_policy_qualified'));
      expect(result.fields['qualification_policy'], rt('qualification_policy'));
    },
  );

  test(
    'C2 rejects foreign family, wrong publish revision and mismatched material labels',
    () {
      expect(
        () => StudioRequirementsRead.fromResponse(read('family-b'), 'family-a'),
        throwsStateError,
      );
      final wrong = read('family-a', draft: version('family-a', 'draft-1'));
      (((wrong['actions'] as List)[1] as Map)['target']
              as Map)['expected_draft_revision'] =
          'foreign';
      expect(
        () => StudioRequirementsRead.fromResponse(wrong, 'family-a'),
        throwsStateError,
      );
      final labels = version('family-a', 'draft-1');
      ((labels['reference_presentation'] as Map)['reflection_template']
              as Map)['ref'] =
          'foreign-template';
      expect(
        () => StudioRequirementsVersion.fromResponse(labels, draft: true),
        throwsStateError,
      );
    },
  );

  test(
    'upload response cannot send the authenticated client to an external target',
    () {
      final body = upload('family-a', 'pending_upload');
      (body['transport'] as Map)['upload_endpoint'] =
          'https://foreign.invalid/bytes';
      expect(
        () => StudioPdfUpload.fromResponse(body, 'family-a'),
        throwsStateError,
      );
    },
  );

  testWidgets(
    'mounted Studio assessment window loads the server-derived family requirements',
    (tester) async {
      final h = Harness(
        (r) => (
          r.path.endsWith('/practice-materials')
              ? materials('family-a')
              : read('family-a', draft: version('family-a', 'draft-1')),
          200,
        ),
      );
      await mount(tester, h, window: true);
      expect(find.byType(StudioDiplomaRequirementsPanel), findsOneWidget);
      expect(find.text(rt('title')), findsOneWidget);
      expect(
        h.requests.any(
          (r) =>
              r.path == '/studio/course-families/family-a/diploma-requirements',
        ),
        isTrue,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'explicit save and publish carry family, exact draft revision and fixed policy only',
    (tester) async {
      Map<String, Object?> current = read(
        'family-a',
        draft: version('family-a', 'draft-1'),
      );
      final h = Harness((r) {
        if (r.path.endsWith('/practice-materials')) {
          return (materials('family-a'), 200);
        }
        if (r.method == 'PUT') {
          current = receipt(
            'family-a',
            Map<String, Object?>.from(r.data as Map),
          );
        } else if (r.method == 'POST') {
          current = receipt(
            'family-a',
            Map<String, Object?>.from(r.data as Map),
            publish: true,
          );
        }
        return (current, r.method == 'POST' ? 201 : 200);
      });
      await mount(tester, h);
      await tester.enterText(
        find.byKey(const ValueKey('requirements-method')),
        'Uttryckligt ändrad metod',
      );
      await tester.pump();
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('requirements-publish')),
            )
            .onPressed,
        isNull,
      );
      await tap(tester, 'requirements-save');
      final saved = h.requests.singleWhere((r) => r.method == 'PUT');
      expect(
        saved.path,
        '/studio/course-families/family-a/diploma-requirements/draft',
      );
      expect(saved.data['expected_draft_revision'], 'draft-1');
      final practice = saved.data['requirements'][2] as Map;
      expect(practice['qualification_policy'], {
        'kind': 'qualified_recipients_or_teacher_v1',
      });
      expect(practice.containsKey('minimum_unique_recipients'), isFalse);
      expect(practice['method_text'], 'Uttryckligt ändrad metod');
      expect(find.text(rt('saved')), findsOneWidget);
      await tap(tester, 'requirements-publish');
      final published = h.requests.singleWhere((r) => r.method == 'POST');
      expect(published.data['expected_draft_revision'], 'draft-2');
      expect(find.text(rt('published')), findsOneWidget);
      await tap(tester, 'requirements-refresh');
      expect(
        find.byKey(const ValueKey('requirements-published-version-2')),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'empty unadopted catalog never invents policy text or a reflection option',
    (tester) async {
      final h = Harness(
        (r) => (
          r.path.endsWith('/practice-materials')
              ? materials('family-a')
              : read('family-a', empty: true),
          200,
        ),
      );
      await mount(tester, h);
      expect(find.text(rt('qualification_policy_qualified')), findsNothing);
      expect(
        find.byKey(const ValueKey('requirements-editor-policy')),
        findsNothing,
      );
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('requirements-save')),
            )
            .onPressed,
        isNull,
      );
      expect(
        tester
            .widget<DropdownButtonFormField<String>>(
              find.byType(DropdownButtonFormField<String>),
            )
            .initialValue,
        isNull,
      );
      expect(h.requests.every((r) => r.method == 'GET'), isTrue);
    },
  );

  testWidgets(
    'legacy published prose and current draft prose remain separate with no editable threshold',
    (tester) async {
      final h = Harness(
        (r) => (
          r.path.endsWith('/practice-materials')
              ? materials('family-a')
              : read(
                  'family-a',
                  draft: version('family-a', 'draft-1'),
                  published: version(
                    'family-a',
                    'legacy-version',
                    draft: false,
                    legacy: true,
                  ),
                ),
          200,
        ),
      );
      await mount(tester, h);
      await tap(tester, 'requirements-published-legacy-version');
      expect(
        find.text(rt('qualification_policy_legacy').replaceAll('{krav}', '7')),
        findsOneWidget,
      );
      expect(find.text(rt('qualification_policy_qualified')), findsOneWidget);
      expect(find.byType(TextField), findsNWidgets(2));
    },
  );

  testWidgets(
    'a server that labels the number gets the teacher-set policy with 1 to 10',
    (tester) async {
      Map<String, Object?> labelled(Map<String, Object?> body) => {
        ...body,
        'field_presentation': {
          ...(body['field_presentation'] as Map).cast<String, Object?>(),
          'required_recipient_count': {
            'label': 'Antal godkända sessioner med olika mottagare',
          },
        },
      };
      Map<String, Object?> current = labelled(
        read('family-a', draft: version('family-a', 'draft-1')),
      );
      final h = Harness((r) {
        if (r.path.endsWith('/practice-materials')) {
          return (materials('family-a'), 200);
        }
        if (r.method == 'PUT') {
          current = labelled(
            receipt('family-a', Map<String, Object?>.from(r.data as Map)),
          );
        }
        return (current, 200);
      });
      await mount(tester, h);
      final field = find.byKey(const ValueKey('requirements-recipient-count'));
      expect(field, findsOneWidget);
      expect(
        find.text('Antal godkända sessioner med olika mottagare'),
        findsOneWidget,
      );
      expect(tester.widget<TextField>(field).controller!.text, '3');
      for (final invalid in ['0', '11', '']) {
        await tester.enterText(field, invalid);
        await tester.pump();
        expect(
          tester
              .widget<FilledButton>(
                find.byKey(const ValueKey('requirements-save')),
              )
              .onPressed,
          isNull,
          reason: invalid,
        );
      }
      await tester.enterText(field, '5');
      await tester.pump();
      await tap(tester, 'requirements-save');
      final saved = h.requests.singleWhere((r) => r.method == 'PUT');
      expect((saved.data['requirements'][2] as Map)['qualification_policy'], {
        'kind': 'teacher_set_recipient_count_v1',
        'required_recipient_count': 5,
      });
      expect(tester.widget<TextField>(field).controller!.text, '5');
      expect(
        StudioRequirementsRead.fromResponse(
          current,
          'family-a',
        ).draft!.recipientCount,
        5,
      );
    },
  );

  testWidgets('missing server write actions lock the editor and publication', (
    tester,
  ) async {
    final h = Harness(
      (r) => (
        r.path.endsWith('/practice-materials')
            ? materials('family-a')
            : read(
                'family-a',
                draft: version('family-a', 'draft-1'),
                actions: false,
              ),
        200,
      ),
    );
    await mount(tester, h);
    expect(find.byKey(const ValueKey('requirements-save')), findsNothing);
    expect(find.byKey(const ValueKey('requirements-publish')), findsNothing);
    expect(
      tester
          .widget<TextField>(find.byKey(const ValueKey('requirements-method')))
          .enabled,
      isFalse,
    );
  });

  testWidgets(
    'foreign teacher refusal remains completed server text with no editor',
    (tester) async {
      final h = Harness(
        (r) => (
          {
            'detail': {
              'code': 'course_family_not_found',
              'facts': {},
              'message': rt('family_not_found'),
            },
          },
          404,
        ),
      );
      await mount(tester, h);
      expect(find.text(rt('family_not_found')), findsOneWidget);
      expect(find.byType(TextField), findsNothing);
      expect(h.requests.every((r) => r.method == 'GET'), isTrue);
    },
  );

  testWidgets('a late read after family switch never exposes the old method', (
    tester,
  ) async {
    final old = Completer<(Object?, int)>();
    final h = Harness((r) {
      final family = r.path.contains('family-b') ? 'family-b' : 'family-a';
      if (r.path.endsWith('/practice-materials')) {
        return (materials(family), 200);
      }
      if (family == 'family-a') return old.future;
      return (
        read(family, draft: version(family, 'b-draft', method: 'B-metoden')),
        200,
      );
    });
    await mount(tester, h, settle: false);
    await mount(tester, h, family: 'family-b');
    old.complete((
      read(
        'family-a',
        draft: version('family-a', 'a-draft', method: 'A-metoden'),
      ),
      200,
    ));
    await tester.pumpAndSettle();
    expect(
      tester
          .widget<TextField>(find.byKey(const ValueKey('requirements-method')))
          .controller!
          .text,
      'B-metoden',
    );
    expect(find.text('A-metoden'), findsNothing);
  });

  testWidgets(
    'late save acknowledgement after family switch gives no false saved state',
    (tester) async {
      final oldSave = Completer<(Object?, int)>();
      final h = Harness((r) {
        final family = r.path.contains('family-b') ? 'family-b' : 'family-a';
        if (r.method == 'PUT') return oldSave.future;
        return (
          r.path.endsWith('/practice-materials')
              ? materials(family)
              : read(family, draft: version(family, '$family-draft')),
          200,
        );
      });
      await mount(tester, h);
      await tap(tester, 'requirements-save');
      final request = h.requests.singleWhere((r) => r.method == 'PUT');
      await mount(tester, h, family: 'family-b');
      oldSave.complete((
        receipt('family-a', Map<String, Object?>.from(request.data as Map)),
        200,
      ));
      await tester.pumpAndSettle();
      expect(find.text(rt('saved')), findsNothing);
      expect(find.text('Reflektionsmall för family-b'), findsOneWidget);
    },
  );

  testWidgets('mismatched command receipt fails closed and requires refresh', (
    tester,
  ) async {
    final h = Harness((r) {
      if (r.method == 'PUT') {
        return (
          receipt('family-a', {
            ...Map<String, Object?>.from(r.data as Map),
            'command_id': 'not-this-command',
          }),
          200,
        );
      }
      return (
        r.path.endsWith('/practice-materials')
            ? materials('family-a')
            : read('family-a', draft: version('family-a', 'draft-1')),
        200,
      );
    });
    await mount(tester, h);
    await tap(tester, 'requirements-save');
    expect(find.text(rt('saved')), findsNothing);
    expect(find.text(t('assessment.studio.save_failed')), findsOneWidget);
    expect(
      tester
          .widget<FilledButton>(find.byKey(const ValueKey('requirements-save')))
          .onPressed,
      isNull,
    );
  });

  testWidgets(
    'PDF upload complete stays distinct from ready and only registered catalog refs are selectable',
    (tester) async {
      var state = 'pending_upload';
      var registered = false;
      final h = Harness((r) {
        final body = r.data is Map
            ? Map<String, Object?>.from(r.data as Map)
            : <String, Object?>{};
        if (r.path.endsWith('/pdf-uploads') && r.method == 'POST') {
          return (
            upload('family-a', state, command: body['command_id'] as String),
            201,
          );
        }
        if (r.path.endsWith('/bytes')) {
          return (
            {
              'media_asset_id': 'pdf-family-a',
              'uploaded': true,
              'presentation': {'status': mt('upload.received')},
            },
            200,
          );
        }
        if (r.path.endsWith('/complete')) {
          state = 'uploaded';
          return (
            {
              'media_asset_id': 'pdf-family-a',
              'asset_state': 'uploaded',
              'presentation': {'status': mt('upload.uploaded')},
            },
            200,
          );
        }
        if (r.path.endsWith('/pdf-family-a')) {
          return (upload('family-a', state), 200);
        }
        if (r.path.endsWith('/pdf-revisions')) {
          registered = true;
          return (
            {
              'course_family_id': 'family-a',
              'pdf_template': option('pdf-family-a', body['label'] as String),
              'command': {
                'id': body['command_id'],
                'action': 'register_pdf_template',
                'resolution': 'registered',
                'replayed': false,
              },
              'presentation': {'status': mt('registered')},
            },
            201,
          );
        }
        return (
          r.path.endsWith('/practice-materials')
              ? materials('family-a')
              : read(
                  'family-a',
                  draft: version('family-a', 'draft-1'),
                  registered: registered,
                ),
          200,
        );
      });
      await mount(
        tester,
        h,
        choose: () async => StudioPdfCandidate(
          name: 'synthetic.pdf',
          size: 4,
          readBytes: () async => Uint8List.fromList([37, 80, 68, 70]),
        ),
      );
      await tap(tester, 'requirements-add-pdf');
      expect(find.text(mt('upload.pending')), findsOneWidget);
      expect(
        find.byKey(const ValueKey('requirements-register_ready_pdf')),
        findsNothing,
      );
      await tap(tester, 'requirements-upload_bytes');
      expect(find.text(mt('upload.received')), findsOneWidget);
      await tap(tester, 'requirements-complete_upload');
      expect(find.text(mt('upload.uploaded')), findsOneWidget);
      expect(
        find.byKey(const ValueKey('requirements-register_ready_pdf')),
        findsNothing,
      );
      state = 'processing';
      await tap(tester, 'requirements-read_upload_status');
      expect(find.text(mt('upload.processing')), findsOneWidget);
      expect(
        find.byKey(const ValueKey('requirements-pdf-pdf-family-a')),
        findsNothing,
      );
      state = 'ready';
      await tap(tester, 'requirements-read_upload_status');
      expect(
        find.byKey(const ValueKey('requirements-pdf-pdf-family-a')),
        findsNothing,
      );
      await tester.enterText(
        find.byKey(const ValueKey('requirements-pdf-label')),
        'Min PDF-mall',
      );
      await tester.pump();
      await tap(tester, 'requirements-register_ready_pdf');
      expect(find.text(mt('registered')), findsOneWidget);
      expect(
        find.byKey(const ValueKey('requirements-pdf-pdf-family-a')),
        findsOneWidget,
      );
      expect(h.requests.any((r) => r.path.endsWith('/publish')), isFalse);
    },
  );

  testWidgets(
    'late upload initialization after family switch never reveals another family material',
    (tester) async {
      final init = Completer<(Object?, int)>();
      final h = Harness((r) {
        final family = r.path.contains('family-b') ? 'family-b' : 'family-a';
        if (r.method == 'POST') return init.future;
        return (
          r.path.endsWith('/practice-materials')
              ? materials(family)
              : read(family, draft: version(family, '$family-draft')),
          200,
        );
      });
      await mount(
        tester,
        h,
        choose: () async => StudioPdfCandidate(
          name: 'synthetic.pdf',
          size: 4,
          readBytes: () async => Uint8List(4),
        ),
      );
      await tap(tester, 'requirements-add-pdf');
      final request = h.requests.singleWhere((r) => r.method == 'POST');
      await mount(tester, h, family: 'family-b');
      init.complete((
        upload(
          'family-a',
          'pending_upload',
          command: request.data['command_id'] as String,
        ),
        201,
      ));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey('requirements-upload-state')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey('requirements-upload-receipt')),
        findsNothing,
      );
      expect(find.text('Reflektionsmall för family-b'), findsOneWidget);
    },
  );

  testWidgets(
    'a registered PDF cannot silently rebase unsaved fields on a newer draft',
    (tester) async {
      var registered = false;
      final h = Harness((r) {
        final body = r.data is Map
            ? Map<String, Object?>.from(r.data as Map)
            : <String, Object?>{};
        if (r.path.endsWith('/pdf-uploads')) {
          return (
            upload('family-a', 'ready', command: body['command_id'] as String),
            201,
          );
        }
        if (r.path.endsWith('/pdf-revisions')) {
          registered = true;
          return (
            {
              'course_family_id': 'family-a',
              'pdf_template': option('pdf-family-a', body['label'] as String),
              'command': {
                'id': body['command_id'],
                'action': 'register_pdf_template',
                'resolution': 'registered',
                'replayed': false,
              },
              'presentation': {'status': mt('registered')},
            },
            201,
          );
        }
        return (
          r.path.endsWith('/practice-materials')
              ? materials('family-a')
              : read(
                  'family-a',
                  draft: version(
                    'family-a',
                    registered ? 'another-tab-draft' : 'draft-1',
                    method: registered
                        ? 'Metod sparad i annan flik'
                        : 'Ursprunglig metod',
                  ),
                  registered: registered,
                ),
          200,
        );
      });
      await mount(
        tester,
        h,
        choose: () async => StudioPdfCandidate(
          name: 'synthetic.pdf',
          size: 4,
          readBytes: () async => Uint8List(4),
        ),
      );
      await tester.enterText(
        find.byKey(const ValueKey('requirements-method')),
        'Lokalt osparat',
      );
      await tester.pump();
      await tap(tester, 'requirements-add-pdf');
      await tester.enterText(
        find.byKey(const ValueKey('requirements-pdf-label')),
        'Reflektions-PDF',
      );
      await tester.pump();
      await tap(tester, 'requirements-register_ready_pdf');
      expect(find.text(rt('changed')), findsOneWidget);
      expect(
        tester
            .widget<TextField>(
              find.byKey(const ValueKey('requirements-method')),
            )
            .controller!
            .text,
        'Lokalt osparat',
      );
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('requirements-save')),
            )
            .onPressed,
        isNull,
      );
      await tap(tester, 'requirements-refresh');
      expect(
        tester
            .widget<TextField>(
              find.byKey(const ValueKey('requirements-method')),
            )
            .controller!
            .text,
        'Metod sparad i annan flik',
      );
      expect(
        find.byKey(const ValueKey('requirements-pdf-pdf-family-a')),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'failed PDF is recoverable through the server catalog action without a usable ref',
    (tester) async {
      final h = Harness((r) {
        if (r.method == 'POST') {
          final result = upload(
            'family-a',
            'failed',
            command: r.data['command_id'] as String,
          );
          result['actions'] = [
            {
              'kind': 'open_material_catalog',
              'target': {
                'method': 'GET',
                'href': '/studio/course-families/family-a/practice-materials',
              },
              'presentation': {'label': mt('catalog.action')},
            },
          ];
          return (result, 201);
        }
        return (
          r.path.endsWith('/practice-materials')
              ? materials('family-a')
              : read('family-a', draft: version('family-a', 'draft-1')),
          200,
        );
      });
      await mount(
        tester,
        h,
        choose: () async => StudioPdfCandidate(
          name: 'synthetic.pdf',
          size: 4,
          readBytes: () async => Uint8List(4),
        ),
      );
      await tap(tester, 'requirements-add-pdf');
      expect(find.text(mt('upload.failed')), findsOneWidget);
      expect(
        find.byKey(const ValueKey('requirements-register_ready_pdf')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey('requirements-pdf-pdf-family-a')),
        findsNothing,
      );
      final gets = h.requests.where((r) => r.method == 'GET').length;
      await tap(tester, 'requirements-open_material_catalog');
      expect(
        h.requests.where((r) => r.method == 'GET').length,
        greaterThan(gets),
      );
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('requirements-save')),
            )
            .onPressed,
        isNotNull,
      );
    },
  );

  testWidgets(
    'selected catalog identities survive save and reread without substituting labels',
    (tester) async {
      Map<String, Object?> current = read(
        'family-a',
        draft: version('family-a', 'draft-1'),
        registered: true,
      );
      final h = Harness((r) {
        if (r.method == 'PUT') {
          final body = Map<String, Object?>.from(r.data as Map);
          current = receipt('family-a', body);
          current['draft'] = version('family-a', 'draft-2', pdf: true);
          current['material_reference_catalog'] = catalog(
            'family-a',
            registered: true,
          );
        }
        return (
          r.path.endsWith('/practice-materials')
              ? materials('family-a')
              : current,
          200,
        );
      });
      await mount(tester, h);
      await tap(tester, 'requirements-pdf-pdf-family-a');
      await tap(tester, 'requirements-save');
      final written =
          h.requests
                  .singleWhere((r) => r.method == 'PUT')
                  .data['requirements'][2]
              as Map;
      expect(written['pdf_template_refs'], ['pdf-family-a']);
      expect(written['reflection_template_ref'], 'template-family-a');
      await tap(tester, 'requirements-refresh');
      expect(
        tester
            .widget<CheckboxListTile>(
              find.byKey(const ValueKey('requirements-pdf-pdf-family-a')),
            )
            .value,
        isTrue,
      );
      expect(find.text('PDF för family-a'), findsOneWidget);
      expect(find.text('Reflektionsmall för family-a'), findsOneWidget);
    },
  );

  testWidgets(
    'a new authenticated session discards pending save acknowledgement and reloads',
    (tester) async {
      var session = 1;
      final pending = Completer<(Object?, int)>();
      final h = Harness((r) {
        if (r.method == 'PUT') return pending.future;
        return (
          r.path.endsWith('/practice-materials')
              ? materials('family-a')
              : read(
                  'family-a',
                  draft: version(
                    'family-a',
                    'draft-session-$session',
                    method: 'Metod i session $session',
                  ),
                ),
          200,
        );
      });
      await mount(tester, h);
      await tap(tester, 'requirements-save');
      final request = h.requests.singleWhere((r) => r.method == 'PUT');
      session = 2;
      await mount(tester, h, sessionGeneration: 2);
      pending.complete((
        receipt('family-a', Map<String, Object?>.from(request.data as Map)),
        200,
      ));
      await tester.pumpAndSettle();
      expect(find.text(rt('saved')), findsNothing);
      expect(
        tester
            .widget<TextField>(
              find.byKey(const ValueKey('requirements-method')),
            )
            .controller!
            .text,
        'Metod i session 2',
      );
      expect(tester.takeException(), isNull);
    },
  );
}
