import 'dart:async';
import 'dart:convert';

import 'package:aveli/features/onboarding/welcome_overlay_request.dart';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/auth/data/entry_state_repository.dart';
import 'package:aveli/gate.dart';

enum AuthRecoveryStatus {
  idle,
  recovering,
  authenticated,
  reauthenticationRequired,
  retryableFailure,
}

@immutable
class AuthState {
  const AuthState({
    this.profile,
    this.entryState,
    this.hasStoredToken = false,
    this.isLoading = false,
    this.error,
    this.sessionUserId,
    this.sessionGeneration = 0,
    this.recoveryStatus = AuthRecoveryStatus.idle,
  });

  final Profile? profile;
  final EntryState? entryState;
  final bool hasStoredToken;
  final bool isLoading;
  final String? error;
  final String? sessionUserId;
  final int sessionGeneration;
  final AuthRecoveryStatus recoveryStatus;

  AuthState copyWith({
    Profile? profile,
    EntryState? entryState,
    bool? hasStoredToken,
    bool? isLoading,
    String? error,
    Object? sessionUserId = _authStateSentinel,
    int? sessionGeneration,
    AuthRecoveryStatus? recoveryStatus,
    bool clearProfile = false,
    bool clearEntryState = false,
    bool clearSession = false,
  }) => AuthState(
    profile: clearProfile ? null : (profile ?? this.profile),
    entryState: clearEntryState ? null : (entryState ?? this.entryState),
    hasStoredToken: hasStoredToken ?? this.hasStoredToken,
    isLoading: isLoading ?? this.isLoading,
    error: error,
    sessionUserId: clearSession
        ? null
        : (sessionUserId == _authStateSentinel
              ? this.sessionUserId
              : sessionUserId as String?),
    sessionGeneration: clearSession
        ? 0
        : (sessionGeneration ?? this.sessionGeneration),
    recoveryStatus: recoveryStatus ?? this.recoveryStatus,
  );

  bool get canEnterApp => entryState?.canEnterApp ?? false;
  bool get isAuthenticated => canEnterApp;
  AuthSessionScope get sessionScope {
    if (!canEnterApp) return const AuthSessionScope.anonymous();
    return AuthSessionScope.authenticated(
      userId: _normalizeSessionUserId(sessionUserId ?? profile?.id),
      generation: sessionGeneration,
    );
  }
}

const Object _authStateSentinel = Object();

@immutable
class AuthSessionScope {
  const AuthSessionScope._({
    required this.isAuthenticated,
    required this.userId,
    required this.generation,
  });

  const AuthSessionScope.anonymous()
    : this._(isAuthenticated: false, userId: null, generation: 0);

  const AuthSessionScope.authenticated({
    required String? userId,
    required int generation,
  }) : this._(isAuthenticated: true, userId: userId, generation: generation);

  final bool isAuthenticated;
  final String? userId;
  final int generation;

  String? get cacheKey {
    if (!isAuthenticated) return null;
    final normalized = _normalizeSessionUserId(userId);
    return '${normalized ?? 'unknown'}#$generation';
  }

  String requireAuthenticated() {
    final key = cacheKey;
    if (key == null) {
      throw UnauthorizedFailure(
        message: 'Sessionen behöver uppdateras. Logga in igen.',
      );
    }
    return key;
  }

  @override
  bool operator ==(Object other) {
    return other is AuthSessionScope &&
        other.isAuthenticated == isAuthenticated &&
        other.userId == userId &&
        other.generation == generation;
  }

  @override
  int get hashCode => Object.hash(isAuthenticated, userId, generation);
}

class AuthController extends StateNotifier<AuthState> {
  AuthController(
    this._repo,
    this._authObserver, {
    Future<EntryState> Function()? loadEntryState,
    void Function(String userId)? requestWelcome,
    Future<AuthSessionRecoveryDecision> Function()? recoverSession,
  }) : _requestWelcome = requestWelcome,
       _loadEntryState = loadEntryState,
       _recoverSession = recoverSession,
       super(const AuthState()) {
    _authSub = _authObserver.events.listen(_handleAuthEvent);
  }

  final void Function(String userId)? _requestWelcome;
  final AuthRepository _repo;
  final AuthHttpObserver _authObserver;
  final Future<EntryState> Function()? _loadEntryState;
  final Future<AuthSessionRecoveryDecision> Function()? _recoverSession;
  late final StreamSubscription<AuthHttpEvent> _authSub;
  int _authOperationGeneration = 0;
  int _sessionGeneration = 0;
  bool _hasActiveSession = false;
  String? _activeSessionUserId;

