import 'dart:async';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/consent/anonymous_consent_counter.dart';
import 'package:aveli/core/consent/campaign_attribution.dart';
import 'package:aveli/core/consent/consent_storage.dart';
import 'package:aveli/core/consent/consent_decision_sync.dart';
import 'package:aveli/core/consent/marketing_signal_api.dart';
import 'package:aveli/core/consent/pixel_bridge.dart';
import 'package:aveli/core/consent/pixel_dispatch.dart';
import 'package:aveli/core/routing/route_paths.dart';

export 'package:aveli/core/consent/pixel_dispatch.dart';
export 'package:aveli/core/consent/consent_decision_sync.dart'
    show ConsentDecisionRecorder, MarketingSignalRevoker;

enum MarketingConsentChoice { unset, granted, declined }

@immutable
class MarketingConsentSnapshot {
  const MarketingConsentSnapshot({
    this.hydrated = false,
    this.choice = MarketingConsentChoice.unset,
  });

  final bool hydrated;
  final MarketingConsentChoice choice;

  MarketingConsentSnapshot copyWith({
    bool? hydrated,
    MarketingConsentChoice? choice,
  }) => MarketingConsentSnapshot(
    hydrated: hydrated ?? this.hydrated,
    choice: choice ?? this.choice,
  );
}

abstract class MetaPixelBridge {
  void load(String pixelId);

  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  });

  void flush();

  bool get isLoaded;
  void revoke();

  Map<String, String?>? clickIds();
}

@immutable
class MarketingConversionSignal {
  const MarketingConversionSignal({
    required this.fbp,
    required this.fbc,
    required this.consentVersion,
  });

  final String fbp;
  final String? fbc;
  final int consentVersion;

  Map<String, Object?> toJson() => <String, Object?>{
    'fbp': fbp,
    if (fbc != null && fbc!.isNotEmpty) 'fbc': fbc,
    'consent_version': consentVersion,
  };
}

typedef RegistrationSignalSink =
    Future<void> Function(String eventId, MarketingConversionSignal signal);

typedef AnonymousConsentCounter =
    void Function(String choice, int consentVersion);

class WindowMetaPixelBridge implements MetaPixelBridge {
  const WindowMetaPixelBridge();

  @override
  void load(String pixelId) => PixelBridge.load(pixelId);

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) => PixelBridge.track(eventName, params, eventId: eventId);

  @override
  void flush() => PixelBridge.flush();

  @override
  bool get isLoaded => PixelBridge.isLoaded;

  @override
  void revoke() => PixelBridge.revoke();

  @override
  Map<String, String?>? clickIds() => PixelBridge.clickIds();
}

class _PendingRegistrationSignal {
  _PendingRegistrationSignal(this.eventId, this.retryUntil);

  final String eventId;
  final DateTime retryUntil;
  Timer? retryTimer;
  int retriesRemaining = 7;
  bool waiting = false;
}

class _HeldRegistration {
  _HeldRegistration(this.accountId, this.eventId, this.heldAt);

  final String accountId;
  final String eventId;
  final DateTime heldAt;
}

class ConsentService extends StateNotifier<MarketingConsentSnapshot> {
  ConsentService({
    required MetaPixelBridge bridge,
    ConsentStorage? storage,
    String pixelId = configuredMetaPixelId,
    RegistrationSignalSink? registrationSignalSink,
    MarketingSignalRevoker? marketingSignalRevoker,
    ConsentDecisionRecorder? consentDecisionRecorder,
    AnonymousConsentCounter? anonymousConsentCounter,
    CampaignAttribution? campaignAttribution,
    DateTime Function()? now,
  }) : _bridge = bridge,
       _storage = storage ?? const ConsentStorage(),
       _pixelId = pixelId.trim(),
       _registrationSignalSink = registrationSignalSink,
       _anonymousConsentCounter = anonymousConsentCounter,
       _campaignAttribution = campaignAttribution,
       _now = now ?? DateTime.now,
       super(const MarketingConsentSnapshot()) {
    _decisionSync = ConsentDecisionSync(
      storage: _storage,
      version: consentVersion,
      now: _now,
      recorder: consentDecisionRecorder,
      revoker: marketingSignalRevoker,
    );
    _detachProofReader = PixelBridge.registerProofReader(
      _readRegistrationProof,
    );
  }

