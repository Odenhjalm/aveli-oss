import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/offer_campaign_repository.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/teacher_home_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

const AppRenderInputs _testAppRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://cdn.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/default.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/lesson.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/observatory.jpg',
      ),
    ),
  ),
);

class _FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => null;

  @override
  Future<String?> readRefreshToken() async => null;

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

class _TestAuthController extends AuthController {
  factory _TestAuthController() {
    final tokenStorage = _FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    return _TestAuthController._(AuthRepository(client, tokenStorage));
  }

  _TestAuthController._(AuthRepository repository)
    : super(repository, AuthHttpObserver());

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
}

Override _testAuthOverride() =>
    authControllerProvider.overrideWith((ref) => _TestAuthController());

class _StubAdapter implements HttpClientAdapter {
  _StubAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future? cancelFuture,
  ) {
    return _handler(options);
  }
}

void _drainNetworkImageExceptions(WidgetTester tester) {
  Object? exception;
  while ((exception = tester.takeException()) != null) {
    if (exception is NetworkImageLoadException) {
      continue;
    }
    if (exception.toString().startsWith('Multiple exceptions')) {
      continue;
    }
    throw exception!;
  }
}

void _expectSpecialOfferFrameAspectRatio(
  WidgetTester tester, {
  required String frameKey,
  required double aspectRatio,
}) {
  final aspectFinder = find.descendant(
    of: find.byKey(ValueKey(frameKey)),
    matching: find.byKey(const ValueKey('special-offer-image-aspect-ratio')),
  );
  expect(aspectFinder, findsOneWidget);
  final widget = tester.widget<AspectRatio>(aspectFinder);
  expect(widget.aspectRatio, aspectRatio);
}

ResponseBody _jsonResponse(Object? payload, int statusCode) {
  return ResponseBody.fromString(
    jsonEncode(payload),
    statusCode,
    headers: {
      Headers.contentTypeHeader: ['application/json'],
    },
  );
}

ResponseBody _specialOfferErrorResponse(String code, int statusCode) {
  return _jsonResponse({
    'detail': {'error_code': code},
  }, statusCode);
}

Future<void> _pumpTeacherHomeForSpecialOffer(
  WidgetTester tester, {
  required StudioRepository studioRepo,
  required TokenStorage tokenStorage,
  required Override specialOfferOverride,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        _testAuthOverride(),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost',
            subscriptionsEnabled: false,
          ),
        ),
        tokenStorageProvider.overrideWithValue(tokenStorage),
        appRenderInputsProvider.overrideWith(
          (ref) async => _testAppRenderInputs,
        ),
        studioRepositoryProvider.overrideWithValue(studioRepo),
        studioCoursesProvider.overrideWith(
          (ref) async => [
            const CourseStudio(
              id: 'course-1',
              title: 'Min kurs',
              slug: 'min-kurs',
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
        studioCourseFamiliesProvider.overrideWith(
          (ref) async => const <CourseFamilyStudio>[],
        ),
        specialOfferOverride,
      ],
      child: const MaterialApp(home: TeacherHomeScreen()),
    ),
  );
  await tester.pumpAndSettle();
  _drainNetworkImageExceptions(tester);
  await _expandSpecialOfferForActions(tester);
}

Future<void> _expandSpecialOfferForActions(WidgetTester tester) async {
  final expandButton = find.byKey(
    const ValueKey<String>('special-offer-expand-button'),
  );
  expect(expandButton, findsOneWidget);
  await tester.ensureVisible(expandButton);
  await tester.tap(expandButton);
  await tester.pumpAndSettle();
  _drainNetworkImageExceptions(tester);
}

Future<void> _tapSpecialOfferGenerateImage(WidgetTester tester) async {
  await tester.ensureVisible(find.text('Generera bild'));
  await tester.pumpAndSettle();
  _drainNetworkImageExceptions(tester);

  await tester.tap(find.text('Generera bild'));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 300));
  _drainNetworkImageExceptions(tester);
}

