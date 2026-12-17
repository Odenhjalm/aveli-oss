import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import 'package:aveli/features/profile/data/badges_api.dart';
import 'package:aveli/features/profile/presentation/badges_section.dart';
import 'badge_test_fixtures.dart';

class _Api implements BadgesApi {
  _Api({Map<String, Object?>? initial})
    : profile = initial ?? badgeProfileFixture(visible: true);
  Map<String, Object?> profile;
  int reads = 0;
  final decisions = <CredentialVisibilityDecisionRequest>[];
  Future<CredentialBadgesProjection?> Function()? onRead;
  Future<CredentialVisibilityDecisionResult> Function(
    CredentialVisibilityDecisionRequest,
  )?
  onWrite;
  @override
  Future<CredentialBadgesProjection?> fetch() async {
    reads++;
    return onRead == null
        ? CredentialBadgesProjection.fromProfileResponse(profile)
        : onRead!();
  }

  @override
  Future<CredentialVisibilityDecisionResult> decide(
    CredentialVisibilityDecisionRequest request,
  ) async {
    decisions.add(request);
    if (onWrite != null) return onWrite!(request);
    profile = {
      ...profile,
      'badges_visible': request.decision == CredentialVisibilityDecision.shown,
    };
    return _ack(request);
  }
}

CredentialVisibilityDecisionResult _ack(
  CredentialVisibilityDecisionRequest request, {
  bool? visible,
}) => CredentialVisibilityDecisionResult.fromResponse({
  'badges_visible':
      visible ?? request.decision == CredentialVisibilityDecision.shown,
  'consent_text_version': request.consentTextVersion,
  'decided_at': '2026-10-02T12:00:00+00:00',
});

class _Harness {
  _Harness(this.api, {this.neutralFails = false}) {
    container = ProviderContainer(overrides: _overrides('learner-a', 1));
  }
  final _Api api;
  final bool neutralFails;
  late final ProviderContainer container;
  List<Override> _overrides(String? user, int generation) => [
    authSessionScopeProvider.overrideWithValue(
      user == null
          ? const AuthSessionScope.anonymous()
          : AuthSessionScope.authenticated(
              userId: user,
              generation: generation,
            ),
    ),
    badgesApiProvider.overrideWithValue(api),
    assessmentPresentationTextsProvider.overrideWith((ref) async {
      if (neutralFails) throw StateError('neutral unavailable');
      return badgeNeutralFixture();
    }),
  ];
  void owner(String? id, int generation) =>
      container.updateOverrides(_overrides(id, generation));
  Future<void> mount(WidgetTester tester, {bool settle = true}) async {
    await tester.binding.setSurfaceSize(const Size(1000, 1500));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MaterialApp(
          home: Scaffold(body: SingleChildScrollView(child: BadgesSection())),
        ),
      ),
    );
    if (settle) {
      await tester.pumpAndSettle();
    } else {
      await tester.pump();
    }
  }

  BadgesViewState get view =>
      container.read(badgesControllerProvider).requireValue;
  BadgesController get controller =>
      container.read(badgesControllerProvider.notifier);
}

Future<void> _tap(WidgetTester tester, String key, {bool settle = true}) async {
  final finder = find.byKey(ValueKey(key));
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
  }
}

SwitchListTile _toggle(WidgetTester tester) => tester.widget<SwitchListTile>(
  find.byKey(const ValueKey('profile-badges-toggle')),
);

