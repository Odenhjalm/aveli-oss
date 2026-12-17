import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/offer_campaign_repository.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/teacher_home_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

import 'support/teacher_home_screenshot_support.dart';

Future<void> _loadScreenshotFonts() async {
  final materialIcons = File(
    '${Platform.environment['FLUTTER_ROOT'] ?? ''}'
    '/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
  );
  for (final (family, paths) in <(String, List<String>)>[
    if (materialIcons.existsSync()) ('MaterialIcons', [materialIcons.path]),
  ]) {
    final loader = FontLoader(family);
    for (final path in paths) {
      loader.addFont(
        File(path).readAsBytes().then((bytes) => ByteData.view(bytes.buffer)),
      );
    }
    await loader.load();
  }
}

Map<String, Object?> _campaignPayload({
  String status = 'draft',
  bool previewCurrent = false,
}) {
  final now = DateTime.now().toUtc();
  return <String, Object?>{
    'id': 'campaign-new',
    'special_offer_id': 'offer-1',
    'starts_at': now.toIso8601String(),
    'ends_at': now.add(const Duration(days: 14)).toIso8601String(),
    'audience_kind': 'all_members',
    'lifecycle_status': status,
    'content_source_kind': 'occurrence',
    'occurrence_schedule_revision': 1,
    'occurrence_schedule_hash': List<String>.filled(64, 'a').join(),
    'letter': const <String, Object?>{
      'subject': 'Ett brev att prova',
      'title': 'Tarotresan',
      'heading': 'Hej!',
      'body': 'Det här är brevet som läraren fortfarande ser.',
      'paragraph_secondary': 'Du hittar erbjudandet i appen.',
      'cta_label': 'Visa erbjudandet',
    },
    'audience': const <String, Object?>{
      'total': 10,
      'suppressed_ownership': 2,
      'reachable': 8,
      'without_email': 0,
    },
    'preview_sent_at': previewCurrent ? now.toIso8601String() : null,
    'content_updated_at': now
        .subtract(const Duration(minutes: 1))
        .toIso8601String(),
    'preview_current': previewCurrent,
    'cancelled_at': status == 'cancelled' ? now.toIso8601String() : null,
  };
}

Map<String, Object?> _schedulePayload({bool twoOccurrences = false}) =>
    <String, Object?>{
      'campaign_id': 'campaign-new',
      'timezone': 'Europe/Stockholm',
      'revision': 1,
      'schedule_hash': List<String>.filled(64, 'a').join(),
      'items': <Object?>[
        <String, Object?>{
          'id': 'occurrence-1',
          'ordinal': 1,
          'local_date': '2026-09-06',
          'local_time': '18:00:00',
          'timezone': 'Europe/Stockholm',
          'due_at': '2026-09-06T16:00:00Z',
          'send_until_at': '2026-09-06T18:00:00Z',
          'lifecycle_status': 'planned',
        },
        if (twoOccurrences)
          <String, Object?>{
            'id': 'occurrence-2',
            'ordinal': 2,
            'local_date': '2026-09-09',
            'local_time': '09:30:00',
            'timezone': 'Europe/Stockholm',
            'due_at': '2026-09-09T07:30:00Z',
            'send_until_at': '2026-09-09T09:30:00Z',
            'lifecycle_status': 'planned',
          },
      ],
    };

Map<String, Object?> _letterPayload({
  String occurrenceId = 'occurrence-1',
  int ordinal = 1,
  String localDate = '2026-09-06',
  bool filled = false,
  bool previewCurrent = false,
  String? body,
  String? provenance,
  String? currentGenerationItemId,
}) => <String, Object?>{
  'occurrence_id': occurrenceId,
  'ordinal': ordinal,
  'local_date': localDate,
  'local_time': '18:00:00',
  'timezone': 'Europe/Stockholm',
  'occurrence_status': 'planned',
  'content': <String, Object?>{
    'subject': filled ? 'Ett brev att prova' : null,
    'heading': filled ? 'Hej!' : null,
    'body': filled
        ? body ?? 'Det här är brevet som läraren fortfarande ser.'
        : null,
    'paragraph_secondary': filled ? 'Du hittar erbjudandet i appen.' : null,
    'cta_label': filled ? 'Visa erbjudandet' : null,
  },
  'revision': filled ? 1 : 0,
  'content_hash': filled ? List<String>.filled(64, 'b').join() : null,
  'etag': filled ? '"etag-1"' : '"etag-0"',
  'provenance': provenance ?? (filled ? 'manual' : null),
  'current_generation_item_id': currentGenerationItemId,
  'preview_current': previewCurrent,
};