  static const String configuredMetaPixelId = String.fromEnvironment(
    'META_PIXEL_ID',
  );

  static const int consentVersion = 4;

  static const Duration heldRegistrationWindow = Duration(hours: 48);

  final MetaPixelBridge _bridge;
  final ConsentStorage _storage;
  final String _pixelId;
  final RegistrationSignalSink? _registrationSignalSink;
  late final ConsentDecisionSync _decisionSync;
  Future<void> _choiceWrites = Future<void>.value();
  int _accountBindingRevision = 0;
  int _choiceRevision = 0;

  bool get consentDecisionPending => _decisionSync.pending;
  final AnonymousConsentCounter? _anonymousConsentCounter;
  final CampaignAttribution? _campaignAttribution;
  final DateTime Function() _now;
  late final void Function() _detachProofReader;

  String? _lastTrackedPath;
  Set<String>? _trackedOrders;

  String? _accountId;

  final Set<String> _claimedRegistrations = <String>{};

  int _registrationSignalEpoch = 0;
  final Map<String, _PendingRegistrationSignal> _pendingRegistrationSignals =
      {};

  _HeldRegistration? _heldRegistration;

  void _cancelRegistrationSignals() {
    _registrationSignalEpoch++;
    for (final pending in _pendingRegistrationSignals.values) {
      pending.retryTimer?.cancel();
    }
    _pendingRegistrationSignals.clear();
    _heldRegistration = null;
  }

  @override
  void dispose() {
    _accountBindingRevision++;
    _decisionSync.dispose();
    _detachProofReader();
    _cancelRegistrationSignals();
    super.dispose();
  }

  bool get pixelConfigured => _pixelId.isNotEmpty;

  bool get shouldShowBanner =>
      pixelConfigured &&
      state.hydrated &&
      state.choice == MarketingConsentChoice.unset;

  Future<void> hydrate() async {
    if (state.hydrated) return;
    final revision = _choiceRevision;
    final binding = _accountBindingRevision;
    var choice = MarketingConsentChoice.unset;
    if (pixelConfigured) {
      choice = await _readStoredChoice(accountId: _accountId);
    }
    if (!mounted ||
        revision != _choiceRevision ||
        binding != _accountBindingRevision) {
      return;
    }
    state = MarketingConsentSnapshot(hydrated: true, choice: choice);
    if (choice == MarketingConsentChoice.declined) _heldRegistration = null;
    if (choice == MarketingConsentChoice.granted && pixelConfigured) {
      _campaignAttribution?.grant();
      _bridge.load(_pixelId);
      _releaseHeldRegistration();
    }
  }

  Future<void> grantMarketing() async {
    if (!pixelConfigured) return;
    _choiceRevision++;
    state = state.copyWith(
      hydrated: true,
      choice: MarketingConsentChoice.granted,
    );
    _campaignAttribution?.grant();
    _bridge.load(_pixelId);
    final accountId = _accountId;
    if (accountId != null) {
      unawaited(_readRegistrationProof());
    }
    await _persistChoice(MarketingConsentChoice.granted, isDecision: true);
    _releaseHeldRegistration();
  }

  Future<void> declineMarketing() =>
      _withdraw(leaving: MarketingConsentChoice.declined);

  Future<void> reopenChoice() async {
    if (!pixelConfigured) return;
    if (!state.hydrated) {
      final stored = await _readStoredChoice(accountId: _accountId);
      if (!mounted) return;
      if (!state.hydrated) {
        state = MarketingConsentSnapshot(hydrated: true, choice: stored);
      }
    }
    if (!mounted || state.choice == MarketingConsentChoice.unset) return;
    await _withdraw(leaving: MarketingConsentChoice.unset);
  }

  Future<void> _withdraw({required MarketingConsentChoice leaving}) async {
    if (!pixelConfigured) return;
    _choiceRevision++;
    _cancelRegistrationSignals();
    state = state.copyWith(hydrated: true, choice: leaving);
    _bridge.revoke();
    final attributionRevocation = _campaignAttribution?.revoke();
    if (leaving == MarketingConsentChoice.declined) {
      await _persistChoice(MarketingConsentChoice.declined, isDecision: true);
    } else {
      final accountId = _accountId;
      final recording = _recordDecision(
        MarketingConsentChoice.declined,
        accountId,
      );
      await _eraseChoice();
      await recording;
    }
    await attributionRevocation;
  }

