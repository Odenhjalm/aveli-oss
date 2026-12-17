import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/consent/consent_identity_binding.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';

class _RecordedTrack {
  _RecordedTrack(this.eventName, this.params, this.eventId);

  final String eventName;
  final Map<String, Object?> params;
  final String? eventId;
}

class _CountingBridge implements MetaPixelBridge {
  final List<String> loads = <String>[];
  final List<_RecordedTrack> tracks = <_RecordedTrack>[];
  int revokes = 0;

  @override
  void load(String pixelId) => loads.add(pixelId);

  MetaPixelDispatch dispatch = MetaPixelDispatch.sent;

  int flushes = 0;

  final List<_RecordedTrack> attempts = <_RecordedTrack>[];

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) {
    final recorded = _RecordedTrack(eventName, Map.of(params), eventId);
    attempts.add(recorded);
    if (dispatch == MetaPixelDispatch.sent) tracks.add(recorded);
    return dispatch;
  }

  @override
  void flush() => flushes++;

  @override
  bool get isLoaded => loads.isNotEmpty;

  Map<String, String?>? clickIdsValue;

  @override
  Map<String, String?>? clickIds() => clickIdsValue;

  @override
  void revoke() => revokes++;
}

class _MemoryConsentStorage extends ConsentStorage {
  @override
  Future<String?> readPendingDecision({required String accountId}) async => null;
  @override
  Future<bool> readPendingWithdrawal() async => false;

  _MemoryConsentStorage();

  final Map<String, String> choices = <String, String>{};
  final Map<String, String> versions = <String, String>{};
  final Map<String, String> registrationEventIds = <String, String>{};
  Set<String> trackedOrders = <String>{};

  static String _scope(String? accountId) =>
      (accountId == null || accountId.isEmpty) ? '' : accountId;

  String? get choice => choices[''];

  @override
  Future<String?> readChoice({String? accountId}) async =>
      choices[_scope(accountId)];

  @override
  Future<String?> readVersion({String? accountId}) async =>
      versions[_scope(accountId)];

  @override
  Future<void> writeChoice({
    required String choice,
    required int version,
    String? accountId,
  }) async {
    choices[_scope(accountId)] = choice;
    versions[_scope(accountId)] = '$version';
  }

  @override
  Future<void> clearChoice({String? accountId}) async {
    choices.remove(_scope(accountId));
    versions.remove(_scope(accountId));
  }

  @override
  Future<Set<String>> readTrackedOrders() async => Set.of(trackedOrders);

  @override
  Future<void> writeTrackedOrders(Set<String> orderIds) async {
    trackedOrders = Set.of(orderIds);
  }

  @override
  Future<String?> readRegistrationEventId({required String accountId}) async =>
      registrationEventIds[accountId];

  @override
  Future<void> writeRegistrationEventId({
    required String accountId,
    required String eventId,
  }) async {
    registrationEventIds[accountId] = eventId;
  }
}

class _MockAuthRepository extends Mock implements AuthRepository {}

class _ScriptedAuthController extends AuthController {
  _ScriptedAuthController._(this._observer)
    : super(_MockAuthRepository(), _observer);

  factory _ScriptedAuthController() =>
      _ScriptedAuthController._(AuthHttpObserver());

  final AuthHttpObserver _observer;

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}

  void completeSignIn(String userId) {
    state = AuthState(
      hasStoredToken: true,
      sessionUserId: userId,
      sessionGeneration: state.sessionGeneration + 1,
    );
  }

  void completeSignOut() {
    state = const AuthState();
  }

  void beginAuthAttempt() {
    state = state.copyWith(
      isLoading: true,
      clearSession: true,
      sessionGeneration: state.sessionGeneration + 1,
    );
  }

  void beginSessionReload() {
    state = state.copyWith(
      hasStoredToken: true,
      isLoading: true,
      clearEntryState: true,
      clearProfile: true,
      clearSession: true,
    );
  }

  @override
  void dispose() {
    _observer.dispose();
    super.dispose();
  }
}