ResponseBody _jsonBody(Object? value, {int status = 200}) {
  return ResponseBody.fromString(
    jsonEncode(value),
    status,
    headers: {
      Headers.contentTypeHeader: ['application/json'],
    },
  );
}

Future<void> _pumpHome(
  WidgetTester tester, {
  required ApiClient client,
  GlobalKey? captureKey,
  Map<String, Object?>? initialOfferPayload,
}) async {
  tester.view.physicalSize = const Size(1100, 2600);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);

  final offer = SpecialOfferExecutionState.fromResponse(
    initialOfferPayload ?? offerPayloadForScreenshot(checkoutReady: true),
  );
  final app = MaterialApp(
    theme: ThemeData(
      useMaterial3: true,
      fontFamily: captureKey == null ? null : 'NotoSans',
    ),
    home: const TeacherHomeScreen(),
  );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        testAuthOverride(),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost',
            subscriptionsEnabled: false,
          ),
        ),
        apiClientProvider.overrideWithValue(client),
        appRenderInputsProvider.overrideWith(
          (ref) async => testAppRenderInputs,
        ),
        studioRepositoryProvider.overrideWithValue(
          StudioRepository(client: client),
        ),
        offerCampaignRepositoryProvider.overrideWithValue(
          OfferCampaignRepository(client: client),
        ),
        studioCoursesProvider.overrideWith(
          (ref) async => const [
            CourseStudio(
              id: 'course-1',
              title: 'Tarot steg 1',
              slug: 'tarot-1',
              courseGroupId: '',
              groupPosition: 1,
              dripEnabled: false,
              dripIntervalDays: null,
              coverMediaId: null,
              cover: null,
              priceAmountCents: 24900,
              requiredEnrollmentSource: 'purchase',
            ),
          ],
        ),
        teacherSpecialOfferExecutionProvider.overrideWith((ref) async => offer),
      ],
      child: captureKey == null
          ? app
          : RepaintBoundary(key: captureKey, child: app),
    ),
  );
  await tester.pumpAndSettle();
  drainNetworkImageExceptions(tester);

  final offerExpand = find.byKey(
    const ValueKey<String>('special-offer-expand-button'),
  );
  await tester.ensureVisible(offerExpand);
  await tester.tap(offerExpand);
  await tester.pumpAndSettle();
  drainNetworkImageExceptions(tester);
}

Future<void> _openEmptyComposerWindow(WidgetTester tester) async {
  final panel = find.byKey(const ValueKey('offer_campaign_panel'));
  await tester.ensureVisible(panel);
  await tester.tap(panel);
  await tester.pumpAndSettle();

  for (final key in <String>['campaign_starts_at', 'campaign_ends_at']) {
    final action = find.byKey(ValueKey(key));
    await tester.ensureVisible(action);
    await tester.tap(action);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Välj'));
    await tester.pumpAndSettle();
  }
}

Future<void> _chooseFirstOccurrence(
  WidgetTester tester, {
  VoidCallback? beforeTimeConfirmation,
}) async {
  final add = find.byKey(const ValueKey('campaign_add_occurrence'));
  await tester.ensureVisible(add);
  await tester.tap(add);
  await tester.pumpAndSettle();
  await tester.tap(find.text('Välj'));
  await tester.pumpAndSettle();
  beforeTimeConfirmation?.call();
  await tester.tap(find.text('Välj'));
  await tester.pumpAndSettle();
}

Future<void> _openEmptyComposer(WidgetTester tester) async {
  await _openEmptyComposerWindow(tester);
  await _chooseFirstOccurrence(tester);
  await tester.enterText(
    find.byKey(const ValueKey('campaign_subject')),
    'Ett brev att prova',
  );
  await tester.enterText(
    find.byKey(const ValueKey('campaign_heading')),
    'Hej!',
  );
  await tester.enterText(
    find.byKey(const ValueKey('campaign_body')),
    'Det här är brevet som läraren fortfarande ser.',
  );
  await tester.enterText(
    find.byKey(const ValueKey('campaign_paragraph_secondary')),
    'Du hittar erbjudandet i appen.',
  );
  await tester.enterText(
    find.byKey(const ValueKey('campaign_cta_label')),
    'Visa erbjudandet',
  );
}