  Future<void> adoptAccount(String accountId) async {
    if (!pixelConfigured) return;
    final normalized = accountId.trim();
    if (normalized.isEmpty) return;
    if (_accountId == normalized) {
      await _decisionSync.flush();
      return;
    }
    final binding = ++_accountBindingRevision;
    final choiceRevision = _choiceRevision;
    _decisionSync.unbind();
    if (_accountId != null) {
      _cancelRegistrationSignals();
      _campaignAttribution?.clear();
      PixelBridge.clearProof();
    }
    final stored = await _readStoredChoice(accountId: normalized);
    final device = await _readStoredChoice(accountId: null);
    if (!mounted || binding != _accountBindingRevision) return;
    final answeredDuringRead = choiceRevision != _choiceRevision;
    final resolved = answeredDuringRead
        ? (state.choice == MarketingConsentChoice.granted
              ? _mostRestrictive(stored, state.choice)
              : state.choice)
        : _mostRestrictive(stored, device);
    _accountId = normalized;
    _lastTrackedPath = null;
    if (_heldRegistration?.accountId != normalized) _heldRegistration = null;
    state = MarketingConsentSnapshot(hydrated: true, choice: resolved);
    if (resolved == MarketingConsentChoice.declined) {
      _cancelRegistrationSignals();
      _bridge.revoke();
    }
    if (resolved != MarketingConsentChoice.unset) {
      await _persistChoice(resolved, isDecision: false);
    }
    if (!mounted || binding != _accountBindingRevision) return;
    await _decisionSync.bind(
      normalized,
      migrateDecline:
          state.choice == MarketingConsentChoice.declined &&
          device == MarketingConsentChoice.declined &&
          stored != MarketingConsentChoice.declined,
      locallyDeclined: state.choice == MarketingConsentChoice.declined,
    );
    if (!mounted || binding != _accountBindingRevision) return;
    switch (state.choice) {
      case MarketingConsentChoice.granted:
        _campaignAttribution?.grant();
        _bridge.load(_pixelId);
        unawaited(_readRegistrationProof());
        _releaseHeldRegistration();
      case MarketingConsentChoice.declined:
        _heldRegistration = null;
        unawaited(_campaignAttribution?.revoke());
      case MarketingConsentChoice.unset:
        break;
    }
  }

  Future<void> releaseAccount() async {
    if (!pixelConfigured) return;
    _accountBindingRevision++;
    _choiceRevision++;
    _decisionSync.unbind();
    PixelBridge.clearProof();
    _cancelRegistrationSignals();
    _campaignAttribution?.clear();
    _accountId = null;
    _lastTrackedPath = null;
    state = const MarketingConsentSnapshot(
      hydrated: true,
      choice: MarketingConsentChoice.unset,
    );
    _bridge.revoke();
    await _writeChoiceSerial(() => _storage.clearChoice());
  }

  Future<String> _readRegistrationProof() async {
    if (!mounted) return 'app_reader_disposed';
    if (!PixelBridge.proofEnabled) return 'inspection_disabled';
    if (!pixelConfigured) return 'pixel_not_configured';
    if (!state.hydrated) return 'consent_loading';
    if (state.choice != MarketingConsentChoice.granted) {
      return 'marketing_consent_not_granted';
    }
    final accountId = _accountId;
    if (accountId == null) return 'account_not_bound';
    final epoch = _registrationSignalEpoch;
    try {
      final eventId = await _storage.readRegistrationEventId(
        accountId: accountId,
      );
      if (!mounted ||
          epoch != _registrationSignalEpoch ||
          _accountId != accountId ||
          state.choice != MarketingConsentChoice.granted ||
          !PixelBridge.proofEnabled) {
        return 'inspection_context_changed';
      }
      if (eventId == null || eventId.isEmpty) return 'no_saved_registration_id';
      PixelBridge.restoreProof(_pixelId, eventId);
      return 'saved_guard_loaded';
    } catch (_) {
      return 'storage_read_failed';
    }
  }

