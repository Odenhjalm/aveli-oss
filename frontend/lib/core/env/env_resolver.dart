import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';

import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/release/release_posture.dart';

enum EnvResolutionMode { compileTime, runtime }

@immutable
class EnvValidationResult {
  const EnvValidationResult({required this.mode, required this.missingKeys});

  final EnvResolutionMode mode;
  final List<String> missingKeys;

  bool get ok => missingKeys.isEmpty;
}

@immutable
class _RequiredKey {
  const _RequiredKey({
    required this.displayName,
    required this.keys,
    this.requiredOnWeb = true,
    this.requiredOnNonWeb = true,
  });

  final String displayName;
  final List<String> keys;
  final bool requiredOnWeb;
  final bool requiredOnNonWeb;
}

class EnvResolver {
  EnvResolver._();

  static const List<_RequiredKey> _requiredKeys = [
    _RequiredKey(displayName: 'API_BASE_URL', keys: ['API_BASE_URL']),
    _RequiredKey(
      displayName: 'STRIPE_PUBLISHABLE_KEY',
      keys: ['STRIPE_PUBLISHABLE_KEY'],
    ),
    _RequiredKey(
      displayName: 'OAUTH_REDIRECT_WEB',
      keys: ['OAUTH_REDIRECT_WEB'],
      requiredOnNonWeb: false,
    ),
    _RequiredKey(
      displayName: 'OAUTH_REDIRECT_MOBILE',
      keys: ['OAUTH_REDIRECT_MOBILE'],
      requiredOnWeb: false,
    ),
    _RequiredKey(
      displayName: 'SUBSCRIPTIONS_ENABLED',
      keys: ['SUBSCRIPTIONS_ENABLED'],
      requiredOnNonWeb: false,
    ),
    _RequiredKey(
      displayName: 'AVELI_PURCHASES_ENABLED',
      keys: ['AVELI_PURCHASES_ENABLED'],
      requiredOnNonWeb: false,
    ),
  ];

  static const Map<String, String> _compileTime = {
    'BUILD_NUMBER': String.fromEnvironment('BUILD_NUMBER'),
    'API_BASE_URL': String.fromEnvironment('API_BASE_URL'),
    'PUBLIC_CONTENT_BASE_URL': String.fromEnvironment(
      'PUBLIC_CONTENT_BASE_URL',
    ),
    'AVELI_PUBLIC_CONTENT_BASE_URL': String.fromEnvironment(
      'AVELI_PUBLIC_CONTENT_BASE_URL',
    ),
    'FRONTEND_URL': String.fromEnvironment('FRONTEND_URL'),
    'STRIPE_PUBLISHABLE_KEY': String.fromEnvironment('STRIPE_PUBLISHABLE_KEY'),
    'OAUTH_REDIRECT_WEB': String.fromEnvironment('OAUTH_REDIRECT_WEB'),
    'OAUTH_REDIRECT_MOBILE': String.fromEnvironment('OAUTH_REDIRECT_MOBILE'),
    'SUBSCRIPTIONS_ENABLED': String.fromEnvironment('SUBSCRIPTIONS_ENABLED'),
    'ACCOUNT_DELETION_FRONTEND_ENABLED': String.fromEnvironment(
      'ACCOUNT_DELETION_FRONTEND_ENABLED',
    ),
    'AVELI_IPHONE_READY_SWIPE_NAVIGATION_ENABLED': String.fromEnvironment(
      'AVELI_IPHONE_READY_SWIPE_NAVIGATION_ENABLED',
    ),
    'AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED': String.fromEnvironment(
      'AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED',
    ),
    'AVELI_VIDEO_PROCESSING_RUNTIME_EFFECTS_ENABLED': String.fromEnvironment(
      'AVELI_VIDEO_PROCESSING_RUNTIME_EFFECTS_ENABLED',
    ),
    'IMAGE_LOGGING': String.fromEnvironment('IMAGE_LOGGING'),
    'AVELI_ENV_AUTHORITY': String.fromEnvironment('AVELI_ENV_AUTHORITY'),
    'AVELI_RUNTIME_LABEL': String.fromEnvironment('AVELI_RUNTIME_LABEL'),
    'AVELI_RELEASE_POSTURE': String.fromEnvironment('AVELI_RELEASE_POSTURE'),
    'AVELI_BUILD_CHANNEL': String.fromEnvironment('AVELI_BUILD_CHANNEL'),
    'AVELI_IOS_BETA': String.fromEnvironment('AVELI_IOS_BETA'),
    'AVELI_PURCHASES_ENABLED': String.fromEnvironment(
      'AVELI_PURCHASES_ENABLED',
    ),
    'AVELI_PREMIUM_CONTENT_ENABLED': String.fromEnvironment(
      'AVELI_PREMIUM_CONTENT_ENABLED',
    ),
    'AVELI_TEACHER_TOOLS_ENABLED': String.fromEnvironment(
      'AVELI_TEACHER_TOOLS_ENABLED',
    ),
    'AVELI_ADMIN_TOOLS_ENABLED': String.fromEnvironment(
      'AVELI_ADMIN_TOOLS_ENABLED',
    ),
    'AVELI_BETA_API_BASE_URL': String.fromEnvironment(
      'AVELI_BETA_API_BASE_URL',
    ),
    'BETA_API_BASE_URL': String.fromEnvironment('BETA_API_BASE_URL'),
    'AVELI_READ_ONLY_API_BASE_URL': String.fromEnvironment(
      'AVELI_READ_ONLY_API_BASE_URL',
    ),
    'SUPABASE_URL': String.fromEnvironment('SUPABASE_URL'),
    'SUPABASE_KEY': String.fromEnvironment('SUPABASE_KEY'),
    'SUPABASE_PUBLISHABLE_API_KEY': String.fromEnvironment(
      'SUPABASE_PUBLISHABLE_API_KEY',
    ),
    'SUPABASE_PUBLIC_API_KEY': String.fromEnvironment(
      'SUPABASE_PUBLIC_API_KEY',
    ),
    'SUPABASE_ANON_KEY': String.fromEnvironment('SUPABASE_ANON_KEY'),
    'NEXT_PUBLIC_SUPABASE_URL': String.fromEnvironment(
      'NEXT_PUBLIC_SUPABASE_URL',
    ),
    'NEXT_PUBLIC_SUPABASE_ANON_KEY': String.fromEnvironment(
      'NEXT_PUBLIC_SUPABASE_ANON_KEY',
    ),
  };