void main() {
  setUpAll(() async {
    TestWidgetsFlutterBinding.ensureInitialized();
    await _loadScreenshotFonts();
    HttpOverrides.global = ScreenshotHttpOverrides(screenshotPlaceholderPng());
  });
  tearDownAll(() => HttpOverrides.global = null);

  testWidgets(
    'new campaign stays locked when public destination is unavailable',
    (tester) async {
      var campaignCreates = 0;
      final tokenStorage = FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      client.raw.httpClientAdapter = StubAdapter((options) async {
        if (options.method == 'GET' &&
            options.path == '/api/teachers/offer-campaigns') {
          return _jsonBody(const <String, Object?>{'items': []});
        }
        if (options.method == 'GET' &&
            options.path == '/api/teachers/special-offers/execution/current') {
          return _jsonBody(<String, Object?>{
            ...offerPayloadForScreenshot(
              checkoutReady: false,
              usableImageSourceKind: 'teacher_upload',
              generationContextStale: true,
              compositeCurrent: false,
              commerceMappingCurrent: true,
              campaignReady: true,
            ),
            'campaign_eligible': false,
            'campaign_eligibility_blocker':
                'campaign_offer_public_destination_unavailable',
            'campaign_eligibility_reason':
                'special_offer_public_customer_composite_unavailable',
          });
        }
        if (options.method == 'POST' &&
            options.path == '/api/teachers/special-offers/offer-1/campaigns') {
          campaignCreates += 1;
          return _jsonBody(_campaignPayload());
        }
        return _jsonBody(const <String, Object?>{});
      });

      final incidentOfferPayload = <String, Object?>{
        ...offerPayloadForScreenshot(
          checkoutReady: false,
          usableImageSourceKind: 'teacher_upload',
          generationContextStale: true,
          compositeCurrent: false,
          commerceMappingCurrent: true,
          campaignReady: true,
        ),
        'campaign_eligible': false,
        'campaign_eligibility_blocker':
            'campaign_offer_public_destination_unavailable',
        'campaign_eligibility_reason':
            'special_offer_public_customer_composite_unavailable',
      };
      await _pumpHome(
        tester,
        client: client,
        initialOfferPayload: incidentOfferPayload,
      );
      expect(
        find.byKey(const ValueKey('special-offer-campaign-locked')),
        findsOneWidget,
      );
      expect(
        find.text(
          'Erbjudandets publika sida kan inte öppnas just nu. Åtgärda '
          'paketbilden och försök igen.',
        ),
        findsOneWidget,
      );
      expect(campaignCreates, 0);
    },
  );

  testWidgets(
    'existing draft keeps generation while preview and start stay blocked',
    (tester) async {
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = StubAdapter((options) async {
        if (options.method == 'GET' &&
            options.path == '/api/teachers/offer-campaigns') {
          return _jsonBody(<String, Object?>{
            'items': <Object?>[_campaignPayload()],
          });
        }
        if (options.method == 'GET' && options.path.endsWith('/occurrences')) {
          return _jsonBody(_schedulePayload());
        }
        if (options.method == 'GET' &&
            options.path.endsWith('/occurrence-letters')) {
          return _jsonBody(<String, Object?>{
            'items': <Object?>[
              _letterPayload(filled: true, previewCurrent: true),
            ],
          });
        }
        return _jsonBody(const <String, Object?>{});
      });
      await _pumpHome(
        tester,
        client: client,
        initialOfferPayload: <String, Object?>{
          ...offerPayloadForScreenshot(
            checkoutReady: false,
            compositeCurrent: false,
            commerceMappingCurrent: true,
            campaignReady: true,
          ),
          'campaign_eligible': false,
          'campaign_eligibility_blocker':
              'campaign_offer_public_destination_unavailable',
          'campaign_eligibility_reason':
              'special_offer_public_customer_composite_unavailable',
        },
      );
      await tester.pumpAndSettle();

      expect(
        find.byKey(const ValueKey('special-offer-campaign-locked')),
        findsNothing,
      );
      expect(
        tester
            .widget<OutlinedButton>(
              find.byKey(const ValueKey('campaign_generate')),
            )
            .onPressed,
        isNotNull,
      );
      final preview = find.byKey(const ValueKey('campaign_preview_send'));
      if (preview.evaluate().isNotEmpty) {
        expect(tester.widget<ButtonStyleButton>(preview).onPressed, isNull);
      }
      final start = find.byKey(const ValueKey('campaign_start'));
      if (start.evaluate().isNotEmpty) {
        expect(tester.widget<ButtonStyleButton>(start).onPressed, isNull);
      }
      expect(
        find.textContaining('Erbjudandets publika sida kan inte öppnas'),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'Save and test creates once and preserves identity without opening delivery',
    (tester) async {
      final paths = <String>[];
      final tokenStorage = FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      client.raw.httpClientAdapter = StubAdapter((options) async {
        paths.add('${options.method} ${options.path}');
        if (options.method == 'GET' &&
            options.path == '/api/teachers/offer-campaigns') {
          return _jsonBody(const <String, Object?>{'items': []});
        }
        if (options.method == 'GET' &&
            options.path == '/api/teachers/special-offers/execution/current') {
          return _jsonBody(offerPayloadForScreenshot(checkoutReady: true));
        }
        if (options.method == 'POST' &&
            options.path == '/api/teachers/special-offers/offer-1/campaigns') {
          return _jsonBody(_campaignPayload());
        }
        if (options.method == 'PUT' && options.path.endsWith('/occurrences')) {
          return _jsonBody(_schedulePayload());
        }
        if (options.method == 'GET' &&
            options.path.endsWith('/occurrence-letters/occurrence-1')) {
          return _jsonBody(_letterPayload());
        }
        if (options.method == 'PATCH' &&
            options.path.endsWith('/occurrence-letters/occurrence-1')) {
          return _jsonBody(_letterPayload(filled: true));
        }
        if (options.method == 'POST' && options.path.endsWith('/test-send')) {
          return _jsonBody(<String, Object?>{
            'sent_to': 'demo-8485b77@example.invalid',
            'letter': _letterPayload(filled: true, previewCurrent: true),
          });
        }
        return _jsonBody(const <String, Object?>{});
      });

      await _pumpHome(tester, client: client);
      await _openEmptyComposer(tester);
      final preview = find.byKey(const ValueKey('campaign_preview_send'));
      await tester.ensureVisible(preview);
      final previewButton = tester.widget<FilledButton>(preview);
      expect(previewButton.onPressed, isNotNull);
      await tester.runAsync(() async {
        await (previewButton.onPressed! as Future<void> Function())();
      });
      await tester.pumpAndSettle();

      expect(
        paths.where(
          (path) =>
              path == 'POST /api/teachers/special-offers/offer-1/campaigns',
        ),
        hasLength(1),
      );
      expect(
        paths,
        contains(
          'POST /api/teachers/offer-campaigns/campaign-new/'
          'occurrence-letters/occurrence-1/test-send',
        ),
      );
      expect(find.text('Skicka kampanjen?'), findsNothing);
      expect(find.byKey(const ValueKey('campaign_subject')), findsOneWidget);
      expect(find.text('Spara utkastet'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('campaign_discard_draft')),
        findsOneWidget,
      );
      expect(find.textContaining('demo-8485b77@example.invalid'), findsOneWidget);
    },
  );

  testWidgets('A failed test after creation leaves a visible draft that can be discarded', (
    tester,
  ) async {
    final tokenStorage = FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    client.raw.httpClientAdapter = StubAdapter((options) async {
      if (options.method == 'GET' &&
          options.path == '/api/teachers/offer-campaigns') {
        return _jsonBody(const <String, Object?>{'items': []});
      }
      if (options.method == 'GET' &&
          options.path == '/api/teachers/special-offers/execution/current') {
        return _jsonBody(offerPayloadForScreenshot(checkoutReady: true));
      }
      if (options.path == '/api/teachers/special-offers/offer-1/campaigns') {
        return _jsonBody(_campaignPayload());
      }
      if (options.method == 'PUT' && options.path.endsWith('/occurrences')) {
        return _jsonBody(_schedulePayload());
      }
      if (options.method == 'GET' &&
          options.path.endsWith('/occurrence-letters/occurrence-1')) {
        return _jsonBody(_letterPayload());
      }
      if (options.method == 'PATCH' &&
          options.path.endsWith('/occurrence-letters/occurrence-1')) {
        return _jsonBody(_letterPayload(filled: true));
      }
      if (options.path.endsWith('/test-send')) {
        return _jsonBody(const <String, Object?>{
          'detail': 'campaign_preview_send_failed',
        }, status: 502);
      }
      return _jsonBody(const <String, Object?>{});
    });

    await _pumpHome(tester, client: client);
    await _openEmptyComposer(tester);
    final preview = find.byKey(const ValueKey('campaign_preview_send'));
    await tester.ensureVisible(preview);
    final previewButton = tester.widget<FilledButton>(preview);
    expect(previewButton.onPressed, isNotNull);
    await tester.runAsync(() async {
      await (previewButton.onPressed! as Future<void> Function())();
    });
    await tester.pumpAndSettle();

    expect(find.text('Skicka kampanjen?'), findsNothing);
    expect(find.byKey(const ValueKey('campaign_subject')), findsOneWidget);
    expect(
      find.byKey(const ValueKey('campaign_discard_draft')),
      findsOneWidget,
    );
    expect(
      find.textContaining(
        'Utkastet är sparat, men provbrevet kunde inte skickas',
      ),
      findsWidgets,
    );
  });

  testWidgets('Unsaved email changes must be saved before changing the delivery day', (
    tester,
  ) async {
    final paths = <String>[];
    final tokenStorage = FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    client.raw.httpClientAdapter = StubAdapter((options) async {
      paths.add('${options.method} ${options.path}');
      if (options.method == 'GET' &&
          options.path == '/api/teachers/offer-campaigns') {
        return _jsonBody(<String, Object?>{
          'items': <Object?>[_campaignPayload()],
        });
      }
      if (options.method == 'GET' && options.path.endsWith('/occurrences')) {
        return _jsonBody(_schedulePayload(twoOccurrences: true));
      }
      if (options.method == 'GET' &&
          options.path.endsWith('/occurrence-letters/occurrence-1')) {
        return _jsonBody(_letterPayload(filled: true, body: 'Första brevet'));
      }
      if (options.method == 'PATCH' &&
          options.path.endsWith('/occurrence-letters/occurrence-1')) {
        return _jsonBody(const <String, Object?>{
          'detail': 'campaign_occurrence_letter_precondition_failed',
        }, status: 412);
      }
      if (options.method == 'GET' &&
          options.path.endsWith('/occurrence-letters/occurrence-2')) {
        return _jsonBody(
          _letterPayload(
            occurrenceId: 'occurrence-2',
            ordinal: 2,
            localDate: '2026-09-09',
            filled: true,
            body: 'Andra brevet',
          ),
        );
      }
      return _jsonBody(const <String, Object?>{});
    });

    await _pumpHome(tester, client: client);
    await tester.enterText(
      find.byKey(const ValueKey('campaign_body')),
      'Min osparade ändring',
    );
    final second = find.byKey(
      const ValueKey('campaign_occurrence_occurrence-2'),
    );
    await tester.ensureVisible(second);
    await tester.tap(second);
    await tester.pumpAndSettle();

    expect(
      find.text('Brevet kunde inte sparas. Du är kvar på samma utskicksdag.'),
      findsOneWidget,
    );
    expect(
      tester
          .widget<TextField>(find.byKey(const ValueKey('campaign_body')))
          .controller
          ?.text,
      'Min osparade ändring',
    );
    expect(
      paths.where((path) => path.endsWith('/occurrence-letters/occurrence-2')),
      isEmpty,
    );
  });

  testWidgets('Two delivery days retain independent messages and If-Match values', (
    tester,
  ) async {
    final paths = <String>[];
    Object? ifMatch;
    final tokenStorage = FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    client.raw.httpClientAdapter = StubAdapter((options) async {
      paths.add('${options.method} ${options.path}');
      if (options.method == 'GET' &&
          options.path == '/api/teachers/offer-campaigns') {
        return _jsonBody(<String, Object?>{
          'items': <Object?>[_campaignPayload()],
        });
      }
      if (options.method == 'GET' && options.path.endsWith('/occurrences')) {
        return _jsonBody(_schedulePayload(twoOccurrences: true));
      }
      if (options.method == 'GET' &&
          options.path.endsWith('/occurrence-letters/occurrence-1')) {
        return _jsonBody(_letterPayload(filled: true, body: 'Första brevet'));
      }
      if (options.method == 'PATCH' &&
          options.path.endsWith('/occurrence-letters/occurrence-1')) {
        ifMatch = options.headers['If-Match'];
        return _jsonBody(
          _letterPayload(filled: true, body: 'Första brevet, sparat'),
        );
      }
      if (options.method == 'GET' &&
          options.path.endsWith('/occurrence-letters/occurrence-2')) {
        return _jsonBody(
          _letterPayload(
            occurrenceId: 'occurrence-2',
            ordinal: 2,
            localDate: '2026-09-09',
            filled: true,
            body: 'Andra brevet',
          ),
        );
      }
      return _jsonBody(const <String, Object?>{});
    });

    await _pumpHome(tester, client: client);
    await tester.enterText(
      find.byKey(const ValueKey('campaign_body')),
      'Första brevet, sparat',
    );
    final second = find.byKey(
      const ValueKey('campaign_occurrence_occurrence-2'),
    );
    await tester.ensureVisible(second);
    await tester.tap(second);
    await tester.pumpAndSettle();

    expect(ifMatch, '"etag-1"');
    expect(
      tester
          .widget<TextField>(find.byKey(const ValueKey('campaign_body')))
          .controller
          ?.text,
      'Andra brevet',
    );
    expect(find.text('9 september kl. 09:30'), findsWidgets);
    final patchIndex = paths.indexWhere(
      (path) => path.startsWith('PATCH ') && path.endsWith('occurrence-1'),
    );
    final loadIndex = paths.indexWhere(
      (path) => path.startsWith('GET ') && path.endsWith('occurrence-2'),
    );
    expect(patchIndex, greaterThanOrEqualTo(0));
    expect(loadIndex, greaterThan(patchIndex));
  });

  testWidgets(
    'Studio opens the email that needs correction and retains the text until the test succeeds',
    (tester) async {
      const issue = {
        'field': 'body',
        'phrase': '60 %',
        'message': 'Använd erbjudandets aktuella rabatt.',
        'occurrence_id': 'occurrence-2',
      };
      var body = 'Du sparar 60 %.';
      var previewCurrent = false;
      var sendCalls = 0;
      Map<String, Object?> secondLetter() => {
        ..._letterPayload(
          occurrenceId: 'occurrence-2',
          ordinal: 2,
          filled: true,
          body: body,
          previewCurrent: previewCurrent,
        ),
        'copy_issues': [if (body.contains('60 %')) issue],
      };
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = StubAdapter((options) async {
        final path = options.path;
        if (path == '/api/teachers/offer-campaigns') {
          return _jsonBody({
            'items': [_campaignPayload()],
          });
        }
        if (path.endsWith('/campaign-new')) {
          return _jsonBody(_campaignPayload());
        }
        if (path.endsWith('/occurrences')) {
          return _jsonBody(_schedulePayload(twoOccurrences: true));
        }
        if (path.endsWith('/occurrence-1')) {
          return _jsonBody(_letterPayload(filled: true));
        }
        if (path.endsWith('/occurrence-2')) {
          if (options.method == 'PATCH') {
            body = (options.data as Map)['body'] as String;
          }
          return _jsonBody(secondLetter());
        }
        if (path.endsWith('/occurrence-letters')) {
          return _jsonBody({
            'items': [_letterPayload(filled: true), secondLetter()],
          });
        }
        if (path.endsWith('/test-send')) {
          if (body.contains('60 %')) {
            return _jsonBody({
              'detail': 'education_campaign_copy_conflict',
              'issues': [issue],
              'message': 'Rätta uppgifterna före provet.',
            }, status: 422);
          }
          previewCurrent = true;
          return _jsonBody({
            'sent_to': 'demo-0197317@example.invalid',
            'letter': secondLetter(),
          });
        }
        if (path.endsWith('/send')) {
          sendCalls++;
          return _jsonBody({
            'campaign_id': 'campaign-new',
            'lifecycle_status': 'sending',
            'content_freeze_hash': 'hash',
          });
        }
        return _jsonBody({});
      });
      await _pumpHome(tester, client: client);
      Future<void> tapAction(String key) async {
        final action = find.byKey(ValueKey(key));
        await tester.ensureVisible(action);
        await tester.tap(action);
        await tester.pumpAndSettle();
      }

      await tapAction('campaign_start');
      expect(
        find.text('Brödtext ”60 %”. Använd erbjudandets aktuella rabatt.'),
        findsOneWidget,
      );
      final editor = find.byKey(const ValueKey('campaign_body'));
      expect(tester.widget<TextField>(editor).controller?.text, body);
      expect(
        find.textContaining('9 september kl. 09:30 · Text att rätta'),
        findsOneWidget,
      );
      await tapAction('campaign_preview_send');
      expect(
        find.textContaining('Rätta uppgifterna före provet.'),
        findsWidgets,
      );
      await tester.enterText(editor, 'Du sparar fortfarande 60 %.');
      await tapAction('campaign_save_and_review');
      expect(body, 'Du sparar fortfarande 60 %.');
      expect(find.textContaining('Brödtext ”60 %”'), findsOneWidget);
      await tester.enterText(editor, 'Läs om utbildningen.');
      await tapAction('campaign_preview_send');
      expect(body, 'Läs om utbildningen.');
      expect(find.textContaining('Text att rätta'), findsNothing);
      expect(
        find.textContaining('Provet skickades till demo-0197317@example.invalid'),
        findsOneWidget,
      );
      await tapAction('campaign_occurrence_occurrence-1');
      final start = find.byKey(const ValueKey('campaign_start'));
      await tester.ensureVisible(start);
      await tester.tap(start);
      for (var attempt = 0; attempt < 20; attempt++) {
        await tester.pump(const Duration(milliseconds: 50));
        if (find.text('Starta kampanjen?').evaluate().isNotEmpty) break;
      }
      expect(
        find.textContaining('1 av 2 brev har aktuella prov'),
        findsOneWidget,
      );
      expect(sendCalls, 0);
      await tapAction('campaign_start_confirm');
      expect(sendCalls, 1);
    },
  );

  testWidgets('Starting locks the exact schedule and messages after Swedish confirmation', (
    tester,
  ) async {
    var started = false;
    Object? startPayload;
    final tokenStorage = FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    client.raw.httpClientAdapter = StubAdapter((options) async {
      if (options.method == 'GET' &&
          options.path == '/api/teachers/offer-campaigns') {
        return _jsonBody(<String, Object?>{
          'items': <Object?>[
            _campaignPayload(status: started ? 'sending' : 'draft'),
          ],
        });
      }
      if (options.method == 'PATCH' &&
          options.path == '/api/teachers/offer-campaigns/campaign-new') {
        return _jsonBody(_campaignPayload());
      }
      if (options.method == 'GET' && options.path.endsWith('/occurrences')) {
        return _jsonBody(_schedulePayload());
      }
      if (options.method == 'GET' &&
          options.path.endsWith('/occurrence-letters/occurrence-1')) {
        return _jsonBody(_letterPayload(filled: true, previewCurrent: true));
      }
      if (options.method == 'GET' &&
          options.path.endsWith('/occurrence-letters')) {
        return _jsonBody(<String, Object?>{
          'items': <Object?>[
            _letterPayload(filled: true, previewCurrent: true),
          ],
        });
      }
      if (options.method == 'POST' && options.path.endsWith('/send')) {
        startPayload = options.data;
        started = true;
        return _jsonBody(<String, Object?>{
          'campaign_id': 'campaign-new',
          'lifecycle_status': 'sending',
          'started_at': DateTime.now().toUtc().toIso8601String(),
          'occurrence_count': 1,
          'content_freeze_hash': List<String>.filled(64, 'c').join(),
          'notifications_created': 0,
        });
      }
      return _jsonBody(const <String, Object?>{});
    });

    await _pumpHome(tester, client: client);
    final start = find.byKey(const ValueKey('campaign_start'));
    await tester.ensureVisible(start);
    await tester.tap(start);
    for (var attempt = 0; attempt < 20; attempt += 1) {
      await tester.pump(const Duration(milliseconds: 50));
      if (find.text('Starta kampanjen?').evaluate().isNotEmpty) break;
    }

    expect(find.text('Starta kampanjen?'), findsOneWidget);
    expect(
      find.textContaining('1 av 1 brev har aktuella prov'),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const ValueKey('campaign_start_confirm')));
    await tester.pumpAndSettle();

    final payload = (startPayload as Map).cast<String, Object?>();
    expect(payload['expected_schedule_revision'], 1);
    expect(
      payload['expected_schedule_hash'],
      List<String>.filled(64, 'a').join(),
    );
    final contents = payload['contents'] as List<Object?>;
    expect(contents, hasLength(1));
    expect((contents.single as Map)['occurrence_id'], 'occurrence-1');
    expect((contents.single as Map)['content_revision'], 1);
    expect(find.text('Kampanjen är startad. Breven är låsta.'), findsOneWidget);
    expect(find.text('Pågår'), findsWidgets);
  });

  testWidgets('Confirming cancellation of a running campaign releases the offer', (
    tester,
  ) async {
    var cancelled = false;
    final tokenStorage = FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    client.raw.httpClientAdapter = StubAdapter((options) async {
      if (options.method == 'GET' &&
          options.path == '/api/teachers/offer-campaigns') {
        return _jsonBody(<String, Object?>{
          'items': <Object?>[
            _campaignPayload(status: cancelled ? 'cancelled' : 'sending'),
          ],
        });
      }
      if (options.method == 'GET' && options.path.endsWith('/occurrences')) {
        return _jsonBody(_schedulePayload());
      }
      if (options.method == 'GET' &&
          options.path.endsWith('/occurrence-letters')) {
        return _jsonBody(<String, Object?>{
          'items': <Object?>[_letterPayload(filled: true)],
        });
      }
      if (options.method == 'POST' && options.path.endsWith('/cancel')) {
        cancelled = true;
        return _jsonBody(<String, Object?>{
          'campaign': _campaignPayload(status: 'cancelled'),
          'occurrences_cancelled': 1,
          'deliveries_suppressed': 8,
        });
      }
      return _jsonBody(const <String, Object?>{});
    });

    await _pumpHome(tester, client: client);
    final cancel = find.byKey(const ValueKey('campaign_cancel_active'));
    await tester.ensureVisible(cancel);
    await tester.tap(cancel);
    await tester.pumpAndSettle();
    expect(find.text('Avbryt kampanjen?'), findsOneWidget);
    expect(find.textContaining('Framtida brev stoppas'), findsWidgets);
    await tester.tap(find.byKey(const ValueKey('campaign_cancel_confirm')));
    await tester.pumpAndSettle();

    expect(cancelled, isTrue);
    expect(find.byKey(const ValueKey('campaign_cancel_active')), findsNothing);
    expect(
      find.textContaining('Kampanjen är avbruten och finns kvar som historik'),
      findsOneWidget,
    );
  });

  testWidgets('Discarding a draft removes it from the workspace and allows a new campaign', (
    tester,
  ) async {
    var discarded = false;
    final tokenStorage = FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    client.raw.httpClientAdapter = StubAdapter((options) async {
      if (options.method == 'GET' &&
          options.path == '/api/teachers/offer-campaigns') {
        return _jsonBody(<String, Object?>{
          'items': [
            _campaignPayload(status: discarded ? 'cancelled' : 'draft'),
          ],
        });
      }
      if (options.method == 'POST' && options.path.endsWith('/discard')) {
        discarded = true;
        return _jsonBody(_campaignPayload(status: 'cancelled'));
      }
      return _jsonBody(const <String, Object?>{});
    });

    await _pumpHome(tester, client: client);
    final discard = find.byKey(const ValueKey('campaign_discard_draft'));
    await tester.ensureVisible(discard);
    await tester.tap(discard);
    await tester.pumpAndSettle();
    expect(find.text('Kasta utkastet?'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('campaign_discard_confirm')));
    await tester.pumpAndSettle();

    expect(discarded, isTrue);
    expect(find.byKey(const ValueKey('campaign_discard_draft')), findsNothing);
    expect(find.text('Lägg till utskicksdag'), findsOneWidget);
    expect(find.textContaining('tillgängligt för en ny kampanj'), findsWidgets);
  });

  testWidgets(
    'Generation polls accepted and running states and reloads the completed email',
    (tester) async {
      var generationPolls = 0;
      var letterLists = 0;
      final tokenStorage = FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      client.raw.httpClientAdapter = StubAdapter((options) async {
        if (options.method == 'GET' &&
            options.path == '/api/teachers/offer-campaigns') {
          return _jsonBody(<String, Object?>{
            'items': <Object?>[_campaignPayload()],
          });
        }
        if (options.method == 'GET' && options.path.endsWith('/occurrences')) {
          return _jsonBody(_schedulePayload());
        }
        if (options.method == 'GET' &&
            options.path.endsWith('/occurrence-letters/occurrence-1')) {
          return _jsonBody(_letterPayload());
        }
        if (options.method == 'GET' &&
            options.path.endsWith('/occurrence-letters')) {
          letterLists += 1;
          return _jsonBody(<String, Object?>{
            'items': <Object?>[
              if (letterLists == 1)
                _letterPayload()
              else
                _letterPayload(
                  filled: true,
                  body: 'Det genererade brevet är nu beständigt.',
                  provenance: 'generated',
                  currentGenerationItemId: 'generation-item-1',
                ),
            ],
          });
        }
        if (options.method == 'POST' &&
            options.path.endsWith('/occurrence-letters/generate')) {
          return _jsonBody(const <String, Object?>{
            'generation_id': 'generation-1',
            'status': 'accepted',
            'eligible_count': 1,
            'protected_count': 0,
            'items': <Object?>[
              <String, Object?>{
                'occurrence_id': 'occurrence-1',
                'status': 'accepted',
              },
            ],
          });
        }
        if (options.method == 'GET' &&
            options.path.endsWith(
              '/occurrence-letter-generations/generation-1',
            )) {
          generationPolls += 1;
          final completed = generationPolls >= 2;
          return _jsonBody(<String, Object?>{
            'generation_id': 'generation-1',
            'status': completed ? 'completed' : 'running',
            'eligible_count': 1,
            'protected_count': 0,
            'items': <Object?>[
              <String, Object?>{
                'occurrence_id': 'occurrence-1',
                'status': completed ? 'persisted' : 'running',
              },
            ],
          });
        }
        return _jsonBody(const <String, Object?>{});
      });

      await _pumpHome(tester, client: client);
      final generate = find.byKey(const ValueKey('campaign_generate'));
      await tester.ensureVisible(generate);
      await tester.tap(generate);
      await tester.pump();
      expect(find.text('Kampanjen genereras…'), findsWidgets);
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 1200)),
      );
      await tester.pumpAndSettle();

      expect(generationPolls, 2);
      expect(letterLists, 2);
      expect(find.text('Kampanjbreven har genererats.'), findsOneWidget);
      final body = tester.widget<TextField>(
        find.byKey(const ValueKey('campaign_body')),
      );
      expect(body.controller!.text, 'Det genererade brevet är nu beständigt.');
    },
  );
}