  void trackPageView(String path) {
    unawaited(_decisionSync.flush());
    if (!_mayTrack) return;
    final sanitized = _pathOnly(path);
    final tracked = isTrackedRoutePath(sanitized);
    if (tracked) _bridge.flush();
    for (final entry in _pendingRegistrationSignals.entries.toList()) {
      unawaited(_tryRegistrationSignal(entry.key, entry.value));
    }
    if (sanitized.isEmpty || sanitized == _lastTrackedPath) return;
    _lastTrackedPath = sanitized;
    if (!tracked) return;
    _bridge.track('PageView', const <String, Object?>{});
  }

  static const Set<String> trackedRoutePaths = <String>{
    RoutePath.landingRoot,
    RoutePath.landing,
    RoutePath.login,
    RoutePath.signup,
    RoutePath.createProfile,
    RoutePath.welcome,
    RoutePath.tierElection,
    RoutePath.home,
    RoutePath.courseCatalog,
    RoutePath.course,
    RoutePath.specialOffer,
    RoutePath.checkout,
    RoutePath.checkoutMembership,
    RoutePath.checkoutReturn,
    RoutePath.checkoutHostedCancel,
    RoutePath.checkoutSuccess,
    RoutePath.checkoutCancel,
  };

  static bool isTrackedRoutePath(String path) {
    if (!path.startsWith('/')) return false;
    final segments = path.split('/');
    for (final template in trackedRoutePaths) {
      final expected = template.split('/');
      if (expected.length != segments.length) continue;
      var matches = true;
      for (var i = 0; i < expected.length; i++) {
        final part = expected[i];
        if (part.startsWith(':') ? segments[i].isEmpty : part != segments[i]) {
          matches = false;
          break;
        }
      }
      if (matches) return true;
    }
    return false;
  }

  Future<void> trackCompleteRegistration({required String accountId}) async {
    if (!pixelConfigured) return;
    final normalized = accountId.trim();
    if (normalized.isEmpty) return;
    if (state.choice != MarketingConsentChoice.granted) {
      if (state.choice == MarketingConsentChoice.unset &&
          _heldRegistration?.accountId != normalized) {
        _heldRegistration = _HeldRegistration(
          normalized,
          _newEventId(),
          _now(),
        );
      }
      return;
    }
    if (_heldRegistration?.accountId == normalized) _heldRegistration = null;
    await _sendRegistration(normalized);
  }

  void _releaseHeldRegistration() {
    final held = _heldRegistration;
    final accountId = _accountId;
    if (held == null || accountId == null) return;
    if (state.choice != MarketingConsentChoice.granted) return;
    _heldRegistration = null;
    if (held.accountId != accountId) return;
    if (_now().difference(held.heldAt) > heldRegistrationWindow) return;
    unawaited(_sendRegistration(held.accountId, heldEventId: held.eventId));
  }

  Future<void> _sendRegistration(
    String normalized, {
    String? heldEventId,
  }) async {
    final attributionEpoch = _registrationSignalEpoch;
    await _campaignAttribution?.register();
    if (!mounted || attributionEpoch != _registrationSignalEpoch) return;
    if (!_mayTrack) return;
    final signalEpoch = _registrationSignalEpoch;
    if (!_claimedRegistrations.add(normalized)) {
      final pending = _pendingRegistrationSignals[normalized];
      if (pending != null) await _tryRegistrationSignal(normalized, pending);
      return;
    }
    String? existing;
    try {
      existing = await _storage.readRegistrationEventId(accountId: normalized);
    } catch (_) {}
    if (existing != null && existing.isNotEmpty) return;
    if (!mounted || !_mayTrack || signalEpoch != _registrationSignalEpoch) {
      _claimedRegistrations.remove(normalized);
      return;
    }
    final eventId = heldEventId ?? _newEventId();
    final dispatch = _bridge.track(
      'CompleteRegistration',
      const <String, Object?>{},
      eventId: eventId,
    );
    if (!dispatch.claimedEventId) {
      _claimedRegistrations.remove(normalized);
      return;
    }
    try {
      await _storage.writeRegistrationEventId(
        accountId: normalized,
        eventId: eventId,
      );
    } catch (_) {}
    if (_registrationSignalSink == null ||
        !mounted ||
        signalEpoch != _registrationSignalEpoch) {
      return;
    }
    final pending = _PendingRegistrationSignal(
      eventId,
      _now().add(const Duration(minutes: 2)),
    );
    _pendingRegistrationSignals[normalized] = pending;
    await _tryRegistrationSignal(normalized, pending);
  }