  static EnvResolutionMode get mode {
    if (kIsWeb) return EnvResolutionMode.compileTime;
    if (_compileTimeOnlyRequested) return EnvResolutionMode.compileTime;
    return EnvResolutionMode.runtime;
  }

  static bool get _compileTimeOnlyRequested =>
      _readCompileTime('AVELI_ENV_AUTHORITY').trim().toLowerCase() ==
      'compile_time';

  static String _readCompileTime(String key) {
    final value = _compileTime[key];
    if (value == null) return '';
    final trimmed = value.trim();
    return trimmed;
  }

  static String _readRuntime(String key) {
    String? value;
    if (dotenv.isInitialized) {
      value = dotenv.maybeGet(key);
    }
    value ??= Platform.environment[key];
    if (value != null && value.trim().isNotEmpty) return value.trim();
    return '';
  }

  static String _readFirstNonEmpty(Iterable<String> keys) {
    return _readFirstNonEmptyWithReader(keys, _read);
  }

  static String _readFirstNonEmptyWithReader(
    Iterable<String> keys,
    String Function(String key) read,
  ) {
    for (final key in keys) {
      final value = read(key);
      if (value.isNotEmpty) return value;
    }
    return '';
  }

  static String _read(String key) {
    switch (mode) {
      case EnvResolutionMode.compileTime:
        return _readCompileTime(key);
      case EnvResolutionMode.runtime:
        final runtimeValue = _readRuntime(key);
        if (runtimeValue.isNotEmpty) return runtimeValue;
        return _readCompileTime(key);
    }
  }

  static EnvValidationResult validateRequired({
    bool assertOnWebInDebug = true,
  }) {
    final isWeb = kIsWeb;
    final result = validateRequiredWithReader(
      isWeb: isWeb,
      mode: mode,
      read: _read,
    );

    if (assertOnWebInDebug &&
        isWeb &&
        kDebugMode &&
        result.missingKeys.isNotEmpty) {
      assert(() {
        throw AssertionError(
          'Missing required Web build-time env keys: ${result.missingKeys.join(', ')}. '
          'Provide them via --dart-define/--dart-define-from-file.',
        );
      }());
    }

    return result;
  }