class _TeacherImagePicker extends FilePicker {
  @override
  Future<FilePickerResult?> pickFiles({
    String? dialogTitle,
    String? initialDirectory,
    FileType type = FileType.any,
    List<String>? allowedExtensions,
    Function(FilePickerStatus)? onFileLoading,
    bool allowCompression = false,
    int compressionQuality = 0,
    bool allowMultiple = false,
    bool withData = false,
    bool withReadStream = false,
    bool lockParentWindow = false,
    bool readSequential = false,
  }) async => FilePickerResult([
    PlatformFile(
      name: 'teacher.png',
      size: 2,
      bytes: Uint8List.fromList([1, 2]),
    ),
  ]);
}

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = _TestImageHttpOverrides();
  });

  tearDownAll(() {
    HttpOverrides.global = previousHttpOverrides;
  });

  const success = 'Din bild är nu erbjudandets bild.';
  const unknown =
      'Det gick inte att bekräfta uppladdningen. Kontrollera bilden i erbjudandet innan du försöker igen.';
  for (final (scenario, message) in [
    ('applied', success),
    ('legacy', unknown),
    ('raced', unknown),
    ('lost', unknown),
    (
      'source_selected',
      'Din källbild är vald, men kundbilden kunde inte skapas. Spara beskrivningen om den saknas och välj sedan ”Uppdatera erbjudandebilden”.',
    ),
    ('storage_failed', 'Bilden kunde inte sparas. Försök ladda upp den igen.'),
    (
      'moderation_failed',
      'Bildgranskningen kunde inte slutföras. Försök igen om en stund.',
    ),
    ('moderation_rejected', 'Bilden godkändes inte. Välj en annan bild.'),
    (
      'binding_failed',
      'Bilden granskades men kunde inte väljas som källbild. Försök igen.',
    ),
  ]) {
    testWidgets(
      'teacher image upload $scenario gives attempt-specific feedback',
      (tester) async {
        await tester.binding.setSurfaceSize(const Size(1000, 1500));
        addTearDown(() => tester.binding.setSurfaceSize(null));
        FilePicker? previous;
        try {
          previous = FilePicker.platform;
        } catch (_) {}
        FilePicker.platform = _TeacherImagePicker();
        addTearDown(() {
          if (previous != null) {
            FilePicker.platform = previous;
          } else {
            FilePickerIO.registerWith();
          }
        });
        final old = _specialOfferPayload(
          imageCurrent: true,
          image: {
            'media_id': 'media-1',
            'state': 'ready',
            'resolved_url': 'https://cdn.test/old.jpg',
          },
        );
        final next = {
          ...old,
          'usable_image': true,
          'usable_image_source_kind': 'teacher_upload',
          'composite_current': true,
          'active_source_art_generation_id': scenario == 'raced'
              ? 'source-C'
              : 'source-B',
          'active_output_source_art_generation_id': 'source-B',
          'active_output_id': 'output-B',
          'active_media_asset_id': 'media-B',
          'image': {
            'source_art_generation_id': 'source-B',
            'media_id': 'media-B',
            'state': 'ready',
            'resolved_url': 'https://cdn.test/new.jpg',
          },
        };
        final storage = _FakeTokenStorage();
        final client = ApiClient(
          baseUrl: 'http://localhost',
          tokenStorage: storage,
        );
        int uploads = 0;
        int readbacks = 0;
        client.raw.httpClientAdapter = _StubAdapter((options) async {
          if (options.path ==
              '/api/teachers/special-offers/offer-1/key-art/upload') {
            expect(options.method, 'POST');
            expect(options.data, isA<FormData>());
            uploads++;
            if (scenario == 'lost') {
              throw DioException(
                requestOptions: options,
                type: DioExceptionType.receiveTimeout,
              );
            }
            if (scenario == 'legacy') return _jsonResponse(next, 200);
            final receipt = {
              'outcome': scenario == 'raced' ? 'applied' : scenario,
              'generation_id': 'source-B',
              'special_offer_id': 'offer-1',
              'output_id': 'output-B',
              'media_asset_id': 'media-B',
            };
            if (scenario == 'applied' || scenario == 'raced') {
              return _jsonResponse({...next, 'upload_receipt': receipt}, 200);
            }
            return _jsonResponse({
              'detail': {'upload_receipt': receipt},
            }, 409);
          }
          if (options.path ==
              '/api/teachers/special-offers/offer-1/execution') {
            readbacks++;
            expect(options.method, 'GET');
            return _jsonResponse(next, 200);
          }
          return _jsonResponse({}, 200);
        });
        await _pumpTeacherHomeForSpecialOffer(
          tester,
          studioRepo: StudioRepository(client: client),
          tokenStorage: storage,
          specialOfferOverride: teacherSpecialOfferExecutionProvider
              .overrideWith(
                (ref) async => SpecialOfferExecutionState.fromResponse(
                  uploads == 0 ? old : next,
                ),
              ),
        );
        final upload = find.byKey(
          const ValueKey('special-offer-key-art-upload-button'),
        );
        await tester.ensureVisible(upload);
        await tester.tap(upload);
        await tester.pumpAndSettle();
        _drainNetworkImageExceptions(tester);
        expect(uploads, 1);
        expect(readbacks, message == unknown ? 1 : 0);
        expect(find.text(message), findsOneWidget);
        if (message != success) expect(find.text(success), findsNothing);
      },
    );
  }

  testWidgets('Teacher Home uses canonical Swedish product language', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1500));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final tokenStorage = _FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    client.raw.httpClientAdapter = _StubAdapter(
      (options) async => _jsonResponse({}, 200),
    );

    final offer = _specialOfferPayload(
      productTitle: 'Lugn start',
      productDescription: 'En samlad väg in i kursen.',
      productTagline: 'Börja här',
      sellable: true,
      checkoutReady: true,
      activationReady: true,
      activationBlockedReason: null,
      prepared: true,
      commerceStatus: 'ready',
      blockedReason: null,
      imageCurrent: true,
      imageRequired: false,
    );

    await _pumpTeacherHomeForSpecialOffer(
      tester,
      studioRepo: StudioRepository(client: client),
      tokenStorage: tokenStorage,
      specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
        (ref) async => SpecialOfferExecutionState.fromResponse(offer),
      ),
    );

    expect(
      find.text(
        'Hantera dina kurser, publicera nytt innehåll och följ din katalog.',
      ),
      findsOneWidget,
    );
    expect(
      find.text('Hantera erbjudandets bild, pris och aktuella läge.'),
      findsOneWidget,
    );
    expect(find.text('Steg 1'), findsWidgets);
    expect(find.text('Tillgänglig direkt'), findsWidgets);
    expect(find.text('redo att delas'), findsWidgets);
    expect(find.text('Redo för senare aktivering.'), findsOneWidget);

    for (final prohibited in const <String>[
      'Backend',
      'backend',
      'API',
      'Baseline',
      'authority',
      'administrator',
      'provider',
      'transport',
      'token',
      'Tekniska detaljer',
      'request_id',
      'audit_event_id',
      'Tagline',
      'Step',
      'Dropp',
      'Stripe',
    ]) {
      expect(
        find.textContaining(prohibited, findRichText: true),
        findsNothing,
        reason: 'Teacher Home rendered prohibited language: $prohibited',
      );
    }
  });

  testWidgets('teacher can delete a course from teacher home', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1200));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final tokenStorage = _FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    String? deletedPath;

    client.raw.httpClientAdapter = _StubAdapter((options) async {
      if (options.method.toUpperCase() == 'DELETE') {
        deletedPath = options.path;
        return ResponseBody.fromString(
          jsonEncode({'deleted': true}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      }
      return ResponseBody.fromString(
        jsonEncode({}),
        200,
        headers: {
          Headers.contentTypeHeader: ['application/json'],
        },
      );
    });

    final studioRepo = StudioRepository(client: client);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          _testAuthOverride(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://localhost',
              subscriptionsEnabled: false,
            ),
          ),
          tokenStorageProvider.overrideWithValue(tokenStorage),
          appRenderInputsProvider.overrideWith(
            (ref) async => _testAppRenderInputs,
          ),
          studioRepositoryProvider.overrideWithValue(studioRepo),
          studioCoursesProvider.overrideWith(
            (ref) async => [
              const CourseStudio(
                id: 'course-1',
                title: 'Min kurs',
                slug: 'min-kurs',
                courseGroupId: '',
                groupPosition: 0,
                dripEnabled: false,
                dripIntervalDays: null,
                coverMediaId: null,
                cover: null,
                priceAmountCents: null,
              ),
            ],
          ),
          teacherSpecialOfferExecutionProvider.overrideWith(
            (ref) async => null,
          ),
        ],
        child: const MaterialApp(home: TeacherHomeScreen()),
      ),
    );

    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    expect(find.text('Min kurs'), findsWidgets);

    await tester.ensureVisible(find.byTooltip('Ta bort kurs'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Ta bort kurs'));
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    expect(find.text('Ta bort kurs'), findsOneWidget);

    await tester.tap(find.text('Ta bort'));
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    expect(find.byTooltip('Ta bort kurs'), findsNothing);
    expect(deletedPath, '/studio/courses/course-1');
  });

  testWidgets('teacher can send an invitation from teacher home', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1400));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final tokenStorage = _FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    String? postedPath;
    Map<String, dynamic>? postedBody;

    client.raw.httpClientAdapter = _StubAdapter((options) async {
      if (options.method.toUpperCase() == 'POST' &&
          options.path == '/studio/invitations') {
        postedPath = options.path;
        postedBody = Map<String, dynamic>.from(options.data as Map);
        return ResponseBody.fromString(
          jsonEncode({
            'id': 'invitation-1',
            'status': 'active',
            'email': 'demo-edae53d@example.invalid',
            'course_ids': <String>[],
            'membership_duration': {'unit': 'days', 'value': 14},
          }),
          201,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      }
      return ResponseBody.fromString(
        jsonEncode({}),
        200,
        headers: {
          Headers.contentTypeHeader: ['application/json'],
        },
      );
    });

    final studioRepo = StudioRepository(client: client);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          _testAuthOverride(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://localhost',
              subscriptionsEnabled: false,
            ),
          ),
          tokenStorageProvider.overrideWithValue(tokenStorage),
          appRenderInputsProvider.overrideWith(
            (ref) async => _testAppRenderInputs,
          ),
          studioRepositoryProvider.overrideWithValue(studioRepo),
          studioCoursesProvider.overrideWith((ref) async => []),
          teacherSpecialOfferExecutionProvider.overrideWith(
            (ref) async => null,
          ),
        ],
        child: const MaterialApp(home: TeacherHomeScreen()),
      ),
    );

    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('invitation_grant_toggle')),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('invitation_grant_toggle')),
    );
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    await tester.ensureVisible(find.text('Skicka inbjudan'));
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    await tester.enterText(
      find.widgetWithText(TextFormField, 'E-post'),
      'demo-edae53d@example.invalid',
    );
    await tester.enterText(find.widgetWithText(TextFormField, 'Längd'), '14');

    await tester.tap(find.text('Skicka inbjudan'));
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    expect(postedPath, '/studio/invitations');
    expect(postedBody, isNotNull);
    expect(postedBody!['email'], 'demo-edae53d@example.invalid');
    expect(postedBody!['course_ids'], isEmpty);
    expect(postedBody!['free_days'], 14);
    expect(postedBody!.containsKey('free_months'), isFalse);
    expect(
      find.text('Inbjudan skickad till demo-edae53d@example.invalid'),
      findsWidgets,
    );
    final emailField = tester.widget<TextFormField>(
      find.widgetWithText(TextFormField, 'E-post'),
    );
    expect(emailField.controller?.text, isEmpty);
  });

  testWidgets('teacher invitation requires at least one entitlement', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1400));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final tokenStorage = _FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    var postCount = 0;

    client.raw.httpClientAdapter = _StubAdapter((options) async {
      if (options.method.toUpperCase() == 'POST') {
        postCount += 1;
      }
      return ResponseBody.fromString(
        jsonEncode({}),
        200,
        headers: {
          Headers.contentTypeHeader: ['application/json'],
        },
      );
    });

    final studioRepo = StudioRepository(client: client);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          _testAuthOverride(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://localhost',
              subscriptionsEnabled: false,
            ),
          ),
          tokenStorageProvider.overrideWithValue(tokenStorage),
          appRenderInputsProvider.overrideWith(
            (ref) async => _testAppRenderInputs,
          ),
          studioRepositoryProvider.overrideWithValue(studioRepo),
          studioCoursesProvider.overrideWith((ref) async => []),
          teacherSpecialOfferExecutionProvider.overrideWith(
            (ref) async => null,
          ),
        ],
        child: const MaterialApp(home: TeacherHomeScreen()),
      ),
    );

    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('invitation_grant_toggle')),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('invitation_grant_toggle')),
    );
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    await tester.ensureVisible(find.text('Skicka inbjudan'));
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    await tester.enterText(
      find.widgetWithText(TextFormField, 'E-post'),
      'demo-edae53d@example.invalid',
    );

    await tester.tap(
      find.byKey(const ValueKey<String>('invitation_membership_toggle')),
    );
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    await tester.tap(find.text('Skicka inbjudan'));
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    expect(postCount, 0);
    expect(find.text('Du måste välja minst en tillgång'), findsOneWidget);
  });

  testWidgets(
    'teacher can prepare an existing special offer from teacher home',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      var currentOfferPayload = _specialOfferPayload(
        imageCurrent: true,
        imageRequired: false,
        usableImage: true,
        usableImageSourceKind: 'teacher_upload',
        usablePackageDescription: true,
        packageDescriptionSourceKind: 'direct_product_description',
        compositeCurrent: true,
        commerceMappingCurrent: false,
      );
      String? preparedPath;
      Object? preparedBody;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method.toUpperCase() == 'POST' &&
            options.path == '/api/teachers/special-offers/offer-1/prepare') {
          preparedPath = options.path;
          preparedBody = options.data;
          currentOfferPayload = _specialOfferPayload(
            sellable: true,
            checkoutReady: true,
            prepared: true,
            preparedAt: '2026-05-07T12:00:00Z',
            commerceStatus: 'checkout_ready',
            blockedReason: null,
            imageCurrent: true,
            imageRequired: false,
            usableImage: true,
            usableImageSourceKind: 'teacher_upload',
            usablePackageDescription: true,
            packageDescriptionSourceKind: 'direct_product_description',
            compositeCurrent: true,
            commerceMappingCurrent: true,
            campaignReady: true,
            image: const {
              'media_id': 'media-1',
              'state': 'ready',
              'resolved_url': 'https://cdn.test/offer.jpg',
            },
          );
          return ResponseBody.fromString(
            jsonEncode(currentOfferPayload),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        return ResponseBody.fromString(
          jsonEncode({}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      final studioRepo = StudioRepository(client: client);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            _testAuthOverride(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: false,
              ),
            ),
            tokenStorageProvider.overrideWithValue(tokenStorage),
            appRenderInputsProvider.overrideWith(
              (ref) async => _testAppRenderInputs,
            ),
            studioRepositoryProvider.overrideWithValue(studioRepo),
            studioCoursesProvider.overrideWith(
              (ref) async => [
                const CourseStudio(
                  id: 'course-1',
                  title: 'Min kurs',
                  slug: 'min-kurs',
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
            studioCourseFamiliesProvider.overrideWith(
              (ref) async => const <CourseFamilyStudio>[],
            ),
            teacherSpecialOfferExecutionProvider.overrideWith(
              (ref) async =>
                  SpecialOfferExecutionState.fromResponse(currentOfferPayload),
            ),
          ],
          child: const MaterialApp(home: TeacherHomeScreen()),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await _expandSpecialOfferForActions(tester);

      await tester.ensureVisible(find.text('Förbered erbjudande'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(find.text('Förbered erbjudande'), findsOneWidget);
      expect(find.text('249 kr'), findsWidgets);
      expect(find.text('behöver förberedas'), findsWidgets);
      expect(find.text('Köp'), findsNothing);
      expect(find.text('Betala'), findsNothing);

      await tester.tap(find.text('Förbered erbjudande'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(preparedPath, '/api/teachers/special-offers/offer-1/prepare');
      expect(preparedBody, isNull);
      expect(find.text('redo att delas'), findsWidgets);
      expect(find.text('Redo för senare aktivering.'), findsWidgets);
      expect(find.byType(Image), findsWidgets);
      expect(find.text('Köp'), findsNothing);
      expect(find.text('Betala'), findsNothing);
    },
  );

  testWidgets(
    'valid manual image does not show mandatory prepare/generate guidance',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final currentOfferPayload =
          _specialOfferPayload(
            productDescription: 'Lärarens sparade paketbeskrivning',
            packageDescriptionCurrent: const {
              'package_description': 'Lärarens sparade paketbeskrivning',
              'lineage': {'source_kind': 'direct', 'current': true},
            },
          )..addAll(const {
            'usable_image': true,
            'usable_image_source_kind': 'teacher_upload',
            'image_failure_reason': null,
            'usable_package_description': true,
            'package_description_source_kind': 'direct',
            'package_failure_reason': null,
            'generation_context_stale': true,
            'composite_current': false,
            'composite_blocker': 'special_offer_composite_stale',
            'commerce_mapping_current': true,
            'campaign_ready': true,
            'blocker_codes': ['special_offer_composite_stale'],
            'advisory_codes': ['special_offer_generation_context_stale'],
            'primary_blocker': 'special_offer_composite_stale',
          });
      final studioRepo = StudioRepository(client: client);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            _testAuthOverride(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: false,
              ),
            ),
            tokenStorageProvider.overrideWithValue(tokenStorage),
            appRenderInputsProvider.overrideWith(
              (ref) async => _testAppRenderInputs,
            ),
            studioRepositoryProvider.overrideWithValue(studioRepo),
            studioCoursesProvider.overrideWith(
              (ref) async => [
                const CourseStudio(
                  id: 'course-1',
                  title: 'Min kurs',
                  slug: 'min-kurs',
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
            studioCourseFamiliesProvider.overrideWith(
              (ref) async => const <CourseFamilyStudio>[],
            ),
            teacherSpecialOfferExecutionProvider.overrideWith(
              (ref) async =>
                  SpecialOfferExecutionState.fromResponse(currentOfferPayload),
            ),
          ],
          child: const MaterialApp(home: TeacherHomeScreen()),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);
      await _expandSpecialOfferForActions(tester);

      expect(find.text('Generera bild'), findsNothing);
      expect(
        find.text(
          'Lägg till eller välj en bild för erbjudandet. Du kan också generera en bild om du vill.',
        ),
        findsNothing,
      );
      expect(
        find.text(
          'Innehållet har ändrats sedan det genererades. Du kan generera om det om du vill.',
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('special-offer-campaign-section')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('special-offer-campaign-locked')),
        findsNothing,
      );
    },
  );

  testWidgets(
    'active current special offer shows current image state and regenerates from teacher home',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final currentOfferPayload = _specialOfferPayload(
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer.jpg',
        },
      );
      String? regeneratePath;
      String? regenerateMethod;
      Object? regenerateBody;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method.toUpperCase() == 'POST' &&
            options.path ==
                '/api/teachers/special-offers/offer-1/execution/regenerate') {
          regeneratePath = options.path;
          regenerateMethod = options.method;
          regenerateBody = options.data;
          return ResponseBody.fromString(
            jsonEncode(currentOfferPayload),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        return ResponseBody.fromString(
          jsonEncode({}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      final studioRepo = StudioRepository(client: client);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            _testAuthOverride(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: false,
              ),
            ),
            tokenStorageProvider.overrideWithValue(tokenStorage),
            appRenderInputsProvider.overrideWith(
              (ref) async => _testAppRenderInputs,
            ),
            studioRepositoryProvider.overrideWithValue(studioRepo),
            studioCoursesProvider.overrideWith(
              (ref) async => [
                const CourseStudio(
                  id: 'course-1',
                  title: 'Min kurs',
                  slug: 'min-kurs',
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
            studioCourseFamiliesProvider.overrideWith(
              (ref) async => const <CourseFamilyStudio>[],
            ),
            teacherSpecialOfferExecutionProvider.overrideWith(
              (ref) async =>
                  SpecialOfferExecutionState.fromResponse(currentOfferPayload),
            ),
          ],
          child: const MaterialApp(home: TeacherHomeScreen()),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await _expandSpecialOfferForActions(tester);

      await tester.ensureVisible(find.text('Gör ny bild'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(find.text('bild aktuell'), findsWidgets);
      expect(find.text('bild behöver uppdateras'), findsNothing);
      expect(find.text('Gör ny bild'), findsOneWidget);
      expect(find.text('Generera bild'), findsNothing);
      expect(find.text('Köp'), findsNothing);
      expect(find.text('Betala'), findsNothing);

      await tester.tap(find.text('Gör ny bild'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(
        find.text(
          'Detta kommer ersätta den nuvarande bilden. Vill du fortsätta?',
        ),
        findsOneWidget,
      );

      await tester.tap(find.text('Fortsätt'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(
        regeneratePath,
        '/api/teachers/special-offers/offer-1/execution/regenerate',
      );
      expect(regenerateMethod, 'POST');
      expect(regenerateMethod, isNot('DELETE'));
      expect(regenerateBody, {'confirm_overwrite': true});
      expect(find.text('Bildgenereringen startade.'), findsOneWidget);
      expect(find.text('Köp'), findsNothing);
      expect(find.text('Betala'), findsNothing);
    },
  );

  testWidgets(
    'active shareable special offer creates and copies an opaque share link',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final clipboardWrites = <String>[];
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, (call) async {
            if (call.method == 'Clipboard.setData') {
              final data = Map<Object?, Object?>.from(call.arguments as Map);
              clipboardWrites.add(data['text']! as String);
              return null;
            }
            return null;
          });
      addTearDown(
        () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(SystemChannels.platform, null),
      );

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final currentOfferPayload = _specialOfferPayload(
        sellable: true,
        checkoutReady: true,
        commerceStatus: 'checkout_ready',
        blockedReason: null,
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer.jpg',
        },
      );
      String? sharePath;
      Object? shareBody;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method.toUpperCase() == 'POST' &&
            options.path == '/api/teachers/special-offers/offer-1/share-link') {
          sharePath = options.path;
          shareBody = options.data;
          return _jsonResponse({
            'special_offer_id': 'offer-1',
            'share_url':
                'https://aveli.test/offers/offer-1?offer_link=opaque-token',
            'expires_at': '2026-06-30T00:00:00Z',
          }, 201);
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async =>
              SpecialOfferExecutionState.fromResponse(currentOfferPayload),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.ensureVisible(find.text('Kopiera erbjudandelänk'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.tap(find.text('Kopiera erbjudandelänk'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(sharePath, '/api/teachers/special-offers/offer-1/share-link');
      expect(shareBody, isNull);
      expect(clipboardWrites, [
        'https://aveli.test/offers/offer-1?offer_link=opaque-token',
      ]);
      expect(find.text('Erbjudandelänken kopierades.'), findsOneWidget);
      expect(
        find.text('https://aveli.test/offers/offer-1?offer_link=opaque-token'),
        findsOneWidget,
      );
      expect(find.textContaining('Giltig till'), findsOneWidget);
      expect(find.text('Kopiera'), findsOneWidget);
      expect(find.text('Öppna länk'), findsOneWidget);
    },
  );

  testWidgets(
    'share-link dialog shows manual copy when automatic clipboard copy fails',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final clipboardWrites = <String>[];
      var clipboardCallCount = 0;
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, (call) async {
            if (call.method == 'Clipboard.setData') {
              clipboardCallCount += 1;
              final data = Map<Object?, Object?>.from(call.arguments as Map);
              clipboardWrites.add(data['text']! as String);
              if (clipboardCallCount == 1) {
                throw PlatformException(code: 'clipboard_unavailable');
              }
              return null;
            }
            return null;
          });
      addTearDown(
        () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(SystemChannels.platform, null),
      );

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final currentOfferPayload = _specialOfferPayload(
        sellable: true,
        checkoutReady: true,
        commerceStatus: 'checkout_ready',
        blockedReason: null,
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer.jpg',
        },
      );

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method.toUpperCase() == 'POST' &&
            options.path == '/api/teachers/special-offers/offer-1/share-link') {
          return _jsonResponse({
            'special_offer_id': 'offer-1',
            'share_url':
                'https://aveli.test/offers/offer-1?offer_link=opaque-token',
            'expires_at': '2026-06-30T00:00:00Z',
          }, 201);
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async =>
              SpecialOfferExecutionState.fromResponse(currentOfferPayload),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.ensureVisible(find.text('Kopiera erbjudandelänk'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.tap(find.text('Kopiera erbjudandelänk'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(clipboardCallCount, 1);
      expect(
        find.text('Länken skapades men kunde inte kopieras.'),
        findsOneWidget,
      );
      expect(
        find.text('https://aveli.test/offers/offer-1?offer_link=opaque-token'),
        findsOneWidget,
      );

      await tester.tap(find.text('Kopiera'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(clipboardCallCount, 2);
      expect(clipboardWrites, [
        'https://aveli.test/offers/offer-1?offer_link=opaque-token',
        'https://aveli.test/offers/offer-1?offer_link=opaque-token',
      ]);
      expect(find.text('Erbjudandelänken kopierades.'), findsOneWidget);
    },
  );

  testWidgets(
    'special offer regenerate image shows backend error and refreshes state',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final currentOfferPayload = _specialOfferPayload(
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer.jpg',
        },
      );
      final requests = <RequestOptions>[];
      var specialOfferReads = 0;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        requests.add(options);
        if (options.method.toUpperCase() == 'POST' &&
            options.path ==
                '/api/teachers/special-offers/offer-1/execution/regenerate') {
          return _specialOfferErrorResponse('campaign_provider_failed', 503);
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async {
            specialOfferReads += 1;
            return SpecialOfferExecutionState.fromResponse(currentOfferPayload);
          },
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.ensureVisible(find.text('Gör ny bild'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.tap(find.text('Gör ny bild'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.tap(find.text('Fortsätt'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      final regenerateRequests = requests
          .where(
            (request) =>
                request.path ==
                '/api/teachers/special-offers/offer-1/execution/regenerate',
          )
          .toList();
      expect(regenerateRequests, hasLength(1));
      expect(
        find.text('Bilden kunde inte skapas just nu. Försök igen om en stund.'),
        findsOneWidget,
      );
      expect(specialOfferReads, greaterThanOrEqualTo(2));
    },
  );

  testWidgets(
    'special offer regenerate outlives generic timeout without false failure',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final currentOfferPayload = _specialOfferPayload(
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer-1.jpg',
        },
      );
      final regeneratedOfferPayload = <String, Object?>{
        ..._specialOfferPayload(
          imageCurrent: true,
          imageRequired: false,
          compositeCurrent: true,
          usableImage: true,
          image: const {
            'media_id': 'media-2',
            'state': 'ready',
            'resolved_url': 'https://cdn.test/offer-2.jpg',
          },
        ),
        'active_output_id': 'output-2',
        'active_media_asset_id': 'media-2',
      };
      Duration? regenerateConnectTimeout;
      Duration? regenerateReceiveTimeout;
      var canonicalPayload = currentOfferPayload;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method.toUpperCase() == 'POST' &&
            options.path ==
                '/api/teachers/special-offers/offer-1/execution/regenerate') {
          regenerateConnectTimeout = options.connectTimeout;
          regenerateReceiveTimeout = options.receiveTimeout;
          canonicalPayload = regeneratedOfferPayload;
          if ((options.connectTimeout ?? Duration.zero) <= kApiConnectTimeout ||
              (options.receiveTimeout ?? Duration.zero) <= kApiReceiveTimeout) {
            throw DioException(
              requestOptions: options,
              type: DioExceptionType.connectionTimeout,
              message: 'simulated successful backend after generic timeout',
            );
          }
          return _jsonResponse(regeneratedOfferPayload, 200);
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);
      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async =>
              SpecialOfferExecutionState.fromResponse(canonicalPayload),
        ),
      );

      await tester.ensureVisible(find.text('Gör ny bild'));
      await tester.tap(find.text('Gör ny bild'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);
      await tester.tap(find.text('Fortsätt'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(
        find.text(
          'Kunde inte generera bild. Försök igen eller kontrollera erbjudandets status.',
        ),
        findsNothing,
      );
      expect(find.text('Bildgenereringen startade.'), findsOneWidget);
      expect(
        regenerateConnectTimeout,
        greaterThan(const Duration(seconds: 120)),
      );
      expect(
        regenerateReceiveTimeout,
        greaterThan(const Duration(seconds: 120)),
      );
      expect(client.raw.options.connectTimeout, kApiConnectTimeout);
      expect(client.raw.options.receiveTimeout, kApiReceiveTimeout);
    },
  );

  testWidgets(
    'special offer regenerate timeout refetches completed canonical state',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final currentOfferPayload = _specialOfferPayload(
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer-1.jpg',
        },
      );
      final regeneratedOfferPayload = <String, Object?>{
        ..._specialOfferPayload(
          imageCurrent: true,
          imageRequired: false,
          compositeCurrent: true,
          usableImage: true,
          image: const {
            'media_id': 'media-2',
            'state': 'ready',
            'resolved_url': 'https://cdn.test/offer-2.jpg',
          },
        ),
        'active_output_id': 'output-2',
        'active_media_asset_id': 'media-2',
      };
      var canonicalPayload = currentOfferPayload;
      var canonicalReads = 0;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method.toUpperCase() == 'POST' &&
            options.path ==
                '/api/teachers/special-offers/offer-1/execution/regenerate') {
          canonicalPayload = regeneratedOfferPayload;
          throw DioException(
            requestOptions: options,
            type: DioExceptionType.receiveTimeout,
            message: 'simulated ambiguous response after backend completion',
          );
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);
      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async {
            canonicalReads += 1;
            return SpecialOfferExecutionState.fromResponse(canonicalPayload);
          },
        ),
      );

      await tester.ensureVisible(find.text('Gör ny bild'));
      await tester.tap(find.text('Gör ny bild'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);
      await tester.tap(find.text('Fortsätt'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(canonicalReads, greaterThanOrEqualTo(2));
      expect(find.text('Bildgenereringen startade.'), findsOneWidget);
      expect(
        find.text(
          'Kunde inte generera bild. Försök igen eller kontrollera erbjudandets status.',
        ),
        findsNothing,
      );
    },
  );

  testWidgets(
    'special offer regenerate unresolved timeout gives truthful Swedish copy',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final currentOfferPayload = _specialOfferPayload(
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer-1.jpg',
        },
      );

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method.toUpperCase() == 'POST' &&
            options.path ==
                '/api/teachers/special-offers/offer-1/execution/regenerate') {
          throw DioException(
            requestOptions: options,
            type: DioExceptionType.connectionError,
            message: 'simulated ambiguous connection result',
          );
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);
      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async =>
              SpecialOfferExecutionState.fromResponse(currentOfferPayload),
        ),
      );

      await tester.ensureVisible(find.text('Gör ny bild'));
      await tester.tap(find.text('Gör ny bild'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);
      await tester.tap(find.text('Fortsätt'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(
        find.text(
          'Vi kan ännu inte se om bilden blev klar. Vänta en stund och kontrollera igen innan du startar en ny generering.',
        ),
        findsOneWidget,
      );
      expect(
        find.text(
          'Kunde inte generera bild. Försök igen eller kontrollera erbjudandets status.',
        ),
        findsNothing,
      );
    },
  );

  testWidgets(
    'special offer regenerate image ignores duplicate clicks while request is running',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final currentOfferPayload = _specialOfferPayload(
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer.jpg',
        },
      );
      final regenerateCompleter = Completer<ResponseBody>();
      var regenerateRequests = 0;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method.toUpperCase() == 'POST' &&
            options.path ==
                '/api/teachers/special-offers/offer-1/execution/regenerate') {
          regenerateRequests += 1;
          return regenerateCompleter.future;
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async =>
              SpecialOfferExecutionState.fromResponse(currentOfferPayload),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.ensureVisible(find.text('Gör ny bild'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.tap(find.text('Gör ny bild'));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.tap(find.text('Fortsätt'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      _drainNetworkImageExceptions(tester);

      expect(regenerateRequests, 1);
      await tester.tap(find.text('Gör ny bild...'));
      await tester.pump();
      _drainNetworkImageExceptions(tester);
      expect(regenerateRequests, 1);

      regenerateCompleter.complete(_jsonResponse(currentOfferPayload, 200));
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(find.text('Bildgenereringen startade.'), findsOneWidget);
      expect(regenerateRequests, 1);
    },
  );

  testWidgets(
    'special offer generate image shows success, refreshes state, and calls execution once',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final requests = <RequestOptions>[];
      var currentOfferPayload = _specialOfferPayload();
      var specialOfferReads = 0;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        requests.add(options);
        if (options.method.toUpperCase() == 'POST' &&
            options.path ==
                '/api/teachers/special-offers/offer-1/execution/generate') {
          currentOfferPayload = _specialOfferPayload(
            imageCurrent: true,
            imageRequired: false,
            image: const {
              'media_id': 'media-1',
              'state': 'ready',
              'resolved_url': 'https://cdn.test/offer.jpg',
            },
          );
          return _jsonResponse(currentOfferPayload, 200);
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async {
            specialOfferReads += 1;
            return SpecialOfferExecutionState.fromResponse(currentOfferPayload);
          },
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await _tapSpecialOfferGenerateImage(tester);

      final generateRequests = requests
          .where(
            (request) =>
                request.path ==
                '/api/teachers/special-offers/offer-1/execution/generate',
          )
          .toList();
      expect(find.text('Bildgenereringen startade.'), findsOneWidget);
      expect(generateRequests, hasLength(1));
      expect(generateRequests.single.method, 'POST');
      expect(generateRequests.single.data, isNull);
      expect(specialOfferReads, greaterThanOrEqualTo(2));
      expect(
        requests.any(
          (request) =>
              request.path.contains('/prepare') ||
              request.path.contains('/key-art/'),
        ),
        isFalse,
      );
      expect(find.text('Köp'), findsNothing);
      expect(find.text('Betala'), findsNothing);
    },
  );

  testWidgets(
    'special offer generate image refetches stale no-output state before posting',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final staleOfferPayload = _specialOfferPayload();
      final currentOfferPayload = _specialOfferPayload(
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer.jpg',
        },
      );
      final requests = <RequestOptions>[];
      var specialOfferReads = 0;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        requests.add(options);
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async {
            specialOfferReads += 1;
            return SpecialOfferExecutionState.fromResponse(
              specialOfferReads == 1 ? staleOfferPayload : currentOfferPayload,
            );
          },
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(find.text('Generera bild'), findsOneWidget);

      await _tapSpecialOfferGenerateImage(tester);

      expect(
        requests.where(
          (request) =>
              request.path ==
              '/api/teachers/special-offers/offer-1/execution/generate',
        ),
        isEmpty,
      );
      expect(
        find.text('Erbjudandebilden är redan skapad. Använd Gör ny bild.'),
        findsOneWidget,
      );
      expect(specialOfferReads, greaterThanOrEqualTo(2));
      expect(find.text('Gör ny bild'), findsWidgets);
    },
  );

  testWidgets(
    'prepared special offer generate image success does not look inactive',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final requests = <RequestOptions>[];
      var currentOfferPayload = _specialOfferPayload(
        lifecycleStatus: 'prepared',
        prepared: true,
        preparedAt: '2026-05-07T12:00:00Z',
        sellable: true,
        commerceStatus: 'image_required',
        blockedReason: 'image_required',
      );

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        requests.add(options);
        if (options.method.toUpperCase() == 'POST' &&
            options.path ==
                '/api/teachers/special-offers/offer-1/execution/generate') {
          currentOfferPayload = _specialOfferPayload(
            lifecycleStatus: 'prepared',
            prepared: true,
            preparedAt: '2026-05-07T12:00:00Z',
            sellable: true,
            activationReady: true,
            activationBlockedReason: null,
            commerceStatus: 'activation_required',
            blockedReason: 'activation_required',
            imageCurrent: true,
            imageRequired: false,
            image: const {
              'media_id': 'media-1',
              'state': 'ready',
              'resolved_url': 'https://cdn.test/offer.jpg',
            },
          );
          return _jsonResponse(currentOfferPayload, 200);
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async =>
              SpecialOfferExecutionState.fromResponse(currentOfferPayload),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await _tapSpecialOfferGenerateImage(tester);

      expect(find.text('Bildgenereringen startade.'), findsOneWidget);
      expect(
        find.text(
          'Erbjudandet är inte längre aktivt. Aktivera erbjudandet innan du genererar bild.',
        ),
        findsNothing,
      );
      expect(
        requests
            .where(
              (request) =>
                  request.path ==
                  '/api/teachers/special-offers/offer-1/execution/generate',
            )
            .length,
        1,
      );
    },
  );

  void testSpecialOfferGenerateFailureMessage(
    String description, {
    required Future<ResponseBody> Function() response,
    required String expectedMessage,
  }) {
    testWidgets(description, (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final requests = <RequestOptions>[];
      final currentOfferPayload = _specialOfferPayload();
      var specialOfferReads = 0;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        requests.add(options);
        if (options.method.toUpperCase() == 'POST' &&
            options.path ==
                '/api/teachers/special-offers/offer-1/execution/generate') {
          return response();
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async {
            specialOfferReads += 1;
            return SpecialOfferExecutionState.fromResponse(currentOfferPayload);
          },
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await _tapSpecialOfferGenerateImage(tester);

      final generateRequests = requests
          .where(
            (request) =>
                request.path ==
                '/api/teachers/special-offers/offer-1/execution/generate',
          )
          .toList();
      expect(find.text(expectedMessage), findsOneWidget);
      expect(generateRequests, hasLength(1));
      expect(specialOfferReads, greaterThanOrEqualTo(2));
      expect(
        requests.any(
          (request) =>
              request.path.contains('/prepare') ||
              request.path.contains('/key-art/'),
        ),
        isFalse,
      );
      expect(find.text('Köp'), findsNothing);
      expect(find.text('Betala'), findsNothing);
    });
  }

  testSpecialOfferGenerateFailureMessage(
    'special offer generate image shows generic backend error instead of swallowing',
    response: () async =>
        _specialOfferErrorResponse('unexpected_backend_error', 409),
    expectedMessage:
        'Kunde inte generera bild. Försök igen eller kontrollera erbjudandets status.',
  );

  testSpecialOfferGenerateFailureMessage(
    'special offer generate image shows inactive archived offer message',
    response: () async => _specialOfferErrorResponse('offer_not_active', 409),
    expectedMessage:
        'Erbjudandet är inte längre aktivt. Aktivera erbjudandet innan du genererar bild.',
  );

  testSpecialOfferGenerateFailureMessage(
    'special offer generate image shows permission failure message',
    response: () async => _jsonResponse({'detail': 'forbidden'}, 403),
    expectedMessage: 'Du saknar behörighet att generera bild för erbjudandet.',
  );

  testSpecialOfferGenerateFailureMessage(
    'special offer generate image shows readiness refusal message',
    response: () async =>
        _specialOfferErrorResponse('campaign_reference_not_ready', 409),
    expectedMessage:
        'Erbjudandet saknar färdiga kursbilder eller är inte redo för bildgenerering.',
  );

  testSpecialOfferGenerateFailureMessage(
    'special offer generate image shows provider runtime failure message',
    response: () async =>
        _specialOfferErrorResponse('campaign_provider_failed', 503),
    expectedMessage:
        'Bilden kunde inte skapas just nu. Försök igen om en stund.',
  );

  testWidgets(
    'special offer activation posts backend lifecycle action and surfaces success',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final requests = <RequestOptions>[];
      var currentOfferPayload = _specialOfferPayload(
        lifecycleStatus: 'prepared',
        sellable: true,
        prepared: true,
        preparedAt: '2026-05-07T12:00:00Z',
        checkoutReady: false,
        activationReady: true,
        activationBlockedReason: null,
        commerceStatus: 'activation_required',
        blockedReason: 'activation_required',
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer.jpg',
        },
      );
      var specialOfferReads = 0;

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        requests.add(options);
        if (options.method.toUpperCase() == 'POST' &&
            options.path == '/api/teachers/special-offers/offer-1/activate') {
          currentOfferPayload = _specialOfferPayload(
            lifecycleStatus: 'active',
            sellable: true,
            prepared: true,
            preparedAt: '2026-05-07T12:00:00Z',
            checkoutReady: true,
            activationReady: true,
            activationBlockedReason: null,
            commerceStatus: 'checkout_ready',
            blockedReason: null,
            imageCurrent: true,
            imageRequired: false,
            image: const {
              'media_id': 'media-1',
              'state': 'ready',
              'resolved_url': 'https://cdn.test/offer.jpg',
            },
          );
          return _jsonResponse(currentOfferPayload, 200);
        }
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async {
            specialOfferReads += 1;
            return SpecialOfferExecutionState.fromResponse(currentOfferPayload);
          },
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(find.text('redo att aktiveras'), findsWidgets);
      expect(find.text('Erbjudandet är redo att aktiveras.'), findsOneWidget);

      await tester.ensureVisible(find.text('Aktivera erbjudande'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Aktivera erbjudande'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      _drainNetworkImageExceptions(tester);

      final activateRequests = requests
          .where(
            (request) =>
                request.path == '/api/teachers/special-offers/offer-1/activate',
          )
          .toList();
      expect(find.text('Erbjudandet aktiverades.'), findsOneWidget);
      expect(activateRequests, hasLength(1));
      expect(activateRequests.single.method, 'POST');
      expect(activateRequests.single.data, {'reason_code': 'teacher_activate'});
      expect(specialOfferReads, greaterThanOrEqualTo(2));
    },
  );

  testWidgets(
    'special offer activation blocker is visible and does not post when disabled',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final requests = <RequestOptions>[];
      final currentOfferPayload = _specialOfferPayload(
        lifecycleStatus: 'prepared',
        sellable: true,
        prepared: true,
        preparedAt: '2026-05-07T12:00:00Z',
        activationReady: false,
        activationBlockedReason: 'package_description_not_current',
        commerceStatus: 'package_description_not_current',
        blockedReason: 'package_description_not_current',
        productDescriptionReady: false,
        productSurfaceReadyForDiscovery: false,
        imageCurrent: true,
        imageRequired: false,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer.jpg',
        },
      );

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        requests.add(options);
        return _jsonResponse({}, 200);
      });

      final studioRepo = StudioRepository(client: client);

      await _pumpTeacherHomeForSpecialOffer(
        tester,
        studioRepo: studioRepo,
        tokenStorage: tokenStorage,
        specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async =>
              SpecialOfferExecutionState.fromResponse(currentOfferPayload),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(find.text('behöver kompletteras'), findsWidgets);
      expect(
        find.text('Specialerbjudandet kräver uppdaterad paketbeskrivning.'),
        findsOneWidget,
      );
      expect(find.text('Aktivera erbjudande'), findsOneWidget);

      await tester.tap(find.text('Aktivera erbjudande'), warnIfMissed: false);
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(
        requests.any(
          (request) =>
              request.path == '/api/teachers/special-offers/offer-1/activate',
        ),
        isFalse,
      );
    },
  );

  const writtenText =
      'Det här är lärarens egen paketbeskrivning. Här kan eleverna läsa om kurserna och vad de kommer att få öva på.';
  const suggestedText =
      'Det här är ett frivilligt textförslag som läraren själv kan redigera innan beskrivningen sparas på erbjudandet.';
  final editor = find.byKey(
    const ValueKey('special-offer-package-description-editor'),
  );

  Future<void> tapVisible(WidgetTester tester, Finder finder) async {
    await tester.ensureVisible(finder);
    await tester.pumpAndSettle();
    await tester.tap(finder);
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);
  }

  Future<void> openDescription(
    WidgetTester tester,
    Future<ResponseBody> Function(RequestOptions) handler, {
    String? current,
  }) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1500));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final storage = _FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: storage,
    );
    client.raw.httpClientAdapter = _StubAdapter(handler);
    final offer = _specialOfferPayload(
      packageDescriptionCurrent: current == null
          ? null
          : {
              'package_description': current,
              'lineage': {'current': true},
            },
    );
    await _pumpTeacherHomeForSpecialOffer(
      tester,
      studioRepo: StudioRepository(client: client),
      tokenStorage: storage,
      specialOfferOverride: teacherSpecialOfferExecutionProvider.overrideWith(
        (ref) async => SpecialOfferExecutionState.fromResponse(offer),
      ),
    );
    await tapVisible(
      tester,
      find.text(
        current == null
            ? 'Skriv paketbeskrivning'
            : 'Redigera paketbeskrivning',
      ),
    );
  }

  testWidgets(
    'special offer package description keeps the manual draft after session refresh and retries only on Save',
    (tester) async {
      final writes = <RequestOptions>[];
      var refreshed = 0;
      await openDescription(tester, (request) async {
        if (request.path.endsWith('/package-description') &&
            request.method == 'PUT') {
          writes.add(request);
          return writes.length == 1
              ? _jsonResponse({'detail': 'unauthenticated'}, 401)
              : _jsonResponse(_specialOfferPayload(), 200);
        }
        if (request.path == '/auth/refresh') {
          refreshed++;
          return _jsonResponse({
            'recovery_version': AuthSessionRecoveryDecision.version,
            'outcome': 'session_refreshed',
            'authentication_state': 'authenticated',
            'retry_permitted': false,
            'reauthentication_required': false,
            'next_action': 'read_entry_state',
            'error_code': null,
            'clear_local_session': false,
            'reread_entry_state': true,
            'access_token': 'test-access',
            'refresh_token': 'test-refresh',
            'token_type': 'bearer',
          }, 200);
        }
        expect(request.path.endsWith('/package-description/generate'), isFalse);
        return _jsonResponse({}, 200);
      });
      await tester.enterText(editor, writtenText);
      await tapVisible(tester, find.text('Spara beskrivningen'));
      expect(writes, hasLength(1));
      expect(refreshed, 1);
      expect(tester.widget<TextField>(editor).controller!.text, writtenText);
      expect(find.textContaining('Din text finns kvar.'), findsOneWidget);
      await tapVisible(tester, find.text('Spara beskrivningen'));
      expect(writes, hasLength(2));
      expect(writes.last.data, writes.first.data);
      expect(writes.last.data['package_description'], writtenText);
      expect(editor, findsNothing);
      expect(find.text('Din paketbeskrivning är sparad.'), findsOneWidget);
    },
  );

  testWidgets(
    'special offer package description suggestion is optional and saves only on explicit approval',
    (tester) async {
      final writes = <RequestOptions>[];
      final suggestions = <RequestOptions>[];
      await openDescription(tester, (request) async {
        if (request.path.endsWith('/package-description/generate')) {
          suggestions.add(request);
          return _jsonResponse({'suggestion': suggestedText}, 200);
        }
        if (request.method == 'PUT') writes.add(request);
        return _jsonResponse(_specialOfferPayload(), 200);
      }, current: writtenText);
      await tapVisible(tester, find.text('Skrivhjälp (valfritt)'));
      await tester.enterText(
        find.byKey(
          const ValueKey('special-offer-package-description-guidance-field'),
        ),
        'Mjukare ton',
      );
      await tapVisible(tester, find.text('Föreslå text'));
      expect(suggestions.single.data['suggestion_only'], true);
      expect(
        suggestions.single.data['teacher_description_guidance'],
        'Mjukare ton',
      );
      expect(tester.widget<TextField>(editor).controller!.text, writtenText);
      await tapVisible(tester, find.text('Använd förslaget i min text'));
      expect(tester.widget<TextField>(editor).controller!.text, suggestedText);
      expect(writes, isEmpty);
      await tester.enterText(editor, '$suggestedText En egen avslutning.');
      await tapVisible(tester, find.text('Spara beskrivningen'));
      expect(
        writes.single.data['package_description'],
        '$suggestedText En egen avslutning.',
      );
    },
  );

  testWidgets(
    'special offer package description moderation error preserves text',
    (tester) async {
      await openDescription(tester, (request) async {
        if (request.path.endsWith('/package-description/generate')) {
          return _jsonResponse({
            'detail': {'error_code': 'package_description_moderation_rejected'},
          }, 409);
        }
        return _jsonResponse({}, 200);
      });
      await tester.enterText(editor, writtenText);
      await tapVisible(tester, find.text('Skrivhjälp (valfritt)'));
      await tapVisible(tester, find.text('Föreslå text'));
      expect(
        find.text('Paketbeskrivningen kunde inte godkännas.'),
        findsOneWidget,
      );
      expect(tester.widget<TextField>(editor).controller!.text, writtenText);
    },
  );

  testWidgets(
    'special offer package description prevents duplicate suggestion requests',
    (tester) async {
      final pending = Completer<ResponseBody>();
      var requests = 0;
      await openDescription(tester, (request) async {
        if (request.path.endsWith('/package-description/generate')) {
          requests++;
          return pending.future;
        }
        return _jsonResponse({}, 200);
      });
      await tapVisible(tester, find.text('Skrivhjälp (valfritt)'));
      await tapVisible(tester, find.text('Föreslå text'));
      await tapVisible(tester, find.text('Hämtar förslag…'));
      expect(requests, 1);
      pending.complete(_jsonResponse({'suggestion': suggestedText}, 200));
      await tester.pumpAndSettle();
      expect(find.text('Använd förslaget i min text'), findsOneWidget);
    },
  );

  testWidgets(
    'special offer expand collapse is local and preserves backend image display',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      final apiCalls = <String>[];
      final currentOfferPayload = _specialOfferPayload(
        activeCompositorVersion: 'landscape_luxury_v1',
        activeOutputWidth: 1600,
        activeOutputHeight: 1000,
        activeOutputAspectRatio: 1.6,
        imageCurrent: false,
        imageRequired: true,
        image: const {
          'media_id': 'media-1',
          'state': 'ready',
          'resolved_url': 'https://cdn.test/offer.jpg',
          'compositor_version': 'landscape_luxury_v1',
          'output_width': 1600,
          'output_height': 1000,
          'aspect_ratio': 1.6,
        },
      );

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        apiCalls.add('${options.method.toUpperCase()} ${options.path}');
        return ResponseBody.fromString(
          jsonEncode({}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      final studioRepo = StudioRepository(client: client);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            _testAuthOverride(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: false,
              ),
            ),
            tokenStorageProvider.overrideWithValue(tokenStorage),
            appRenderInputsProvider.overrideWith(
              (ref) async => _testAppRenderInputs,
            ),
            studioRepositoryProvider.overrideWithValue(studioRepo),
            studioCoursesProvider.overrideWith(
              (ref) async => [
                const CourseStudio(
                  id: 'course-1',
                  title: 'Min kurs',
                  slug: 'min-kurs',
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
            studioCourseFamiliesProvider.overrideWith(
              (ref) async => const <CourseFamilyStudio>[],
            ),
            teacherSpecialOfferExecutionProvider.overrideWith(
              (ref) async =>
                  SpecialOfferExecutionState.fromResponse(currentOfferPayload),
            ),
          ],
          child: const MaterialApp(home: TeacherHomeScreen()),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(
        find.byKey(const ValueKey('special-offer-compact-surface')),
        findsOneWidget,
      );
      await _expandSpecialOfferForActions(tester);
      expect(
        find.byKey(const ValueKey('special-offer-expanded-surface')),
        findsOneWidget,
      );
      expect(find.text('Backend title'), findsOneWidget);
      expect(find.text('Backend description'), findsOneWidget);
      expect(find.text('Backend tagline'), findsOneWidget);
      expect(find.text('249 kr'), findsWidgets);
      expect(find.text('bild behöver uppdateras'), findsWidgets);
      expect(find.text('Köp'), findsNothing);
      expect(find.text('Betala'), findsNothing);
      expect(apiCalls, isEmpty);

      var image = tester.widget<Image>(
        find.byKey(const ValueKey('special-offer-backend-image')),
      );
      expect(image.fit, BoxFit.contain);
      _expectSpecialOfferFrameAspectRatio(
        tester,
        frameKey: 'special-offer-expanded-image-frame',
        aspectRatio: 1.6,
      );

      await tester.tap(
        find.byKey(const ValueKey('special-offer-collapse-button')),
      );
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(
        find.byKey(const ValueKey('special-offer-compact-surface')),
        findsOneWidget,
      );
      expect(find.text('Visa stor vy'), findsOneWidget);
      expect(apiCalls, isEmpty);

      image = tester.widget<Image>(
        find.byKey(const ValueKey('special-offer-backend-image')),
      );
      expect(image.fit, BoxFit.contain);
      _expectSpecialOfferFrameAspectRatio(
        tester,
        frameKey: 'special-offer-compact-image-frame',
        aspectRatio: 1.6,
      );

      await tester.tap(
        find.byKey(const ValueKey('special-offer-expand-button')),
      );
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      expect(
        find.byKey(const ValueKey('special-offer-expanded-surface')),
        findsOneWidget,
      );
      expect(apiCalls, isEmpty);
    },
  );

  testWidgets('archived special offer does not expose regenerate action', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1500));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final tokenStorage = _FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    final currentOfferPayload = _specialOfferPayload(
      lifecycleStatus: 'archived',
      commerceStatus: 'offer_not_active',
      blockedReason: 'offer_not_active',
      imageCurrent: true,
      imageRequired: false,
      image: const {
        'media_id': 'media-1',
        'state': 'ready',
        'resolved_url': 'https://cdn.test/offer.jpg',
      },
    );

    final studioRepo = StudioRepository(client: client);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          _testAuthOverride(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://localhost',
              subscriptionsEnabled: false,
            ),
          ),
          tokenStorageProvider.overrideWithValue(tokenStorage),
          appRenderInputsProvider.overrideWith(
            (ref) async => _testAppRenderInputs,
          ),
          studioRepositoryProvider.overrideWithValue(studioRepo),
          studioCoursesProvider.overrideWith(
            (ref) async => [
              const CourseStudio(
                id: 'course-1',
                title: 'Min kurs',
                slug: 'min-kurs',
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
          teacherSpecialOfferExecutionProvider.overrideWith(
            (ref) async =>
                SpecialOfferExecutionState.fromResponse(currentOfferPayload),
          ),
        ],
        child: const MaterialApp(home: TeacherHomeScreen()),
      ),
    );

    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    expect(find.text('arkiverat'), findsWidgets);
    expect(find.text('Redigera erbjudande'), findsNothing);
    expect(find.text('Gör ny bild'), findsNothing);
    expect(find.text('Generera bild'), findsNothing);
    expect(find.text('Förbered erbjudande'), findsNothing);
    expect(find.text('Arkivera erbjudande'), findsNothing);
    expect(find.text('Köp'), findsNothing);
    expect(find.text('Betala'), findsNothing);
  });

  testWidgets('draft special offer shows backend lifecycle work actions', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1500));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final tokenStorage = _FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    final currentOfferPayload = _specialOfferPayload(
      lifecycleStatus: 'draft',
      commerceStatus: 'prepare_required',
      blockedReason: 'prepare_required',
      activationBlockedReason: 'activation_requires_prepared',
    );

    final studioRepo = StudioRepository(client: client);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          _testAuthOverride(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://localhost',
              subscriptionsEnabled: false,
            ),
          ),
          tokenStorageProvider.overrideWithValue(tokenStorage),
          appRenderInputsProvider.overrideWith(
            (ref) async => _testAppRenderInputs,
          ),
          studioRepositoryProvider.overrideWithValue(studioRepo),
          studioCoursesProvider.overrideWith(
            (ref) async => [
              const CourseStudio(
                id: 'course-1',
                title: 'Min kurs',
                slug: 'min-kurs',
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
          teacherSpecialOfferExecutionProvider.overrideWith(
            (ref) async =>
                SpecialOfferExecutionState.fromResponse(currentOfferPayload),
          ),
        ],
        child: const MaterialApp(home: TeacherHomeScreen()),
      ),
    );

    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    await _expandSpecialOfferForActions(tester);

    expect(find.text('utkast'), findsWidgets);
    expect(
      find.text('Förbered erbjudandet innan du aktiverar det.'),
      findsOneWidget,
    );
    expect(find.text('Redigera erbjudande'), findsOneWidget);
    expect(find.text('Generera bild'), findsOneWidget);
    expect(find.text('Förbered erbjudande'), findsNothing);
    expect(find.text('Uppdatera erbjudandebilden'), findsNothing);
    expect(find.text('Arkivera erbjudande'), findsOneWidget);
    expect(find.text('Aktivera erbjudande'), findsNothing);
    expect(find.text('Köp'), findsNothing);
    expect(find.text('Betala'), findsNothing);
  });

  testWidgets('teacher can archive current special offer from teacher home', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1500));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final tokenStorage = _FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    Map<String, Object?>? currentOfferPayload = _specialOfferPayload();
    String? archivePath;
    String? archiveMethod;
    Object? archiveBody;

    client.raw.httpClientAdapter = _StubAdapter((options) async {
      if (options.path == '/api/teachers/special-offers/offer-1/archive') {
        archivePath = options.path;
        archiveMethod = options.method;
        archiveBody = options.data;
        currentOfferPayload = null;
        return ResponseBody.fromString(
          jsonEncode(
            _specialOfferPayload(
              lifecycleStatus: 'archived',
              sellable: false,
              checkoutReady: false,
              commerceStatus: 'offer_not_active',
              blockedReason: 'offer_not_active',
            ),
          ),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      }
      return ResponseBody.fromString(
        jsonEncode({}),
        200,
        headers: {
          Headers.contentTypeHeader: ['application/json'],
        },
      );
    });

    final studioRepo = StudioRepository(client: client);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          _testAuthOverride(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://localhost',
              subscriptionsEnabled: false,
            ),
          ),
          tokenStorageProvider.overrideWithValue(tokenStorage),
          appRenderInputsProvider.overrideWith(
            (ref) async => _testAppRenderInputs,
          ),
          studioRepositoryProvider.overrideWithValue(studioRepo),
          studioCoursesProvider.overrideWith(
            (ref) async => [
              const CourseStudio(
                id: 'course-1',
                title: 'Min kurs',
                slug: 'min-kurs',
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
          teacherSpecialOfferExecutionProvider.overrideWith((ref) async {
            final payload = currentOfferPayload;
            if (payload == null) return null;
            return SpecialOfferExecutionState.fromResponse(payload);
          }),
        ],
        child: const MaterialApp(home: TeacherHomeScreen()),
      ),
    );

    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    await _expandSpecialOfferForActions(tester);

    await tester.ensureVisible(find.text('Arkivera erbjudande'));
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    expect(find.text('Arkivera erbjudande'), findsOneWidget);
    expect(find.text('Köp'), findsNothing);
    expect(find.text('Betala'), findsNothing);

    await tester.tap(find.text('Arkivera erbjudande'));
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    expect(find.text('Arkivera erbjudande'), findsWidgets);
    expect(
      find.text(
        'Erbjudandet tas bort från aktiv användning. Historik och revisionsinformation bevaras.',
      ),
      findsOneWidget,
    );
    expect(find.textContaining('permanent'), findsNothing);

    await tester.tap(find.text('Arkivera erbjudande').last);
    await tester.pumpAndSettle();
    _drainNetworkImageExceptions(tester);

    expect(archivePath, '/api/teachers/special-offers/offer-1/archive');
    expect(archiveMethod, 'POST');
    expect(archiveMethod, isNot('DELETE'));
    expect(archiveBody, {'reason_code': 'teacher_archive'});
    expect(
      find.text('Du saknar ett eget erbjudande för en kampanj just nu.'),
      findsOneWidget,
    );
    expect(find.text('Skapa erbjudande'), findsWidgets);
    expect(find.text('Arkivera erbjudande'), findsNothing);
    expect(find.text('Köp'), findsNothing);
    expect(find.text('Betala'), findsNothing);
  });

  for (final months in [9, 12]) {
    testWidgets('teacher can author special offer product-surface fields $months months', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      Map<String, Object?>? currentOfferPayload;
      String? createPath;
      String? createMethod;
      Object? createBody;
      final educationFacts = <String, Object?>{
        'terms_version': 'education_package_v3',
        'education_duration_months': months,
        'included_membership_months': months,
        'education_membership_text': months == 12
            ? 'Ettårig utbildning. Medlemskap i Aveli ingår under hela utbildningsåret.'
            : 'Utbildning i 9 månader. Medlemskap i Aveli ingår under hela utbildningen.',
        'existing_member_text':
            '$months månader läggs till efter din befintliga medlemstid.',
        'new_member_text': 'Engångsköp. Inget löpande abonnemang startas.',
      };

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method == 'GET' &&
            options.path == '/api/teachers/offer-campaigns') {
          return ResponseBody.fromString(
            jsonEncode({'items': <Object?>[]}),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        if (options.path == '/api/teachers/special-offers/education-preview') {
          expect((options.data as Map)['education_duration_months'], months);
          return ResponseBody.fromString(
            jsonEncode({
              'preview_hash': 'a' * 64,
              'facts': educationFacts,
              'price_text': 'Paketpris: 249 kr.',
              'comparison_text': 'Du sparar 101 kr.',
            }),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        if (options.path == '/api/teachers/special-offers/execution') {
          createPath = options.path;
          createMethod = options.method;
          createBody = options.data;
          currentOfferPayload = _specialOfferPayload(
            productTitle: 'Backend normalized title',
            productDescription: 'Backend normalized description',
            productTagline: 'Backend normalized tagline',
          );
          currentOfferPayload!.addAll(educationFacts);
          return ResponseBody.fromString(
            jsonEncode(currentOfferPayload),
            201,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        return ResponseBody.fromString(
          jsonEncode({}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      final studioRepo = StudioRepository(client: client);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            _testAuthOverride(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: false,
              ),
            ),
            tokenStorageProvider.overrideWithValue(tokenStorage),
            appRenderInputsProvider.overrideWith(
              (ref) async => _testAppRenderInputs,
            ),
            apiClientProvider.overrideWithValue(client),
            studioRepositoryProvider.overrideWithValue(studioRepo),
            offerCampaignRepositoryProvider.overrideWithValue(
              OfferCampaignRepository(client: client),
            ),
            studioCoursesProvider.overrideWith(
              (ref) async => [
                const CourseStudio(
                  id: 'course-1',
                  title: 'Min kurs',
                  slug: 'min-kurs',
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
            teacherSpecialOfferExecutionProvider.overrideWith((ref) async {
              final payload = currentOfferPayload;
              if (payload == null) return null;
              return SpecialOfferExecutionState.fromResponse(payload);
            }),
          ],
          child: const MaterialApp(home: TeacherHomeScreen()),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.ensureVisible(find.text('Skapa erbjudande').first);
      await tester.tap(find.text('Skapa erbjudande').first);
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await tester.enterText(
        find.widgetWithText(TextField, 'Rubrik'),
        '  Backend normalized title  ',
      );
      await tester.enterText(
        find.widgetWithText(TextField, 'Beskrivning'),
        'Backend normalized description',
      );
      await tester.enterText(
        find.widgetWithText(TextField, 'Kort budskap (valfritt)'),
        'Backend normalized tagline',
      );
      final selector = find.byKey(
        const ValueKey('education-duration-selector'),
      );
      await tester.ensureVisible(selector);
      await tester.tap(selector);
      await tester.pumpAndSettle();
      await tester.tap(
        find
            .text(
              months == 12 ? '12 månader – ettårig utbildning' : '9 månader',
            )
            .last,
      );
      await tester.pumpAndSettle();
      await tester.enterText(
        find.widgetWithText(TextField, 'Pris (kr)'),
        '249',
      );
      await tester.testTextInput.receiveAction(TextInputAction.done);
      final dialogScrollable = find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byType(Scrollable),
      );
      final offerCourseTile = find
          .descendant(
            of: find.byType(AlertDialog),
            matching: find.byType(CheckboxListTile),
          )
          .first;
      await tester.scrollUntilVisible(
        offerCourseTile,
        300,
        scrollable: dialogScrollable.first,
      );
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(of: offerCourseTile, matching: find.byType(Checkbox)),
      );
      await tester.pumpAndSettle();

      final saveButton = find.descendant(
        of: find.byType(AlertDialog),
        matching: find.widgetWithText(FilledButton, 'Skapa erbjudande'),
      );
      expect(tester.widget<FilledButton>(saveButton).onPressed, isNull);
      final previewButton = find.byKey(
        const ValueKey('education-refresh-preview'),
      );
      await tester.ensureVisible(previewButton);
      await tester.tap(previewButton);
      await tester.pumpAndSettle();
      expect(find.text('Du sparar 101 kr.'), findsOneWidget);
      expect(
        find.text(educationFacts['education_membership_text'] as String),
        findsOneWidget,
      );
      expect(tester.widget<FilledButton>(saveButton).onPressed, isNotNull);
      await tester.enterText(
        find.widgetWithText(TextField, 'Pris (kr)'),
        '250',
      );
      await tester.pumpAndSettle();
      expect(tester.widget<FilledButton>(saveButton).onPressed, isNull);
      expect(find.text('Du sparar 101 kr.'), findsNothing);
      await tester.enterText(
        find.widgetWithText(TextField, 'Pris (kr)'),
        '249',
      );
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(FilledButton, 'Skapa erbjudande'),
        ),
      );
      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await _expandSpecialOfferForActions(tester);

      expect(createPath, '/api/teachers/special-offers/execution');
      expect(createMethod, 'POST');
      expect(createMethod, isNot('DELETE'));
      expect(createBody, {
        'course_ids': ['course-1'],
        'price_amount_cents': 24900,
        'education_duration_months': months,
        'product_title': '  Backend normalized title  ',
        'product_description': 'Backend normalized description',
        'product_tagline': 'Backend normalized tagline',
      });
      expect(find.text('Backend normalized title'), findsOneWidget);
      expect(find.text('Backend normalized description'), findsOneWidget);
      expect(find.text('Backend normalized tagline'), findsOneWidget);
      expect(
        find.textContaining('Erbjudandet går inte att köpa just nu.'),
        findsOneWidget,
      );
      expect(
        find.textContaining(
          'Dina elever ser Avelis ordinarie erbjudande i familjen så länge.',
        ),
        findsOneWidget,
      );
      expect(
        find.textContaining(
          'Lägg till eller välj en bild för erbjudandet. Du kan också generera '
          'en bild om du vill.',
        ),
        findsOneWidget,
      );
      expect(
        find.textContaining(
          'Erbjudandet behöver en användbar bild. Lägg till eller välj en bild.',
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('special-offer-campaign-locked')),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const ValueKey('special-offer-campaign-locked')),
          matching: find.byKey(const ValueKey('campaign_locked_reason')),
        ),
        findsOneWidget,
      );
      expect(find.text('Köp'), findsNothing);
      expect(find.text('Betala'), findsNothing);
    });
  }

  testWidgets(
    'missing special offer title renders backend blocked reason without fallback',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1000, 1500));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final tokenStorage = _FakeTokenStorage();
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: tokenStorage,
      );
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        if (options.method == 'GET' &&
            options.path == '/api/teachers/offer-campaigns') {
          return ResponseBody.fromString(
            jsonEncode({'items': <Object?>[]}),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        return ResponseBody.fromString(
          jsonEncode({}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });
      final currentOfferPayload = _specialOfferPayload(
        productTitle: null,
        productDescription: null,
        productTagline: null,
        commerceStatus: 'product_title_required',
        blockedReason: 'product_title_required',
        productTitleReady: false,
        productDescriptionReady: false,
        productSurfaceReadyForPrepare: false,
        productSurfaceReadyForDiscovery: false,
      );
      final studioRepo = StudioRepository(client: client);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            _testAuthOverride(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: false,
              ),
            ),
            tokenStorageProvider.overrideWithValue(tokenStorage),
            appRenderInputsProvider.overrideWith(
              (ref) async => _testAppRenderInputs,
            ),
            apiClientProvider.overrideWithValue(client),
            studioRepositoryProvider.overrideWithValue(studioRepo),
            offerCampaignRepositoryProvider.overrideWithValue(
              OfferCampaignRepository(client: client),
            ),
            studioCoursesProvider.overrideWith(
              (ref) async => [
                const CourseStudio(
                  id: 'course-1',
                  title: 'Min kurs',
                  slug: 'min-kurs',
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
            teacherSpecialOfferExecutionProvider.overrideWith(
              (ref) async =>
                  SpecialOfferExecutionState.fromResponse(currentOfferPayload),
            ),
          ],
          child: const MaterialApp(home: TeacherHomeScreen()),
        ),
      );

      await tester.pumpAndSettle();
      _drainNetworkImageExceptions(tester);

      await _expandSpecialOfferForActions(tester);

      expect(find.text('rubrik krävs'), findsWidgets);
      expect(
        find.text(
          'Rubrik saknas. Spara en rubrik innan du förbereder erbjudandet.',
        ),
        findsOneWidget,
      );
      expect(
        find.textContaining('Erbjudandet går inte att köpa just nu.'),
        findsOneWidget,
      );
      expect(
        find.textContaining(
          'Rubriken saknas. Öppna "Redigera erbjudande" och spara en rubrik.',
        ),
        findsOneWidget,
      );
      expect(
        find.textContaining(
          'Erbjudandet saknar rubrik. Spara en rubrik i Redigera erbjudande.',
        ),
        findsOneWidget,
      );
      expect(find.text('Köp'), findsNothing);
      expect(find.text('Betala'), findsNothing);
    },
  );
}

