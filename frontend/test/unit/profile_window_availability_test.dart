import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import 'package:aveli/features/profile/data/badges_api.dart';


class _FakeBadgesApi implements BadgesApi {
  _FakeBadgesApi(this._answer);

  final Future<CredentialBadgesProjection?> Function() _answer;
  int fetches = 0;

  @override
  Future<CredentialBadgesProjection?> fetch() {
    fetches += 1;
    return _answer();
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected badges call');
}

const _lit = CredentialBadgesProjection(
  badges: <CredentialBadge>[],
  badgesVisible: null,
  consentTextVersion: 1,
  text: SurfaceTextBundle.empty,
);

Future<bool> _available(AuthSessionScope session, _FakeBadgesApi api) {
  final container = ProviderContainer(
    overrides: [
      authSessionScopeProvider.overrideWithValue(session),
      badgesApiProvider.overrideWithValue(api),
    ],
  );
  addTearDown(container.dispose);
  return container.read(profileWindowLitProvider.future);
}

const _signedIn = AuthSessionScope.authenticated(userId: 'u-1', generation: 1);

void main() {
  test('a signed-out viewer has no window and nothing is read', () async {
    final api = _FakeBadgesApi(() async => _lit);

    expect(await _available(const AuthSessionScope.anonymous(), api), isFalse);
    expect(api.fetches, 0);
  });

  test(
    'a signed-in viewer without the badge projection sees no command',
    () async {
      final api = _FakeBadgesApi(() async => null);

      expect(await _available(_signedIn, api), isFalse);
      expect(api.fetches, 1);
    },
  );

  test('the lit projection makes the avatar a command', () async {
    final api = _FakeBadgesApi(() async => _lit);

    expect(await _available(_signedIn, api), isTrue);
  });

  test('a failed read fails closed', () async {
    final api = _FakeBadgesApi(() async => throw StateError('offline'));

    expect(await _available(_signedIn, api), isFalse);
  });

  test('no command is offered while the lit read is still pending', () {
    final container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWithValue(_signedIn),
        badgesApiProvider.overrideWithValue(
          _FakeBadgesApi(() => Completer<CredentialBadgesProjection?>().future),
        ),
      ],
    );
    addTearDown(container.dispose);

    expect(container.read(profileWindowAvailableProvider), isFalse);
  });
}