  int _beginAuthOperation() {
    _authOperationGeneration += 1;
    return _authOperationGeneration;
  }

  bool _isCurrentAuthOperation(int generation) {
    return mounted && _authOperationGeneration == generation;
  }

  int _activateSession(String? userId) {
    final normalizedUserId = _normalizeSessionUserId(userId);
    if (!_hasActiveSession || _activeSessionUserId != normalizedUserId) {
      _sessionGeneration += 1;
      _activeSessionUserId = normalizedUserId;
      _hasActiveSession = true;
    }
    return _sessionGeneration;
  }

  void _clearActiveSession() {
    _hasActiveSession = false;
    _activeSessionUserId = null;
  }

  bool _applyProfileProjection(Profile profile) {
    final profileUserId = _normalizeSessionUserId(profile.id);
    final sessionUserId = _normalizeSessionUserId(state.sessionUserId);
    if (state.canEnterApp &&
        sessionUserId != null &&
        profileUserId != null &&
        sessionUserId != profileUserId) {
      return false;
    }
    state = state.copyWith(
      profile: profile,
      error: null,
      sessionUserId: sessionUserId ?? profileUserId,
    );
    return true;
  }

  Future<void> loadSession({bool hydrateProfile = true}) async {
    final operationGeneration = _beginAuthOperation();
    final startedAt = DateTime.now();
    var hasToken = false;
    void logComplete(String status, {EntryState? entryState}) {
      BootLog.event(
        'boot.auth.session_load_complete',
        {
          'status': status,
          'has_token': hasToken,
          'can_enter_app': entryState?.canEnterApp ?? false,
          'hydrate_profile': hydrateProfile,
          'elapsed_ms': DateTime.now().difference(startedAt).inMilliseconds,
        },
        phase: BootPhase.securityBootstrap,
        owner: 'auth_controller',
        outcome: status,
      );
    }

    BootLog.event(
      'boot.auth_start',
      {'hydrate_profile': hydrateProfile},
      phase: BootPhase.securityBootstrap,
      owner: 'auth_controller',
      outcome: 'start',
    );
    state = state.copyWith(
      isLoading: true,
      error: null,
      recoveryStatus: AuthRecoveryStatus.recovering,
    );
    try {
      var token = await _repo.currentToken();
      if (!_isCurrentAuthOperation(operationGeneration)) return;
      if (token == null || token.isEmpty) {
        final recoverSession = _recoverSession;
        if (recoverSession == null) {
          _clearActiveSession();
          gate.reset();
          state = const AuthState();
          logComplete('no_token');
          return;
        }
        final recovery = await recoverSession();
        if (!_isCurrentAuthOperation(operationGeneration)) return;
        if (!recovery.authenticated) {
          _clearActiveSession();
          gate.reset();
          state = AuthState(
            isLoading: false,
            recoveryStatus: recovery.retryPermitted
                ? AuthRecoveryStatus.retryableFailure
                : AuthRecoveryStatus.reauthenticationRequired,
          );
          logComplete(recovery.outcome);
          return;
        }
        token = await _repo.currentToken();
        if (token == null || token.isEmpty) {
          throw const FormatException(
            'Authenticated recovery did not provide access transport',
          );
        }
      }
      hasToken = true;
      final sessionUserId = _sessionUserIdFromAccessToken(token);

      state = state.copyWith(
        hasStoredToken: true,
        isLoading: true,
        error: null,
        clearEntryState: true,
        clearProfile: true,
        clearSession: true,
      );

      final entryState = await _fetchEntryState();
      if (!_isCurrentAuthOperation(operationGeneration)) return;
      final sessionGeneration = _activateSession(sessionUserId);
      state = AuthState(
        entryState: entryState,
        hasStoredToken: true,
        isLoading: false,
        sessionUserId: sessionUserId,
        sessionGeneration: sessionGeneration,
        recoveryStatus: AuthRecoveryStatus.authenticated,
      );
      gate.reset();
      logComplete('ready', entryState: entryState);

      if (hydrateProfile) {
        unawaited(
          _hydrateProfile(
            operationGeneration: operationGeneration,
            sessionGeneration: sessionGeneration,
          ),
        );
      }
    } catch (err, stackTrace) {
      if (!_isCurrentAuthOperation(operationGeneration)) return;
      _clearActiveSession();
      final failure = AppFailure.from(err, stackTrace);
      state = AuthState(
        hasStoredToken: hasToken,
        isLoading: false,
        error: failure.message,
        recoveryStatus: AuthRecoveryStatus.retryableFailure,
      );
      gate.reset();
      logComplete('error');
    }
  }