final _transparentImageBytes = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=',
);

class _TestImageHttpOverrides extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) =>
      _TestImageHttpClient();
}

class _TestImageHttpClient implements HttpClient {
  @override
  bool autoUncompress = true;

  @override
  Duration? connectionTimeout;

  @override
  Duration idleTimeout = const Duration(seconds: 15);

  @override
  int? maxConnectionsPerHost;

  @override
  String? userAgent;

  @override
  Future<HttpClientRequest> getUrl(Uri url) async => _TestHttpClientRequest();

  @override
  void close({bool force = false}) {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientRequest implements HttpClientRequest {
  @override
  Future<HttpClientResponse> close() async => _TestHttpClientResponse();

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientResponse extends Stream<List<int>>
    implements HttpClientResponse {
  @override
  int get statusCode => HttpStatus.ok;

  @override
  int get contentLength => _transparentImageBytes.length;

  @override
  bool get persistentConnection => false;

  @override
  String get reasonPhrase => 'OK';

  @override
  HttpHeaders get headers => _TestHttpHeaders();

  @override
  X509Certificate? get certificate => null;

  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;

  @override
  List<Cookie> get cookies => const [];

  @override
  Future<Socket> detachSocket() => throw UnimplementedError();

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    return Stream<List<int>>.value(_transparentImageBytes).listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpHeaders implements HttpHeaders {
  @override
  List<String>? operator [](String name) => null;

  @override
  void add(String name, Object value, {bool preserveHeaderCase = false}) {}

  @override
  void clear() {}

  @override
  void forEach(void Function(String name, List<String> values) action) {}

  @override
  void noFolding(String name) {}

  @override
  void remove(String name, Object value) {}

  @override
  void removeAll(String name) {}

  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {}

  @override
  String? value(String name) => null;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Map<String, Object?> _specialOfferPayload({
  String lifecycleStatus = 'active',
  String? productTitle = 'Backend title',
  String? productDescription = 'Backend description',
  String? productTagline = 'Backend tagline',
  String? activeCompositorVersion,
  int? activeOutputWidth,
  int? activeOutputHeight,
  double? activeOutputAspectRatio,
  bool sellable = false,
  bool checkoutReady = false,
  bool activationReady = false,
  String? activationBlockedReason = 'activation_requires_prepared',
  bool prepared = false,
  String? preparedAt,
  String commerceStatus = 'prepare_required',
  String? blockedReason = 'prepare_required',
  bool productTitleReady = true,
  bool productDescriptionReady = true,
  bool productSurfaceReadyForPrepare = true,
  bool productSurfaceReadyForDiscovery = true,
  bool imageCurrent = false,
  bool imageRequired = true,
  bool? usableImage,
  String? usableImageSourceKind,
  String? imageFailureReason,
  bool? usablePackageDescription,
  String? packageDescriptionSourceKind,
  String? packageFailureReason,
  bool generationContextStale = false,
  bool? compositeCurrent,
  String? compositeBlocker,
  bool? commerceMappingCurrent,
  bool? campaignReady,
  List<String> blockerCodes = const [],
  List<String> advisoryCodes = const [],
  String? primaryBlocker,
  Map<String, Object?>? image,
  Map<String, Object?>? packageDescriptionCurrent,
}) {
  return {
    'special_offer_id': 'offer-1',
    'active_output_id': image == null ? null : 'output-1',
    'active_media_asset_id': image == null ? null : 'media-1',
    if (activeCompositorVersion != null)
      'active_compositor_version': activeCompositorVersion,
    if (activeOutputWidth != null) 'active_output_width': activeOutputWidth,
    if (activeOutputHeight != null) 'active_output_height': activeOutputHeight,
    if (activeOutputAspectRatio != null)
      'active_output_aspect_ratio': activeOutputAspectRatio,
    'state_hash': 'hash-1',
    'product_title': productTitle,
    'product_description': productDescription,
    'product_tagline': productTagline,
    'attempt_id': null,
    'status': null,
    'text_id': null,
    'source_count': 1,
    'overwrite_applied': false,
    'image_current': imageCurrent,
    'image_required': imageRequired,
    'usable_image': usableImage ?? image != null,
    'usable_image_source_kind': usableImageSourceKind,
    'image_failure_reason': imageFailureReason,
    'usable_package_description':
        usablePackageDescription ?? packageDescriptionCurrent != null,
    'package_description_source_kind': packageDescriptionSourceKind,
    'package_failure_reason': packageFailureReason,
    'generation_context_stale': generationContextStale,
    'composite_current': compositeCurrent ?? imageCurrent,
    'composite_blocker': compositeBlocker,
    'commerce_mapping_current': commerceMappingCurrent ?? prepared,
    'campaign_ready': campaignReady ?? checkoutReady,
    'blocker_codes': blockerCodes,
    'advisory_codes': advisoryCodes,
    'primary_blocker': primaryBlocker,
    'price_amount_cents': 24900,
    'price_currency': 'sek',
    'formatted_price': '249 kr',
    'sellable': sellable,
    'lifecycle_status': lifecycleStatus,
    'checkout_ready': checkoutReady,
    'activation_ready': activationReady,
    'activation_blocked_reason': activationBlockedReason,
    'prepared': prepared,
    'prepared_at': preparedAt,
    'commerce_status': commerceStatus,
    'blocked_reason': blockedReason,
    'product_title_ready': productTitleReady,
    'product_description_ready': productDescriptionReady,
    'product_surface_ready_for_prepare': productSurfaceReadyForPrepare,
    'product_surface_ready_for_discovery': productSurfaceReadyForDiscovery,
    'course_ids': ['course-1'],
    'image': image,
    if (packageDescriptionCurrent != null)
      'package_description_current': packageDescriptionCurrent,
  };
}