  Future<void> _tryRegistrationSignal(
    String accountId,
    _PendingRegistrationSignal pending, {
    bool automaticRetry = false,
  }) async {
    if (pending.waiting) return;
    pending.retryTimer?.cancel();
    pending.retryTimer = null;
    pending.waiting = true;
    try {
      for (var attempt = 0; attempt <= 20; attempt++) {
        if (!mounted ||
            _pendingRegistrationSignals[accountId] != pending ||
            !_mayTrack ||
            (automaticRetry && !_now().isBefore(pending.retryUntil)) ||
            (_accountId != null && _accountId != accountId)) {
          return;
        }
        final signal = marketingSignal();
        if (signal != null) {
          _pendingRegistrationSignals.remove(accountId);
          try {
            await _registrationSignalSink!(pending.eventId, signal);
          } catch (_) {}
          return;
        }
        if (attempt == 20) {
          const retryDelay = Duration(seconds: 5);
          if (pending.retriesRemaining > 0 &&
              _now().add(retryDelay).isBefore(pending.retryUntil)) {
            pending.retriesRemaining--;
            pending.retryTimer = Timer(retryDelay, () {
              pending.retryTimer = null;
              unawaited(
                _tryRegistrationSignal(accountId, pending, automaticRetry: true),
              );
            });
          }
          return;
        }
        await Future<void>.delayed(const Duration(milliseconds: 500));
      }
    } finally {
      pending.waiting = false;
    }
  }

  MarketingConversionSignal? marketingSignal() {
    if (!_mayTrack) return null;
    Map<String, String?>? ids;
    try {
      ids = _bridge.clickIds();
    } catch (_) {
      return null;
    }
    final fbp = ids?['fbp'];
    if (fbp == null || fbp.isEmpty) return null;
    final fbc = ids?['fbc'];
    return MarketingConversionSignal(
      fbp: fbp,
      fbc: fbc == null || fbc.isEmpty ? null : fbc,
      consentVersion: consentVersion,
    );
  }

  Future<void> trackPurchase({
    required String orderId,
    int? amountMinorUnits,
    String? currency,
  }) async {
    if (!_mayTrack) return;
    final normalizedOrderId = orderId.trim();
    if (normalizedOrderId.isEmpty) return;
    final tracked = await _readTrackedOrders();
    if (tracked.contains(normalizedOrderId)) return;
    final normalizedCurrency = currency?.trim().toLowerCase();
    final dispatch = _bridge.track('Purchase', <String, Object?>{
      if (amountMinorUnits != null &&
          normalizedCurrency != null &&
          normalizedCurrency.isNotEmpty) ...<String, Object?>{
        'value': amountMinorUnits / 100,
        'currency': normalizedCurrency,
      },
    }, eventId: normalizedOrderId);
    if (!dispatch.claimedEventId) return;
    tracked.add(normalizedOrderId);
    try {
      await _storage.writeTrackedOrders(tracked);
    } catch (_) {}
  }

  bool get _mayTrack =>
      pixelConfigured &&
      state.choice == MarketingConsentChoice.granted &&
      _bridge.isLoaded;

  Future<void> _persistChoice(
    MarketingConsentChoice choice, {
    required bool isDecision,
  }) async {
    final name = _storedName(choice);
    final accountId = _accountId;
    final recording = isDecision ? _recordDecision(choice, accountId) : null;
    await _writeChoiceSerial(() async {
      if (accountId != null) {
        await _storage.writeChoice(
          choice: name,
          version: consentVersion,
          accountId: accountId,
        );
      }
      await _storage.writeChoice(choice: name, version: consentVersion);
    });
    if (!isDecision) return;
    await recording;
    final anonymousCounter = _anonymousConsentCounter;
    if (anonymousCounter != null && accountId == null) {
      try {
        anonymousCounter(name, consentVersion);
      } catch (_) {}
    }
  }