  Future<void> hydrateProfile() async {
    if (state.profile != null && state.entryState != null) return;
    await _hydrateProfile();
  }

  Future<EntryState?> refreshEntryState() async {
    final expectedOperationGeneration = _authOperationGeneration;
    final expectedSessionGeneration = state.sessionGeneration;
    final expectedSessionUserId = state.sessionUserId;
    try {
      final entryState = await _fetchEntryState();
      if (!_isCurrentAuthOperation(expectedOperationGeneration) ||
          state.sessionGeneration != expectedSessionGeneration ||
          state.sessionUserId != expectedSessionUserId) {
        return null;
      }
      state = state.copyWith(
        entryState: entryState,
        hasStoredToken: true,
        isLoading: false,
        error: null,
      );
      gate.reset();
      return entryState;
    } catch (err, stackTrace) {
      final failure = AppFailure.from(err, stackTrace);
      state = state.copyWith(isLoading: false, error: failure.message);
      throw failure;
    }
  }

  void refreshProfileProjection(Profile profile) {
    _applyProfileProjection(profile);
  }

  Future<void> _hydrateProfile({
    int? operationGeneration,
    int? sessionGeneration,
  }) async {
    try {
      final profile = await _repo.getCurrentProfile();
      if (operationGeneration != null &&
          !_isCurrentAuthOperation(operationGeneration)) {
        return;
      }
      if (sessionGeneration != null &&
          state.sessionGeneration != sessionGeneration) {
        return;
      }
      if (!_applyProfileProjection(profile)) {
        return;
      }
      BootLog.event(
        'boot.auth.profile_hydration_complete',
        {
          'profile_present': true,
          'has_avatar_media_id': profile.avatarMediaId?.isNotEmpty == true,
          'has_photo_url': profile.photoUrl?.isNotEmpty == true,
        },
        phase: BootPhase.deferredServices,
        owner: 'auth_controller',
        outcome: 'complete',
      );
      gate.reset();
    } catch (err, stackTrace) {
      if (operationGeneration != null &&
          !_isCurrentAuthOperation(operationGeneration)) {
        return;
      }
      if (sessionGeneration != null &&
          state.sessionGeneration != sessionGeneration) {
        return;
      }
      gate.reset();
      final failure = AppFailure.from(err, stackTrace);
      BootLog.event(
        'boot.auth.profile_hydration_failed',
        {'failure_kind': failure.kind.name, 'failure_code': failure.code},
        phase: BootPhase.deferredServices,
        owner: 'auth_controller',
        outcome: 'failed',
      );
      state = state.copyWith(error: failure.message);
    }
  }

  Future<void> login(
    String email,
    String password, {
    String? invitationCode,
  }) async {
    final operationGeneration = _beginAuthOperation();
    _clearActiveSession();
    state = state.copyWith(
      isLoading: true,
      error: null,
      hasStoredToken: false,
      clearProfile: true,
      clearEntryState: true,
      clearSession: true,
    );
    var tokensStored = false;
    try {
      await _repo.login(email: email, password: password);
      tokensStored = true;
      final token = await _repo.currentToken();
      final sessionUserId = _sessionUserIdFromAccessToken(token);
      final entryState = await _fetchEntryState();
      if (!_isCurrentAuthOperation(operationGeneration)) return;
      final sessionGeneration = _activateSession(sessionUserId);
      state = AuthState(
        entryState: entryState,
        hasStoredToken: true,
        isLoading: false,
        sessionUserId: sessionUserId,
        sessionGeneration: sessionGeneration,
      );
      gate.reset();
      unawaited(
        _hydrateProfile(
          operationGeneration: operationGeneration,
          sessionGeneration: sessionGeneration,
        ),
      );
    } catch (err, stackTrace) {
      if (!_isCurrentAuthOperation(operationGeneration)) return;
      _clearActiveSession();
      final failure = AppFailure.from(err, stackTrace);
      state = AuthState(
        profile: null,
        hasStoredToken: tokensStored,
        isLoading: false,
        error: failure.message,
      );
      gate.reset();
      throw failure;
    }
  }

