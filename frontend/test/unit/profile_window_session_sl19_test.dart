import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'package:aveli/features/profile/data/badges_api.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import '../features/community/profile_window_test_fixtures.dart';
import '../features/assessments/assessment_test_fixtures.dart';

final _session = StateProvider<AuthSessionScope>((ref) => windowViewer);

class _WindowApi implements ProfileWindowApi {
  final reads = <Completer<ProfileWindow>>[];
  final _readStarted = <int, Completer<void>>{};

  Future<void> waitForReads(int count) {
    if (reads.length >= count) {
      return Future.value();
    }
    return (_readStarted[count] ??= Completer<void>()).future.timeout(
      const Duration(seconds: 5),
    );
  }

  @override
  Future<ProfileWindow> fetch(String userId) {
    final result = Completer<ProfileWindow>();
    reads.add(result);
    _readStarted.remove(reads.length)?.complete();
    return result.future;
  }
}

class _BadgesApi implements BadgesApi {
  final reads = <Completer<CredentialBadgesProjection?>>[];
  @override
  Future<CredentialBadgesProjection?> fetch() {
    final result = Completer<CredentialBadgesProjection?>();
    reads.add(result);
    return result.future;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected mutation');
}

void main() {
  ProviderContainer mount(
    _WindowApi api, {
    Completer<SurfaceTextBundle>? bootstrap,
  }) {
    final container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWith((ref) => ref.watch(_session)),
        profileWindowApiProvider.overrideWithValue(api),
        assessmentPresentationTextsProvider.overrideWith(
          (ref) => bootstrap?.future ?? Future.value(neutralAssessmentBundle()),
        ),
      ],
    );
    addTearDown(container.dispose);
    return container;
  }

  test(
    'signed-out direct window read cannot make a personal API request',
    () async {
      final api = _WindowApi();
      final c = mount(api);
      c.read(_session.notifier).state = const AuthSessionScope.anonymous();
      await expectLater(
        c.read(profileWindowProvider('subject-1').future),
        throwsA(isA<ProfileWindowUnavailable>()),
      );
      expect(api.reads, isEmpty);
    },
  );

  for (final next in [
    const AuthSessionScope.authenticated(userId: 'viewer-b', generation: 2),
    const AuthSessionScope.authenticated(userId: 'viewer-a', generation: 2),
  ]) {
    test(
      'new owner scope ${next.cacheKey} discards a late old response',
      () async {
        final api = _WindowApi();
        final c = mount(api);
        final provider = profileWindowProvider('subject-1');
        final listener = c.listen(provider, (_, _) {});
        addTearDown(listener.close);
        await c.pump();
        await api.waitForReads(1);
        expect(api.reads, hasLength(1));
        c.read(_session.notifier).state = next;
        await c.pump();
        await api.waitForReads(2);
        expect(api.reads, hasLength(2));
        api.reads.last.complete(
          ProfileWindow.fromResponse(profileWindowFixture(name: 'Fresh owner')),
        );
        expect((await c.read(provider.future)).displayName, 'Fresh owner');
        api.reads.first.complete(
          ProfileWindow.fromResponse(profileWindowFixture(name: 'Old owner')),
        );
        await c.pump();
        expect(c.read(provider).requireValue.displayName, 'Fresh owner');
      },
    );
  }

  test(
    'logout invalidates displayed facts and makes no new window GET',
    () async {
      final api = _WindowApi();
      final c = mount(api);
      final provider = profileWindowProvider('subject-1');
      final listener = c.listen(provider, (_, _) {});
      addTearDown(listener.close);
      await c.pump();
      await api.waitForReads(1);
      api.reads.single.complete(
        ProfileWindow.fromResponse(profileWindowFixture()),
      );
      await c.read(provider.future);
      c.read(_session.notifier).state = const AuthSessionScope.anonymous();
      await c.pump();
      await expectLater(
        c.read(provider.future),
        throwsA(isA<ProfileWindowUnavailable>()),
      );
      expect(c.read(provider).hasError, isTrue);
      expect(c.read(provider).error, isA<ProfileWindowUnavailable>());
      expect(api.reads, hasLength(1));
    },
  );

  test(
    'a session changed while bootstrap is pending cannot start an old owner read',
    () async {
      final api = _WindowApi();
      final bootstrap = Completer<SurfaceTextBundle>();
      final c = mount(api, bootstrap: bootstrap);
      final listener = c.listen(profileWindowProvider('subject-1'), (_, _) {});
      addTearDown(listener.close);
      await c.pump();
      c.read(_session.notifier).state = const AuthSessionScope.authenticated(
        userId: 'viewer-b',
        generation: 2,
      );
      await c.pump();
      bootstrap.complete(neutralAssessmentBundle());
      await c.pump();
      await api.waitForReads(1);
      expect(api.reads, hasLength(1));
      api.reads.single.complete(
        ProfileWindow.fromResponse(profileWindowFixture()),
      );
      await c.read(profileWindowProvider('subject-1').future);
    },
  );

  test(
    'new session never inherits a previous true availability while checking',
    () async {
      final api = _BadgesApi();
      final c = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWith((ref) => ref.watch(_session)),
          badgesApiProvider.overrideWithValue(api),
        ],
      );
      addTearDown(c.dispose);
      final listener = c.listen(profileWindowAvailableProvider, (_, _) {});
      addTearDown(listener.close);
      api.reads.single.complete(
        const CredentialBadgesProjection(
          badges: [],
          badgesVisible: null,
          consentTextVersion: 1,
          text: SurfaceTextBundle.empty,
        ),
      );
      await c.read(profileWindowLitProvider.future);
      expect(c.read(profileWindowAvailableProvider), isTrue);
      c.read(_session.notifier).state = const AuthSessionScope.authenticated(
        userId: 'viewer-b',
        generation: 2,
      );
      expect(c.read(profileWindowAvailableProvider), isFalse);
      await c.pump();
      api.reads.last.complete(null);
      await c.read(profileWindowLitProvider.future);
      expect(c.read(profileWindowAvailableProvider), isFalse);
    },
  );
}