  @visibleForTesting
  static EnvValidationResult validateRequiredWithReader({
    required bool isWeb,
    required EnvResolutionMode mode,
    required String Function(String key) read,
    String approvedBetaApiBaseUrl =
        AveliBetaFlags.approvedReadOnlyBetaApiBaseUrl,
  }) {
    final missing = <String>[];
    for (final required in _requiredKeys) {
      final isRequired = isWeb
          ? required.requiredOnWeb
          : required.requiredOnNonWeb;
      if (!isRequired) continue;
      if (_isOptionalForNonWebFreeLearnerRelease(required, isWeb, read)) {
        continue;
      }
      if (_isOptionalForNonWebStoreKitValidation(required, isWeb, read)) {
        continue;
      }
      final value = _readFirstNonEmptyWithReader(required.keys, read);
      if (value.isEmpty) {
        missing.add(required.displayName);
      }
    }
    _addMissingBetaKeys(missing, read, approvedBetaApiBaseUrl);
    return EnvValidationResult(mode: mode, missingKeys: missing);
  }

  static bool _isOptionalForNonWebFreeLearnerRelease(
    _RequiredKey required,
    bool isWeb,
    String Function(String key) read,
  ) {
    if (isWeb || required.displayName != 'STRIPE_PUBLISHABLE_KEY') {
      return false;
    }
    final releasePosture = _readFirstNonEmptyWithReader(const [
      'AVELI_RELEASE_POSTURE',
    ], read).trim().toLowerCase();
    if (releasePosture != 'free_learner') return false;
    final subscriptionsEnabled = _parseBool(
      read('SUBSCRIPTIONS_ENABLED'),
      defaultValue: false,
    );
    final purchasesEnabled = _parseBool(
      read('AVELI_PURCHASES_ENABLED'),
      defaultValue: false,
    );
    return !subscriptionsEnabled && !purchasesEnabled;
  }

  static bool _isOptionalForNonWebStoreKitValidation(
    _RequiredKey required,
    bool isWeb,
    String Function(String key) read,
  ) {
    if (isWeb || required.displayName != 'STRIPE_PUBLISHABLE_KEY') {
      return false;
    }
    final releasePosture = _readFirstNonEmptyWithReader(const [
      'AVELI_RELEASE_POSTURE',
    ], read).trim().toLowerCase();
    return releasePosture == 'storekit_membership_validation' ||
        releasePosture == 'storekit_premium_ui_validation';
  }

  static String get frontendUrl => _readFirstNonEmpty(const ['FRONTEND_URL']);

  static String get buildNumber => _readFirstNonEmpty(const ['BUILD_NUMBER']);

  static String get apiBaseUrl => _readFirstNonEmpty(const ['API_BASE_URL']);

  static String get publicContentBaseUrl => _readFirstNonEmpty(const [
    'PUBLIC_CONTENT_BASE_URL',
    'AVELI_PUBLIC_CONTENT_BASE_URL',
  ]);

  static String get stripePublishableKey =>
      _readFirstNonEmpty(const ['STRIPE_PUBLISHABLE_KEY']);

  static String get oauthRedirectWeb =>
      _readFirstNonEmpty(const ['OAUTH_REDIRECT_WEB']);

  static String get oauthRedirectMobile =>
      _readFirstNonEmpty(const ['OAUTH_REDIRECT_MOBILE']);

  static String get supabaseUrl =>
      _readFirstNonEmpty(const ['SUPABASE_URL', 'NEXT_PUBLIC_SUPABASE_URL']);

  static String get supabaseClientKey => _readFirstNonEmpty(const [
    'SUPABASE_KEY',
    'SUPABASE_PUBLISHABLE_API_KEY',
    'SUPABASE_PUBLIC_API_KEY',
    'SUPABASE_ANON_KEY',
    'NEXT_PUBLIC_SUPABASE_ANON_KEY',
  ]);

  static bool get subscriptionsEnabled {
    return _readBool('SUBSCRIPTIONS_ENABLED', defaultValue: false);
  }

  static bool get imageLoggingEnabled {
    final raw = _read('IMAGE_LOGGING');
    return (raw.isEmpty ? 'true' : raw).toLowerCase() != 'false';
  }

  static bool get accountDeletionFrontendEnabled {
    return _readBool('ACCOUNT_DELETION_FRONTEND_ENABLED', defaultValue: false);
  }