  Future<void> register(
    String email,
    String password, {
    String? invitationCode,
  }) async {
    final operationGeneration = _beginAuthOperation();
    _clearActiveSession();
    state = state.copyWith(
      isLoading: true,
      error: null,
      hasStoredToken: false,
      clearProfile: true,
      clearEntryState: true,
      clearSession: true,
    );
    var tokensStored = false;
    try {
      await _repo.register(email: email, password: password);
      tokensStored = true;
      final token = await _repo.currentToken();
      final sessionUserId = _sessionUserIdFromAccessToken(token);
      final entryState = await _fetchEntryState();
      if (!_isCurrentAuthOperation(operationGeneration)) return;
      final sessionGeneration = _activateSession(sessionUserId);
      state = AuthState(
        entryState: entryState,
        hasStoredToken: true,
        isLoading: false,
        sessionUserId: sessionUserId,
        sessionGeneration: sessionGeneration,
      );
      gate.reset();
      unawaited(
        _hydrateProfile(
          operationGeneration: operationGeneration,
          sessionGeneration: sessionGeneration,
        ),
      );
    } catch (err, stackTrace) {
      if (!_isCurrentAuthOperation(operationGeneration)) return;
      _clearActiveSession();
      final failure = AppFailure.from(err, stackTrace);
      state = AuthState(
        profile: null,
        hasStoredToken: tokensStored,
        isLoading: false,
        error: failure.message,
      );
      gate.reset();
      throw failure;
    }
  }

  Future<void> logout() async {
    _beginAuthOperation();
    await _repo.logout();
    _clearActiveSession();
    gate.reset();
    state = const AuthState();
  }

  Future<void> clearAfterAccountDeletion() async {
    _beginAuthOperation();
    await _repo.logout();
    _clearActiveSession();
    gate.reset();
    state = const AuthState();
  }

  Future<void> createProfile({
    required String displayName,
    String? bio,
    String? referralCode,
    String? invitationCode,
    String? profileNoticeTextVersion,
  }) async {
    state = state.copyWith(isLoading: true, error: null);
    try {
      final profile = await _repo.createProfile(
        displayName: displayName,
        bio: bio,
        profileNoticeTextVersion: profileNoticeTextVersion,
      );
      final normalizedReferralCode = referralCode?.trim();
      if (normalizedReferralCode != null && normalizedReferralCode.isNotEmpty) {
        await _repo.redeemReferral(code: normalizedReferralCode);
      }
      _requestWelcome?.call(profile.id);
      final entryState = await _fetchEntryState();
      state = AuthState(
        profile: profile,
        entryState: entryState,
        hasStoredToken: true,
        isLoading: false,
        sessionUserId:
            state.sessionUserId ?? _normalizeSessionUserId(profile.id),
        sessionGeneration: state.sessionGeneration,
      );
      gate.reset();
    } catch (err, stackTrace) {
      final failure = AppFailure.from(err, stackTrace);
      state = state.copyWith(isLoading: false, error: failure.message);
      throw failure;
    }
  }

  Future<void> completeWelcome() async {
    state = state.copyWith(isLoading: true, error: null);
    try {
      await _repo.completeWelcome();
      final entryState = await _fetchEntryState();
      state = AuthState(
        profile: state.profile,
        entryState: entryState,
        hasStoredToken: true,
        isLoading: false,
        sessionUserId: state.sessionUserId,
        sessionGeneration: state.sessionGeneration,
      );
      gate.reset();
      unawaited(_hydrateProfile(sessionGeneration: state.sessionGeneration));
    } catch (err, stackTrace) {
      final failure = AppFailure.from(err, stackTrace);
      state = state.copyWith(isLoading: false, error: failure.message);
      throw failure;
    }
  }

  Future<void> activateInvitation({
    required String token,
    required String password,
  }) => _completeInvitationActivation(
    token: token,
    activate: (normalizedToken, shouldAcceptSession) =>
        _repo.activateInvitation(
          token: normalizedToken,
          password: password,
          shouldAcceptSession: shouldAcceptSession,
        ),
  );

  Future<void> continueInvitation({required String token}) =>
      _completeInvitationActivation(
        token: token,
        activate: (normalizedToken, shouldAcceptSession) =>
            _repo.continueInvitation(
              token: normalizedToken,
              shouldAcceptSession: shouldAcceptSession,
            ),
      );

  Future<void> acceptPendingInvitation({required String invitationId}) =>
      _completeInvitationActivation(
        token: invitationId,
        activate: (id, shouldAcceptSession) => _repo.acceptPendingInvitation(
          invitationId: id,
          shouldAcceptSession: shouldAcceptSession,
        ),
      );