Future<void> _settle() => Future<void>.delayed(Duration.zero);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late _CountingBridge bridge;
  late _MemoryConsentStorage storage;
  late ConsentService consent;
  late _ScriptedAuthController auth;
  late ProviderContainer container;

  Future<void> mount({bool signedInBeforeMount = false}) async {
    bridge = _CountingBridge();
    storage = _MemoryConsentStorage();
    consent = ConsentService(
      bridge: bridge,
      storage: storage,
      pixelId: 'px-test',
    );
    auth = _ScriptedAuthController();
    if (signedInBeforeMount) {
      storage.choices['account-1'] = 'granted';
      storage.versions['account-1'] = '${ConsentService.consentVersion}';
      auth.completeSignIn('account-1');
    }
    container = ProviderContainer(
      overrides: [
        authControllerProvider.overrideWith((ref) => auth),
        consentServiceProvider.overrideWith((ref) => consent),
      ],
    );
    addTearDown(container.dispose);
    container.read(consentIdentityBindingProvider);
    await consent.hydrate();
    await _settle();
  }

  test('an already restored session binds its account when the listener mounts',
      () async {
    await mount(signedInBeforeMount: true);
    expect(consent.state.choice, MarketingConsentChoice.granted);
    expect(bridge.loads, isNotEmpty);
    expect(bridge.revokes, 0);
  });

  test('a signed-out visitor answer survives the start of a signup attempt',
      () async {
    await mount();
    await consent.grantMarketing();

    auth.beginAuthAttempt();
    await _settle();

    expect(consent.state.choice, MarketingConsentChoice.granted);
    expect(storage.choice, 'granted');
  });

  test('completing a registration migrates that answer onto the account',
      () async {
    await mount();
    await consent.grantMarketing();

    auth.beginAuthAttempt();
    auth.completeSignIn('account-1');
    await _settle();

    expect(consent.state.choice, MarketingConsentChoice.granted);
    expect(storage.choices['account-1'], 'granted');
  });

  test('logging out clears the device answer and returns the banner',
      () async {
    await mount();
    await consent.grantMarketing();
    auth.completeSignIn('account-1');
    await _settle();

    auth.completeSignOut();
    await _settle();

    expect(consent.state.choice, MarketingConsentChoice.unset);
    expect(consent.shouldShowBanner, isTrue);
    expect(storage.choice, isNull);
    expect(storage.choices['account-1'], 'granted');
  });

  test('the next learner in the same browser inherits nothing', () async {
    await mount();
    await consent.grantMarketing();
    auth.completeSignIn('account-1');
    await _settle();
    auth.completeSignOut();
    await _settle();

    auth.completeSignIn('account-2');
    await _settle();

    expect(consent.state.choice, MarketingConsentChoice.unset);
    expect(consent.shouldShowBanner, isTrue);
    expect(storage.choices.containsKey('account-2'), isFalse);
  });

  test('a learner who never finished onboarding still releases on logout',
      () async {
    await mount();
    await consent.grantMarketing();
    auth.completeSignIn('account-1');
    await _settle();
    expect(auth.state.sessionScope.userId, isNull);

    auth.completeSignOut();
    await _settle();

    expect(consent.state.choice, MarketingConsentChoice.unset);
    expect(storage.choice, isNull);
  });

  test('a mid-session session reload is not read as a logout', () async {
    await mount();
    await consent.grantMarketing();
    auth.completeSignIn('account-1');
    await _settle();
    expect(consent.state.choice, MarketingConsentChoice.granted);

    auth.beginSessionReload();
    await _settle();

    expect(consent.state.choice, MarketingConsentChoice.granted);
    expect(consent.shouldShowBanner, isFalse);
    expect(storage.choice, 'granted');

    auth.completeSignIn('account-1');
    await _settle();

    expect(consent.state.choice, MarketingConsentChoice.granted);
  });

  test('a session reload that ends in a real logout still releases', () async {
    await mount();
    await consent.grantMarketing();
    auth.completeSignIn('account-1');
    await _settle();

    auth.beginSessionReload();
    await _settle();
    auth.completeSignOut();
    await _settle();

    expect(consent.state.choice, MarketingConsentChoice.unset);
    expect(storage.choice, isNull);
  });
}