  Future<void> _recordDecision(
    MarketingConsentChoice choice,
    String? accountId,
  ) async {
    await _decisionSync.record(_storedName(choice), accountId);
  }

  Future<void> _eraseChoice() async {
    final accountId = _accountId;
    await _writeChoiceSerial(() async {
      if (accountId != null) await _storage.clearChoice(accountId: accountId);
      await _storage.clearChoice();
    });
  }

  Future<void> _writeChoiceSerial(Future<void> Function() write) =>
      _choiceWrites = _choiceWrites.then((_) async {
        try {
          await write();
        } catch (_) {}
      });

  Future<MarketingConsentChoice> _readStoredChoice({
    required String? accountId,
  }) async {
    try {
      final rawVersion = await _storage.readVersion(accountId: accountId);
      final storedVersion = rawVersion == null
          ? null
          : int.tryParse(rawVersion);
      if (storedVersion == null ||
          storedVersion < 1 ||
          storedVersion > consentVersion) {
        return MarketingConsentChoice.unset;
      }
      final choice = switch (await _storage.readChoice(accountId: accountId)) {
        'granted' => MarketingConsentChoice.granted,
        'declined' => MarketingConsentChoice.declined,
        _ => MarketingConsentChoice.unset,
      };
      if (storedVersion == consentVersion) return choice;
      return choice == MarketingConsentChoice.declined
          ? MarketingConsentChoice.declined
          : MarketingConsentChoice.unset;
    } catch (_) {
      return MarketingConsentChoice.unset;
    }
  }

  static MarketingConsentChoice _mostRestrictive(
    MarketingConsentChoice a,
    MarketingConsentChoice b,
  ) {
    if (a == MarketingConsentChoice.declined ||
        b == MarketingConsentChoice.declined) {
      return MarketingConsentChoice.declined;
    }
    if (a == MarketingConsentChoice.granted ||
        b == MarketingConsentChoice.granted) {
      return MarketingConsentChoice.granted;
    }
    return MarketingConsentChoice.unset;
  }

  static String _storedName(MarketingConsentChoice choice) => switch (choice) {
    MarketingConsentChoice.granted => 'granted',
    MarketingConsentChoice.declined => 'declined',
    MarketingConsentChoice.unset => 'unset',
  };

  static String _newEventId() {
    final random = Random.secure();
    final bytes = List<int>.generate(16, (_) => random.nextInt(256));
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    final hex = bytes
        .map((byte) => byte.toRadixString(16).padLeft(2, '0'))
        .join();
    return '${hex.substring(0, 8)}-${hex.substring(8, 12)}-'
        '${hex.substring(12, 16)}-${hex.substring(16, 20)}-'
        '${hex.substring(20)}';
  }

  Future<Set<String>> _readTrackedOrders() async {
    final cached = _trackedOrders;
    if (cached != null) return cached;
    var stored = <String>{};
    try {
      stored = await _storage.readTrackedOrders();
    } catch (_) {}
    return _trackedOrders ??= stored;
  }

  static String _pathOnly(String path) {
    var sanitized = path;
    final queryIndex = sanitized.indexOf('?');
    if (queryIndex >= 0) sanitized = sanitized.substring(0, queryIndex);
    final fragmentIndex = sanitized.indexOf('#');
    if (fragmentIndex >= 0) sanitized = sanitized.substring(0, fragmentIndex);
    return sanitized.trim();
  }
}

final metaPixelBridgeProvider = Provider<MetaPixelBridge>(
  (_) => const WindowMetaPixelBridge(),
);

final consentServiceProvider =
    StateNotifierProvider<ConsentService, MarketingConsentSnapshot>((ref) {
      return ConsentService(
        bridge: ref.watch(metaPixelBridgeProvider),
        registrationSignalSink: ref.watch(registrationSignalSinkProvider),
        marketingSignalRevoker: ref.watch(marketingSignalRevokerProvider),
        consentDecisionRecorder: ref.watch(consentDecisionRecorderProvider),
        anonymousConsentCounter: ref.watch(anonymousConsentCounterProvider),
        campaignAttribution: ref.watch(campaignAttributionProvider),
      );
    });
