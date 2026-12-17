import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/env/env_resolver.dart';
import 'package:flutter_test/flutter_test.dart';

const _sampleMobileRedirect = 'testapp://auth/callback';
const _approvedBetaApiBaseUrl = 'https://beta-readonly.example.test';

void main() {
  group('EnvResolver.validateRequiredWithReader', () {
    test('web: required keys satisfied (supports aliases)', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://example.com',
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'OAUTH_REDIRECT_WEB': 'https://example.com/test-web-redirect',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_PURCHASES_ENABLED': 'false',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: true,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(result.ok, isTrue);
      expect(result.missingKeys, isEmpty);
    });

    test('web: requires OAUTH_REDIRECT_WEB (not mobile)', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://example.com',
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'OAUTH_REDIRECT_MOBILE': _sampleMobileRedirect,
        'SUBSCRIPTIONS_ENABLED': 'true',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: true,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(result.missingKeys, contains('OAUTH_REDIRECT_WEB'));
      expect(result.missingKeys, isNot(contains('OAUTH_REDIRECT_MOBILE')));
    });

    test('web: missing API configuration fails closed', () {
      final values = <String, String>{
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'OAUTH_REDIRECT_WEB': 'https://example.com/test-web-redirect',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_PURCHASES_ENABLED': 'false',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: true,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(result.ok, isFalse);
      expect(result.missingKeys, contains('API_BASE_URL'));
    });

    test('non-web: requires OAUTH_REDIRECT_MOBILE (not web)', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://example.com',
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'OAUTH_REDIRECT_MOBILE': 'https://example.com/test-mobile-redirect',
        'SUBSCRIPTIONS_ENABLED': 'true',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: false,
        mode: EnvResolutionMode.runtime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(result.ok, isTrue);
      expect(result.missingKeys, isEmpty);
    });

    test('reports missing oauth redirect without requiring Supabase keys', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://example.com',
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'SUBSCRIPTIONS_ENABLED': 'true',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: true,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(result.missingKeys, contains('OAUTH_REDIRECT_WEB'));
    });

    test(
      'web: requires SUBSCRIPTIONS_ENABLED for compiled checkout config',
      () {
        final values = <String, String>{
          'API_BASE_URL': 'https://example.com',
          'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
          'OAUTH_REDIRECT_WEB': 'https://example.com/test-web-redirect',
        };

        final result = EnvResolver.validateRequiredWithReader(
          isWeb: true,
          mode: EnvResolutionMode.compileTime,
          read: (key) => values[key]?.trim() ?? '',
        );

        expect(result.missingKeys, contains('SUBSCRIPTIONS_ENABLED'));
      },
    );

    test(
      'web: requires AVELI_PURCHASES_ENABLED for compiled checkout config',
      () {
        final values = <String, String>{
          'API_BASE_URL': 'https://example.com',
          'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
          'OAUTH_REDIRECT_WEB': 'https://example.com/test-web-redirect',
          'SUBSCRIPTIONS_ENABLED': 'true',
        };

        final result = EnvResolver.validateRequiredWithReader(
          isWeb: true,
          mode: EnvResolutionMode.compileTime,
          read: (key) => values[key]?.trim() ?? '',
        );

        expect(result.missingKeys, contains('AVELI_PURCHASES_ENABLED'));
      },
    );

    test('account deletion frontend flag defaults fail closed', () {
      final values = <String, String>{};

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: true,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(
        result.missingKeys,
        isNot(contains('ACCOUNT_DELETION_FRONTEND_ENABLED')),
      );
      expect(
        EnvResolver.parseAccountDeletionFrontendEnabledForTest(''),
        isFalse,
      );
      expect(
        EnvResolver.parseAccountDeletionFrontendEnabledForTest('false'),
        isFalse,
      );
      expect(
        EnvResolver.parseAccountDeletionFrontendEnabledForTest('true'),
        isTrue,
      );
    });

    test('iPhone-ready swipe navigation flag defaults fail closed', () {
      final values = <String, String>{};

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: true,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(
        result.missingKeys,
        isNot(contains('AVELI_IPHONE_READY_SWIPE_NAVIGATION_ENABLED')),
      );
      expect(
        EnvResolver.parseIPhoneReadySwipeNavigationEnabledForTest(''),
        isFalse,
      );
      expect(
        EnvResolver.parseIPhoneReadySwipeNavigationEnabledForTest('false'),
        isFalse,
      );
      expect(
        EnvResolver.parseIPhoneReadySwipeNavigationEnabledForTest('true'),
        isTrue,
      );
      expect(
        EnvResolver.parseIPhoneReadySwipeNavigationEnabledForTest('1'),
        isTrue,
      );
    });

    test('live classroom runtime flag defaults fail closed', () {
      final values = <String, String>{};

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: true,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(
        result.missingKeys,
        isNot(contains('AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED')),
      );
      expect(EnvResolver.parseLiveClassroomRuntimeEnabledForTest(''), isFalse);
      expect(
        EnvResolver.parseLiveClassroomRuntimeEnabledForTest('false'),
        isFalse,
      );
      expect(
        EnvResolver.parseLiveClassroomRuntimeEnabledForTest('true'),
        isTrue,
      );
      expect(EnvResolver.parseLiveClassroomRuntimeEnabledForTest('1'), isTrue);
    });

    test('video processing runtime effects flag defaults fail closed', () {
      final values = <String, String>{};

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: true,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(
        result.missingKeys,
        isNot(contains('AVELI_VIDEO_PROCESSING_RUNTIME_EFFECTS_ENABLED')),
      );
      expect(
        EnvResolver.parseVideoProcessingRuntimeEffectsEnabledForTest(''),
        isFalse,
      );
      expect(
        EnvResolver.parseVideoProcessingRuntimeEffectsEnabledForTest('false'),
        isFalse,
      );
      expect(
        EnvResolver.parseVideoProcessingRuntimeEffectsEnabledForTest('true'),
        isTrue,
      );
      expect(
        EnvResolver.parseVideoProcessingRuntimeEffectsEnabledForTest('1'),
        isTrue,
      );
    });

    test(
      'release posture is optional and normalized from AVELI_RELEASE_POSTURE',
      () {
        final values = <String, String>{
          'API_BASE_URL': 'https://example.com',
          'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
          'OAUTH_REDIRECT_MOBILE': 'aveli://oauth',
        };

        final result = EnvResolver.validateRequiredWithReader(
          isWeb: false,
          mode: EnvResolutionMode.runtime,
          read: (key) => values[key]?.trim() ?? '',
        );

        expect(result.missingKeys, isNot(contains('AVELI_RELEASE_POSTURE')));
        expect(
          EnvResolver.releasePostureWithReaderForTest(
            (key) => key == 'AVELI_RELEASE_POSTURE' ? ' free_learner ' : '',
          ),
          'free_learner',
        );
      },
    );

    test(
      'non-web: free learner no-purchase release does not require Stripe',
      () {
        final values = <String, String>{
          'API_BASE_URL': 'https://studio.example.invalid',
          'OAUTH_REDIRECT_MOBILE': _sampleMobileRedirect,
          'AVELI_RELEASE_POSTURE': 'free_learner',
          'SUBSCRIPTIONS_ENABLED': 'false',
          'AVELI_PURCHASES_ENABLED': 'false',
          'ACCOUNT_DELETION_FRONTEND_ENABLED': 'true',
        };

        final result = EnvResolver.validateRequiredWithReader(
          isWeb: false,
          mode: EnvResolutionMode.runtime,
          read: (key) => values[key]?.trim() ?? '',
        );

        expect(result.ok, isTrue);
        expect(result.missingKeys, isEmpty);
      },
    );

    test('non-web: purchase-enabled posture still requires Stripe', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://studio.example.invalid',
        'OAUTH_REDIRECT_MOBILE': _sampleMobileRedirect,
        'AVELI_RELEASE_POSTURE': 'free_learner',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_PURCHASES_ENABLED': 'false',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: false,
        mode: EnvResolutionMode.runtime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(result.missingKeys, contains('STRIPE_PUBLISHABLE_KEY'));
    });

    test('non-web: StoreKit membership validation does not require Stripe', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://studio.example.invalid',
        'OAUTH_REDIRECT_MOBILE': _sampleMobileRedirect,
        'AVELI_RELEASE_POSTURE': 'storekit_membership_validation',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_PURCHASES_ENABLED': 'true',
        'ACCOUNT_DELETION_FRONTEND_ENABLED': 'true',
        'AVELI_IOS_BETA': 'false',
        'AVELI_PREMIUM_CONTENT_ENABLED': 'false',
        'AVELI_TEACHER_TOOLS_ENABLED': 'false',
        'AVELI_ADMIN_TOOLS_ENABLED': 'false',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: false,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(result.ok, isTrue);
      expect(result.missingKeys, isEmpty);
    });

    test('non-web: StoreKit premium UI validation does not require Stripe', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://studio.example.invalid',
        'OAUTH_REDIRECT_MOBILE': _sampleMobileRedirect,
        'AVELI_RELEASE_POSTURE': 'storekit_premium_ui_validation',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_PURCHASES_ENABLED': 'true',
        'ACCOUNT_DELETION_FRONTEND_ENABLED': 'true',
        'AVELI_IOS_BETA': 'false',
        'AVELI_PREMIUM_CONTENT_ENABLED': 'true',
        'AVELI_TEACHER_TOOLS_ENABLED': 'false',
        'AVELI_ADMIN_TOOLS_ENABLED': 'false',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: false,
        mode: EnvResolutionMode.compileTime,
        read: (key) => values[key]?.trim() ?? '',
      );

      expect(result.ok, isTrue);
      expect(result.missingKeys, isEmpty);
    });

    test('beta request requires fail-closed flags and read-only facade', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://example.com',
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'OAUTH_REDIRECT_MOBILE': 'aveli://oauth',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_BUILD_CHANNEL': 'testflight_beta',
        'AVELI_IOS_BETA': 'true',
        'AVELI_PURCHASES_ENABLED': 'false',
        'AVELI_PREMIUM_CONTENT_ENABLED': 'false',
        'AVELI_TEACHER_TOOLS_ENABLED': 'false',
        'AVELI_ADMIN_TOOLS_ENABLED': 'false',
        'AVELI_BETA_API_BASE_URL': _approvedBetaApiBaseUrl,
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: false,
        mode: EnvResolutionMode.runtime,
        read: (key) => values[key]?.trim() ?? '',
        approvedBetaApiBaseUrl: _approvedBetaApiBaseUrl,
      );

      expect(result.ok, isTrue);
      expect(result.missingKeys, isEmpty);
    });

    test('beta request rejects a missing explicit read-only facade', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://example.com',
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'OAUTH_REDIRECT_MOBILE': 'aveli://oauth',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_BUILD_CHANNEL': 'testflight_beta',
        'AVELI_IOS_BETA': 'true',
        'AVELI_PURCHASES_ENABLED': 'false',
        'AVELI_PREMIUM_CONTENT_ENABLED': 'false',
        'AVELI_TEACHER_TOOLS_ENABLED': 'false',
        'AVELI_ADMIN_TOOLS_ENABLED': 'false',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: false,
        mode: EnvResolutionMode.runtime,
        read: (key) => values[key]?.trim() ?? '',
        approvedBetaApiBaseUrl: _approvedBetaApiBaseUrl,
      );

      expect(result.ok, isFalse);
      expect(
        result.missingKeys,
        contains('AVELI_BETA_API_BASE_URL=<explicit-approved-target>'),
      );
    });

    test('internal iOS validation accepts an explicit approved facade', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://example.com',
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'OAUTH_REDIRECT_MOBILE': 'aveli://oauth',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_BUILD_CHANNEL': AveliBetaFlags.internalValidationChannel,
        'AVELI_IOS_BETA': 'true',
        'AVELI_PURCHASES_ENABLED': 'false',
        'AVELI_PREMIUM_CONTENT_ENABLED': 'false',
        'AVELI_TEACHER_TOOLS_ENABLED': 'false',
        'AVELI_ADMIN_TOOLS_ENABLED': 'false',
        'AVELI_BETA_API_BASE_URL': _approvedBetaApiBaseUrl,
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: false,
        mode: EnvResolutionMode.runtime,
        read: (key) => values[key]?.trim() ?? '',
        approvedBetaApiBaseUrl: _approvedBetaApiBaseUrl,
      );

      expect(result.ok, isTrue);
      expect(result.missingKeys, isEmpty);
    });

    test('beta request rejects an unapproved beta facade target', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://example.com',
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'OAUTH_REDIRECT_MOBILE': 'aveli://oauth',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_BUILD_CHANNEL': 'testflight_beta',
        'AVELI_IOS_BETA': 'true',
        'AVELI_PURCHASES_ENABLED': 'false',
        'AVELI_PREMIUM_CONTENT_ENABLED': 'false',
        'AVELI_TEACHER_TOOLS_ENABLED': 'false',
        'AVELI_ADMIN_TOOLS_ENABLED': 'false',
        'AVELI_BETA_API_BASE_URL': 'https://unexpected.example.com',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: false,
        mode: EnvResolutionMode.runtime,
        read: (key) => values[key]?.trim() ?? '',
        approvedBetaApiBaseUrl: _approvedBetaApiBaseUrl,
      );

      expect(
        result.missingKeys,
        contains('AVELI_BETA_API_BASE_URL=<explicit-approved-target>'),
      );
    });

    test('beta request fails closed when privileged flags are omitted', () {
      final values = <String, String>{
        'API_BASE_URL': 'https://example.com',
        'STRIPE_PUBLISHABLE_KEY': 'dummy-publishable-key',
        'OAUTH_REDIRECT_MOBILE': 'aveli://oauth',
        'SUBSCRIPTIONS_ENABLED': 'true',
        'AVELI_BUILD_CHANNEL': 'testflight_beta',
        'AVELI_IOS_BETA': 'true',
      };

      final result = EnvResolver.validateRequiredWithReader(
        isWeb: false,
        mode: EnvResolutionMode.runtime,
        read: (key) => values[key]?.trim() ?? '',
        approvedBetaApiBaseUrl: _approvedBetaApiBaseUrl,
      );

      expect(result.missingKeys, contains('AVELI_PURCHASES_ENABLED=false'));
      expect(
        result.missingKeys,
        contains('AVELI_PREMIUM_CONTENT_ENABLED=false'),
      );
      expect(result.missingKeys, contains('AVELI_TEACHER_TOOLS_ENABLED=false'));
      expect(result.missingKeys, contains('AVELI_ADMIN_TOOLS_ENABLED=false'));
      expect(
        result.missingKeys,
        contains('AVELI_BETA_API_BASE_URL=<explicit-approved-target>'),
      );
    });
  });
}