class _Client implements ApiClient {
  _Client(this.raw);
  @override
  final Dio raw;
  @override
  Future<T> get<T>(
    String path, {
    Map<String, dynamic>? queryParameters,
    T Function(Map<String, dynamic>)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    final response = await raw.get<Map<String, dynamic>>(
      path,
      queryParameters: queryParameters,
    );
    return parser == null ? response.data as T : parser(response.data!);
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

void main() {
  Future<_Harness> mount(
    WidgetTester tester,
    _Api api, {
    bool settle = true,
    bool neutralFails = false,
  }) async {
    final h = _Harness(api, neutralFails: neutralFails);
    addTearDown(h.container.dispose);
    await h.mount(tester, settle: settle);
    return h;
  }

  testWidgets(
    'two independent historical achievements share course but retain separate rows and dates',
    (tester) async {
      final api = _Api(
        initial: badgeProfileFixture(
          badges: [
            courseBadgeFixture(
              achievementId: 'ach-1',
              title: 'Originalnamn',
              label: 'Originalnamn, klarad 20 september 2026',
            ),
            courseBadgeFixture(
              achievementId: 'ach-2',
              title: 'Senare namn',
              date: '2026-10-01T10:00:00Z',
              label: 'Senare namn, klarad 1 oktober 2026',
            ),
            diplomaBadgeFixture(),
          ],
        ),
      );
      await mount(tester, api);
      expect(
        find.byKey(const ValueKey('profile-badge-course:ach-1')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('profile-badge-course:ach-2')),
        findsOneWidget,
      );
      expect(
        find.text('Originalnamn, klarad 20 september 2026'),
        findsOneWidget,
      );
      expect(find.text('Senare namn, klarad 1 oktober 2026'), findsOneWidget);
      expect(
        find.textContaining(
          'Diplom utfärdat av Aveli 23 september 2026, provversion 3.',
        ),
        findsOneWidget,
      );
      expect(api.decisions, isEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  for (final visible in [true, false]) {
    testWidgets(
      'empty badge list preserves $visible choice and permits explicit reversal',
      (tester) async {
        final api = _Api(
          initial: badgeProfileFixture(badges: [], visible: visible),
        );
        await mount(tester, api);
        expect(_toggle(tester).value, visible);
        await _tap(tester, 'profile-badges-toggle');
        expect(
          api.decisions.single.decision,
          visible
              ? CredentialVisibilityDecision.hidden
              : CredentialVisibilityDecision.shown,
        );
        expect(_toggle(tester).value, !visible);
        expect(
          find.byKey(const ValueKey('profile-badges-optin-title')),
          findsNothing,
        );
      },
    );
  }

  testWidgets('empty list without a choice never manufactures consent', (
    tester,
  ) async {
    final api = _Api(initial: badgeProfileFixture(badges: [], visible: null));
    await mount(tester, api);
    expect(find.byType(SwitchListTile), findsNothing);
    expect(find.byType(CheckboxListTile), findsNothing);
    expect(api.decisions, isEmpty);
  });

  testWidgets(
    'committed hidden write with lost response preserves marked old choice until canonical GET',
    (tester) async {
      final api = _Api();
      api.onWrite = (request) async {
        api.profile = badgeProfileFixture(visible: false, badges: []);
        throw StateError('response lost after commit');
      };
      final h = await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle');
      expect(_toggle(tester).value, isTrue);
      expect(_toggle(tester).onChanged, isNull);
      expect(
        find.text(badgeFixtureTexts[CredentialTextIds.visibilitySaveFailed]!),
        findsOneWidget,
      );
      expect(h.view.phase, BadgeVisibilityPhase.unconfirmed);
      await h.controller.decide(
        CredentialVisibilityDecision.shown,
        consentTextVersion: 1,
        ownerKey: 'learner-a#1',
      );
      expect(api.decisions, hasLength(1));
      expect(api.reads, 1);
      await _tap(tester, 'profile-badges-visibility-refresh');
      expect(api.reads, 2);
      expect(_toggle(tester).value, isFalse);
      expect(_toggle(tester).onChanged, isNotNull);
      expect(h.view.phase, BadgeVisibilityPhase.confirmed);
      expect(
        find.byKey(const ValueKey('profile-badges-visibility-unconfirmed')),
        findsNothing,
      );
      expect(api.decisions, hasLength(1));
    },
  );

  testWidgets(
    'failed canonical reread retains uncertainty and blocks all new choices',
    (tester) async {
      final api = _Api()..onWrite = (_) async => throw StateError('lost');
      final h = await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle');
      api.onRead = () async => throw StateError('GET transport');
      await _tap(tester, 'profile-badges-visibility-refresh');
      expect(_toggle(tester).value, isTrue);
      expect(_toggle(tester).onChanged, isNull);
      expect(
        find.text(badgeFixtureTexts[CredentialTextIds.loadFailed]!),
        findsOneWidget,
      );
      expect(h.view.refreshFailed, isTrue);
      expect(api.decisions, hasLength(1));
      api.onRead = null;
      await _tap(tester, 'profile-badges-visibility-refresh');
      expect(_toggle(tester).value, isTrue);
      expect(_toggle(tester).onChanged, isNotNull);
      expect(api.decisions, hasLength(1));
    },
  );

  testWidgets(
    'pending write is single-flight and sends its accepted version unchanged',
    (tester) async {
      final pending = Completer<CredentialVisibilityDecisionResult>();
      final api = _Api(
        initial: badgeProfileFixture(visible: true, consentVersion: 7),
      )..onWrite = (_) => pending.future;
      final h = await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle', settle: false);
      expect(_toggle(tester).value, isTrue);
      expect(_toggle(tester).onChanged, isNull);
      await h.controller.decide(
        CredentialVisibilityDecision.shown,
        consentTextVersion: 7,
        ownerKey: 'learner-a#1',
      );
      expect(api.decisions, hasLength(1));
      expect(api.decisions.single.toJson(), {
        'decision': 'hidden',
        'consent_text_version': 7,
      });
      pending.complete(_ack(api.decisions.single));
      await tester.pumpAndSettle();
      expect(_toggle(tester).value, isFalse);
    },
  );

  testWidgets(
    'acknowledgement renders server value instead of optimistic requested value',
    (tester) async {
      final api = _Api()
        ..onWrite = (request) async => _ack(request, visible: true);
      await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle');
      expect(
        api.decisions.single.decision,
        CredentialVisibilityDecision.hidden,
      );
      expect(_toggle(tester).value, isTrue);
      expect(_toggle(tester).onChanged, isNotNull);
    },
  );

  testWidgets(
    'late write from previous account cannot change next account or render old badges',
    (tester) async {
      final pending = Completer<CredentialVisibilityDecisionResult>();
      final api = _Api()..onWrite = (_) => pending.future;
      final h = await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle', settle: false);
      api.profile = badgeProfileFixture(
        visible: false,
        badges: [
          courseBadgeFixture(
            achievementId: 'next-achievement',
            title: 'Nästa person',
            label: 'Nästa persons kurs, klarad 1 oktober 2026',
          ),
        ],
      );
      h.owner('learner-b', 2);
      await tester.pump();
      pending.complete(_ack(api.decisions.single, visible: true));
      await tester.pumpAndSettle();
      expect(find.text('Tarot 1, klarad 20 september 2026'), findsNothing);
      expect(
        find.text('Nästa persons kurs, klarad 1 oktober 2026'),
        findsOneWidget,
      );
      expect(_toggle(tester).value, isFalse);
      expect(h.view.ownerKey, 'learner-b#2');
      await h.controller.decide(
        CredentialVisibilityDecision.shown,
        consentTextVersion: 1,
        ownerKey: 'learner-a#1',
      );
      expect(api.decisions, hasLength(1));
    },
  );

  testWidgets('old pending GET cannot populate another account', (
    tester,
  ) async {
    final pending = Completer<CredentialBadgesProjection?>();
    final api = _Api()..onRead = () => pending.future;
    final h = await mount(tester, api, settle: false);
    api.onRead = () async => CredentialBadgesProjection.fromProfileResponse(
      badgeProfileFixture(visible: false, badges: []),
    );
    h.owner('learner-b', 2);
    await tester.pump();
    pending.complete(
      CredentialBadgesProjection.fromProfileResponse(
        badgeProfileFixture(visible: true),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Tarot 1, klarad 20 september 2026'), findsNothing);
    expect(_toggle(tester).value, isFalse);
    expect(h.view.ownerKey, 'learner-b#2');
    expect(api.decisions, isEmpty);
  });

  testWidgets(
    'logout immediately drops account facts and late write acknowledgement',
    (tester) async {
      final pending = Completer<CredentialVisibilityDecisionResult>();
      final api = _Api()..onWrite = (_) => pending.future;
      final h = await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle', settle: false);
      h.owner(null, 0);
      await tester.pump();
      pending.complete(_ack(api.decisions.single));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey('profile-badges-absent')),
        findsOneWidget,
      );
      expect(find.text('Tarot 1, klarad 20 september 2026'), findsNothing);
      expect(api.reads, 1);
    },
  );

  testWidgets(
    'changed consent requires authenticated new text and fresh explicit acceptance',
    (tester) async {
      final api = _Api()
        ..onWrite = (_) async =>
            throw const CredentialVisibilityConsentChanged();
      final h = await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle');
      expect(
        find.text(
          badgeFixtureTexts[CredentialTextIds.visibilityConsentChanged]!,
        ),
        findsOneWidget,
      );
      expect(_toggle(tester).onChanged, isNull);
      api.profile = badgeProfileFixture(
        visible: true,
        consentVersion: 2,
        texts: {
          ...badgeFixtureTexts,
          'credential.badges.optin.body':
              'Ny version av informationen om offentlig visning.',
        },
      );
      await _tap(tester, 'profile-badges-visibility-refresh');
      expect(
        find.text('Ny version av informationen om offentlig visning.'),
        findsOneWidget,
      );
      expect(_toggle(tester).value, isTrue);
      expect(_toggle(tester).onChanged, isNull);
      expect(
        tester
            .widget<CheckboxListTile>(
              find.byKey(const ValueKey('profile-badges-optin-check')),
            )
            .value,
        isFalse,
      );
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('profile-badges-optin-accept')),
            )
            .onPressed,
        isNull,
      );
      expect(h.view.requiresConsentReview, isTrue);
      api.onWrite = null;
      await _tap(tester, 'profile-badges-optin-check');
      await _tap(tester, 'profile-badges-optin-accept');
      expect(api.decisions.map((r) => r.consentTextVersion), [1, 2]);
      expect(api.decisions.last.decision, CredentialVisibilityDecision.shown);
      expect(
        find.byKey(const ValueKey('profile-badges-optin-title')),
        findsNothing,
      );
      expect(h.view.requiresConsentReview, isFalse);
    },
  );

  testWidgets('stale consent callback never silently accepts refreshed text', (
    tester,
  ) async {
    final api = _Api(
      initial: badgeProfileFixture(visible: true, consentVersion: 2),
    );
    final h = await mount(tester, api);
    await h.controller.decide(
      CredentialVisibilityDecision.shown,
      consentTextVersion: 1,
      ownerKey: 'learner-a#1',
    );
    await tester.pumpAndSettle();
    expect(api.decisions, isEmpty);
    expect(h.view.consentChanged, isTrue);
    expect(_toggle(tester).onChanged, isNull);
  });

  testWidgets(
    'missing protected consent_changed cannot be replaced by a local translation',
    (tester) async {
      final texts = {...badgeFixtureTexts}
        ..remove(CredentialTextIds.visibilityConsentChanged);
      final api =
          _Api(initial: badgeProfileFixture(visible: true, texts: texts))
            ..onWrite = (_) async =>
                throw const CredentialVisibilityConsentChanged();
      await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle');
      expect(
        find.byKey(const ValueKey('profile-badges-recovery')),
        findsOneWidget,
      );
      expect(
        find.text(
          badgeFixtureTexts[CredentialTextIds.visibilityConsentChanged]!,
        ),
        findsNothing,
      );
      expect(find.byType(SwitchListTile), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  for (final broken in ['   ', 'Visa {unresolved}']) {
    testWidgets('invalid static visibility text $broken refuses commands', (
      tester,
    ) async {
      final api = _Api(
        initial: badgeProfileFixture(
          visible: true,
          texts: {...badgeFixtureTexts, CredentialTextIds.badgesToggle: broken},
        ),
      );
      await mount(tester, api);
      expect(
        find.byKey(const ValueKey('profile-badges-recovery')),
        findsOneWidget,
      );
      expect(find.byType(SwitchListTile), findsNothing);
      expect(find.text(broken), findsNothing);
      expect(api.decisions, isEmpty);
      expect(tester.takeException(), isNull);
    });
  }

  for (final metadata in ['missing', 'locale', 'version', 'hash']) {
    testWidgets('visibility command refuses invalid bundle $metadata', (
      tester,
    ) async {
      final profile = badgeProfileFixture(visible: true);
      final bundle = (profile['text_bundles']! as List).single as Map;
      if (metadata == 'missing') {
        bundle.remove('hash');
      } else {
        bundle[metadata] = metadata == 'locale' ? 'en-US' : '  ';
      }
      final api = _Api(initial: profile);
      await mount(tester, api);
      expect(
        find.byKey(const ValueKey('profile-badges-recovery')),
        findsOneWidget,
      );
      expect(find.byType(SwitchListTile), findsNothing);
      expect(api.decisions, isEmpty);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('static catalog guard does not constrain authored badge label', (
    tester,
  ) async {
    final api = _Api(
      initial: badgeProfileFixture(
        visible: true,
        badges: [courseBadgeFixture(label: 'Kurs {egen titel}, klarad 2026')],
      ),
    );
    await mount(tester, api);
    expect(find.text('Kurs {egen titel}, klarad 2026'), findsOneWidget);
    expect(_toggle(tester).onChanged, isNotNull);
    expect(tester.takeException(), isNull);
  });

  for (final neutralFails in [false, true]) {
    testWidgets(
      'initial GET error with bootstrap failure=$neutralFails has visible retry without cached profile',
      (tester) async {
        final api = _Api()..onRead = () async => throw StateError('GET failed');
        await mount(tester, api, neutralFails: neutralFails);
        expect(
          find.byKey(const ValueKey('profile-badges-recovery')),
          findsOneWidget,
        );
        expect(find.byType(SwitchListTile), findsNothing);
        expect(find.text('Tarot 1, klarad 20 september 2026'), findsNothing);
        if (neutralFails) {
          expect(
            find.byKey(const ValueKey('assessment-neutral-retry')),
            findsOneWidget,
          );
        } else {
          expect(
            find.text(badgeFixtureTexts[CredentialTextIds.loadFailed]!),
            findsOneWidget,
          );
        }
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'canonical profile without badge surface removes old uncertain controls',
    (tester) async {
      final api = _Api()..onWrite = (_) async => throw StateError('lost');
      await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle');
      api.profile = badgeProfileFixture(lit: false);
      await _tap(tester, 'profile-badges-visibility-refresh');
      expect(
        find.byKey(const ValueKey('profile-badges-absent')),
        findsOneWidget,
      );
      expect(find.byType(SwitchListTile), findsNothing);
      expect(find.text('Tarot 1, klarad 20 september 2026'), findsNothing);
    },
  );

  testWidgets(
    'denied canonical reread removes account facts instead of showing stale data',
    (tester) async {
      final api = _Api()..onWrite = (_) async => throw StateError('lost');
      await mount(tester, api);
      await _tap(tester, 'profile-badges-toggle');
      api.onRead = () async =>
          throw UnauthorizedFailure(message: 'test refusal');
      await _tap(tester, 'profile-badges-visibility-refresh');
      expect(
        find.byKey(const ValueKey('profile-badges-recovery')),
        findsOneWidget,
      );
      expect(find.text('Tarot 1, klarad 20 september 2026'), findsNothing);
      expect(find.byType(SwitchListTile), findsNothing);
    },
  );

  test('wire requires achievement identity and positive original version', () {
    for (final raw in [
      courseBadgeFixture()..remove('achievement_id'),
      diplomaBadgeFixture(version: 0),
      diplomaBadgeFixture(version: -1),
      diplomaBadgeFixture(number: 'newest'),
    ]) {
      expect(() => CredentialBadge.fromResponse(raw), throwsStateError);
    }
    expect(
      () => CredentialBadge.listFromResponse([
        courseBadgeFixture(),
        courseBadgeFixture(),
      ], 'badges'),
      throwsStateError,
    );
    expect(
      CredentialBadge.listFromResponse([
        courseBadgeFixture(),
        courseBadgeFixture(achievementId: 'ach-2'),
      ], 'badges'),
      hasLength(2),
    );
  });

  test(
    'API uses canonical profiles/me read and exact visibility POST body',
    () async {
      final requests = <RequestOptions>[];
      final dio = Dio(BaseOptions(baseUrl: 'https://api.test'));
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (options, handler) {
            requests.add(options);
            handler.resolve(
              Response(
                requestOptions: options,
                statusCode: 200,
                data: options.method == 'GET'
                    ? badgeProfileFixture(visible: true)
                    : {
                        'badges_visible': false,
                        'consent_text_version': 7,
                        'decided_at': '2026-10-02T12:00:00Z',
                      },
              ),
            );
          },
        ),
      );
      final api = BadgesApi(_Client(dio));
      expect((await api.fetch())!.badgesVisible, isTrue);
      await api.decide(
        const CredentialVisibilityDecisionRequest(
          decision: CredentialVisibilityDecision.hidden,
          consentTextVersion: 7,
        ),
      );
      expect(requests.map((r) => r.path), [
        '/profiles/me',
        '/credentials/visibility',
      ]);
      expect(requests.last.data, {
        'decision': 'hidden',
        'consent_text_version': 7,
      });
      dio.close();
    },
  );

  for (final status in [422, 500]) {
    test(
      'consent refusal is typed only for exact definitive 422 ($status)',
      () async {
        final dio = Dio(BaseOptions(baseUrl: 'https://api.test'));
        dio.interceptors.add(
          InterceptorsWrapper(
            onRequest: (options, handler) {
              handler.reject(
                DioException(
                  requestOptions: options,
                  type: DioExceptionType.badResponse,
                  response: Response(
                    requestOptions: options,
                    statusCode: status,
                    data: {'detail': 'consent_text_version_unknown'},
                  ),
                ),
              );
            },
          ),
        );
        final future = BadgesApi(_Client(dio)).decide(
          const CredentialVisibilityDecisionRequest(
            decision: CredentialVisibilityDecision.shown,
            consentTextVersion: 1,
          ),
        );
        await expectLater(
          future,
          throwsA(
            status == 422
                ? isA<CredentialVisibilityConsentChanged>()
                : isA<AppFailure>(),
          ),
        );
        dio.close();
      },
    );
  }
}