  static bool get iphoneReadySwipeNavigationEnabled {
    return _readBool(
      'AVELI_IPHONE_READY_SWIPE_NAVIGATION_ENABLED',
      defaultValue: false,
    );
  }

  static bool get liveClassroomRuntimeEnabled {
    return _readBool(
      'AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED',
      defaultValue: false,
    );
  }

  static bool get videoProcessingRuntimeEffectsEnabled {
    return _readBool(
      'AVELI_VIDEO_PROCESSING_RUNTIME_EFFECTS_ENABLED',
      defaultValue: false,
    );
  }

  static String get runtimeLabel =>
      _readFirstNonEmpty(const ['AVELI_RUNTIME_LABEL']).trim().toLowerCase();

  static String get releasePosture =>
      _readFirstNonEmpty(const ['AVELI_RELEASE_POSTURE']).trim().toLowerCase();

  static bool get iosRuntime => !kIsWeb && Platform.isIOS;

  @visibleForTesting
  static String releasePostureWithReaderForTest(
    String Function(String key) read,
  ) {
    return _readFirstNonEmptyWithReader(const [
      'AVELI_RELEASE_POSTURE',
    ], read).trim().toLowerCase();
  }

  @visibleForTesting
  static AveliReleasePosture? releasePostureModelWithReaderForTest(
    String Function(String key) read,
  ) {
    return AveliReleasePosture.tryParse(releasePostureWithReaderForTest(read));
  }

  static String get buildChannel =>
      _readFirstNonEmpty(const ['AVELI_BUILD_CHANNEL']);

  static bool get iosBeta => _readBool('AVELI_IOS_BETA', defaultValue: false);

  static bool get purchasesEnabled =>
      _readBool('AVELI_PURCHASES_ENABLED', defaultValue: false);

  static bool get premiumContentEnabled =>
      _readBool('AVELI_PREMIUM_CONTENT_ENABLED', defaultValue: false);

  static bool get teacherToolsEnabled =>
      _readBool('AVELI_TEACHER_TOOLS_ENABLED', defaultValue: false);

  static bool get adminToolsEnabled =>
      _readBool('AVELI_ADMIN_TOOLS_ENABLED', defaultValue: false);

  static String get betaApiBaseUrl {
    return _configuredBetaApiBaseUrl();
  }

  static String _configuredBetaApiBaseUrl() => _readFirstNonEmpty(const [
    AveliBetaFlags.betaApiBaseUrlKey,
    'BETA_API_BASE_URL',
    'AVELI_READ_ONLY_API_BASE_URL',
  ]);

  static AveliBetaFlags get betaFlags {
    return AveliBetaFlags(
      buildChannel: buildChannel,
      iosBeta: iosBeta,
      purchasesEnabled: purchasesEnabled,
      premiumContentEnabled: premiumContentEnabled,
      teacherToolsEnabled: teacherToolsEnabled,
      adminToolsEnabled: adminToolsEnabled,
      betaApiBaseUrl: betaApiBaseUrl,
    );
  }

  static bool get checkoutHiddenExpected {
    final flags = betaFlags;
    final releasePolicyHidesCheckout =
        releasePosture == 'free_learner' &&
        (iosRuntime || flags.isIosBetaRuntime);
    return releasePolicyHidesCheckout ||
        flags.blocksPrivilegedPath('/checkout/membership');
  }

  static bool get effectivePurchasesEnabled =>
      subscriptionsEnabled && betaFlags.allowPurchases;

  static bool get stripePurchaseInitiationEnabled =>
      effectivePurchasesEnabled && !(iosRuntime || betaFlags.isIosBetaRuntime);

  static bool _readBool(String key, {required bool defaultValue}) {
    return _parseBool(_read(key), defaultValue: defaultValue);
  }

  static bool _parseBool(String raw, {required bool defaultValue}) {
    final normalized = raw.trim().toLowerCase();
    if (normalized.isEmpty) return defaultValue;
    return normalized == 'true' || normalized == '1' || normalized == 'yes';
  }

  @visibleForTesting
  static bool parseAccountDeletionFrontendEnabledForTest(String raw) {
    return _parseBool(raw, defaultValue: false);
  }

  @visibleForTesting
  static bool parseIPhoneReadySwipeNavigationEnabledForTest(String raw) {
    return _parseBool(raw, defaultValue: false);
  }

  @visibleForTesting
  static bool parseLiveClassroomRuntimeEnabledForTest(String raw) {
    return _parseBool(raw, defaultValue: false);
  }