  Future<void> _completeInvitationActivation({
    required String token,
    required Future<void> Function(
      String token,
      bool Function() shouldAcceptSession,
    )
    activate,
  }) async {
    final normalizedToken = token.trim();
    if (normalizedToken.isEmpty) {
      throw ValidationFailure(message: 'Inbjudningslänken saknas.');
    }
    final previousState = state;
    final operationGeneration = _beginAuthOperation();
    state = state.copyWith(isLoading: true, error: null);
    var tokensStored = false;
    try {
      await activate(
        normalizedToken,
        () => _isCurrentAuthOperation(operationGeneration),
      );
      tokensStored = true;
      final accessToken = await _repo.currentToken();
      final sessionUserId = _sessionUserIdFromAccessToken(accessToken);
      final entryState = await _fetchEntryState();
      if (!_isCurrentAuthOperation(operationGeneration)) {
        throw StateError('Invitation session no longer current');
      }
      final sessionGeneration = _activateSession(sessionUserId);
      state = AuthState(
        entryState: entryState,
        hasStoredToken: true,
        isLoading: false,
        sessionUserId: sessionUserId,
        sessionGeneration: sessionGeneration,
      );
      gate.reset();
    } catch (err, stackTrace) {
      if (!_isCurrentAuthOperation(operationGeneration)) rethrow;
      final failure = AppFailure.from(err, stackTrace);
      if (tokensStored) {
        _clearActiveSession();
        state = AuthState(
          hasStoredToken: true,
          isLoading: false,
          error: failure.message,
          recoveryStatus: AuthRecoveryStatus.retryableFailure,
        );
      } else {
        state = previousState.copyWith(
          isLoading: false,
          error: failure.message,
        );
      }
      gate.reset();
      throw failure;
    }
  }

  void _handleAuthEvent(AuthHttpEvent event) {
    switch (event) {
      case AuthHttpEvent.sessionExpired:
        unawaited(_handleSessionExpired());
      case AuthHttpEvent.forbidden:
        break;
    }
  }

  Future<EntryState> _fetchEntryState() async {
    final loader = _loadEntryState;
    if (loader == null) {
      throw ConfigurationFailure(
        message: 'Kunde inte verifiera sessionen. Försök igen.',
      );
    }
    final entry = await loader();
    if (entry.onboardingState != EntryOnboardingState.welcomePending) {
      return entry;
    }
    final userId = _sessionUserIdFromAccessToken(await _repo.currentToken());
    await _repo.completeWelcome();
    final updated = await loader();
    if (updated.onboardingCompleted && userId != null) {
      _requestWelcome?.call(userId);
    }
    return updated;
  }

  Future<void> _handleSessionExpired() async {
    _beginAuthOperation();
    _clearActiveSession();
    gate.reset();
    state = const AuthState(
      recoveryStatus: AuthRecoveryStatus.reauthenticationRequired,
    );
  }

  @override
  void dispose() {
    _authSub.cancel();
    super.dispose();
  }
}

final authControllerProvider = StateNotifierProvider<AuthController, AuthState>(
  (ref) {
    final repo = ref.watch(authRepositoryProvider);
    final observer = ref.watch(authHttpObserverProvider);
    final apiClient = ref.watch(apiClientProvider);
    final entryStateRepo = ref.watch(entryStateRepositoryProvider);
    final controller = AuthController(
      repo,
      observer,
      loadEntryState: entryStateRepo.fetchEntryState,
      requestWelcome: (userId) {
        ref.read(welcomeOverlayRequestProvider(userId).notifier).state = true;
      },
      recoverSession: apiClient.recoverSession,
    );
    unawaited(controller.loadSession());
    return controller;
  },
);

final authSessionScopeProvider = Provider<AuthSessionScope>((ref) {
  return ref.watch(authControllerProvider).sessionScope;
});

String? _normalizeSessionUserId(String? value) {
  final normalized = value?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  return normalized;
}

String? _sessionUserIdFromAccessToken(String? token) {
  final normalized = token?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  final parts = normalized.split('.');
  if (parts.length != 3) return null;
  try {
    final payload = utf8.decode(
      base64Url.decode(base64Url.normalize(parts[1])),
    );
    final decoded = jsonDecode(payload);
    if (decoded is! Map<String, dynamic>) return null;
    return _normalizeSessionUserId(decoded['sub']?.toString());
  } catch (_) {
    return null;
  }
}