  @visibleForTesting
  static bool parseVideoProcessingRuntimeEffectsEnabledForTest(String raw) {
    return _parseBool(raw, defaultValue: false);
  }

  static void _addMissingBetaKeys(
    List<String> missing,
    String Function(String key) read,
    String approvedBetaApiBaseUrl,
  ) {
    final rawChannel = read('AVELI_BUILD_CHANNEL').trim();
    final betaRequested =
        rawChannel == AveliBetaFlags.testFlightBetaChannel ||
        rawChannel == AveliBetaFlags.internalValidationChannel ||
        _parseBool(read('AVELI_IOS_BETA'), defaultValue: false);
    if (!betaRequested) return;

    void requireExact(String key, String value) {
      if (read(key).trim().toLowerCase() != value) {
        missing.add('$key=$value');
      }
    }

    final channelAllowed =
        rawChannel == AveliBetaFlags.testFlightBetaChannel ||
        rawChannel == AveliBetaFlags.internalValidationChannel;
    if (!channelAllowed) {
      missing.add(
        'AVELI_BUILD_CHANNEL=${AveliBetaFlags.testFlightBetaChannel}|${AveliBetaFlags.internalValidationChannel}',
      );
    }
    requireExact('AVELI_IOS_BETA', 'true');
    requireExact('AVELI_PURCHASES_ENABLED', 'false');
    requireExact('AVELI_PREMIUM_CONTENT_ENABLED', 'false');
    requireExact('AVELI_TEACHER_TOOLS_ENABLED', 'false');
    requireExact('AVELI_ADMIN_TOOLS_ENABLED', 'false');
    final configuredFacade = _readFirstNonEmptyWithReader(const [
      AveliBetaFlags.betaApiBaseUrlKey,
      'BETA_API_BASE_URL',
      'AVELI_READ_ONLY_API_BASE_URL',
    ], read);
    final approvedFacade = approvedBetaApiBaseUrl.trim();
    if (configuredFacade.isEmpty ||
        approvedFacade.isEmpty ||
        configuredFacade != approvedFacade) {
      missing.add(
        '${AveliBetaFlags.betaApiBaseUrlKey}=<explicit-approved-target>',
      );
    }
  }

  static void debugLogResolved() {
    if (!kDebugMode) return;
    debugPrint(
      'EnvResolver (${mode.name}) resolved: '
      'runtimeLabel=${_logValue(runtimeLabel)} '
      'apiBaseUrl=${_logValue(apiBaseUrl)} '
      'publicContentBaseUrl=${_logValue(publicContentBaseUrl)} '
      'frontendUrl=${_logValue(frontendUrl)} '
      'stripePublishableKey=${stripePublishableKey.isEmpty ? '(empty)' : '(set)'} '
      'oauthRedirectWeb=${_logValue(oauthRedirectWeb)} '
      'oauthRedirectMobile=${_logValue(oauthRedirectMobile)} '
      'releasePosture=${_logValue(releasePosture)} '
      'iosRuntime=$iosRuntime '
      'buildChannel=${_logValue(buildChannel)} '
      'iosBeta=$iosBeta '
      'subscriptionsEnabled=$subscriptionsEnabled '
      'rawPurchasesEnabled=$purchasesEnabled '
      'effectivePurchasesEnabled=$effectivePurchasesEnabled '
      'stripePurchaseInitiationEnabled=$stripePurchaseInitiationEnabled '
      'checkoutHiddenExpected=$checkoutHiddenExpected '
      'liveClassroomRuntimeEnabled=$liveClassroomRuntimeEnabled '
      'videoProcessingRuntimeEffectsEnabled=$videoProcessingRuntimeEffectsEnabled '
      'premiumContentEnabled=$premiumContentEnabled '
      'teacherToolsEnabled=$teacherToolsEnabled '
      'adminToolsEnabled=$adminToolsEnabled '
      'betaApiBaseUrl=${_logValue(betaApiBaseUrl)} '
      'source=$_sourceDescription',
    );
  }

  static String get _sourceDescription {
    if (mode == EnvResolutionMode.compileTime) return 'dart-define-only';
    if (dotenv.isInitialized) return 'dotenv>process-env>dart-define';
    return 'process-env>dart-define';
  }

  static String _logValue(String value) => value.isEmpty ? '(empty)' : value;
}
